# -*- encoding: utf-8 -*-
'''
file       : auth.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-09-15 00:27:26
Description: QQ 空间已登录 Cookie 鉴权材料与 g_tk 计算

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from dataclasses import dataclass, field


def calculate_g_tk(p_skey: str) -> int:
    """按 QQ 空间公开页面算法从 p_skey 计算 g_tk。"""

    value = 5381
    for character in p_skey:
        value += (value << 5) + ord(character)
    return value & 0x7FFFFFFF


@dataclass(frozen=True, slots=True, repr=False)
class QZoneCredentials:
    """只在进程内保存已登录 Cookie，不允许序列化或写入日志。"""

    cookie_header: str = field(repr=False)
    uin: str | None = None
    p_skey: str | None = field(default=None, repr=False)
    skey: str | None = field(default=None, repr=False)
    qzonetoken: str | None = field(default=None, repr=False)

    @classmethod
    def from_cookie_header(
        cls, cookie_header: str, *, uin: str | None = None
    ) -> "QZoneCredentials":
        """从浏览器 Cookie 请求头解析必要字段，未知 Cookie 原样保留在内存。"""

        if not cookie_header.strip():
            raise ValueError("Cookie 不能为空")
        values: dict[str, str] = {}
        for part in cookie_header.split(";"):
            name, separator, value = part.strip().partition("=")
            if separator and name.strip():
                values[name.strip()] = value.strip()
        return cls(
            cookie_header=cookie_header.strip(),
            uin=uin or values.get("uin"),
            p_skey=values.get("p_skey"),
            skey=values.get("skey"),
            qzonetoken=values.get("qzonetoken"),
        )

    @property
    def g_tk(self) -> int:
        """返回优先基于 p_skey、其次 skey 计算的请求参数。"""

        return calculate_g_tk(self.p_skey or self.skey or "")

    @property
    def owner_uin(self) -> str | None:
        """返回移除 Cookie 常见 o 前缀后的登录账号 UIN。"""

        if not self.uin:
            return None
        return self.uin.removeprefix("o")

    def request_headers(self) -> dict[str, str]:
        """构建请求头；调用方不得持久化返回值。"""

        return {"Cookie": self.cookie_header, "Referer": "https://user.qzone.qq.com/"}

    def query_params(self) -> dict[str, str | int]:
        """构建不包含 Cookie 的公开查询参数。"""

        params: dict[str, str | int] = {"g_tk": self.g_tk}
        if self.qzonetoken:
            params["qzonetoken"] = self.qzonetoken
        return params

    def redacted_summary(self) -> dict[str, str | bool]:
        """返回可用于日志的非敏感摘要，不暴露 Cookie 内容。"""

        return {
            "uin": self.uin or "",
            "has_p_skey": bool(self.p_skey),
            "has_skey": bool(self.skey),
            "has_qzonetoken": bool(self.qzonetoken),
        }

    def __repr__(self) -> str:
        """以脱敏摘要表示凭据对象，防止调试输出泄露秘密。"""

        return f"QZoneCredentials({self.redacted_summary()!r})"
