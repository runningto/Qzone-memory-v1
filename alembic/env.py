# -*- encoding: utf-8 -*-
'''
file       : env.py
Author     : zhizi
Date       : 2026-09-01 19:16:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:27:00
Description: Alembic 在线与离线迁移环境

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from sqlalchemy import engine_from_config, pool

from alembic import context
from app.core.config import Settings
from app.core.database import build_database_url
from app.models import Base

config = context.config
target_metadata = Base.metadata


def include_schema_object(
    obj: object,
    name: str | None,
    object_type: str,
    reflected: bool,
    compare_to: object | None,
) -> bool:
    """自动比较时忽略由 FTS5 管理且不属于 ORM metadata 的虚拟表。"""

    del obj, object_type, compare_to
    fts_prefixes = ("content_items_fts", "comments_fts")
    return not (reflected and name is not None and name.startswith(fts_prefixes))


def get_database_url() -> str:
    """优先读取调用方覆盖 URL，否则复用应用 Settings 计算数据库地址。"""

    configured_url = config.get_main_option("sqlalchemy.url").strip()
    if configured_url:
        return configured_url

    settings = Settings()
    settings.prepare_runtime_directories()
    return build_database_url(settings).render_as_string(hide_password=False)


def run_migrations_offline() -> None:
    """在不建立数据库连接时生成可执行迁移 SQL。"""

    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        include_object=include_schema_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """建立短连接并在事务中执行数据库迁移。"""

    configuration = config.get_section(config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = get_database_url()
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args={"check_same_thread": False},
    )

    with connectable.connect() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_object=include_schema_object,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
