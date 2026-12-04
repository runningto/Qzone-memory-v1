# -*- encoding: utf-8 -*-
'''
file       : imports.py
Author     : zhizi
Date       : 2026-09-14 22:23:35
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 备份导入规范化数据与运行结果领域对象

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import dataclass
from typing import Literal

from packages.domain.messages import (
    NormalizedComment,
    NormalizedMedia,
    NormalizedMessage,
)

__all__ = [
    "BackupImportError",
    "ImportResult",
    "ImportRunCreate",
    "ImportRunStatus",
    "NormalizedComment",
    "NormalizedMedia",
    "NormalizedMessage",
]

ImportRunStatus = Literal["pending", "running", "completed", "failed"]


class BackupImportError(ValueError):
    """表示备份文件、格式或数据不满足导入契约。"""


@dataclass(frozen=True, slots=True)
class ImportRunCreate:
    """描述创建导入运行记录所需的不可变输入信息。"""

    target_uin: str
    source_format: str
    input_filename: str
    input_sha256: str
    created_at: int


@dataclass(frozen=True, slots=True)
class ImportResult:
    """描述应用服务完成导入后返回的运行结果。"""

    run_id: str
    status: ImportRunStatus
    total_count: int
    imported_count: int
    failed_count: int
