# -*- encoding: utf-8 -*-
'''
file       : post_service.py
Author     : zhizi
Date       : 2026-08-31 20:43:00
LastEditors: zhizi
LastEditTime: 2026-09-15 01:15:00
Description: 说说浏览与详情查询应用服务

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models import Account, Comment, ContentItem, Media, Post


class PostNotFoundError(LookupError):
    """表示请求的说说不存在或不可见。"""


class PostQueryService:
    """从 SQLite 事实表组装时间线、详情和受控媒体元数据。"""

    def list_posts(
        self,
        session: Session,
        *,
        page: int,
        page_size: int,
        account_id: str | None = None,
        published_from: int | None = None,
        published_to: int | None = None,
    ) -> dict[str, Any]:
        """按稳定发布时间倒序分页返回说说摘要。"""

        statement = self._post_statement(account_id, published_from, published_to)
        total_statement = select(func.count()).select_from(statement.subquery())
        total = int(session.scalar(total_statement) or 0)
        rows = list(
            session.execute(
                statement.order_by(ContentItem.published_at.desc(), ContentItem.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            ).all()
        )
        media = self._media_by_content(session, [item.id for item, _ in rows])
        items = [self._summary(item, post, media.get(item.id, [])) for item, post in rows]
        return {
            "items": items,
            "page": page,
            "page_size": page_size,
            "total": total,
            "has_next": page * page_size < total,
        }

    def get_post(self, session: Session, public_id: str) -> dict[str, Any]:
        """按公共 UUID 返回说说详情、评论树和媒体列表。"""

        row = session.execute(
            self._post_statement().where(ContentItem.public_id == public_id)
        ).first()
        if row is None:
            raise PostNotFoundError(public_id)
        item, post = row
        media = self._media_by_content(session, [item.id]).get(item.id, [])
        comments = list(
            session.scalars(
                select(Comment)
                .where(Comment.content_item_id == item.id)
                .order_by(Comment.published_at.asc(), Comment.id.asc())
            )
        )
        comment_media = self._media_by_comment(session, [comment.id for comment in comments])
        return self._detail(item, post, media, comments, comment_media)

    @staticmethod
    def _post_statement(
        account_id: str | None = None,
        published_from: int | None = None,
        published_to: int | None = None,
    ) -> Select[tuple[ContentItem, Post]]:
        """构建只选择可见说说的基础查询。"""

        statement = (
            select(ContentItem, Post)
            .join(Post, Post.content_item_id == ContentItem.id)
            .join(Account, Account.id == ContentItem.owner_account_id)
            .where(ContentItem.item_type == "post", ContentItem.visibility_status == "visible")
        )
        if account_id:
            statement = statement.where(Account.public_id == account_id)
        if published_from is not None:
            statement = statement.where(ContentItem.published_at >= published_from)
        if published_to is not None:
            statement = statement.where(ContentItem.published_at <= published_to)
        return statement

    @staticmethod
    def _media_by_content(
        session: Session, content_ids: list[int]
    ) -> dict[int, list[dict[str, Any]]]:
        """批量读取内容直属媒体，避免时间线逐条查询。"""

        if not content_ids:
            return {}
        values: defaultdict[int, list[dict[str, Any]]] = defaultdict(list)
        rows = session.scalars(
            select(Media)
            .where(Media.content_item_id.in_(content_ids), Media.comment_id.is_(None))
            .order_by(Media.content_item_id, Media.position, Media.id)
        )
        for media in rows:
            values[media.content_item_id].append(PostQueryService._media(media))
        return dict(values)

    @staticmethod
    def _media_by_comment(
        session: Session, comment_ids: list[int]
    ) -> dict[int, list[dict[str, Any]]]:
        """批量读取评论媒体，保持详情响应的查询次数稳定。"""

        if not comment_ids:
            return {}
        values: defaultdict[int, list[dict[str, Any]]] = defaultdict(list)
        rows = session.scalars(
            select(Media)
            .where(Media.comment_id.in_(comment_ids))
            .order_by(Media.comment_id, Media.position, Media.id)
        )
        for media in rows:
            if media.comment_id is not None:
                values[media.comment_id].append(PostQueryService._media(media))
        return dict(values)

    @staticmethod
    def _media(media: Media) -> dict[str, Any]:
        """把媒体事实转换为不暴露本地绝对路径的接口对象。"""

        return {
            "id": media.public_id,
            "media_type": media.media_type,
            "original_url": media.original_url,
            "download_status": media.download_status,
            "mime_type": media.mime_type,
            "size_bytes": media.size_bytes,
            "sha256": media.sha256,
            "local_url": f"/api/v1/media/{media.public_id}"
            if media.download_status == "ready"
            else None,
        }

    @staticmethod
    def _summary(item: ContentItem, post: Post, media: list[dict[str, Any]]) -> dict[str, Any]:
        """组装时间线摘要。"""

        return {
            "id": item.public_id,
            "remote_id": item.remote_id,
            "author_uin": item.author_uin,
            "author_name": item.author_name,
            "body": item.body,
            "published_at": item.published_at,
            "device_name": post.device_name,
            "location_name": post.location_name,
            "media": media,
        }

    @staticmethod
    def _detail(
        item: ContentItem,
        post: Post,
        media: list[dict[str, Any]],
        comments: list[Comment],
        comment_media: dict[int, list[dict[str, Any]]],
    ) -> dict[str, Any]:
        """构建详情并将扁平评论恢复为父子树。"""

        nodes = {
            comment.id: {
                "id": comment.public_id,
                "author_uin": comment.author_uin,
                "author_name": comment.author_name,
                "body": comment.body,
                "published_at": comment.published_at,
                "media": comment_media.get(comment.id, []),
                "replies": [],
            }
            for comment in comments
        }
        roots: list[dict[str, Any]] = []
        for comment in comments:
            node = nodes[comment.id]
            if comment.parent_comment_id in nodes:
                nodes[comment.parent_comment_id]["replies"].append(node)
            else:
                roots.append(node)
        return {
            **PostQueryService._summary(item, post, media),
            "repost_remote_id": post.repost_remote_id,
            "longitude": post.longitude,
            "latitude": post.latitude,
            "comments": roots,
        }
