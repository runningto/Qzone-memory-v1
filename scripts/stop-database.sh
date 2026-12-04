#!/usr/bin/env bash
# file       : stop-database.sh
# Author     : zhizi
# Date       : 2026-11-13 15:54:12
# LastEditors: zhizi
# LastEditTime: 2026-11-13 15:54:12
# Description: 安全停止托管数据库服务并保留数据
# Copyright (c) 2026 by ZHIZI, All Rights Reserved.

set -euo pipefail
# 固定工作目录，使 .env、SQLite 路径与前端配置不受调用目录影响。
PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"
if [[ -x "$PROJECT_ROOT/.venv/bin/python" ]]; then
  exec "$PROJECT_ROOT/.venv/bin/python" -m deploy.control stop-database
fi
command -v uv >/dev/null 2>&1 || { echo "需要 uv，请先安装 uv。" >&2; exit 1; }
exec uv run --locked python -m deploy.control stop-database
