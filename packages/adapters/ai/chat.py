# -*- encoding: utf-8 -*-
'''
file       : chat.py
Author     : zhizi
Date       : 2026-11-09 15:07:28
LastEditors: zhizi
LastEditTime: 2026-11-13 17:16:26
Description: LiteLLM Chat 兼容端点适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import logging
import time

import httpx

from packages.adapters.ai.sdk import load_litellm
from packages.domain.ai import CHAT_MAX_ATTEMPTS, ChatRequest, ChatResult
from packages.domain.memory import ProviderUnavailable

logger = logging.getLogger(__name__)


class LiteLLMChatProvider:
    """请求远程模型返回结构化回答，错误正文不会进入应用层。"""

    def __init__(self, model: str, base_url: str, api_key: str | None, timeout: float) -> None:
        """绑定与 Embedding 独立的模型、端点、密钥和超时。"""
        self.model, self.base_url, self._api_key, self.timeout = model, base_url, api_key, timeout

    @staticmethod
    def _failure(exc: Exception) -> tuple[str, bool]:
        """将 SDK 或传输异常分类为固定错误码，绝不读取可能携带隐私的异常正文。"""
        status = getattr(exc, "status_code", None)
        if status is None:
            status = getattr(getattr(exc, "response", None), "status_code", None)
        name = type(exc).__name__
        if status in {401, 403}:
            return "chat_authentication_failed", False
        if status == 429 or name == "RateLimitError":
            return "chat_rate_limited", True
        if isinstance(exc, (httpx.TimeoutException, TimeoutError)) or name == "Timeout":
            return "chat_timeout", True
        if isinstance(exc, httpx.TransportError) or name == "APIConnectionError":
            return "chat_connection_failed", True
        if type(status) is int and 500 <= status <= 599:
            return "chat_unavailable", True
        if type(status) is int and 400 <= status <= 499:
            return "chat_invalid_request", False
        return "chat_unavailable", False

    def generate(self, request: ChatRequest) -> ChatResult:
        """仅为瞬时故障有限重试，成功返回结构化内容，失败保留固定诊断分类。"""
        if not self._api_key:
            raise ProviderUnavailable("chat_not_configured")
        for attempt in range(1, CHAT_MAX_ATTEMPTS + 1):
            try:
                litellm = load_litellm()
                response = litellm.completion(
                    model=f"openai/{self.model}",
                    api_base=self.base_url,
                    api_key=self._api_key,
                    timeout=self.timeout,
                    num_retries=0,
                    messages=[
                        {"role": "system", "content": request.system},
                        {"role": "user", "content": request.evidence_json},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.1,
                    max_tokens=request.max_tokens,
                )
                usage = getattr(response, "usage", None)
                return ChatResult(
                    response.choices[0].message.content or "",
                    getattr(usage, "prompt_tokens", 0) or 0,
                    getattr(usage, "completion_tokens", 0) or 0,
                )
            except Exception as exc:  # noqa: BLE001 -- SDK 异常只能转换为固定分类。
                code, transient = self._failure(exc)
                logger.warning(
                    "chat_request_failed code=%s attempt=%d/%d", code, attempt, CHAT_MAX_ATTEMPTS
                )
                if not transient or attempt == CHAT_MAX_ATTEMPTS:
                    raise ProviderUnavailable(code) from None
                time.sleep(0.5 * 2 ** (attempt - 1))
        raise ProviderUnavailable("chat_unavailable")
