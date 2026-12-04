# -*- encoding: utf-8 -*-
'''
file       : messages.py
Author     : zhizi
Date       : 2026-11-18 16:20:04
LastEditors: zhizi
LastEditTime: 2026-11-25 16:01:12
Description: QQ 空间原生说说响应与互动树的自有规范化适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from packages.adapters.qzone.payloads import normalize_media_url, sanitize_payload
from packages.domain.messages import (
    MessageNormalizationError,
    NormalizedComment,
    NormalizedMedia,
    NormalizedMessage,
)


class QZoneMessagesNormalizer:
    """将 QQ 原生字段规范化为事实对象，不解析第三方备份扩展字段。"""

    def normalize_items(self, values: Sequence[Any]) -> list[NormalizedMessage]:
        """把已解包的接口消息数组转换为规范化消息 DTO。"""

        messages: list[NormalizedMessage] = []
        for index, value in enumerate(values):
            if not isinstance(value, Mapping):
                raise MessageNormalizationError(f"第 {index} 条消息必须是对象")
            messages.append(self._normalize_message(value, index))
        return messages

    @staticmethod
    def sanitize_payload(value: Any) -> Any:
        """递归复制并脱敏接口原始 JSON，供在线采集保存页响应。"""

        return sanitize_payload(value)

    def _normalize_message(self, item: Mapping[str, Any], index: int) -> NormalizedMessage:
        """提取一条消息的正文、时间、位置、媒体和评论。"""

        remote_id = _first_text(item, "tid", "id", "message_id")
        if not remote_id:
            raise MessageNormalizationError(f"第 {index} 条消息缺少非空 tid")
        raw_payload = sanitize_payload(item)
        assert isinstance(raw_payload, dict)
        return NormalizedMessage(
            remote_id=remote_id,
            body=_first_body_text(item, "content") or "",
            raw_payload=raw_payload,
            author_uin=_first_uin(item),
            author_name=_first_author_name(item),
            published_at=_first_timestamp(item, "created_time", "create_time", "post_time"),
            repost_remote_id=_first_text(item, "rt_tid", "repost_tid"),
            device_name=_first_text(item, "device_name", "source_name", "source", "device"),
            location_name=_location_name(item.get("lbs")),
            longitude=_coordinate(item.get("lbs"), "pos_x"),
            latitude=_coordinate(item.get("lbs"), "pos_y"),
            media=tuple(
                self._normalize_media_collection(_first_sequence(item, "pic"), "image")
                + self._normalize_media_collection(_first_sequence(item, "video"), "video")
            ),
            comments=tuple(
                self._normalize_comments(
                    _first_sequence(item, "commentlist"),
                    parent_key=remote_id,
                )
            ),
        )

    def _normalize_comments(
        self, values: Sequence[Any], *, parent_key: str, is_reply: bool = False
    ) -> list[NormalizedComment]:
        """递归规范化评论和 list_3/replies 嵌套回复。"""

        normalized: list[NormalizedComment] = []
        for index, value in enumerate(values):
            if not isinstance(value, Mapping):
                raise MessageNormalizationError("评论或回复条目必须是对象")
            body = _first_body_text(value, "content", "body", "text") or ""
            author_uin = _first_uin(value)
            author_name = _first_author_name(value)
            published_at = _first_timestamp(
                value, "createTime", "postTime", "created_time", "create_time"
            )
            remote_id = _first_text(value, "tid", "id", "comment_id", "commentid")
            if not remote_id:
                remote_id = _fallback_comment_id(
                    parent_key, author_uin, author_name, published_at, body, index
                )
            elif is_reply:
                # 回复编号仅在父评论下唯一，加入父路径避免覆盖根评论或其它分支。
                identity = json.dumps([parent_key, remote_id], ensure_ascii=False)
                remote_id = "reply-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()
            replies = _first_sequence(value, "list_3", "replies", "replys")
            normalized.append(
                NormalizedComment(
                    remote_id=remote_id,
                    body=body,
                    author_uin=author_uin,
                    author_name=author_name,
                    published_at=published_at,
                    media=tuple(
                        self._normalize_media_collection(_first_sequence(value, "pic"), "image")
                    ),
                    replies=tuple(
                        self._normalize_comments(replies, parent_key=remote_id, is_reply=True)
                    ),
                )
            )
        return normalized

    def _normalize_media_collection(
        self, values: Sequence[Any], media_type: str
    ) -> list[NormalizedMedia]:
        """从媒体数组选择 URL 并移除常见鉴权签名参数。"""

        normalized: list[NormalizedMedia] = []
        for value in values:
            if not isinstance(value, Mapping):
                raise MessageNormalizationError("媒体条目必须是对象")
            safe_original_url = next(
                (
                    url
                    for key in (
                        ("video_url", "url3", "url", "url2", "url1")
                        if media_type == "video"
                        else ("hd_url", "b_url", "url", "url2", "url1")
                    )
                    if isinstance(value.get(key), str) and (url := normalize_media_url(value[key]))
                ),
                None,
            )
            if safe_original_url is None:
                raise MessageNormalizationError("媒体条目缺少有效 HTTP 地址")
            normalized.append(
                NormalizedMedia(
                    media_type=media_type,
                    original_url=safe_original_url,
                    normalized_url=safe_original_url,
                )
            )
        return normalized


def _first_text(value: Mapping[str, Any], *keys: str) -> str | None:
    """按优先级提取非空字符串或可读标量文本。"""

    for key in keys:
        candidate = value.get(key)
        if candidate is None or isinstance(candidate, (Mapping, list, tuple)):
            continue
        text = str(candidate).strip()
        if text:
            return text
    return None


def _first_body_text(value: Mapping[str, Any], *keys: str) -> str | None:
    """提取正文并保留其原始空格、换行和段落缩进。"""

    for key in keys:
        candidate = value.get(key)
        if candidate is None or isinstance(candidate, (Mapping, list, tuple)):
            continue
        text = str(candidate)
        if text.strip():
            return text
    return None


def _first_uin(value: Mapping[str, Any]) -> str | None:
    """从消息或评论常见字段中提取作者 UIN。"""

    direct = _first_text(value, "author_uin", "uin", "fuin", "opuin")
    if direct:
        return direct
    user = value.get("user")
    if isinstance(user, Mapping):
        return _first_text(user, "uin", "fuin", "id")
    return None


def _first_author_name(value: Mapping[str, Any]) -> str | None:
    """从直接字段或嵌套 user 对象中提取作者昵称。"""

    direct = _first_text(value, "author_name", "nick", "nickname", "name")
    if direct:
        return direct
    user = value.get("user")
    if isinstance(user, Mapping):
        return _first_text(user, "nickname", "nick", "name")
    return None


def _first_timestamp(value: Mapping[str, Any], *keys: str) -> int | None:
    """将 Unix 秒数字或数字字符串转换为整数时间。"""

    for key in keys:
        candidate = value.get(key)
        if isinstance(candidate, bool):
            continue
        if isinstance(candidate, (int, float)):
            if math.isfinite(candidate):
                return int(candidate)
        elif isinstance(candidate, str):
            try:
                return int(float(candidate.strip()))
            except (ValueError, OverflowError):
                continue
    return None


def _first_sequence(value: Mapping[str, Any], *keys: str) -> Sequence[Any]:
    """读取数组字段；缺失或 null 为空，非法类型报错以防止静默丢失数据。"""

    for key in keys:
        candidate = value.get(key)
        if isinstance(candidate, list):
            return candidate
        if candidate is not None:
            raise MessageNormalizationError(f"字段 {key} 必须是数组")
    return ()


def _location_name(value: Any) -> str | None:
    """从 lbs 对象中提取稳定的位置名称。"""

    if not isinstance(value, Mapping):
        return None
    return _first_text(value, "name", "address", "idname")


def _coordinate(value: Any, key: str) -> float | None:
    """读取并缩放 QQ 来源位置坐标，拒绝非有限数。"""

    if not isinstance(value, Mapping):
        return None
    candidate = value.get(key)
    try:
        coordinate = float(candidate)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(coordinate):
        return None
    if abs(coordinate) > 1_000_000:
        coordinate /= 1_000_000
    return coordinate


def _fallback_comment_id(
    parent_key: str,
    author_uin: str | None,
    author_name: str | None,
    published_at: int | None,
    body: str,
    index: int,
) -> str:
    """为没有来源 ID 的评论生成跨次导入稳定的摘要 ID。"""

    payload = "\x1f".join(
        [parent_key, author_uin or "", author_name or "", str(published_at or ""), body, str(index)]
    )
    return "generated-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:40]
