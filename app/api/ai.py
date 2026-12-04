# -*- encoding: utf-8 -*-
'''
file       : ai.py
Author     : zhizi
Date       : 2026-08-31 20:43:00
LastEditors: zhizi
LastEditTime: 2026-11-09 15:07:28
Description: 个人归档证据问答 API 路由

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter, HTTPException, Request

from app.schemas.ai import AskRequest, AskResponse
from app.services.memory_service import MemoryQuestionService
from packages.domain.memory import ProviderUnavailable

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/ask", response_model=AskResponse)
def ask(payload: AskRequest, request: Request) -> dict:
    """对选中证据提问；Provider 故障返回固定脱敏提示，审计由服务独立提交。"""
    service = MemoryQuestionService(
        request.app.state.session_factory, request.app.state.settings, request.app.state.memory
    )
    try:
        return service.ask(
            payload.question,
            payload.limit,
            payload.model_dump(exclude={"question", "limit"}, exclude_none=True),
        )
    except ProviderUnavailable:
        raise HTTPException(
            status_code=503, detail="问答模型未配置或暂不可用，请稍后重试；关键词搜索仍可使用。"
        ) from None
