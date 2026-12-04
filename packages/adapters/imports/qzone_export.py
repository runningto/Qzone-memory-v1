# -*- encoding: utf-8 -*-
'''
file       : qzone_export.py
Author     : zhizi
Date       : 2026-09-14 22:23:35
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: QZoneExport Messages JSON 备份解析与脱敏规范化适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from packages.adapters.qzone.messages import QZoneMessagesNormalizer
from packages.adapters.qzone.payloads import normalize_media_url, sanitize_payload
from packages.domain.imports import BackupImportError
from packages.domain.messages import MessageNormalizationError, NormalizedMessage

__all__ = ["QZoneExportMessagesParser", "normalize_media_url"]


class QZoneExportMessagesParser:
    """解析旧版 QZoneExport Messages JSON 备份并输出规范化对象。"""

    def __init__(self, *, max_bytes: int = 256 * 1024 * 1024) -> None:
        """设置单文件大小上限，避免误读超大或非备份文件。"""

        if max_bytes <= 0:
            raise ValueError("max_bytes 必须大于 0")
        self._max_bytes = max_bytes
        self._normalizer = QZoneMessagesNormalizer()

    def parse_file(self, path: Path) -> list[NormalizedMessage]:
        """读取普通 JSON 文件并执行消息数组解析。"""

        return self.parse_bytes(self.read_file_bytes(path))

    def read_file_bytes(self, path: Path) -> bytes:
        """校验普通文件和大小上限后读取字节，供摘要与解析复用。"""

        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError as exc:
            raise BackupImportError(f"备份文件不存在: {path}") from exc
        if not resolved.is_file():
            raise BackupImportError(f"备份路径不是普通文件: {path}")
        if resolved.stat().st_size > self._max_bytes:
            raise BackupImportError(f"备份文件超过大小限制: {self._max_bytes} bytes")
        try:
            payload = resolved.read_bytes()
        except OSError as exc:
            raise BackupImportError(f"无法读取备份文件: {path}") from exc
        if len(payload) > self._max_bytes:
            raise BackupImportError(f"备份文件超过大小限制: {self._max_bytes} bytes")
        return payload

    def parse_bytes(self, payload: bytes) -> list[NormalizedMessage]:
        """校验文件大小和 UTF-8 编码后解析消息数组。"""

        if len(payload) > self._max_bytes:
            raise BackupImportError(f"备份文件超过大小限制: {self._max_bytes} bytes")
        try:
            text = payload.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise BackupImportError("备份文件必须使用 UTF-8 编码") from exc
        return self.parse_text(text)

    def parse_text(self, payload: str) -> list[NormalizedMessage]:
        """解析 JSON 文本，拒绝非数组根节点和缺少稳定 ID 的条目。"""

        try:
            root = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise BackupImportError(f"备份 JSON 无法解析: {exc.msg}") from exc
        if not isinstance(root, list):
            raise BackupImportError("Messages JSON 根节点必须是数组")
        return self.normalize_items(root)

    def normalize_items(self, values: Sequence[Any]) -> list[NormalizedMessage]:
        """转换旧备份扩展字段，复用自有规范化并保留原始备份结构。"""

        prepared = [_legacy_item(value) for value in values]
        try:
            messages = self._normalizer.normalize_items(prepared)
        except MessageNormalizationError as exc:
            raise BackupImportError(str(exc)) from exc
        return [
            replace(message, raw_payload=sanitize_payload(value))
            for message, value in zip(messages, values, strict=True)
        ]

    @staticmethod
    def sanitize_payload(value: Any) -> Any:
        """保留旧调用入口，脱敏实现统一归自有 QQ 适配器维护。"""

        return sanitize_payload(value)


def _legacy_item(value: Any) -> Any:
    """把第三方备份 custom 字段映射为原生字段，不修改输入对象。"""

    if not isinstance(value, Mapping):
        return value
    item = dict(value)
    body = item.get("custom_content")
    if body is not None and not isinstance(body, (Mapping, list, tuple)) and str(body).strip():
        item["content"] = body
    for extended, native in (
        ("custom_images", "pic"),
        ("custom_videos", "video"),
        ("custom_comments", "commentlist"),
    ):
        if isinstance(item.get(extended), list):
            item[native] = item[extended]
    for key in ("pic", "video"):
        if isinstance(item.get(key), list):
            item[key] = [
                result for media in item[key] if (result := _legacy_media(media)) is not None
            ]
    for key in ("commentlist", "list_3", "replies", "replys"):
        if isinstance(item.get(key), list):
            item[key] = [
                _legacy_item(comment) for comment in item[key] if isinstance(comment, Mapping)
            ]
    return item


def _legacy_media(value: Any) -> Any:
    """保持旧备份媒体 URL 字段优先级，兼容其 custom_url 扩展。"""

    if not isinstance(value, Mapping):
        return None
    for key in ("url", "hd_url", "b_url", "video_url", "custom_url", "url2", "url1"):
        candidate = value.get(key)
        if isinstance(candidate, str) and candidate.strip():
            return {"url": candidate} if normalize_media_url(candidate) else None
    return None
