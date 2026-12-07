"""Outbox Worker：消费事件表，幂等投影到 MongoDB，并刷新部门统计。

幂等策略：
  1. 以工号唯一键做 upsert；
  2. 只有事件版本号 >= 派生库版本号才覆盖，重复/乱序投递不会回退数据；
  3. audit_log.event_id 唯一索引，重复投递不会重复记审计。
顺序策略：
  单 Worker 按 outbox.id 升序消费；多 Worker 时按 CRC32(工号) 取模分片，
  同一员工的事件永远落到同一分片，从而保持员工内顺序。
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime

from pymongo.errors import DuplicateKeyError, PyMongoError

from ..config import settings
from ..db import get_mongo_db, mysql_connect, transaction

logger = logging.getLogger("outbox-worker")


class OutboxWorker:
    def __init__(self, shards: int = 1, shard: int = 0) -> None:
        if shards < 1 or not (0 <= shard < shards):
            raise ValueError("分片参数不合法")
        self.shards = shards
        self.shard = shard
        self.batch_size = settings.worker_batch_size
        self.max_retry = settings.outbox_max_retry

    # ------------------------------------------------------------------ claim
    def recover_stale(self, stale_seconds: int = 120) -> int:
        """Worker 崩溃后，把长时间停留在 processing 的事件重新排队。"""
        with transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE outbox_events
                    SET status = 'pending', started_at = NULL,
                        last_error = CONCAT('recovered after stale processing; ', COALESCE(last_error, ''))
                    WHERE status = 'processing'
                      AND started_at < NOW(3) - INTERVAL %s SECOND
                    """,
                    (stale_seconds,),
                )
                return cur.rowcount

    def claim_batch(self) -> list[dict]:
        with transaction() as conn:
            with conn.cursor() as cur:
                shard_sql = ""
                params: list = []
                if self.shards > 1:
                    shard_sql = " AND MOD(CRC32(aggregate_id), %s) = %s"
                    params = [self.shards, self.shard]
                cur.execute(
                    f"""
                    SELECT id, event_id, aggregate_id, event_type, payload, retry_count, created_at
                    FROM outbox_events
                    WHERE status = 'pending'{shard_sql}
                    ORDER BY id ASC
                    LIMIT %s
                    FOR UPDATE SKIP LOCKED
                    """,
                    params + [self.batch_size],
                )
                rows = cur.fetchall()
                if not rows:
                    return []
                ids = [row["id"] for row in rows]
                placeholders = ",".join(["%s"] * len(ids))
                cur.execute(
                    f"""
                    UPDATE outbox_events
                    SET status = 'processing', started_at = NOW(3)
                    WHERE id IN ({placeholders})
                    """,
                    ids,
                )
        return rows

    # ------------------------------------------------------------------ apply
    def _mark_done(self, event_id: str) -> None:
        with transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE outbox_events
                    SET status = 'done', processed_at = NOW(3), last_error = NULL
                    WHERE event_id = %s
                    """,
                    (event_id,),
                )

    def _mark_failed(self, row: dict, error: str) -> None:
        retry_count = int(row["retry_count"]) + 1
        status = "pending" if retry_count < self.max_retry else "failed"
        with transaction() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE outbox_events
                    SET retry_count = %s, status = %s, started_at = NULL, last_error = %s
                    WHERE event_id = %s
                    """,
                    (retry_count, status, error[:500], row["event_id"]),
                )
        log = logger.warning if status == "pending" else logger.error
        log(
            "事件投递失败 event_id=%s type=%s retry=%s/%s status=%s error=%s",
            row["event_id"],
            row["event_type"],
            retry_count,
            self.max_retry,
            status,
            error,
        )

    def apply_event(self, row: dict) -> set[int]:
        payload = row["payload"]
        if isinstance(payload, str):
            payload = json.loads(payload)
        after = payload.get("after")
        if not isinstance(after, dict) or not after.get("emp_no"):
            raise ValueError("事件负载缺少 after.emp_no")
        emp_no = after["emp_no"]
        version = int(after.get("version", 0))
        if version <= 0:
            raise ValueError("事件负载 version 非法")

        db = get_mongo_db()
        view = db["employee_view"]
        now = datetime.now()

        existing = view.find_one({"emp_no": emp_no}, {"version": 1})
        if existing and int(existing.get("version", 0)) > version:
            # 已有更新版本，说明旧事件晚到，直接跳过（保持最终一致且不回退）
            return set()

        doc = {
            "emp_no": emp_no,
            "name": after.get("name", ""),
            "dept_id": int(after.get("dept_id", 0)),
            "dept_name": after.get("dept_name", ""),
            "salary": float(after.get("salary", 0)),
            "hire_date": after.get("hire_date", ""),
            "status": after.get("status", "active"),
            "deleted": bool(after.get("deleted", False)),
            "version": version,
            "updated_at": after.get("updated_at", ""),
            "profile": after.get("profile")
            or {"skills": [], "projects": [], "certificates": []},
        }
        result = view.update_one(
            {"emp_no": emp_no, "version": {"$lte": version}}, {"$set": doc}
        )
        if result.matched_count == 0 and existing is None:
            try:
                view.insert_one(doc)
            except DuplicateKeyError:
                # 并发首次投影：另一个 Worker 已插入，按幂等处理
                pass

        # 审计日志：event_id 唯一，重复投递不重复记录
        try:
            db["audit_log"].insert_one(
                {
                    "event_id": row["event_id"],
                    "action": payload.get("action", row["event_type"]),
                    "event_type": row["event_type"],
                    "emp_no": emp_no,
                    "before": payload.get("before"),
                    "after": after,
                    "operator": payload.get("operator", "admin"),
                    "version": version,
                    "ts": now,
                }
            )
        except DuplicateKeyError:
            pass

        # 同步延迟指标
        created_at = row["created_at"]
        latency_ms = max(0.0, (now - created_at).total_seconds() * 1000.0)
        db["sync_metrics"].insert_one(
            {
                "event_id": row["event_id"],
                "emp_no": emp_no,
                "source": payload.get("operator", "unknown"),
                "event_created_at": created_at,
                "projected_at": now,
                "latency_ms": round(latency_ms, 3),
                "created_at": now,
            }
        )

        dept_ids = {int(after.get("dept_id", 0))}
        before = payload.get("before")
        if isinstance(before, dict) and before.get("dept_id"):
            dept_ids.add(int(before["dept_id"]))
        return dept_ids

    def refresh_dept_stats(self) -> None:
        """从派生宽表实时聚合，物化到 dept_stats；包含零人在职部门。"""
        conn = mysql_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id, name FROM departments ORDER BY id")
                departments = cur.fetchall()
        finally:
            conn.close()

        db = get_mongo_db()
        pipeline = [
            {"$match": {"deleted": False, "status": "active"}},
            {
                "$group": {
                    "_id": {"dept_id": "$dept_id", "dept_name": "$dept_name"},
                    "headcount": {"$sum": 1},
                    "avg_salary": {"$avg": "$salary"},
                    "max_salary": {"$max": "$salary"},
                    "min_salary": {"$min": "$salary"},
                }
            },
        ]
        computed = {}
        for item in db["employee_view"].aggregate(pipeline):
            computed[int(item["_id"]["dept_id"])] = item

        refreshed_at = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
        for dept in departments:
            dept_id = int(dept["id"])
            item = computed.get(dept_id)
            if item:
                row = {
                    "dept_id": dept_id,
                    "dept_name": dept["name"],
                    "headcount": int(item["headcount"]),
                    "avg_salary": round(float(item["avg_salary"]), 2),
                    "max_salary": float(item["max_salary"]),
                    "min_salary": float(item["min_salary"]),
                    "refreshed_at": refreshed_at,
                }
            else:
                row = {
                    "dept_id": dept_id,
                    "dept_name": dept["name"],
                    "headcount": 0,
                    "avg_salary": 0.0,
                    "max_salary": 0.0,
                    "min_salary": 0.0,
                    "refreshed_at": refreshed_at,
                }
            db["dept_stats"].update_one(
                {"dept_id": dept_id}, {"$set": row}, upsert=True
            )

    # ------------------------------------------------------------------ loop
    def process_batch(self, rows: list[dict]) -> dict:
        stats = {"applied": 0, "failed": 0, "skipped": 0}
        touched = False
        for row in rows:
            try:
                dept_ids = self.apply_event(row)
                self._mark_done(row["event_id"])
                stats["applied"] += 1
                if not dept_ids:
                    stats["skipped"] += 1
                touched = True
            except Exception as exc:  # noqa: BLE001 - 单条事件失败不能拖垮整批
                stats["failed"] += 1
                self._mark_failed(row, f"{type(exc).__name__}: {exc}")
        if touched:
            try:
                self.refresh_dept_stats()
            except PyMongoError as exc:
                logger.error("部门统计刷新失败：%s", exc)
        return stats

    def process_available(self, max_batches: int | None = None) -> dict:
        total = {"applied": 0, "failed": 0, "skipped": 0, "batches": 0}
        while max_batches is None or total["batches"] < max_batches:
            rows = self.claim_batch()
            if not rows:
                break
            stats = self.process_batch(rows)
            total["batches"] += 1
            for key in ("applied", "failed", "skipped"):
                total[key] += stats[key]
        return total

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        stop_event = stop_event or threading.Event()
        recovered = self.recover_stale()
        if recovered:
            logger.warning("恢复了 %s 条 stale processing 事件", recovered)
        logger.info("Outbox Worker 启动 shard=%s/%s", self.shard + 1, self.shards)
        while not stop_event.is_set():
            try:
                rows = self.claim_batch()
                if not rows:
                    stop_event.wait(settings.worker_poll_interval)
                    continue
                stats = self.process_batch(rows)
                if stats["applied"] or stats["failed"]:
                    logger.info("本批处理结果 %s", stats)
            except Exception as exc:  # noqa: BLE001 - Worker 必须自愈
                logger.exception("Worker 轮询异常：%s", exc)
                stop_event.wait(1.0)


_background_thread: threading.Thread | None = None
_background_lock = threading.Lock()


def start_background_worker() -> threading.Thread | None:
    """Flask 进程内启动单 Worker，便于演示；生产建议独立进程。"""
    global _background_thread
    with _background_lock:
        if _background_thread and _background_thread.is_alive():
            return _background_thread
        worker = OutboxWorker()
        thread = threading.Thread(
            target=worker.run_forever, name="outbox-worker", daemon=True
        )
        thread.start()
        _background_thread = thread
        return thread
