"""集中读取环境配置。真实口令只放在本地 .env，.env 已被 .gitignore 忽略。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _as_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    mysql_host: str = os.getenv("MYSQL_HOST", "127.0.0.1")
    mysql_port: int = int(os.getenv("MYSQL_PORT", "3306"))
    mysql_user: str = os.getenv("MYSQL_USER", "emp_app")
    mysql_password: str = os.getenv("MYSQL_PASSWORD", "")
    mysql_database: str = os.getenv("MYSQL_DATABASE", "employee_mgmt")

    mysql_root_user: str = os.getenv("MYSQL_ROOT_USER", "root")
    mysql_root_password: str = os.getenv("MYSQL_ROOT_PASSWORD", "")

    mongo_uri: str = os.getenv("MONGO_URI", "mongodb://127.0.0.1:27017")
    mongo_db: str = os.getenv("MONGO_DB", "employee_mgmt")

    secret_key: str = os.getenv("SECRET_KEY", "dev-only-secret")
    flask_host: str = os.getenv("FLASK_HOST", "127.0.0.1")
    flask_port: int = int(os.getenv("FLASK_PORT", "5000"))

    enable_inline_worker: bool = _as_bool("ENABLE_INLINE_WORKER", True)
    outbox_max_retry: int = int(os.getenv("OUTBOX_MAX_RETRY", "3"))
    worker_batch_size: int = int(os.getenv("WORKER_BATCH_SIZE", "200"))
    worker_poll_interval: float = float(os.getenv("WORKER_POLL_INTERVAL", "0.2"))


settings = Settings()
