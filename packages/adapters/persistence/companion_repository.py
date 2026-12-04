# -*- encoding: utf-8 -*-
'''
file       : companion_repository.py
Author     : zhizi
Date       : 2026-11-13 16:32:35
LastEditors: zhizi
LastEditTime: 2026-11-13 17:00:12
Description: 拾落对话持久化、分页、单轮租约和幂等提交

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import time
from uuid import uuid4

from sqlalchemy import and_, delete, or_, select, update

from app.core.database import session_scope
from app.models import CompanionMessage, CompanionNote, CompanionThread


class CompanionMissing(LookupError):
    """表示线程或用户线索不存在。"""


class CompanionBusy(RuntimeError):
    """表示线程正在生成或租约已被其他请求接管。"""


class CompanionRepository:
    """使用短事务保存长期对话，不在模型请求期间持有数据库写锁。"""

    def __init__(self, factory) -> None:
        """注入 SQLite 会话工厂。"""
        self.factory = factory

    @staticmethod
    def thread_dict(row) -> dict:
        """隔离线程内部生成租约和摘要。"""
        return {key: getattr(row, key) for key in ("id", "title", "created_at", "updated_at")}

    @staticmethod
    def message_dict(row) -> dict:
        """展开服务端核验的消息附加字段。"""
        return {
            "id": row.id,
            "role": row.role,
            "content": row.content,
            "created_at": row.created_at,
            **row.details,
        }

    def threads(self, before: str | None = None) -> dict:
        """以时间和 UUID 组成游标分页，长期使用不会丢失较早的会话入口。"""
        with session_scope(self.factory) as session:
            statement = select(CompanionThread).order_by(
                CompanionThread.updated_at.desc(), CompanionThread.id.desc()
            )
            if before is not None:
                cursor = session.get(CompanionThread, before)
                if cursor is None:
                    raise CompanionMissing()
                statement = statement.where(
                    or_(
                        CompanionThread.updated_at < cursor.updated_at,
                        and_(
                            CompanionThread.updated_at == cursor.updated_at,
                            CompanionThread.id < cursor.id,
                        ),
                    )
                )
            rows = list(session.scalars(statement.limit(31)))
            return {
                "items": [self.thread_dict(row) for row in rows[:30]],
                "has_more": len(rows) > 30,
            }

    def create(self) -> dict:
        """创建空会话，第一条成功消息再设置标题。"""
        now = int(time.time())
        with session_scope(self.factory) as session:
            row = CompanionThread(title="一段新的拾落", summary="", created_at=now, updated_at=now)
            session.add(row)
            session.flush()
            return self.thread_dict(row)

    def detail(self, thread_id: str, before: int | None = None, limit: int = 40) -> dict:
        """倒序选取历史页，返回按阅读顺序排列的消息；游标为消息整数 ID。"""
        with session_scope(self.factory) as session:
            thread = session.get(CompanionThread, thread_id)
            if thread is None:
                raise CompanionMissing()
            statement = select(CompanionMessage).where(CompanionMessage.thread_id == thread_id)
            if before is not None:
                statement = statement.where(CompanionMessage.id < before)
            rows = list(
                session.scalars(statement.order_by(CompanionMessage.id.desc()).limit(limit + 1))
            )
            return {
                "thread": self.thread_dict(thread),
                "messages": [self.message_dict(row) for row in reversed(rows[:limit])],
                "has_more": len(rows) > limit,
            }

    def remove(self, thread_id: str) -> None:
        """删除会话及其全部消息和摘要，正在生成时要求稍后重试。"""
        with session_scope(self.factory) as session:
            removed = session.execute(
                delete(CompanionThread).where(
                    CompanionThread.id == thread_id,
                    or_(
                        CompanionThread.turn_token.is_(None),
                        CompanionThread.turn_expires <= int(time.time()),
                    ),
                )
            )
            if not removed.rowcount:
                if session.get(CompanionThread, thread_id) is not None:
                    raise CompanionBusy()
                raise CompanionMissing()

    def notes(self) -> list[dict]:
        """按保存时间读取全部用户自述线索，最多五十条。"""
        with session_scope(self.factory) as session:
            return [
                {"id": row.id, "text": row.text, "created_at": row.created_at}
                for row in session.scalars(
                    select(CompanionNote).order_by(CompanionNote.created_at, CompanionNote.id)
                )
            ]

    def add_note(self, text: str) -> dict:
        """原样保存用户明确提交的线索，重复文本直接复用，不生成模型推测。"""
        with session_scope(self.factory) as session:
            # 取得 SQLite 写锁，避免并发插入绕过总数限制。
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
            rows = list(session.scalars(select(CompanionNote)))
            row = next((row for row in rows if row.text == text), None)
            if row is None:
                if len(rows) >= 50:
                    raise ValueError("最多保留 50 条线索，请先整理已有记忆。")
                row = CompanionNote(text=text, created_at=int(time.time()))
                session.add(row)
                session.flush()
            return {"id": row.id, "text": row.text, "created_at": row.created_at}

    def remove_note(self, note_id: str) -> None:
        """忘记指定线索，不修改其他会话或归档。"""
        with session_scope(self.factory) as session:
            if not session.execute(
                delete(CompanionNote).where(CompanionNote.id == note_id)
            ).rowcount:
                raise CompanionMissing()

    def acquire(self, thread_id: str, request_id: str, text: str, lease_seconds: int = 600) -> dict:
        """按配置的最大模型耗时原子领取有限租约，已完成请求返回既有结果。"""
        now, token = int(time.time()), str(uuid4())
        with session_scope(self.factory) as session:
            acquired = session.execute(
                update(CompanionThread)
                .where(
                    CompanionThread.id == thread_id,
                    or_(CompanionThread.turn_token.is_(None), CompanionThread.turn_expires <= now),
                )
                .values(turn_token=token, turn_expires=now + lease_seconds)
            )
            if not acquired.rowcount:
                if session.get(CompanionThread, thread_id) is None:
                    raise CompanionMissing()
                raise CompanionBusy()
            rows = list(
                session.scalars(
                    select(CompanionMessage)
                    .where(
                        CompanionMessage.thread_id == thread_id,
                        CompanionMessage.request_id == request_id,
                    )
                    .order_by(CompanionMessage.id)
                )
            )
            if rows:
                if rows[0].content != text:
                    raise ValueError("同一请求标识不能用于不同内容。")
                session.execute(
                    update(CompanionThread)
                    .where(CompanionThread.id == thread_id)
                    .values(turn_token=None, turn_expires=0)
                )
                return {
                    "cached": {
                        "user": self.message_dict(rows[0]),
                        "assistant": self.message_dict(rows[1]),
                    }
                }
            thread = session.get(CompanionThread, thread_id)
            recent = list(
                session.scalars(
                    select(CompanionMessage)
                    .where(CompanionMessage.thread_id == thread_id)
                    .order_by(CompanionMessage.id.desc())
                    .limit(12)
                )
            )
            previous_searches = next(
                (
                    row.details.get("tools", [])
                    for row in recent
                    if row.role == "assistant" and row.details.get("tools")
                ),
                [],
            )
            return {
                "token": token,
                "previous_searches": [
                    {
                        key: value
                        for key, value in tool.items()
                        if key in {"query", "published_from", "published_to"}
                    }
                    for tool in previous_searches[:3]
                ],
                "summary": thread.summary,
                "history": [
                    {"role": row.role, "content": row.content[:2000]} for row in reversed(recent)
                ],
            }

    def release(self, thread_id: str, token: str) -> None:
        """失败时只释放本请求仍持有的租约，不干扰后续请求。"""
        with session_scope(self.factory) as session:
            session.execute(
                update(CompanionThread)
                .where(CompanionThread.id == thread_id, CompanionThread.turn_token == token)
                .values(turn_token=None, turn_expires=0)
            )

    def finish(
        self,
        thread_id: str,
        token: str,
        request_id: str,
        text: str,
        answer: str,
        details: dict,
        summary: str,
        note: str | None = None,
    ) -> dict:
        """核对租约后原子保存一问一答、摘要及用户明确要求的跨会话线索。"""
        now = int(time.time())
        with session_scope(self.factory) as session:
            claimed = session.execute(
                update(CompanionThread)
                .where(
                    CompanionThread.id == thread_id,
                    CompanionThread.turn_token == token,
                    CompanionThread.turn_expires > now,
                )
                .values(turn_token=None, turn_expires=0, updated_at=now, summary=summary)
            )
            if not claimed.rowcount:
                raise CompanionBusy()
            thread = session.get(CompanionThread, thread_id)
            if not session.scalar(
                select(CompanionMessage.id).where(CompanionMessage.thread_id == thread_id).limit(1)
            ):
                thread.title = text[:40]
            remembered = False
            if note:
                rows = list(session.scalars(select(CompanionNote)))
                remembered = any(row.text == note for row in rows)
                if not remembered and len(rows) >= 50:
                    raise ValueError("最多保留 50 条线索，请先在「关于你」整理已有记忆。")
                if not remembered:
                    session.add(CompanionNote(text=note, created_at=now))
                    remembered = True
            details = dict(details, remembered=remembered)
            user = CompanionMessage(
                thread_id=thread_id,
                request_id=request_id,
                role="user",
                content=text,
                details={},
                created_at=now,
            )
            assistant = CompanionMessage(
                thread_id=thread_id,
                request_id=request_id,
                role="assistant",
                content=answer,
                details=details,
                created_at=now,
            )
            session.add_all([user, assistant])
            session.flush()
            return {"user": self.message_dict(user), "assistant": self.message_dict(assistant)}
