# -*- encoding: utf-8 -*-
'''
file       : milvus_lite.py
Author     : zhizi
Date       : 2026-11-09 14:59:46
LastEditors: zhizi
LastEditTime: 2026-11-09 14:59:46
Description: 本机回环监听的独立 Milvus Lite gRPC 服务入口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import signal
from threading import Event
from urllib.parse import urlparse

from app.core.config import Settings


def main() -> None:
    """运行 Lite 服务供 API 和 worker 共享；Lite 不支持服务端认证，仅限回环。"""
    from milvus_lite.server import Server

    settings = Settings()
    parsed = urlparse(settings.milvus_uri)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.port:
        raise SystemExit("Milvus Lite 只能监听本机回环地址；远程请部署启用认证的 Standalone")
    folder = settings.data_dir / "milvus-lite"
    folder.mkdir(parents=True, exist_ok=True)
    stop = Event()

    def shutdown(_signal, _frame) -> None:
        """收到退出信号后关闭服务并释放数据库文件锁。"""
        stop.set()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    server = Server(str((folder / "memory.db").resolve()), address=f"127.0.0.1:{parsed.port}")
    if not server.init() or not server.start():
        raise SystemExit("Milvus Lite 启动失败，请检查端口和文件锁")
    try:
        while not stop.wait(30):
            pass
    finally:
        server.stop()


if __name__ == "__main__":
    main()
