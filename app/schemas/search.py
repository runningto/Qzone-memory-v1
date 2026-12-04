# -*- encoding: utf-8 -*-
'''
file       : search.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-11-09 14:58:20
Description: 关键词搜索接口数据结构

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class SearchRequest(BaseModel):
    """定义关键词搜索请求及有限结果集大小。"""

    query: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=20, ge=1, le=100)

    mode: Literal["keyword", "semantic", "hybrid"] = "keyword"
    account_id: str | None = Field(default=None, max_length=36)
    item_type: Literal["post"] | None = None
    published_from: int | None = Field(default=None, ge=0)
    published_to: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_range(self):
        """拒绝反向时间范围，避免静默返回空证据。"""
        if (
            self.published_from is not None
            and self.published_to is not None
            and self.published_from > self.published_to
        ):
            raise ValueError("起始时间不能晚于结束时间")
        return self

    @field_validator("query")
    @classmethod
    def validate_query(cls, value: str) -> str:
        """拒绝只包含空白的搜索词。"""

        normalized = value.strip()
        if not normalized:
            raise ValueError("搜索词不能为空")
        return normalized


class SearchHitResponse(BaseModel):
    """描述一条内容或评论搜索命中。"""

    content_item_id: str
    entity_type: str
    entity_id: str
    snippet: str
    rank: float


class SearchResponse(BaseModel):
    """描述关键词搜索结果集合。"""

    query: str
    hits: list[SearchHitResponse]
    requested_mode: str = "keyword"
    actual_mode: str = "keyword"
    degraded_reason: str | None = None
