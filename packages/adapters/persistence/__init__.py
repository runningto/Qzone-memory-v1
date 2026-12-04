# -*- encoding: utf-8 -*-
'''
file       : __init__.py
Author     : zhizi
Date       : 2026-08-31 20:43:00
LastEditors: zhizi
LastEditTime: 2026-09-15 00:27:26
Description: SQLAlchemy 事实与 SQLite 搜索仓储公共导出

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from packages.adapters.persistence.collection_repository import (
    SqlAlchemyCollectionRepository,
    SqlAlchemyCollectionUnitOfWork,
    SqlAlchemyCollectionUnitOfWorkFactory,
)
from packages.adapters.persistence.fact_repository import SqlAlchemyFactRepository
from packages.adapters.persistence.import_run_repository import (
    SqlAlchemyImportRunRepository,
    SqlAlchemyImportUnitOfWork,
    SqlAlchemyImportUnitOfWorkFactory,
)
from packages.adapters.persistence.search_repository import SqliteSearchRepository

__all__ = [
    "SqlAlchemyCollectionRepository",
    "SqlAlchemyCollectionUnitOfWork",
    "SqlAlchemyCollectionUnitOfWorkFactory",
    "SqlAlchemyFactRepository",
    "SqlAlchemyImportRunRepository",
    "SqlAlchemyImportUnitOfWork",
    "SqlAlchemyImportUnitOfWorkFactory",
    "SqliteSearchRepository",
]
