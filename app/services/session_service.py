# -*- encoding: utf-8 -*-
'''
file       : session_service.py
Author     : zhizi
Date       : 2026-10-10 15:45:37
LastEditors: zhizi
LastEditTime: 2026-11-25 15:30:57
Description: QQ 空间会话身份校验、安全保存、恢复与退出服务

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import re
import time
from threading import RLock

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Account
from packages.adapters.persistence.backup_repository import resume_login_jobs
from packages.adapters.qzone.auth import QZoneCredentials
from packages.adapters.qzone.credential_store import CredentialStorageError, CredentialStore


def parse_credentials(cookie: str, expected_uin: str | None = None) -> QZoneCredentials:
    """校验 Cookie 登录身份和签名材料，避免把采集目标误当作登录账号。"""
    if len(cookie) > 16000 or '\r' in cookie or '\n' in cookie:
        raise ValueError('Cookie 请求头过长或包含换行，请重新复制。')
    credentials = QZoneCredentials.from_cookie_header(cookie)
    owner = credentials.owner_uin
    if not owner or not re.fullmatch(r'[0-9]{1,32}', owner):
        raise ValueError('Cookie 缺少有效的登录账号 uin。')
    if expected_uin is not None and owner != expected_uin:
        raise ValueError('填写的登录 QQ 号与 Cookie 中的账号不一致。')
    if not (credentials.p_skey or credentials.skey):
        raise ValueError('Cookie 缺少 p_skey 或 skey，请重新复制登录后的 Cookie。')
    return credentials


class SessionService:
    """统一管理登录会话，敏感值仅存在内存和用户显式选择的安全存储中。"""

    def __init__(self, factory: sessionmaker[Session], store: CredentialStore) -> None:
        """注入数据库工厂和安全存储，测试可使用内存适配器。"""
        self.factory = factory
        self.store = store
        self._sessions: dict[str, QZoneCredentials] = {}
        self._remembered: set[str] = set()
        self._errors: dict[str, str] = {}
        self._lock = RLock()

    def restore(self) -> None:
        """仅恢复数据库中已登记的账号，并记录逐账号恢复失败说明。"""
        with self.factory() as session:
            uins = list(session.scalars(select(Account.uin)))
        for uin in uins:
            try:
                cookie = self.store.get(uin)
                if cookie is not None:
                    self._sessions[uin] = parse_credentials(cookie, uin)
                    self._remembered.add(uin)
            except (CredentialStorageError, ValueError):
                self._errors[uin] = '已保存会话未能恢复，请解锁钥匙串或重新登录。'

    def connect(self, cookie: str, *, uin: str | None, nickname: str | None, remember: bool) -> str:
        """验证登录身份并登记账号，安全存储失败时不宣称登录成功。"""
        credentials = parse_credentials(cookie, uin)
        owner = credentials.owner_uin
        assert owner is not None
        with self._lock:
            with self.factory.begin() as session:
                account = session.scalar(select(Account).where(Account.uin == owner))
                now = int(time.time())
                if account is None:
                    account = Account(
                        uin=owner,
                        nickname=nickname,
                        authorization_status='unknown',
                        created_at=now,
                        updated_at=now,
                    )
                    session.add(account)
                else:
                    if nickname is not None:
                        account.nickname = nickname
                    account.updated_at = now
                    account.authorization_status = 'unknown'
            # 先确保账号可被启动恢复发现，再保存系统会话；失败时账号仍未连接。
            if remember:
                self.store.set(owner, cookie)
            elif owner in self._remembered or owner in self._errors:
                self.store.delete(owner)
            self._sessions[owner] = credentials
            self._errors.pop(owner, None)
            self._remembered.discard(owner)
            if remember:
                self._remembered.add(owner)
            # 发布有效内存会话后再唤醒同身份任务，IPC 读取受同一把锁保护。
            with self.factory.begin() as session:
                resume_login_jobs(session, owner, int(time.time()))
        return owner

    def get(self, uin: str) -> QZoneCredentials:
        """返回所选登录账号的内存凭据，不存在时要求重新登录。"""
        with self._lock:
            if uin not in self._sessions:
                raise ValueError('该账号没有可用会话，请先登录。')
            return self._sessions[uin]

    def status(self, uin: str) -> dict[str, bool | str]:
        """返回不含 Cookie 的会话来源和状态说明。"""
        with self._lock:
            ready = uin in self._sessions
            return {
                'session_ready': ready,
                'remembered': uin in self._remembered,
                'session_message': self._errors.get(uin)
                or ('会话已导入，腾讯有效性尚未验证。' if ready else '尚未登录或会话已退出。'),
            }

    def logout(self, uin: str) -> None:
        """删除安全存储和内存会话；删除失败时保留可重试状态。"""
        with self._lock:
            if uin in self._remembered or uin in self._errors:
                self.store.delete(uin)
            self._sessions.pop(uin, None)
            self._remembered.discard(uin)
            self._errors.pop(uin, None)

    def clear(self) -> None:
        """服务关闭时释放内存凭据，保留用户显式保存的钥匙串项。"""
        with self._lock:
            self._sessions.clear()
