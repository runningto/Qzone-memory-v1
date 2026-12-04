# -*- encoding: utf-8 -*-
'''
file       : client.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: QQ 空间 PC 说说列表 HTTP 客户端

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from packages.adapters.qzone.auth import QZoneCredentials
from packages.adapters.qzone.jsonp import unwrap_jsonp
from packages.adapters.qzone.payloads import sanitize_payload
from packages.domain.backups import ArchiveLoginRequired, ArchiveRateLimited
from packages.domain.collection import (
    CollectionPageResult,
    CollectionResponseError,
    CollectionTransportError,
)

MESSAGES_LIST_URL = (
    "https://user.qzone.qq.com/proxy/domain/taotao.qq.com/cgi-bin/emotion_cgi_msglist_v6"
)
MESSAGES_DETAIL_URL = (
    "https://user.qzone.qq.com/proxy/domain/taotao.qq.com/cgi-bin/emotion_cgi_msgdetail_v6"
)
MESSAGES_COMMENTS_URL = (
    "https://user.qzone.qq.com/proxy/domain/taotao.qzone.qq.com/cgi-bin/emotion_cgi_getcmtreply_v6"
)


class QZoneLoginError(CollectionResponseError, ArchiveLoginRequired):
    """兼容采集响应异常，同时向持久 worker 标明需要重新验证会话。"""


class QZoneTransportLoginError(CollectionTransportError, ArchiveLoginRequired):
    """兼容传输异常，同时区分不能自动重试的 HTTP 权限拒绝。"""


class HttpResponse(Protocol):
    """定义列表客户端所需的最小 HTTP 响应协议。"""

    status_code: int
    text: str


class HttpTransport(Protocol):
    """定义可替换的同步 HTTP 请求协议，便于模拟测试。"""

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any],
        headers: dict[str, str],
        timeout: float,
    ) -> HttpResponse:
        """发送 GET 请求并返回最小响应对象。"""

        ...


class HttpxTransport:
    """使用 httpx.Client 实现可复用连接的同步传输适配器。"""

    def __init__(self, client: httpx.Client | None = None) -> None:
        """注入测试客户端或创建默认客户端。"""

        self._client = client or httpx.Client(follow_redirects=False)

    def get(
        self,
        url: str,
        *,
        params: dict[str, Any],
        headers: dict[str, str],
        timeout: float,
    ) -> httpx.Response:
        """发送一次 GET 请求，异常统一转换为采集传输错误。"""

        try:
            return self._client.get(url, params=params, headers=headers, timeout=timeout)
        except httpx.HTTPError as exc:
            raise CollectionTransportError(f"QQ 请求失败: {type(exc).__name__}") from exc

    def close(self) -> None:
        """关闭底层 HTTP 连接池。"""

        self._client.close()


@dataclass(frozen=True, slots=True)
class QZoneListClient:
    """请求并校验 QQ 空间 PC 说说列表接口。"""

    credentials: QZoneCredentials
    transport: HttpTransport
    timeout: float = 20.0
    endpoint: str = MESSAGES_LIST_URL

    def list_messages(
        self, target_uin: str, *, offset: int, page_size: int
    ) -> CollectionPageResult:
        """请求指定 offset 页面，解包 JSONP 并返回原始对象和消息数组。"""

        if not target_uin.strip() or offset < 0 or page_size <= 0:
            raise ValueError("target_uin、offset 和 page_size 参数无效")
        params: dict[str, Any] = {
            "uin": target_uin,
            "ftype": 0,
            "sort": 0,
            "num": page_size,
            "pos": offset,
            "replynum": 100,
            "callback": "_preloadCallback",
            "code_version": 1,
            "format": "jsonp",
            "need_private_comment": 1,
            **self.credentials.query_params(),
        }
        try:
            response = self.transport.get(
                self.endpoint,
                params=params,
                headers=self.credentials.request_headers(),
                timeout=self.timeout,
            )
        except CollectionTransportError:
            raise
        except Exception as exc:
            raise CollectionTransportError(f"QQ 请求失败: {type(exc).__name__}") from exc
        if not 200 <= response.status_code < 300:
            if response.status_code in {401, 403}:
                raise QZoneTransportLoginError("QQ 拒绝会话或目标权限")
            if response.status_code == 429:
                raise ArchiveRateLimited("QQ 请求限流")
            raise CollectionTransportError(f"QQ 接口 HTTP 状态异常: {response.status_code}")
        payload = unwrap_jsonp(response.text, expected_callback="_preloadCallback")
        if not isinstance(payload, dict):
            raise CollectionResponseError("说说列表接口根节点必须是对象")
        code = payload.get("code", 0)
        if code not in (0, "0", None):
            if str(code) == "-3000":
                raise QZoneLoginError(
                    "QQ 说说接口拒绝请求（-3000）。本地会话存在不代表腾讯仍接受它；"
                    "请重新通过腾讯官方窗口登录后重试。若仍失败，请检查登录账号是否能访问目标空间。"
                )
            raise CollectionResponseError(f"QQ 说说接口业务错误: {code}")
        total = payload.get("total")
        if isinstance(total, bool):
            total = None
        elif total is not None:
            try:
                total = int(total)
            except (TypeError, ValueError) as exc:
                raise CollectionResponseError("说说总数不是整数") from exc
            if total < 0:
                raise CollectionResponseError("说说总数不能为负数")
        values = payload.get("msglist")
        if values is None and total is not None and offset >= total:
            values = []
        if not isinstance(values, list):
            raise CollectionResponseError("说说列表字段 msglist 必须是数组，缺失字段不能视为空空间")
        if any(not isinstance(value, dict) for value in values):
            raise CollectionResponseError("说说列表包含非对象条目")
        return CollectionPageResult(
            offset=offset,
            page_size=page_size,
            items=tuple(values),
            total=total,
            raw_payload=sanitize_payload(payload),
        )

    def get_message_detail(self, target_uin: str, remote_id: str) -> dict[str, Any]:
        """请求单条说说全文详情并返回脱敏 JSON 对象。"""

        owner_uin = self._require_owner_uin()
        return self._get_object(
            MESSAGES_DETAIL_URL,
            {
                "qzonetoken": self.credentials.qzonetoken or "",
                "g_tk": self.credentials.g_tk,
                "tid": remote_id,
                "uin": target_uin,
                "t1_source": 1,
                "not_trunc_con": 1,
                "hostuin": owner_uin,
                "code_version": 1,
                "format": "jsonp",
            },
        )

    def get_download_detail(self, target_uin: str, remote_id: str) -> dict[str, Any]:
        """仅在下载执行内存中返回原始详情，调用方不得持久化签名资源地址。"""
        return self._get_object(
            MESSAGES_DETAIL_URL,
            {
                "tid": remote_id,
                "uin": target_uin,
                "hostuin": self._require_owner_uin(),
                "not_trunc_con": 1,
                "format": "jsonp",
                **self.credentials.query_params(),
            },
            sanitize=False,
        )

    def get_download_comments(
        self, target_uin: str, remote_id: str, *, offset: int
    ) -> dict[str, Any]:
        """仅为评论媒体刷新提供原始响应，不落盘 Cookie 或签名 URL。"""
        return self._get_object(
            MESSAGES_COMMENTS_URL,
            {
                "need_private_comment": 1,
                "uin": self._require_owner_uin(),
                "hostUin": target_uin,
                "start": offset,
                "num": 100,
                "order": 0,
                "topicId": f"{target_uin}_{remote_id}",
                "format": "jsonp",
                **self.credentials.query_params(),
            },
            sanitize=False,
        )

    def get_message_comments(
        self, target_uin: str, remote_id: str, *, offset: int, page_size: int
    ) -> dict[str, Any]:
        """请求单条说说评论页并返回脱敏 JSON 对象。"""

        if offset < 0 or page_size <= 0:
            raise ValueError("offset 和 page_size 参数无效")
        owner_uin = self._require_owner_uin()
        return self._get_object(
            MESSAGES_COMMENTS_URL,
            {
                "need_private_comment": 1,
                "uin": owner_uin,
                "hostUin": target_uin,
                "start": offset,
                "num": page_size,
                "order": 0,
                "topicId": f"{target_uin}_{remote_id}",
                "format": "jsonp",
                "inCharset": "utf-8",
                "outCharset": "utf-8",
                "ref": "qzone",
                "g_tk": self.credentials.g_tk,
                "qzonetoken": self.credentials.qzonetoken or "",
            },
        )

    def _get_object(
        self, endpoint: str, params: dict[str, Any], *, sanitize: bool = True
    ) -> dict[str, Any]:
        """发送通用 JSONP GET 并校验对象根节点。"""

        try:
            response = self.transport.get(
                endpoint,
                params=params,
                headers=self.credentials.request_headers(),
                timeout=self.timeout,
            )
        except CollectionTransportError:
            raise
        except Exception as exc:
            raise CollectionTransportError(f"QQ 请求失败: {type(exc).__name__}") from exc
        if not 200 <= response.status_code < 300:
            if response.status_code in {401, 403}:
                raise QZoneTransportLoginError("QQ 拒绝会话或目标权限")
            if response.status_code == 429:
                raise ArchiveRateLimited("QQ 请求限流")
            raise CollectionTransportError(f"QQ 接口 HTTP 状态异常: {response.status_code}")
        payload = unwrap_jsonp(response.text)
        if not isinstance(payload, dict):
            raise CollectionResponseError("QQ 详情/评论接口根节点必须是对象")
        code = payload.get("code", 0)
        if code not in (0, "0", None):
            if str(code) == "-3000":
                raise QZoneLoginError("QQ 拒绝会话或目标权限，请重新登录")
            raise CollectionResponseError(f"QQ 详情/评论接口业务错误: {code}")
        if not sanitize:
            return payload
        sanitized = sanitize_payload(payload)
        assert isinstance(sanitized, dict)
        return sanitized

    def _require_owner_uin(self) -> str:
        """获取详情类接口必需的登录账号 UIN。"""

        owner_uin = self.credentials.owner_uin
        if not owner_uin:
            raise ValueError("Cookie 中缺少登录账号 uin")
        return owner_uin
