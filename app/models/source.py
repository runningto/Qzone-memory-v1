# -*- encoding: utf-8 -*-
'''
file       : source.py
Author     : zhizi
Date       : 2026-09-01 19:15:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:40:00
Description: 数据来源与原始响应事实模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from typing import Any

from sqlalchemy import (
    JSON,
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


class Source(Base):
    """描述一次可复用的数据来源及其采集器版本。"""

    __tablename__ = "sources"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "source_type",
            "endpoint",
            "target_uin",
            "api_version",
            "collector_version",
            name="uq_source_identity",
        ),
        CheckConstraint("length(source_type) > 0", name="source_type_not_empty"),
        CheckConstraint("length(target_uin) > 0", name="target_uin_not_empty"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(512), default="", nullable=False)
    target_uin: Mapped[str] = mapped_column(String(32), nullable=False)
    api_version: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    collector_version: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class RawRecord(Base):
    """追加保存一次请求或导入产生的脱敏原始事实。"""

    __tablename__ = "raw_records"
    __table_args__ = (
        CheckConstraint(
            "parse_status IN ('pending', 'success', 'failed')",
            name="parse_status",
        ),
        Index("ix_raw_records_source_requested_at", "source_id", "requested_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    requested_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    request_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    http_status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(255))
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    parse_status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    parse_error: Mapped[str | None] = mapped_column(Text)
    normalizer_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
