# -*- encoding: utf-8 -*-
'''
file       : memory.py
Author     : zhizi
Date       : 2026-11-09 14:58:20
LastEditors: zhizi
LastEditTime: 2026-11-09 15:07:28
Description: 记忆索引状态、持久重建任务和公开能力 API

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter, HTTPException, Request

from app.api.dependencies import DatabaseSession
from app.models import MemoryJob
from packages.adapters.persistence.memory_repository import enqueue_rebuild, index_status

router = APIRouter(tags=["memory"])


@router.get("/memory/status")
def status(request: Request, session: DatabaseSession) -> dict:
    """返回索引积压与当前模型已索引切块数。"""
    return index_status(session, request.app.state.settings.embedding_signature)


@router.post("/memory/reindex", status_code=202)
def reindex(session: DatabaseSession) -> dict:
    """创建持久重建任务，交由独立 worker 执行。"""
    return {"job_id": enqueue_rebuild(session), "status": "pending"}


@router.get("/jobs/{job_id}")
def job_status(job_id: str, session: DatabaseSession) -> dict:
    """提供不含正文或凭据的任务生命周期与固定错误分类。"""
    job = session.get(MemoryJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {
        key: getattr(job, key)
        for key in [
            "id",
            "kind",
            "status",
            "generation",
            "attempts",
            "error_code",
            "created_at",
            "updated_at",
        ]
    }


@router.get("/settings/public")
def public_settings(request: Request) -> dict:
    """只公开模型能力元数据，绝不返回 URL 中的凭据或密钥。"""
    settings = request.app.state.settings
    return {
        "chat_model": settings.chat_model,
        "chat_configured": bool(settings.chat_key()),
        "chat_remote": not settings.chat_base_url.startswith(
            ("http://127.0.0.1:", "http://localhost:")
        ),
        "privacy_notice": "远程模型会接收本次问题及选中的私人归档证据。",
        "embedding_model": settings.embedding_model,
        "embedding_dimension": settings.embedding_dimension,
        "embedding_configured": bool(settings.embedding_key()),
        "embedding_remote": not settings.embedding_base_url.startswith(
            ("http://127.0.0.1:", "http://localhost:")
        ),
        "search_modes": ["keyword", "semantic", "hybrid"],
    }
