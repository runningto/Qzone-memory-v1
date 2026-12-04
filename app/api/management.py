# -*- encoding: utf-8 -*-
'''
file       : management.py
Author     : zhizi
Date       : 2026-10-04 13:20:00
LastEditors: zhizi
LastEditTime: 2026-11-25 15:30:57
Description: 账号、备份导入和在线采集管理 API

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select

from app.api.dependencies import DatabaseSession, require_local_request
from app.models import Account, BackupJob, CollectionRun, ContentItem, ImportRun, Media, Source
from app.schemas.management import (
    AccountResponse,
    AccountSessionRequest,
    AccountSessionResponse,
    BrowserLoginRequest,
    BrowserLoginResponse,
    CollectionRequest,
    CollectionResultResponse,
    CollectionRunResponse,
    ImportResultResponse,
    ImportRunResponse,
)
from app.services.session_service import parse_credentials
from packages.adapters.persistence import (
    SqlAlchemyCollectionUnitOfWorkFactory,
    SqlAlchemyImportUnitOfWorkFactory,
)
from packages.adapters.persistence.backup_repository import ACTIVE
from packages.adapters.qzone import QZoneListClient
from packages.adapters.qzone.client import HttpxTransport
from packages.adapters.qzone.credential_store import CredentialStorageError
from packages.application.collect_posts import PostsCollectionService
from packages.application.import_backup import BackupImportService

router = APIRouter(tags=["management"], dependencies=[Depends(require_local_request)])


def _account_response(
    session: DatabaseSession, account: Account, request: Request
) -> AccountResponse:
    """将账号模型和关联事实计数转换为前端可用的脱敏响应。"""

    post_count = (
        session.scalar(
            select(func.count(ContentItem.id)).where(ContentItem.owner_account_id == account.id)
        )
        or 0
    )
    media_count = (
        session.scalar(
            select(func.count(Media.id)).where(
                Media.content_item_id.in_(
                    select(ContentItem.id).where(ContentItem.owner_account_id == account.id)
                )
            )
        )
        or 0
    )
    source_count = (
        session.scalar(select(func.count(Source.id)).where(Source.account_id == account.id)) or 0
    )
    session_status = request.app.state.sessions.status(account.uin)
    if session.scalar(
        select(BackupJob.id)
        .where(BackupJob.login_uin == account.uin, BackupJob.status == "waiting_login")
        .limit(1)
    ):
        session_status = {
            **session_status,
            "session_ready": False,
            "session_message": "归档正在等待重新登录；旧会话不可继续使用，请登录后自动续传。",
        }
    return AccountResponse(
        id=account.public_id,
        uin=account.uin,
        nickname=account.nickname,
        authorization_status=account.authorization_status,
        **session_status,
        post_count=int(post_count),
        media_count=int(media_count),
        source_count=int(source_count),
        last_updated_at=account.updated_at,
    )


@router.get("/accounts", response_model=dict[str, list[AccountResponse]])
def list_accounts(session: DatabaseSession, request: Request) -> dict[str, list[AccountResponse]]:
    """返回本地账号、会话状态和事实数量。"""

    accounts = session.scalars(select(Account).order_by(Account.updated_at.desc())).all()
    return {"items": [_account_response(session, account, request) for account in accounts]}


@router.post("/accounts/session", response_model=AccountSessionResponse)
def establish_session(
    payload: AccountSessionRequest, session: DatabaseSession, request: Request
) -> AccountSessionResponse:
    """导入会话并按用户偏好安全保存，同时登记登录账号。"""

    try:
        owner = request.app.state.sessions.connect(
            payload.cookie_header,
            uin=payload.uin,
            nickname=payload.nickname,
            remember=payload.remember,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except CredentialStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    account = session.scalar(select(Account).where(Account.uin == owner))
    assert account is not None
    return AccountSessionResponse(
        account=_account_response(session, account, request),
        g_tk_ready=True,
        message='会话已导入。' + ('已记住登录状态。' if payload.remember else '仅供本次运行使用。'),
    )


@router.delete('/accounts/{uin}/session')
def logout_session(uin: str, request: Request) -> dict[str, str]:
    """退出本地会话并删除系统存储，保留归档内容。"""
    try:
        request.app.state.sessions.logout(uin)
    except CredentialStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {'message': '已退出并移除保存的会话。'}


@router.post('/accounts/browser-login', response_model=BrowserLoginResponse)
def start_browser_login(payload: BrowserLoginRequest, request: Request) -> dict:
    """由用户显式打开本机腾讯官方登录窗口。"""
    try:
        return request.app.state.browser_login.start(payload.nickname, payload.remember)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get('/accounts/browser-login/{run_id}', response_model=BrowserLoginResponse)
def browser_login_status(run_id: str, request: Request) -> dict:
    """查询登录等待状态，不暴露登录 Cookie。"""
    try:
        return request.app.state.browser_login.status(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail='登录记录不存在，请重新打开窗口。') from None


@router.delete('/accounts/browser-login/{run_id}', response_model=BrowserLoginResponse)
def cancel_browser_login(run_id: str, request: Request) -> dict:
    """取消等待并阻止后续结果导入。"""
    try:
        return request.app.state.browser_login.cancel(run_id)
    except KeyError:
        raise HTTPException(status_code=404, detail='登录记录不存在。') from None


@router.get("/imports", response_model=dict[str, list[ImportRunResponse]])
def list_imports(session: DatabaseSession) -> dict[str, list[ImportRunResponse]]:
    """返回最近的备份导入运行记录。"""

    runs = session.scalars(select(ImportRun).order_by(ImportRun.created_at.desc()).limit(30)).all()
    return {"items": [_import_response(run) for run in runs]}


def _import_response(run: ImportRun) -> ImportRunResponse:
    """转换导入模型为稳定的只读响应。"""

    return ImportRunResponse(
        id=run.public_id,
        target_uin=run.target_uin,
        source_format=run.source_format,
        input_filename=run.input_filename,
        status=run.status,
        total_count=run.total_count,
        imported_count=run.imported_count,
        failed_count=run.failed_count,
        error_summary=run.error_summary,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


@router.post("/imports", response_model=ImportResultResponse)
async def import_backup(
    request: Request,
    session: DatabaseSession,
    target_uin: str,
    filename: str = "messages.json",
    nickname: str | None = None,
) -> ImportResultResponse:
    """接收消息备份字节并调用现有导入服务，临时文件完成后立即删除。"""

    normalized_uin = target_uin.strip()
    payload = await request.body()
    if not normalized_uin or len(normalized_uin) > 32:
        raise HTTPException(status_code=422, detail="target_uin 无效")
    if not payload:
        raise HTTPException(status_code=422, detail="备份文件不能为空")
    suffix = Path(filename).suffix or ".json"
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="qzone-import-", suffix=suffix, delete=False
        ) as handle:
            handle.write(payload)
            temp_path = Path(handle.name)
        result = BackupImportService(
            SqlAlchemyImportUnitOfWorkFactory(request.app.state.session_factory)
        ).import_messages(temp_path, normalized_uin, nickname)
        return ImportResultResponse(
            run_id=result.run_id,
            status=result.status,
            total_count=result.total_count,
            imported_count=result.imported_count,
            failed_count=result.failed_count,
        )
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"备份导入失败：{exc}") from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


@router.get("/collections", response_model=dict[str, list[CollectionRunResponse]])
def list_collections(session: DatabaseSession) -> dict[str, list[CollectionRunResponse]]:
    """返回最近的在线采集运行记录。"""

    runs = session.scalars(
        select(CollectionRun).order_by(CollectionRun.created_at.desc()).limit(30)
    ).all()
    return {"items": [_collection_response(run) for run in runs]}


def _collection_response(run: CollectionRun) -> CollectionRunResponse:
    """转换采集运行模型为稳定的只读响应。"""

    return CollectionRunResponse(
        id=run.public_id,
        target_uin=run.target_uin,
        mode=run.mode,
        status=run.status,
        page_size=run.page_size,
        total_count=run.total_count,
        imported_count=run.imported_count,
        failed_count=run.failed_count,
        error_summary=run.error_summary,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


@router.post("/collections", response_model=CollectionResultResponse)
def collect_posts(
    payload: CollectionRequest, session: DatabaseSession, request: Request
) -> CollectionResultResponse:
    """复用所选账号会话执行采集，兼容临时 Cookie 输入但不伪造登录身份。"""

    active = session.scalar(
        select(BackupJob.id).where(
            BackupJob.target_uin == payload.target_uin, BackupJob.status.in_(ACTIVE)
        )
    )
    managed = payload.run_id and session.scalar(
        select(BackupJob.id).where(BackupJob.collection_run_id == payload.run_id)
    )
    if active or managed:
        raise HTTPException(
            status_code=409, detail='请在后台归档任务中继续或重试，避免重复修改采集账本。'
        )

    if payload.run_id:
        run = session.scalar(select(CollectionRun).where(CollectionRun.public_id == payload.run_id))
        if run is None:
            raise HTTPException(status_code=404, detail='采集记录不存在。')
        if run.status != 'failed':
            raise HTTPException(status_code=409, detail='仅失败的采集可以从页面重试。')
        if (run.target_uin, run.mode, run.page_size) != (
            payload.target_uin,
            payload.mode,
            payload.page_size,
        ):
            raise HTTPException(status_code=422, detail='重试目标、模式和页大小必须与原运行一致。')
    try:
        if payload.cookie_header:
            credentials = parse_credentials(payload.cookie_header, payload.login_uin)
        elif payload.login_uin:
            credentials = request.app.state.sessions.get(payload.login_uin)
        else:
            raise ValueError('请先选择已登录账号。')
    except ValueError as exc:
        raise HTTPException(
            status_code=409 if not payload.cookie_header else 422, detail=str(exc)
        ) from exc
    try:
        transport = HttpxTransport()
        try:
            service = PostsCollectionService(
                SqlAlchemyCollectionUnitOfWorkFactory(request.app.state.session_factory),
                QZoneListClient(credentials, transport),
            )
            result = service.collect(
                payload.target_uin,
                account_nickname=payload.nickname,
                mode=payload.mode,
                page_size=payload.page_size,
                comment_page_size=payload.comment_page_size,
                run_id=payload.run_id,
            )
        finally:
            transport.close()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"在线采集失败：{exc}"
        ) from exc
    return CollectionResultResponse(
        run_id=result.run_id,
        status=result.status,
        pages_completed=result.pages_completed,
        imported_count=result.imported_count,
        failed_count=result.failed_count,
    )
