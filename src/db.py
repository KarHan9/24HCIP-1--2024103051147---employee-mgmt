"""数据库连接：MySQL 每次请求独立连接（事务边界清晰），MongoDB 复用客户端。"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import pymysql
from pymongo import MongoClient
from pymongo.database import Database

from .config import settings

_mongo_client: MongoClient | None = None


def mysql_connect(
    *,
    database: str | None = None,
    user: str | None = None,
    password: str | None = None,
    autocommit: bool = False,
) -> pymysql.connections.Connection:
    """创建 MySQL 连接。默认连接应用库与应用账号。"""
    kwargs = {
        "host": settings.mysql_host,
        "port": settings.mysql_port,
        "user": user or settings.mysql_user,
        "password": (settings.mysql_password if password is None else password),
        "charset": "utf8mb4",
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": autocommit,
    }
    if database is not False:
        kwargs["database"] = database or settings.mysql_database
    return pymysql.connect(**kwargs)


@contextmanager
def transaction() -> Iterator[pymysql.connections.Connection]:
    """MySQL 本地事务：成功提交，异常回滚，最终关闭连接。"""
    conn = mysql_connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_mongo_client() -> MongoClient:
    global _mongo_client
    if _mongo_client is None:
        _mongo_client = MongoClient(
            settings.mongo_uri,
            serverSelectionTimeoutMS=3000,
            tz_aware=False,
        )
    return _mongo_client


def get_mongo_db() -> Database:
    return get_mongo_client()[settings.mongo_db]


def mongo_collections() -> dict:
    db = get_mongo_db()
    return {
        "employee_view": db["employee_view"],
        "dept_stats": db["dept_stats"],
        "audit_log": db["audit_log"],
        "id_counters": db["id_counters"],
        "sync_metrics": db["sync_metrics"],
    }


def ping_mysql() -> bool:
    try:
        conn = mysql_connect()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
            return True
        finally:
            conn.close()
    except Exception:
        return False


def ping_mongo() -> bool:
    try:
        get_mongo_client().admin.command("ping")
        return True
    except Exception:
        return False
