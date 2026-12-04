# -*- encoding: utf-8 -*-
'''
file       : companion.py
Author     : zhizi
Date       : 2026-11-13 16:36:23
LastEditors: zhizi
LastEditTime: 2026-11-13 17:16:26
Description: 拾落本机会话、长期线索和连续对话接口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.api.dependencies import require_local_request
from app.schemas.companion import (
    NoteRequest,
    NoteResponse,
    ThreadDetail,
    ThreadPage,
    ThreadResponse,
    TurnRequest,
    TurnResponse,
)
from app.services.companion_service import CompanionService
from packages.adapters.persistence.companion_repository import (
    CompanionBusy,
    CompanionMissing,
    CompanionRepository,
)
from packages.domain.memory import ProviderUnavailable

router = APIRouter(
    prefix="/ai/companion", tags=["companion"], dependencies=[Depends(require_local_request)]
)


def repository(request: Request) -> CompanionRepository:
    """为请求创建无持久连接的会话仓储。"""
    return CompanionRepository(request.app.state.session_factory)


def translate_error(exc: Exception) -> None:
    """将业务异常转换为不含模型正文或用户数据的 HTTP 错误。"""
    if isinstance(exc, CompanionMissing):
        raise HTTPException(404, "这段对话或线索已不存在。") from None
    if isinstance(exc, CompanionBusy):
        raise HTTPException(409, "拾落正在回应这段对话，请稍后再试。") from None
    if isinstance(exc, ValueError):
        raise HTTPException(422, str(exc)) from None
    messages = {
        "chat_not_configured": "拾落尚未配置问答模型，请检查模型设置后重启应用。",
        "chat_authentication_failed": "模型服务未通过认证，请检查后端配置的密钥及模型访问权限。",
        "chat_invalid_request": "模型服务未接受当前请求，请检查模型名称及兼容接口配置。",
        "chat_rate_limited": "模型服务当前较忙，已自动重试。请稍等片刻再发送，输入内容已保留。",
        "chat_timeout": "等待模型回应超时，已自动重试。请稍后再发送，输入内容已保留。",
        "chat_connection_failed": "与模型的连接暂时中断，已自动重试。请稍后再发送，输入内容已保留。",
    }
    detail = messages.get(str(exc), "模型服务暂时不可用，请稍后重试，输入内容已保留。")
    raise HTTPException(503, detail=detail, headers={"Cache-Control": "no-store"}) from None


@router.get("/threads", response_model=ThreadPage)
def list_threads(request: Request, before: str | None = Query(default=None, max_length=36)) -> dict:
    """返回最近会话供用户续聊。"""
    try:
        return repository(request).threads(before)
    except CompanionMissing as exc:
        translate_error(exc)


@router.post("/threads", response_model=ThreadResponse, status_code=201)
def create_thread(request: Request) -> dict:
    """新建独立上下文，仍可使用用户明确保存的长期线索。"""
    return repository(request).create()


@router.get("/threads/{thread_id}", response_model=ThreadDetail)
def thread_detail(
    thread_id: str, request: Request, before: int | None = Query(default=None, gt=0)
) -> dict:
    """恢复最近消息或读取更早历史。"""
    try:
        return repository(request).detail(thread_id, before)
    except CompanionMissing as exc:
        translate_error(exc)


@router.delete("/threads/{thread_id}")
def delete_thread(thread_id: str, request: Request) -> dict:
    """删除指定对话及消息，不影响空间原始归档。"""
    try:
        repository(request).remove(thread_id)
        return {"deleted": True}
    except (CompanionMissing, CompanionBusy) as exc:
        translate_error(exc)


@router.post("/threads/{thread_id}/messages", response_model=TurnResponse)
def send_message(thread_id: str, payload: TurnRequest, request: Request) -> dict:
    """执行一轮有幂等保护的受限记忆查找和连续对话。"""
    service = CompanionService(
        request.app.state.session_factory, request.app.state.settings, request.app.state.memory
    )
    try:
        return service.turn(thread_id, str(payload.request_id), payload.text)
    except (CompanionMissing, CompanionBusy, ProviderUnavailable, ValueError) as exc:
        translate_error(exc)


@router.get("/notes", response_model=dict[str, list[NoteResponse]])
def list_notes(request: Request) -> dict:
    """显示跨会话使用的全部用户自述线索。"""
    return {"items": repository(request).notes()}


@router.post("/notes", response_model=NoteResponse, status_code=201)
def create_note(payload: NoteRequest, request: Request) -> dict:
    """保存用户在界面明确提交的个人偏好或查找线索。"""
    try:
        return repository(request).add_note(payload.text)
    except ValueError as exc:
        translate_error(exc)


@router.delete("/notes/{note_id}")
def delete_note(note_id: str, request: Request) -> dict:
    """忘记一条跨会话线索，原对话仍由用户独立管理。"""
    try:
        repository(request).remove_note(note_id)
        return {"deleted": True}
    except CompanionMissing as exc:
        translate_error(exc)
