# -*- encoding: utf-8 -*-
'''
file       : config.py
Author     : zhizi
Date       : 2026-09-01 17:20:00
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 应用运行配置及环境变量读取

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import hashlib
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """定义应用配置并以 SecretStr 隐藏敏感密钥。"""

    app_name: str = "Qzone Memory"
    app_version: str = "0.1.0"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    api_prefix: str = "/api/v1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    web_port: int = Field(default=5173, ge=1, le=65535)
    data_dir: Path = Path("data")
    database_name: str = "qzone-memory.sqlite3"
    sqlite_busy_timeout_ms: int = Field(default=5000, ge=0)
    media_download_max_bytes: int = Field(default=100 * 1024 * 1024, gt=0)

    milvus_uri: str = "http://127.0.0.1:19530"
    milvus_token: SecretStr | None = None
    milvus_collection: str = Field(default="qzone_memory", pattern=r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
    vector_timeout: float = Field(default=10, gt=0, le=120)
    chat_model: str = "qwen-plus"
    chat_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    chat_api_key: SecretStr | None = None
    chat_timeout: float = Field(default=60, gt=0, le=300)
    chat_context_chars: int = Field(default=12000, ge=1600, le=32000)
    embedding_model: str = "text-embedding-v4"
    embedding_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    embedding_api_key: SecretStr | None = None
    qwen_api_key: SecretStr | None = Field(
        default=None, validation_alias="QWEN_API_KEY", repr=False
    )
    embedding_dimension: int = Field(default=1024, ge=1, le=32768)
    embedding_batch_size: int = Field(default=8, ge=1, le=10)
    provider_timeout: float = Field(default=60, gt=0, le=300)
    worker_lease_seconds: int = Field(default=180, ge=15)
    worker_max_attempts: int = Field(default=5, ge=1, le=20)
    archive_request_interval_seconds: int = Field(default=2, ge=0, le=60)
    archive_lease_seconds: int = Field(default=120, ge=15)
    archive_max_attempts: int = Field(default=3, ge=1, le=10)

    model_config = SettingsConfigDict(
        env_prefix="QZONE_MEMORY_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator("api_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        """校验并规范化 API 前缀，避免路由注册产生重复斜杠。"""

        normalized = value.strip()
        if not normalized.startswith("/"):
            raise ValueError("API 前缀必须以 / 开头")
        return normalized.rstrip("/") or "/"

    @field_validator("database_name")
    @classmethod
    def validate_database_name(cls, value: str) -> str:
        """限制数据库名称为单个文件名，防止绕过统一数据目录。"""

        normalized = value.strip()
        if not normalized or Path(normalized).name != normalized:
            raise ValueError("数据库名称必须是不含路径的文件名")
        return normalized

    @property
    def embedding_signature(self) -> str:
        """根据模型、端点、维度生成可审计且不含密钥的索引签名。"""
        return hashlib.sha256(
            f"{self.embedding_base_url}|{self.embedding_model}|{self.embedding_dimension}".encode()
        ).hexdigest()

    @property
    def vector_collection(self) -> str:
        """隔离模型版本，避免不同向量空间互相检索。"""
        return f"{self.milvus_collection}_{self.embedding_signature[:16]}"

    def embedding_key(self) -> str | None:
        """优先读取分离配置，再兼容用户既有 .env 中的 QWEN_API_KEY。"""
        if self.embedding_api_key:
            return self.embedding_api_key.get_secret_value()
        return self.qwen_api_key.get_secret_value() if self.qwen_api_key else None

    def chat_key(self) -> str | None:
        """优先使用独立 Chat 密钥，缺省复用用户提供的 QWEN_API_KEY。"""
        return (
            self.chat_api_key.get_secret_value()
            if self.chat_api_key
            else self.qwen_api_key.get_secret_value()
            if self.qwen_api_key
            else None
        )

    @property
    def database_path(self) -> Path:
        """返回 SQLite 数据库文件路径。"""

        return self.data_dir / self.database_name

    def prepare_runtime_directories(self) -> None:
        """创建应用运行所需的数据目录。"""

        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.data_dir.chmod(0o700)
        if self.database_path.exists():
            self.database_path.chmod(0o600)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """读取并缓存进程级应用配置。"""

    return Settings()
