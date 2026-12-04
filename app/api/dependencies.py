# -*- encoding: utf-8 -*-
'''
file       : dependencies.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: FastAPI 请求级数据库会话依赖

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Iterator
from typing import Annotated
from urllib.parse import urlparse

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session


def get_db_session(request: Request) -> Iterator[Session]:
    """为一次 HTTP 请求创建并关闭 SQLite 会话。"""

    session = request.app.state.session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


DatabaseSession = Annotated[Session, Depends(get_db_session)]


def require_local_request(request: Request, response: Response) -> None:
    """限制本机管理请求的来源、Host 与客户端，防止外部网页调用登录。"""
    response.headers['Cache-Control'] = 'no-store'
    local_hosts = {'127.0.0.1', 'localhost', '::1'}
    if request.app.state.settings.environment == 'test':
        local_hosts.add('testserver')
        local_hosts.add('testclient')
    host = request.url.hostname
    client = request.client.host if request.client else None
    origin = request.headers.get('origin')
    origin_host = urlparse(origin).hostname if origin else None
    # 只接受配置中的唯一前端端口，避免自动端口漂移导致多个页面入口。
    allowed_origins = {
        f'http://{hostname}:{request.app.state.settings.web_port}'
        for hostname in ('localhost', '127.0.0.1')
    }
    allowed_origins.add(str(request.base_url).rstrip('/'))
    if (
        host not in local_hosts
        or client not in local_hosts
        or (origin and origin_host not in local_hosts)
        or (origin and origin not in allowed_origins)
        or request.headers.get('sec-fetch-site') == 'cross-site'
    ):
        raise HTTPException(status_code=403, detail='账号、归档与拾落管理仅允许本机页面访问。')
