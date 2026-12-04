# -*- encoding: utf-8 -*-
'''
file       : collection_repository.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: SQLAlchemy 在线采集运行与分页账本仓储

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import json
from collections.abc import Callable
from types import TracebackType
from typing import Self

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Account, CollectionPage, CollectionRun, ContentItem, RawRecord, Source
from packages.adapters.persistence.fact_repository import SqlAlchemyFactRepository
from packages.domain.collection import (
    CollectionPageCreate,
    CollectionPageResult,
    CollectionRunCreate,
)
from packages.domain.repositories import FactReferenceError


class CollectionReferenceError(ValueError):
    """表示采集账本引用不存在或状态不允许。"""


class SqlAlchemyCollectionRepository:
    """使用外部 Session 实现采集运行和分页状态的幂等更新。"""

    def __init__(self, session: Session) -> None:
        """绑定由工作单元管理事务的 Session。"""

        self._session = session

    def _get_run(self, run_id: str) -> CollectionRun:
        """按公共 UUID 获取采集运行。"""

        run = self._session.scalar(select(CollectionRun).where(CollectionRun.public_id == run_id))
        if run is None:
            raise CollectionReferenceError(f"采集运行不存在: {run_id}")
        return run

    def _get_page(self, run: CollectionRun, offset: int) -> CollectionPage:
        """获取指定运行的 offset 页。"""

        page = self._session.scalar(
            select(CollectionPage).where(
                CollectionPage.collection_run_id == run.id,
                CollectionPage.offset == offset,
            )
        )
        if page is None:
            raise CollectionReferenceError(f"采集页不存在: run={run.public_id}, offset={offset}")
        return page

    def create_run(self, fact: CollectionRunCreate, account_id: str, source_id: str) -> str:
        """关联账号和来源，创建 running 状态的采集运行。"""

        account = self._session.scalar(select(Account).where(Account.public_id == account_id))
        source = self._session.scalar(select(Source).where(Source.public_id == source_id))
        if account is None:
            raise FactReferenceError(f"账号不存在: {account_id}")
        if source is None:
            raise FactReferenceError(f"来源不存在: {source_id}")
        if source.account_id != account.id:
            raise FactReferenceError("采集来源不属于目标账号")
        run = CollectionRun(
            account_id=account.id,
            source_id=source.id,
            target_uin=fact.target_uin,
            mode=fact.mode,
            status="running",
            page_size=fact.page_size,
            since_published_at=fact.since_published_at,
            created_at=fact.created_at,
            started_at=fact.created_at,
            updated_at=fact.created_at,
        )
        self._session.add(run)
        self._session.flush()
        return run.public_id

    def resume_run(
        self,
        run_id: str,
        *,
        target_uin: str,
        mode: str,
        page_size: int,
        started_at: int,
    ) -> None:
        """校验目标和分页参数后恢复失败、待处理或中断中的运行。"""

        run = self._get_run(run_id)
        if (run.target_uin, run.mode, run.page_size) != (target_uin, mode, page_size):
            raise CollectionReferenceError("恢复运行的目标、模式或页大小与原运行不一致")
        if run.status not in {"failed", "pending", "running"}:
            raise CollectionReferenceError(f"采集运行不能从 {run.status} 恢复")
        run.status = "running"
        run.started_at = started_at
        run.finished_at = None
        run.error_summary = None
        run.updated_at = started_at
        self._session.flush()

    def begin_page(self, run_id: str, fact: CollectionPageCreate) -> None:
        """创建或重试页面并递增请求尝试次数。"""

        run = self._get_run(run_id)
        if run.status != "running":
            raise CollectionReferenceError(f"采集运行当前不可请求页面: {run.status}")
        page = self._session.scalar(
            select(CollectionPage).where(
                CollectionPage.collection_run_id == run.id,
                CollectionPage.offset == fact.offset,
            )
        )
        if page is None:
            page = CollectionPage(
                collection_run_id=run.id,
                offset=fact.offset,
                page_size=fact.page_size,
                status="running",
                attempt_count=1,
                requested_at=fact.requested_at,
            )
            self._session.add(page)
        else:
            page.status = "running"
            page.attempt_count += 1
            page.requested_at = fact.requested_at
            page.finished_at = None
            page.error_summary = None
        self._session.flush()

    def complete_page(
        self,
        run_id: str,
        offset: int,
        *,
        item_count: int,
        raw_record_id: str,
        finished_at: int,
    ) -> None:
        """标记页面成功并关联已保存的原始响应。"""

        run = self._get_run(run_id)
        page = self._get_page(run, offset)
        raw = self._session.scalar(select(RawRecord).where(RawRecord.public_id == raw_record_id))
        if raw is None:
            raise CollectionReferenceError(f"原始记录不存在: {raw_record_id}")
        page.status = "completed"
        page.item_count = item_count
        page.raw_record_id = raw.id
        page.finished_at = finished_at
        page.error_summary = None
        run.updated_at = finished_at
        self._session.flush()

    def fail_page(self, run_id: str, offset: int, error_summary: str, finished_at: int) -> None:
        """标记页面失败并将运行置为 failed，保留之前成功页面。"""

        run = self._get_run(run_id)
        page = self._get_page(run, offset)
        page.status = "failed"
        page.finished_at = finished_at
        page.error_summary = error_summary[:2000]
        run.status = "failed"
        run.failed_count += 1
        imported = self._session.scalar(
            select(func.coalesce(func.sum(CollectionPage.item_count), 0)).where(
                CollectionPage.collection_run_id == run.id,
                CollectionPage.status == "completed",
            )
        )
        run.imported_count = int(imported or 0)
        run.error_summary = error_summary[:2000]
        run.finished_at = finished_at
        run.updated_at = finished_at
        self._session.flush()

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
        """更新运行最终状态和规范化事实计数。"""

        run = self._get_run(run_id)
        if status not in {"completed", "failed", "cancelled"}:
            raise ValueError(f"不支持的采集完成状态: {status}")
        run.status = status
        run.imported_count = imported_count
        run.failed_count = failed_count
        if total_count is not None:
            run.total_count = total_count
        run.finished_at = finished_at
        run.updated_at = finished_at
        self._session.flush()

    def page_completed(self, run_id: str, offset: int) -> bool:
        """判断指定 offset 是否已经成功提交。"""

        run = self._get_run(run_id)
        page = self._session.scalar(
            select(CollectionPage).where(
                CollectionPage.collection_run_id == run.id,
                CollectionPage.offset == offset,
            )
        )
        return page is not None and page.status == "completed"

    def progress(self, run_id: str) -> tuple[int, int, int | None]:
        """返回成功页数、成功页条目总数和运行已记录的最大发布时间。"""

        run = self._get_run(run_id)
        pages = self._session.scalar(
            select(func.count())
            .select_from(CollectionPage)
            .where(
                CollectionPage.collection_run_id == run.id,
                CollectionPage.status == "completed",
            )
        )
        imported = self._session.scalar(
            select(func.coalesce(func.sum(CollectionPage.item_count), 0)).where(
                CollectionPage.collection_run_id == run.id,
                CollectionPage.status == "completed",
            )
        )
        return int(pages or 0), int(imported or 0), run.since_published_at

    def completed_page(self, run_id: str, offset: int) -> CollectionPageResult | None:
        """从已提交原始记录恢复分页位置，不按请求页大小推断实际返回数量。"""

        run = self._get_run(run_id)
        page = self._session.scalar(
            select(CollectionPage).where(
                CollectionPage.collection_run_id == run.id,
                CollectionPage.offset == offset,
                CollectionPage.status == "completed",
            )
        )
        if page is None:
            return None
        raw = self._session.get(RawRecord, page.raw_record_id)
        if raw is None:
            raise CollectionReferenceError("已完成采集页缺少原始记录，无法安全恢复")
        payload = json.loads(raw.payload)
        items = payload.get("msglist")
        if not isinstance(items, list) or len(items) != page.item_count:
            raise CollectionReferenceError("已完成采集页条数与原始记录不一致")
        return CollectionPageResult(
            offset=offset,
            page_size=page.page_size,
            items=tuple(items),
            total=int(payload["total"]) if payload.get("total") is not None else None,
            raw_payload=payload,
        )

    def latest_published_at(self, account_id: str) -> int | None:
        """按账号公共 UUID 查询已有说说的最新发布时间。"""

        account = self._session.scalar(select(Account).where(Account.public_id == account_id))
        if account is None:
            raise FactReferenceError(f"账号不存在: {account_id}")
        return self._session.scalar(
            select(func.max(ContentItem.published_at)).where(
                ContentItem.owner_account_id == account.id,
                ContentItem.item_type == "post",
            )
        )


class SqlAlchemyCollectionUnitOfWork:
    """组合在线采集所需的事实仓储、账本仓储和 Session 事务。"""

    def __init__(
        self, session_factory: sessionmaker[Session], guard: Callable[[Session], None] | None = None
    ) -> None:
        """保存 Session 工厂并延迟创建会话。"""

        self._session_factory = session_factory
        self._guard = guard

    def __enter__(self) -> Self:
        """打开共享事务的两个仓储。"""

        self._session = self._session_factory()
        if self._guard:
            try:
                self._guard(self._session)
            except Exception:
                self._session.rollback()
                self._session.close()
                raise
        self.facts = SqlAlchemyFactRepository(self._session)
        self.collections = SqlAlchemyCollectionRepository(self._session)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool:
        """无异常提交，有异常回滚，并关闭 Session。"""

        del exc_value, traceback
        try:
            if exc_type is None:
                self._session.commit()
            else:
                self._session.rollback()
        finally:
            self._session.close()
        return False


class SqlAlchemyCollectionUnitOfWorkFactory:
    """为每个采集页事务创建新的工作单元。"""

    def __init__(
        self, session_factory: sessionmaker[Session], guard: Callable[[Session], None] | None = None
    ) -> None:
        """保存可复用 Session 工厂。"""

        self._session_factory = session_factory
        self._guard = guard

    def __call__(self) -> SqlAlchemyCollectionUnitOfWork:
        """创建尚未进入上下文的工作单元。"""

        return SqlAlchemyCollectionUnitOfWork(self._session_factory, self._guard)
