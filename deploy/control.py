# -*- encoding: utf-8 -*-
'''
file       : control.py
Author     : zhizi
Date       : 2026-11-13 15:54:12
LastEditors: zhizi
LastEditTime: 2026-11-18 17:16:25
Description: 数据库与应用的一键启停、自检及受控进程管理

Copyright (c) 2026 by ZHIZI, All Rights Reserved.
'''

import argparse
import fcntl
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import Event
from urllib.parse import urlparse
from uuid import uuid4
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
RUN_DIR = ROOT / "data" / "run"
LOG_DIR = ROOT / "data" / "logs"
APP_SERVICES = ("api", "web", "worker", "archive-worker")
STOP_TIMEOUT = 90


class LaunchError(RuntimeError):
    """携带固定的操作提示，不透传可能包含凭据的配置或 SDK 异常。"""


def settings():
    """只在启动时加载项目配置；停止操作不依赖第三方库和 .env 可用性。"""
    from app.core.config import Settings

    try:
        return Settings()
    except Exception:  # noqa: BLE001 -- 配置错误中可能包含用户输入和密钥。
        raise LaunchError("配置无效，请检查 .env；详细字段定义见 .env.example。") from None


@contextmanager
def operation_lock():
    """串行化同一仓库的启停操作，锁在进程退出后由系统释放。"""
    RUN_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    LOG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (RUN_DIR / "control.lock").open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LaunchError("另一个启停操作正在执行，请等待完成后重试。") from None
        yield


def record_path(name: str) -> Path:
    """定位固定服务的进程元数据文件，名称来自内部白名单。"""
    return RUN_DIR / f"{name}.json"


def read_record(name: str) -> dict | None:
    """读取元数据，损坏文件不能成为停止任何进程的依据。"""
    try:
        value = json.loads(record_path(name).read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def process_birth(pid: int) -> str:
    """从系统读取进程出生时间，并排除已退出但尚未回收的僵尸进程。"""
    result = subprocess.run(
        ["ps", "-p", str(pid), "-o", "stat=", "-o", "lstart="],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode and result.stderr.strip():
        raise LaunchError("无法读取进程身份；请在本机终端运行脚本，并允许进程查询。")
    parts = result.stdout.strip().split(maxsplit=1)
    return parts[1] if len(parts) == 2 and not parts[0].startswith("Z") else ""


def owns_process(record: dict | None) -> bool:
    """同时核对 PID、启动时间、独立进程组与随机命令标记，防止误杀其它服务。"""
    if not record:
        return False
    try:
        pid, name, nonce = record["pid"], record["name"], record["nonce"]
        if (
            type(pid) is not int
            or pid <= 1
            or name not in (*APP_SERVICES, "milvus")
            or not record.get("birth")
            or process_birth(pid) != record["birth"]
            or os.getpgid(pid) != pid
        ):
            return False
        result = subprocess.run(
            ["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, check=False
        )
        return result.stdout.strip().endswith(f"-m deploy.control supervise {name} {nonce}")
    except (OSError, KeyError, TypeError, ValueError):
        return False


def is_running(name: str) -> bool:
    """只有身份完整验证的托管进程才被视为运行中。"""
    return owns_process(read_record(name))


def stop_service(name: str) -> None:
    """先请求整个受控进程组优雅退出，超时后核对身份再终止，不删除数据文件。"""
    record = read_record(name)
    if owns_process(record):
        pid = record["pid"]
        os.killpg(pid, signal.SIGTERM)
        deadline = time.monotonic() + STOP_TIMEOUT
        while owns_process(record) and time.monotonic() < deadline:
            time.sleep(0.2)
        if owns_process(record):
            os.killpg(pid, signal.SIGKILL)
            print(f"{name} 超时，已终止该托管进程组。")
        else:
            print(f"{name} 已停止。")
    else:
        print(f"{name} 未运行（不操作身份无法验证的进程）。")
    record_path(name).unlink(missing_ok=True)


def spawn_service(name: str, command: list[str], environment: dict | None = None) -> None:
    """以独立 supervisor 脱离终端启动服务，配置不含密钥且日志重定向到文件。"""
    nonce = uuid4().hex
    config = {"command": command, "environment": environment or {}}
    config_path = RUN_DIR / f"{name}-{nonce}.json"
    config_path.write_text(json.dumps(config))
    config_path.chmod(0o600)
    with (LOG_DIR / f"{name}.log").open("ab", buffering=0) as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "deploy.control", "supervise", name, nonce],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            record = read_record(name)
            if record and record.get("nonce") == nonce and owns_process(record):
                return
            if process.poll() is not None:
                break
            time.sleep(0.1)
        raise LaunchError(f"{name} 启动失败，请查看 {LOG_DIR / (name + '.log')}。")
    except (Exception, KeyboardInterrupt):
        # 即使记录尚未写盘，也由尚未回收的 Popen 子进程身份保证只清理本次启动。
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        raise
    finally:
        config_path.unlink(missing_ok=True)


def supervise(name: str, nonce: str) -> int:
    """守护一个子服务，接收 TERM 后等待子进程清理，退出码反映实际服务状态。"""
    config_path = RUN_DIR / f"{name}-{nonce}.json"
    config = json.loads(config_path.read_text())
    config_path.unlink()
    stopped = Event()

    def shutdown(_signal, _frame) -> None:
        """进程组已同时收到信号，标记进入有限等待的退出流程。"""
        stopped.set()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    environment = dict(os.environ, **config["environment"], PYTHONUNBUFFERED="1")
    child = subprocess.Popen(config["command"], cwd=ROOT, env=environment, stdin=subprocess.DEVNULL)
    record = {
        "pid": os.getpid(),
        "name": name,
        "nonce": nonce,
        "birth": process_birth(os.getpid()),
        "child_pid": child.pid,
    }
    temporary = record_path(name).with_suffix(".tmp")
    temporary.write_text(json.dumps(record))
    temporary.replace(record_path(name))
    try:
        while child.poll() is None and not stopped.wait(0.2):
            pass
        if stopped.is_set() and child.poll() is None:
            # stop_service 已向整个组发送 TERM，避免重复信号使 Uvicorn 强制中断清理。
            try:
                child.wait(timeout=STOP_TIMEOUT - 5)
            except subprocess.TimeoutExpired:
                child.kill()
        return child.wait()
    finally:
        if child.poll() is None:
            child.terminate()


def ensure_port_free(port: int, name: str) -> None:
    """启动前绑定检测回环端口，遇到其它进程时拒绝接管或杀死对方。"""
    with socket.socket() as connection:
        connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            connection.bind(("127.0.0.1", port))
        except OSError:
            raise LaunchError(f"{name} 端口 {port} 已被占用；请先停止原服务或修改配置。") from None


def check_sqlite(config) -> None:
    """检查已存在 SQLite 的完整性、外键、迁移版本及事务写入能力，不修改业务数据。"""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    if not config.database_path.is_file():
        raise LaunchError("SQLite 尚未初始化，请先运行 ./scripts/start-database.sh。")
    expected = set(ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_heads())
    try:
        uri = config.database_path.resolve().as_uri() + "?mode=rw"
        with sqlite3.connect(uri, uri=True, timeout=3) as connection:
            if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise LaunchError("SQLite 完整性检查失败，请从备份恢复后再启动。")
            if connection.execute("PRAGMA foreign_key_check").fetchone():
                raise LaunchError("SQLite 外键检查失败，请修复数据后再启动。")
            versions = {
                row[0] for row in connection.execute("SELECT version_num FROM alembic_version")
            }
            if versions != expected:
                raise LaunchError("SQLite 迁移版本不匹配，请先运行 ./scripts/start-database.sh。")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("CREATE TABLE __launcher_write_probe (id INTEGER)")
            connection.rollback()
    except sqlite3.Error:
        raise LaunchError("SQLite 无法读写或结构异常，请检查权限、迁移与数据库日志。") from None


def check_milvus(config) -> None:
    """以真实 gRPC 元数据请求检查 Milvus；不执行模型调用或修改 collection。"""
    from pymilvus import MilvusClient

    client = None
    try:
        client = MilvusClient(
            uri=config.milvus_uri,
            token=config.milvus_token.get_secret_value() if config.milvus_token else "",
            timeout=2,
        )
        client.list_collections(timeout=2)
    except Exception:  # noqa: BLE001 -- SDK 错误不得把 token 写到终端。
        raise LaunchError(
            "Milvus 无法连接或 gRPC 检查失败，请先运行 ./scripts/start-database.sh。"
        ) from None
    finally:
        if client is not None:
            client.close()


def check_databases(config) -> None:
    """应用启动前强制验证两种数据库，任一失败都不启动应用进程。"""
    check_sqlite(config)
    print("SQLite 自检通过（完整性、外键、迁移版本、事务读写）。")
    check_milvus(config)
    print("Milvus 自检通过（gRPC 元数据查询）。")


def wait_ready(name: str, probe, timeout: float = 30) -> None:
    """轮询服务实际就绪状态，进程提前退出或超时则由调用者回滚本次启动。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not is_running(name):
            raise LaunchError(f"{name} 提前退出，请查看 {LOG_DIR / (name + '.log')}。")
        try:
            probe()
            return
        except LaunchError:
            time.sleep(0.3)
    raise LaunchError(f"{name} 就绪检查超时，请查看 {LOG_DIR / (name + '.log')}。")


def check_http(url: str, api: bool = False) -> None:
    """确认 HTTP 就绪，API 还须返回健康状态；不只检查端口是否监听。"""
    import httpx

    try:
        response = httpx.get(url, timeout=2, trust_env=False)
        response.raise_for_status()
        if api and response.json().get("status") != "ok":
            raise ValueError("not healthy")
    except (httpx.HTTPError, ValueError):
        raise LaunchError("HTTP 服务尚未就绪。") from None


def node_executable() -> str:
    """选择现有 Node 20+，必要时使用 nvm 的已安装版本，不下载或修改默认版本。"""
    candidates = [shutil.which("node")]
    nvm_dir = Path(os.environ.get("NVM_DIR", str(Path.home() / ".nvm"))) / "versions" / "node"
    candidates.extend(str(path) for path in sorted(nvm_dir.glob("*/bin/node"), reverse=True))
    for candidate in candidates:
        if not candidate:
            continue
        try:
            result = subprocess.run(
                [candidate, "--version"], capture_output=True, text=True, check=True
            )
            if int(result.stdout.strip().lstrip("v").split(".")[0]) >= 20:
                return candidate
        except (OSError, ValueError, subprocess.CalledProcessError):
            continue
    raise LaunchError("需要 Node.js 20+；请安装后重试（可使用 nvm）。")


def migrate_database(config) -> None:
    """迁移前对既有数据库在线备份；迁移输出进入日志，失败不启动向量服务。"""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config.prepare_runtime_directories()
    expected = set(ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_heads())
    if config.database_path.exists():
        try:
            with sqlite3.connect(config.database_path) as source:
                if source.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    raise LaunchError("SQLite 完整性检查失败，拒绝执行迁移。")
                exists = source.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='alembic_version'"
                ).fetchone()
                versions = (
                    {row[0] for row in source.execute("SELECT version_num FROM alembic_version")}
                    if exists
                    else set()
                )
                if versions != expected:
                    folder = config.data_dir / "backups"
                    folder.mkdir(parents=True, exist_ok=True)
                    stamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d-%H%M%S")
                    backup = folder / f"before-migrate-{stamp}-{uuid4().hex[:8]}.sqlite3"
                    with sqlite3.connect(backup) as destination:
                        source.backup(destination)
                    backup.chmod(0o600)
                    print(f"迁移前备份：{backup}")
        except sqlite3.Error:
            raise LaunchError("SQLite 检查或备份失败，拒绝执行迁移。") from None
    with (LOG_DIR / "database-init.log").open("ab") as log:
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=ROOT,
            stdout=log,
            stderr=log,
            check=False,
        )
    if result.returncode:
        raise LaunchError(f"数据库迁移失败，请查看 {LOG_DIR / 'database-init.log'}。")
    check_sqlite(config)


def start_database() -> None:
    """初始化事实库并启动或验证托管 Lite，非托管端口占用明确拒绝。"""
    config = settings()
    parsed = urlparse(config.milvus_uri)
    if parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.port:
        raise LaunchError("本机数据库脚本仅支持回环 Milvus Lite URI。")
    if any(is_running(name) for name in APP_SERVICES):
        check_databases(config)
        print("应用正在运行，数据库已就绪，不执行在线迁移。")
        return
    running = is_running("milvus")
    if not running:
        ensure_port_free(parsed.port, "Milvus")
    migrate_database(config)
    if running:
        check_milvus(config)
        print("数据库已运行。")
        return
    try:
        spawn_service("milvus", [sys.executable, "-m", "deploy.milvus_lite"])
        wait_ready("milvus", lambda: check_milvus(config))
    except (Exception, KeyboardInterrupt):
        stop_service("milvus")
        raise
    print("数据库启动成功（SQLite 已迁移，Milvus Lite 已就绪）。")


def start_app() -> None:
    """数据库预检后依次启动 API、前端、worker；失败仅停止本次新增的服务。"""
    config = settings()
    check_databases(config)
    node = node_executable()
    vite = ROOT / "web" / "node_modules" / "vite" / "bin" / "vite.js"
    if not vite.is_file():
        npm = Path(node).parent / "npm"
        environment = dict(
            os.environ, PATH=f"{Path(node).parent}{os.pathsep}{os.environ.get('PATH', '')}"
        )
        with (LOG_DIR / "web-install.log").open("ab") as log:
            result = subprocess.run(
                [str(npm), "ci", "--no-audit", "--no-fund"],
                cwd=ROOT / "web",
                env=environment,
                stdout=log,
                stderr=log,
                check=False,
            )
        if result.returncode:
            raise LaunchError(f"前端依赖安装失败，请查看 {LOG_DIR / 'web-install.log'}。")
    api_url = f"http://127.0.0.1:{config.api_port}"
    web_url = f"http://127.0.0.1:{config.web_port}"
    commands = {
        "api": [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(config.api_port),
        ],
        "web": [
            node,
            str(vite),
            str(ROOT / "web"),
            "--host",
            "127.0.0.1",
            "--port",
            str(config.web_port),
            "--strictPort",
        ],
        "worker": [sys.executable, "-m", "app.worker.memory"],
        "archive-worker": [sys.executable, "-m", "app.worker.archive"],
    }
    for name, port in [("api", config.api_port), ("web", config.web_port)]:
        if not is_running(name):
            ensure_port_free(port, name)
    started = []
    try:
        for name in APP_SERVICES:
            if not is_running(name):
                started.append(name)
                environment = {"QZONE_MEMORY_API_PROXY_TARGET": api_url} if name == "web" else None
                spawn_service(name, commands[name], environment)
            if name == "api":
                wait_ready(
                    name, lambda: check_http(f"{api_url}{config.api_prefix}/health", api=True)
                )
            elif name == "web":
                wait_ready(name, lambda: check_http(web_url))
            else:
                # worker 无 HTTP 端口，持续存活且 supervisor 尚未退出即完成启动握手。
                time.sleep(0.5)
                if not is_running(name):
                    raise LaunchError(f"{name} 启动失败，请查看 {LOG_DIR / (name + '.log')}。")
    except (Exception, KeyboardInterrupt):
        for name in reversed(started):
            stop_service(name)
        raise
    print(f"应用已就绪：{web_url}\nAPI：{api_url}\n日志：{LOG_DIR}")


def stop_app() -> None:
    """按 worker、前端、API 的顺序停止应用，数据库继续运行。"""
    for name in reversed(APP_SERVICES):
        stop_service(name)


def stop_database() -> None:
    """有托管应用运行时拒绝停库；只关闭 Lite，SQLite 无常驻服务且不删除文件。"""
    if any(is_running(name) for name in APP_SERVICES):
        raise LaunchError("应用仍在运行，请先执行 ./scripts/stop-app.sh 再停止数据库。")
    stop_service("milvus")
    print("数据库服务已停止，SQLite、向量及媒体文件均保留。")


def main() -> int:
    """解析四个公开操作与内部 supervisor 命令，错误以固定提示和非零状态返回。"""
    os.chdir(ROOT)
    parser = argparse.ArgumentParser(description="Qzone Memory 本机一键启停")
    parser.add_argument(
        "action", choices=["start-database", "stop-database", "start-app", "stop-app", "supervise"]
    )
    parser.add_argument("name", nargs="?", choices=[*APP_SERVICES, "milvus"])
    parser.add_argument("nonce", nargs="?")
    arguments = parser.parse_args()
    if arguments.action == "supervise":
        if not arguments.name or not arguments.nonce or not arguments.nonce.isalnum():
            parser.error("supervisor 参数无效")
        return supervise(arguments.name, arguments.nonce)
    try:
        with operation_lock():
            if not process_birth(os.getpid()):
                raise LaunchError("无法验证进程身份，请在本机终端运行脚本。")
            {
                "start-database": start_database,
                "stop-database": stop_database,
                "start-app": start_app,
                "stop-app": stop_app,
            }[arguments.action]()
        return 0
    except LaunchError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except OSError:
        print("错误：本机进程操作或文件访问失败，请检查终端权限与 data/logs/。", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("操作已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
