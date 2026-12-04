# -*- encoding: utf-8 -*-
'''
file       : milvus.py
Author     : zhizi
Date       : 2026-11-09 14:54:42
LastEditors: zhizi
LastEditTime: 2026-11-09 14:54:42
Description: Milvus Lite 与 Standalone 向量存储适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import json
from threading import RLock

from packages.domain.memory import MemoryDocument, ProviderUnavailable, VectorHit


class MilvusVectorStore:
    """延迟连接 Milvus，基础浏览不依赖服务启动；按模型签名隔离 collection。"""

    def __init__(
        self, uri: str, token: str | None, collection: str, dimension: int, timeout: float = 10
    ) -> None:
        """保存连接参数，嵌入文件模式只供测试或单进程工具使用。"""
        self.uri, self._token, self.collection = uri, token, collection
        self.dimension, self.timeout = dimension, timeout
        self._client = None
        self._lock = RLock()

    def _connect(self):
        """首次使用时创建精确 schema；仅使用调用方自己的 collection。"""
        with self._lock:
            if self._client is not None:
                return self._client
            from pymilvus import DataType, MilvusClient

            client = MilvusClient(uri=self.uri, token=self._token or "", timeout=self.timeout)
            try:
                if not client.has_collection(self.collection):
                    schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
                    schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=36)
                    for name, size in [
                        ("content_item_id", 36),
                        ("owner_id", 36),
                        ("item_type", 32),
                        ("content_hash", 64),
                    ]:
                        schema.add_field(name, DataType.VARCHAR, max_length=size)
                    schema.add_field("published_at", DataType.INT64)
                    schema.add_field("vector", DataType.FLOAT_VECTOR, dim=self.dimension)
                    indexes = client.prepare_index_params()
                    indexes.add_index("vector", index_type="FLAT", metric_type="COSINE")
                    client.create_collection(self.collection, schema=schema, index_params=indexes)
            except Exception:
                client.close()
                raise
            self._client = client
            return client

    def replace(
        self, content_item_id: str, documents: list[MemoryDocument], vectors: list[list[float]]
    ) -> None:
        """替换来源的全部向量；删除及 upsert 均可安全重复执行。"""
        try:
            client = self._connect()
            client.delete(
                self.collection, filter=f"content_item_id == {json.dumps(content_item_id)}"
            )
            if documents:
                client.upsert(
                    self.collection,
                    data=[
                        {
                            "id": doc.id,
                            "content_item_id": doc.content_item_id,
                            "owner_id": doc.owner_id,
                            "item_type": doc.item_type,
                            "published_at": doc.published_at
                            if doc.published_at is not None
                            else -1,
                            "content_hash": doc.content_hash,
                            "vector": vector,
                        }
                        for doc, vector in zip(documents, vectors, strict=True)
                    ],
                )
        except Exception:  # noqa: BLE001 -- 外部 SDK 边界禁止透传含密钥的异常。
            raise ProviderUnavailable("vector_unavailable") from None

    def search(self, vector: list[float], limit: int, filters: dict) -> list[VectorHit]:
        """以 JSON 编码字符串过滤表达式，避免用户条件注入 Milvus 表达式。"""
        expressions = []
        for key, field in [("account_id", "owner_id"), ("item_type", "item_type")]:
            if filters.get(key) is not None:
                expressions.append(f"{field} == {json.dumps(filters[key])}")
        for key, op in [("published_from", ">="), ("published_to", "<=")]:
            if filters.get(key) is not None:
                expressions.append(f"published_at {op} {int(filters[key])}")
                expressions.append("published_at >= 0")
        try:
            response = self._connect().search(
                self.collection,
                data=[vector],
                limit=limit,
                filter=" and ".join(expressions),
                output_fields=["content_item_id", "content_hash"],
                consistency_level="Strong",
            )
            return [
                VectorHit(
                    str(hit["id"]),
                    hit["entity"]["content_item_id"],
                    hit["entity"]["content_hash"],
                    float(hit["distance"]),
                )
                for hit in response[0]
            ]
        except Exception:  # noqa: BLE001 -- 外部 SDK 边界禁止透传含密钥的异常。
            raise ProviderUnavailable("vector_unavailable") from None

    def close(self) -> None:
        """关闭延迟建立的连接。"""
        if self._client is not None:
            self._client.close()
            self._client = None
