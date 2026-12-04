# -*- encoding: utf-8 -*-
'''
file       : backup.py
Author     : zhizi
Date       : 2026-11-18 16:50:35
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 持久归档任务、媒体子任务与账号限速模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, generate_public_id


class BackupJob(Base):
    """保存归档父任务与独立 worker 租约，参数中不包含任何凭据。"""

    __tablename__ = "backup_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','running','paused','waiting_login','partial','failed','cancelled','completed')",
            name="status",
        ),
        CheckConstraint("mode IN ('full','incremental')", name="mode"),
        Index("ix_backup_jobs_status_retry", "status", "retry_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_public_id)
    target_uin: Mapped[str] = mapped_column(String(32), nullable=False)
    login_uin: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    page_size: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    collection_run_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    phase: Mapped[str] = mapped_column(String(24), default="collecting", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retry_at: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[int | None] = mapped_column(BigInteger)
    error_code: Mapped[str | None] = mapped_column(String(64))
    report: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class BackupMediaTask(Base):
    """记录每份媒体的下载尝试和结果，重复入队不产生重复子任务。"""

    __tablename__ = "backup_media_tasks"
    __table_args__ = (UniqueConstraint("job_id", "media_id", name="uq_backup_media_job_media"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(
        ForeignKey("backup_jobs.id", ondelete="CASCADE"), nullable=False
    )
    media_id: Mapped[str] = mapped_column(String(36), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    retry_at: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))


class BackupAccountLimit(Base):
    """跨任务与 worker 持久保存同一登录账号的请求节奏。"""

    __tablename__ = "backup_account_limits"
    login_uin: Mapped[str] = mapped_column(String(32), primary_key=True)
    next_request_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
