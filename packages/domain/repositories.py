# -*- encoding: utf-8 -*-
'''
file       : repositories.py
Author     : zhizi
Date       : 2026-09-01 19:22:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:22:00
Description: 事实持久化与关键词检索仓储协议

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from typing import Protocol

from packages.domain.facts import (
    AccountFact,
    CommentFact,
    MediaFact,
    PostFact,
    RawRecordFact,
    SearchHit,
    SourceFact,
)


class FactReferenceError(ValueError):
    """表示写入事实引用了不存在或不属于当前聚合的实体。"""


class FactRepository(Protocol):
    """定义采集和导入用例可依赖的事实写入边界。"""

    def upsert_account(self, fact: AccountFact) -> str:
        """按 QQ UIN 幂等写入账号并返回公共 UUID。"""

        ...

    def upsert_source(self, fact: SourceFact) -> str:
        """按来源稳定键幂等写入来源并返回公共 UUID。"""

        ...

    def add_raw_record(self, fact: RawRecordFact) -> str:
        """追加原始记录并返回公共 UUID。"""

        ...

    def upsert_post(self, fact: PostFact) -> str:
        """按账号与远端 ID 幂等写入说说聚合并返回内容 UUID。"""

        ...

    def upsert_comment(self, fact: CommentFact) -> str:
        """按内容与远端 ID 幂等写入评论并返回评论 UUID。"""

        ...

    def upsert_media(self, fact: MediaFact) -> str:
        """按归属、位置和规范化 URL 幂等写入媒体并返回 UUID。"""

        ...


class SearchRepository(Protocol):
    """定义不依赖向量服务的事实关键词检索边界。"""

    def search(self, query: str, limit: int = 20) -> list[SearchHit]:
        """检索内容与评论并按相关度返回有限结果。"""

        ...

    def rebuild(self) -> None:
        """从普通事实表重建全部 FTS5 索引。"""

        ...
