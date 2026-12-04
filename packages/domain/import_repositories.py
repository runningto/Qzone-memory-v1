# -*- encoding: utf-8 -*-
'''
file       : import_repositories.py
Author     : zhizi
Date       : 2026-09-14 22:23:35
LastEditors: zhizi
LastEditTime: 2026-09-14 22:23:35
Description: 备份导入运行仓储与事务工作单元协议

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from types import TracebackType
from typing import Protocol, Self

from packages.domain.imports import ImportRunCreate
from packages.domain.repositories import FactRepository


class ImportRunRepository(Protocol):
    """定义导入运行记录的创建与受控状态转换边界。"""

    def create(self, fact: ImportRunCreate) -> str:
        """创建待处理运行记录并返回公共 UUID。"""

        ...

    def mark_running(self, run_id: str, started_at: int) -> None:
        """将待处理运行标记为执行中。"""

        ...

    def mark_completed(
        self,
        run_id: str,
        *,
        account_id: str,
        source_id: str,
        total_count: int,
        imported_count: int,
        finished_at: int,
    ) -> None:
        """关联导入事实并记录成功计数和完成时间。"""

        ...

    def mark_failed(
        self,
        run_id: str,
        *,
        total_count: int,
        imported_count: int,
        failed_count: int,
        error_summary: str,
        finished_at: int,
    ) -> None:
        """记录失败计数和经过长度限制的错误摘要。"""

        ...


class ImportUnitOfWork(Protocol):
    """定义导入应用服务每个事务可使用的仓储集合。"""

    facts: FactRepository
    imports: ImportRunRepository

    def __enter__(self) -> Self:
        """打开事务并返回当前工作单元。"""

        ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None:
        """成功时提交，异常时回滚并关闭事务资源。"""

        ...
