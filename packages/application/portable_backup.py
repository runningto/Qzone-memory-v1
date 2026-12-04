# -*- encoding: utf-8 -*-
'''
file       : portable_backup.py
Author     : zhizi
Date       : 2026-11-18 17:48:15
LastEditors: zhizi
LastEditTime: 2026-11-25 15:05:57
Description: 固定快照的离线备份构建、校验和恢复编排服务

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import json
import mimetypes
import os
import shutil
import tempfile
from pathlib import Path
from typing import Protocol
from uuid import UUID

from packages.adapters.backups.package import (
    copy_verified,
    file_digest,
    open_backup,
    read_json,
    read_rows,
    safe_path,
    validate_directory,
    write_json,
    write_zip,
)
from packages.adapters.backups.viewer import write_viewer
from packages.domain.portable import (
    FILES,
    BackupValidationError,
    repair_comment_cycles,
    validate_dataset,
)


class SnapshotPort(Protocol):
    """隔离 SQLite，只允许来源适配器写出已经固定的目标事实。"""

    def write(self, destination: Path, target: str, checkpoint) -> None:
        """在来源自身的一致事务中生成快照文件。"""
        ...


class RestorePort(Protocol):
    """隔离恢复目标，接收已通过结构与文件校验的事实。"""

    def apply(self, data: dict) -> dict:
        """单事务合并并返回新增、保留与冲突计数。"""
        ...


class PortableBackupService:
    """在私有目录构建成品，所有媒体以流式处理且确认前检查执行权。"""

    def __init__(self, snapshot: SnapshotPort, exports: Path, media: Path):
        """注入快照端口和独立导出/媒体根目录。"""
        self.snapshot, self.exports, self.media = snapshot, exports.resolve(), media.resolve()

    def _capture(self, identifier: str, target: str, checkpoint) -> Path:
        """原子发布一次快照；中断重试沿用该 ID 的数据，不重新读取实时事实。"""
        folder = self.exports / ".snapshots"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination = safe_path(folder, identifier)
        if not destination.exists():
            staging = Path(tempfile.mkdtemp(prefix=".capture-", dir=folder))
            try:
                self.snapshot.write(staging / "data", target, checkpoint)
                captured = staging / "data"
                meta = read_json(captured / "snapshot.json")
                meta["files"] = {
                    path.relative_to(captured).as_posix(): file_digest(path, checkpoint)
                    for path in captured.rglob("*")
                    if path.is_file() and path.name != "snapshot.json"
                }
                write_json(captured / "snapshot.json", meta)
                checkpoint()
                try:
                    captured.rename(destination)
                except OSError:
                    if not destination.is_dir():
                        raise
            finally:
                shutil.rmtree(staging, ignore_errors=True)
        meta = read_json(safe_path(destination, "snapshot.json"))
        if meta.get("target_uin") != target:
            raise BackupValidationError("快照目标与任务不一致")
        for name, expected in meta["files"].items():
            if file_digest(safe_path(destination, name), checkpoint) != expected:
                raise BackupValidationError("固定快照损坏，请重新创建导出")
        return destination

    def export(self, identifier: str, target: str, checkpoint=lambda: None) -> dict:
        """生成目录与 ZIP，缺失媒体保留记录，返回可安全持久化的成品摘要。"""
        if str(UUID(identifier)) != identifier:
            raise BackupValidationError("导出身份无效")
        self.exports.mkdir(parents=True, exist_ok=True, mode=0o700)
        snapshot = self._capture(identifier, target, checkpoint)
        metadata = read_json(snapshot / "snapshot.json")
        final_zip = self.exports / (identifier + ".zip")
        # 同快照的旧 worker 可以留下未确认但完整的成品，新 owner 先验证再接管。
        if final_zip.exists():
            with open_backup(final_zip) as extracted:
                manifest, data = validate_directory(extracted, checkpoint)
                if manifest["snapshot_id"] != identifier or manifest["target_uin"] != target:
                    raise BackupValidationError("既有成品与任务不一致")
            return {
                **data["report"],
                "export_available": True,
                "artifact_id": identifier,
                "artifact": file_digest(final_zip, checkpoint),
            }
        staging_root = self.exports / ".work"
        staging_root.mkdir(exist_ok=True, mode=0o700)
        with tempfile.TemporaryDirectory(prefix=identifier + "-", dir=staging_root) as temp:
            root = Path(temp) / "backup"
            root.mkdir()
            data = {key: read_rows(snapshot / filename) for key, filename in FILES.items()}
            missing = []
            for record in data["media"]:
                checkpoint()
                relative = record.pop("_local_path")
                if relative and record["sha256"] and record["size_bytes"]:
                    expected = {"sha256": record["sha256"], "size_bytes": record["size_bytes"]}
                    # 仅按已记录 MIME 选择后缀，路径身份始终来自内容摘要。
                    name = (
                        "media/sha256/"
                        + record["sha256"][:2]
                        + "/"
                        + record["sha256"]
                        + (mimetypes.guess_extension(record["mime_type"] or "") or ".bin")
                    )
                    try:
                        copy_verified(
                            safe_path(self.media, relative),
                            safe_path(root, name),
                            expected,
                            checkpoint,
                        )
                    except (OSError, BackupValidationError):
                        record["error_code"] = "local_media_missing_or_corrupt"
                    else:
                        record.update(file=name, status="ready", error_code=None)
                if record["status"] != "ready":
                    missing.append(
                        {
                            "media_id": record["public_id"],
                            "post_id": record["content_item_id"],
                            "comment_id": record["comment_id"],
                            "reason": record["error_code"],
                        }
                    )
            repairs = repair_comment_cycles(data["comments"])
            validate_dataset(data, target)
            for key, filename in FILES.items():
                path = safe_path(root, filename)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("w", encoding="utf-8") as output:
                    for row in data[key]:
                        checkpoint()
                        output.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")
            latest = {}
            for record in sorted(data["raw"], key=lambda value: value["requested_at"]):
                payload = record["payload"]
                if isinstance(payload, dict):
                    latest.update(payload.get("_qzone_memory_integrity", {}))
            gaps = {
                "comment_relationships_repaired": len(repairs),
                "posts_unverified": 0,
                "comments_unknown": 0,
                "replies_unknown": 0,
                "replies_incomplete": 0,
                "images_incomplete": 0,
                "not_refreshed": 0,
            }
            for post in data["posts"]:
                integrity = latest.get(post["remote_id"], {})
                if not integrity:
                    gaps["posts_unverified"] += 1
                if integrity.get("status") == "not_refreshed":
                    gaps["not_refreshed"] += 1
                if integrity.get("comments", {}).get("status") != "count_verified":
                    gaps["comments_unknown"] += 1
                replies = integrity.get("replies", {}).get("status")
                if replies in {None, "unknown", "incomplete"}:
                    gaps[
                        "replies_incomplete" if replies == "incomplete" else "replies_unknown"
                    ] += 1
                images = integrity.get("media", {})
                if images.get("expected_images") is not None and images[
                    "expected_images"
                ] != images.get("observed_images"):
                    gaps["images_incomplete"] += 1
            report = {
                "scope": "portable_backup",
                "package_integrity": "verified",
                "source_completeness": "unknown",
                "source_note": "只包含当前本地已保存且可读取的资产；平台历史完整性未验收",
                "gaps": gaps,
                "posts_count": len(data["posts"]),
                "comments_count": len(data["comments"]),
                "media_ready": len(data["media"]) - len(missing),
                "media_missing": len(missing),
                "missing_media": missing,
                "comment_relationship_repairs": repairs,
            }
            write_json(root / "report.json", report)
            visible = {
                post["public_id"]
                for post in data["posts"]
                if post["visibility_status"] == "visible"
            }
            visible_comments = set()
            waiting = {
                row["public_id"]: row
                for row in data["comments"]
                if row["content_item_id"] in visible and row["visibility_status"] == "visible"
            }
            while waiting:
                ready = {
                    key
                    for key, row in waiting.items()
                    if row["parent_comment_id"] is None
                    or row["parent_comment_id"] in visible_comments
                }
                if not ready:
                    break
                visible_comments |= ready
                for key in ready:
                    del waiting[key]
            viewer_data = {
                "posts": sorted(
                    [row for row in data["posts"] if row["public_id"] in visible],
                    key=lambda row: (row["published_at"] or 0, row["public_id"]),
                    reverse=True,
                ),
                "comments": [
                    row for row in data["comments"] if row["public_id"] in visible_comments
                ],
                "media": [
                    row
                    for row in data["media"]
                    if row["content_item_id"] in visible
                    and (row["comment_id"] is None or row["comment_id"] in visible_comments)
                ],
            }
            write_viewer(root, viewer_data, report)
            manifest = {
                "format": "qzone-memory",
                "version": 1,
                "snapshot_id": identifier,
                "target_uin": target,
                "created_at": metadata["created_at"],
                "timezone": "Asia/Shanghai",
                "component": "qzone-memory-portable-v1",
                "counts": {key: len(data[key]) for key in FILES},
                "files": {
                    path.relative_to(root).as_posix(): file_digest(path, checkpoint)
                    for path in sorted(root.rglob("*"))
                    if path.is_file()
                },
            }
            write_json(root / "manifest.json", manifest)
            validate_directory(root, checkpoint)
            candidate = Path(temp) / "artifact.zip"
            write_zip(root, candidate, checkpoint)
            checkpoint()
            directory = self.exports / identifier
            if not directory.exists():
                root.rename(directory)
            # link 为原子不覆盖发布，任何 owner 都不能改写已发布的相同 ID。
            try:
                os.link(candidate, final_zip)
            except FileExistsError:
                with open_backup(final_zip) as extracted:
                    other, _ = validate_directory(extracted, checkpoint)
                    if other["snapshot_id"] != identifier:
                        raise BackupValidationError("成品发布冲突") from None
            return {
                **report,
                "export_available": True,
                "artifact_id": identifier,
                "artifact": file_digest(final_zip, checkpoint),
            }


def restore_verified(root: Path, data: dict, media_root: Path, repository: RestorePort) -> dict:
    """复制已经验证的媒体后单事务恢复；失败可留哈希孤立文件，不留半份事实。"""
    for row in data["media"]:
        if row["file"]:
            copy_verified(
                safe_path(root, row["file"]),
                safe_path(media_root, row["file"][6:]),
                {"size_bytes": row["size_bytes"], "sha256": row["sha256"]},
            )
    return repository.apply(data)
