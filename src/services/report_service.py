"""报表：部门统计优先读物化结果，也可实时聚合；同步延迟取投影指标。"""
from __future__ import annotations

import math
from datetime import datetime

from pymongo.errors import PyMongoError

from ..db import get_mongo_db, mysql_connect
from .employee_service import list_departments


def _zero_row(dept: dict) -> dict:
    return {
        "dept_id": int(dept["id"]),
        "dept_name": dept["name"],
        "headcount": 0,
        "avg_salary": 0.0,
        "max_salary": 0.0,
        "min_salary": 0.0,
        "refreshed_at": None,
    }


def _merge_departments(rows: list[dict]) -> list[dict]:
    existing = {int(row["dept_id"]) for row in rows}
    try:
        departments = list_departments()
    except Exception:
        departments = []
    for dept in departments:
        if int(dept["id"]) not in existing:
            rows.append(_zero_row(dept))
    rows.sort(key=lambda item: (-int(item["headcount"]), int(item["dept_id"])))
    return rows


def materialized_stats() -> dict:
    try:
        rows = list(get_mongo_db()["dept_stats"].find({}, {"_id": 0}))
        return {"items": _merge_departments(rows), "source": "mongodb-materialized"}
    except PyMongoError:
        return {"items": _merge_departments([]), "source": "unavailable"}


def live_stats() -> dict:
    """一次聚合管道完成在职人数、平均/最高/最低薪资。"""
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
        {"$sort": {"headcount": -1, "_id.dept_id": 1}},
    ]
    try:
        rows = []
        for item in get_mongo_db()["employee_view"].aggregate(pipeline):
            rows.append(
                {
                    "dept_id": int(item["_id"]["dept_id"]),
                    "dept_name": item["_id"]["dept_name"],
                    "headcount": int(item["headcount"]),
                    "avg_salary": round(float(item["avg_salary"]), 2),
                    "max_salary": float(item["max_salary"]),
                    "min_salary": float(item["min_salary"]),
                    "refreshed_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                }
            )
        return {"items": _merge_departments(rows), "source": "mongodb-live-aggregate"}
    except PyMongoError:
        return {"items": _merge_departments([]), "source": "unavailable"}


def _percentile(sorted_values: list[float], ratio: float) -> float:
    if not sorted_values:
        return 0.0
    index = max(0, min(len(sorted_values) - 1, math.ceil(ratio * len(sorted_values)) - 1))
    return sorted_values[index]


def sync_latency_stats(sample_limit: int = 5000) -> dict:
    """稳态同步延迟：默认排除 gen_data 的 seed 批量导入事件。"""
    try:
        docs = list(
            get_mongo_db()["sync_metrics"]
            .find(
                {"source": {"$nin": ["seed", "downtime-test"]}},
                {"_id": 0, "latency_ms": 1},
            )
            .sort("created_at", -1)
            .limit(sample_limit)
        )
    except PyMongoError:
        return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    values = sorted(float(doc.get("latency_ms", 0)) for doc in docs)
    return {
        "count": len(values),
        "p50_ms": round(_percentile(values, 0.50), 2),
        "p95_ms": round(_percentile(values, 0.95), 2),
        "max_ms": round(values[-1], 2) if values else 0.0,
    }


def outbox_stats() -> dict:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status, COUNT(*) AS cnt FROM outbox_events GROUP BY status"
            )
            counts = {row["status"]: int(row["cnt"]) for row in cur.fetchall()}
            cur.execute(
                """
                SELECT id, event_id, aggregate_id, event_type, retry_count, created_at, last_error
                FROM outbox_events
                WHERE status IN ('pending', 'processing', 'failed')
                ORDER BY id ASC
                LIMIT 20
                """
            )
            pending = cur.fetchall()
    finally:
        conn.close()
    for row in pending:
        if isinstance(row.get("created_at"), datetime):
            row["created_at"] = row["created_at"].strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
    return {"counts": counts, "recent_not_done": pending}
