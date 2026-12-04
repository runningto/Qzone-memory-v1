# -*- encoding: utf-8 -*-
'''
file       : viewer.py
Author     : zhizi
Date       : 2026-11-18 17:46:09
LastEditors: zhizi
LastEditTime: 2026-11-18 18:06:52
Description: 无需联网的自包含备份查看器生成器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import json
from pathlib import Path


def write_viewer(root: Path, data: dict, report: dict) -> None:
    """内嵌文本关系，使用 textContent 和本地路径展示，禁止任何外网回退。"""
    payload = (
        json.dumps(
            {
                "posts": data["posts"],
                "comments": data["comments"],
                "media": data["media"],
                "report": report,
            },
            ensure_ascii=False,
        )
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )
    template = (Path(__file__).with_name("viewer.html")).read_text(encoding="utf-8")
    (root / "index.html").write_text(template.replace("__BACKUP_DATA__", payload), encoding="utf-8")
