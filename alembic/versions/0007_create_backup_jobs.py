# -*- encoding: utf-8 -*-
'''
file       : 0007_create_backup_jobs.py
Author     : zhizi
Date       : 2026-11-18 16:50:35
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 新增持久归档父任务、媒体子任务和账号请求限速表

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """仅增加归档任务表，不修改或重新采集既有个人资产。"""
    op.create_table(
        "backup_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("target_uin", sa.String(32), nullable=False),
        sa.Column("login_uin", sa.String(32), nullable=False),
        sa.Column("mode", sa.String(16), nullable=False),
        sa.Column("page_size", sa.Integer(), nullable=False),
        sa.Column("collection_run_id", sa.String(36)),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("phase", sa.String(24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("retry_at", sa.BigInteger(), nullable=False),
        sa.Column("lease_owner", sa.String(36)),
        sa.Column("lease_expires_at", sa.BigInteger()),
        sa.Column("error_code", sa.String(64)),
        sa.Column("report", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending','running','paused','waiting_login','partial','failed','cancelled','completed')",
            name="status",
        ),
        sa.CheckConstraint("mode IN ('full','incremental')", name="mode"),
    )
    op.create_index("ix_backup_jobs_status_retry", "backup_jobs", ["status", "retry_at"])
    op.create_table(
        "backup_media_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "job_id",
            sa.String(36),
            sa.ForeignKey("backup_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("media_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("retry_at", sa.BigInteger(), nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.UniqueConstraint("job_id", "media_id", name="uq_backup_media_job_media"),
    )
    op.create_table(
        "backup_account_limits",
        sa.Column("login_uin", sa.String(32), primary_key=True),
        sa.Column("next_request_at", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    """删除任务记录，保留所有已采集事实和本地媒体。"""
    op.drop_table("backup_account_limits")
    op.drop_table("backup_media_tasks")
    op.drop_index("ix_backup_jobs_status_retry", table_name="backup_jobs")
    op.drop_table("backup_jobs")
