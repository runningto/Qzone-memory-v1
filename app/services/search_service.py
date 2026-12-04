# -*- encoding: utf-8 -*-
'''
file       : search_service.py
Author     : zhizi
Date       : 2026-08-31 20:43:00
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: 关键词、语义和 RRF 混合检索应用服务

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import asdict

from sqlalchemy.orm import Session

from app.models import MemoryDocumentRow
from packages.adapters.persistence.memory_repository import current_documents
from packages.adapters.persistence.search_repository import SqliteSearchRepository
from packages.domain.memory import ProviderUnavailable


class SearchQueryService:
    """检索必须回表核对当前事实和模型版本，外部服务失败可降级关键词。"""

    def __init__(self, runtime=None, signature: str = "") -> None:
        """注入外部端口集合；省略运行时仍可使用关键词搜索。"""
        self.runtime, self.signature = runtime, signature

    def search(
        self,
        session: Session,
        query: str,
        limit: int,
        mode: str = "keyword",
        filters: dict | None = None,
        literal_terms: bool = False,
    ) -> dict:
        """结构化条件同时作用于两种候选，RRF 按事实去重并保留评论定位。"""
        filters = filters or {}
        keyword = [
            asdict(hit)
            for hit in SqliteSearchRepository(session).search(
                query, limit if mode == "keyword" else min(500, limit * 5), filters, literal_terms
            )
        ]
        result = {
            "query": query,
            "hits": keyword[:limit],
            "requested_mode": mode,
            "actual_mode": "keyword",
            "degraded_reason": None,
        }
        if mode == "keyword":
            return result
        try:
            if self.runtime is None:
                raise ProviderUnavailable("embedding_not_configured")
            vector = self.runtime.embedding.embed([query])[0]
            candidates = self.runtime.vector.search(vector, min(500, limit * 5), filters)
            semantic, seen, current = [], set(), {}
            for hit in candidates:
                if hit.content_item_id in seen:
                    continue
                row = session.get(MemoryDocumentRow, hit.id)
                if (
                    row is None
                    or not row.indexed
                    or row.embedding_signature != self.signature
                    or row.content_hash != hit.content_hash
                ):
                    continue
                if hit.content_item_id not in current:
                    current[hit.content_item_id] = current_documents(session, hit.content_item_id)
                documents = current[hit.content_item_id]
                document = next(
                    (d for d in documents if d.id == hit.id and d.content_hash == hit.content_hash),
                    None,
                )
                if document is None or not self._matches(document, filters):
                    continue
                seen.add(hit.content_item_id)
                semantic.append(
                    {
                        "content_item_id": hit.content_item_id,
                        "entity_type": "content_item",
                        "entity_id": hit.content_item_id,
                        "snippet": document.text[:240],
                        "rank": hit.score,
                    }
                )
            if not semantic:
                result["degraded_reason"] = "index_empty_or_stale"
                return result
            result["actual_mode"] = mode
            result["hits"] = (
                semantic[:limit] if mode == "semantic" else self._fuse(keyword, semantic, limit)
            )
        except ProviderUnavailable as exc:
            result["degraded_reason"] = str(exc)
        return result

    @staticmethod
    def _matches(document, filters: dict) -> bool:
        """再次检查回表后的账号与时间，避免元数据更新窗口内返回过期向量。"""
        return not (
            (filters.get("account_id") is not None and document.owner_id != filters["account_id"])
            or (filters.get("item_type") is not None and document.item_type != filters["item_type"])
            or (
                filters.get("published_from") is not None
                and (
                    document.published_at is None
                    or document.published_at < filters["published_from"]
                )
            )
            or (
                filters.get("published_to") is not None
                and (
                    document.published_at is None or document.published_at > filters["published_to"]
                )
            )
        )

    @staticmethod
    def _fuse(keyword: list[dict], semantic: list[dict], limit: int) -> list[dict]:
        """按内容 UUID 去重，用 reciprocal rank fusion 合并不同分数量纲。"""
        scores, hits = {}, {}
        for group in [keyword, semantic]:
            seen = set()
            for position, hit in enumerate(group, 1):
                identifier = hit["content_item_id"]
                if identifier in seen:
                    continue
                seen.add(identifier)
                scores[identifier] = scores.get(identifier, 0) + 1 / (60 + position)
                hits.setdefault(identifier, hit)
        return [
            dict(hits[key], rank=scores[key])
            for key in sorted(scores, key=lambda key: (-scores[key], key))[:limit]
        ]
