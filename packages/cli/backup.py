# -*- encoding: utf-8 -*-
'''
file       : backup.py
Author     : zhizi
Date       : 2026-11-18 17:48:15
LastEditors: zhizi
LastEditTime: 2026-11-18 18:06:52
Description: 无需 QQ 或模型会话的离线备份校验与独立目录恢复命令

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import argparse
import json
from functools import partial
from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.exc import SQLAlchemyError

from alembic import command
from app.core.config import Settings
from app.core.database import build_database_url, create_database_engine, create_session_factory
from packages.adapters.backups.package import media_is_valid, open_backup, validate_directory
from packages.adapters.persistence.backup_snapshot import SqliteBackupRestore
from packages.application.portable_backup import restore_verified
from packages.domain.portable import BackupValidationError


def restore_to(root: Path, data: dict, destination: Path, *, merge=False) -> dict:
    """显式指定目标，默认只建立空目录；已有库需显式 merge 且不自动升级结构。"""
    destination = destination.resolve()
    if destination.is_relative_to(root.resolve()):
        raise BackupValidationError("不能在备份包内恢复")
    if destination.exists() and any(destination.iterdir()) and not merge:
        raise BackupValidationError("恢复目标非空；请使用新目录或显式 --merge")
    settings = Settings(data_dir=destination, _env_file=None)
    exists = settings.database_path.exists()
    settings.prepare_runtime_directories()
    project = Path(__file__).resolve().parents[2]
    config = Config(str(project / "alembic.ini"))
    config.set_main_option("script_location", str(project / "alembic"))
    config.set_main_option(
        "sqlalchemy.url",
        build_database_url(settings).render_as_string(hide_password=False).replace("%", "%%"),
    )
    if not exists:
        command.upgrade(config, "head")
    engine = create_database_engine(settings)
    try:
        with engine.connect() as connection:
            heads = MigrationContext.configure(connection).get_current_heads()
        if set(heads) != set(ScriptDirectory.from_config(config).get_heads()):
            raise BackupValidationError("恢复目标数据库版本不匹配")
        return restore_verified(
            root,
            data,
            destination / "media",
            SqliteBackupRestore(
                create_session_factory(engine),
                media_ready=partial(media_is_valid, destination / "media"),
            ),
        )
    finally:
        engine.dispose()


def main() -> int:
    """先校验再操作目标，命令输出只含计数与固定错误信息。"""
    parser = argparse.ArgumentParser(description="Qzone Memory 离线备份验证和恢复")
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("verify", "restore"):
        child = actions.add_parser(action)
        child.add_argument("path", type=Path)
        if action == "restore":
            child.add_argument("--destination", type=Path, required=True)
            child.add_argument("--merge", action="store_true")
    args = parser.parse_args()
    try:
        with open_backup(args.path) as root:
            manifest, data = validate_directory(root)
            result = {
                "package_integrity": "verified",
                "source_completeness": data["report"]["source_completeness"],
                "target_uin": manifest["target_uin"],
                "counts": manifest["counts"],
            }
            if args.action == "restore":
                result["restore"] = restore_to(root, data, args.destination, merge=args.merge)
            print(json.dumps(result, ensure_ascii=False))
        return 0
    except (BackupValidationError, OSError, SQLAlchemyError):
        print(json.dumps({"error": "backup_invalid_or_destination_unavailable"}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
