# -*- encoding: utf-8 -*-
'''
file       : comment.py
Author     : zhizi
Date       : 2026-09-01 19:15:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:40:00
Description: QQ 空间评论与回复事实模型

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


class Comment(Base):
    """保存内容下的评论和通过父标识关联的回复。"""

    __tablename__ = "comments"
    __table_args__ = (
        UniqueConstraint("content_item_id", "remote_id", name="uq_comment_remote_key"),
        CheckConstraint("length(remote_id) > 0", name="remote_id_not_empty"),
        CheckConstraint(
            "visibility_status IN ('visible', 'unavailable', 'deleted')",
            name="visibility_status",
        ),
        CheckConstraint("last_seen_at >= first_seen_at", name="seen_time_order"),
        UniqueConstraint("id", "content_item_id", name="uq_comment_content_parent"),
        Index("ix_comments_content_published", "content_item_id", "published_at"),
        Index("ix_comments_parent_comment_id", "parent_comment_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    content_item_id: Mapped[int] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), nullable=False
    )
    parent_comment_id: Mapped[int | None] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE")
    )
    raw_record_id: Mapped[int | None] = mapped_column(
        ForeignKey("raw_records.id", ondelete="SET NULL")
    )
    remote_id: Mapped[str] = mapped_column(String(255), nullable=False)
    author_uin: Mapped[str | None] = mapped_column(String(32))
    author_name: Mapped[str | None] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    published_at: Mapped[int | None] = mapped_column(BigInteger)
    first_seen_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    last_seen_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    visibility_status: Mapped[str] = mapped_column(String(16), default="visible", nullable=False)
