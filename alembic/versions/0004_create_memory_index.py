# -*- encoding: utf-8 -*-
'''
file       : 0004_create_memory_index.py
Author     : zhizi
Date       : 2026-11-09 14:56:03
LastEditors: zhizi
LastEditTime: 2026-11-09 14:56:03
Description: 创建记忆投影、事务 outbox、租约任务和事实同步触发器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def enqueue_sql(identifier: str) -> str:
    """构造只使用触发器内部标识的幂等入队语句。"""
    return f"""
        INSERT INTO memory_jobs
            (id, kind, content_item_id, status, generation, attempts, force,
             retry_at, created_at, updated_at)
        SELECT 'sync:' || public_id, 'sync', public_id, 'pending', 1, 0, 0,
               0, unixepoch(), unixepoch()
        FROM content_items WHERE id = {identifier}
        ON CONFLICT(id) DO UPDATE SET
            generation = generation + 1,
            status = CASE WHEN status = 'running' THEN 'running' ELSE 'pending' END,
            attempts = 0, retry_at = 0, error_code = NULL, updated_at = unixepoch();
    """


def upgrade() -> None:
    """新建可重建表，保证事实变更和 outbox 同事务提交并补齐现有内容。"""
    op.create_table(
        "memory_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("content_item_id", sa.String(36), nullable=False),
        sa.Column("owner_id", sa.String(36), nullable=False),
        sa.Column("item_type", sa.String(32), nullable=False),
        sa.Column("published_at", sa.BigInteger()),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("embedding_signature", sa.String(64), nullable=False),
        sa.Column("chunk_version", sa.String(32), nullable=False),
        sa.Column("indexed", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_memory_documents_content_item_id", "memory_documents", ["content_item_id"])
    op.create_table(
        "memory_jobs",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("content_item_id", sa.String(36)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("force", sa.Boolean(), nullable=False),
        sa.Column("lease_owner", sa.String(36)),
        sa.Column("lease_expires_at", sa.BigInteger()),
        sa.Column("retry_at", sa.BigInteger(), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("kind IN ('sync', 'rebuild')", name="kind"),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')", name="status"
        ),
    )
    op.create_index("ix_memory_jobs_status_retry", "memory_jobs", ["status", "retry_at"])
    for name, table, event, identifier, condition in [
        ("memory_content_ai", "content_items", "INSERT", "NEW.id", ""),
        (
            "memory_content_au",
            "content_items",
            "UPDATE OF title, body, author_name, author_uin, published_at, visibility_status, owner_account_id, item_type",
            "NEW.id",
            "",
        ),
        ("memory_comment_ai", "comments", "INSERT", "NEW.content_item_id", ""),
        (
            "memory_comment_au",
            "comments",
            "UPDATE OF body, author_name, author_uin, published_at, visibility_status",
            "NEW.content_item_id",
            "",
        ),
        ("memory_comment_ad", "comments", "DELETE", "OLD.content_item_id", ""),
    ]:
        op.execute(
            f"CREATE TRIGGER {name} AFTER {event} ON {table} {condition} BEGIN {enqueue_sql(identifier)} END"
        )
    op.execute("""
        CREATE TRIGGER memory_content_ad AFTER DELETE ON content_items BEGIN
            INSERT INTO memory_jobs
                (id, kind, content_item_id, status, generation, attempts, force,
                 retry_at, created_at, updated_at)
            VALUES ('sync:' || OLD.public_id, 'sync', OLD.public_id, 'pending', 1, 0, 0,
                    0, unixepoch(), unixepoch())
            ON CONFLICT(id) DO UPDATE SET generation = generation + 1,
                status = CASE WHEN status = 'running' THEN 'running' ELSE 'pending' END,
                attempts = 0, retry_at = 0, error_code = NULL, updated_at = unixepoch();
        END
    """)
    op.execute(enqueue_sql("content_items.id"))


def downgrade() -> None:
    """移除投影和触发器，保留全部事实与关键词索引。"""
    for name in [
        "memory_content_ai",
        "memory_content_au",
        "memory_content_ad",
        "memory_comment_ai",
        "memory_comment_au",
        "memory_comment_ad",
    ]:
        op.execute(f"DROP TRIGGER {name}")
    op.drop_index("ix_memory_jobs_status_retry", "memory_jobs")
    op.drop_table("memory_jobs")
    op.drop_index("ix_memory_documents_content_item_id", "memory_documents")
    op.drop_table("memory_documents")
