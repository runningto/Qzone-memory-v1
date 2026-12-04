# -*- encoding: utf-8 -*-
'''
file       : health.py
Author     : zhizi
Date       : 2026-09-01 17:20:00
LastEditors: zhizi
LastEditTime: 2026-09-01 17:20:00
Description: 应用与事实数据库健康检查接口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter, Request, Response, status

from app.core.database import database_is_available
from app.schemas.health import ComponentHealth, HealthResponse

router = APIRouter(tags=["system"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={status.HTTP_503_SERVICE_UNAVAILABLE: {"model": HealthResponse}},
)
def health_check(request: Request, response: Response) -> HealthResponse:
    """检查应用与 SQLite 连接，并在故障时返回 503。"""

    settings = request.app.state.settings
    database_ok = database_is_available(request.app.state.database_engine)
    health_status = "ok" if database_ok else "error"
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthResponse(
        status=health_status,
        application=settings.app_name,
        version=settings.app_version,
        database=ComponentHealth(status=health_status),
    )
