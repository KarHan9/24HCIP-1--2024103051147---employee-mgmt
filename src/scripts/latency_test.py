"""N3 同步延迟测试：稳态下新增员工，统计事件产生到投影完成的 P50/P95。"""
from __future__ import annotations

import argparse
import math
import time

import requests

from ..db import get_mongo_db, mysql_connect


def _percentile(values: list[float], ratio: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(ratio * len(ordered)) - 1))
    return ordered[index]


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
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--count", type=int, default=20)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    deadline = time.time() + 30
    while _backlog() > 0 and time.time() < deadline:
        time.sleep(0.3)
    if _backlog() > 0:
        raise SystemExit("Outbox 仍有积压，请等待 Worker 追平后再测")

    # 清空历史稳态指标，只统计本轮新增事件
    get_mongo_db()["sync_metrics"].delete_many({"source": {"$ne": "seed"}})

    departments = requests.get(f"{base}/api/departments", timeout=10).json()["items"]
    emp_nos = []
    for index in range(args.count):
        payload = {
            "name": f"延迟测试{index + 1:02d}",
            "dept_id": departments[index % len(departments)]["id"],
            "salary": 12000 + index,
            "hire_date": "2025-06-01",
            "skills": [{"name": "Python", "level": "熟练"}],
            "operator": "admin",
        }
        response = requests.post(f"{base}/api/employees", json=payload, timeout=15)
        response.raise_for_status()
        emp_nos.append(response.json()["emp_no"])

    deadline = time.time() + 20
    docs = []
    while time.time() < deadline:
        docs = list(
            get_mongo_db()["sync_metrics"].find(
                {"emp_no": {"$in": emp_nos}}, {"_id": 0, "latency_ms": 1, "source": 1}
            )
        )
        if len(docs) >= len(emp_nos):
            break
        time.sleep(0.2)

    values = [float(doc["latency_ms"]) for doc in docs]
    if len(values) != len(emp_nos):
        raise SystemExit(f"FAIL：只收到 {len(values)}/{len(emp_nos)} 条投影指标")
    p50 = _percentile(values, 0.50)
    p95 = _percentile(values, 0.95)
    print(
        f"稳态同步延迟 {len(values)} 条：P50={p50:.2f}ms "
        f"P95={p95:.2f}ms max={max(values):.2f}ms"
    )
    if p95 > 1000:
        raise SystemExit(f"FAIL：P95 {p95:.2f}ms 超过 1000ms")
    print("PASS：P95 未超过 1000ms")


if __name__ == "__main__":
    main()
