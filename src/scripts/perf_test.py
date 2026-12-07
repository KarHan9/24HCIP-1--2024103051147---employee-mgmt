"""N2 列表查询性能测试：1 万条文档下的 P95 与执行计划。"""
from __future__ import annotations

import argparse
import math
import statistics
import time

import requests
from pymongo import MongoClient

from ..config import settings


def _percentile(values: list[float], ratio: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(ratio * len(ordered)) - 1))
    return ordered[index]


def _find_scan(plan: dict) -> dict | None:
    if not isinstance(plan, dict):
        return None
    stage = plan.get("stage")
    if stage in {"IXSCAN", "COLLSCAN"}:
        return plan
    for value in plan.values():
        if isinstance(value, dict):
            found = _find_scan(value)
            if found:
                return found
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    found = _find_scan(item)
                    if found:
                        return found
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--dept-id", type=int, default=None)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    client = MongoClient(settings.mongo_uri, serverSelectionTimeoutMS=3000)
    coll = client[settings.mongo_db]["employee_view"]
    total_docs = coll.count_documents({})
    print(f"MongoDB employee_view 文档数：{total_docs}")
    if total_docs < 10000:
        print("提示：文档数不足 1 万，请先运行 gen_data.py 生成压测数据")

    params = {"page": 1, "size": 20, "sort": "emp_no", "order": "asc"}
    if args.dept_id:
        params["dept_id"] = args.dept_id

    for _ in range(5):
        requests.get(f"{base}/api/employees", params=params, timeout=10)

    times: list[float] = []
    for _ in range(args.requests):
        started = time.perf_counter()
        response = requests.get(f"{base}/api/employees", params=params, timeout=10)
        response.raise_for_status()
        times.append((time.perf_counter() - started) * 1000)

    p50 = _percentile(times, 0.50)
    p95 = _percentile(times, 0.95)
    print(
        f"列表查询 {args.requests} 次：P50={p50:.2f}ms P95={p95:.2f}ms "
        f"max={max(times):.2f}ms avg={statistics.mean(times):.2f}ms"
    )

    query = {"deleted": False}
    if args.dept_id:
        query["dept_id"] = args.dept_id
    explain = coll.find(query).sort("emp_no", 1).limit(20).explain()
    winning = explain.get("queryPlanner", {}).get("winningPlan", {})
    scan = _find_scan(winning)
    stats = explain.get("executionStats", {})
    if scan:
        print(
            "执行计划："
            f"stage={scan.get('stage')} index={scan.get('indexName', '-')} "
            f"docsExamined={stats.get('totalDocsExamined')} "
            f"keysExamined={stats.get('totalKeysExamined')} "
            f"returned={stats.get('nReturned')}"
        )
    client.close()

    if p95 > 200:
        raise SystemExit(f"FAIL：P95 {p95:.2f}ms 超过 200ms")
    print("PASS：列表查询 P95 未超过 200ms")


if __name__ == "__main__":
    main()
