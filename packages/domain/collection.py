# -*- encoding: utf-8 -*-
'''
file       : collection.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-09-15 00:27:26
Description: 在线说说采集领域 DTO 与异常

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import dataclass
from typing import Any, Literal

CollectionMode = Literal["full", "incremental"]
CollectionRunStatus = Literal["pending", "running", "completed", "failed", "cancelled"]
CollectionPageStatus = Literal["pending", "running", "completed", "failed", "skipped"]


class CollectionError(RuntimeError):
    """表示在线采集请求、响应校验或持久化过程失败。"""


class CollectionTransportError(CollectionError):
    """表示网络连接、HTTP 状态或超时错误。"""


class CollectionResponseError(CollectionError):
    """表示 QQ 接口返回格式错误或业务错误。"""


@dataclass(frozen=True, slots=True)
class CollectionRunCreate:
    """描述创建采集运行所需的目标和分页参数。"""

    target_uin: str
    mode: CollectionMode
    page_size: int
    created_at: int
    since_published_at: int | None = None


@dataclass(frozen=True, slots=True)
class CollectionPageCreate:
    """描述一个 offset 页首次进入账本所需的信息。"""

    offset: int
    page_size: int
    requested_at: int


@dataclass(frozen=True, slots=True)
class CollectionPageResult:
    """描述接口返回的一页未经 ORM 耦合的消息数据。"""

    offset: int
    page_size: int
    items: tuple[dict[str, Any], ...]
    total: int | None
    raw_payload: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CollectionResult:
    """描述采集运行结束或失败时的公开结果。"""

    run_id: str
    status: CollectionRunStatus
    pages_completed: int
    imported_count: int
    failed_count: int
