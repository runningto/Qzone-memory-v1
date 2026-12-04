# -*- encoding: utf-8 -*-
'''
file       : posts.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-09-15 01:15:00
Description: 说说时间线与详情 API 路由

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter, HTTPException, Query, status

from app.api.dependencies import DatabaseSession
from app.schemas.posts import PostDetail, PostPage
from app.services.post_service import PostNotFoundError, PostQueryService

router = APIRouter(prefix="/posts", tags=["posts"])
_service = PostQueryService()


@router.get("", response_model=PostPage)
def list_posts(
    session: DatabaseSession,
    page: int = Query(default=1, ge=1, le=100000),
    page_size: int = Query(default=20, ge=1, le=100),
    account_id: str | None = Query(default=None, min_length=1, max_length=36),
    published_from: int | None = Query(default=None, ge=0),
    published_to: int | None = Query(default=None, ge=0),
) -> PostPage:
    """返回按发布时间倒序排列的说说时间线页面。"""

    if published_from is not None and published_to is not None and published_from > published_to:
        raise HTTPException(status_code=422, detail="published_from 不能晚于 published_to")
    return PostPage(
        **_service.list_posts(
            session,
            page=page,
            page_size=page_size,
            account_id=account_id,
            published_from=published_from,
            published_to=published_to,
        )
    )


@router.get("/{public_id}", response_model=PostDetail)
def get_post(public_id: str, session: DatabaseSession) -> PostDetail:
    """返回一条说说的详情、评论树和媒体元数据。"""

    try:
        return PostDetail(**_service.get_post(session, public_id))
    except PostNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="说说不存在") from exc
