# -*- encoding: utf-8 -*-
'''
file       : ai.py
Author     : zhizi
Date       : 2026-11-09 15:07:28
LastEditors: zhizi
LastEditTime: 2026-11-13 17:16:26
Description: 独立聊天提供者请求与响应协议

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import dataclass
from typing import Protocol

CHAT_MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class ChatRequest:
    """向模型提供受限系统指令与 JSON 证据，不传递 SDK 对象。"""

    system: str
    evidence_json: str
    max_tokens: int = 1200


@dataclass(frozen=True)
class ChatResult:
    """承载原始 JSON 内容与非敏感 token 使用情况。"""

    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


class ChatProvider(Protocol):
    """隔离聊天模型 SDK 和上游兼容接口。"""

    def generate(self, request: ChatRequest) -> ChatResult:
        """生成受限 JSON；故障统一抛出 ProviderUnavailable。"""
        ...
