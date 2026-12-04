# -*- encoding: utf-8 -*-
'''
file       : main.py
Author     : zhizi
Date       : 2026-09-01 17:20:00
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: FastAPI 应用工厂与 ASGI 入口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from threading import Event

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.memory_runtime import MemoryRuntime
from app.services.browser_login_service import BrowserLoginService
from app.services.session_service import SessionService
from packages.adapters.qzone.browser_login import ChromeBrowserLogin
from packages.adapters.qzone.credential_store import CredentialStore, MacOSCredentialStore
from packages.adapters.qzone.session_bridge import SessionBridge


def create_app(
    settings: Settings | None = None,
    *,
    credential_store: CredentialStore | None = None,
    browser_login: Callable[[Event, Callable[[], None]], str] | None = None,
) -> FastAPI:
    """创建 FastAPI 应用，并允许测试显式注入隔离配置。"""

    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """管理运行目录、数据库引擎和连接池的完整生命周期。"""

        resolved_settings.prepare_runtime_directories()
        database_engine = create_database_engine(resolved_settings)
        application.state.settings = resolved_settings
        application.state.memory = MemoryRuntime(resolved_settings)
        application.state.database_engine = database_engine
        application.state.session_factory = create_session_factory(database_engine)
        sessions = SessionService(
            application.state.session_factory, credential_store or MacOSCredentialStore()
        )
        try:
            sessions.restore()
        except SQLAlchemyError:
            # 数据库迁移仍由用户执行；没有事实表时不阻断健康检查。
            pass
        application.state.sessions = sessions
        bridge = SessionBridge(resolved_settings.database_path, sessions.get)
        bridge.start()
        application.state.browser_login = BrowserLoginService(
            sessions, browser_login or ChromeBrowserLogin()
        )
        try:
            yield
        finally:
            bridge.close()
            application.state.browser_login.close()
            sessions.clear()
            application.state.memory.close()
            database_engine.dispose()

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        debug=resolved_settings.debug,
        lifespan=lifespan,
    )

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        """校验失败时移除输入及异常上下文，防止 Cookie 或误填密码回显。"""
        del request
        details = [
            {'loc': error['loc'], 'msg': error['msg'], 'type': error['type']}
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422, content={'detail': details}, headers={'Cache-Control': 'no-store'}
        )

    application.include_router(api_router, prefix=resolved_settings.api_prefix)
    return application


app = create_app()
