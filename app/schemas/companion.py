# -*- encoding: utf-8 -*-
'''
file       : companion.py
Author     : zhizi
Date       : 2026-11-13 16:31:40
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: 拾落会话接口与受限模型规划契约

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.ai import CitationResponse


class UserText(BaseModel):
    """拒绝空白及未声明的字段，限制用户文本大小。"""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def non_blank(cls, value: str) -> str:
        """规范化首尾空白并拒绝无内容文本。"""
        if not value.strip():
            raise ValueError("内容不能为空")
        return value.strip()


class NoteRequest(UserText):
    """保存用户主动提交的跨会话记忆线索。"""

    text: str = Field(min_length=1, max_length=500)


class TurnRequest(UserText):
    """以客户端 UUID 保证成功轮次重试不会重复生成和写入。"""

    request_id: UUID


class ThreadResponse(BaseModel):
    """只暴露会话展示字段，不回传内部租约。"""

    id: str
    title: str
    created_at: int
    updated_at: int


class ThreadPage(BaseModel):
    """返回可继续翻页的本机会话列表。"""

    items: list[ThreadResponse]
    has_more: bool


class NoteResponse(BaseModel):
    """返回可管理的用户自述线索。"""

    id: str
    text: str
    created_at: int


class ToolTrace(BaseModel):
    """展示真实执行的查找范围及命中数量。"""

    query: str
    published_from: int | None = None
    published_to: int | None = None
    count: int
    mode: str


class MessageResponse(BaseModel):
    """保存与显示消息以及归档事实引用。"""

    id: int
    role: Literal["user", "assistant"]
    content: str
    created_at: int
    citations: list[CitationResponse] = Field(default_factory=list)
    tools: list[ToolTrace] = Field(default_factory=list)
    degraded: bool = False
    remembered: bool = False


class ThreadDetail(BaseModel):
    """按顺序返回最近一页消息及向前翻页游标。"""

    thread: ThreadResponse
    messages: list[MessageResponse]
    has_more: bool


class TurnResponse(BaseModel):
    """返回原子提交的一问一答，可用于幂等重放。"""

    user: MessageResponse
    assistant: MessageResponse


class SearchPlan(BaseModel):
    """只允许服务端已有的查找条件，禁止模型注入工具名或任意参数。"""

    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=300)
    published_from: int | None = Field(default=None, ge=0, le=4133951999)
    published_to: int | None = Field(default=None, ge=0, le=4133951999)

    @model_validator(mode="after")
    def valid_range(self):
        """检查生成的时间范围，异常规划回退原问题。"""
        if not self.query.strip():
            raise ValueError("查找词不能为空")
        if (
            self.published_from is not None
            and self.published_to is not None
            and self.published_from > self.published_to
        ):
            raise ValueError("日期范围错误")
        return self


class AgentPlan(BaseModel):
    """模型仅决定是否检索及受限查找式，不赋予执行权限。"""

    model_config = ConfigDict(extra="forbid")
    intent: Literal["recall", "conversation"]
    searches: list[SearchPlan] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def require_search(self):
        """回忆类问题必须实际查找证据。"""
        if self.intent == "recall" and not self.searches:
            raise ValueError("回忆问题缺少查找式")
        if self.intent == "conversation" and self.searches:
            raise ValueError("闲聊不执行查找")
        return self
