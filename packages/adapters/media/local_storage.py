# -*- encoding: utf-8 -*-
'''
file       : local_storage.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-11-25 16:01:12
Description: 本地媒体安全存储与显式下载适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import hashlib
import mimetypes
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Protocol
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx


class MediaDownloadError(RuntimeError):
    """表示媒体下载失败且不应污染已有媒体元数据。"""

    def __init__(self, message: str, *, code: str = "media_download_failed"):
        """携带固定分类码供任务汇总，禁止将来源 URL 或凭据作为分类。"""
        super().__init__(message)
        self.code = code


class MediaDownloader(Protocol):
    """定义可替换的流式媒体下载协议。"""

    def download(self, url: str, destination: Path, max_bytes: int) -> tuple[str, int, str]:
        """将远程媒体写入临时目标并返回 MIME、大小和 SHA-256。"""


class HttpxMediaDownloader:
    """使用 httpx 流式下载媒体，限制响应大小并拒绝非媒体类型。"""

    def __init__(
        self,
        *,
        credentials=None,
        checkpoint: Callable[[], None] | None = None,
        before_request: Callable[[], None] | None = None,
        client=None,
    ):
        """授权模式限制 QQ 来源并按块检查控制状态，测试可注入 HTTP 客户端。"""
        self.credentials = credentials
        self.checkpoint = checkpoint or (lambda: None)
        self.before_request = before_request or (lambda: None)
        self.client = client

    def download(self, url: str, destination: Path, max_bytes: int) -> tuple[str, int, str]:
        """逐跳验证媒体响应，流式写盘并核对长度、非空内容和常见文件特征。"""
        owned_client = self.client is None
        client = self.client or httpx.Client(follow_redirects=False, timeout=30.0)
        initial_host = urlsplit(url).hostname
        completed = False
        try:
            current = self._request_url(url)
            for _ in range(6):
                self.checkpoint()
                headers = {"Accept": "image/*,video/*,audio/*"}
                if self.credentials is not None:
                    current = trusted_media_url(current)
                    headers["Referer"] = "https://user.qzone.qq.com/"
                    if urlsplit(current).hostname == initial_host:
                        headers["Cookie"] = self.credentials.cookie_header
                self.before_request()
                with client.stream(
                    "GET", current, headers=headers, follow_redirects=False
                ) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            raise MediaDownloadError("媒体重定向缺少地址")
                        current = str(response.url.join(location))
                        continue
                    if response.status_code < 200 or response.status_code >= 300:
                        raise MediaDownloadError(
                            f"媒体响应状态异常: {response.status_code}",
                            code=f"media_http_{response.status_code}",
                        )
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
                    if not content_type.startswith(("image/", "video/", "audio/")):
                        raise MediaDownloadError(
                            "媒体响应 Content-Type 不受支持", code="media_content_type_invalid"
                        )
                    length = response.headers.get("content-length")
                    expected = int(length) if length else None
                    if expected is not None and expected > max_bytes:
                        raise MediaDownloadError("媒体文件超过大小限制", code="media_size_exceeded")
                    digest = hashlib.sha256()
                    size = 0
                    with destination.open("wb") as output:
                        for chunk in response.iter_bytes(64 * 1024):
                            self.checkpoint()
                            size += len(chunk)
                            if size > max_bytes:
                                raise MediaDownloadError(
                                    "媒体文件超过大小限制", code="media_size_exceeded"
                                )
                            digest.update(chunk)
                            output.write(chunk)
                    if not size or (expected is not None and size != expected):
                        raise MediaDownloadError(
                            "媒体为空或长度不完整", code="media_length_invalid"
                        )
                    with destination.open("rb") as content:
                        prefix = content.read(64)
                    if not is_media_signature(prefix):
                        raise MediaDownloadError(
                            "响应不含可识别的媒体文件特征", code="media_signature_invalid"
                        )
                    self.checkpoint()
                    completed = True
                    return content_type, size, digest.hexdigest()
            raise MediaDownloadError("媒体重定向次数过多")
        except MediaDownloadError:
            destination.unlink(missing_ok=True)
            raise
        except (httpx.HTTPError, OSError, ValueError):
            destination.unlink(missing_ok=True)
            raise MediaDownloadError("媒体下载失败", code="media_network_failed") from None
        finally:
            # 控制中断也清除半文件，且保留原始异常供任务层分类。
            if not completed:
                destination.unlink(missing_ok=True)
            if owned_client:
                client.close()

    @staticmethod
    def _request_url(url: str) -> str:
        """还原 QQ 图片旧归档中被当作查询参数编码的资源路径，不改动去重 URL。"""

        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        if (
            host != "photo.store.qq.com" and not host.endswith(".photo.store.qq.com")
        ) or parsed.path not in {"/psb", "/psc"}:
            return url
        first, separator, rest = parsed.query.partition("&")
        key, equals, value = first.partition("=")
        if not equals or value or not key.lower().startswith("%2f"):
            return url
        resource_path = unquote(key)
        if any(character in resource_path for character in "&=#?\r\n"):
            return url
        # QQ 把 ? 后的第一段作为不透明路径；普通参数重编码会改变其服务端路由。
        return urlunsplit(parsed._replace(query=resource_path + separator + rest))


@dataclass(frozen=True, slots=True)
class StoredMedia:
    """描述一份已经原子落盘的媒体文件。"""

    relative_path: str
    mime_type: str
    size_bytes: int
    sha256: str


class LocalMediaStorage:
    """按 SHA-256 分层保存媒体，并确保所有路径位于根目录内。"""

    def __init__(
        self,
        root: Path,
        downloader: MediaDownloader | None = None,
        *,
        checkpoint: Callable[[], None] | None = None,
    ) -> None:
        """创建媒体目录和临时目录，注入可替换下载器。"""

        self._checkpoint = checkpoint or (lambda: None)
        self._root = root.resolve()
        self._tmp = self._root / ".tmp"
        self._root.mkdir(parents=True, exist_ok=True)
        self._tmp.mkdir(parents=True, exist_ok=True)
        self._downloader = downloader or HttpxMediaDownloader()

    def resolve_ready_path(self, relative_path: str) -> Path:
        """解析数据库中的相对路径并拒绝越界路径。"""

        candidate = (self._root / PurePosixPath(relative_path)).resolve()
        if self._root not in candidate.parents:
            raise ValueError("媒体路径越界")
        return candidate

    def store_from_url(self, url: str, max_bytes: int) -> StoredMedia:
        """下载媒体到临时文件，按摘要原子移动后返回相对路径。"""

        try:
            parsed = httpx.URL(url)
        except httpx.InvalidURL as exc:
            raise MediaDownloadError("媒体 URL 格式无效") from exc
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.host
            or any(character in parsed.host for character in "%[] ")
        ):
            raise MediaDownloadError("媒体 URL 必须是 http 或 https")
        fd, temp_name = tempfile.mkstemp(prefix="download-", dir=self._tmp)
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            mime_type, size_bytes, sha256 = self._downloader.download(url, temp_path, max_bytes)
            relative = (
                Path("sha256") / sha256[:2] / sha256[2:4] / f"{sha256}{self._extension(mime_type)}"
            )
            destination = self._root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            self._checkpoint()
            os.replace(temp_path, destination)
            return StoredMedia(relative.as_posix(), mime_type, size_bytes, sha256)
        finally:
            temp_path.unlink(missing_ok=True)

    @staticmethod
    def _extension(mime_type: str) -> str:
        """根据 MIME 类型选择有限的展示后缀。"""

        return mimetypes.guess_extension(mime_type) or ".bin"


def trusted_media_url(url: str) -> str:
    """限制授权下载至 QQ 控制的媒体域，禁止用户凭据、非标准端口或外域跳转。"""
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        allowed = any(
            host == domain or host.endswith("." + domain)
            for domain in ("qq.com", "qpic.cn", "qlogo.cn", "gtimg.cn", "gtimg.com")
        )
        if (
            not allowed
            or parsed.scheme not in {"http", "https"}
            or parsed.username
            or parsed.password
            or parsed.port not in {None, 80, 443}
        ):
            raise ValueError
        return urlunsplit(parsed._replace(scheme="https"))
    except ValueError:
        raise MediaDownloadError("媒体来源不是受支持的 QQ 资源域") from None


def is_media_signature(prefix: bytes) -> bool:
    """识别常见图片、视频与音频容器，拒绝伪装成媒体的 HTML/JSON 错误页。"""
    return (
        prefix.startswith(
            (
                b"\xff\xd8\xff",
                b"\x89PNG\r\n\x1a\n",
                b"GIF87a",
                b"GIF89a",
                b"BM",
                b"OggS",
                b"ID3",
                b"#!AMR",
                b"\x1aE\xdf\xa3",
            )
        )
        or (prefix.startswith(b"RIFF") and prefix[8:12] in {b"WEBP", b"WAVE", b"AVI "})
        or prefix[4:8] == b"ftyp"
        or (len(prefix) > 1 and prefix[0] == 255 and prefix[1] & 0xE0 == 0xE0)
    )
