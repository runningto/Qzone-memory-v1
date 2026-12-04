# -*- encoding: utf-8 -*-
'''
file       : collection.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-09-15 00:27:26
Description: 在线说说采集运行与分页账本模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, generate_public_id


class CollectionRun(Base):
    """保存一次在线说说采集运行的目标、模式、状态和计数。"""

    __tablename__ = "collection_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="status",
        ),
        CheckConstraint("mode IN ('full', 'incremental')", name="mode"),
        CheckConstraint("total_count >= 0", name="total_count_non_negative"),
        CheckConstraint("imported_count >= 0", name="imported_count_non_negative"),
        CheckConstraint("failed_count >= 0", name="failed_count_non_negative"),
        CheckConstraint("page_size > 0", name="page_size_positive"),
        Index("ix_collection_runs_status_created_at", "status", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="SET NULL"))
    target_uin: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    page_size: Mapped[int] = mapped_column(Integer, nullable=False)
    total_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    imported_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    since_published_at: Mapped[int | None] = mapped_column(BigInteger)
    started_at: Mapped[int | None] = mapped_column(BigInteger)
    finished_at: Mapped[int | None] = mapped_column(BigInteger)
    error_summary: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class CollectionPage(Base):
    """保存采集运行中每个 offset 页的请求、响应摘要和状态。"""

    __tablename__ = "collection_pages"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'skipped')",
            name="status",
        ),
        CheckConstraint("offset >= 0", name="offset_non_negative"),
        CheckConstraint("page_size > 0", name="page_size_positive"),
        CheckConstraint("attempt_count >= 0", name="attempt_count_non_negative"),
        CheckConstraint("item_count >= 0", name="item_count_non_negative"),
        UniqueConstraint("collection_run_id", "offset", name="uq_collection_page_offset"),
        Index("ix_collection_pages_run_status_offset", "collection_run_id", "status", "offset"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    collection_run_id: Mapped[int] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="CASCADE"), nullable=False
    )
    offset: Mapped[int] = mapped_column(Integer, nullable=False)
    page_size: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requested_at: Mapped[int | None] = mapped_column(BigInteger)
    finished_at: Mapped[int | None] = mapped_column(BigInteger)
    raw_record_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_records.id", ondelete="SET NULL")
    )
    error_summary: Mapped[str | None] = mapped_column(Text)
