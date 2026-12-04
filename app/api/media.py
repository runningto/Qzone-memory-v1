# -*- encoding: utf-8 -*-
'''
file       : media.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-09-15 01:15:00
Description: 本地媒体访问与显式下载 API 路由

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import FileResponse

from app.api.dependencies import DatabaseSession
from app.schemas.media import MediaDownloadResponse
from app.services.media_service import MediaNotFoundError, MediaService
from packages.adapters.media.local_storage import MediaDownloadError

router = APIRouter(prefix="/media", tags=["media"])
_service = MediaService()


@router.get("/{public_id}")
def get_media(
    public_id: str,
    request: Request,
    session: DatabaseSession,
) -> FileResponse:
    """返回数据库标记 ready 且位于媒体根目录内的本地文件。"""

    try:
        media, path = _service.get_ready_file(
            session, request.app.state.settings.data_dir / "media", public_id
        )
    except (MediaNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="媒体文件不存在") from exc
    return FileResponse(path, media_type=media.mime_type, filename=path.name)


@router.post("/{public_id}/download", response_model=MediaDownloadResponse)
def download_media(
    public_id: str,
    request: Request,
    session: DatabaseSession,
) -> MediaDownloadResponse:
    """显式下载一个媒体并返回新的本地状态。"""

    try:
        result = _service.download(
            session,
            request.app.state.settings.data_dir / "media",
            public_id,
            request.app.state.settings.media_download_max_bytes,
        )
    except MediaNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="媒体不存在") from exc
    except MediaDownloadError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    return MediaDownloadResponse(**result)
