# -*- encoding: utf-8 -*-
'''
file       : ai.py
Author     : zhizi
Date       : 2026-11-09 15:07:28
LastEditors: zhizi
LastEditTime: 2026-11-09 15:07:28
Description: 证据问答请求及带引用响应数据契约

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from pydantic import BaseModel, Field, field_validator, model_validator


class AskRequest(BaseModel):
    """限定问题长度、证据数量及事实筛选范围。"""

    question: str = Field(min_length=1, max_length=1000)
    limit: int = Field(default=5, ge=1, le=10)
    account_id: str | None = Field(default=None, max_length=36)
    item_type: str | None = Field(default=None, pattern="^post$")
    published_from: int | None = Field(default=None, ge=0)
    published_to: int | None = Field(default=None, ge=0)

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        """拒绝空白问题，避免向模型发送无意义请求。"""
        if not value.strip():
            raise ValueError("问题不能为空")
        return value.strip()

    @model_validator(mode="after")
    def validate_range(self):
        """校验时间闭区间，保持与检索一致。"""
        if (
            self.published_from is not None
            and self.published_to is not None
            and self.published_from > self.published_to
        ):
            raise ValueError("起始时间不能晚于结束时间")
        return self


class CitationResponse(BaseModel):
    """返回服务端回表核对过的证据，时间与摘录不采用模型自报内容。"""

    number: int
    content_item_id: str
    published_at: int | None
    snippet: str


class AskResponse(BaseModel):
    """回答属于派生数据，附模型、证据和检索降级状态。"""

    run_id: str
    answer: str
    uncertain: bool
    citations: list[CitationResponse]
    model: str
    remote: bool
    retrieval_mode: str
    degraded_reason: str | None = None
