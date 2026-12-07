"""故障与幂等演示：
  bad        构造一条非法事件，观察重试 3 次后进入 failed
  requeue    把 failed 事件重新排队
  duplicate  把已成功事件重新投递，验证审计不重复、宽表不重复

运行前请确保 Worker 正在运行（run.py 内嵌或 run_worker.py）。
"""
from __future__ import annotations

import argparse
import time
import uuid

from ..db import get_mongo_db, mysql_connect, transaction


def _insert_event(aggregate_id: str, event_type: str, payload_text: str) -> str:
    event_id = str(uuid.uuid4())
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO outbox_events (event_id, aggregate_id, event_type, payload, status)
                VALUES (%s, %s, %s, %s, 'pending')
                """,
                (event_id, aggregate_id, event_type, payload_text),
            )
    return event_id


def _get_event(event_id: str) -> dict | None:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT event_id, status, retry_count, last_error
                FROM outbox_events WHERE event_id = %s
                """,
                (event_id,),
            )
            return cur.fetchone()
    finally:
        conn.close()


def _wait_status(event_id: str, expected: set[str], timeout: float = 20.0) -> dict | None:
    deadline = time.time() + timeout
    row = None
    while time.time() < deadline:
        row = _get_event(event_id)
        if row and row["status"] in expected:
            return row
        time.sleep(0.3)
    return row


def bad_event() -> None:
    event_id = _insert_event(
        "EMP999999",
        "EMPLOYEE_CREATED",
        '{"action": "CREATE", "after": {"emp_no": "EMP999999"}}',
    )
    print(f"已插入非法事件 {event_id}（payload 缺少 version）")
    row = _wait_status(event_id, {"failed"}, timeout=20)
    if not row:
        raise SystemExit("未查询到事件，请确认 Worker 已启动")
    print(
        f"最终状态：{row['status']} retry_count={row['retry_count']} "
        f"last_error={row['last_error']}"
    )
    if row["status"] != "failed":
        raise SystemExit("FAIL：非法事件未进入 failed")
    print("PASS：重试达到上限后标记 failed，未阻塞后续事件")


def requeue() -> None:
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE outbox_events
                SET status = 'pending', retry_count = 0, last_error = NULL, started_at = NULL
                WHERE status = 'failed'
                """
            )
            count = cur.rowcount
    print(f"已重新排队 {count} 条 failed 事件")


def duplicate_event() -> None:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT event_id, aggregate_id, event_type
                FROM outbox_events
                WHERE status = 'done' AND aggregate_id <> 'EMP999999'
                ORDER BY id DESC LIMIT 1
                """
            )
            row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        raise SystemExit("没有可复用的 done 事件，请先新增一名员工并等待投影完成")

    event_id = row["event_id"]
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE outbox_events
                SET status = 'pending', retry_count = 0, last_error = NULL,
                    started_at = NULL, processed_at = NULL
                WHERE event_id = %s
                """,
                (event_id,),
            )
    print(f"已把事件 {event_id}（{row['event_type']} / {row['aggregate_id']}）重新投递")
    result = _wait_status(event_id, {"done"}, timeout=20)
    if not result or result["status"] != "done":
        raise SystemExit(f"FAIL：重复投递未成功，状态 {result}")

    db = get_mongo_db()
    audit_count = db["audit_log"].count_documents({"event_id": event_id})
    view_count = db["employee_view"].count_documents({"emp_no": row["aggregate_id"]})
    print(f"审计日志条数（按 event_id）：{audit_count}")
    print(f"员工宽表文档条数（按工号）：{view_count}")
    if audit_count != 1 or view_count != 1:
        raise SystemExit("FAIL：重复投递产生了重复审计或重复宽表文档")
    print("PASS：重复投递幂等，审计与宽表均未重复")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["bad", "requeue", "duplicate"])
    args = parser.parse_args()
    if args.action == "bad":
        bad_event()
    elif args.action == "requeue":
        requeue()
    else:
        duplicate_event()


if __name__ == "__main__":
    main()
