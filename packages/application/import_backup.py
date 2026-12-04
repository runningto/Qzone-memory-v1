# -*- encoding: utf-8 -*-
'''
file       : import_backup.py
Author     : zhizi
Date       : 2026-09-14 22:23:35
LastEditors: zhizi
LastEditTime: 2026-11-25 15:05:57
Description: QZoneExport Messages 备份导入应用服务

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from packages.adapters.imports.qzone_export import QZoneExportMessagesParser
from packages.domain.facts import (
    AccountFact,
    CommentFact,
    MediaFact,
    PostFact,
    RawRecordFact,
    SourceFact,
)
from packages.domain.import_repositories import ImportUnitOfWork
from packages.domain.imports import (
    BackupImportError,
    ImportResult,
    ImportRunCreate,
    NormalizedComment,
    NormalizedMedia,
    NormalizedMessage,
)

NORMALIZER_VERSION = "qzone-export-messages-v2"


class MessagesParser(Protocol):
    """定义消息备份解析器供应用服务依赖注入。"""

    def read_file_bytes(self, path: Path) -> bytes:
        """读取并校验备份文件字节。"""

        ...

    def parse_bytes(self, payload: bytes) -> list[NormalizedMessage]:
        """将备份字节解析为规范化消息。"""

        ...


class ImportUnitOfWorkFactory(Protocol):
    """定义应用服务创建独立数据库事务的最小协议。"""

    def __call__(self) -> ImportUnitOfWork:
        """创建一个尚未进入上下文的新工作单元。"""

        ...


class BackupImportService:
    """编排 QZoneExport 消息解析、脱敏原文保存和事实幂等写入。"""

    def __init__(
        self,
        unit_of_work_factory: ImportUnitOfWorkFactory,
        *,
        parser: MessagesParser | None = None,
        clock: Callable[[], int] | None = None,
    ) -> None:
        """注入事务工厂、解析器和时钟，便于单元测试和后续 CLI/API 复用。"""

        self._unit_of_work_factory = unit_of_work_factory
        self._parser = parser or QZoneExportMessagesParser()
        self._clock = clock or (lambda: int(time.time()))

    def import_messages(
        self,
        path: Path,
        account_uin: str,
        account_nickname: str | None = None,
    ) -> ImportResult:
        """导入一个 Messages JSON 文件，失败时回滚事实并保留失败运行状态。"""

        normalized_uin = account_uin.strip()
        if not normalized_uin or len(normalized_uin) > 32:
            raise BackupImportError("账号 UIN 必须是长度不超过 32 的非空字符串")
        input_path = Path(path)
        file_bytes = self._parser.read_file_bytes(input_path)
        input_sha256 = hashlib.sha256(file_bytes).hexdigest()
        filename = input_path.name
        created_at = self._clock()
        with self._unit_of_work_factory() as unit:
            run_id = unit.imports.create(
                ImportRunCreate(
                    target_uin=normalized_uin,
                    source_format="qzone_export_messages",
                    input_filename=filename,
                    input_sha256=input_sha256,
                    created_at=created_at,
                )
            )
            unit.imports.mark_running(run_id, self._clock())

        total_count = imported_count = failed_count = 0
        try:
            messages = self._parser.parse_bytes(file_bytes)
            total_count = len(messages)
            with self._unit_of_work_factory() as unit:
                observed_at = self._clock()
                account_id = unit.facts.upsert_account(
                    AccountFact(
                        uin=normalized_uin,
                        nickname=account_nickname,
                        observed_at=observed_at,
                    )
                )
                source_id = unit.facts.upsert_source(
                    SourceFact(
                        account_id=account_id,
                        source_type="qzone_export",
                        endpoint="Messages/json/messages.json",
                        target_uin=normalized_uin,
                        api_version="",
                        collector_version=NORMALIZER_VERSION,
                        observed_at=observed_at,
                    )
                )
                for message in messages:
                    self._persist_message(
                        unit,
                        message,
                        account_id,
                        source_id,
                        observed_at,
                        normalized_uin,
                        account_nickname,
                    )
                    imported_count += 1
                unit.imports.mark_completed(
                    run_id,
                    account_id=account_id,
                    source_id=source_id,
                    total_count=total_count,
                    imported_count=imported_count,
                    finished_at=self._clock(),
                )
            return ImportResult(run_id, "completed", total_count, imported_count, 0)
        except Exception as exc:
            imported_count = 0
            failed_count = max(total_count, 1)
            try:
                with self._unit_of_work_factory() as unit:
                    unit.imports.mark_failed(
                        run_id,
                        total_count=total_count,
                        imported_count=imported_count,
                        failed_count=failed_count,
                        error_summary=f"{type(exc).__name__}: {exc}",
                        finished_at=self._clock(),
                    )
            except Exception as status_error:
                raise exc from status_error
            raise

    def _persist_message(
        self,
        unit: ImportUnitOfWork,
        message: NormalizedMessage,
        account_id: str,
        source_id: str,
        observed_at: int,
        account_uin: str,
        account_nickname: str | None,
    ) -> None:
        """在当前事实事务内写入原始记录、说说、评论和媒体。"""

        payload = json.dumps(
            message.raw_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        raw_record_id = unit.facts.add_raw_record(
            RawRecordFact(
                source_id=source_id,
                requested_at=observed_at,
                created_at=observed_at,
                payload=payload,
                content_type="application/json",
                parse_status="success",
                normalizer_version=NORMALIZER_VERSION,
            )
        )
        content_id = unit.facts.upsert_post(
            PostFact(
                owner_account_id=account_id,
                remote_id=message.remote_id,
                body=message.body,
                author_uin=message.author_uin or account_uin,
                author_name=message.author_name or account_nickname,
                published_at=message.published_at,
                raw_record_id=raw_record_id,
                first_seen_at=observed_at,
                last_seen_at=observed_at,
                repost_remote_id=message.repost_remote_id,
                device_name=message.device_name,
                location_name=message.location_name,
                longitude=message.longitude,
                latitude=message.latitude,
            )
        )
        self._persist_media(unit, content_id, message.media, observed_at)
        for comment in message.comments:
            self._persist_comment_tree(unit, content_id, raw_record_id, comment, observed_at)

    def _persist_comment_tree(
        self,
        unit: ImportUnitOfWork,
        content_id: str,
        raw_record_id: str,
        comment: NormalizedComment,
        observed_at: int,
        parent_id: str | None = None,
    ) -> None:
        """深度优先写入评论树，确保回复可引用已写入的父评论。"""

        comment_id = unit.facts.upsert_comment(
            CommentFact(
                content_item_id=content_id,
                remote_id=comment.remote_id,
                body=comment.body,
                author_uin=comment.author_uin,
                author_name=comment.author_name,
                published_at=comment.published_at,
                parent_comment_id=parent_id,
                raw_record_id=raw_record_id,
                first_seen_at=observed_at,
                last_seen_at=observed_at,
            )
        )
        self._persist_media(unit, content_id, comment.media, observed_at, comment_id)
        for reply in comment.replies:
            self._persist_comment_tree(
                unit, content_id, raw_record_id, reply, observed_at, comment_id
            )

    @staticmethod
    def _persist_media(
        unit: ImportUnitOfWork,
        content_id: str,
        media: tuple[NormalizedMedia, ...],
        observed_at: int,
        comment_id: str | None = None,
    ) -> None:
        """按集合位置写入媒体引用，媒体文件下载留给后续阶段。"""

        for position, item in enumerate(media):
            unit.facts.upsert_media(
                MediaFact(
                    content_item_id=content_id,
                    comment_id=comment_id,
                    position=position,
                    media_type=item.media_type,
                    original_url=item.original_url,
                    normalized_url=item.normalized_url,
                    observed_at=observed_at,
                )
            )
