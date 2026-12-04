# -*- encoding: utf-8 -*-
'''
file       : media_service.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-09-15 01:15:00
Description: 媒体本地访问与显式下载应用服务

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Media
from packages.adapters.media.local_storage import LocalMediaStorage


class MediaNotFoundError(LookupError):
    """表示媒体不存在、未就绪或对应文件已缺失。"""


class MediaService:
    """校验媒体状态并协调本地文件适配器与 SQLite 元数据。"""

    def get_ready_file(self, session: Session, root: Path, public_id: str) -> tuple[Media, Path]:
        """返回已就绪且仍存在的媒体文件，否则抛出统一的未找到错误。"""

        media = session.scalar(select(Media).where(Media.public_id == public_id))
        if media is None or media.download_status != "ready" or not media.local_path:
            raise MediaNotFoundError(public_id)
        path = LocalMediaStorage(root).resolve_ready_path(media.local_path)
        if not path.is_file():
            raise MediaNotFoundError(public_id)
        return media, path

    def download(
        self,
        session: Session,
        root: Path,
        public_id: str,
        max_bytes: int,
    ) -> dict[str, Any]:
        """显式下载单个媒体并在文件落盘后更新数据库元数据。"""

        media = session.scalar(select(Media).where(Media.public_id == public_id))
        if media is None:
            raise MediaNotFoundError(public_id)
        storage = LocalMediaStorage(root)
        stored = storage.store_from_url(media.normalized_url, max_bytes)
        media.local_path = stored.relative_path
        media.download_status = "ready"
        media.mime_type = stored.mime_type
        media.size_bytes = stored.size_bytes
        media.sha256 = stored.sha256
        media.last_error = None
        media.updated_at = int(time.time())
        return {
            "id": media.public_id,
            "download_status": media.download_status,
            "local_url": f"/api/v1/media/{media.public_id}",
            "mime_type": media.mime_type,
            "size_bytes": media.size_bytes,
            "sha256": media.sha256,
        }
