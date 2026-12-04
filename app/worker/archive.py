# -*- encoding: utf-8 -*-
'''
file       : archive.py
Author     : zhizi
Date       : 2026-11-18 16:56:07
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 独立持久归档 worker 命令行入口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import argparse
import signal
from threading import Event

from app.core.config import Settings
from app.core.database import create_database_engine, create_session_factory
from app.services.archive_worker import ArchiveWorker
from packages.adapters.qzone.session_bridge import BridgeSessionProvider


def main() -> None:
    """启动无模型依赖的串行归档 worker，退出后保留任务与成功文件。"""
    parser = argparse.ArgumentParser(description="Qzone Memory 持久归档 worker")
    parser.add_argument("--once", action="store_true")
    arguments = parser.parse_args()
    settings = Settings()
    settings.prepare_runtime_directories()
    engine = create_database_engine(settings)
    stop = Event()

    def shutdown(_signal, _frame):
        """请求在下一安全检查点退出，不中断已提交资产。"""
        stop.set()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    worker = ArchiveWorker(
        create_session_factory(engine),
        settings,
        BridgeSessionProvider(settings.database_path),
        stop=stop,
    )
    try:
        while not stop.is_set():
            if not worker.run_once():
                if arguments.once:
                    break
                stop.wait(1)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
