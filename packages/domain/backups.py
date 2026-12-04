# -*- encoding: utf-8 -*-
'''
file       : backups.py
Author     : zhizi
Date       : 2026-11-18 16:51:39
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 归档控制与会话错误的框架无关边界

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''


class ArchiveInterrupted(RuntimeError):
    """用户暂停、取消、服务退出或租约丢失时在安全检查点停止工作。"""


class ArchiveLoginRequired(RuntimeError):
    """QQ 明确拒绝当前登录身份或访问权限，等待用户处理而不自动重试。"""


class ArchiveRateLimited(RuntimeError):
    """QQ 返回限流，任务应按持久退避策略恢复。"""
