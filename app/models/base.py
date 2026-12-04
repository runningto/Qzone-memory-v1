# -*- encoding: utf-8 -*-
'''
file       : base.py
Author     : zhizi
Date       : 2026-09-01 19:15:00
LastEditors: zhizi
LastEditTime: 2026-09-01 19:15:00
Description: SQLAlchemy 声明式模型基类与公共标识生成器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from uuid import uuid4

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """为全部事实模型提供统一命名约定的声明式基类。"""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def generate_public_id() -> str:
    """生成不依赖数据库内部主键的公共 UUID 字符串。"""

    return str(uuid4())
