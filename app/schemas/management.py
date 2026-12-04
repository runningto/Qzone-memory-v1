# -*- encoding: utf-8 -*-
'''
file       : management.py
Author     : zhizi
Date       : 2026-10-04 13:20:00
LastEditors: zhizi
LastEditTime: 2026-10-10 17:14:54
Description: 账号、导入和在线采集管理接口数据结构

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AccountSessionRequest(BaseModel):
    """定义内存登录会话需要的账号公开信息和 Cookie。"""

    uin: str = Field(min_length=1, max_length=32)
    nickname: str | None = Field(default=None, max_length=255)
    cookie_header: str = Field(min_length=1, max_length=16000)
    remember: bool = False
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)

    @field_validator("uin", "cookie_header")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        """拒绝只包含空白的账号或 Cookie。"""

        normalized = value.strip()
        if not normalized:
            raise ValueError("字段不能为空")
        return normalized


class AccountResponse(BaseModel):
    """描述账号状态以及与其关联的本地事实数量。"""

    id: str
    uin: str
    nickname: str | None = None
    authorization_status: str
    session_ready: bool
    remembered: bool = False
    session_message: str = ''
    post_count: int
    media_count: int
    source_count: int
    last_updated_at: int


class AccountSessionResponse(BaseModel):
    """描述内存会话建立后的脱敏结果。"""

    account: AccountResponse
    g_tk_ready: bool
    message: str


class ImportRunResponse(BaseModel):
    """描述备份导入运行的状态和计数。"""

    id: str
    target_uin: str
    source_format: str
    input_filename: str
    status: str
    total_count: int
    imported_count: int
    failed_count: int
    error_summary: str | None = None
    created_at: int
    finished_at: int | None = None


class ImportResultResponse(BaseModel):
    """描述一次导入请求完成后的运行结果。"""

    run_id: str
    status: str
    total_count: int
    imported_count: int
    failed_count: int


class CollectionRequest(BaseModel):
    """定义在线采集目标、登录材料和分页模式。"""

    target_uin: str = Field(min_length=1, max_length=32)
    nickname: str | None = Field(default=None, max_length=255)
    cookie_header: str | None = Field(default=None, min_length=1, max_length=16000)
    login_uin: str | None = Field(default=None, min_length=1, max_length=32)
    run_id: str | None = Field(default=None, min_length=36, max_length=36)
    model_config = ConfigDict(extra='forbid', hide_input_in_errors=True)
    mode: str = Field(default="incremental", pattern="^(full|incremental)$")
    page_size: int = Field(default=20, ge=1, le=100)
    comment_page_size: int = Field(default=100, ge=1, le=100)

    @field_validator("target_uin", "cookie_header")
    @classmethod
    def validate_non_blank(cls, value: str | None) -> str | None:
        """拒绝只包含空白的采集目标或 Cookie。"""

        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("字段不能为空")
        return normalized


class CollectionResultResponse(BaseModel):
    """描述一次在线采集请求的运行结果。"""

    run_id: str
    status: str
    pages_completed: int
    imported_count: int
    failed_count: int


class CollectionRunResponse(BaseModel):
    """描述历史在线采集运行及其进度。"""

    id: str
    target_uin: str
    mode: str
    status: str
    page_size: int
    total_count: int
    imported_count: int
    failed_count: int
    error_summary: str | None = None
    created_at: int
    finished_at: int | None = None


class BrowserLoginRequest(BaseModel):
    """浏览器入口仅接收公开昵称和保存偏好，拒绝密码及其他字段。"""

    model_config = ConfigDict(extra='forbid')
    nickname: str | None = Field(default=None, max_length=255)
    remember: bool = False


class BrowserLoginResponse(BaseModel):
    """描述登录窗口状态，不向前端返回 Cookie。"""

    id: str
    status: str
    uin: str | None = None
    message: str
