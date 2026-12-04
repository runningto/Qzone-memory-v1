# -*- encoding: utf-8 -*-
'''
file       : collection_repositories.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 在线采集账本仓储与工作单元协议

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from types import TracebackType
from typing import Protocol, Self

from packages.domain.collection import (
    CollectionPageCreate,
    CollectionPageResult,
    CollectionRunCreate,
)
from packages.domain.repositories import FactRepository


class CollectionRepository(Protocol):
    """定义采集运行和分页账本的持久化边界。"""

    def create_run(self, fact: CollectionRunCreate, account_id: str, source_id: str) -> str:
        """创建 running 运行并返回公共 UUID。"""

        ...

    def resume_run(
        self,
        run_id: str,
        *,
        target_uin: str,
        mode: str,
        page_size: int,
        started_at: int,
    ) -> None:
        """校验原运行参数并将可恢复运行重新置为 running。"""

        ...

    def begin_page(self, run_id: str, fact: CollectionPageCreate) -> None:
        """创建或重试一个 offset 页并递增尝试次数。"""

        ...

    def complete_page(
        self,
        run_id: str,
        offset: int,
        *,
        item_count: int,
        raw_record_id: str,
        finished_at: int,
    ) -> None:
        """提交页成功状态、条数、原始记录引用和完成时间。"""

        ...

    def fail_page(self, run_id: str, offset: int, error_summary: str, finished_at: int) -> None:
        """记录当前页失败并将运行置为 failed。"""

        ...

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        imported_count: int,
        failed_count: int,
        total_count: int | None,
        finished_at: int,
    ) -> None:
        """记录运行最终状态和事实计数。"""

        ...

    def page_completed(self, run_id: str, offset: int) -> bool:
        """判断某个 offset 是否已成功，避免重复请求。"""

        ...

    def completed_page(self, run_id: str, offset: int) -> CollectionPageResult | None:
        """读取已提交页面，恢复实际条数、来源 ID 与总数，未完成时返回空。"""

        ...

    def progress(self, run_id: str) -> tuple[int, int, int | None]:
        """返回成功页数、已导入条数和冻结的增量水位。"""

        ...

    def latest_published_at(self, account_id: str) -> int | None:
        """查询账号已有说说的最新发布时间。"""

        ...


class CollectionUnitOfWork(Protocol):
    """定义采集页事务可使用的事实与账本仓储。"""

    facts: FactRepository
    collections: CollectionRepository

    def __enter__(self) -> Self:
        """打开事务工作单元。"""

        ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None:
        """提交或回滚事务。"""

        ...
