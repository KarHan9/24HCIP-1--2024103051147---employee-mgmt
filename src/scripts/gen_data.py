"""生成演示/压测数据：写入 MySQL 权威库并产生 Outbox 事件，再投影到 MongoDB。

示例：
  .venv\\Scripts\\python.exe -m src.scripts.gen_data --count 10000
  .venv\\Scripts\\python.exe -m src.scripts.gen_data --count 10000 --no-project
"""
from __future__ import annotations

import argparse
import json
import random
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal

from ..db import mysql_connect, transaction
from ..services.report_service import sync_latency_stats
from ..worker.projector import OutboxWorker

SURNAMES = "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
GIVEN = ["伟", "芳", "娜", "敏", "静", "强", "磊", "洋", "艳", "勇", "军", "杰", "娟", "涛", "明", "超", "秀英", "霞", "平", "刚"]
SKILLS = ["Python", "Java", "SQL", "Spark", "Hive", "MongoDB", "Redis", "Linux", "数据分析", "项目管理"]
LEVELS = ["了解", "熟练", "精通"]
PROJECTS = ["客户画像平台", "实时数仓建设", "报表自动化", "用户增长分析", "数据治理"]
ROLES = ["开发", "数据分析", "项目负责人", "测试"]
CERTIFICATES = ["PMP", "软考中级", "AWS 认证", "阿里云大数据认证", "CET-6"]


def _reserve_sequence(count: int) -> int:
    with transaction() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT seq FROM id_sequence WHERE name = 'emp_no' FOR UPDATE")
            row = cur.fetchone()
            if not row:
                raise RuntimeError("工号序列未初始化，请先执行 sql/02_seed.sql")
            start = int(row["seq"]) + 1
            cur.execute(
                "UPDATE id_sequence SET seq = %s WHERE name = 'emp_no'", (start + count - 1,)
            )
    return start


def _random_profile(rng: random.Random) -> dict:
    skills = [
        {"name": name, "level": rng.choice(LEVELS)}
        for name in rng.sample(SKILLS, rng.randint(1, 4))
    ]
    projects = [
        {
            "name": rng.choice(PROJECTS),
            "role": rng.choice(ROLES),
            "description": "参与需求分析、数据处理与上线支持",
        }
        for _ in range(rng.randint(0, 2))
    ]
    certificates = [
        {
            "name": rng.choice(CERTIFICATES),
            "issuer": "行业认证机构",
            "issued_date": f"20{rng.randint(18, 25)}-0{rng.randint(1, 9)}",
        }
        for _ in range(rng.randint(0, 2))
    ]
    return {"skills": skills, "projects": projects, "certificates": certificates}


def generate(count: int, batch_size: int, project: bool) -> None:
    rng = random.Random(20261207)
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name FROM departments ORDER BY id")
            departments = cur.fetchall()
    finally:
        conn.close()
    if not departments:
        raise SystemExit("部门表为空，请先执行 sql/02_seed.sql")

    start_seq = _reserve_sequence(count)
    worker = OutboxWorker()
    today = date.today()
    created = 0

    for offset in range(0, count, batch_size):
        batch_count = min(batch_size, count - offset)
        now = datetime.now()
        updated_at = now.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
        employees = []
        histories = []
        events = []
        for i in range(batch_count):
            seq = start_seq + offset + i
            emp_no = f"EMP{seq:06d}"
            name = f"{SURNAMES[seq % len(SURNAMES)]}{GIVEN[seq % len(GIVEN)]}{seq:04d}"
            dept = departments[seq % len(departments)]
            salary = Decimal(rng.randint(6000, 40000)) + Decimal(rng.choice(["0.00", "0.50"]))
            hire_date = date(2010, 1, 1) + timedelta(days=rng.randint(0, (today - date(2010, 1, 1)).days))
            profile = _random_profile(rng)
            profile_json = json.dumps(profile, ensure_ascii=False)
            version = 1

            employees.append(
                (emp_no, name, dept["id"], salary, hire_date, "active", version, profile_json, now)
            )
            histories.append((emp_no, Decimal("0.00"), salary, now, "seed"))
            after = {
                "emp_no": emp_no,
                "name": name,
                "dept_id": int(dept["id"]),
                "dept_name": dept["name"],
                "salary": float(salary),
                "hire_date": hire_date.isoformat(),
                "status": "active",
                "deleted": False,
                "version": version,
                "updated_at": updated_at,
                "profile": profile,
            }
            payload = {
                "action": "CREATE",
                "before": None,
                "after": after,
                "operator": "seed",
            }
            events.append(
                (
                    str(uuid.uuid4()),
                    emp_no,
                    "EMPLOYEE_CREATED",
                    json.dumps(payload, ensure_ascii=False),
                    "pending",
                )
            )

        with transaction() as conn:
            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO employees
                        (emp_no, name, dept_id, salary, hire_date, status, version, profile, updated_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    employees,
                )
                cur.executemany(
                    """
                    INSERT INTO salary_history (emp_no, old_salary, new_salary, changed_at, operator)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    histories,
                )
                cur.executemany(
                    """
                    INSERT INTO outbox_events (event_id, aggregate_id, event_type, payload, status)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    events,
                )
        created += batch_count
        print(f"已写入 {created}/{count} 条员工与事件", flush=True)

        if project:
            result = worker.process_available()
            if result["failed"]:
                print(f"警告：本批有 {result['failed']} 条事件失败", flush=True)

    print(f"生成完成：{count} 名员工，起始工号 EMP{start_seq:06d}")
    if project:
        print("同步延迟：", sync_latency_stats())
        from ..db import get_mongo_db

        print("MongoDB employee_view 文档数：", get_mongo_db()["employee_view"].count_documents({}))
    else:
        print("未投影，可运行：.venv\\Scripts\\python.exe run_worker.py")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=10000)
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--no-project", action="store_true")
    args = parser.parse_args()
    generate(args.count, args.batch_size, not args.no_project)


if __name__ == "__main__":
    main()
