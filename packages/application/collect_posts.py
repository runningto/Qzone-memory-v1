# -*- encoding: utf-8 -*-
'''
file       : collect_posts.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-11-25 15:48:22
Description: 在线 QQ 空间说说分页采集应用服务

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from typing import Any, Protocol

from packages.adapters.qzone.messages import QZoneMessagesNormalizer
from packages.adapters.qzone.payloads import declared_count, extract_comments
from packages.domain.collection import (
    CollectionError,
    CollectionMode,
    CollectionPageCreate,
    CollectionPageResult,
    CollectionResult,
    CollectionRunCreate,
)
from packages.domain.collection_repositories import CollectionUnitOfWork
from packages.domain.facts import (
    AccountFact,
    CommentFact,
    MediaFact,
    PostFact,
    RawRecordFact,
    SourceFact,
)
from packages.domain.messages import NormalizedComment, NormalizedMessage

NORMALIZER_VERSION = "qzone-pc-messages-v3"


class CollectionUnitOfWorkFactory(Protocol):
    """定义采集服务创建独立页面事务的协议。"""

    def __call__(self) -> CollectionUnitOfWork:
        """创建尚未进入上下文的新工作单元。"""

        ...


class MessagesPageClient(Protocol):
    """定义采集应用服务所需的说说分页客户端。"""

    def list_messages(
        self, target_uin: str, *, offset: int, page_size: int
    ) -> CollectionPageResult:
        """请求并返回一个经过结构校验的说说页面。"""

        ...

    def get_message_detail(self, target_uin: str, remote_id: str) -> dict[str, Any]:
        """请求单条说说的未截断详情。"""

        ...

    def get_message_comments(
        self, target_uin: str, remote_id: str, *, offset: int, page_size: int
    ) -> dict[str, Any]:
        """请求单条说说的评论页面。"""

        ...


class MessagesNormalizer(Protocol):
    """定义在线消息规范化和原始响应脱敏边界。"""

    def normalize_items(self, values: Sequence[Any]) -> list[NormalizedMessage]:
        """把消息对象数组转换为规范化消息。"""

        ...

    def sanitize_payload(self, value: Any) -> Any:
        """返回移除凭据和 URL 签名后的 JSON 值。"""

        ...


class PostsCollectionService:
    """按页请求 PC 说说接口并原子写入页面账本与事实数据。"""

    def __init__(
        self,
        unit_of_work_factory: CollectionUnitOfWorkFactory,
        client: MessagesPageClient,
        *,
        parser: MessagesNormalizer | None = None,
        clock: Callable[[], int] | None = None,
        checkpoint: Callable[[], None] | None = None,
        on_run_created: Callable[[str], None] | None = None,
    ) -> None:
        """注入账本事务工厂、QQ 客户端、规范化器和时钟。"""

        self._unit_of_work_factory = unit_of_work_factory
        self._client = client
        self._parser = parser or QZoneMessagesNormalizer()
        self._clock = clock or (lambda: int(time.time()))
        self._checkpoint = checkpoint or (lambda: None)
        self._on_run_created = on_run_created or (lambda _identifier: None)

    def collect(
        self,
        target_uin: str,
        *,
        account_nickname: str | None = None,
        mode: CollectionMode = "incremental",
        page_size: int = 20,
        comment_page_size: int = 100,
        run_id: str | None = None,
    ) -> CollectionResult:
        """执行可恢复分页采集，失败页保留账本并抛出可分类异常。"""

        normalized_uin = target_uin.strip()
        if not normalized_uin or len(normalized_uin) > 32:
            raise ValueError("目标 UIN 必须是长度不超过 32 的非空字符串")
        if mode not in {"full", "incremental"} or page_size <= 0 or comment_page_size <= 0:
            raise ValueError("mode、page_size 或 comment_page_size 参数无效")
        created_at = self._clock()
        with self._unit_of_work_factory() as unit:
            account_id = unit.facts.upsert_account(
                AccountFact(uin=normalized_uin, nickname=account_nickname, observed_at=created_at)
            )
            source_id = unit.facts.upsert_source(
                SourceFact(
                    account_id=account_id,
                    source_type="qzone_pc",
                    endpoint="emotion_cgi_msglist_v6",
                    target_uin=normalized_uin,
                    collector_version=NORMALIZER_VERSION,
                    observed_at=created_at,
                )
            )
            if run_id is None:
                since_published_at = (
                    unit.collections.latest_published_at(account_id)
                    if mode == "incremental"
                    else None
                )
                run_id = unit.collections.create_run(
                    CollectionRunCreate(
                        target_uin=normalized_uin,
                        mode=mode,
                        page_size=page_size,
                        created_at=created_at,
                        since_published_at=since_published_at,
                    ),
                    account_id,
                    source_id,
                )
            else:
                unit.collections.resume_run(
                    run_id,
                    target_uin=normalized_uin,
                    mode=mode,
                    page_size=page_size,
                    started_at=created_at,
                )
            _, imported_count, since_published_at = unit.collections.progress(run_id)

        assert run_id is not None
        self._on_run_created(run_id)
        offset = 0
        pages_completed = 0
        failed_count = 0
        total_count: int | None = None
        seen_ids: set[str] = set()
        while True:
            started_at = self._clock()
            try:
                self._checkpoint()
                with self._unit_of_work_factory() as unit:
                    cached_page = unit.collections.completed_page(run_id, offset)
                    if cached_page is None:
                        unit.collections.begin_page(
                            run_id,
                            CollectionPageCreate(
                                offset=offset, page_size=page_size, requested_at=started_at
                            ),
                        )
                page = cached_page or self._client.list_messages(
                    normalized_uin, offset=offset, page_size=page_size
                )
                preliminary_messages = self._parser.normalize_items(page.items)
                page_ids = tuple(message.remote_id for message in preliminary_messages)
                self._validate_page(page, page_ids, seen_ids, total_count, offset)
                if page.total is not None:
                    total_count = page.total
                if cached_page is None:
                    enriched_items, enrichment, integrity = self._enrich_items(
                        normalized_uin,
                        page.items,
                        preliminary_messages,
                        mode=mode,
                        since_published_at=since_published_at,
                        comment_page_size=comment_page_size,
                    )
                    messages = self._parser.normalize_items(enriched_items)
                    raw_payload = deepcopy(page.raw_payload)
                    raw_payload["msglist"] = enriched_items
                    if page.total is not None:
                        raw_payload["total"] = page.total
                    if enrichment:
                        raw_payload["_qzone_memory_enrichment"] = enrichment
                    raw_payload["_qzone_memory_integrity"] = integrity
                    self._checkpoint()
                    with self._unit_of_work_factory() as unit:
                        raw_record_id = unit.facts.add_raw_record(
                            RawRecordFact(
                                source_id=source_id,
                                requested_at=started_at,
                                created_at=started_at,
                                payload=json.dumps(
                                    self._parser.sanitize_payload(raw_payload),
                                    ensure_ascii=False,
                                    sort_keys=True,
                                    separators=(",", ":"),
                                ),
                                request_summary={"offset": offset, "page_size": page_size},
                                http_status=200,
                                content_type="application/json",
                                parse_status="success",
                                normalizer_version=NORMALIZER_VERSION,
                            )
                        )
                        for message in messages:
                            if integrity[message.remote_id].get("status") == "not_refreshed":
                                continue
                            self._persist_message(
                                unit, message, account_id, raw_record_id, started_at
                            )
                        unit.collections.complete_page(
                            run_id,
                            offset,
                            item_count=len(messages),
                            raw_record_id=raw_record_id,
                            finished_at=self._clock(),
                        )
                    pages_completed += 1
                    imported_count += len(messages)
                else:
                    messages = preliminary_messages
            except Exception as exc:
                failed_count += 1
                try:
                    with self._unit_of_work_factory() as unit:
                        unit.collections.fail_page(
                            run_id, offset, f"{type(exc).__name__}: {exc}", self._clock()
                        )
                except Exception as status_error:
                    raise exc from status_error
                raise CollectionError(f"采集页失败 offset={offset}: {exc}") from exc

            seen_ids.update(page_ids)
            if not messages or (total_count is not None and offset + len(messages) >= total_count):
                break
            if (
                mode == "incremental"
                and since_published_at is not None
                and all(
                    message.published_at is not None and message.published_at <= since_published_at
                    for message in messages
                )
            ):
                break
            # 服务端可能限制每页数量；成功页恢复也按实际条数推进，避免跨页丢失。
            offset += len(messages)

        with self._unit_of_work_factory() as unit:
            unit.collections.finish_run(
                run_id,
                status="completed",
                imported_count=imported_count,
                failed_count=failed_count,
                total_count=total_count,
                finished_at=self._clock(),
            )
            pages_completed, imported_count, _ = unit.collections.progress(run_id)
        return CollectionResult(run_id, "completed", pages_completed, imported_count, failed_count)

    @staticmethod
    def _validate_page(
        page: CollectionPageResult,
        page_ids: tuple[str, ...],
        seen_ids: set[str],
        total_count: int | None,
        offset: int,
    ) -> None:
        """拒绝重复、提前末页与总数漂移，避免把异常分页宣称为采集完成。"""

        if page.offset != offset:
            raise CollectionError("列表返回位置与请求 offset 不一致")
        if len(page_ids) != len(set(page_ids)) or seen_ids.intersection(page_ids):
            raise CollectionError("列表出现重复说说，无法确认分页完整性")
        if total_count is not None and page.total is not None and total_count != page.total:
            raise CollectionError("列表总数在采集期间变化，请重新发起全量核对")
        expected = page.total if page.total is not None else total_count
        if expected is not None:
            if not page_ids and offset < expected:
                raise CollectionError("列表提前返回空页，实际数量小于声明总数")
            if offset + len(page_ids) > expected:
                raise CollectionError("列表实际数量大于声明总数")

    def _enrich_items(
        self,
        target_uin: str,
        values: Sequence[Mapping[str, Any]],
        messages: Sequence[NormalizedMessage],
        *,
        mode: CollectionMode,
        since_published_at: int | None,
        comment_page_size: int,
    ) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
        """补取全文与顶层评论，记录已验证范围和仍未知的回复、媒体完整性。"""

        items = [deepcopy(dict(value)) for value in values]
        enrichment: dict[str, Any] = {}
        integrity: dict[str, Any] = {}
        for item, message in zip(items, messages, strict=True):
            if (
                mode == "incremental"
                and since_published_at is not None
                and message.published_at is not None
                and message.published_at <= since_published_at
            ):
                integrity[message.remote_id] = {"status": "not_refreshed", "reason": "watermark"}
                continue
            record: dict[str, Any] = {}
            needs_body = item.get("has_more_con") in (1, "1")
            needs_repost = item.get("rt_has_more_con") in (1, "1")
            if needs_body or needs_repost:
                detail = self._client.get_message_detail(target_uin, message.remote_id)
                record["detail"] = detail
                if needs_body and (
                    not isinstance(detail.get("content"), str)
                    or not detail["content"].strip()
                    or detail.get("has_more_con") in (1, "1")
                ):
                    raise CollectionError("详情接口未补齐说说全文")
                repost = detail.get("rt_con")
                # 腾讯详情的转发正文可为带 content/conlist 的对象，原结构完整保留。
                repost_text = repost.get("content") if isinstance(repost, Mapping) else repost
                if needs_repost and (
                    not isinstance(repost_text, str)
                    or not repost_text.strip()
                    or detail.get("rt_has_more_con") in (1, "1")
                ):
                    raise CollectionError("详情接口未补齐转发全文")
                for key in ("content", "conlist", "rt_con"):
                    if key in detail:
                        item[key] = detail[key]
                if needs_body:
                    item["has_more_con"] = 0
                if needs_repost:
                    item["rt_has_more_con"] = 0

            comments = item.get("commentlist")
            if comments is None:
                comments = []
            if not isinstance(comments, list):
                raise CollectionError("内嵌评论字段必须是数组")
            expected = self._declared_count(item, "commenttotal", "cmtnum", "commentnum")
            if expected is not None and expected < len(comments):
                raise CollectionError("内嵌评论数量超过声明总数")
            if expected is not None and expected > len(comments):
                comments, comment_pages = self._fetch_comments(
                    target_uin, message.remote_id, expected, comment_page_size
                )
                item["commentlist"] = comments
                record["comment_pages"] = comment_pages
            self._validate_comment_ids(comments)
            integrity[message.remote_id] = {
                "body": "detail_fetched" if needs_body else "listed",
                "comments": {
                    "status": "count_verified" if expected is not None else "unknown",
                    "expected": expected,
                    "observed": len(comments),
                },
                "replies": self._reply_integrity(comments),
                "media": {
                    "status": "references_only",
                    "expected_images": self._declared_count(item, "pictotal", "picnum"),
                    "observed_images": len(item.get("pic") or []),
                    "downloaded": False,
                },
            }
            if record:
                enrichment[message.remote_id] = record
        return items, enrichment, integrity

    def _fetch_comments(
        self, target_uin: str, remote_id: str, expected: int, page_size: int
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """按实际条数补齐评论，数量不足、重复或总数漂移均作为可恢复失败。"""

        comments: list[dict[str, Any]] = []
        pages: list[dict[str, Any]] = []
        fingerprints: set[str] = set()
        while len(comments) < expected:
            response = self._client.get_message_comments(
                target_uin, remote_id, offset=len(comments), page_size=page_size
            )
            data = response.get("data")
            counts = data if isinstance(data, Mapping) else response
            total = self._declared_count(counts, "total", "cmtnum", "commenttotal")
            if total is not None and total != expected:
                raise CollectionError("评论总数在采集期间变化，无法确认完整性")
            page_comments = self._extract_comments(response, offset=len(comments))
            if not page_comments:
                raise CollectionError("评论提前返回空页，实际数量小于声明总数")
            fingerprint = json.dumps(self._parser.sanitize_payload(page_comments), sort_keys=True)
            if fingerprint in fingerprints:
                raise CollectionError("评论接口重复返回同一页")
            fingerprints.add(fingerprint)
            comments.extend(page_comments)
            self._validate_comment_ids(comments)
            if len(comments) > expected:
                raise CollectionError("评论实际数量超过声明总数")
            pages.append(response)
        return comments, pages

    @staticmethod
    def _validate_comment_ids(comments: Sequence[Mapping[str, Any]]) -> None:
        """拒绝同层重复来源 ID，防止 upsert 掩盖实际评论缺失。"""

        seen: set[str] = set()
        for comment in comments:
            if not isinstance(comment, Mapping):
                raise CollectionError("评论或回复条目必须是对象")
            identity = next(
                (
                    str(comment[key])
                    for key in ("tid", "id", "comment_id", "commentid")
                    if comment.get(key) is not None and str(comment[key]).strip()
                ),
                None,
            )
            if identity is not None:
                if identity in seen:
                    raise CollectionError("评论或回复出现重复来源 ID")
                seen.add(identity)

    @staticmethod
    def _declared_count(item: Mapping[str, Any], *keys: str) -> int | None:
        """读取非负整数计数；缺失或非法值返回未知，不把它们当作零。"""

        return declared_count(item, *keys)

    def _reply_integrity(self, comments: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """汇总内嵌回复树的已知数量；缺少总量时明确标记未知。"""

        status = "count_verified"
        observed = 0
        for comment in comments:
            replies = next(
                (
                    comment[key]
                    for key in ("list_3", "replies", "replys")
                    if isinstance(comment.get(key), list)
                ),
                [],
            )
            self._validate_comment_ids(replies)
            expected = self._declared_count(comment, "replytotal", "replynum", "reply_total")
            child = self._reply_integrity(replies)
            observed += len(replies) + child["observed"]
            if (expected is not None and expected != len(replies)) or child[
                "status"
            ] == "incomplete":
                status = "incomplete"
            elif status != "incomplete" and (expected is None or child["status"] == "unknown"):
                status = "unknown"
        return {"status": status, "observed": observed}

    @staticmethod
    def _extract_comments(payload: Mapping[str, Any], *, offset: int = 0) -> list[dict[str, Any]]:
        """读取评论数组，仅在响应明确表明 offset 已达末尾时接受空字段。"""

        return extract_comments(payload, offset=offset)

    def _persist_message(
        self,
        unit: CollectionUnitOfWork,
        message: NormalizedMessage,
        account_id: str,
        raw_record_id: str,
        observed_at: int,
    ) -> None:
        """在当前页事务中写入一条说说及其评论和媒体。"""

        content_id = unit.facts.upsert_post(
            PostFact(
                owner_account_id=account_id,
                remote_id=message.remote_id,
                body=message.body,
                author_uin=message.author_uin,
                author_name=message.author_name,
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
            self._persist_comment(unit, content_id, raw_record_id, comment, observed_at)

    def _persist_comment(
        self,
        unit: CollectionUnitOfWork,
        content_id: str,
        raw_record_id: str,
        comment: NormalizedComment,
        observed_at: int,
        parent_id: str | None = None,
    ) -> None:
        """深度优先保存评论树，确保回复父 ID 已存在。"""

        comment_id = unit.facts.upsert_comment(
            CommentFact(
                content_item_id=content_id,
                remote_id=comment.remote_id,
                body=comment.body,
                first_seen_at=observed_at,
                last_seen_at=observed_at,
                parent_comment_id=parent_id,
                raw_record_id=raw_record_id,
                author_uin=comment.author_uin,
                author_name=comment.author_name,
                published_at=comment.published_at,
            )
        )
        self._persist_media(unit, content_id, comment.media, observed_at, comment_id)
        for reply in comment.replies:
            self._persist_comment(unit, content_id, raw_record_id, reply, observed_at, comment_id)

    @staticmethod
    def _persist_media(
        unit: CollectionUnitOfWork,
        content_id: str,
        media: tuple,
        observed_at: int,
        comment_id: str | None = None,
    ) -> None:
        """按媒体集合位置幂等保存 URL，不执行下载。"""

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
