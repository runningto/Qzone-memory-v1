# -*- encoding: utf-8 -*-
'''
file       : fact_repository.py
Author     : zhizi
Date       : 2026-09-01 19:24:00
LastEditors: zhizi
LastEditTime: 2026-11-25 15:30:57
Description: SQLAlchemy 事实仓储实现

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Comment, ContentItem, Media, Post, RawRecord, Source
from packages.domain.facts import (
    AccountFact,
    CommentFact,
    MediaFact,
    PostFact,
    RawRecordFact,
    SourceFact,
)
from packages.domain.repositories import FactReferenceError


class SqlAlchemyFactRepository:
    """使用一个外部 Session 实现原子、幂等的事实聚合写入。"""

    def __init__(self, session: Session) -> None:
        """绑定由调用方管理提交和回滚的 SQLAlchemy Session。"""

        self._session = session

    def _get_account(self, public_id: str) -> Account:
        """按公共 UUID 获取账号，不存在时抛出领域引用错误。"""

        account = self._session.scalar(select(Account).where(Account.public_id == public_id))
        if account is None:
            raise FactReferenceError(f"账号不存在: {public_id}")
        return account

    def _get_source(self, public_id: str) -> Source:
        """按公共 UUID 获取来源，不存在时抛出领域引用错误。"""

        source = self._session.scalar(select(Source).where(Source.public_id == public_id))
        if source is None:
            raise FactReferenceError(f"来源不存在: {public_id}")
        return source

    def _get_raw_record(self, public_id: str | None) -> RawRecord | None:
        """解析可选原始记录 UUID，并拒绝悬空引用。"""

        if public_id is None:
            return None
        raw_record = self._session.scalar(select(RawRecord).where(RawRecord.public_id == public_id))
        if raw_record is None:
            raise FactReferenceError(f"原始记录不存在: {public_id}")
        return raw_record

    def _get_content_item(self, public_id: str) -> ContentItem:
        """按公共 UUID 获取内容项，不存在时抛出领域引用错误。"""

        content_item = self._session.scalar(
            select(ContentItem).where(ContentItem.public_id == public_id)
        )
        if content_item is None:
            raise FactReferenceError(f"内容项不存在: {public_id}")
        return content_item

    def _get_comment(self, public_id: str | None) -> Comment | None:
        """解析可选评论 UUID，并拒绝悬空引用。"""

        if public_id is None:
            return None
        comment = self._session.scalar(select(Comment).where(Comment.public_id == public_id))
        if comment is None:
            raise FactReferenceError(f"评论不存在: {public_id}")
        return comment

    def upsert_account(self, fact: AccountFact) -> str:
        """按 UIN 新增或更新账号，并保持公共 UUID 和创建时间稳定。"""

        account = self._session.scalar(select(Account).where(Account.uin == fact.uin))
        if account is None:
            account = Account(
                uin=fact.uin,
                nickname=fact.nickname,
                authorization_status=fact.authorization_status,
                created_at=fact.observed_at,
                updated_at=fact.observed_at,
            )
            self._session.add(account)
        else:
            account.nickname = fact.nickname
            account.authorization_status = fact.authorization_status
            account.updated_at = max(account.updated_at, fact.observed_at)
        self._session.flush()
        return account.public_id

    def upsert_source(self, fact: SourceFact) -> str:
        """按账号和来源版本组合新增或更新数据来源。"""

        account = self._get_account(fact.account_id)
        source = self._session.scalar(
            select(Source).where(
                Source.account_id == account.id,
                Source.source_type == fact.source_type,
                Source.endpoint == fact.endpoint,
                Source.target_uin == fact.target_uin,
                Source.api_version == fact.api_version,
                Source.collector_version == fact.collector_version,
            )
        )
        if source is None:
            source = Source(
                account_id=account.id,
                source_type=fact.source_type,
                endpoint=fact.endpoint,
                target_uin=fact.target_uin,
                api_version=fact.api_version,
                collector_version=fact.collector_version,
                created_at=fact.observed_at,
                updated_at=fact.observed_at,
            )
            self._session.add(source)
        else:
            source.updated_at = max(source.updated_at, fact.observed_at)
        self._session.flush()
        return source.public_id

    def add_raw_record(self, fact: RawRecordFact) -> str:
        """追加一条原始响应，不按正文内容去重或覆盖历史记录。"""

        source = self._get_source(fact.source_id)
        raw_record = RawRecord(
            source_id=source.id,
            requested_at=fact.requested_at,
            request_summary=fact.request_summary,
            http_status=fact.http_status,
            content_type=fact.content_type,
            payload=fact.payload,
            parse_status=fact.parse_status,
            parse_error=fact.parse_error,
            normalizer_version=fact.normalizer_version,
            created_at=fact.created_at,
        )
        self._session.add(raw_record)
        self._session.flush()
        return raw_record.public_id

    def upsert_post(self, fact: PostFact) -> str:
        """在同一 Session 中幂等写入公共内容和说说扩展字段。"""

        owner = self._get_account(fact.owner_account_id)
        raw_record = self._get_raw_record(fact.raw_record_id)
        content_item = self._session.scalar(
            select(ContentItem).where(
                ContentItem.owner_account_id == owner.id,
                ContentItem.item_type == "post",
                ContentItem.remote_id == fact.remote_id,
            )
        )
        if content_item is None:
            content_item = ContentItem(
                owner_account_id=owner.id,
                raw_record_id=raw_record.id if raw_record else None,
                item_type="post",
                remote_id=fact.remote_id,
                author_uin=fact.author_uin,
                author_name=fact.author_name,
                title=fact.title,
                body=fact.body,
                published_at=fact.published_at,
                first_seen_at=fact.first_seen_at,
                last_seen_at=fact.last_seen_at,
                visibility_status=fact.visibility_status,
            )
            self._session.add(content_item)
            self._session.flush()
        else:
            content_item.raw_record_id = raw_record.id if raw_record else content_item.raw_record_id
            content_item.author_uin = fact.author_uin
            content_item.author_name = fact.author_name
            content_item.title = fact.title
            content_item.body = fact.body
            content_item.published_at = fact.published_at
            content_item.last_seen_at = max(content_item.last_seen_at, fact.last_seen_at)
            content_item.visibility_status = fact.visibility_status

        post = self._session.get(Post, content_item.id)
        if post is None:
            post = Post(content_item_id=content_item.id, tid=fact.remote_id)
            self._session.add(post)
        post.repost_remote_id = fact.repost_remote_id
        post.device_name = fact.device_name
        post.location_name = fact.location_name
        post.longitude = fact.longitude
        post.latitude = fact.latitude
        self._session.flush()
        return content_item.public_id

    def upsert_comment(self, fact: CommentFact) -> str:
        """幂等写入评论，并校验父评论属于同一个内容聚合。"""

        content_item = self._get_content_item(fact.content_item_id)
        parent = self._get_comment(fact.parent_comment_id)
        if parent is not None and parent.content_item_id != content_item.id:
            raise FactReferenceError("父评论与当前评论不属于同一个内容项")
        raw_record = self._get_raw_record(fact.raw_record_id)
        comment = self._session.scalar(
            select(Comment).where(
                Comment.content_item_id == content_item.id,
                Comment.remote_id == fact.remote_id,
            )
        )
        if comment is not None and parent is not None:
            # 在更新前沿父链校验，拒绝自身、祖先环和已损坏的父链。
            ancestor, seen = parent, {comment.id}
            while ancestor is not None:
                if ancestor.id in seen:
                    raise FactReferenceError("评论父引用不能形成循环")
                seen.add(ancestor.id)
                ancestor = (
                    self._session.get(Comment, ancestor.parent_comment_id)
                    if ancestor.parent_comment_id is not None
                    else None
                )
        if comment is None:
            comment = Comment(
                content_item_id=content_item.id,
                parent_comment_id=parent.id if parent else None,
                raw_record_id=raw_record.id if raw_record else None,
                remote_id=fact.remote_id,
                author_uin=fact.author_uin,
                author_name=fact.author_name,
                body=fact.body,
                published_at=fact.published_at,
                first_seen_at=fact.first_seen_at,
                last_seen_at=fact.last_seen_at,
                visibility_status=fact.visibility_status,
            )
            self._session.add(comment)
        else:
            # 规范化树明确给出根/回复身份；新观察到根评论时清除历史误连的父引用。
            comment.parent_comment_id = parent.id if parent else None
            comment.raw_record_id = raw_record.id if raw_record else comment.raw_record_id
            comment.author_uin = fact.author_uin
            comment.author_name = fact.author_name
            comment.body = fact.body
            comment.published_at = fact.published_at
            comment.last_seen_at = max(comment.last_seen_at, fact.last_seen_at)
            comment.visibility_status = fact.visibility_status
        self._session.flush()
        return comment.public_id

    def upsert_media(self, fact: MediaFact) -> str:
        """幂等写入媒体，并校验评论归属与内容项一致。"""

        content_item = self._get_content_item(fact.content_item_id)
        comment = self._get_comment(fact.comment_id)
        if comment is not None and comment.content_item_id != content_item.id:
            raise FactReferenceError("媒体评论与媒体内容项不属于同一个聚合")

        statement = select(Media).where(
            Media.content_item_id == content_item.id,
            Media.position == fact.position,
            Media.normalized_url == fact.normalized_url,
        )
        if comment is None:
            statement = statement.where(Media.comment_id.is_(None))
        else:
            statement = statement.where(Media.comment_id == comment.id)
        media = self._session.scalar(statement)

        if media is None:
            media = Media(
                content_item_id=content_item.id,
                comment_id=comment.id if comment else None,
                position=fact.position,
                media_type=fact.media_type,
                original_url=fact.original_url,
                normalized_url=fact.normalized_url,
                created_at=fact.observed_at,
                updated_at=fact.observed_at,
            )
            self._session.add(media)
        media.media_type = fact.media_type
        media.original_url = fact.original_url
        # 采集/导入只观察引用，不代表已经下载的文件消失，也不能清空既有重试记录。
        reference_only = fact.download_status == "pending" and all(
            value is None
            for value in (
                fact.local_path,
                fact.mime_type,
                fact.size_bytes,
                fact.sha256,
                fact.last_error,
                fact.retry_at,
            )
        )
        if not reference_only:
            media.local_path = fact.local_path
            media.download_status = fact.download_status
            media.mime_type = fact.mime_type
            media.size_bytes = fact.size_bytes
            media.sha256 = fact.sha256
            media.last_error = fact.last_error
            media.retry_at = fact.retry_at
        media.updated_at = max(media.updated_at, fact.observed_at)
        self._session.flush()
        return media.public_id
