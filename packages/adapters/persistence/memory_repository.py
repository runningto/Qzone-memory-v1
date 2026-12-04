# -*- encoding: utf-8 -*-
'''
file       : memory_repository.py
Author     : zhizi
Date       : 2026-11-09 14:56:03
LastEditors: zhizi
LastEditTime: 2026-11-09 14:56:03
Description: 事实到记忆投影的读写及持久队列原子操作

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import time
from dataclasses import asdict
from uuid import uuid4

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.models import Account, Comment, ContentItem, MemoryDocumentRow, MemoryJob
from packages.application.memory_documents import CHUNK_VERSION, build_documents
from packages.domain.memory import MemoryDocument


def current_documents(session: Session, content_item_id: str) -> list[MemoryDocument]:
    """按当前可见事实生成投影；评论聚合保留作者和时间，不使用旧投影作事实。"""
    row = session.execute(
        select(ContentItem, Account.public_id)
        .join(Account, ContentItem.owner_account_id == Account.id)
        .where(ContentItem.public_id == content_item_id, ContentItem.visibility_status == "visible")
    ).first()
    if row is None:
        return []
    item, owner_id = row
    comments = session.scalars(
        select(Comment)
        .where(Comment.content_item_id == item.id, Comment.visibility_status == "visible")
        .order_by(Comment.published_at, Comment.id)
    ).all()
    return build_documents(
        item.public_id,
        owner_id,
        item.item_type,
        item.published_at,
        item.title,
        item.body,
        [
            f"评论 {c.author_name or c.author_uin or '匿名'} ({c.published_at}): {c.body}"
            for c in comments
            if c.body.strip()
        ],
        item.author_name or item.author_uin or "",
    )


def enqueue_sync(session: Session, content_item_id: str, force: bool = False) -> None:
    """幂等更新来源任务，并在持有租约时只增加代次防止并发丢失。"""
    session.execute(
        text("""
        INSERT INTO memory_jobs
            (id, kind, content_item_id, status, generation, attempts, force,
             retry_at, created_at, updated_at)
        VALUES (:id, 'sync', :content, 'pending', 1, 0, :force, 0, :now, :now)
        ON CONFLICT(id) DO UPDATE SET generation = generation + 1,
            status = CASE WHEN status = 'running' THEN 'running' ELSE 'pending' END,
            force = MAX(force, excluded.force), attempts = 0, retry_at = 0,
            error_code = NULL, updated_at = excluded.updated_at
    """),
        {
            "id": f"sync:{content_item_id}",
            "content": content_item_id,
            "force": force,
            "now": int(time.time()),
        },
    )


def enqueue_rebuild(session: Session) -> str:
    """创建独立可追踪的重建入队任务，不在 API 请求中批量生成向量。"""
    job = MemoryJob(kind="rebuild", created_at=int(time.time()), updated_at=int(time.time()))
    session.add(job)
    session.flush()
    return job.id


def claim_job(session: Session, lease_seconds: int, max_attempts: int) -> dict | None:
    """使用单条 UPDATE RETURNING 原子领取任务，过期租约也可被其它进程恢复。"""
    now, owner = int(time.time()), str(uuid4())
    # 崩溃次数达到上限的租约显式进入失败状态，避免永久 running。
    session.execute(
        update(MemoryJob)
        .where(
            MemoryJob.status == "running",
            MemoryJob.lease_expires_at <= now,
            MemoryJob.attempts >= max_attempts,
        )
        .values(
            status="failed",
            error_code="lease_exhausted",
            lease_owner=None,
            lease_expires_at=None,
            updated_at=now,
        )
    )
    row = (
        session.execute(
            text("""
        UPDATE memory_jobs SET status = 'running', attempts = attempts + 1,
            lease_owner = :owner, lease_expires_at = :expires, updated_at = :now
        WHERE id = (
            SELECT id FROM memory_jobs
            WHERE attempts < :max_attempts AND (
                (status = 'pending' AND retry_at <= :now) OR
                (status = 'running' AND lease_expires_at <= :now))
            ORDER BY CASE kind WHEN 'rebuild' THEN 0 ELSE 1 END, updated_at, id LIMIT 1
        )
        RETURNING *
    """),
            {
                "owner": owner,
                "expires": now + lease_seconds,
                "now": now,
                "max_attempts": max_attempts,
            },
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def replace_projection(
    session: Session, content_item_id: str, documents: list[MemoryDocument], signature: str
) -> None:
    """写入待索引投影；调用外部服务前提交，避免长时间持有写锁。"""
    session.execute(
        delete(MemoryDocumentRow).where(MemoryDocumentRow.content_item_id == content_item_id)
    )
    session.add_all(
        [
            MemoryDocumentRow(
                **asdict(doc),
                embedding_signature=signature,
                chunk_version=CHUNK_VERSION,
                indexed=False,
            )
            for doc in documents
        ]
    )


def index_status(session: Session, signature: str) -> dict:
    """返回当前模型的索引进度以及全队列状态，不包含私人正文。"""
    counts = dict(
        session.execute(select(MemoryJob.status, func.count()).group_by(MemoryJob.status)).all()
    )
    return {
        "documents": session.scalar(select(func.count()).select_from(MemoryDocumentRow)),
        "indexed": session.scalar(
            select(func.count())
            .select_from(MemoryDocumentRow)
            .where(
                MemoryDocumentRow.indexed.is_(True),
                MemoryDocumentRow.embedding_signature == signature,
            )
        ),
        "jobs": {key: counts.get(key, 0) for key in ["pending", "running", "completed", "failed"]},
    }
