# -*- encoding: utf-8 -*-
'''
file       : portable.py
Author     : zhizi
Date       : 2026-11-18 17:44:48
LastEditors: zhizi
LastEditTime: 2026-11-25 15:05:57
Description: 自有备份格式的严格记录契约、关系与完整性校验

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class BackupValidationError(ValueError):
    """表示备份格式、摘要或关系校验失败，错误不包含原始敏感输入。"""


class Record(BaseModel):
    """拒绝额外字段和隐式类型转换，所有身份使用公共 UUID。"""

    model_config = ConfigDict(extra="forbid", strict=True)
    public_id: str


class AccountRecord(Record):
    """仅保存归属账号公开事实，不携带授权和会话状态。"""

    uin: str = Field(pattern=r"^[0-9]{1,32}$")
    nickname: str | None
    created_at: int
    updated_at: int


class SourceRecord(Record):
    """记录目标账号的数据来源和采集器版本。"""

    account_id: str
    source_type: str = Field(min_length=1)
    endpoint: str
    target_uin: str
    api_version: str
    collector_version: str
    created_at: int
    updated_at: int


class RawRecord(Record):
    """保存再次脱敏的来源响应与必要元数据。"""

    source_id: str
    requested_at: int
    created_at: int
    request_summary: dict[str, Any] | None
    http_status: int | None
    content_type: str | None
    payload: Any
    parse_status: Literal["pending", "success", "failed"]
    normalizer_version: str | None


class PostRecord(Record):
    """保存说说公共事实和模块扩展，不暴露数据库内部整数主键。"""

    owner_account_id: str
    raw_record_id: str | None
    remote_id: str = Field(min_length=1)
    body: str
    title: str
    author_uin: str | None
    author_name: str | None
    published_at: int | None
    first_seen_at: int
    last_seen_at: int
    visibility_status: Literal["visible", "unavailable", "deleted"]
    repost_remote_id: str | None
    device_name: str | None
    location_name: str | None
    longitude: float | None
    latitude: float | None


class CommentRecord(Record):
    """保存评论与回复的来源键及父子关系。"""

    content_item_id: str
    parent_comment_id: str | None
    raw_record_id: str | None
    remote_id: str = Field(min_length=1)
    body: str
    author_uin: str | None
    author_name: str | None
    published_at: int | None
    first_seen_at: int
    last_seen_at: int
    visibility_status: Literal["visible", "unavailable", "deleted"]


class MediaRecord(Record):
    """区分已打包文件与不可用媒体，保留所属关系和脱敏来源身份。"""

    content_item_id: str
    comment_id: str | None
    position: int = Field(ge=0)
    media_type: Literal["image", "video", "audio", "file"]
    original_url: str
    normalized_url: str
    created_at: int
    updated_at: int
    mime_type: str | None
    size_bytes: int | None = Field(ge=0)
    sha256: str | None = Field(pattern=r"^[a-f0-9]{64}$")
    file: str | None
    status: Literal["ready", "unavailable"]
    error_code: Literal["not_archived", "local_media_missing_or_corrupt"] | None


SCHEMAS = {
    "account": AccountRecord,
    "sources": SourceRecord,
    "raw": RawRecord,
    "posts": PostRecord,
    "comments": CommentRecord,
    "media": MediaRecord,
}
FILES = {
    "account": "account.json",
    "sources": "sources.jsonl",
    "raw": "raw/records.jsonl",
    "posts": "posts.jsonl",
    "comments": "comments.jsonl",
    "media": "media.jsonl",
}


def validate_dataset(data: dict, target: str) -> dict:
    """严格验证字段、唯一来源键与聚合关系，并拒绝环形回复和悬空资源。"""
    try:
        for key, schema in SCHEMAS.items():
            data[key] = [schema.model_validate(row).model_dump() for row in data[key]]
            identifiers = [row["public_id"] for row in data[key]]
            for identifier in identifiers:
                UUID(identifier)
            if len(identifiers) != len(set(identifiers)):
                raise ValueError
        if len(data["account"]) != 1 or data["account"][0]["uin"] != target:
            raise ValueError
        account = data["account"][0]["public_id"]
        sources = {row["public_id"]: row for row in data["sources"]}
        raw = {row["public_id"] for row in data["raw"]}
        posts = {row["public_id"]: row for row in data["posts"]}
        comments = {row["public_id"]: row for row in data["comments"]}
        for source in sources.values():
            if source["account_id"] != account or source["target_uin"] != target:
                raise ValueError
        source_keys = [
            (
                r["source_type"],
                r["endpoint"],
                r["target_uin"],
                r["api_version"],
                r["collector_version"],
            )
            for r in sources.values()
        ]
        keys = [r["remote_id"] for r in posts.values()]
        comment_keys = [(r["content_item_id"], r["remote_id"]) for r in comments.values()]
        media_keys = [
            (r["content_item_id"], r["comment_id"], r["position"], r["normalized_url"])
            for r in data["media"]
        ]
        if any(
            len(values) != len(set(values))
            for values in [keys, source_keys, comment_keys, media_keys]
        ):
            raise ValueError
        for record in data["raw"]:
            if record["source_id"] not in sources:
                raise ValueError
        for post in posts.values():
            if post["owner_account_id"] != account:
                raise ValueError
        for row in [*posts.values(), *comments.values()]:
            if row["raw_record_id"] is not None and row["raw_record_id"] not in raw:
                raise ValueError
            if row["last_seen_at"] < row["first_seen_at"]:
                raise ValueError
        # 迭代拓扑遍历避免极深回复树导致递归栈溢出。
        unresolved = set(comments)
        resolved = set()
        while unresolved:
            current = {
                key
                for key in unresolved
                if comments[key]["parent_comment_id"] is None
                or comments[key]["parent_comment_id"] in resolved
            }
            if not current:
                raise ValueError
            for key in current:
                row = comments[key]
                parent = comments.get(row["parent_comment_id"])
                if row["content_item_id"] not in posts or (
                    parent and parent["content_item_id"] != row["content_item_id"]
                ):
                    raise ValueError
            unresolved -= current
            resolved |= current
        for row in data["media"]:
            parent = comments.get(row["comment_id"])
            if row["content_item_id"] not in posts or (
                row["comment_id"] is not None
                and (parent is None or parent["content_item_id"] != row["content_item_id"])
            ):
                raise ValueError
            if row["status"] == "ready" and (
                not row["file"] or not row["sha256"] or not row["size_bytes"]
            ):
                raise ValueError
            if (row["status"] == "ready" and row["error_code"] is not None) or (
                row["status"] != "ready" and (row["file"] is not None or row["error_code"] is None)
            ):
                raise ValueError
    except (ValidationError, ValueError, KeyError, TypeError):
        raise BackupValidationError("备份记录字段或关联关系无效") from None
    return data


def repair_comment_cycles(comments: list[dict]) -> list[dict]:
    """仅为导出副本断开历史回复环；原父引用逐项返回供报告审计，不更改源库。"""
    rows = {row["public_id"]: row for row in comments}
    resolved, repairs = set(), []
    for start in sorted(rows):
        path, positions = [], {}
        current = start
        while current is not None and current not in resolved:
            if current not in rows:
                raise BackupValidationError("本地评论存在悬空父引用")
            if current in positions:
                cycle = path[positions[current] :]
                identifier = min(cycle)
                row = rows[identifier]
                repairs.append(
                    {
                        "comment_id": identifier,
                        "original_parent_comment_id": row["parent_comment_id"],
                        "parent_comment_id": None,
                        "reason": "legacy_comment_cycle",
                    }
                )
                row["parent_comment_id"] = None
                break
            positions[current] = len(path)
            path.append(current)
            current = rows[current]["parent_comment_id"]
        resolved.update(path)
    return sorted(repairs, key=lambda row: row["comment_id"])


def validate_relationship_repairs(report: dict, comments: list[dict]) -> None:
    """校验可选历史关系报告；旧版无修复记录的有效备份继续兼容。"""
    repairs = report.get("comment_relationship_repairs", [])
    count = report.get("gaps", {}).get("comment_relationships_repaired", 0)
    if not isinstance(repairs, list) or type(count) is not int or count != len(repairs):
        raise BackupValidationError("评论关系修复报告无效")
    rows = {row["public_id"]: row for row in comments}
    seen = set()
    for record in repairs:
        if not isinstance(record, dict) or set(record) != {
            "comment_id",
            "original_parent_comment_id",
            "parent_comment_id",
            "reason",
        }:
            raise BackupValidationError("评论关系修复报告无效")
        identifier, parent = record["comment_id"], record["original_parent_comment_id"]
        if (
            not isinstance(identifier, str)
            or not isinstance(parent, str)
            or identifier in seen
            or identifier not in rows
            or parent not in rows
            or rows[identifier]["content_item_id"] != rows[parent]["content_item_id"]
            or rows[identifier]["parent_comment_id"] is not None
            or record["parent_comment_id"] is not None
            or record["reason"] != "legacy_comment_cycle"
        ):
            raise BackupValidationError("评论关系修复报告无效")
        seen.add(identifier)
