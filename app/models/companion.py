# -*- encoding: utf-8 -*-
'''
file       : companion.py
Author     : zhizi
Date       : 2026-11-13 16:31:40
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: 拾落会话、消息与用户明确保存的长期线索

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import (
    JSON,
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


class CompanionThread(Base):
    """独立保存本机对话上下文和单轮生成租约，不更改归档事实。"""

    __tablename__ = "companion_threads"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_public_id)
    title: Mapped[str] = mapped_column(String(80), nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    turn_token: Mapped[str | None] = mapped_column(String(36))
    turn_expires: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class CompanionMessage(Base):
    """一问一答原子保存，记录幂等键、核对后的引用和实际工具轨迹。"""

    __tablename__ = "companion_messages"
    __table_args__ = (
        UniqueConstraint(
            "thread_id", "request_id", "role", name="uq_companion_message_request_role"
        ),
        CheckConstraint("role IN ('user', 'assistant')", name="role"),
        Index("ix_companion_messages_thread_id_id", "thread_id", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[str] = mapped_column(
        ForeignKey("companion_threads.id", ondelete="CASCADE"), nullable=False
    )
    request_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)


class CompanionNote(Base):
    """用户明确要求记住的跨会话线索，可逐条查看与删除。"""

    __tablename__ = "companion_notes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_public_id)
    text: Mapped[str] = mapped_column(String(500), nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
