"""工号生成方案对比实验（A4 说明材料）。

对比：
  A. MySQL id_sequence 行锁（生产采用，和员工插入同事务）
  B. MongoDB id_counters $inc（仅实验，不与 MySQL 事务绑定）

运行：.venv\\Scripts\\python.exe -m src.scripts.emp_no_scheme_demo --count 200
"""
from __future__ import annotations

import argparse
import time

from pymongo import ReturnDocument

from ..db import get_mongo_db, mysql_connect, transaction


def _current_seq() -> int:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT seq FROM id_sequence WHERE name = 'emp_no'")
            row = cur.fetchone()
            return int(row["seq"]) if row else 0
    finally:
        conn.close()


def _benchmark_mysql(count: int) -> float:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO id_sequence (name, seq) VALUES ('emp_no_demo', 0)
                ON DUPLICATE KEY UPDATE seq = 0
                """
            )
        conn.commit()
    finally:
        conn.close()

    started = time.perf_counter()
    for _ in range(count):
        with transaction() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT seq FROM id_sequence WHERE name='emp_no_demo' FOR UPDATE")
                seq = int(cur.fetchone()["seq"]) + 1
                cur.execute("UPDATE id_sequence SET seq=%s WHERE name='emp_no_demo'", (seq,))
    elapsed = time.perf_counter() - started
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM id_sequence WHERE name='emp_no_demo'")
        conn.commit()
    finally:
        conn.close()
    return elapsed


def _benchmark_mongo(count: int, start_seq: int) -> float:
    coll = get_mongo_db()["id_counters"]
    coll.update_one({"_id": "emp_no_demo"}, {"$set": {"seq": start_seq}}, upsert=True)
    started = time.perf_counter()
    for _ in range(count):
        coll.find_one_and_update(
            {"_id": "emp_no_demo"},
            {"$inc": {"seq": 1}},
            return_document=ReturnDocument.AFTER,
        )
    elapsed = time.perf_counter() - started
    coll.delete_one({"_id": "emp_no_demo"})
    return elapsed


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=200)
    args = parser.parse_args()

    start_seq = _current_seq()
    # 保留“当前最大工号”的快照，明确标注仅用于方案对比
    get_mongo_db()["id_counters"].update_one(
        {"_id": "emp_no"},
        {"$set": {"seq": start_seq, "note": "仅方案对比，不作生产工号来源"}},
        upsert=True,
    )

    mysql_elapsed = _benchmark_mysql(args.count)
    mongo_elapsed = _benchmark_mongo(args.count, start_seq)

    print(f"工号分配 {args.count} 次：")
    print(
        f"  MySQL 行锁事务：{mysql_elapsed * 1000:.1f}ms，"
        f"{args.count / mysql_elapsed:.0f} 次/秒"
    )
    print(
        f"  MongoDB $inc ：{mongo_elapsed * 1000:.1f}ms，"
        f"{args.count / mongo_elapsed:.0f} 次/秒"
    )
    print(
        "结论：MongoDB 分配更快，但与员工插入不在同一事务，失败会产生工号空洞，"
        "且违反 A4；生产仍使用 MySQL id_sequence。"
    )


if __name__ == "__main__":
    main()
