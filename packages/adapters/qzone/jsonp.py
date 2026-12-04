# -*- encoding: utf-8 -*-
'''
file       : jsonp.py
Author     : zhizi
Date       : 2026-09-15 00:27:26
LastEditors: zhizi
LastEditTime: 2026-09-15 00:27:26
Description: QQ 空间 JSONP 响应安全解包工具

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from __future__ import annotations

import json
import re
from typing import Any

from packages.domain.collection import CollectionResponseError

_JSONP_PATTERN = re.compile(r"^([A-Za-z_$][\w$]*)\s*\((.*)\)\s*;?\s*$", re.DOTALL)


def unwrap_jsonp(payload: str, *, expected_callback: str | None = None) -> Any:
    """解包纯 JSON 或单层 JSONP，拒绝脚本、拼接内容和错误回调名。"""

    text = payload.strip()
    if not text:
        raise CollectionResponseError("QQ 接口返回为空")
    if text[0] in "[{":
        json_text = text
    else:
        match = _JSONP_PATTERN.fullmatch(text)
        if match is None:
            raise CollectionResponseError("QQ 接口不是合法 JSONP")
        callback, json_text = match.groups()
        if expected_callback is not None and callback != expected_callback:
            raise CollectionResponseError(f"JSONP 回调名不匹配: {callback}")
    try:
        value = json.loads(json_text)
    except json.JSONDecodeError as exc:
        raise CollectionResponseError(f"JSONP 内部 JSON 无法解析: {exc.msg}") from exc
    if not isinstance(value, (dict, list)):
        raise CollectionResponseError("JSONP 根节点必须是对象或数组")
    return value
