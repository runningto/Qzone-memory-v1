# -*- encoding: utf-8 -*-
'''
file       : __init__.py
Author     : zhizi
Date       : 2026-08-31 20:43:00
LastEditors: zhizi
LastEditTime: 2026-09-15 00:27:26
Description: 领域事实 DTO 与仓储契约公共导出

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from packages.domain.collection import (
    CollectionError,
    CollectionResponseError,
    CollectionResult,
    CollectionTransportError,
)
from packages.domain.facts import (
    AccountFact,
    CommentFact,
    MediaFact,
    PostFact,
    RawRecordFact,
    SearchHit,
    SourceFact,
)
from packages.domain.imports import (
    BackupImportError,
    ImportResult,
    ImportRunCreate,
    ImportRunStatus,
    NormalizedComment,
    NormalizedMedia,
    NormalizedMessage,
)
from packages.domain.repositories import FactReferenceError, FactRepository, SearchRepository

__all__ = [
    "AccountFact",
    "BackupImportError",
    "CollectionError",
    "CollectionResponseError",
    "CollectionResult",
    "CollectionTransportError",
    "CommentFact",
    "FactReferenceError",
    "FactRepository",
    "ImportResult",
    "ImportRunCreate",
    "ImportRunStatus",
    "MediaFact",
    "NormalizedComment",
    "NormalizedMedia",
    "NormalizedMessage",
    "PostFact",
    "RawRecordFact",
    "SearchHit",
    "SearchRepository",
    "SourceFact",
]
