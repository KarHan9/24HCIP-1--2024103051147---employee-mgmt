"""F1 列表组合筛选与翻页正确性测试：部门 + 入职时间区间 + 工号排序，翻页不重不漏。"""
from __future__ import annotations

import argparse

import requests

from ..db import get_mongo_db


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    parser.add_argument("--dept-id", type=int, default=1)
    parser.add_argument("--hire-from", default="2015-01-01")
    parser.add_argument("--hire-to", default="2020-12-31")
    parser.add_argument("--size", type=int, default=20)
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    params = {
        "dept_id": args.dept_id,
        "hire_from": args.hire_from,
        "hire_to": args.hire_to,
        "size": args.size,
        "sort": "emp_no",
        "order": "asc",
        "page": 1,
    }
    first = requests.get(f"{base}/api/employees", params=params, timeout=10).json()
    total = first["total"]
    pages = (total + args.size - 1) // args.size
    collected = []
    for page in range(1, pages + 1):
        params["page"] = page
        body = requests.get(f"{base}/api/employees", params=params, timeout=10).json()
        collected.extend(item["emp_no"] for item in body["items"])

    assert len(collected) == total, (len(collected), total)
    assert len(set(collected)) == len(collected), "翻页出现重复工号"
    assert collected == sorted(collected), "工号排序不正确"

    for page in range(1, pages + 1):
        params["page"] = page
        body = requests.get(f"{base}/api/employees", params=params, timeout=10).json()
        for item in body["items"]:
            assert item["dept_id"] == args.dept_id, item
            assert args.hire_from <= item["hire_date"] <= args.hire_to, item

    mongo_total = get_mongo_db()["employee_view"].count_documents(
        {
            "deleted": False,
            "dept_id": args.dept_id,
            "hire_date": {"$gte": args.hire_from, "$lte": args.hire_to},
        }
    )
    assert mongo_total == total, (mongo_total, total)
    print(
        f"PASS：部门 {args.dept_id} + 入职 {args.hire_from}~{args.hire_to} "
        f"共 {total} 条、{pages} 页，无重复、排序正确，计数与 MongoDB 一致"
    )


if __name__ == "__main__":
    main()
