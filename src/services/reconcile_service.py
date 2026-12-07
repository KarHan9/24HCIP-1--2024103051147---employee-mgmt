"""两库对账：只输出差异清单，不自动修复。"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from ..db import get_mongo_db, mysql_connect


def reconcile(example_limit: int = 50) -> dict:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT e.emp_no, e.name, e.dept_id, d.name AS dept_name,
                       e.salary, e.status, e.version
                FROM employees e JOIN departments d ON d.id = e.dept_id
                """
            )
            mysql_rows = cur.fetchall()
    finally:
        conn.close()

    mongo_docs = list(
        get_mongo_db()["employee_view"].find(
            {}, {"_id": 0, "emp_no": 1, "dept_id": 1, "salary": 1, "status": 1, "deleted": 1}
        )
    )
    mysql_map = {row["emp_no"]: row for row in mysql_rows}
    mongo_map = {doc["emp_no"]: doc for doc in mongo_docs}

    missing_in_mongo = sorted(set(mysql_map) - set(mongo_map))
    missing_in_mysql = sorted(set(mongo_map) - set(mysql_map))

    salary_diff = []
    status_diff = []
    dept_diff = []
    for emp_no in sorted(set(mysql_map) & set(mongo_map)):
        source = mysql_map[emp_no]
        derived = mongo_map[emp_no]
        if Decimal(str(source["salary"])) != Decimal(str(derived.get("salary", 0))).quantize(
            Decimal("0.01")
        ):
            salary_diff.append(
                {
                    "emp_no": emp_no,
                    "mysql": float(source["salary"]),
                    "mongodb": float(derived.get("salary", 0)),
                }
            )
        expected_deleted = source["status"] == "left"
        if derived.get("status") != source["status"] or bool(
            derived.get("deleted")
        ) != expected_deleted:
            status_diff.append(
                {
                    "emp_no": emp_no,
                    "mysql_status": source["status"],
                    "mongodb_status": derived.get("status"),
                    "mongodb_deleted": bool(derived.get("deleted")),
                }
            )
        if int(derived.get("dept_id", -1)) != int(source["dept_id"]):
            dept_diff.append(
                {
                    "emp_no": emp_no,
                    "mysql_dept": source["dept_name"],
                    "mongodb_dept_id": derived.get("dept_id"),
                }
            )

    def _head(items: list) -> list:
        return items[:example_limit]

    counts = {
        "mysql_rows": len(mysql_rows),
        "mongo_rows": len(mongo_docs),
        "missing_in_mongo": len(missing_in_mongo),
        "missing_in_mysql": len(missing_in_mysql),
        "salary_diff": len(salary_diff),
        "status_diff": len(status_diff),
        "dept_diff": len(dept_diff),
    }
    counts["total_diff"] = (
        counts["missing_in_mongo"]
        + counts["missing_in_mysql"]
        + counts["salary_diff"]
        + counts["status_diff"]
        + counts["dept_diff"]
    )
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "counts": counts,
        "examples": {
            "missing_in_mongo": _head(missing_in_mongo),
            "missing_in_mysql": _head(missing_in_mysql),
            "salary_diff": _head(salary_diff),
            "status_diff": _head(status_diff),
            "dept_diff": _head(dept_diff),
        },
    }
