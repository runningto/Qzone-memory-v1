# -*- encoding: utf-8 -*-
'''
file       : __init__.py
Author     : zhizi
Date       : 2026-08-31 20:43:00
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 应用用例预留包

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from importlib import import_module

__all__ = ["BackupImportService", "PostsCollectionService"]


def __getattr__(name: str):
    """按需加载应用用例，避免在线采集导入旧备份适配器。"""

    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name = "collect_posts" if name == "PostsCollectionService" else "import_backup"
    return getattr(import_module(f"{__name__}.{module_name}"), name)
