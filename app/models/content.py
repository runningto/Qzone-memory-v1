# -*- encoding: utf-8 -*-
'''
file       : content.py
Author     : zhizi
Date       : 2026-09-01 19:15:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:40:00
Description: 跨 QQ 空间模块的公共内容事实模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, generate_public_id


class ContentItem(Base):
    """保存说说及后续模块共同拥有的稳定内容事实。"""

    __tablename__ = "content_items"
    __table_args__ = (
        UniqueConstraint(
            "owner_account_id", "item_type", "remote_id", name="uq_content_remote_key"
        ),
        CheckConstraint("length(item_type) > 0", name="item_type_not_empty"),
        CheckConstraint("length(remote_id) > 0", name="remote_id_not_empty"),
        CheckConstraint(
            "visibility_status IN ('visible', 'unavailable', 'deleted')",
            name="visibility_status",
        ),
        CheckConstraint("last_seen_at >= first_seen_at", name="seen_time_order"),
        Index("ix_content_items_owner_published", "owner_account_id", "published_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    owner_account_id: Mapped[int] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    raw_record_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_records.id", ondelete="SET NULL")
    )
    item_type: Mapped[str] = mapped_column(String(32), nullable=False)
    remote_id: Mapped[str] = mapped_column(String(255), nullable=False)
    author_uin: Mapped[str | None] = mapped_column(String(32))
    author_name: Mapped[str | None] = mapped_column(String(255))
    title: Mapped[str] = mapped_column(Text, default="", nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    published_at: Mapped[int | None] = mapped_column(BigInteger)
    first_seen_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_seen_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    visibility_status: Mapped[str] = mapped_column(String(16), default="visible", nullable=False)
