"""读侧：列表、详情、审计日志全部优先读 MongoDB 派生库；未命中时回源 MySQL。"""
from __future__ import annotations

from datetime import date
from typing import Any

from pymongo.errors import PyMongoError

from ..db import get_mongo_db, mysql_connect
from ..errors import NotFoundError
from .employee_service import _snapshot, get_employee_master, list_salary_history

SORT_FIELDS = {"emp_no", "hire_date", "salary", "name", "updated_at"}


def _filter(dept_id: int | None, hire_from: date | None, hire_to: date | None) -> dict:
    query: dict[str, Any] = {"deleted": False}
    if dept_id:
        query["dept_id"] = int(dept_id)
    if hire_from or hire_to:
        rng: dict[str, str] = {}
        if hire_from:
            rng["$gte"] = hire_from.isoformat()
        if hire_to:
            rng["$lte"] = hire_to.isoformat()
        query["hire_date"] = rng
    return query


def _mysql_list(
    dept_id: int | None,
    hire_from: date | None,
    hire_to: date | None,
    page: int,
    size: int,
    sort_field: str,
    descending: bool,
) -> dict:
    where = ["1 = 1"]
    params: list[Any] = []
    if dept_id:
        where.append("e.dept_id = %s")
        params.append(int(dept_id))
    if hire_from:
        where.append("e.hire_date >= %s")
        params.append(hire_from)
    if hire_to:
        where.append("e.hire_date <= %s")
        params.append(hire_to)
    where_sql = " AND ".join(where)
    order = "DESC" if descending else "ASC"
    # 只允许白名单字段拼接，避免注入
    sort_column = {
        "emp_no": "e.emp_no",
        "hire_date": "e.hire_date",
        "salary": "e.salary",
        "name": "e.name",
        "updated_at": "e.updated_at",
    }.get(sort_field, "e.emp_no")

    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) AS total FROM employees e WHERE {where_sql}", params)
            total = int(cur.fetchone()["total"])
            cur.execute(
                f"""
                SELECT e.*, d.name AS dept_name
                FROM employees e JOIN departments d ON d.id = e.dept_id
                WHERE {where_sql}
                ORDER BY {sort_column} {order}
                LIMIT %s OFFSET %s
                """,
                params + [size, (page - 1) * size],
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    return {
        "items": [_snapshot(row) for row in rows],
        "total": total,
        "page": page,
        "size": size,
        "source": "mysql-fallback",
        "stale": True,
    }


def list_employees(
    *,
    dept_id: int | None = None,
    hire_from: date | None = None,
    hire_to: date | None = None,
    page: int = 1,
    size: int = 20,
    sort_field: str = "emp_no",
    descending: bool = False,
) -> dict:
    page = max(1, page)
    size = min(max(1, size), 100)
    sort_field = sort_field if sort_field in SORT_FIELDS else "emp_no"
    query = _filter(dept_id, hire_from, hire_to)

    try:
        coll = get_mongo_db()["employee_view"]
        total = coll.count_documents(query)
        cursor = (
            coll.find(query, {"_id": 0})
            .sort(sort_field, -1 if descending else 1)
            .skip((page - 1) * size)
            .limit(size)
        )
        items = list(cursor)
        if total == 0:
            fallback = _mysql_list(
                dept_id, hire_from, hire_to, page, size, sort_field, descending
            )
            if fallback["total"] > 0:
                return fallback
        return {
            "items": items,
            "total": total,
            "page": page,
            "size": size,
            "source": "mongodb",
            "stale": False,
        }
    except PyMongoError:
        return _mysql_list(dept_id, hire_from, hire_to, page, size, sort_field, descending)


def get_employee_detail(emp_no: str) -> tuple[dict, str]:
    try:
        doc = get_mongo_db()["employee_view"].find_one({"emp_no": emp_no}, {"_id": 0})
        if doc:
            return doc, "mongodb"
    except PyMongoError:
        pass
    master = get_employee_master(emp_no)
    if not master:
        raise NotFoundError("员工不存在")
    return master, "mysql-fallback"


def get_salary_history(emp_no: str) -> list[dict]:
    return list_salary_history(emp_no)


def list_audit_logs(emp_no: str | None = None, limit: int = 200) -> list[dict]:
    limit = min(max(1, limit), 500)
    query = {"emp_no": emp_no} if emp_no else {}
    try:
        cursor = (
            get_mongo_db()["audit_log"]
            .find(query, {"_id": 0})
            .sort("ts", -1)
            .limit(limit)
        )
        return list(cursor)
    except PyMongoError:
        return []
