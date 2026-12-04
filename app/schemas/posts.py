# -*- encoding: utf-8 -*-
'''
file       : posts.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-09-15 01:15:00
Description: 说说时间线和详情接口数据结构

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from pydantic import BaseModel, ConfigDict, Field


class MediaResponse(BaseModel):
    """描述媒体元数据及其本地访问状态。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    media_type: str
    original_url: str
    download_status: str
    mime_type: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
    local_url: str | None = None


class CommentResponse(BaseModel):
    """描述评论或回复及其嵌套回复。"""

    id: str
    author_uin: str | None = None
    author_name: str | None = None
    body: str
    published_at: int | None = None
    media: list[MediaResponse] = Field(default_factory=list)
    replies: list["CommentResponse"] = Field(default_factory=list)


class PostSummary(BaseModel):
    """描述时间线中的说说摘要。"""

    id: str
    remote_id: str
    author_uin: str | None = None
    author_name: str | None = None
    body: str
    published_at: int | None = None
    device_name: str | None = None
    location_name: str | None = None
    media: list[MediaResponse] = Field(default_factory=list)


class PostDetail(PostSummary):
    """描述说说详情及其评论树。"""

    repost_remote_id: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    comments: list[CommentResponse] = Field(default_factory=list)


class PostPage(BaseModel):
    """描述时间线分页响应。"""

    items: list[PostSummary]
    page: int
    page_size: int
    total: int
    has_next: bool
