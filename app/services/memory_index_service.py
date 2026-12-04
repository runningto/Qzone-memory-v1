# -*- encoding: utf-8 -*-
'''
file       : memory_index_service.py
Author     : zhizi
Date       : 2026-11-09 14:56:57
LastEditors: zhizi
LastEditTime: 2026-11-09 14:56:57
Description: 持久索引任务处理、租约续约和版本确认

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import logging
import time
from contextlib import contextmanager
from threading import Event, Thread

from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import session_scope
from app.models import ContentItem, MemoryDocumentRow, MemoryJob
from packages.adapters.persistence.memory_repository import (
    claim_job,
    current_documents,
    enqueue_sync,
    replace_projection,
)
from packages.domain.memory import ProviderUnavailable


class MemoryIndexWorker:
    """串行处理索引 outbox，外部调用期间续租且不持有数据库事务。"""

    def __init__(self, session_factory, settings, embedding, vector) -> None:
        """注入持久仓储会话工厂、配置和窄模型/向量端口。"""
        self.factory, self.settings = session_factory, settings
        self.embedding, self.vector = embedding, vector

    @contextmanager
    def _heartbeat(self, job: dict):
        """独立短事务续约，停止处理后回收线程；抢占后的旧 owner 无法延长租约。"""
        stop = Event()

        def renew() -> None:
            """在外部模型执行期间延长当前 worker 所持的租约。"""
            while not stop.wait(self.settings.worker_lease_seconds / 3):
                try:
                    with session_scope(self.factory) as session:
                        session.execute(
                            update(MemoryJob)
                            .where(
                                MemoryJob.id == job["id"],
                                MemoryJob.lease_owner == job["lease_owner"],
                                MemoryJob.status == "running",
                            )
                            .values(
                                lease_expires_at=int(time.time())
                                + self.settings.worker_lease_seconds
                            )
                        )
                except SQLAlchemyError:
                    logging.getLogger(__name__).warning("memory_lease_renew_failed")

        thread = Thread(target=renew, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()

    def run_once(self) -> bool:
        """领取并完成一项可运行任务；失败指数退避，超过上限可显式重建重试。"""
        with session_scope(self.factory) as session:
            job = claim_job(
                session, self.settings.worker_lease_seconds, self.settings.worker_max_attempts
            )
        if job is None:
            return False
        error = None
        try:
            with self._heartbeat(job):
                if job["kind"] == "rebuild":
                    self._rebuild()
                else:
                    self._sync(job)
        except ProviderUnavailable as exc:
            error = (
                str(exc)
                if str(exc)
                in {"embedding_not_configured", "embedding_unavailable", "vector_unavailable"}
                else "provider_unavailable"
            )
        except Exception:  # noqa: BLE001 -- 任务边界只持久化固定错误分类。
            error = "index_failed"
        with session_scope(self.factory) as session:
            current = session.get(MemoryJob, job["id"])
            if current is None or current.lease_owner != job["lease_owner"]:
                return True
            changed = current.generation != job["generation"]
            if changed:
                current.status, current.attempts, current.retry_at = "pending", 0, 0
            elif error:
                current.status = (
                    "failed" if job["attempts"] >= self.settings.worker_max_attempts else "pending"
                )
                current.retry_at = int(time.time()) + min(300, 2 ** job["attempts"])
            else:
                current.status, current.force = "completed", False
            current.error_code = error
            current.lease_owner, current.lease_expires_at = None, None
            current.updated_at = int(time.time())
        return True

    def _rebuild(self) -> None:
        """枚举事实和残留投影入队，强制重写当前 collection，可重复执行。"""
        with session_scope(self.factory) as session:
            ids = set(session.scalars(select(ContentItem.public_id)))
            ids.update(session.scalars(select(MemoryDocumentRow.content_item_id)))
            for identifier in sorted(ids):
                enqueue_sync(session, identifier, force=True)

    def _sync(self, job: dict) -> None:
        """按版本写投影和向量；在成功后再次回表校验，旧结果不标记为已索引。"""
        identifier, signature = job["content_item_id"], self.settings.embedding_signature
        with session_scope(self.factory) as session:
            documents = current_documents(session, identifier)
            previous = session.scalars(
                select(MemoryDocumentRow).where(MemoryDocumentRow.content_item_id == identifier)
            ).all()
            if (
                documents
                and not job["force"]
                and len(previous) == len(documents)
                and {d.id: d.content_hash for d in documents}
                == {
                    d.id: d.content_hash
                    for d in previous
                    if d.indexed and d.embedding_signature == signature
                }
            ):
                return
            replace_projection(session, identifier, documents, signature)
        vectors = []
        for start in range(0, len(documents), self.settings.embedding_batch_size):
            vectors.extend(
                self.embedding.embed(
                    [
                        document.text
                        for document in documents[
                            start : start + self.settings.embedding_batch_size
                        ]
                    ]
                )
            )
        with session_scope(self.factory) as session:
            current = session.get(MemoryJob, job["id"])
            if current.lease_owner != job["lease_owner"]:
                return
        self.vector.replace(identifier, documents, vectors)
        with session_scope(self.factory) as session:
            fresh = current_documents(session, identifier)
            current = session.get(MemoryJob, job["id"])
            if current.lease_owner != job["lease_owner"]:
                return
            if fresh != documents:
                enqueue_sync(session, identifier)
                return
            if documents:
                session.execute(
                    update(MemoryDocumentRow)
                    .where(
                        MemoryDocumentRow.content_item_id == identifier,
                        MemoryDocumentRow.embedding_signature == signature,
                        MemoryDocumentRow.content_hash == documents[0].content_hash,
                    )
                    .values(indexed=True)
                )
            else:
                session.execute(
                    delete(MemoryDocumentRow).where(MemoryDocumentRow.content_item_id == identifier)
                )
