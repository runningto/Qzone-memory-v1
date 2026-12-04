## file       : script.py.mako
## Author     : zhizi
## Date       : 2026-09-01 19:16:00
## LastEditors: zhizi
## LastEditTime: 2026-09-01 19:16:00
## Description: Alembic Python 迁移文件生成模板
##
## Copyright (c) 2026 by ZHIZI, All Rights Reserved.
# -*- encoding: utf-8 -*-
'''
file       : migration.py
Author     : zhizi
Date       : ${create_date}
LastEditors: zhizi
LastEditTime: ${create_date}
Description: ${message}

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision: str = ${repr(up_revision)}
down_revision: str | None = ${repr(down_revision)}
branch_labels: str | Sequence[str] | None = ${repr(branch_labels)}
depends_on: str | Sequence[str] | None = ${repr(depends_on)}


def upgrade() -> None:
    """应用本次数据库结构升级。"""

    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    """撤销本次数据库结构升级。"""

    ${downgrades if downgrades else "pass"}
