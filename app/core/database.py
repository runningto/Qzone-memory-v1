# -*- encoding: utf-8 -*-
'''
file       : database.py
Author     : zhizi
Date       : 2026-09-01 17:20:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:16:00
Description: SQLite 引擎、会话事务与连接健康检查

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from typing import Any

from sqlalchemy import URL, create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings


def _configure_sqlite_connection(
    dbapi_connection: Any,
    _connection_record: Any,
    *,
    busy_timeout_ms: int,
) -> None:
    """为每个 SQLite 连接启用外键、WAL 和锁等待时间。"""

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
    finally:
        cursor.close()


def build_database_url(settings: Settings) -> URL:
    """根据统一数据目录构建 SQLite URL，供应用和迁移共用。"""

    return URL.create(
        drivername="sqlite+pysqlite",
        database=str(settings.database_path.resolve()),
    )


def create_database_engine(settings: Settings) -> Engine:
    """根据应用配置创建统一的 SQLite SQLAlchemy Engine。"""

    engine = create_engine(
        build_database_url(settings),
        connect_args={"check_same_thread": False},
        pool_pre_ping=True,
    )
    event.listen(
        engine,
        "connect",
        partial(
            _configure_sqlite_connection,
            busy_timeout_ms=settings.sqlite_busy_timeout_ms,
        ),
    )
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """创建禁止隐式过期的同步 Session 工厂。"""

    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@contextmanager
def session_scope(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """提供用例级事务边界，成功提交并在异常时完整回滚。"""

    session = session_factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def database_is_available(engine: Engine) -> bool:
    """执行轻量查询并返回数据库是否可用，不向接口泄露底层异常。"""

    try:
        with engine.connect() as connection:
            return connection.execute(text("SELECT 1")).scalar_one() == 1
    except SQLAlchemyError:
        return False
