# -*- encoding: utf-8 -*-
'''
file       : messages.py
Author     : zhizi
Date       : 2026-11-18 16:20:04
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 来源无关的说说、评论和媒体规范化对象

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import dataclass
from typing import Any

from packages.domain.facts import MediaType


class MessageNormalizationError(ValueError):
    """表示来源消息不满足可归档事实契约。"""


@dataclass(frozen=True, slots=True)
class NormalizedMedia:
    """表示从数据源提取的一条安全媒体引用。"""

    media_type: MediaType
    original_url: str
    normalized_url: str


@dataclass(frozen=True, slots=True)
class NormalizedComment:
    """表示包含嵌套回复和可选媒体的规范化评论。"""

    remote_id: str
    body: str
    author_uin: str | None = None
    author_name: str | None = None
    published_at: int | None = None
    media: tuple[NormalizedMedia, ...] = ()
    replies: tuple["NormalizedComment", ...] = ()


@dataclass(frozen=True, slots=True)
class NormalizedMessage:
    """表示与来源格式无关的说说事实聚合。"""

    remote_id: str
    body: str
    raw_payload: dict[str, Any]
    author_uin: str | None = None
    author_name: str | None = None
    published_at: int | None = None
    repost_remote_id: str | None = None
    device_name: str | None = None
    location_name: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    media: tuple[NormalizedMedia, ...] = ()
    comments: tuple[NormalizedComment, ...] = ()
