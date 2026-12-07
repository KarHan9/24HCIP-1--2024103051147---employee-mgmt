"""首次初始化：创建数据库、应用账号，然后执行建表、种子与 MongoDB 索引。

运行：.venv\\Scripts\\python.exe -m src.scripts.bootstrap_db
需要 .env 中的 MYSQL_ROOT_USER / MYSQL_ROOT_PASSWORD。
"""
from __future__ import annotations

import subprocess
import sys

from ..config import BASE_DIR, settings
from ..db import mysql_connect

APP_USER = settings.mysql_user
APP_PASSWORD = settings.mysql_password
DATABASE = settings.mysql_database


def bootstrap() -> None:
    if not APP_PASSWORD:
        raise SystemExit("MYSQL_PASSWORD 未配置，无法创建应用账号")
    hosts = ["localhost", "127.0.0.1"]
    statements = [
        f"CREATE DATABASE IF NOT EXISTS `{DATABASE}` "
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    ]
    for host in hosts:
        statements.append(
            f"CREATE USER IF NOT EXISTS '{APP_USER}'@'{host}' IDENTIFIED BY %s"
        )
        statements.append(f"ALTER USER '{APP_USER}'@'{host}' IDENTIFIED BY %s")
        statements.append(
            f"GRANT ALL PRIVILEGES ON `{DATABASE}`.* TO '{APP_USER}'@'{host}'"
        )
    statements.append("FLUSH PRIVILEGES")
    # 密码通过参数绑定传入，避免拼进 SQL 文本
    _execute_root_with_params(statements)
    print(f"数据库 {DATABASE} 与账号 {APP_USER} 初始化完成")


def _execute_root_with_params(statements: list[str]) -> None:
    conn = mysql_connect(
        database=False,
        user=settings.mysql_root_user,
        password=settings.mysql_root_password,
    )
    try:
        with conn.cursor() as cur:
            for sql in statements:
                if "IDENTIFIED BY %s" in sql:
                    cur.execute(sql, (APP_PASSWORD,))
                else:
                    cur.execute(sql)
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    bootstrap()
    subprocess.run(
        [sys.executable, "-m", "src.scripts.init_db"],
        check=True,
        cwd=str(BASE_DIR),
    )
    subprocess.run(
        [sys.executable, str(BASE_DIR / "sql" / "03_mongo_indexes.py")],
        check=True,
        cwd=str(BASE_DIR),
    )
    print("全部初始化完成，可运行：.venv\\Scripts\\python.exe run.py")
