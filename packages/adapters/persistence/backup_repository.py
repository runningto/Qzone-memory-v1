# -*- encoding: utf-8 -*-
'''
file       : backup_repository.py
Author     : zhizi
Date       : 2026-11-18 16:52:35
LastEditors: zhizi
LastEditTime: 2026-11-25 16:01:12
Description: SQLite 归档任务原子领取、控制状态与公开进度仓储

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import time
from uuid import uuid4

from sqlalchemy import func, select, text, update

from app.models import (
    Account,
    BackupAccountLimit,
    BackupJob,
    BackupMediaTask,
    CollectionPage,
    CollectionRun,
)
from packages.domain.backups import ArchiveInterrupted

ACTIVE = {"pending", "running", "paused", "waiting_login"}


def serialize_job(session, job: BackupJob) -> dict:
    """输出不含凭据的任务、采集进度与媒体计数，未知总量保留为空。"""
    run = (
        session.scalar(
            select(CollectionRun).where(CollectionRun.public_id == job.collection_run_id)
        )
        if job.collection_run_id
        else None
    )
    pages, posts = (0, 0)
    if run:
        pages, posts = session.execute(
            select(func.count(), func.coalesce(func.sum(CollectionPage.item_count), 0)).where(
                CollectionPage.collection_run_id == run.id, CollectionPage.status == "completed"
            )
        ).one()
    counts = dict(
        session.execute(
            select(BackupMediaTask.status, func.count())
            .where(BackupMediaTask.job_id == job.id)
            .group_by(BackupMediaTask.status)
        ).all()
    )
    errors = dict(
        session.execute(
            select(BackupMediaTask.error_code, func.count())
            .where(
                BackupMediaTask.job_id == job.id,
                BackupMediaTask.status != "ready",
                BackupMediaTask.error_code.is_not(None),
            )
            .group_by(BackupMediaTask.error_code)
        ).all()
    )
    return {
        "media_errors": errors,
        "id": job.id,
        "target_uin": job.target_uin,
        "login_uin": job.login_uin,
        "mode": job.mode,
        "status": job.status,
        "phase": job.phase,
        "attempts": job.attempts,
        "collection_run_id": job.collection_run_id,
        "pages_completed": pages,
        "posts_saved": posts,
        "media_total": sum(counts.values()),
        "media_ready": counts.get("ready", 0),
        "media_failed": counts.get("failed", 0),
        "media_pending": counts.get("pending", 0),
        "error_code": job.error_code,
        "retry_at": job.retry_at,
        "report": job.report,
        "created_at": job.created_at,
        "updated_at": job.updated_at,
        "worker_active": bool(job.lease_owner and (job.lease_expires_at or 0) > int(time.time())),
    }


def create_job(session, *, target_uin: str, login_uin: str, mode: str, page_size: int) -> BackupJob:
    """在写锁下拒绝同目标重复任务，固定参数后立即返回持久任务。"""
    session.execute(text("BEGIN IMMEDIATE"))
    existing = session.scalar(
        select(BackupJob.id).where(BackupJob.target_uin == target_uin, BackupJob.status.in_(ACTIVE))
    )
    if existing:
        raise ValueError("该空间已有未结束归档，请继续或取消原任务")
    now = int(time.time())
    job = BackupJob(
        target_uin=target_uin,
        login_uin=login_uin,
        mode=mode,
        page_size=page_size,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    session.flush()
    return job


def claim_job(session, lease_seconds: int, now: int | None = None) -> dict | None:
    """原子回收过期租约并串行领取同一账号的工作，不持锁执行网络请求。"""
    now = int(time.time()) if now is None else now
    session.execute(text("BEGIN IMMEDIATE"))
    busy_accounts = set(
        session.scalars(select(BackupJob.login_uin).where(BackupJob.lease_expires_at > now))
    )
    candidates = session.scalars(
        select(BackupJob)
        .where(
            BackupJob.status.in_({"pending", "running"}),
            BackupJob.retry_at <= now,
            (BackupJob.lease_expires_at.is_(None)) | (BackupJob.lease_expires_at <= now),
        )
        .order_by(BackupJob.created_at, BackupJob.id)
    ).all()
    for job in candidates:
        if job.login_uin in busy_accounts:
            continue
        job.status = "running"
        job.lease_owner = str(uuid4())
        job.lease_expires_at = now + lease_seconds
        job.attempts += 1
        job.updated_at = now
        session.flush()
        return {"id": job.id, "owner": job.lease_owner}
    return None


def require_lease(session, token: dict, now: int | None = None) -> BackupJob:
    """验证当前执行权与控制状态，防止已暂停或被抢占的 worker 确认结果。"""
    now = int(time.time()) if now is None else now
    result = session.execute(
        update(BackupJob)
        .where(
            BackupJob.id == token["id"],
            BackupJob.lease_owner == token["owner"],
            BackupJob.status == "running",
            BackupJob.lease_expires_at > now,
        )
        .values(lease_owner=token["owner"])
    )
    if result.rowcount != 1:
        raise ArchiveInterrupted("归档已暂停、取消或执行权已转移")
    return session.get(BackupJob, token["id"])


def control_job(session, identifier: str, action: str) -> BackupJob:
    """串行更新用户控制请求；继续不夺走旧租约，等待原执行者释放。"""
    session.execute(text("BEGIN IMMEDIATE"))
    job = session.get(BackupJob, identifier)
    if not job:
        raise LookupError("归档任务不存在")
    if action == "export" and job.status in {"partial", "failed", "cancelled", "completed"}:
        other = session.scalar(
            select(BackupJob.id).where(
                BackupJob.id != job.id,
                BackupJob.target_uin == job.target_uin,
                BackupJob.status.in_(ACTIVE),
            )
        )
        if other:
            raise ValueError("该空间已有另一项活动归档")
        job.phase, job.status, job.attempts, job.retry_at, job.error_code = (
            "exporting",
            "pending",
            0,
            0,
            None,
        )
        job.report = {**job.report, "export_id": str(uuid4()), "export_available": False}
    elif action == "pause" and job.status in {"pending", "running"}:
        job.status = "paused"
    elif action == "cancel" and job.status in ACTIVE | {"failed", "partial"}:
        job.status = "cancelled"
    elif action in {"resume", "retry"} and job.status in {
        "paused",
        "waiting_login",
        "failed",
        "partial",
    }:
        # 允许新运行之前先检查该目标是否已被另一项活动归档接管。
        other = session.scalar(
            select(BackupJob.id).where(
                BackupJob.id != job.id,
                BackupJob.target_uin == job.target_uin,
                BackupJob.status.in_(ACTIVE),
            )
        )
        if other:
            raise ValueError("该空间已有另一项活动归档")
        job.status, job.retry_at, job.error_code, job.attempts = "pending", 0, None, 0
        if job.phase in {"ready_for_export", "exported"}:
            run = session.scalar(
                select(CollectionRun).where(CollectionRun.public_id == job.collection_run_id)
            )
            job.phase = (
                "exporting"
                if job.report.get("export_only")
                else "media"
                if run is not None and run.status == "completed"
                else "collecting"
            )
            job.report = {**job.report, "export_id": str(uuid4()), "export_available": False}
        for task in session.scalars(
            select(BackupMediaTask).where(
                BackupMediaTask.job_id == job.id, BackupMediaTask.status == "failed"
            )
        ):
            task.status, task.attempts, task.retry_at, task.error_code = "pending", 0, 0, None
    else:
        raise ValueError("当前任务状态不支持该操作")
    job.updated_at = int(time.time())
    session.flush()
    return job


def resume_login_jobs(session, login_uin: str, now: int) -> int:
    """仅恢复刚重新登录身份的等待任务；保留阶段、页账本与媒体进度。"""
    result = session.execute(
        update(BackupJob)
        .where(BackupJob.login_uin == login_uin, BackupJob.status == "waiting_login")
        .values(status="pending", error_code=None, attempts=0, retry_at=0, updated_at=now)
    )
    return result.rowcount


def reserve_request(session, login_uin: str, interval: int) -> int:
    """以账号为单位预留下一请求时间，多个 worker 共享同一限速账本。"""
    session.execute(text("BEGIN IMMEDIATE"))
    now = int(time.time())
    row = session.get(BackupAccountLimit, login_uin)
    scheduled = max(now, row.next_request_at) if row else now
    if row is None:
        session.add(BackupAccountLimit(login_uin=login_uin, next_request_at=scheduled + interval))
    else:
        row.next_request_at = scheduled + interval
    return max(0, scheduled - now)


def create_export_job(session, target_uin: str) -> BackupJob:
    """只导出本地已有账号，不要求会话或创建在线请求。"""
    job = create_job(
        session, target_uin=target_uin, login_uin=target_uin, mode="full", page_size=20
    )
    if session.scalar(select(Account.id).where(Account.uin == target_uin)) is None:
        raise ValueError("目标账号没有本地归档")
    job.phase = "exporting"
    job.report = {"export_only": True, "export_id": str(uuid4()), "export_available": False}
    session.flush()
    return job
