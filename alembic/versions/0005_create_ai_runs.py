# -*- encoding: utf-8 -*-
'''
file       : 0005_create_ai_runs.py
Author     : zhizi
Date       : 2026-11-09 15:07:28
LastEditors: zhizi
LastEditTime: 2026-11-09 15:07:28
Description: 新增最小化模型调用审计表且不保存私人正文

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import sqlalchemy as sa

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """仅记录引用、模型、token 和固定错误分类。"""
    op.create_table(
        "ai_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("prompt_version", sa.String(32), nullable=False),
        sa.Column("citation_ids", sa.JSON(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("status IN ('completed', 'uncertain', 'failed')", name="status"),
    )


def downgrade() -> None:
    """只移除审计表，保留事实和记忆索引。"""
    op.drop_table("ai_runs")
