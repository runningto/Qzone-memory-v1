# -*- encoding: utf-8 -*-
'''
file       : backup_snapshot.py
Author     : zhizi
Date       : 2026-11-18 17:44:48
LastEditors: zhizi
LastEditTime: 2026-11-18 18:06:52
Description: 目标账号一致性快照读取及保守幂等恢复适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import json
import time
from pathlib import Path

from sqlalchemy import select, text

from app.core.database import session_scope
from app.models import Account, Comment, ContentItem, Media, Post, RawRecord, Source
from packages.adapters.qzone.payloads import normalize_media_url, sanitize_payload
from packages.domain.portable import FILES, BackupValidationError


def public_fields(model, exclude=()) -> dict:
    """读取声明字段而不触发 ORM 关系懒加载，内部主键不进入备份。"""
    return {
        column.key: getattr(model, column.key)
        for column in model.__table__.columns
        if column.key not in {"id", *exclude}
    }


class SqliteBackupSnapshot:
    """以显式只读事务输出一个目标账号的固定事实快照。"""

    def __init__(self, factory):
        """注入会话工厂，外部文件操作不持有 SQLite 写锁。"""
        self.factory = factory

    def write(self, destination: Path, target: str, checkpoint) -> None:
        """流式写出快照与私有媒体引用；读事务贯穿所有关联表查询。"""
        destination.mkdir(parents=True)
        with session_scope(self.factory) as session:
            session.execute(text("BEGIN"))
            account = session.scalar(select(Account).where(Account.uin == target))
            if account is None:
                raise BackupValidationError("目标账号没有本地归档")
            account_data = public_fields(account, {"authorization_status"})
            source_rows = list(
                session.scalars(
                    select(Source)
                    .where(Source.account_id == account.id, Source.target_uin == target)
                    .order_by(Source.id)
                )
            )
            sources = {row.id: row.public_id for row in source_rows}
            raw_ids = {}
            posts = {}
            comments = {}

            def emit(key, rows):
                """逐条写入 JSONL，文件中不保留内部数据库整数身份。"""
                path = destination / FILES[key]
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("w", encoding="utf-8") as output:
                    for row in rows:
                        checkpoint()
                        output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")

            emit("account", [account_data])
            emit(
                "sources",
                [
                    {
                        **public_fields(row),
                        "account_id": account.public_id,
                        "endpoint": normalize_media_url(row.endpoint)
                        if row.endpoint.startswith(("http:", "https:"))
                        else row.endpoint,
                    }
                    for row in source_rows
                ],
            )

            def raw_records():
                """仅导出该账号来源的脱敏原始响应，丢弃自由错误文本。"""
                statement = (
                    select(RawRecord)
                    .join(Source)
                    .where(Source.account_id == account.id, Source.target_uin == target)
                    .order_by(RawRecord.id)
                    .execution_options(yield_per=100)
                )
                for row in session.scalars(statement):
                    raw_ids[row.id] = row.public_id
                    value = public_fields(row, {"parse_error"})
                    value.update(
                        source_id=sources[row.source_id],
                        payload=sanitize_payload(json.loads(row.payload)),
                        request_summary=sanitize_payload(row.request_summary),
                    )
                    yield value

            emit("raw", raw_records())

            def reference(mapping, identifier):
                """拒绝跨目标或悬空引用，不静默丢弃来源和父子关系。"""
                if identifier is None:
                    return None
                if identifier not in mapping:
                    raise BackupValidationError("本地事实存在跨目标或悬空引用")
                return mapping[identifier]

            def post_records():
                """只导出说说及其扩展，原始引用不能跨出目标来源集合。"""
                statement = (
                    select(ContentItem, Post)
                    .join(Post, Post.content_item_id == ContentItem.id)
                    .where(
                        ContentItem.owner_account_id == account.id, ContentItem.item_type == "post"
                    )
                    .order_by(ContentItem.id)
                    .execution_options(yield_per=100)
                )
                for item, post in session.execute(statement):
                    posts[item.id] = item.public_id
                    value = public_fields(item, {"item_type"})
                    value.update(public_fields(post, {"content_item_id", "tid"}))
                    value.update(
                        owner_account_id=account.public_id,
                        raw_record_id=reference(raw_ids, item.raw_record_id),
                    )
                    yield value

            emit("posts", post_records())
            comment_rows = list(
                session.scalars(
                    select(Comment)
                    .join(ContentItem)
                    .where(
                        ContentItem.owner_account_id == account.id, ContentItem.item_type == "post"
                    )
                    .order_by(Comment.id)
                )
            )
            comments.update({row.id: row.public_id for row in comment_rows})
            emit(
                "comments",
                [
                    {
                        **public_fields(row),
                        "content_item_id": posts[row.content_item_id],
                        "parent_comment_id": reference(comments, row.parent_comment_id),
                        "raw_record_id": reference(raw_ids, row.raw_record_id),
                    }
                    for row in comment_rows
                ],
            )

            def media_records():
                """私有快照保留源文件相对路径，最终包由文件适配器重写为包内路径。"""
                statement = (
                    select(Media)
                    .join(ContentItem)
                    .where(
                        ContentItem.owner_account_id == account.id, ContentItem.item_type == "post"
                    )
                    .order_by(Media.id)
                    .execution_options(yield_per=100)
                )
                for row in session.scalars(statement):
                    value = public_fields(
                        row, {"download_status", "last_error", "retry_at", "local_path"}
                    )
                    value.update(
                        content_item_id=posts[row.content_item_id],
                        comment_id=reference(comments, row.comment_id),
                        original_url=normalize_media_url(row.original_url),
                        normalized_url=normalize_media_url(row.normalized_url),
                        file=None,
                        status="unavailable",
                        error_code="not_archived",
                        _local_path=row.local_path if row.download_status == "ready" else None,
                    )
                    yield value

            emit("media", media_records())
            (destination / "snapshot.json").write_text(
                json.dumps(
                    {
                        "target_uin": target,
                        "created_at": int(time.time()),
                        "timezone": "Asia/Shanghai",
                    }
                ),
                encoding="utf-8",
            )


class SqliteBackupRestore:
    """按来源稳定键恢复事实，既有同键内容保留并报告冲突。"""

    def __init__(self, factory, media_ready=None):
        """注入数据库和可选文件校验器，目标文件有效性由外部适配器判断。"""
        self.factory = factory
        self.media_ready = media_ready

    def apply(self, data: dict) -> dict:
        """单事务映射公共 UUID 和内部引用，触发器负责 FTS/outbox 更新。"""
        counts = {"inserted": 0, "preserved": 0, "conflicts": 0, "media_repaired": 0}
        maps = {key: {} for key in FILES}
        with session_scope(self.factory) as session:
            session.execute(text("BEGIN IMMEDIATE"))

            def save(key, model, record, identity, fields):
                """仅新增缺失稳定键，拒绝 UUID 被其他来源身份占用。"""
                current = session.scalar(select(model).where(*identity))
                duplicate = session.scalar(
                    select(model).where(model.public_id == record["public_id"])
                )
                if duplicate is not None and duplicate is not current:
                    raise BackupValidationError("公共 UUID 与目标库其他来源身份冲突")
                if current is None:
                    current = model(public_id=record["public_id"], **fields)
                    session.add(current)
                    session.flush()
                    counts["inserted"] += 1
                else:
                    counts["preserved"] += 1
                    if any(
                        getattr(current, name) != value
                        for name, value in fields.items()
                        if name not in {"authorization_status"}
                    ):
                        counts["conflicts"] += 1
                maps[key][record["public_id"]] = current.id
                return current

            record = data["account"][0]
            fields = {key: value for key, value in record.items() if key != "public_id"}
            fields["authorization_status"] = "unknown"
            account = save("account", Account, record, [Account.uin == record["uin"]], fields)
            for record in data["sources"]:
                fields = {key: value for key, value in record.items() if key != "public_id"}
                fields["account_id"] = account.id
                identity = [
                    getattr(Source, key) == fields[key]
                    for key in (
                        "account_id",
                        "source_type",
                        "endpoint",
                        "target_uin",
                        "api_version",
                        "collector_version",
                    )
                ]
                save("sources", Source, record, identity, fields)
            for record in data["raw"]:
                fields = {key: value for key, value in record.items() if key != "public_id"}
                fields.update(
                    source_id=maps["sources"][record["source_id"]],
                    payload=json.dumps(record["payload"], ensure_ascii=False, sort_keys=True),
                )
                save(
                    "raw",
                    RawRecord,
                    record,
                    [
                        RawRecord.public_id == record["public_id"],
                        RawRecord.source_id == fields["source_id"],
                    ],
                    fields,
                )
            extra = {"repost_remote_id", "device_name", "location_name", "longitude", "latitude"}
            for record in data["posts"]:
                fields = {
                    key: value for key, value in record.items() if key not in extra | {"public_id"}
                }
                fields.update(
                    owner_account_id=account.id,
                    item_type="post",
                    raw_record_id=maps["raw"].get(record["raw_record_id"]),
                )
                item = save(
                    "posts",
                    ContentItem,
                    record,
                    [
                        ContentItem.owner_account_id == account.id,
                        ContentItem.item_type == "post",
                        ContentItem.remote_id == record["remote_id"],
                    ],
                    fields,
                )
                extension = session.get(Post, item.id)
                if extension is None:
                    session.add(
                        Post(
                            content_item_id=item.id,
                            tid=record["remote_id"],
                            **{key: record[key] for key in extra},
                        )
                    )
                elif any(getattr(extension, key) != record[key] for key in extra):
                    counts["conflicts"] += 1
            unresolved = {row["public_id"]: row for row in data["comments"]}
            while unresolved:
                ready = [
                    row
                    for row in unresolved.values()
                    if row["parent_comment_id"] is None
                    or row["parent_comment_id"] in maps["comments"]
                ]
                for record in ready:
                    fields = {key: value for key, value in record.items() if key != "public_id"}
                    fields.update(
                        content_item_id=maps["posts"][record["content_item_id"]],
                        parent_comment_id=maps["comments"].get(record["parent_comment_id"]),
                        raw_record_id=maps["raw"].get(record["raw_record_id"]),
                    )
                    save(
                        "comments",
                        Comment,
                        record,
                        [
                            Comment.content_item_id == fields["content_item_id"],
                            Comment.remote_id == record["remote_id"],
                        ],
                        fields,
                    )
                    del unresolved[record["public_id"]]
            for record in data["media"]:
                fields = {
                    key: value
                    for key, value in record.items()
                    if key not in {"public_id", "status", "error_code", "file"}
                }
                fields.update(
                    content_item_id=maps["posts"][record["content_item_id"]],
                    comment_id=maps["comments"].get(record["comment_id"]),
                    local_path=record["file"][6:] if record["file"] else None,
                    download_status="ready" if record["file"] else "pending",
                )
                item = save(
                    "media",
                    Media,
                    record,
                    [
                        Media.content_item_id == fields["content_item_id"],
                        Media.comment_id == fields["comment_id"],
                        Media.position == record["position"],
                        Media.normalized_url == record["normalized_url"],
                    ],
                    fields,
                )
                ready = item.download_status == "ready" and (
                    self.media_ready is None
                    or self.media_ready(item.local_path, item.sha256, item.size_bytes)
                )
                if record["file"] and not ready:
                    for key in (
                        "local_path",
                        "sha256",
                        "size_bytes",
                        "mime_type",
                        "download_status",
                    ):
                        setattr(item, key, fields[key])
                    counts["media_repaired"] += 1
            session.flush()
        return counts
