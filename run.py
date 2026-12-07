"""启动 Web 应用（开发演示默认同时启动进程内 Outbox Worker）。

运行：.venv\\Scripts\\python.exe run.py
"""
from __future__ import annotations

import logging

from src.app import create_app
from src.config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

app = create_app()

if __name__ == "__main__":
    print(f"员工信息管理系统启动：http://{settings.flask_host}:{settings.flask_port}")
    print(
        "写侧 MySQL / 读侧 MongoDB / 内嵌 Worker："
        f"{'开启' if settings.enable_inline_worker else '关闭'}"
    )
    app.run(
        host=settings.flask_host,
        port=settings.flask_port,
        debug=False,
        threaded=True,
        use_reloader=False,
    )
