# -*- encoding: utf-8 -*-
'''
file       : memory_runtime.py
Author     : zhizi
Date       : 2026-11-09 14:56:57
LastEditors: zhizi
LastEditTime: 2026-11-09 15:07:28
Description: 组装模型与向量适配器的统一运行时

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from app.core.config import Settings
from packages.adapters.ai.chat import LiteLLMChatProvider
from packages.adapters.ai.embedding import LiteLLMEmbeddingProvider
from packages.adapters.vector.milvus import MilvusVectorStore


class MemoryRuntime:
    """供 API 与 worker 复用配置组装，依赖允许测试替换。"""

    def __init__(self, settings: Settings) -> None:
        """延迟连接外部系统，未配置模型不影响事实 API。"""
        self.chat = LiteLLMChatProvider(
            settings.chat_model, settings.chat_base_url, settings.chat_key(), settings.chat_timeout
        )
        self.embedding = LiteLLMEmbeddingProvider(
            settings.embedding_model,
            settings.embedding_base_url,
            settings.embedding_key(),
            settings.embedding_dimension,
            settings.provider_timeout,
        )
        self.vector = MilvusVectorStore(
            settings.milvus_uri,
            settings.milvus_token.get_secret_value() if settings.milvus_token else None,
            settings.vector_collection,
            settings.embedding_dimension,
            settings.vector_timeout,
        )

    def close(self) -> None:
        """释放已建立的向量连接。"""
        self.vector.close()
