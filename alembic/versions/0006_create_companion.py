# -*- encoding: utf-8 -*-
'''
file       : 0006_create_companion.py
Author     : zhizi
Date       : 2026-11-13 16:31:40
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: 新增与 QQ 归档隔离的长期对话和用户线索表

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """增加会话及级联消息，保留旧问答审计和所有 QQ 事实。"""
    op.create_table(
        "companion_threads",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("title", sa.String(80), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("turn_token", sa.String(36)),
        sa.Column("turn_expires", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "companion_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "thread_id",
            sa.String(36),
            sa.ForeignKey("companion_threads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint(
            "thread_id", "request_id", "role", name="uq_companion_message_request_role"
        ),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="role"),
    )
    op.create_index("ix_companion_messages_thread_id_id", "companion_messages", ["thread_id", "id"])
    op.create_table(
        "companion_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("text", sa.String(500), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    """移除伴侣对话数据，保留归档和问答审计。"""
    op.drop_table("companion_notes")
    op.drop_index("ix_companion_messages_thread_id_id", table_name="companion_messages")
    op.drop_table("companion_messages")
    op.drop_table("companion_threads")
