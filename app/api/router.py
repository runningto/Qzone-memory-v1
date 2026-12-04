# -*- encoding: utf-8 -*-
'''
file       : router.py
Author     : zhizi
Date       : 2026-09-01 17:20:00
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: API v1 路由聚合入口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter

from app.api.ai import router as ai_router
from app.api.backups import router as backups_router
from app.api.companion import router as companion_router
from app.api.health import router as health_router
from app.api.management import router as management_router
from app.api.media import router as media_router
from app.api.memory import router as memory_router
from app.api.posts import router as posts_router
from app.api.search import router as search_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(posts_router)
api_router.include_router(search_router)
api_router.include_router(media_router)
api_router.include_router(management_router)
api_router.include_router(backups_router)
api_router.include_router(memory_router)
api_router.include_router(ai_router)

api_router.include_router(companion_router)
