# -*- encoding: utf-8 -*-
'''
file       : payloads.py
Author     : zhizi
Date       : 2026-11-18 16:20:04
LastEditors: zhizi
LastEditTime: 2026-11-25 16:01:12
Description: QQ 来源响应脱敏与媒体 URL 安全规范化

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Mapping
from typing import Any
from urllib.parse import unquote_plus, urlsplit, urlunsplit

from packages.domain.collection import CollectionError

_CREDENTIAL_KEYS = frozenset(
    {
        "cookie",
        "cookies",
        "p_skey",
        "skey",
        "qzonetoken",
        "gtk",
        "g_tk",
        "token",
        "access_token",
        "authkey",
        "rkey",
        "vkey",
        "refresh_token",
        "authorization",
        "auth",
        "api_key",
        "apikey",
        "password",
        "passwd",
        "secret",
    }
)
_SIGNATURE_QUERY_KEYS = frozenset(
    {
        "token",
        "p_skey",
        "skey",
        "qzonetoken",
        "gtk",
        "g_tk",
        "sig",
        "signature",
        "sign",
        "expires",
        "authkey",
        "rkey",
        "vkey",
        "key",
        "x-oss-signature",
        "x-oss-security-token",
    }
)


def normalize_media_url(url: str) -> str:
    """移除账号凭据与签名，保留非敏感查询片段的原始编码；无效地址返回空串。"""

    value = url.strip()
    if value.startswith("//"):
        value = "https:" + value
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or any(character.isspace() for character in value)
        ):
            return ""
        # 访问 port 属性才会验证非法端口，避免错误地址流入下载队列。
        _ = parsed.port
    except ValueError:
        return ""
    query = "&".join(
        fragment
        for fragment in parsed.query.split("&")
        if unquote_plus(fragment.partition("=")[0]).lower()
        not in _SIGNATURE_QUERY_KEYS | _CREDENTIAL_KEYS
    )
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path, query, ""))


def sanitize_payload(value: Any) -> Any:
    """递归复制 JSON 值并移除凭据键与 URL 签名，不修改调用方的响应对象。"""

    if isinstance(value, Mapping):
        return {
            str(key): sanitize_payload(child)
            for key, child in value.items()
            if str(key).lower() not in _CREDENTIAL_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_payload(child) for child in value]
    if isinstance(value, str) and value.strip().lower().startswith(("http://", "https://", "//")):
        return normalize_media_url(value)
    return value


def declared_count(item: Mapping[str, Any], *keys: str) -> int | None:
    """读取来源中的非负计数，缺失或非法值保留未知。"""
    for key in keys:
        value = item.get(key)
        if isinstance(value, bool) or value is None:
            continue
        if isinstance(value, int) and value >= 0:
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
    return None


def extract_comments(payload: Mapping[str, Any], *, offset: int = 0) -> list[dict[str, Any]]:
    """统一解析原生评论分页，仅在明确到达末尾时接受空字段。"""
    comments = payload.get("commentlist")
    if comments is None:
        data = payload.get("data")
        if isinstance(data, Mapping):
            comments = data.get("comments")
    if comments is None:
        data = payload.get("data")
        counts = data if isinstance(data, Mapping) else payload
        for key in ("total", "cmtnum", "commenttotal"):
            value = counts.get(key)
            if isinstance(value, bool) or value is None:
                continue
            try:
                count = int(value)
            except (TypeError, ValueError):
                continue
            if count >= 0 and offset >= count:
                return []
            break
    if not isinstance(comments, list) or any(not isinstance(comment, dict) for comment in comments):
        raise CollectionError("评论接口未返回合法评论数组")
    return comments
