"""派生库重建（人工运维工具）：从 MySQL 权威库全量重建 employee_view 与 dept_stats。

对账只报告不修复；确需修复时由管理员显式执行本脚本，页面与 Worker 不会自动调用。
运行：.venv\\Scripts\\python.exe -m src.scripts.rebuild_projection
"""
from __future__ import annotations

from datetime import datetime

from ..db import get_mongo_db, mysql_connect
from ..services.employee_service import _snapshot
from ..worker.projector import OutboxWorker


def main() -> None:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT e.*, d.name AS dept_name
                FROM employees e JOIN departments d ON d.id = e.dept_id
                ORDER BY e.emp_no
                """
            )
            rows = cur.fetchall()
    finally:
        conn.close()

    docs = [_snapshot(row) for row in rows]
    db = get_mongo_db()
    view = db["employee_view"]
    view.delete_many({})
    if docs:
        view.insert_many(docs, ordered=False)

    worker = OutboxWorker()
    worker.refresh_dept_stats()
    print(
        f"派生库重建完成：employee_view {view.count_documents({})} 条，"
        f"dept_stats {db['dept_stats'].count_documents({})} 条，"
        f"时间 {datetime.now():%Y-%m-%d %H:%M:%S}"
    )


if __name__ == "__main__":
    main()
