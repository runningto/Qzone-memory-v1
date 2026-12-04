# -*- encoding: utf-8 -*-
'''
file       : ai.py
Author     : zhizi
Date       : 2026-11-09 15:07:28
LastEditors: zhizi
LastEditTime: 2026-11-09 15:07:28
Description: 不保存私人问题或答案的模型调用审计模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import JSON, BigInteger, CheckConstraint, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, generate_public_id


class AIRun(Base):
    """仅保留模型版本、引用和计量，避免再次持久化私人证据。"""

    __tablename__ = "ai_runs"
    __table_args__ = (
        CheckConstraint("status IN ('completed', 'uncertain', 'failed')", name="status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_public_id)
    model: Mapped[str] = mapped_column(String(255), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    citation_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
