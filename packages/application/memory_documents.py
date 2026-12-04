# -*- encoding: utf-8 -*-
'''
file       : memory_documents.py
Author     : zhizi
Date       : 2026-11-09 14:54:42
LastEditors: zhizi
LastEditTime: 2026-11-09 14:54:42
Description: 从可见事实生成稳定的记忆切块及版本哈希

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import hashlib
import json
from uuid import NAMESPACE_URL, uuid5

from packages.domain.memory import MemoryDocument

CHUNK_VERSION = "post-context-v1"
CHUNK_SIZE = 1600
CHUNK_OVERLAP = 160


def build_documents(
    content_item_id: str,
    owner_id: str,
    item_type: str,
    published_at: int | None,
    title: str,
    body: str,
    comments: list[str],
    author: str = "",
) -> list[MemoryDocument]:
    """按固定字符边界切块；哈希包括所有上下文，任一事实变化使旧候选失效。"""
    text = "\n".join(part for part in [title, body, *comments] if part.strip())
    if not text.strip():
        return []
    digest = hashlib.sha256(
        json.dumps(
            [CHUNK_VERSION, owner_id, item_type, published_at, author, text],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    return [
        MemoryDocument(
            id=str(uuid5(NAMESPACE_URL, f"qzone-memory:{content_item_id}:{index}")),
            content_item_id=content_item_id,
            owner_id=owner_id,
            item_type=item_type,
            published_at=published_at,
            text=text[start : start + CHUNK_SIZE],
            content_hash=digest,
        )
        for index, start in enumerate(range(0, len(text), CHUNK_SIZE - CHUNK_OVERLAP))
    ]
