# -*- encoding: utf-8 -*-
'''
file       : memory.py
Author     : zhizi
Date       : 2026-11-09 14:54:42
LastEditors: zhizi
LastEditTime: 2026-11-09 14:54:42
Description: 记忆投影与持久租约任务模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, generate_public_id


class MemoryDocumentRow(Base):
    """保存可重建的语义投影，删除事实后仍保留至 worker 清除向量。"""

    __tablename__ = "memory_documents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    content_item_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    owner_id: Mapped[str] = mapped_column(String(36), nullable=False)
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    published_at: Mapped[int | None] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    embedding_signature: Mapped[str] = mapped_column(String(64), nullable=False)
    chunk_version: Mapped[str] = mapped_column(String(32), nullable=False)
    indexed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class MemoryJob(Base):
    """保存事务 outbox，generation 防止并发事实变化被旧任务确认。"""

    __tablename__ = "memory_jobs"
    __table_args__ = (
        CheckConstraint("kind IN ('sync', 'rebuild')", name="kind"),
        CheckConstraint("status IN ('pending', 'running', 'completed', 'failed')", name="status"),
        Index("ix_memory_jobs_status_retry", "status", "retry_at"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=generate_public_id)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    content_item_id: Mapped[str | None] = mapped_column(String(36))
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    force: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    lease_owner: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[int | None] = mapped_column(BigInteger)
    retry_at: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
