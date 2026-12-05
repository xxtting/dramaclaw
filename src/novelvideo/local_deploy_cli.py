"""把本地部署能力挂到 ``novelvideo`` CLI 上。

新增命令：

- ``novelvideo deploy``      一键起本地开发环境（API + 前端）
- ``novelvideo dev-check``   只做环境体检，不启动服务
- ``novelvideo dev-stop``    停止由 deploy 启动的服务
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer

from novelvideo.local_deploy import (
    DeployConfig,
    check_tools,
    deploy,
    ensure_dotenv,
    load_dotenv,
    log,
    prepare_dirs,
    resolve_chat_backend,
    status,
    write_pids,
)

deploy_app = typer.Typer(
    name="deploy",
    help="本地开发环境部署（跨平台一键启动）",
    no_args_is_help=True,
)


def _resolve_root(root: Optional[str]) -> Path:
    """定位项目根目录：显式参数 > 向上查找 pyproject.toml > 当前目录。"""
    if root:
        return Path(root).resolve()
    here = Path.cwd().resolve()
    for candidate in [here, *here.parents]:
        if (candidate / "pyproject.toml").exists() and (candidate / "src").is_dir():
            return candidate
    # 从包安装位置反推：src/novelvideo/local_deploy_cli.py -> 上溯三层
    pkg = Path(__file__).resolve()
    guess = pkg.parents[2]
    if (guess / "pyproject.toml").exists():
        return guess
    return here


@deploy_app.command("run")
def deploy_run(
    root: Optional[str] = typer.Option(None, "--root", "-r", help="项目根目录（默认自动探测）"),
    data_root: Optional[str] = typer.Option(None, "--data-root", help="数据目录（默认 <root>/.local-data）"),
    api_port: int = typer.Option(8780, "--api-port", help="API 端口"),
    fe_port: int = typer.Option(5173, "--fe-port", help="前端端口"),
    host: str = typer.Option("127.0.0.1", "--host", help="监听地址"),
    reload: bool = typer.Option(True, "--reload/--no-reload", help="API 热重载"),
    skip_sync: bool = typer.Option(False, "--skip-sync/--sync", help="跳过 Python 依赖同步"),
    skip_frontend: bool = typer.Option(False, "--skip-frontend/--with-frontend", help="只启动后端"),
    build_canvas: bool = typer.Option(True, "--build-canvas/--no-build-canvas", help="构建 canvas bundle"),
    chat_backend: str = typer.Option("auto", "--chat-backend", help="聊天 Agent 后端：auto/codex/disabled"),
    open_browser: bool = typer.Option(False, "--open", help="启动后自动打开浏览器"),
    timeout: int = typer.Option(180, "--timeout", help="服务就绪等待秒数"),
) -> None:
    """一键启动本地开发环境（后端 API + React 前端）。"""
    project_root = _resolve_root(root)
    data = Path(data_root).resolve() if data_root else project_root / ".local-data"
    cfg = DeployConfig(
        root=project_root,
        data_root=data,
        api_port=api_port,
        fe_port=fe_port,
        host=host,
        reload=reload,
        skip_sync=skip_sync,
        skip_frontend=skip_frontend,
        build_canvas=build_canvas,
        chat_backend=chat_backend,
        open_browser=open_browser,
        timeout=timeout,
    )
    raise typer.Exit(deploy(cfg))


@deploy_app.command("check")
def deploy_check(
    root: Optional[str] = typer.Option(None, "--root", "-r", help="项目根目录"),
    data_root: Optional[str] = typer.Option(None, "--data-root", help="数据目录"),
    api_port: int = typer.Option(8780, "--api-port", help="API 端口"),
    fe_port: int = typer.Option(5173, "--fe-port", help="前端端口"),
    host: str = typer.Option("127.0.0.1", "--host", help="监听地址"),
) -> None:
    """环境体检：检查依赖、目录、端口占用与服务状态，不启动任何服务。"""
    project_root = _resolve_root(root)
    data = Path(data_root).resolve() if data_root else project_root / ".local-data"
    cfg = DeployConfig(root=project_root, data_root=data,
                       api_port=api_port, fe_port=fe_port, host=host)

    log("=" * 56)
    log("DramaClaw 本地部署体检")
    log("=" * 56)
    log(f"项目根目录: {cfg.root}")
    log(f"数据目录:   {cfg.data_root}")
    ok = check_tools()

    prepare_dirs(cfg)
    ensure_dotenv(cfg)
    env = cfg.env()
    load_dotenv(cfg, env)
    backend = resolve_chat_backend(cfg)
    log(f"聊天 Agent 后端: {backend}")

    from novelvideo.local_deploy import port_in_use
    for label, port in (("API", cfg.api_port), ("前端", cfg.fe_port)):
        if port_in_use(cfg.host, port):
            log(f"{label} 端口 {port} 已被占用（服务可能已在运行）", "warn")
        else:
            log(f"{label} 端口 {port} 空闲")

    st = status(cfg)
    log(f"API 运行中: {st['api']}    前端运行中: {st['frontend']}")
    log("=" * 56)
    if ok:
        log("环境就绪，可执行：novelvideo deploy run", "ok")
    raise typer.Exit(0 if ok else 2)


@deploy_app.command("stop")
def deploy_stop(
    root: Optional[str] = typer.Option(None, "--root", "-r", help="项目根目录"),
    data_root: Optional[str] = typer.Option(None, "--data-root", help="数据目录"),
) -> None:
    """停止由 deploy 启动的本地服务。"""
    import os
    import signal
    import subprocess

    project_root = _resolve_root(root)
    data = Path(data_root).resolve() if data_root else project_root / ".local-data"
    pid_file = data / "logs" / "pids.json"
    if not pid_file.exists():
        log("未找到 pids.json，可能没有正在运行的服务。", "warn")
        raise typer.Exit(1)

    info = json.loads(pid_file.read_text(encoding="utf-8"))
    for key in ("api", "frontend"):
        pid = info.get(key)
        if not pid:
            continue
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        log(f"已停止 {key} (pid={pid})", "ok")
    pid_file.unlink(missing_ok=True)
    log("全部服务已停止", "ok")
