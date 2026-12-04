# -*- encoding: utf-8 -*-
'''
file       : search_repository.py
Author     : zhizi
Date       : 2026-09-01 19:24:00
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: SQLite FTS5 关键词检索仓储实现

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Mapping
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from packages.domain.facts import SearchHit

# 摘要只截取命中附近的原文，不插入高亮字符，避免拆开正文中的 QQ 表情标记。
CONTENT_FTS_QUERY = text(
    """
    SELECT
        content_items.public_id AS content_item_id,
        'content_item' AS entity_type,
        content_items.public_id AS entity_id,
        snippet(content_items_fts, 1, '', '', '...', 20) AS snippet,
        bm25(content_items_fts) AS rank
    FROM content_items_fts
    JOIN content_items ON content_items.id = content_items_fts.rowid
    WHERE content_items_fts MATCH :query
      AND content_items.visibility_status = 'visible'
    LIMIT :limit
    """
)
COMMENT_FTS_QUERY = text(
    """
    SELECT
        content_items.public_id AS content_item_id,
        'comment' AS entity_type,
        comments.public_id AS entity_id,
        snippet(comments_fts, 0, '', '', '...', 20) AS snippet,
        bm25(comments_fts) AS rank
    FROM comments_fts
    JOIN comments ON comments.id = comments_fts.rowid
    JOIN content_items ON content_items.id = comments.content_item_id
    WHERE comments_fts MATCH :query
      AND comments.visibility_status = 'visible'
      AND content_items.visibility_status = 'visible'
    LIMIT :limit
    """
)
CONTENT_LIKE_QUERY = text(
    """
    SELECT
        public_id AS content_item_id,
        'content_item' AS entity_type,
        public_id AS entity_id,
        substr(CASE WHEN body <> '' THEN body ELSE title END, 1, 160) AS snippet,
        0.0 AS rank
    FROM content_items
    WHERE visibility_status = 'visible'
      AND (
          title LIKE :pattern ESCAPE '\\'
          OR body LIKE :pattern ESCAPE '\\'
          OR author_name LIKE :pattern ESCAPE '\\'
      )
    LIMIT :limit
    """
)
COMMENT_LIKE_QUERY = text(
    """
    SELECT
        content_items.public_id AS content_item_id,
        'comment' AS entity_type,
        comments.public_id AS entity_id,
        substr(comments.body, 1, 160) AS snippet,
        0.0 AS rank
    FROM comments
    JOIN content_items ON content_items.id = comments.content_item_id
    WHERE comments.visibility_status = 'visible'
      AND content_items.visibility_status = 'visible'
      AND (
          comments.body LIKE :pattern ESCAPE '\\'
          OR comments.author_name LIKE :pattern ESCAPE '\\'
      )
    LIMIT :limit
    """
)


class SqliteSearchRepository:
    """通过 FTS5 检索事实文本，并为极短查询提供参数化降级。"""

    def __init__(self, session: Session) -> None:
        """绑定由调用方管理生命周期的只读或读写 Session。"""

        self._session = session

    @staticmethod
    def _escape_fts_phrase(query: str) -> str:
        """将任意用户文本编码为不解释操作符的 FTS5 phrase。"""

        return f'"{query.replace(chr(34), chr(34) * 2)}"'

    @staticmethod
    def _escape_like(query: str) -> str:
        """转义 LIKE 通配符，使短查询保持字面量语义。"""

        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"%{escaped}%"

    @staticmethod
    def _to_hits(rows: list[Mapping[str, Any]]) -> list[SearchHit]:
        """将 SQLAlchemy 映射行转换为与持久化实现解耦的搜索结果。"""

        return [
            SearchHit(
                content_item_id=row["content_item_id"],
                entity_type=row["entity_type"],
                entity_id=row["entity_id"],
                snippet=row["snippet"] or "",
                rank=float(row["rank"]),
            )
            for row in rows
        ]

    @staticmethod
    def _term_statement(statement, count: int):
        """用固定 SQL 片段组合有限关键词 AND 条件，参数值始终单独绑定。"""
        source = statement.text
        start = source.index("      AND (")
        end = source.index("    LIMIT :limit")
        clause = source[start:end]
        return text(
            source[:start]
            + "".join(clause.replace(":pattern", f":pattern_{index}") for index in range(count))
            + source[end:]
        )

    def search(
        self, query: str, limit: int = 20, filters: dict | None = None, literal_terms: bool = False
    ) -> list[SearchHit]:
        """检索内容和评论，合并后按较小的 BM25 分数优先返回。"""

        normalized = query.strip()
        if not normalized:
            return []
        if limit <= 0:
            raise ValueError("limit 必须是正整数")

        if len(normalized) < 3:
            statements = (CONTENT_LIKE_QUERY, COMMENT_LIKE_QUERY)
            parameters = {"pattern": self._escape_like(normalized), "limit": limit}
        else:
            statements = (CONTENT_FTS_QUERY, COMMENT_FTS_QUERY)
            parameters = {"query": self._escape_fts_phrase(normalized), "limit": limit}

        if literal_terms and len(normalized.split()) > 1:
            terms = normalized.split()[:6]
            statements = tuple(
                self._term_statement(statement, len(terms))
                for statement in (CONTENT_LIKE_QUERY, COMMENT_LIKE_QUERY)
            )
            parameters = {
                "limit": limit,
                **{f"pattern_{index}": self._escape_like(term) for index, term in enumerate(terms)},
            }

        filters = filters or {}
        clauses = []
        for key, expression in {
            "account_id": "content_items.owner_account_id IN (SELECT id FROM accounts WHERE public_id = :account_id)",
            "item_type": "content_items.item_type = :item_type",
            "published_from": "content_items.published_at >= :published_from",
            "published_to": "content_items.published_at <= :published_to",
        }.items():
            if filters.get(key) is not None:
                clauses.append(expression)
                parameters[key] = filters[key]
        extra = "".join(f" AND {clause}" for clause in clauses)
        rows: list[Mapping[str, Any]] = []
        for statement in statements:
            rows.extend(
                self._session.execute(
                    text(
                        statement.text.replace(
                            "LIMIT :limit", extra + " ORDER BY rank, entity_id LIMIT :limit"
                        )
                    ),
                    parameters,
                )
                .mappings()
                .all()
            )
        hits = self._to_hits(rows)
        hits.sort(key=lambda hit: (hit.rank, hit.entity_type, hit.entity_id))
        return hits[:limit]

    def rebuild(self) -> None:
        """让两个 external-content FTS5 表从事实表重新生成索引。"""

        self._session.execute(
            text("INSERT INTO content_items_fts(content_items_fts) VALUES ('rebuild')")
        )
        self._session.execute(text("INSERT INTO comments_fts(comments_fts) VALUES ('rebuild')"))
