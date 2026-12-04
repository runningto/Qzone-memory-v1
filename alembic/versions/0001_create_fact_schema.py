# -*- encoding: utf-8 -*-
'''
file       : 0001_create_fact_schema.py
Author     : zhizi
Date       : 2026-09-01 19:18:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:40:00
Description: 创建首版事实表、FTS5 索引与同步触发器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_fact_tables() -> None:
    """按外键依赖顺序创建首版普通事实表。"""

    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("uin", sa.String(length=32), nullable=False),
        sa.Column("nickname", sa.String(length=255), nullable=True),
        sa.Column("authorization_status", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "authorization_status IN ('unknown', 'active', 'expired', 'revoked')",
            name="authorization_status",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_accounts"),
        sa.UniqueConstraint("public_id", name="uq_accounts_public_id"),
        sa.UniqueConstraint("uin", name="uq_accounts_uin"),
    )
    op.create_table(
        "sources",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("source_type", sa.String(length=64), nullable=False),
        sa.Column("endpoint", sa.String(length=512), nullable=False),
        sa.Column("target_uin", sa.String(length=32), nullable=False),
        sa.Column("api_version", sa.String(length=64), nullable=False),
        sa.Column("collector_version", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("length(source_type) > 0", name="source_type_not_empty"),
        sa.CheckConstraint("length(target_uin) > 0", name="target_uin_not_empty"),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name="fk_sources_account_id_accounts",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_sources"),
        sa.UniqueConstraint("public_id", name="uq_sources_public_id"),
        sa.UniqueConstraint(
            "account_id",
            "source_type",
            "endpoint",
            "target_uin",
            "api_version",
            "collector_version",
            name="uq_source_identity",
        ),
    )
    op.create_table(
        "raw_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.BigInteger(), nullable=False),
        sa.Column("request_summary", sa.JSON(), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("parse_status", sa.String(length=16), nullable=False),
        sa.Column("parse_error", sa.Text(), nullable=True),
        sa.Column("normalizer_version", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "parse_status IN ('pending', 'success', 'failed')",
            name="parse_status",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name="fk_raw_records_source_id_sources",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_raw_records"),
        sa.UniqueConstraint("public_id", name="uq_raw_records_public_id"),
    )
    op.create_index(
        "ix_raw_records_source_requested_at",
        "raw_records",
        ["source_id", "requested_at"],
        unique=False,
    )
    op.create_table(
        "content_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("owner_account_id", sa.Integer(), nullable=False),
        sa.Column("raw_record_id", sa.Integer(), nullable=True),
        sa.Column("item_type", sa.String(length=32), nullable=False),
        sa.Column("remote_id", sa.String(length=255), nullable=False),
        sa.Column("author_uin", sa.String(length=32), nullable=True),
        sa.Column("author_name", sa.String(length=255), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("published_at", sa.BigInteger(), nullable=True),
        sa.Column("first_seen_at", sa.BigInteger(), nullable=False),
        sa.Column("last_seen_at", sa.BigInteger(), nullable=False),
        sa.Column("visibility_status", sa.String(length=16), nullable=False),
        sa.CheckConstraint("length(item_type) > 0", name="item_type_not_empty"),
        sa.CheckConstraint("length(remote_id) > 0", name="remote_id_not_empty"),
        sa.CheckConstraint(
            "visibility_status IN ('visible', 'unavailable', 'deleted')",
            name="visibility_status",
        ),
        sa.CheckConstraint("last_seen_at >= first_seen_at", name="seen_time_order"),
        sa.ForeignKeyConstraint(
            ["owner_account_id"],
            ["accounts.id"],
            name="fk_content_items_owner_account_id_accounts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_record_id"],
            ["raw_records.id"],
            name="fk_content_items_raw_record_id_raw_records",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_content_items"),
        sa.UniqueConstraint("public_id", name="uq_content_items_public_id"),
        sa.UniqueConstraint(
            "owner_account_id", "item_type", "remote_id", name="uq_content_remote_key"
        ),
    )
    op.create_index(
        "ix_content_items_owner_published",
        "content_items",
        ["owner_account_id", "published_at"],
        unique=False,
    )
    op.create_table(
        "posts",
        sa.Column("content_item_id", sa.Integer(), nullable=False),
        sa.Column("tid", sa.String(length=255), nullable=False),
        sa.Column("repost_remote_id", sa.String(length=255), nullable=True),
        sa.Column("device_name", sa.String(length=255), nullable=True),
        sa.Column("location_name", sa.Text(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.ForeignKeyConstraint(
            ["content_item_id"],
            ["content_items.id"],
            name="fk_posts_content_item_id_content_items",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("content_item_id", name="pk_posts"),
    )
    op.create_table(
        "comments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("content_item_id", sa.Integer(), nullable=False),
        sa.Column("parent_comment_id", sa.Integer(), nullable=True),
        sa.Column("raw_record_id", sa.Integer(), nullable=True),
        sa.Column("remote_id", sa.String(length=255), nullable=False),
        sa.Column("author_uin", sa.String(length=32), nullable=True),
        sa.Column("author_name", sa.String(length=255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("published_at", sa.BigInteger(), nullable=True),
        sa.Column("first_seen_at", sa.BigInteger(), nullable=False),
        sa.Column("last_seen_at", sa.BigInteger(), nullable=False),
        sa.Column("visibility_status", sa.String(length=16), nullable=False),
        sa.CheckConstraint("length(remote_id) > 0", name="remote_id_not_empty"),
        sa.CheckConstraint(
            "visibility_status IN ('visible', 'unavailable', 'deleted')",
            name="visibility_status",
        ),
        sa.CheckConstraint("last_seen_at >= first_seen_at", name="seen_time_order"),
        sa.ForeignKeyConstraint(
            ["content_item_id"],
            ["content_items.id"],
            name="fk_comments_content_item_id_content_items",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_comment_id"],
            ["comments.id"],
            name="fk_comments_parent_comment_id_comments",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_record_id"],
            ["raw_records.id"],
            name="fk_comments_raw_record_id_raw_records",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_comments"),
        sa.UniqueConstraint("public_id", name="uq_comments_public_id"),
        sa.UniqueConstraint("content_item_id", "remote_id", name="uq_comment_remote_key"),
        sa.UniqueConstraint("id", "content_item_id", name="uq_comment_content_parent"),
    )
    op.create_index(
        "ix_comments_content_published",
        "comments",
        ["content_item_id", "published_at"],
        unique=False,
    )
    op.create_index(
        "ix_comments_parent_comment_id",
        "comments",
        ["parent_comment_id"],
        unique=False,
    )
    op.create_table(
        "media",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("content_item_id", sa.Integer(), nullable=False),
        sa.Column("comment_id", sa.Integer(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("media_type", sa.String(length=16), nullable=False),
        sa.Column("original_url", sa.Text(), nullable=False),
        sa.Column("normalized_url", sa.Text(), nullable=False),
        sa.Column("local_path", sa.Text(), nullable=True),
        sa.Column("download_status", sa.String(length=16), nullable=False),
        sa.Column("mime_type", sa.String(length=255), nullable=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("retry_at", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("position >= 0", name="position_non_negative"),
        sa.CheckConstraint("media_type IN ('image', 'video', 'audio', 'file')", name="media_type"),
        sa.CheckConstraint(
            "download_status IN ('pending', 'downloading', 'ready', 'failed', 'skipped')",
            name="download_status",
        ),
        sa.CheckConstraint("size_bytes IS NULL OR size_bytes >= 0", name="size_non_negative"),
        sa.CheckConstraint(
            "local_path IS NULL OR (substr(local_path, 1, 1) <> '/' AND instr(local_path, '..') = 0)",
            name="local_path_relative",
        ),
        sa.ForeignKeyConstraint(
            ["comment_id", "content_item_id"],
            ["comments.id", "comments.content_item_id"],
            name="fk_media_comment_content_comments",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["content_item_id"],
            ["content_items.id"],
            name="fk_media_content_item_id_content_items",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_media"),
        sa.UniqueConstraint("public_id", name="uq_media_public_id"),
    )
    op.create_index("ix_media_content_item_id", "media", ["content_item_id"], unique=False)
    op.create_index(
        "uq_media_content_position_url",
        "media",
        ["content_item_id", "position", "normalized_url"],
        unique=True,
        sqlite_where=sa.text("comment_id IS NULL"),
    )
    op.create_index(
        "uq_media_comment_position_url",
        "media",
        ["content_item_id", "comment_id", "position", "normalized_url"],
        unique=True,
        sqlite_where=sa.text("comment_id IS NOT NULL"),
    )


def _create_fts_indexes() -> None:
    """创建事实文本的 FTS5 external-content 表与同步触发器。"""

    statements = (
        """
        CREATE VIRTUAL TABLE content_items_fts USING fts5(
            title, body, author_name,
            content='content_items', content_rowid='id', tokenize='trigram'
        )
        """,
        """
        CREATE TRIGGER content_items_fts_ai AFTER INSERT ON content_items BEGIN
            INSERT INTO content_items_fts(rowid, title, body, author_name)
            VALUES (new.id, new.title, new.body, new.author_name);
        END
        """,
        """
        CREATE TRIGGER content_items_fts_ad AFTER DELETE ON content_items BEGIN
            INSERT INTO content_items_fts(content_items_fts, rowid, title, body, author_name)
            VALUES ('delete', old.id, old.title, old.body, old.author_name);
        END
        """,
        """
        CREATE TRIGGER content_items_fts_au AFTER UPDATE ON content_items BEGIN
            INSERT INTO content_items_fts(content_items_fts, rowid, title, body, author_name)
            VALUES ('delete', old.id, old.title, old.body, old.author_name);
            INSERT INTO content_items_fts(rowid, title, body, author_name)
            VALUES (new.id, new.title, new.body, new.author_name);
        END
        """,
        """
        CREATE VIRTUAL TABLE comments_fts USING fts5(
            body, author_name,
            content='comments', content_rowid='id', tokenize='trigram'
        )
        """,
        """
        CREATE TRIGGER comments_fts_ai AFTER INSERT ON comments BEGIN
            INSERT INTO comments_fts(rowid, body, author_name)
            VALUES (new.id, new.body, new.author_name);
        END
        """,
        """
        CREATE TRIGGER comments_fts_ad AFTER DELETE ON comments BEGIN
            INSERT INTO comments_fts(comments_fts, rowid, body, author_name)
            VALUES ('delete', old.id, old.body, old.author_name);
        END
        """,
        """
        CREATE TRIGGER comments_fts_au AFTER UPDATE ON comments BEGIN
            INSERT INTO comments_fts(comments_fts, rowid, body, author_name)
            VALUES ('delete', old.id, old.body, old.author_name);
            INSERT INTO comments_fts(rowid, body, author_name)
            VALUES (new.id, new.body, new.author_name);
        END
        """,
    )
    for statement in statements:
        op.execute(sa.text(statement))


def upgrade() -> None:
    """创建首版事实数据库结构与关键词索引。"""

    _create_fact_tables()
    _create_fts_indexes()


def downgrade() -> None:
    """按依赖逆序移除首版事实数据库结构。"""

    for trigger_name in (
        "comments_fts_au",
        "comments_fts_ad",
        "comments_fts_ai",
        "content_items_fts_au",
        "content_items_fts_ad",
        "content_items_fts_ai",
    ):
        op.execute(sa.text(f"DROP TRIGGER IF EXISTS {trigger_name}"))
    op.execute(sa.text("DROP TABLE IF EXISTS comments_fts"))
    op.execute(sa.text("DROP TABLE IF EXISTS content_items_fts"))
    op.drop_index("uq_media_comment_position_url", table_name="media")
    op.drop_index("uq_media_content_position_url", table_name="media")
    op.drop_index("ix_media_content_item_id", table_name="media")
    for table_name in (
        "media",
        "comments",
        "posts",
        "content_items",
        "raw_records",
        "sources",
        "accounts",
    ):
        op.drop_table(table_name)
