"""N4 停机演练：Worker 停机期间写入事件，停机结束后重启并统计追平耗时与对账结果。

运行前先停止 Web/Worker 进程，避免内嵌 Worker 提前消费事件。
  .venv\\Scripts\\python.exe -m src.scripts.worker_downtime_test --downtime 600
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

from ..config import BASE_DIR
from ..db import mysql_connect
from ..services.employee_service import create_employee, list_departments
from ..services.reconcile_service import reconcile
from ..worker.projector import OutboxWorker


def _backlog() -> int:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM outbox_events WHERE status IN ('pending','processing')"
            )
            return int(cur.fetchone()["cnt"])
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--downtime", type=int, default=600)
    parser.add_argument("--count", type=int, default=30)
    args = parser.parse_args()

    if _backlog() > 0:
        raise SystemExit("当前仍有积压，请先等 Worker 追平再开始停机演练")

    departments = list_departments()
    created = []
    for index in range(args.count):
        result = create_employee(
            {
                "name": f"停机演练{index + 1:02d}",
                "dept_id": departments[index % len(departments)]["id"],
                "salary": 11000 + index * 50,
                "hire_date": "2025-03-01",
                "skills": [{"name": "SQL", "level": "熟练"}],
                "operator": "downtime-test",
            }
        )
        created.append(result["emp_no"])

    backlog_before = _backlog()
    print(
        f"已写入 {len(created)} 名员工，停机开始时积压 {backlog_before} 条；"
        f"模拟停机 {args.downtime} 秒",
        flush=True,
    )
    time.sleep(args.downtime)

    worker = OutboxWorker()
    started = time.perf_counter()
    stats = worker.process_available()
    elapsed = time.perf_counter() - started
    backlog_after = _backlog()
    result = reconcile()
    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "downtime_seconds": args.downtime,
        "events_created": len(created),
        "backlog_before": backlog_before,
        "backlog_after": backlog_after,
        "catchup_seconds": round(elapsed, 3),
        "worker_stats": stats,
        "reconcile": result["counts"],
        "sample_emp_no": created[:5],
    }
    out_path = BASE_DIR / "docs" / "worker_downtime_result.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2), flush=True)
    if backlog_after != 0 or result["counts"]["total_diff"] != 0:
        raise SystemExit("FAIL：停机恢复后仍有积压或对账差异")
    print("PASS：停机 10 分钟后重启，积压清零，对账为 0")


if __name__ == "__main__":
    main()
