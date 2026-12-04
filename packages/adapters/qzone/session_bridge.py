# -*- encoding: utf-8 -*-
'''
file       : session_bridge.py
Author     : zhizi
Date       : 2026-11-18 16:51:39
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 仅通过本机私有 Unix socket 传递临时会话的进程间适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import hashlib
import json
import os
import re
import socket
import socketserver
from collections.abc import Callable
from pathlib import Path
from threading import Thread

from packages.adapters.qzone.auth import QZoneCredentials


class SessionUnavailable(RuntimeError):
    """表示本机 API 会话服务不可用或所选账号已退出。"""


def bridge_path(database_path: Path) -> Path:
    """使用短散列路径规避 macOS Unix socket 路径长度限制。"""
    digest = hashlib.sha256(str(database_path.resolve()).encode()).hexdigest()[:32]
    return Path(f"/tmp/qzm-session-{os.getuid()}") / (digest + ".sock")


class SessionBridge:
    """在 API 生命周期内提供只读会话，凭据不进入磁盘或公开 HTTP 接口。"""

    def __init__(self, database_path: Path, get_session: Callable[[str], QZoneCredentials]):
        """注入数据库身份与当前进程的会话获取函数。"""
        self.path = bridge_path(database_path)
        self.get_session = get_session
        self.server = None
        self.thread = None

    def start(self) -> None:
        """创建仅当前用户可访问的 socket，拒绝覆盖仍在服务的同库实例。"""
        folder = self.path.parent
        folder.mkdir(mode=0o700, exist_ok=True)
        if folder.is_symlink() or folder.stat().st_uid != os.getuid():
            raise SessionUnavailable("会话通信目录不可用")
        folder.chmod(0o700)
        if self.path.exists():
            with socket.socket(socket.AF_UNIX) as probe:
                try:
                    probe.connect(str(self.path))
                except (ConnectionRefusedError, FileNotFoundError):
                    self.path.unlink(missing_ok=True)
                else:
                    raise SessionUnavailable("已有 API 正在提供该数据库的会话")
        get_session = self.get_session

        class Handler(socketserver.StreamRequestHandler):
            """处理固定长度的账号请求，不接受可执行序列化对象。"""

            def handle(self) -> None:
                """仅对有效账号返回临时 Cookie，所有错误均不返回内部异常。"""
                self.request.settimeout(2)
                result = {"available": False}
                try:
                    data = self.rfile.readline(128)
                    uin = json.loads(data).get("uin", "")
                    if isinstance(uin, str) and re.fullmatch(r"[0-9]{1,32}", uin):
                        credentials = get_session(uin)
                        result = {"available": True, "cookie": credentials.cookie_header}
                except (ValueError, TypeError, AttributeError, OSError):
                    pass
                try:
                    self.wfile.write(json.dumps(result).encode() + b"\n")
                except OSError:
                    pass

        class Server(socketserver.UnixStreamServer):
            """屏蔽协议错误的底层 traceback，避免把请求内容写入日志。"""

            def handle_error(self, request, client_address) -> None:
                """协议错误只关闭连接。"""

        self.server = Server(str(self.path), Handler)
        self.path.chmod(0o600)
        self.thread = Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
        )
        self.thread.start()

    def close(self) -> None:
        """关闭监听并移除本实例 socket，内存会话由 API 服务统一释放。"""
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()
            self.path.unlink(missing_ok=True)
            self.server = None


class BridgeSessionProvider:
    """独立 worker 按需读取 API 当前会话，不访问钥匙串或持久化 Cookie。"""

    def __init__(self, database_path: Path):
        """保存数据库身份对应的本机通信位置。"""
        self.path = bridge_path(database_path)

    def get(self, uin: str) -> QZoneCredentials:
        """读取并核对账号身份；退出、重启或通信失败时要求重新登录。"""
        try:
            with socket.socket(socket.AF_UNIX) as connection:
                connection.settimeout(3)
                connection.connect(str(self.path))
                connection.sendall(json.dumps({"uin": uin}).encode() + b"\n")
                with connection.makefile("rb") as stream:
                    payload = json.loads(stream.readline(32768))
            if payload.get("available"):
                credentials = QZoneCredentials.from_cookie_header(payload["cookie"])
                if credentials.owner_uin == uin:
                    return credentials
        except (OSError, ValueError, KeyError, TypeError):
            pass
        raise SessionUnavailable("请重新登录后继续归档")
