# -*- encoding: utf-8 -*-
'''
file       : facts.py
Author     : zhizi
Date       : 2026-09-01 19:22:00
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 事实仓储写入 DTO 与关键词搜索结果

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Literal

AuthorizationStatus = Literal["unknown", "active", "expired", "revoked"]
ParseStatus = Literal["pending", "success", "failed"]
VisibilityStatus = Literal["visible", "unavailable", "deleted"]
MediaType = Literal["image", "video", "audio", "file"]
DownloadStatus = Literal["pending", "downloading", "ready", "failed", "skipped"]


@dataclass(frozen=True, slots=True)
class AccountFact:
    """描述账号仓储幂等写入所需的公开事实。"""

    uin: str
    observed_at: int
    nickname: str | None = None
    authorization_status: AuthorizationStatus = "unknown"


@dataclass(frozen=True, slots=True)
class SourceFact:
    """描述数据来源及采集器版本的稳定身份。"""

    account_id: str
    source_type: str
    target_uin: str
    observed_at: int
    endpoint: str = ""
    api_version: str = ""
    collector_version: str = ""


@dataclass(frozen=True, slots=True)
class RawRecordFact:
    """描述一次只追加的脱敏原始响应。"""

    source_id: str
    requested_at: int
    payload: str
    created_at: int
    request_summary: dict[str, Any] | None = None
    http_status: int | None = None
    content_type: str | None = None
    parse_status: ParseStatus = "pending"
    parse_error: str | None = None
    normalizer_version: str | None = None


@dataclass(frozen=True, slots=True)
class PostFact:
    """描述说说公共字段和模块扩展字段的一次完整观察。"""

    owner_account_id: str
    remote_id: str
    body: str
    first_seen_at: int
    last_seen_at: int
    author_uin: str | None = None
    author_name: str | None = None
    title: str = ""
    published_at: int | None = None
    raw_record_id: str | None = None
    visibility_status: VisibilityStatus = "visible"
    repost_remote_id: str | None = None
    device_name: str | None = None
    location_name: str | None = None
    longitude: float | None = None
    latitude: float | None = None


@dataclass(frozen=True, slots=True)
class CommentFact:
    """描述评论或回复的一次完整观察。"""

    content_item_id: str
    remote_id: str
    body: str
    first_seen_at: int
    last_seen_at: int
    parent_comment_id: str | None = None
    raw_record_id: str | None = None
    author_uin: str | None = None
    author_name: str | None = None
    published_at: int | None = None
    visibility_status: VisibilityStatus = "visible"


@dataclass(frozen=True, slots=True)
class MediaFact:
    """描述媒体观察；默认 pending 且无下载元数据时只更新引用，保留已有文件状态。"""

    content_item_id: str
    position: int
    media_type: MediaType
    original_url: str
    normalized_url: str
    observed_at: int
    comment_id: str | None = None
    local_path: str | None = None
    download_status: DownloadStatus = "pending"
    mime_type: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    last_error: str | None = None
    retry_at: int | None = None

    def __post_init__(self) -> None:
        """拒绝绝对路径和父目录跳转，避免不安全路径进入事实库。"""

        if self.local_path is None:
            return
        path = PurePosixPath(self.local_path)
        if path.is_absolute() or ".." in path.parts or "\\" in self.local_path:
            raise ValueError("local_path 必须是使用正斜杠且不含父目录跳转的相对路径")


@dataclass(frozen=True, slots=True)
class SearchHit:
    """表示一次关键词检索命中的事实实体及其所属内容。"""

    content_item_id: str
    entity_type: Literal["content_item", "comment"]
    entity_id: str
    snippet: str
    rank: float
