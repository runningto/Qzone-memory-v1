# -*- encoding: utf-8 -*-
'''
file       : 0002_create_import_runs.py
Author     : zhizi
Date       : 2026-09-14 22:23:35
LastEditors: zhizi
LastEditTime: 2026-09-14 22:23:35
Description: 创建备份导入运行状态表

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """创建导入运行表及其状态和文件摘要索引。"""

    op.create_table(
        "import_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("public_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("target_uin", sa.String(length=32), nullable=False),
        sa.Column("source_format", sa.String(length=64), nullable=False),
        sa.Column("input_filename", sa.String(length=1024), nullable=False),
        sa.Column("input_sha256", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False),
        sa.Column("imported_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.BigInteger(), nullable=True),
        sa.Column("finished_at", sa.BigInteger(), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed')",
            name="status",
        ),
        sa.CheckConstraint("total_count >= 0", name="total_count_non_negative"),
        sa.CheckConstraint("imported_count >= 0", name="imported_count_non_negative"),
        sa.CheckConstraint("failed_count >= 0", name="failed_count_non_negative"),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name="fk_import_runs_account_id_accounts",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["sources.id"],
            name="fk_import_runs_source_id_sources",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_import_runs"),
        sa.UniqueConstraint("public_id", name="uq_import_runs_public_id"),
    )
    op.create_index(
        "ix_import_runs_status_created_at",
        "import_runs",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_import_runs_input_sha256",
        "import_runs",
        ["input_sha256"],
        unique=False,
    )


def downgrade() -> None:
    """移除导入运行表及其索引。"""

    op.drop_index("ix_import_runs_input_sha256", table_name="import_runs")
    op.drop_index("ix_import_runs_status_created_at", table_name="import_runs")
    op.drop_table("import_runs")
