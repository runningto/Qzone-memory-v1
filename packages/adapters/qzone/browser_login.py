# -*- encoding: utf-8 -*-
'''
file       : browser_login.py
Author     : zhizi
Date       : 2026-10-10 15:45:37
LastEditors: zhizi
LastEditTime: 2026-10-10 16:43:00
Description: 临时隔离 Chrome 窗口中的腾讯官方登录适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import time
from collections.abc import Callable
from threading import Event

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

from packages.adapters.qzone.auth import QZoneCredentials


class BrowserLoginCancelled(RuntimeError):
    """表示用户取消或浏览器窗口提前关闭。"""


class BrowserLoginTimeout(RuntimeError):
    """表示用户未在规定时间内完成登录。"""


class BrowserLoginUnavailable(RuntimeError):
    """表示浏览器启动或导航失败，仅携带适合公开的固定说明。"""


def browser_launch_message(error: PlaywrightError) -> str:
    """根据启动诊断选择固定提示，不将原始错误日志传给页面。"""
    detail = str(error).lower()
    if 'executable doesn\'t exist' in detail or 'distribution' in detail and 'not found' in detail:
        return '未找到 Google Chrome，请先安装 Chrome，再重新打开登录窗口。'
    if any(
        marker in detail for marker in ('eperm', 'operation not permitted', 'permission denied')
    ):
        return '系统阻止了 Chrome 启动，请从本机终端重新启动后端，再重试登录。'
    if isinstance(error, PlaywrightTimeout):
        return 'Chrome 启动超时，请关闭未完成的登录窗口后重试。'
    return 'Chrome 未能启动，请从本机终端启动后端并确认 Chrome 可正常打开。'


def browser_cookie_header(values: list[dict]) -> str:
    """仅组装 QQ 空间适用的 Cookie，排除其他域、过期及不可用字段。"""
    cookies: dict[str, str] = {}
    for item in sorted(values, key=lambda value: len(value.get('domain', ''))):
        domain = item.get('domain', '').lstrip('.').lower()
        if domain not in {'qq.com', 'qzone.qq.com', 'user.qzone.qq.com'}:
            continue
        expiry = item.get('expires', -1)
        if expiry > 0 and expiry <= time.time():
            continue
        name, value = item.get('name', ''), item.get('value', '')
        if name and value and not any(char in name + value for char in '\r\n;'):
            cookies[name] = value
    return '; '.join(f'{name}={value}' for name, value in cookies.items())


class ChromeBrowserLogin:
    """打开官方页面供用户登录，只读取会话，不操作密码或验证码。"""

    def __init__(self, timeout: float = 300) -> None:
        """配置登录等待上限，浏览器进程与 profile 始终是临时的。"""
        self.timeout = timeout

    def __call__(self, cancelled: Event, on_ready: Callable[[], None]) -> str:
        """等待官方页面产生签名和账号 Cookie，取消或结束后销毁上下文。"""
        with sync_playwright() as playwright:
            if cancelled.is_set():
                raise BrowserLoginCancelled()
            try:
                browser = playwright.chromium.launch(
                    channel='chrome', headless=False, chromium_sandbox=True, timeout=30000
                )
            except PlaywrightError as exc:
                if cancelled.is_set():
                    raise BrowserLoginCancelled() from None
                raise BrowserLoginUnavailable(browser_launch_message(exc)) from None
            try:
                context = browser.new_context()
                page = context.new_page()
                try:
                    page.goto(
                        'https://user.qzone.qq.com/', wait_until='domcontentloaded', timeout=30000
                    )
                except PlaywrightError as exc:
                    if cancelled.is_set() or not browser.is_connected() or page.is_closed():
                        raise BrowserLoginCancelled() from None
                    message = (
                        '腾讯登录页面加载超时，请检查网络后重试。'
                        if isinstance(exc, PlaywrightTimeout)
                        else '无法加载腾讯登录页面，请检查网络及系统证书后重试。'
                    )
                    raise BrowserLoginUnavailable(message) from None
                on_ready()
                deadline = time.monotonic() + self.timeout
                while time.monotonic() < deadline:
                    if cancelled.is_set() or not browser.is_connected() or page.is_closed():
                        raise BrowserLoginCancelled()
                    cookie = browser_cookie_header(context.cookies('https://user.qzone.qq.com/'))
                    if cookie:
                        credentials = QZoneCredentials.from_cookie_header(cookie)
                        if credentials.owner_uin and credentials.p_skey:
                            return cookie
                    cancelled.wait(1)
                raise BrowserLoginTimeout()
            finally:
                if browser.is_connected():
                    browser.close()
