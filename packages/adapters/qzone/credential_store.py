# -*- encoding: utf-8 -*-
'''
file       : credential_store.py
Author     : zhizi
Date       : 2026-10-10 15:45:37
LastEditors: zhizi
LastEditTime: 2026-10-10 15:45:37
Description: QQ 空间会话系统安全存储协议与 macOS 钥匙串适配器

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import sys
from typing import Protocol


class CredentialStorageError(RuntimeError):
    """表示系统安全存储不可用；异常不得包含凭据内容。"""


class CredentialStore(Protocol):
    """隔离操作系统凭据存储，禁止降级到明文文件。"""

    def get(self, uin: str) -> str | None:
        """读取指定账号的会话，不存在时返回 None。"""
        ...

    def set(self, uin: str, cookie: str) -> None:
        """安全保存会话，失败时抛出脱敏异常。"""
        ...

    def delete(self, uin: str) -> None:
        """删除已保存会话，不存在时视为成功。"""
        ...


class MacOSCredentialStore:
    """仅使用 macOS Keychain 后端，避免自动选择不安全的 keyring 插件。"""

    service = 'qzone-memory.session.v1'

    def _backend(self):
        """按需加载系统后端，避免在不支持的平台或启动时访问钥匙串。"""
        if sys.platform != 'darwin':
            raise CredentialStorageError('当前系统不支持 macOS 钥匙串，请使用临时会话。')
        from keyring.backends.macOS import Keyring

        return Keyring()

    def get(self, uin: str) -> str | None:
        """读取应用专用的钥匙串项，并屏蔽系统底层错误细节。"""
        try:
            return self._backend().get_password(self.service, uin)
        except Exception:  # noqa: BLE001 - 系统后端异常必须统一脱敏。
            raise CredentialStorageError('无法读取系统钥匙串，请解锁钥匙串或重新登录。') from None

    def set(self, uin: str, cookie: str) -> None:
        """保存应用专用项，失败时不写入其他存储介质。"""
        try:
            self._backend().set_password(self.service, uin, cookie)
        except Exception:  # noqa: BLE001 - 系统后端异常必须统一脱敏。
            raise CredentialStorageError('无法保存到系统钥匙串，可取消记住登录后重试。') from None

    def delete(self, uin: str) -> None:
        """删除应用专用项，确保退出会话不会在重启后恢复。"""
        try:
            backend = self._backend()
            if backend.get_password(self.service, uin) is not None:
                backend.delete_password(self.service, uin)
        except Exception:  # noqa: BLE001 - 系统后端异常必须统一脱敏。
            raise CredentialStorageError('无法删除钥匙串中的会话，退出未完成，请重试。') from None
