# -*- encoding: utf-8 -*-
'''
file       : 0003_create_collection_runs.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-09-15 00:27:26
Description: 创建在线说说采集运行与分页账本表

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """创建采集运行与分页账本表。"""

    op.create_table(
        "collection_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("target_uin", sa.String(length=32), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("page_size", sa.Integer(), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False),
        sa.Column("imported_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("since_published_at", sa.BigInteger(), nullable=True),
        sa.Column("started_at", sa.BigInteger(), nullable=True),
        sa.Column("finished_at", sa.BigInteger(), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'cancelled')",
            name="status",
        ),
        sa.CheckConstraint("mode IN ('full', 'incremental')", name="mode"),
        sa.CheckConstraint("total_count >= 0", name="total_count_non_negative"),
        sa.CheckConstraint("imported_count >= 0", name="imported_count_non_negative"),
        sa.CheckConstraint("failed_count >= 0", name="failed_count_non_negative"),
        sa.CheckConstraint("page_size > 0", name="page_size_positive"),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name="fk_collection_runs_account_id",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name="fk_collection_runs_source_id", ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_collection_runs"),
        sa.UniqueConstraint("public_id", name="uq_collection_runs_public_id"),
    )
    op.create_index(
        "ix_collection_runs_status_created_at",
        "collection_runs",
        ["status", "created_at"],
        unique=False,
    )
    op.create_table(
        "collection_pages",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("collection_run_id", sa.Integer(), nullable=False),
        sa.Column("offset", sa.Integer(), nullable=False),
        sa.Column("page_size", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.BigInteger(), nullable=True),
        sa.Column("finished_at", sa.BigInteger(), nullable=True),
        sa.Column("raw_record_id", sa.Integer(), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'skipped')",
            name="status",
        ),
        sa.CheckConstraint("offset >= 0", name="offset_non_negative"),
        sa.CheckConstraint("page_size > 0", name="page_size_positive"),
        sa.CheckConstraint("attempt_count >= 0", name="attempt_count_non_negative"),
        sa.CheckConstraint("item_count >= 0", name="item_count_non_negative"),
        sa.ForeignKeyConstraint(
            ["collection_run_id"],
            ["collection_runs.id"],
            name="fk_collection_pages_run_id",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_record_id"],
            ["raw_records.id"],
            name="fk_collection_pages_raw_record_id",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_collection_pages"),
        sa.UniqueConstraint("public_id", name="uq_collection_pages_public_id"),
        sa.UniqueConstraint("collection_run_id", "offset", name="uq_collection_page_offset"),
    )
    op.create_index(
        "ix_collection_pages_run_status_offset",
        "collection_pages",
        ["collection_run_id", "status", "offset"],
        unique=False,
    )


def downgrade() -> None:
    """按外键依赖逆序移除采集账本表。"""

    op.drop_index("ix_collection_pages_run_status_offset", table_name="collection_pages")
    op.drop_table("collection_pages")
    op.drop_index("ix_collection_runs_status_created_at", table_name="collection_runs")
    op.drop_table("collection_runs")
