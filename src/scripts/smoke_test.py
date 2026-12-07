"""端到端冒烟测试：新增 → 投影 → 详情 → 调薪 → 删除 → 恢复。"""
from __future__ import annotations

import argparse
import time
from datetime import date

import requests

from ..db import mysql_connect


def _wait_detail(base: str, emp_no: str, predicate, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    body = {}
    while time.time() < deadline:
        body = requests.get(f"{base}/api/employees/{emp_no}", timeout=10).json()
        if predicate(body):
            return body
        time.sleep(0.25)
    return body


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:5000")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")

    departments = requests.get(f"{base}/api/departments", timeout=10).json()["items"]
    payload = {
        "name": f"冒烟测试{int(time.time()) % 10000}",
        "dept_id": departments[0]["id"],
        "salary": 15000,
        "hire_date": date.today().isoformat(),
        "skills": [{"name": "Python", "level": "熟练"}, {"name": "MongoDB", "level": "了解"}],
        "projects": [{"name": "员工系统", "role": "开发", "description": "双库协作"}],
        "certificates": [{"name": "软考中级", "issuer": "工信部", "issued_date": "2025-06"}],
        "operator": "smoke-test",
    }
    response = requests.post(f"{base}/api/employees", json=payload, timeout=15)
    assert response.status_code == 201, response.text
    created = response.json()
    emp_no = created["emp_no"]
    print(f"1. 新增成功：{emp_no}，version={created['version']}")

    detail = _wait_detail(
        base, emp_no, lambda body: body.get("source") == "mongodb"
    )
    assert detail.get("source") == "mongodb", f"MongoDB 未命中：{detail}"
    item = detail["item"]
    assert len(item["profile"]["skills"]) == 2, item
    assert item["salary"] == 15000, item
    print(f"2. 详情投影完成：source={detail['source']}，技能 {len(item['profile']['skills'])} 项")

    new_salary = 16800
    update_payload = {
        "version": item["version"],
        "salary": new_salary,
        "skills": item["profile"]["skills"] + [{"name": "Redis", "level": "了解"}],
        "operator": "smoke-test",
    }
    update_response = requests.put(
        f"{base}/api/employees/{emp_no}", json=update_payload, timeout=15
    )
    assert update_response.status_code == 200, update_response.text
    new_version = update_response.json()["version"]
    print(f"3. 调薪成功：15000 → {new_salary}，version={new_version}")

    updated = _wait_detail(
        base,
        emp_no,
        lambda body: body.get("item", {}).get("salary") == new_salary
        and body.get("source") == "mongodb",
    )["item"]
    assert len(updated["profile"]["skills"]) == 3, updated
    print(f"4. MongoDB 薪资与档案已更新：{updated['salary']}，v{updated['version']}")

    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT old_salary, new_salary FROM salary_history
                WHERE emp_no = %s ORDER BY id
                """,
                (emp_no,),
            )
            history = cur.fetchall()
    finally:
        conn.close()
    pairs = [(float(row["old_salary"]), float(row["new_salary"])) for row in history]
    assert (0.0, 15000.0) in pairs and (15000.0, 16800.0) in pairs, pairs
    print(f"5. 薪资流水可追溯：{pairs}")

    delete_response = requests.post(
        f"{base}/api/employees/{emp_no}/delete",
        json={"version": new_version, "operator": "smoke-test"},
        timeout=15,
    )
    assert delete_response.status_code == 200, delete_response.text
    delete_version = delete_response.json()["version"]
    deleted = _wait_detail(
        base, emp_no, lambda body: body.get("item", {}).get("deleted") is True
    )["item"]
    assert deleted["status"] == "left", deleted
    print(f"6. 软删除完成：deleted={deleted['deleted']}，version={deleted['version']}")

    restore_response = requests.post(
        f"{base}/api/employees/{emp_no}/restore",
        json={"version": delete_version, "operator": "smoke-test"},
        timeout=15,
    )
    assert restore_response.status_code == 200, restore_response.text
    restored = _wait_detail(
        base, emp_no, lambda body: body.get("item", {}).get("deleted") is False
    )["item"]
    assert restored["status"] == "active", restored
    print(f"7. 恢复在职完成：deleted={restored['deleted']}，version={restored['version']}")

    # 并发冲突：用旧版本号再次修改应返回 409
    conflict = requests.put(
        f"{base}/api/employees/{emp_no}",
        json={"version": new_version, "salary": 20000},
        timeout=15,
    )
    assert conflict.status_code == 409, conflict.text
    print(f"8. 旧版本修改被拒绝：HTTP {conflict.status_code} {conflict.json()['error']}")

    print("PASS：新增、详情、调薪留痕、软删除、恢复、乐观锁全部通过")
    print(f"测试工号：{emp_no}")


if __name__ == "__main__":
    main()
