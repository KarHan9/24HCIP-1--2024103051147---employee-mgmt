"""N1 并发工号唯一性测试：10 线程同时新增员工，验证 10 个不同工号。"""
from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from pymongo import MongoClient

from ..config import settings


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--threads", type=int, default=10)
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    health = requests.get(f"{base}/api/health", timeout=10).json()
    if not health.get("mysql") or not health.get("mongodb"):
        raise SystemExit(f"数据库未就绪：{health}")
    departments = requests.get(f"{base}/api/departments", timeout=10).json()["items"]
    if not departments:
        raise SystemExit("部门表为空")

    def create_one(index: int) -> tuple[int, dict]:
        payload = {
            "name": f"并发测试{index + 1:02d}",
            "dept_id": departments[index % len(departments)]["id"],
            "salary": 9000 + index * 137,
            "hire_date": "2024-01-01",
            "skills": [{"name": "Python", "level": "熟练"}],
            "projects": [],
            "certificates": [],
            "operator": "concurrency-test",
        }
        response = requests.post(f"{base}/api/employees", json=payload, timeout=15)
        try:
            body = response.json()
        except ValueError:
            body = {"raw": response.text}
        return response.status_code, body

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.threads) as pool:
        results = list(pool.map(create_one, range(args.threads)))
    elapsed = time.perf_counter() - started

    codes = [code for code, _ in results]
    emp_nos = [body.get("emp_no") for code, body in results if code == 201]
    failures = [body for code, body in results if code != 201]
    unique = set(emp_nos)

    print("HTTP 状态码：", codes)
    print("工号：", sorted(emp_nos))
    print(f"并发耗时：{elapsed:.3f}s")
    print(f"成功 {len(emp_nos)} 个，不同工号 {len(unique)} 个")
    if failures:
        print("失败响应：", failures[:3])

    if len(emp_nos) != args.threads or len(unique) != args.threads:
        raise SystemExit("FAIL：存在失败请求或重复工号")

    # 等待 Worker 投影，并校验派生库文档数
    client = MongoClient(settings.mongo_uri, serverSelectionTimeoutMS=3000)
    coll = client[settings.mongo_db]["employee_view"]
    deadline = time.time() + 15
    projected = 0
    while time.time() < deadline:
        projected = coll.count_documents({"emp_no": {"$in": list(unique)}})
        if projected == len(unique):
            break
        time.sleep(0.2)
    print(f"已投影到 MongoDB：{projected}/{len(unique)}")
    client.close()
    if projected != len(unique):
        raise SystemExit("FAIL：派生库投影数量不一致")
    print("PASS：10 线程并发新增无重号")


if __name__ == "__main__":
    main()
