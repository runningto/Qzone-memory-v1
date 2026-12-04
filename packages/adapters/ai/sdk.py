# -*- encoding: utf-8 -*-
'''
file       : sdk.py
Author     : zhizi
Date       : 2026-11-09 15:22:53
LastEditors: zhizi
LastEditTime: 2026-11-09 15:22:53
Description: 关闭 LiteLLM 隐式读取环境文件的共享 SDK 入口

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import os
from functools import lru_cache


@lru_cache(maxsize=1)
def load_litellm():
    """密钥只由 Settings 显式传递，禁止 SDK 在导入时再次读取 .env。"""
    os.environ["LITELLM_MODE"] = "PRODUCTION"
    import litellm

    litellm.suppress_debug_info = True
    return litellm
