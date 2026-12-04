# -*- encoding: utf-8 -*-
'''
file       : browser_login_service.py
Author     : zhizi
Date       : 2026-10-10 15:45:37
LastEditors: zhizi
LastEditTime: 2026-10-10 16:43:00
Description: 本地浏览器登录运行状态与会话导入编排

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Callable
from threading import Event, RLock, Thread
from uuid import uuid4

from app.services.session_service import SessionService
from packages.adapters.qzone.browser_login import (
    BrowserLoginCancelled,
    BrowserLoginTimeout,
    BrowserLoginUnavailable,
)
from packages.adapters.qzone.credential_store import CredentialStorageError


class BrowserLoginService:
    """管理单个本机登录窗口和有限历史记录，公开状态不含任何凭据。"""

    def __init__(
        self, sessions: SessionService, browser: Callable[[Event, Callable[[], None]], str]
    ) -> None:
        """注入会话服务和可替换浏览器适配器以支持离线验证。"""
        self.sessions = sessions
        self.browser = browser
        self._lock = RLock()
        self._runs: dict[str, dict] = {}
        self._cancel: dict[str, Event] = {}
        self._thread: Thread | None = None

    def start(self, nickname: str | None, remember: bool) -> dict:
        """启动后台登录线程，已有窗口时返回冲突且不创建重复进程。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise ValueError('已有登录窗口，请先完成或取消。')
            while len(self._runs) >= 20:
                oldest = next(iter(self._runs))
                del self._runs[oldest]
                self._cancel.pop(oldest, None)
            run_id = str(uuid4())
            self._runs[run_id] = {
                'id': run_id,
                'status': 'opening',
                'uin': None,
                'message': '正在启动 Chrome 并加载腾讯官方页面。',
            }
            self._cancel[run_id] = Event()
            self._thread = Thread(
                target=self._run,
                args=(run_id, nickname, remember),
                daemon=True,
                name='qzone-browser-login',
            )
            self._thread.start()
            return dict(self._runs[run_id])

    def _run(self, run_id: str, nickname: str | None, remember: bool) -> None:
        """导入登录结果，并将系统或浏览器错误转换为不含敏感值的说明。"""
        try:
            cookie = self.browser(self._cancel[run_id], lambda: self._ready(run_id))
            with self._lock:
                if self._cancel[run_id].is_set():
                    return
                uin = self.sessions.connect(cookie, uin=None, nickname=nickname, remember=remember)
                self._runs[run_id].update(
                    status='completed',
                    uin=uin,
                    message='会话已导入，可在采集页选择该账号。',
                )
        except BrowserLoginCancelled:
            self._finish(run_id, 'cancelled', '登录窗口已关闭或取消。')
        except BrowserLoginTimeout:
            self._finish(run_id, 'expired', '登录等待超时，请重新打开窗口。')
        except BrowserLoginUnavailable as exc:
            self._finish(run_id, 'failed', str(exc))
        except CredentialStorageError as exc:
            self._finish(run_id, 'failed', str(exc))
        except Exception:  # noqa: BLE001 - 线程边界必须屏蔽含凭据的底层异常。
            self._finish(
                run_id,
                'failed',
                '浏览器登录未完成，请确认本机已安装 Google Chrome、网络可用，或使用手动 Cookie。',
            )

    def _ready(self, run_id: str) -> None:
        """页面加载完成才进入等待状态，取消后不恢复运行。"""
        with self._lock:
            if self._runs[run_id]['status'] == 'opening':
                self._runs[run_id].update(
                    status='waiting', message='请在腾讯窗口登录，最多等待五分钟。'
                )

    def _finish(self, run_id: str, status: str, message: str) -> None:
        """原子更新结果，不能将已取消运行重新标为失败或完成。"""
        with self._lock:
            if self._runs[run_id]['status'] in {'opening', 'waiting'}:
                self._runs[run_id].update(status=status, message=message)

    def status(self, run_id: str) -> dict:
        """查询当前进程中的登录记录，不存在时抛出 KeyError。"""
        with self._lock:
            return dict(self._runs[run_id])

    def cancel(self, run_id: str) -> dict:
        """取消尚未结束的登录，防止延迟浏览器结果建立会话。"""
        with self._lock:
            run = self._runs[run_id]
            if run['status'] in {'opening', 'waiting'}:
                self._cancel[run_id].set()
                run.update(status='cancelled', message='已取消登录，窗口正在关闭。')
            return dict(run)

    def close(self) -> None:
        """应用停止时取消所有待完成窗口。"""
        with self._lock:
            for run_id in self._runs:
                self.cancel(run_id)
        if self._thread is not None:
            self._thread.join(timeout=35)
