# -*- encoding: utf-8 -*-
'''
file       : memory.py
Author     : zhizi
Date       : 2026-11-09 14:56:57
LastEditors: zhizi
LastEditTime: 2026-11-09 14:56:57
Description: 独立记忆索引 worker 命令行入口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import argparse
import signal
from threading import Event

from app.core.config import Settings
from app.core.database import create_database_engine, create_session_factory
from app.core.memory_runtime import MemoryRuntime
from app.services.memory_index_service import MemoryIndexWorker


def main() -> None:
    """启动串行持久 worker；--once 清理当前可领取任务后退出，不等待退避任务。"""
    parser = argparse.ArgumentParser(description="Qzone Memory 索引 worker")
    parser.add_argument("--once", action="store_true")
    arguments = parser.parse_args()
    settings = Settings()
    settings.prepare_runtime_directories()
    engine = create_database_engine(settings)
    runtime = MemoryRuntime(settings)
    worker = MemoryIndexWorker(
        create_session_factory(engine), settings, runtime.embedding, runtime.vector
    )
    stop = Event()

    def shutdown(_signal, _frame) -> None:
        """收到退出信号后完成当前任务并释放资源。"""
        stop.set()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    try:
        while not stop.is_set():
            processed = worker.run_once()
            if not processed:
                if arguments.once:
                    break
                stop.wait(2)
    finally:
        runtime.close()
        engine.dispose()


if __name__ == "__main__":
    main()
