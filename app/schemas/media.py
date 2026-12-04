# -*- encoding: utf-8 -*-
'''
file       : media.py
Author     : zhizi
Date       : 2026-09-15 01:15:00
LastEditors: zhizi
LastEditTime: 2026-09-15 01:15:00
Description: 媒体下载接口数据结构

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from pydantic import BaseModel


class MediaDownloadResponse(BaseModel):
    """描述显式媒体下载完成后的本地状态。"""

    id: str
    download_status: str
    local_url: str | None = None
    mime_type: str | None = None
    size_bytes: int | None = None
    sha256: str | None = None
