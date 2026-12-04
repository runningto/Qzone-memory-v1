# -*- encoding: utf-8 -*-
'''
file       : package.py
Author     : zhizi
Date       : 2026-11-18 17:46:09
LastEditors: zhizi
LastEditTime: 2026-11-25 15:05:57
Description: 备份相对路径、流式文件摘要、清单验证与受限 ZIP 解包

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import hashlib
import json
import os
import re
import stat
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from uuid import UUID

from packages.adapters.qzone.payloads import normalize_media_url, sanitize_payload
from packages.domain.portable import (
    FILES,
    BackupValidationError,
    validate_dataset,
    validate_relationship_repairs,
)

MAX_ENTRIES = 100_000
MAX_TOTAL = 100 * 1024**3
MAX_METADATA = 512 * 1024**2
MAX_LINE = 8 * 1024**2


def safe_path(root: Path, relative: str) -> Path:
    """拒绝非规范路径及所有符号链接组件，不允许穿越指定根目录。"""
    if (
        not isinstance(relative, str)
        or not relative
        or any(char in relative for char in ("\\", ":", "\x00"))
    ):
        raise BackupValidationError("备份文件路径无效")
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or path.as_posix() != relative or relative == ".":
        raise BackupValidationError("备份文件路径无效")
    result = root
    for part in path.parts:
        result = result / part
        if result.is_symlink():
            raise BackupValidationError("备份不允许符号链接")
    if not result.resolve().is_relative_to(root.resolve()):
        raise BackupValidationError("备份文件路径越界")
    return result


def file_digest(path: Path, checkpoint=lambda: None) -> dict:
    """以有界内存读取文件摘要，控制中断由调用方检查点传播。"""
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            checkpoint()
            size += len(block)
            digest.update(block)
    return {"size_bytes": size, "sha256": digest.hexdigest()}


def write_json(path: Path, value) -> None:
    """写入 UTF-8 稳定 JSON，输出只能由适配器选择固定文件路径。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def read_json(path: Path):
    """限制单个 JSON 文件大小并返回通用无输入错误。"""
    if path.stat().st_size > MAX_METADATA:
        raise BackupValidationError("备份元数据超出限制")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError):
        raise BackupValidationError("备份 JSON 无效") from None


def read_rows(path: Path) -> list[dict]:
    """按有界行读取元数据，拒绝非对象、超长行与超过总限额的文件。"""
    if path.stat().st_size > MAX_METADATA:
        raise BackupValidationError("备份元数据超出限制")
    result = []
    try:
        with path.open("r", encoding="utf-8") as source:
            while line := source.readline(MAX_LINE + 1):
                if len(line) > MAX_LINE:
                    raise ValueError
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise TypeError
                result.append(row)
    except (ValueError, TypeError, UnicodeError):
        raise BackupValidationError("备份 JSONL 无效或超出限制") from None
    return result


def validate_directory(root: Path, checkpoint=lambda: None) -> tuple[dict, dict]:
    """验证清单、全文件摘要、字段和关系；成功才可进入恢复写入阶段。"""
    try:
        manifest = read_json(safe_path(root, "manifest.json"))
        if (
            manifest.get("format") != "qzone-memory"
            or type(manifest.get("version")) is not int
            or manifest.get("version") != 1
        ):
            raise BackupValidationError("备份格式或版本不受支持")
        UUID(manifest["snapshot_id"])
        if (
            manifest.get("timezone") != "Asia/Shanghai"
            or type(manifest.get("created_at")) is not int
        ):
            raise ValueError
        if set(manifest["counts"]) != set(FILES) or any(
            type(value) is not int or value < 0 for value in manifest["counts"].values()
        ):
            raise ValueError
        files = manifest["files"]
        if not isinstance(files, dict) or not 1 <= len(files) <= MAX_ENTRIES:
            raise ValueError
        actual = set()
        for path in root.rglob("*"):
            if path.is_symlink():
                raise BackupValidationError("备份不允许符号链接")
            if path.is_file():
                actual.add(path.relative_to(root).as_posix())
        if actual != {*files, "manifest.json"}:
            raise BackupValidationError("备份文件清单不匹配")
        if not {*FILES.values(), "index.html", "report.json"} <= set(files):
            raise ValueError
        for expected in files.values():
            if (
                not isinstance(expected, dict)
                or set(expected) != {"size_bytes", "sha256"}
                or type(expected["size_bytes"]) is not int
                or expected["size_bytes"] < 0
                or not isinstance(expected["sha256"], str)
                or re.fullmatch(r"[a-f0-9]{64}", expected["sha256"]) is None
            ):
                raise ValueError
        total = 0
        for relative, expected in files.items():
            path = safe_path(root, relative)
            if not path.is_file() or file_digest(path, checkpoint) != expected:
                raise BackupValidationError("备份文件摘要或长度不符")
            total += expected["size_bytes"]
            if total > MAX_TOTAL:
                raise ValueError
        metadata_size = sum(files[name]["size_bytes"] for name in FILES.values())
        if metadata_size > MAX_METADATA:
            raise ValueError
        data = {key: read_rows(safe_path(root, filename)) for key, filename in FILES.items()}
        data = validate_dataset(data, manifest["target_uin"])
        for key, values in data.items():
            if manifest["counts"][key] != len(values):
                raise ValueError
        for record in data["sources"]:
            endpoint = record["endpoint"]
            if (
                endpoint.startswith(("http:", "https:"))
                and normalize_media_url(endpoint) != endpoint
            ):
                raise BackupValidationError("备份来源身份未脱敏")
        for record in data["raw"]:
            if (
                sanitize_payload(record["payload"]) != record["payload"]
                or sanitize_payload(record["request_summary"]) != record["request_summary"]
            ):
                raise BackupValidationError("备份包含未脱敏来源信息")
        for record in data["media"]:
            if any(
                normalize_media_url(record[key]) != record[key]
                for key in ["original_url", "normalized_url"]
            ):
                raise BackupValidationError("备份媒体身份未脱敏")
            if record["file"]:
                name = record["file"]
                if (
                    not name.startswith("media/")
                    or name not in files
                    or files[name]
                    != {"sha256": record["sha256"], "size_bytes": record["size_bytes"]}
                ):
                    raise ValueError
        data["report"] = read_json(root / "report.json")
        report = data["report"]
        validate_relationship_repairs(report, data["comments"])
        ready = sum(row["status"] == "ready" for row in data["media"])
        if report.get("package_integrity") != "verified" or report.get(
            "source_completeness"
        ) not in {"unknown", "partial"}:
            raise ValueError
        expected_counts = {
            "posts_count": len(data["posts"]),
            "comments_count": len(data["comments"]),
            "media_ready": ready,
            "media_missing": len(data["media"]) - ready,
        }
        if any(
            type(report.get(key)) is not int or report[key] != value
            for key, value in expected_counts.items()
        ):
            raise ValueError
        missing = [
            {
                "media_id": row["public_id"],
                "post_id": row["content_item_id"],
                "comment_id": row["comment_id"],
                "reason": row["error_code"],
            }
            for row in data["media"]
            if row["status"] != "ready"
        ]
        if report["missing_media"] != missing:
            raise ValueError
        if set(files) != {
            *FILES.values(),
            "index.html",
            "report.json",
            *(row["file"] for row in data["media"] if row["file"]),
        }:
            raise ValueError
        return manifest, data
    except BackupValidationError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise BackupValidationError("备份清单、计数或文件无效") from None


@contextmanager
def open_backup(path: Path):
    """将 ZIP 手动限制解包至私有临时目录；目录输入直接验证且不执行 HTML。"""
    if path.is_dir():
        yield path
        return
    with tempfile.TemporaryDirectory(prefix="qzm-verify-") as folder:
        root = Path(folder)
        try:
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                names = [entry.filename for entry in entries]
                if (
                    len(entries) > MAX_ENTRIES
                    or len(names) != len(set(names))
                    or sum(entry.file_size for entry in entries) > MAX_TOTAL
                ):
                    raise BackupValidationError("备份 ZIP 超出限制或含重复条目")
                for entry in entries:
                    target = safe_path(root, entry.filename)
                    mode = entry.external_attr >> 16
                    if (
                        entry.is_dir()
                        or stat.S_ISLNK(mode)
                        or (stat.S_IFMT(mode) not in {0, stat.S_IFREG})
                    ):
                        raise BackupValidationError("备份 ZIP 条目类型无效")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    copied = 0
                    with archive.open(entry) as source, target.open("xb") as destination:
                        while block := source.read(1024 * 1024):
                            copied += len(block)
                            if copied > entry.file_size:
                                raise BackupValidationError("备份 ZIP 长度异常")
                            destination.write(block)
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
            raise BackupValidationError("备份 ZIP 无效或不可读取") from None
        yield root


def copy_verified(source: Path, destination: Path, expected: dict, checkpoint=lambda: None) -> None:
    """流式复制至临时目标并核对快照摘要，失败和中断不留下半文件。"""
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(dir=destination.parent, prefix=".copy-")
    os.close(descriptor)
    temporary = Path(name)
    try:
        digest, size = hashlib.sha256(), 0
        with source.open("rb") as stream, temporary.open("wb") as output:
            while block := stream.read(1024 * 1024):
                checkpoint()
                size += len(block)
                if size > expected["size_bytes"]:
                    raise BackupValidationError("媒体大小与快照不符")
                digest.update(block)
                output.write(block)
        if {"size_bytes": size, "sha256": digest.hexdigest()} != expected:
            raise BackupValidationError("媒体摘要与快照不符")
        checkpoint()
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_zip(root: Path, destination: Path, checkpoint=lambda: None) -> None:
    """逐文件流式压缩目录，临时 ZIP 仅在完全关闭后原子发布。"""
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True
        ) as archive:
            for path in sorted(root.rglob("*")):
                checkpoint()
                if path.is_file():
                    with (
                        path.open("rb") as source,
                        archive.open(
                            path.relative_to(root).as_posix(), "w", force_zip64=True
                        ) as target,
                    ):
                        while block := source.read(1024 * 1024):
                            checkpoint()
                            target.write(block)
        checkpoint()
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def media_is_valid(root: Path, relative: str | None, sha256: str | None, size: int | None) -> bool:
    """检查目标库既有文件的安全路径、摘要和长度，失效指针可由恢复包修复。"""
    if not relative or not sha256 or size is None:
        return False
    try:
        return file_digest(safe_path(root, relative)) == {"sha256": sha256, "size_bytes": size}
    except (OSError, BackupValidationError):
        return False
