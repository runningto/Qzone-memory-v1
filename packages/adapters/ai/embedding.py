# -*- encoding: utf-8 -*-
'''
file       : embedding.py
Author     : zhizi
Date       : 2026-11-09 14:54:42
LastEditors: zhizi
LastEditTime: 2026-11-09 14:54:42
Description: LiteLLM Embedding 兼容端点适配器与输出校验

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import math

from packages.adapters.ai.sdk import load_litellm
from packages.domain.memory import ProviderUnavailable


class LiteLLMEmbeddingProvider:
    """通过 LiteLLM 访问 OpenAI 兼容 Embedding，隐藏所有上游错误正文。"""

    def __init__(
        self, model: str, base_url: str, api_key: str | None, dimension: int, timeout: float
    ) -> None:
        """绑定独立的模型、端点、密钥及维度，不在实例表示中暴露密钥。"""
        self.model, self.base_url, self._api_key = model, base_url, api_key
        self.dimension, self.timeout = dimension, timeout

    def embed(self, texts: list[str]) -> list[list[float]]:
        """分批由调用方控制；拒绝数量、维度、非有限或零向量。"""
        if not self._api_key:
            raise ProviderUnavailable("embedding_not_configured")
        if not texts:
            return []
        try:
            litellm = load_litellm()

            response = litellm.embedding(
                model=f"openai/{self.model}",
                api_base=self.base_url,
                api_key=self._api_key,
                input=texts,
                extra_body={"dimensions": self.dimension},
                timeout=self.timeout,
                num_retries=0,
            )
            data = sorted(response.data, key=lambda item: item["index"])
            vectors = [item["embedding"] for item in data]
            if len(vectors) != len(texts) or any(
                len(vector) != self.dimension
                or not all(math.isfinite(x) for x in vector)
                or not any(vector)
                for vector in vectors
            ):
                raise ValueError("invalid_embedding")
            return vectors
        except Exception:  # noqa: BLE001 -- 外部 SDK 边界禁止透传含密钥的异常。
            raise ProviderUnavailable("embedding_unavailable") from None
