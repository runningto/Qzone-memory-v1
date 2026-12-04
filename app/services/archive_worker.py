# -*- encoding: utf-8 -*-
'''
file       : archive_worker.py
Author     : zhizi
Date       : 2026-11-18 16:55:10
LastEditors: zhizi
LastEditTime: 2026-11-25 16:05:20
Description: 持久归档 worker 的租约、采集恢复、媒体下载与缺失汇总

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import hashlib
import json
import logging
import time
from contextlib import contextmanager
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError

from app.core.database import session_scope
from app.models import (
    Account,
    BackupJob,
    BackupMediaTask,
    CollectionPage,
    CollectionRun,
    ContentItem,
    Media,
    RawRecord,
)
from packages.adapters.media.local_storage import (
    HttpxMediaDownloader,
    LocalMediaStorage,
    MediaDownloadError,
)
from packages.adapters.persistence import SqlAlchemyCollectionUnitOfWorkFactory
from packages.adapters.persistence.backup_repository import (
    claim_job,
    require_lease,
    reserve_request,
)
from packages.adapters.persistence.backup_snapshot import SqliteBackupSnapshot
from packages.adapters.qzone.client import HttpxTransport, QZoneListClient
from packages.adapters.qzone.media_source import QZoneMediaSource
from packages.adapters.qzone.session_bridge import SessionUnavailable
from packages.application.collect_posts import PostsCollectionService
from packages.application.portable_backup import PortableBackupService
from packages.domain.backups import ArchiveInterrupted, ArchiveLoginRequired, ArchiveRateLimited
from packages.domain.collection import CollectionError, CollectionTransportError
from packages.domain.portable import BackupValidationError


def contains_error(error: Exception, kind) -> bool:
    """跨采集包装异常识别固定错误类别，不持久化潜在敏感错误文本。"""
    seen = set()
    while error and id(error) not in seen:
        if isinstance(error, kind):
            return True
        seen.add(id(error))
        error = error.__cause__ or error.__context__
    return False


class PacedTransport:
    """为自有 HTTP 客户端统一增加账号限速和执行权检查。"""

    def __init__(self, transport, before_request):
        """注入真实或测试传输和请求前检查点。"""
        self.transport, self.before_request = transport, before_request

    def get(self, *args, **kwargs):
        """在实际发送前预留账号额度，暂停或失效会话不会继续请求。"""
        self.before_request()
        return self.transport.get(*args, **kwargs)


class ArchiveWorker:
    """独立进程领取归档，网络阶段不持有数据库事务，结果使用租约保护。"""

    def __init__(
        self,
        factory,
        settings,
        sessions,
        *,
        stop=None,
        transport_factory=None,
        storage_factory=None,
    ):
        """注入数据库、会话端口和下载/传输工厂，测试不访问真实账号。"""
        self.factory, self.settings, self.sessions = factory, settings, sessions
        self.stop = stop or Event()
        self.transport_factory = transport_factory or HttpxTransport
        self.storage_factory = storage_factory

    def _check(self, token: dict, *, session_required=True) -> None:
        """检查控制状态、有效租约与当前会话，退出信号也只在安全边界生效。"""
        if self.stop.is_set():
            raise ArchiveInterrupted("归档 worker 正在退出")
        with session_scope(self.factory) as session:
            job = require_lease(session, token)
            login = job.login_uin
        if session_required:
            self.sessions.get(login)

    def _pace(self, token: dict) -> None:
        """短事务预留请求额度，可中断等待且每次请求重新检查会话。"""
        self._check(token)
        with session_scope(self.factory) as session:
            job = session.get(BackupJob, token["id"])
            login = job.login_uin
        with session_scope(self.factory) as session:
            delay = reserve_request(session, login, self.settings.archive_request_interval_seconds)
        deadline = time.monotonic() + delay
        while time.monotonic() < deadline:
            if self.stop.wait(min(0.25, deadline - time.monotonic())):
                raise ArchiveInterrupted("归档 worker 正在退出")
            self._check(token)
        self._check(token)

    @contextmanager
    def _heartbeat(self, token):
        """外部网络期间续租，旧 owner 或已过期租约不能重新延长执行权。"""
        stopped = Event()

        def renew():
            """独立短事务续约，不输出任何底层异常参数。"""
            while not stopped.wait(self.settings.archive_lease_seconds / 3):
                now = int(time.time())
                try:
                    with session_scope(self.factory) as session:
                        session.execute(
                            update(BackupJob)
                            .where(
                                BackupJob.id == token["id"],
                                BackupJob.lease_owner == token["owner"],
                                BackupJob.status == "running",
                                BackupJob.lease_expires_at > now,
                            )
                            .values(lease_expires_at=now + self.settings.archive_lease_seconds)
                        )
                except SQLAlchemyError:
                    logging.getLogger(__name__).warning("archive_lease_renew_failed")

        thread = Thread(target=renew, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stopped.set()
            thread.join()

    def run_once(self) -> bool:
        """处理一项父任务，控制/会话错误不重试，临时网络错误持久退避。"""
        with session_scope(self.factory) as session:
            token = claim_job(session, self.settings.archive_lease_seconds)
        if token is None:
            return False
        try:
            with self._heartbeat(token):
                self._execute(token)
        except Exception as error:  # noqa: BLE001 -- 任务边界只保存固定分类。
            with session_scope(self.factory) as session:
                job = session.get(BackupJob, token["id"])
                if job.lease_owner == token["owner"] and job.status == "running":
                    if contains_error(error, ArchiveInterrupted):
                        job.status, job.error_code = "pending", "worker_interrupted"
                    elif contains_error(error, (SessionUnavailable, ArchiveLoginRequired)):
                        job.status, job.error_code = "waiting_login", "login_required"
                    elif contains_error(error, (CollectionTransportError, ArchiveRateLimited)):
                        job.status = (
                            "failed"
                            if job.attempts >= self.settings.archive_max_attempts
                            else "pending"
                        )
                        job.error_code = "source_temporarily_unavailable"
                        job.retry_at = int(time.time()) + min(300, 2**job.attempts)
                    elif job.phase == "exporting":
                        job.status = "failed"
                        job.error_code = (
                            "export_validation_failed"
                            if isinstance(error, BackupValidationError)
                            else "export_storage_failed"
                            if isinstance(error, OSError)
                            else "export_failed"
                        )
                        logging.getLogger(__name__).warning(
                            "archive_export_failed code=%s exception_type=%s",
                            job.error_code,
                            type(error).__name__,
                        )
                    else:
                        job.status, job.error_code = "failed", "archive_failed"
                    job.updated_at = int(time.time())
        finally:
            with session_scope(self.factory) as session:
                job = session.get(BackupJob, token["id"])
                if job and job.lease_owner == token["owner"]:
                    job.lease_owner = job.lease_expires_at = None
        return True

    def _execute(self, token) -> None:
        """恢复页账本后枚举持久媒体任务，成功资产不依赖请求或页面生命周期。"""
        self._check(token, session_required=False)
        with session_scope(self.factory) as session:
            job = require_lease(session, token)
            target, login, mode, size, run_id, phase = (
                job.target_uin,
                job.login_uin,
                job.mode,
                job.page_size,
                job.collection_run_id,
                job.phase,
            )
        if phase in {"exporting", "ready_for_export"}:
            self._export(token)
            return
        self._check(token)
        credentials = self.sessions.get(login)
        transport = self.transport_factory()
        client = QZoneListClient(credentials, PacedTransport(transport, lambda: self._pace(token)))
        try:
            with session_scope(self.factory) as session:
                run = (
                    session.scalar(select(CollectionRun).where(CollectionRun.public_id == run_id))
                    if run_id
                    else None
                )
                collection_complete = run is not None and run.status == "completed"
            if phase == "collecting" or not collection_complete:
                with session_scope(self.factory) as session:
                    require_lease(session, token).phase = "collecting"

                def save_run(identifier):
                    """在首个网络请求前持久关联采集账本，崩溃后不重建任务。"""
                    with session_scope(self.factory) as session:
                        current = require_lease(session, token)
                        current.collection_run_id = identifier

                with session_scope(self.factory) as session:
                    run = (
                        session.scalar(
                            select(CollectionRun).where(CollectionRun.public_id == run_id)
                        )
                        if run_id
                        else None
                    )
                    already_done = run is not None and run.status == "completed"
                if not already_done:
                    PostsCollectionService(
                        SqlAlchemyCollectionUnitOfWorkFactory(
                            self.factory, guard=lambda session: require_lease(session, token)
                        ),
                        client,
                        checkpoint=lambda: self._check(token),
                        on_run_created=save_run,
                    ).collect(target, mode=mode, page_size=size, run_id=run_id)
                with session_scope(self.factory) as session:
                    current = require_lease(session, token)
                    current.phase = "media"
            self._enqueue_media(token, target)
            self._download_media(token, target, credentials, QZoneMediaSource(client))
            self._finish(token)
            with session_scope(self.factory) as session:
                exporting = session.get(BackupJob, token["id"]).phase == "exporting"
            if exporting:
                self._export(token)
        finally:
            transport.close()

    def _enqueue_media(self, token, target) -> None:
        """为目标账号已观察到的全部媒体建立幂等子账本，不仅限于本次新说说。"""
        with session_scope(self.factory) as session:
            require_lease(session, token)
            identifiers = session.scalars(
                select(Media.public_id)
                .join(ContentItem, Media.content_item_id == ContentItem.id)
                .join(Account, ContentItem.owner_account_id == Account.id)
                .where(Account.uin == target)
            ).all()
            existing = set(
                session.scalars(
                    select(BackupMediaTask.media_id).where(BackupMediaTask.job_id == token["id"])
                )
            )
            for identifier in identifiers:
                if identifier not in existing:
                    session.add(BackupMediaTask(job_id=token["id"], media_id=identifier))

    def _storage(self, token, credentials):
        """构造受控下载器，所有文件入库前再次验证控制状态与租约。"""
        check = lambda: self._check(token)
        if self.storage_factory:
            return self.storage_factory(check)
        return LocalMediaStorage(
            self.settings.data_dir / "media",
            HttpxMediaDownloader(
                credentials=credentials, checkpoint=check, before_request=lambda: self._pace(token)
            ),
            checkpoint=check,
        )

    def _download_media(self, token, target, credentials, source) -> None:
        """逐项下载与校验媒体，单文件失败保留文本并继续其它资源。"""
        storage = self._storage(token, credentials)
        with session_scope(self.factory) as session:
            task_ids = list(
                session.scalars(
                    select(BackupMediaTask.id)
                    .where(
                        BackupMediaTask.job_id == token["id"],
                        BackupMediaTask.status.in_({"pending", "ready"}),
                        BackupMediaTask.retry_at <= int(time.time()),
                    )
                    .order_by(BackupMediaTask.id)
                )
            )
        for identifier in task_ids:
            self._check(token)
            with session_scope(self.factory) as session:
                require_lease(session, token)
                task = session.get(BackupMediaTask, identifier)
                media = session.scalar(select(Media).where(Media.public_id == task.media_id))
                if media is None:
                    task.status, task.error_code = "failed", "media_missing"
                    continue
                post = session.get(ContentItem, media.content_item_id)
                identity, post_id, in_comment, media_type = (
                    media.normalized_url,
                    post.remote_id,
                    media.comment_id is not None,
                    media.media_type,
                )
                saved = (
                    (media.local_path, media.sha256, media.size_bytes, media.mime_type)
                    if media.download_status == "ready"
                    else None
                )
            stored = None
            valid = False
            try:
                if saved and all(value is not None for value in saved):
                    path = storage.resolve_ready_path(saved[0])
                    if path.is_file() and path.stat().st_size == saved[2]:
                        digest = hashlib.sha256()
                        with path.open("rb") as content:
                            while block := content.read(1024 * 1024):
                                self._check(token)
                                digest.update(block)
                        valid = digest.hexdigest() == saved[1] and (
                            media_type != "video" or saved[3].startswith("video/")
                        )
                if not valid:
                    with session_scope(self.factory) as session:
                        require_lease(session, token)
                        session.get(BackupMediaTask, identifier).attempts += 1
                    url = source.resolve(
                        target, post_id, identity, in_comment=in_comment, media_type=media_type
                    )
                    stored = storage.store_from_url(url, self.settings.media_download_max_bytes)
                    if media_type == "video" and not stored.mime_type.startswith("video/"):
                        raise MediaDownloadError(
                            "视频来源返回了非视频文件", code="media_content_type_invalid"
                        )
                with session_scope(self.factory) as session:
                    require_lease(session, token)
                    task = session.get(BackupMediaTask, identifier)
                    media = session.scalar(select(Media).where(Media.public_id == task.media_id))
                    if stored:
                        media.local_path, media.sha256, media.size_bytes = (
                            stored.relative_path,
                            stored.sha256,
                            stored.size_bytes,
                        )
                        media.mime_type, media.download_status, media.last_error = (
                            stored.mime_type,
                            "ready",
                            None,
                        )
                        media.retry_at = None
                        media.updated_at = int(time.time())
                    task.status, task.error_code = "ready", None
            except (
                ArchiveInterrupted,
                SessionUnavailable,
                ArchiveLoginRequired,
                ArchiveRateLimited,
            ):
                raise
            except (MediaDownloadError, CollectionError, OSError, ValueError) as error:
                if contains_error(
                    error,
                    (
                        ArchiveInterrupted,
                        SessionUnavailable,
                        ArchiveLoginRequired,
                        ArchiveRateLimited,
                    ),
                ):
                    raise
                with session_scope(self.factory) as session:
                    require_lease(session, token)
                    task = session.get(BackupMediaTask, identifier)
                    task.error_code = (
                        error.code
                        if isinstance(error, MediaDownloadError)
                        else "media_download_failed"
                    )
                    task.status = (
                        "failed"
                        if task.attempts >= self.settings.archive_max_attempts
                        else "pending"
                    )
                    task.retry_at = int(time.time()) + min(300, 2**task.attempts)
                    media = session.scalar(select(Media).where(Media.public_id == task.media_id))
                    if media and not valid:
                        media.download_status, media.last_error, media.retry_at = (
                            "failed",
                            task.error_code,
                            task.retry_at,
                        )

    def _finish(self, token) -> None:
        """汇总持久媒体状态与采集缺口，无待重试项时自动进入本地导出。"""
        with session_scope(self.factory) as session:
            job = require_lease(session, token)
            tasks = list(
                session.scalars(select(BackupMediaTask).where(BackupMediaTask.job_id == job.id))
            )
            pending = [task for task in tasks if task.status == "pending"]
            if pending:
                job.status = "pending"
                job.retry_at = min(task.retry_at for task in pending)
                return
            run = session.scalar(
                select(CollectionRun).where(CollectionRun.public_id == job.collection_run_id)
            )
            if run is None or run.status != "completed":
                raise CollectionError("采集账本尚未完成，不能结束全量归档")
            discovered = set(
                session.scalars(
                    select(Media.public_id)
                    .join(ContentItem)
                    .join(Account)
                    .where(Account.uin == job.target_uin)
                )
            )
            if discovered - {task.media_id for task in tasks}:
                raise CollectionError("存在未入队媒体，不能结束全量归档")
            records = session.scalars(
                select(RawRecord)
                .join(CollectionPage, CollectionPage.raw_record_id == RawRecord.id)
                .where(
                    CollectionPage.collection_run_id == run.id, CollectionPage.status == "completed"
                )
            )
            gaps = {
                "comments_unknown": 0,
                "replies_unknown": 0,
                "replies_incomplete": 0,
                "images_incomplete": 0,
                "not_refreshed": 0,
            }
            for raw in records:
                integrity = json.loads(raw.payload).get("_qzone_memory_integrity", {})
                for value in integrity.values():
                    if value.get("status") == "not_refreshed":
                        gaps["not_refreshed"] += 1
                        continue
                    if value.get("comments", {}).get("status") == "unknown":
                        gaps["comments_unknown"] += 1
                    reply = value.get("replies", {}).get("status", "unknown")
                    if reply in {"unknown", "incomplete"}:
                        gaps["replies_" + reply] += 1
                    media = value.get("media", {})
                    if media.get("expected_images") is not None and media[
                        "expected_images"
                    ] != media.get("observed_images"):
                        gaps["images_incomplete"] += 1
            failed = sum(task.status == "failed" for task in tasks)
            job.report = {
                "scope": "local_archive",
                "export_available": False,
                "media_ready": sum(task.status == "ready" for task in tasks),
                "media_failed": failed,
                "gaps": gaps,
            }
            job.phase, job.status = "exporting", "running"
            job.error_code = None
            job.updated_at = int(time.time())

    def _export(self, token) -> None:
        """无会话依赖生成固定快照成品，最终元数据只由仍持有效租约的 worker 确认。"""
        with session_scope(self.factory) as session:
            job = require_lease(session, token)
            identifier = job.report.get("export_id") or str(uuid4())
            job.phase = "exporting"
            job.report = {**job.report, "export_id": identifier}
            target = job.target_uin
            run = (
                session.scalar(
                    select(CollectionRun).where(CollectionRun.public_id == job.collection_run_id)
                )
                if job.collection_run_id
                else None
            )
            collection_status = run.status if run is not None else "not_started"
            tasks = list(
                session.scalars(select(BackupMediaTask).where(BackupMediaTask.job_id == job.id))
            )
            discovered = set(
                session.scalars(
                    select(Media.public_id)
                    .join(ContentItem)
                    .join(Account)
                    .where(Account.uin == target)
                )
            )
            pipeline_incomplete = not job.report.get("export_only") and (
                collection_status != "completed"
                or bool(discovered - {task.media_id for task in tasks})
                or any(task.status != "ready" for task in tasks)
            )
        result = PortableBackupService(
            SqliteBackupSnapshot(self.factory),
            self.settings.data_dir / "exports",
            self.settings.data_dir / "media",
        ).export(identifier, target, lambda: self._check(token, session_required=False))
        with session_scope(self.factory) as session:
            job = require_lease(session, token)
            job.report = {
                **job.report,
                **result,
                "pipeline_incomplete": bool(pipeline_incomplete),
                "collection_status": collection_status,
            }
            job.status, job.phase = "partial", "exported"
            job.error_code = (
                "archive_has_gaps"
                if result["media_missing"] or any(result["gaps"].values())
                else "source_completeness_unknown"
            )
            job.updated_at = int(time.time())
