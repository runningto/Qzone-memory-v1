# -*- encoding: utf-8 -*-
'''
file       : media.py
Author     : zhizi
Date       : 2026-09-01 19:15:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:40:00
Description: 图片与视频引用及下载状态事实模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    Text,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, generate_public_id


class Media(Base):
    """保存内容或评论关联媒体的来源与本地文件元数据。"""

    __tablename__ = "media"
    __table_args__ = (
        CheckConstraint("position >= 0", name="position_non_negative"),
        CheckConstraint("media_type IN ('image', 'video', 'audio', 'file')", name="media_type"),
        CheckConstraint(
            "download_status IN ('pending', 'downloading', 'ready', 'failed', 'skipped')",
            name="download_status",
        ),
        CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="size_non_negative"),
        CheckConstraint(
            "local_path IS NULL OR (substr(local_path, 1, 1) <> '/' AND instr(local_path, '..') = 0)",
            name="local_path_relative",
        ),
        ForeignKeyConstraint(
            ["comment_id", "content_item_id"],
            ["comments.id", "comments.content_item_id"],
            ondelete="CASCADE",
            name="fk_media_comment_content_comments",
        ),
        Index("ix_media_content_item_id", "content_item_id"),
        Index(
            "uq_media_content_position_url",
            "content_item_id",
            "position",
            "normalized_url",
            unique=True,
            sqlite_where=text("comment_id IS NULL"),
        ),
        Index(
            "uq_media_comment_position_url",
            "content_item_id",
            "comment_id",
            "position",
            "normalized_url",
            unique=True,
            sqlite_where=text("comment_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    content_item_id: Mapped[int] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), nullable=False
    )
    comment_id: Mapped[int | None] = mapped_column()
    position: Mapped[int] = mapped_column(nullable=False)
    media_type: Mapped[str] = mapped_column(String(16), nullable=False)
    original_url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_url: Mapped[str] = mapped_column(Text, nullable=False)
    local_path: Mapped[str | None] = mapped_column(Text)
    download_status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    mime_type: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    sha256: Mapped[str | None] = mapped_column(String(64))
    last_error: Mapped[str | None] = mapped_column(Text)
    retry_at: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
