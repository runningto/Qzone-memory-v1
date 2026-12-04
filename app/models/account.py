# -*- encoding: utf-8 -*-
'''
file       : account.py
Author     : zhizi
Date       : 2026-09-01 19:15:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:15:00
Description: 本地 QQ 账号事实模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import BigInteger, CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, generate_public_id


class Account(Base):
    """保存用于归档归属的 QQ 账号公开信息，不保存登录凭据。"""

    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(
            "authorization_status IN ('unknown', 'active', 'expired', 'revoked')",
            name="authorization_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    public_id: Mapped[str] = mapped_column(
        String(36), default=generate_public_id, unique=True, nullable=False
    )
    uin: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    nickname: Mapped[str | None] = mapped_column(String(255))
    authorization_status: Mapped[str] = mapped_column(String(16), default="unknown", nullable=False)
    created_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
