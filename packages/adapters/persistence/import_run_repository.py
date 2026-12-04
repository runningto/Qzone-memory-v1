# -*- encoding: utf-8 -*-
'''
file       : import_run_repository.py
Author     : zhizi
Date       : 2026-09-14 22:23:35
LastEditors: zhizi
LastEditTime: 2026-09-14 22:23:35
Description: SQLAlchemy 导入运行仓储与事务工作单元实现

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from types import TracebackType
from typing import Self

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Account, ImportRun, Source
from packages.adapters.persistence.fact_repository import SqlAlchemyFactRepository
from packages.domain.imports import ImportRunCreate
from packages.domain.repositories import FactReferenceError


class ImportRunReferenceError(ValueError):
    """表示状态更新引用了不存在或状态不允许的导入运行。"""


class SqlAlchemyImportRunRepository:
    """使用外部 Session 持久化导入运行及其状态转换。"""

    def __init__(self, session: Session) -> None:
        """绑定由工作单元控制提交和回滚的 Session。"""

        self._session = session

    def _get_run(self, public_id: str) -> ImportRun:
        """按公共 UUID 获取导入运行，不存在时抛出明确错误。"""

        run = self._session.scalar(select(ImportRun).where(ImportRun.public_id == public_id))
        if run is None:
            raise ImportRunReferenceError(f"导入运行不存在: {public_id}")
        return run

    def _get_account(self, public_id: str) -> Account:
        """解析待关联账号的公共 UUID。"""

        account = self._session.scalar(select(Account).where(Account.public_id == public_id))
        if account is None:
            raise FactReferenceError(f"账号不存在: {public_id}")
        return account

    def _get_source(self, public_id: str) -> Source:
        """解析待关联来源的公共 UUID。"""

        source = self._session.scalar(select(Source).where(Source.public_id == public_id))
        if source is None:
            raise FactReferenceError(f"来源不存在: {public_id}")
        return source

    def create(self, fact: ImportRunCreate) -> str:
        """创建状态为 pending 且计数归零的导入运行。"""

        run = ImportRun(
            target_uin=fact.target_uin,
            source_format=fact.source_format,
            input_filename=fact.input_filename,
            input_sha256=fact.input_sha256,
            status="pending",
            total_count=0,
            imported_count=0,
            failed_count=0,
            created_at=fact.created_at,
            updated_at=fact.created_at,
        )
        self._session.add(run)
        self._session.flush()
        return run.public_id

    def mark_running(self, run_id: str, started_at: int) -> None:
        """只允许 pending 运行进入 running 状态。"""

        run = self._get_run(run_id)
        if run.status != "pending":
            raise ImportRunReferenceError(f"导入运行不能从 {run.status} 转为 running")
        run.status = "running"
        run.started_at = started_at
        run.updated_at = started_at
        self._session.flush()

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
        """只允许 running 运行完成，并关联本次导入使用的账号与来源。"""

        run = self._get_run(run_id)
        if run.status != "running":
            raise ImportRunReferenceError(f"导入运行不能从 {run.status} 转为 completed")
        account = self._get_account(account_id)
        source = self._get_source(source_id)
        if source.account_id != account.id:
            raise FactReferenceError("导入运行的来源不属于指定账号")
        run.account_id = account.id
        run.source_id = source.id
        run.status = "completed"
        run.total_count = total_count
        run.imported_count = imported_count
        run.failed_count = 0
        run.finished_at = finished_at
        run.error_summary = None
        run.updated_at = finished_at
        self._session.flush()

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
        """把未结束运行标记为失败，并限制持久化错误摘要长度。"""

        run = self._get_run(run_id)
        if run.status not in {"pending", "running"}:
            raise ImportRunReferenceError(f"导入运行不能从 {run.status} 转为 failed")
        run.status = "failed"
        run.total_count = total_count
        run.imported_count = imported_count
        run.failed_count = failed_count
        run.finished_at = finished_at
        run.error_summary = error_summary[:2000]
        run.updated_at = finished_at
        self._session.flush()


class SqlAlchemyImportUnitOfWork:
    """为导入服务组合事实仓储、运行仓储和单次数据库事务。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        """保存 Session 工厂，进入上下文时再分配数据库资源。"""

        self._session_factory = session_factory

    def __enter__(self) -> Self:
        """打开 Session 并创建共享同一事务的两个仓储。"""

        self._session = self._session_factory()
        self.facts = SqlAlchemyFactRepository(self._session)
        self.imports = SqlAlchemyImportRunRepository(self._session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        """无异常时提交，否则回滚，并始终关闭 Session。"""

        del exc_value, traceback
        try:
            if exc_type is None:
                self._session.commit()
            else:
                self._session.rollback()
        finally:
            self._session.close()
        return False


class SqlAlchemyImportUnitOfWorkFactory:
    """为每个应用服务事务创建新的 SQLAlchemy 工作单元。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        """保存可复用且线程安全的 Session 工厂。"""

        self._session_factory = session_factory

    def __call__(self) -> SqlAlchemyImportUnitOfWork:
        """返回尚未进入事务的新工作单元。"""

        return SqlAlchemyImportUnitOfWork(self._session_factory)
