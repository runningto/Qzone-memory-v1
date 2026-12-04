# -*- encoding: utf-8 -*-
'''
file       : media_source.py
Author     : zhizi
Date       : 2026-11-18 16:55:10
LastEditors: zhizi
LastEditTime: 2026-11-25 16:01:12
Description: 按稳定媒体身份刷新 QQ 签名下载地址的只读适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import time
from collections.abc import Mapping
from urllib.parse import unquote, urlsplit

from packages.adapters.media.local_storage import MediaDownloadError, trusted_media_url
from packages.adapters.qzone.payloads import declared_count, extract_comments, normalize_media_url


def resource_identity(url: str) -> tuple | str:
    """仅合并已确认 QQ 图片路由的编码与展示差异，其他地址仍严格匹配。"""
    normalized = normalize_media_url(url)
    parsed = urlsplit(normalized)
    host = parsed.hostname or ""
    if (host == "photo.store.qq.com" or host.endswith(".photo.store.qq.com")) and parsed.path in {
        "/psc",
        "/psb",
    }:
        first, _, rest = parsed.query.partition("&")
        opaque = unquote(first.removesuffix("="))
        if opaque.startswith("/") and not any(c in opaque for c in "&=#?\r\n"):
            other = tuple(
                sorted(
                    part
                    for part in rest.split("&")
                    if part and part.partition("=")[0] not in {"bo", "width", "height"}
                )
            )
            return parsed.netloc, parsed.path, opaque, other
    return normalized


def find_video_resource(value, identity: str) -> str | None:
    """在来源明确关联的同一视频条目内，以旧封面或播放地址定位真实视频。"""
    if isinstance(value, Mapping):
        videos = value.get("video")
        if isinstance(videos, list):
            for video in videos:
                if not isinstance(video, Mapping):
                    continue
                observed = [
                    video.get(key) for key in ("video_url", "url3", "url2", "url1", "pic_url")
                ]

                def matches(url):
                    """兼容封面尺寸变化，保持域名和资源路径一致，不按列表位置猜测。"""
                    if not isinstance(url, str):
                        return False
                    if resource_identity(url) == resource_identity(identity):
                        return True
                    a, b = urlsplit(normalize_media_url(url)), urlsplit(identity)
                    return (
                        a.hostname == b.hostname == "qqadapt.qpic.cn"
                        and a.path == b.path
                        and all(
                            part.partition("=")[0] in {"w5", "h5", ""}
                            for part in b.query.split("&")
                        )
                    )

                if any(matches(url) for url in observed):
                    for key in ("video_url", "url3"):
                        url = video.get(key)
                        if isinstance(url, str) and urlsplit(url).path.lower().endswith(
                            (".mp4", ".flv")
                        ):
                            return trusted_media_url(url)
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = find_video_resource(child, identity)
        if found:
            return found
    return None


def find_resource(value, identity: str) -> str | None:
    """递归匹配来源响应内的同一资源身份，签名地址仅在当前调用内存中返回。"""
    if (
        isinstance(value, str)
        and value.startswith(("https://", "http://", "//"))
        and resource_identity(value) == resource_identity(identity)
    ):
        return trusted_media_url("https:" + value if value.startswith("//") else value)
    if isinstance(value, Mapping):
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        return None
    for child in children:
        found = find_resource(child, identity)
        if found:
            return found
    return None


class QZoneMediaSource:
    """重新读取所属说说与有界评论分页，不猜测变化后的其他资源地址。"""

    def __init__(self, client):
        """注入受限速和登录态控制的自有 QQ 客户端。"""
        self.client = client
        self._detail_cache = {}

    def resolve(
        self,
        target_uin: str,
        post_id: str,
        identity: str,
        *,
        in_comment: bool,
        media_type: str = "image",
    ) -> str:
        """刷新说说或评论中的签名资源，找不到同一身份时报告来源不可用。"""
        key = (target_uin, post_id)
        cached = self._detail_cache.get(key)
        if cached is None or time.monotonic() - cached[0] >= 120:
            detail = self.client.get_download_detail(target_uin, post_id)
            # 缓存仅存活于本次 worker 执行，限制数量与签名地址寿命。
            if len(self._detail_cache) >= 32:
                self._detail_cache.clear()
            self._detail_cache[key] = (time.monotonic(), detail)
        else:
            detail = cached[1]
        finder = find_video_resource if media_type == "video" else find_resource
        found = finder(detail, identity)
        if found:
            return found
        if in_comment:
            offset = 0
            seen = set()
            for _ in range(1000):
                response = self.client.get_download_comments(target_uin, post_id, offset=offset)
                comments = extract_comments(response, offset=offset)
                if not comments:
                    break
                found = finder(comments, identity)
                if found:
                    return found
                # 相同页面不持续消耗账号请求额度，原始签名不参与持久记录。
                fingerprint = repr(comments)
                if fingerprint in seen:
                    break
                seen.add(fingerprint)
                offset += len(comments)
                data = response.get("data", response)
                if isinstance(data, Mapping):
                    total = declared_count(data, "total", "cmtnum", "commenttotal")
                    if total is not None and offset >= total:
                        break
        raise MediaDownloadError("无法刷新同一媒体来源", code="media_source_unavailable")
