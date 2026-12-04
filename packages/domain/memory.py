# -*- encoding: utf-8 -*-
'''
file       : memory.py
Author     : zhizi
Date       : 2026-11-09 14:54:42
LastEditors: zhizi
LastEditTime: 2026-11-09 14:54:42
Description: 记忆文档、向量存储与模型提供者的独立协议

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import dataclass
from typing import Protocol


class ProviderUnavailable(RuntimeError):
    """表示外部模型或向量服务不可用，消息只包含固定错误分类。"""


@dataclass(frozen=True)
class MemoryDocument:
    """描述可从事实重建的单个文本切块。"""

    id: str
    content_item_id: str
    owner_id: str
    item_type: str
    published_at: int | None
    text: str
    content_hash: str


@dataclass(frozen=True)
class VectorHit:
    """保存向量候选及用于回表校验的版本信息。"""

    id: str
    content_item_id: str
    content_hash: str
    score: float


class EmbeddingProvider(Protocol):
    """隔离 Embedding SDK，仅接受文本和输出数值向量。"""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """批量生成有限维度向量，失败抛出脱敏异常。"""
        ...


class VectorStore(Protocol):
    """隔离可重建的向量投影及搜索实现。"""

    def replace(
        self, content_item_id: str, documents: list[MemoryDocument], vectors: list[list[float]]
    ) -> None:
        """幂等替换一个事实的全部切块；空文档表示删除。"""
        ...

    def search(self, vector: list[float], limit: int, filters: dict) -> list[VectorHit]:
        """按结构化条件返回语义候选。"""
        ...

    def close(self) -> None:
        """释放外部服务连接。"""
        ...
