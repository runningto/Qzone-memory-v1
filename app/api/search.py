# -*- encoding: utf-8 -*-
'''
file       : search.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-11-09 14:58:20
Description: SQLite 关键词搜索 API 路由

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter, Request

from app.api.dependencies import DatabaseSession
from app.schemas.search import SearchRequest, SearchResponse
from app.services.search_service import SearchQueryService

router = APIRouter(prefix="/search", tags=["search"])


@router.post("", response_model=SearchResponse)
def search(payload: SearchRequest, request: Request, session: DatabaseSession) -> SearchResponse:
    """执行关键词、语义或混合搜索，必要时显式降级。"""

    service = SearchQueryService(
        request.app.state.memory, request.app.state.settings.embedding_signature
    )
    filters = payload.model_dump(exclude={"query", "limit", "mode"}, exclude_none=True)
    return SearchResponse(
        **service.search(session, payload.query, payload.limit, payload.mode, filters)
    )
