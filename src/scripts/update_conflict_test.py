"""F4 并发修改冲突测试：两个请求携带同一版本号，只允许一个成功。"""
from __future__ import annotations

import argparse
import time
from concurrent.futures import ThreadPoolExecutor

import requests


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    departments = requests.get(f"{base}/api/departments", timeout=10).json()["items"]
    created = requests.post(
        f"{base}/api/employees",
        json={
            "name": "并发修改测试",
            "dept_id": departments[0]["id"],
            "salary": 10000,
            "hire_date": "2025-01-01",
            "operator": "conflict-test",
        },
        timeout=15,
    )
    assert created.status_code == 201, created.text
    emp_no = created.json()["emp_no"]
    version = created.json()["version"]

    def update(salary: int) -> tuple[int, dict]:
        response = requests.put(
            f"{base}/api/employees/{emp_no}",
            json={"version": version, "salary": salary, "operator": f"racer-{salary}"},
            timeout=15,
        )
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(update, [12000, 13000]))

    codes = sorted(code for code, _ in results)
    print(f"并发修改结果：{results}")
    assert codes == [200, 409], codes
    winner = next(body for code, body in results if code == 200)
    deadline = time.time() + 10
    detail = {}
    while time.time() < deadline:
        detail = requests.get(f"{base}/api/employees/{emp_no}", timeout=10).json()["item"]
        if detail["version"] == winner["version"]:
            break
        time.sleep(0.2)
    assert detail["version"] == winner["version"], (detail, winner)
    print(
        f"PASS：{emp_no} 同一版本并发修改，一个成功（v{winner['version']}），"
        f"另一个返回 409，未相互覆盖"
    )


if __name__ == "__main__":
    main()
