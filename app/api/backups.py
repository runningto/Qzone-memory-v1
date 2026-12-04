# -*- encoding: utf-8 -*-
'''
file       : backups.py
Author     : zhizi
Date       : 2026-11-18 16:56:07
LastEditors: zhizi
LastEditTime: 2026-11-25 15:30:57
Description: 持久归档任务创建、控制和进度查询 API

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.dependencies import require_local_request
from app.core.database import session_scope
from app.models import BackupJob
from packages.adapters.backups.package import file_digest, safe_path
from packages.adapters.persistence.backup_repository import (
    control_job,
    create_export_job,
    create_job,
    serialize_job,
)
from packages.domain.portable import BackupValidationError

router = APIRouter(tags=["backups"], dependencies=[Depends(require_local_request)])


class BackupRequest(BaseModel):
    """只接收账号身份与采集参数，Cookie、密码和签名地址均不允许入队。"""

    target_uin: str = Field(pattern=r"^[0-9]{1,32}$")
    login_uin: str = Field(pattern=r"^[0-9]{1,32}$")
    mode: str = Field(default="full", pattern="^(full|incremental)$")
    page_size: int = Field(default=20, ge=1, le=100)
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


@router.post("/backups", status_code=202)
def start_backup(payload: BackupRequest, request: Request) -> dict:
    """仅持久创建任务并立即返回，由独立 worker 执行网络和文件操作。"""
    session_ready = True
    try:
        request.app.state.sessions.get(payload.login_uin)
    except ValueError:
        session_ready = False
    try:
        with session_scope(request.app.state.session_factory) as session:
            job = create_job(session, **payload.model_dump())
            if not session_ready:
                job.status, job.error_code = "waiting_login", "login_required"
            result = serialize_job(session, job)
        return result
    except ValueError as error:
        raise HTTPException(409, str(error)) from None


@router.get("/backups")
def list_backups(request: Request) -> dict:
    """返回最近归档进度，页面重开后无需重建本地临时状态。"""
    with session_scope(request.app.state.session_factory) as session:
        jobs = session.scalars(
            select(BackupJob).order_by(BackupJob.created_at.desc(), BackupJob.id.desc()).limit(30)
        )
        return {"items": [serialize_job(session, job) for job in jobs]}


@router.get("/backups/{identifier}")
def get_backup(identifier: str, request: Request) -> dict:
    """返回指定任务和子任务汇总，不暴露原始响应或本机绝对路径。"""
    with session_scope(request.app.state.session_factory) as session:
        job = session.get(BackupJob, identifier)
        if job is None:
            raise HTTPException(404, "归档任务不存在")
        return serialize_job(session, job)


@router.post("/backups/{identifier}/{action}", status_code=202)
def control_backup(identifier: str, action: str, request: Request) -> dict:
    """控制只更新持久状态；运行中的 worker 在下一个安全检查点停止。"""
    if action not in {"pause", "resume", "retry", "cancel", "export"}:
        raise HTTPException(404, "未知归档操作")
    try:
        with session_scope(request.app.state.session_factory) as session:
            job = control_job(session, identifier, action)
            result = serialize_job(session, job)
        return result
    except LookupError:
        raise HTTPException(404, "归档任务不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None


class ExportRequest(BaseModel):
    """本地导出只接收目标身份，不允许文件路径或任何凭据。"""

    target_uin: str = Field(pattern=r"^[0-9]{1,32}$")
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


@router.post("/backups/export", status_code=202)
def export_saved(payload: ExportRequest, request: Request) -> dict:
    """无需登录为既有归档创建本地导出任务，文件工作全部由 worker 完成。"""
    try:
        with session_scope(request.app.state.session_factory) as session:
            return serialize_job(session, create_export_job(session, payload.target_uin))
    except ValueError as error:
        raise HTTPException(409, str(error)) from None


@router.get("/backups/{identifier}/artifact")
def download_artifact(identifier: str, request: Request) -> FileResponse:
    """仅提供任务已确认且摘要仍匹配的 ZIP，不接受任意本机路径。"""
    with session_scope(request.app.state.session_factory) as session:
        job = session.get(BackupJob, identifier)
        if job is None:
            raise HTTPException(404, "归档任务不存在")
        report = dict(job.report)
        target = job.target_uin
    if not report.get("export_available"):
        raise HTTPException(409, "离线备份尚未生成")
    try:
        artifact = str(UUID(report["artifact_id"]))
        path = safe_path(request.app.state.settings.data_dir / "exports", artifact + ".zip")
        if not path.is_file() or file_digest(path) != report["artifact"]:
            raise ValueError
    except (ValueError, KeyError, OSError, BackupValidationError):
        raise HTTPException(409, "备份文件缺失或校验失败，请重新导出") from None
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"qzone-memory-{target}-{artifact}.zip",
        headers={"Cache-Control": "no-store"},
    )
