"""MongoDB 派生库集合与索引脚本。

运行：python sql/03_mongo_indexes.py
索引设计：
  employee_view: 工号唯一、部门+删除标记复合、姓名普通、在职状态组合、入职时间
  dept_stats:    部门唯一
  audit_log:     事件号唯一（重复投递不重复审计）、时间 TTL、工号+时间
  sync_metrics:  时间 TTL、工号
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pymongo import ASCENDING, DESCENDING, MongoClient  # noqa: E402

from src.config import settings  # noqa: E402


def main() -> None:
    client = MongoClient(settings.mongo_uri, serverSelectionTimeoutMS=3000)
    db = client[settings.mongo_db]

    # 显式创建集合，避免首次写入时才创建
    existing = set(db.list_collection_names())
    for name in ("employee_view", "dept_stats", "audit_log", "id_counters", "sync_metrics"):
        if name not in existing:
            db.create_collection(name)

    employee_view = db["employee_view"]
    employee_view.create_index([("emp_no", ASCENDING)], unique=True, name="uk_emp_no")
    employee_view.create_index(
        [("dept_id", ASCENDING), ("deleted", ASCENDING)], name="idx_dept_deleted"
    )
    employee_view.create_index([("name", ASCENDING)], name="idx_name")
    employee_view.create_index(
        [("deleted", ASCENDING), ("status", ASCENDING), ("dept_id", ASCENDING)],
        name="idx_deleted_status_dept",
    )
    employee_view.create_index(
        [("deleted", ASCENDING), ("emp_no", ASCENDING)], name="idx_deleted_emp_no"
    )
    employee_view.create_index([("hire_date", ASCENDING)], name="idx_hire_date")
    employee_view.create_index([("updated_at", DESCENDING)], name="idx_updated_at")

    dept_stats = db["dept_stats"]
    dept_stats.create_index([("dept_id", ASCENDING)], unique=True, name="uk_dept_id")

    audit_log = db["audit_log"]
    audit_log.create_index([("event_id", ASCENDING)], unique=True, name="uk_audit_event")
    audit_log.create_index(
        [("ts", ASCENDING)], name="ttl_audit_ts", expireAfterSeconds=90 * 24 * 3600
    )
    audit_log.create_index([("emp_no", ASCENDING), ("ts", DESCENDING)], name="idx_emp_ts")

    sync_metrics = db["sync_metrics"]
    sync_metrics.create_index(
        [("created_at", ASCENDING)], name="ttl_metric", expireAfterSeconds=30 * 24 * 3600
    )
    sync_metrics.create_index([("emp_no", ASCENDING)], name="idx_metric_emp")

    print("MongoDB 集合与索引创建完成：")
    for coll in ("employee_view", "dept_stats", "audit_log", "id_counters", "sync_metrics"):
        print(f"  {coll}: {db[coll].index_information()}")
    client.close()


if __name__ == "__main__":
    main()
