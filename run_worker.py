"""独立 Outbox Worker 进程。

单 Worker：
  .venv\\Scripts\\python.exe run_worker.py
只处理一次积压：
  .venv\\Scripts\\python.exe run_worker.py --once
多 Worker 分片（同一工号固定落到同一分片，保证员工内顺序）：
  .venv\\Scripts\\python.exe run_worker.py --shards 4 --shard 0
"""
from __future__ import annotations

import argparse
import logging
import threading

from src.config import settings
from src.worker.projector import OutboxWorker


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    worker = OutboxWorker(shards=args.shards, shard=args.shard)
    if args.once:
        print(worker.process_available())
        return
    stop = threading.Event()
    try:
        worker.run_forever(stop)
    except KeyboardInterrupt:
        stop.set()
        print("Worker 已停止")


if __name__ == "__main__":
    main()
