"""员工写侧：所有写入只发生在 MySQL，并在同一本地事务内写 Outbox。"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..db import mysql_connect, transaction
from ..errors import ConflictError, NotFoundError, ValidationError
from .validation import (
    as_date,
    as_decimal,
    as_int,
    as_text,
    empty_profile,
    load_profile,
    normalize_certificates,
    normalize_projects,
    normalize_skills,
    reject_unknown,
)

SALARY_MIN = Decimal("0.00")
SALARY_MAX = Decimal("99999999.99")

CREATE_FIELDS = {
    "name",
    "dept_id",
    "salary",
    "hire_date",
    "skills",
    "projects",
    "certificates",
    "operator",
}
UPDATE_FIELDS = CREATE_FIELDS | {"version"}
PROFILE_FIELDS = ("skills", "projects", "certificates")


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]


def _profile_json(profile: dict) -> str:
    return json.dumps(profile, ensure_ascii=False)


def _snapshot(row: dict) -> dict:
    profile = load_profile(row.get("profile"))
    return {
        "emp_no": row["emp_no"],
        "name": row["name"],
        "dept_id": int(row["dept_id"]),
        "dept_name": row.get("dept_name", ""),
        "salary": float(row["salary"]),
        "hire_date": row["hire_date"].isoformat()
        if isinstance(row["hire_date"], date)
        else str(row["hire_date"]),
        "status": row["status"],
        "deleted": row["status"] == "left",
        "version": int(row["version"]),
        "updated_at": _iso(row["updated_at"]) if isinstance(row["updated_at"], datetime) else str(row["updated_at"]),
        "profile": profile,
    }


def _insert_outbox(cur, emp_no: str, event_type: str, payload: dict) -> str:
    event_id = str(uuid.uuid4())
    cur.execute(
        """
        INSERT INTO outbox_events (event_id, aggregate_id, event_type, payload, status)
        VALUES (%s, %s, %s, %s, 'pending')
        """,
        (event_id, emp_no, event_type, json.dumps(payload, ensure_ascii=False)),
    )
    return event_id


def _next_emp_no(cur) -> str:
    cur.execute("SELECT seq FROM id_sequence WHERE name = 'emp_no' FOR UPDATE")
    row = cur.fetchone()
    if not row:
        raise RuntimeError("工号序列未初始化，请先执行 sql/02_seed.sql")
    seq = int(row["seq"]) + 1
    cur.execute("UPDATE id_sequence SET seq = %s WHERE name = 'emp_no'", (seq,))
    return f"EMP{seq:06d}"


def _get_dept(cur, dept_id: int) -> dict:
    cur.execute("SELECT id, name FROM departments WHERE id = %s", (dept_id,))
    dept = cur.fetchone()
    if not dept:
        raise ValidationError("部门不存在")
    return dept


def list_departments() -> list[dict]:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name, manager FROM departments ORDER BY id")
            return list(cur.fetchall())
    finally:
        conn.close()


def create_employee(data: dict[str, Any]) -> dict:
    reject_unknown(data, CREATE_FIELDS)
    name = as_text(data.get("name"), "姓名", max_len=64)
    dept_id = as_int(data.get("dept_id"), "部门")
    salary = as_decimal(data.get("salary"), "薪资", minimum=SALARY_MIN, maximum=SALARY_MAX)
    hire_date = as_date(data.get("hire_date"), "入职时间")
    skills = normalize_skills(data.get("skills", []))
    projects = normalize_projects(data.get("projects", []))
    certificates = normalize_certificates(data.get("certificates", []))
    operator = as_text(data.get("operator"), "操作人", max_len=64, required=False) or "admin"
    profile = {"skills": skills, "projects": projects, "certificates": certificates}

    with transaction() as conn:
        cur = conn.cursor()
        dept = _get_dept(cur, dept_id)
        emp_no = _next_emp_no(cur)
        now = datetime.now()
        cur.execute(
            """
            INSERT INTO employees
                (emp_no, name, dept_id, salary, hire_date, status, version, profile, updated_at)
            VALUES (%s, %s, %s, %s, %s, 'active', 1, %s, %s)
            """,
            (emp_no, name, dept_id, salary, hire_date, _profile_json(profile), now),
        )
        # 初始薪资也留一条流水，保证“薪资每次变更可追溯”
        cur.execute(
            """
            INSERT INTO salary_history (emp_no, old_salary, new_salary, changed_at, operator)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (emp_no, Decimal("0.00"), salary, now, operator),
        )
        after = {
            "emp_no": emp_no,
            "name": name,
            "dept_id": dept_id,
            "dept_name": dept["name"],
            "salary": float(salary),
            "hire_date": hire_date.isoformat(),
            "status": "active",
            "deleted": False,
            "version": 1,
            "updated_at": _iso(now),
            "profile": profile,
        }
        _insert_outbox(
            cur,
            emp_no,
            "EMPLOYEE_CREATED",
            {"action": "CREATE", "before": None, "after": after, "operator": operator},
        )
    return {"emp_no": emp_no, "version": 1}


def update_employee(emp_no: str, data: dict[str, Any]) -> dict:
    reject_unknown(data, UPDATE_FIELDS)
    if "version" not in data:
        raise ValidationError("缺少 version，无法进行并发控制")
    expected_version = as_int(data.get("version"), "version")
    operator = as_text(data.get("operator"), "操作人", max_len=64, required=False) or "admin"

    with transaction() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT e.*, d.name AS dept_name
            FROM employees e JOIN departments d ON d.id = e.dept_id
            WHERE e.emp_no = %s
            FOR UPDATE
            """,
            (emp_no,),
        )
        current = cur.fetchone()
        if not current:
            raise NotFoundError("员工不存在")
        if int(current["version"]) != expected_version:
            raise ConflictError(
                f"数据已被他人修改（当前版本 {current['version']}，提交版本 {expected_version}），请刷新后重试"
            )

        before = _snapshot(current)
        profile = empty_profile()
        profile.update(load_profile(current.get("profile")))

        name = (
            as_text(data.get("name"), "姓名", max_len=64)
            if "name" in data
            else current["name"]
        )
        if "dept_id" in data:
            dept_id = as_int(data.get("dept_id"), "部门")
            dept = _get_dept(cur, dept_id)
        else:
            dept_id = int(current["dept_id"])
            dept = {"id": dept_id, "name": current["dept_name"]}
        salary = (
            as_decimal(data.get("salary"), "薪资", minimum=SALARY_MIN, maximum=SALARY_MAX)
            if "salary" in data
            else Decimal(str(current["salary"]))
        )
        hire_date = (
            as_date(data.get("hire_date"), "入职时间")
            if "hire_date" in data
            else current["hire_date"]
        )
        if "skills" in data:
            profile["skills"] = normalize_skills(data.get("skills"))
        if "projects" in data:
            profile["projects"] = normalize_projects(data.get("projects"))
        if "certificates" in data:
            profile["certificates"] = normalize_certificates(data.get("certificates"))

        new_version = int(current["version"]) + 1
        now = datetime.now()
        cur.execute(
            """
            UPDATE employees
            SET name = %s, dept_id = %s, salary = %s, hire_date = %s,
                version = %s, profile = %s, updated_at = %s
            WHERE emp_no = %s
            """,
            (
                name,
                dept_id,
                salary,
                hire_date,
                new_version,
                _profile_json(profile),
                now,
                emp_no,
            ),
        )
        if salary != Decimal(str(current["salary"])):
            cur.execute(
                """
                INSERT INTO salary_history (emp_no, old_salary, new_salary, changed_at, operator)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (emp_no, current["salary"], salary, now, operator),
            )

        after = {
            "emp_no": emp_no,
            "name": name,
            "dept_id": dept_id,
            "dept_name": dept["name"],
            "salary": float(salary),
            "hire_date": hire_date.isoformat(),
            "status": current["status"],
            "deleted": current["status"] == "left",
            "version": new_version,
            "updated_at": _iso(now),
            "profile": profile,
        }
        _insert_outbox(
            cur,
            emp_no,
            "EMPLOYEE_UPDATED",
            {"action": "UPDATE", "before": before, "after": after, "operator": operator},
        )
    return {"emp_no": emp_no, "version": new_version}


def change_status(
    emp_no: str, expected_version: int, target_status: str, operator: str = "admin"
) -> dict:
    if target_status not in {"active", "left"}:
        raise ValidationError("非法状态")
    with transaction() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT e.*, d.name AS dept_name
            FROM employees e JOIN departments d ON d.id = e.dept_id
            WHERE e.emp_no = %s
            FOR UPDATE
            """,
            (emp_no,),
        )
        current = cur.fetchone()
        if not current:
            raise NotFoundError("员工不存在")
        if int(current["version"]) != int(expected_version):
            raise ConflictError(
                f"数据已被他人修改（当前版本 {current['version']}，提交版本 {expected_version}），请刷新后重试"
            )
        if current["status"] == target_status:
            return {"emp_no": emp_no, "changed": False, "version": int(current["version"])}

        before = _snapshot(current)
        new_version = int(current["version"]) + 1
        now = datetime.now()
        cur.execute(
            "UPDATE employees SET status = %s, version = %s, updated_at = %s WHERE emp_no = %s",
            (target_status, new_version, now, emp_no),
        )
        after = dict(before)
        after.update(
            {
                "status": target_status,
                "deleted": target_status == "left",
                "version": new_version,
                "updated_at": _iso(now),
            }
        )
        event_type = "EMPLOYEE_LEFT" if target_status == "left" else "EMPLOYEE_RESTORED"
        action = "LEFT" if target_status == "left" else "RESTORED"
        _insert_outbox(
            cur,
            emp_no,
            event_type,
            {"action": action, "before": before, "after": after, "operator": operator},
        )
    return {"emp_no": emp_no, "changed": True, "version": new_version}


def get_employee_master(emp_no: str) -> dict | None:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT e.*, d.name AS dept_name
                FROM employees e JOIN departments d ON d.id = e.dept_id
                WHERE e.emp_no = %s
                """,
                (emp_no,),
            )
            row = cur.fetchone()
    finally:
        conn.close()
    return _snapshot(row) if row else None


def list_salary_history(emp_no: str, limit: int = 100) -> list[dict]:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, old_salary, new_salary, changed_at, operator
                FROM salary_history
                WHERE emp_no = %s
                ORDER BY changed_at DESC, id DESC
                LIMIT %s
                """,
                (emp_no, limit),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    return [
        {
            "id": row["id"],
            "old_salary": float(row["old_salary"]),
            "new_salary": float(row["new_salary"]),
            "changed_at": _iso(row["changed_at"]),
            "operator": row["operator"],
        }
        for row in rows
    ]
