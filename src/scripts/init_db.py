"""执行 sql/01_mysql_schema.sql 与 sql/02_seed.sql（可重复执行）。

运行：.venv\\Scripts\\python.exe -m src.scripts.init_db
"""
from __future__ import annotations

import re

from ..config import BASE_DIR, settings
from ..db import mysql_connect


def _split_sql(text: str) -> list[str]:
    # 去掉整行注释，再按分号切分（脚本中没有分号字符串）
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("--") or not stripped:
            continue
        lines.append(line)
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"/\*.*?\*/", "", cleaned, flags=re.S)
    return [part.strip() for part in cleaned.split(";") if part.strip()]


def run_sql_file(path) -> None:
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            for statement in _split_sql(path.read_text(encoding="utf-8")):
                cur.execute(statement)
        conn.commit()
    finally:
        conn.close()


def main() -> None:
    run_sql_file(BASE_DIR / "sql" / "01_mysql_schema.sql")
    run_sql_file(BASE_DIR / "sql" / "02_seed.sql")
    conn = mysql_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW TABLES")
            tables = [list(row.values())[0] for row in cur.fetchall()]
            cur.execute("SELECT id, name, manager FROM departments ORDER BY id")
            departments = cur.fetchall()
    finally:
        conn.close()
    print(f"MySQL 初始化完成，库：{settings.mysql_database}")
    print(f"表：{', '.join(tables)}")
    print(f"部门：{[(d['id'], d['name']) for d in departments]}")


if __name__ == "__main__":
    main()
