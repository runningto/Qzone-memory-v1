# -*- encoding: utf-8 -*-
'''
file       : health.py
Author     : zhizi
Date       : 2026-09-01 17:20:00
LastEditors: zhizi
LastEditTime: 2026-09-01 17:20:00
Description: 健康检查接口响应模型

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from typing import Literal

from pydantic import BaseModel


class ComponentHealth(BaseModel):
    """描述单个基础组件的健康状态。"""

    status: Literal["ok", "error"]


class HealthResponse(BaseModel):
    """定义应用健康检查的稳定响应结构。"""

    status: Literal["ok", "error"]
    application: str
    version: str
    database: ComponentHealth
