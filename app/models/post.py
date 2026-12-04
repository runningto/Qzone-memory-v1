# -*- encoding: utf-8 -*-
'''
file       : post.py
Author     : zhizi
Date       : 2026-09-01 19:15:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:15:00
Description: QQ 空间说说扩展事实模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import Float, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Post(Base):
    """保存仅属于说说模块的设备、转发与位置信息。"""

    __tablename__ = "posts"

    content_item_id: Mapped[int] = mapped_column(
        ForeignKey("content_items.id", ondelete="CASCADE"), primary_key=True
    )
    tid: Mapped[str] = mapped_column(String(255), nullable=False)
    repost_remote_id: Mapped[str | None] = mapped_column(String(255))
    device_name: Mapped[str | None] = mapped_column(String(255))
    location_name: Mapped[str | None] = mapped_column(Text)
    longitude: Mapped[float | None] = mapped_column(Float)
    latitude: Mapped[float | None] = mapped_column(Float)
