"""跨平台本地部署工具（开发模式）。

为 DramaClaw / SuperTale CE 提供一条在任意平台（Windows / macOS / Linux）
都能跑通的"一键起本地开发环境"路径。相比仓库里的 ``scripts/start-ce.sh``：

- 不依赖 bash / curl / kill -0 等 shell 专有工具，Windows 原生可用
- 依赖检查、目录准备、健康探测、进程生命周期管理全部内建
- 自动跳过当前平台不可用的可选组件（Windows 上没有 Codex 官方包）
- 端口占用自动探测并给出可读诊断

设计目标：**新人 clone 下来跑一条命令就能开发**，不需要读文档猜环境变量。

模块结构
--------

============================  ==========================================
段落                          职责
============================  ==========================================
``DeployConfig``              一次部署的全部参数与派生路径、环境变量
基础工具                      日志、可执行文件解析、端口探测、健康等待
环境检查                      必需/可选工具体检、聊天后端决策
依赖准备                      ``uv sync``、``pnpm install``、canvas 构建
服务启动                      API 与前端子进程的拉起与日志落盘
进程管理                      停止、端口监听者定位、孤儿进程清理
主流程                        内联部署 / 派生独立进程部署
============================  ==========================================

关键约束
--------

1. **端口判定用 bind，不用 connect**。进程退出后残留的僵尸 socket 仍会
   接受连接，用 connect 会误判端口被占用，让部署无谓顺延端口。
2. **只清理孤儿进程**。父进程已死而自己还在跑的才是残留；父进程仍存活的
   属于另一个正常运行中的实例，不能误杀，那种情况靠端口顺延处理。
3. **主动停止用标记文件判定**，不能用 "pids.json 不存在"——服务尚未写盘时
   它同样不存在。
4. **上层接管 stdout 时派生独立进程**。``uv run`` / CI 会接管子进程输出，
   前端工具链在那种管道下会卡住不监听端口。
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

IS_WINDOWS = sys.platform == "win32"

# 依赖的工具：(可执行名, 安装提示, 是否必需)
REQUIRED_TOOLS: list[tuple[str, str, bool]] = [
    ("uv", "https://docs.astral.sh/uv/  (pip install uv / winget install astral-sh.uv)", True),
    ("node", "https://nodejs.org/", True),
    ("pnpm", "npm install -g pnpm  (或 corepack enable && corepack prepare pnpm@11.5.0 --activate)", True),
]

# 可选工具：缺失只提示，不阻断
OPTIONAL_TOOLS: list[tuple[str, str]] = [
    ("ffmpeg", "https://ffmpeg.org/download.html  — 视频/音频合成需要"),
    ("git", "https://git-scm.com/downloads"),
]


@dataclass
class DeployConfig:
    """一次本地部署的全部参数。"""

    root: Path
    data_root: Path
    api_port: int = 8780
    fe_port: int = 5173
    host: str = "127.0.0.1"
    reload: bool = True
    skip_sync: bool = False
    skip_frontend: bool = False
    build_canvas: bool = True
    chat_backend: str = "auto"
    open_browser: bool = False
    timeout: int = 180
    log_dir: Path = field(init=False)

    def __post_init__(self) -> None:
        """把 root / data_root 规整为绝对路径，并派生日志目录。

        绝对化是必须的：部署流程会在多个工作目录下派生子进程，相对路径
        在子进程里会解析到别处，导致状态目录和日志散落。
        """
        self.root = Path(self.root).resolve()
        self.data_root = Path(self.data_root).resolve()
        self.log_dir = self.data_root / "logs"

    @property
    def api_url(self) -> str:
        """后端 API 的基地址（不带尾斜杠）。"""
        return f"http://{self.host}:{self.api_port}"

    @property
    def fe_url(self) -> str:
        """前端 dev server 的基地址（不带尾斜杠）。"""
        return f"http://{self.host}:{self.fe_port}"

    @property
    def state_dir(self) -> Path:
        """SQLite 状态库目录（Cognee / 剧本 / 身份等持久化数据）。"""
        return self.data_root / "state"

    @property
    def output_dir(self) -> Path:
        """生成物输出目录（图片、视频、音频、剧本导出等）。"""
        return self.data_root / "output"

    @property
    def runtime_dir(self) -> Path:
        """运行时临时目录（锁文件、任务中间态、缓存）。"""
        return self.data_root / "runtime"

    def env(self) -> dict[str, str]:
        """构造子进程环境变量。"""
        env = dict(os.environ)
        env.update(
            {
                "ST_EDITION": "ce",
                "ST_CONTROL_PLANE_DSN": "",
                "ST_REDIS_URL": "",
                "ST_CELERY_BROKER_URL": "",
                "ST_CELERY_RESULT_BACKEND": "",
                "NOVELVIDEO_API_HOST": self.host,
                "NOVELVIDEO_API_PORT": str(self.api_port),
                "NOVELVIDEO_API_URL": self.api_url,
                "DRAMACLAW_API_URL": self.api_url,
                "SUPERTALE_API_URL": self.api_url,
                "NOVELVIDEO_DATA_ROOT": str(self.data_root),
                "NOVELVIDEO_STATE_DIR": str(self.state_dir),
                "NOVELVIDEO_OUTPUT_DIR": str(self.output_dir),
                "NOVELVIDEO_RUNTIME_DIR": str(self.runtime_dir),
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUTF8": "1",
            }
        )
        # 某些 IDE / 工具链通过 NODE_OPTIONS 注入文件操作钩子，会干扰
        # Vite 的文件监听与依赖预构建。本地部署不应携带这类注入。
        env.pop("NODE_OPTIONS", None)
        # Windows 下 uv 缓存与硬链接
        env.setdefault("UV_LINK_MODE", "copy")
        env.setdefault("UV_PYTHON", "3.12")
        if IS_WINDOWS:
            env["PYTHONUTF8"] = "1"
        # pnpm / npm 的缓存与全局目录：优先复用调用方已配置的路径
        pnpm_home = env.get("PNPM_HOME")
        if pnpm_home:
            env.setdefault("npm_config_cache",
                           str(Path(pnpm_home).parent / ".npmcache"))
        if not env.get("PATH"):
            # 极端情况下 PATH 缺失，回退到常见安装位置
            env["PATH"] = os.pathsep.join([
                r"C:\Windows\System32", r"C:\Windows",
                r"C:\Program Files\Git\cmd",
                str(Path.home() / "AppData/Roaming/npm"),
            ])
        return env


# --------------------------------------------------------------------------
# 基础工具
# --------------------------------------------------------------------------


def log(msg: str, level: str = "info") -> None:
    """统一的部署日志输出。

    等级决定前缀：``info`` 无前缀，``warn``/``error``/``ok`` 各带中文标记。
    强制 flush 是为了在管道/重定向场景下也能实时看到进度。
    """
    prefix = {"info": "", "warn": "[警告] ", "error": "[错误] ", "ok": "[完成] "}.get(level, "")
    print(f"{prefix}{msg}", flush=True)


def which(name: str) -> Optional[str]:
    """在当前 PATH 中查找可执行文件；找不到返回 None。

    刻意不用 ``shutil.which`` 的缓存版本语义，这里只是一层薄封装，
    便于测试打桩替换。
    """
    return shutil.which(name)


def env_has_node_runtime(env: dict[str, str]) -> bool:
    """判断环境变量里能否找到 Node.js 运行时。

    前端工具链（vite / pnpm）都依赖 node，缺失时应给出明确提示，
    而不是让服务静默启动失败。
    """
    path_value = env.get("PATH", "")
    if not path_value:
        return False
    sep = os.pathsep
    for entry in path_value.split(sep):
        if not entry:
            continue
        if os.path.isfile(os.path.join(entry, "node.exe")) or \
           os.path.isfile(os.path.join(entry, "node")):
            return True
    return bool(shutil.which("node"))


def resolve_cmd(cmd: list[str]) -> tuple[list[str], bool]:
    """把命令名解析为可直接 exec 的形式。

    返回 ``(argv, needs_shell)``。

    Windows 上的 pnpm / npm 之类通常以 ``.CMD`` 批处理分发，直接 exec 会失败。
    优先走 ``node <pkg>/bin/<name>.mjs`` 这条路径——它既绕开 shell，又不依赖
    批处理环境变量；只有在找不到 JS 入口时才退回真实可执行文件 / shell。
    """
    if not cmd:
        return cmd, False
    head = cmd[0]
    if os.path.isabs(head) or ("/" in head or "\\" in head):
        return cmd, False

    resolved = shutil.which(head)
    if not resolved and IS_WINDOWS:
        for ext in (".CMD", ".EXE", ".BAT"):
            candidate = shutil.which(head + ext)
            if candidate:
                resolved = candidate
                break
    if not resolved:
        return cmd, False

    if IS_WINDOWS:
        # 1) node <pkg>/bin/<name>.mjs —— 最稳，不依赖 shell
        node_exe = shutil.which("node")
        mjs = _find_js_entry(resolved, head)
        if node_exe and mjs:
            return [node_exe, str(mjs), *cmd[1:]], False
        # 2) 批处理代理的真实 exe
        if resolved.upper().endswith((".CMD", ".BAT")):
            exe = _extract_batch_exe(resolved)
            if exe:
                return [exe, *cmd[1:]], False
            return [resolved, *cmd[1:]], True

    return [resolved, *cmd[1:]], False


def _find_js_entry(shim_path: str, name: str) -> Optional[Path]:
    """定位 pnpm / npm 这类工具的 JS 入口（bin/<name>.mjs）。"""
    base = Path(shim_path).parent
    candidates = [
        base / "node_modules" / name / "bin" / f"{name}.mjs",
        base / "node_modules" / name / "bin" / f"{name}.cjs",
        base / "node_modules" / name / "bin" / f"{name}-cjs",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    # 全局安装目录（如 %APPDATA%/npm/node_modules/...）
    for parent in base.parents:
        cand = parent / "node_modules" / name / "bin" / f"{name}.mjs"
        if cand.is_file():
            return cand
    return None


def _extract_batch_exe(batch_path: str) -> Optional[str]:
    """从 .CMD 批处理里找出它真正执行的 exe 路径。

    典型形态（pnpm.CMD）::

        SET dp0=%~dp0
        "%dp0%\\node_modules\\pnpm\\pnpm.exe"   %*

    其中 ``%~dp0`` 表示脚本自身目录，需要先做变量替换再展开路径。
    """
    try:
        text = Path(batch_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    base_dir = Path(batch_path).parent
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith(("@", ":", "rem ", "REM ")):
            continue
        for token in line.split():
            token = token.strip('"').strip("'")
            if not token.lower().endswith(".exe"):
                continue
            # 展开 %~dp0 / %dp0% 之类的批处理变量
            expanded = token.replace("%~dp0", str(base_dir)).replace("%dp0%", str(base_dir))
            expanded = expanded.replace("%~dp0%", str(base_dir)).replace("%dp0", str(base_dir))
            if "%" in expanded:
                continue
            candidate = Path(expanded)
            if not candidate.is_absolute():
                candidate = base_dir / expanded.lstrip("\\/")
            if candidate.is_file():
                return str(candidate)
    return None


def port_in_use(host: str, port: int) -> bool:
    """检测端口是否已被占用。

    注意：不能用 connect 探测——进程退出后残留的僵尸 socket 仍会接受连接，
    造成"端口被占用"的误判，进而让部署顺延到用不上的端口。这里改为
    **尝试 bind**：只有 bind 失败才说明端口真的被占用。
    """
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
        return False
    except OSError:
        return True
    finally:
        try:
            sock.close()
        except OSError:
            pass


def find_free_port(host: str, preferred: int, tries: int = 20) -> int:
    """从 preferred 开始找一个空闲端口。"""
    for offset in range(tries):
        candidate = preferred + offset
        if not port_in_use(host, candidate):
            return candidate
    raise RuntimeError(f"从 {preferred} 起 {tries} 个端口都被占用，请用 --api-port/--fe-port 指定")


def http_ok(url: str, timeout: float = 2.0) -> bool:
    """探测 HTTP 服务是否可达。

    只要能收到 HTTP 响应就认为服务在（4xx 也算），因为不同健康检查端点
    的状态码可能不同。端口是否被占用由 ``port_in_use`` 用 bind 语义判断，
    两者职责分开。
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return 200 <= resp.status < 500
    except urllib.error.HTTPError:
        return True  # 4xx 说明服务在，只是路由不对
    except Exception:
        return False


def wait_ready(url: str, proc: Optional[subprocess.Popen], timeout: int,
               label: str) -> bool:
    """轮询等待服务就绪；若进程提前退出则立即失败。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            log(f"{label} 进程已退出（code={proc.returncode}）", "error")
            return False
        if http_ok(url):
            return True
        time.sleep(1.0)
    return False


def run_step(cmd: list[str], cwd: Path, env: dict[str, str], label: str,
             timeout: int = 900) -> bool:
    """执行一步带日志的命令。"""
    log(f"{label} ...")
    argv, use_shell = resolve_cmd(cmd)
    try:
        proc = subprocess.run(
            argv, cwd=str(cwd), env=env, timeout=timeout, shell=use_shell,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace",
        )
    except subprocess.TimeoutExpired:
        log(f"{label} 超时（>{timeout}s）", "error")
        return False
    except FileNotFoundError:
        log(f"{label} 失败：找不到可执行文件 {cmd[0]}", "error")
        return False
    if proc.returncode != 0:
        log(f"{label} 失败（code={proc.returncode}）", "error")
        tail = (proc.stdout or "").strip().splitlines()[-25:]
        for line in tail:
            print("    " + line)
        return False
    log(f"{label} 完成", "ok")
    return True


# --------------------------------------------------------------------------
# 环境检查
# --------------------------------------------------------------------------


def check_tools(strict: bool = True) -> bool:
    """检查必需工具是否存在。"""
    ok = True
    log("检查运行环境 ...")
    for name, hint, required in REQUIRED_TOOLS:
        path = which(name)
        if path:
            log(f"  [ok] {name} -> {path}")
        elif required and strict:
            log(f"  [缺失] {name} —— 请先安装：{hint}", "error")
            ok = False
        else:
            log(f"  [缺失] {name}（可选）—— {hint}", "warn")
    for name, hint in OPTIONAL_TOOLS:
        if which(name):
            log(f"  [ok] {name}")
        else:
            log(f"  [缺失] {name}（可选）—— {hint}", "warn")
    if not env_has_node_runtime(dict(os.environ)):
        log("  [缺失] Node.js 运行时不在 PATH 中，前端无法启动", "warn")
    return ok


def resolve_chat_backend(cfg: DeployConfig) -> str:
    """决定聊天 Agent 后端。Windows 上 Codex 无官方包，自动降级。"""
    requested = (cfg.chat_backend or "auto").lower()
    if requested == "auto":
        requested = os.environ.get("DRAMACLAW_CHAT_BACKEND", "codex").lower()
    if requested != "codex":
        return requested
    # Codex 官方仅发布 macOS/Linux；Windows 上降级为禁用
    if IS_WINDOWS:
        log("当前平台为 Windows，Codex 无官方发行包，聊天 Agent 后端自动禁用。"
            "其余流水线功能不受影响。", "warn")
        return "disabled"
    return "codex"


# --------------------------------------------------------------------------
# 依赖准备
# --------------------------------------------------------------------------


def ensure_python_env(cfg: DeployConfig, env: dict[str, str]) -> bool:
    """uv sync --group dev（含 Windows 需要的 long-paths 处理）。"""
    if cfg.skip_sync:
        log("跳过 Python 依赖同步（--skip-sync）")
        return True
    cmd = ["uv", "sync", "--group", "dev"]
    if not run_step(cmd, cfg.root, env, "同步 Python 依赖 (uv sync --group dev)"):
        return False
    return True


def _canvas_build_command(cfg: DeployConfig) -> list[str]:
    """构造构建服务端 canvas bundle 的命令。

    与前端 dev server 一样，优先直接调用本地 vite，绕开 pnpm。
    """
    frontend = cfg.root / "frontend"
    node_exe = shutil.which("node")
    vite_js = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    config = frontend / "vite.canvas-server.config.ts"
    if node_exe and vite_js.is_file() and config.is_file():
        return [node_exe, str(vite_js), "build", "-c", str(config)]
    return ["pnpm", "run", "build:canvas-server"]


def ensure_frontend_env(cfg: DeployConfig, env: dict[str, str]) -> bool:
    """pnpm install + 构建服务端 canvas bundle。"""
    frontend = cfg.root / "frontend"
    if cfg.skip_frontend:
        log("跳过前端准备（--skip-frontend）")
        return True
    if not (frontend / "node_modules").exists():
        if not run_step(["pnpm", "install"], frontend, env, "安装前端依赖 (pnpm install)"):
            return False
    if cfg.build_canvas:
        # canvas bundle 构建失败不致命：仅影响画布创作功能
        if not run_step(_canvas_build_command(cfg), frontend, env,
                        "构建服务端 canvas bundle", timeout=600):
            log("canvas bundle 构建失败，画布创作功能将不可用，其余功能正常。", "warn")
    return True


def prepare_dirs(cfg: DeployConfig) -> None:
    """创建部署所需的数据目录（幂等）。

    一次性建齐 data_root / state / output / runtime / logs，避免后续
    各模块首次写入时因目录缺失而失败。
    """
    for d in (cfg.data_root, cfg.state_dir, cfg.output_dir, cfg.runtime_dir, cfg.log_dir):
        d.mkdir(parents=True, exist_ok=True)


def ensure_dotenv(cfg: DeployConfig) -> None:
    """从 .env.example 生成 .env（若不存在）。"""
    env_file = cfg.root / ".env"
    example = cfg.root / ".env.example"
    if not env_file.exists() and example.exists():
        shutil.copyfile(example, env_file)
        log("已从 .env.example 生成 .env")
    if env_file.exists():
        log(f"使用配置文件 {env_file}")


def load_dotenv(cfg: DeployConfig, env: dict[str, str]) -> None:
    """把 .env 读进环境变量（不覆盖已存在的值）。

    ``PATH`` / ``PATHLEN`` 等系统变量必须保留系统值：``.env`` 里若带了
    截断的 PATH，会导致 pnpm / node 等子进程找不到解释器。
    """
    env_file = cfg.root / ".env"
    if not env_file.exists():
        return
    protected = {"PATH", "PATHLEN", "PATHEXT", "HOME", "USERPROFILE",
                 "SYSTEMROOT", "WINDIR", "TEMP", "TMP"}
    for raw in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key:
            continue
        if key in protected:
            continue
        if key not in env:
            env[key] = value


# --------------------------------------------------------------------------
# 服务启动
# --------------------------------------------------------------------------


def _spawn(cmd: list[str], cwd: Path, env: dict[str, str], log_file: Path,
           label: str) -> Optional[subprocess.Popen]:
    """启动一个后台服务进程，输出写入日志文件。

    Windows 上 ``.CMD`` 批处理必须经 shell 启动，而 shell=True 时把 stdout
    直接指向文件句柄在部分环境下会丢失输出（表现为日志空白）。因此统一用
    管道中转，再由后台线程把内容落盘。

    另外，当本进程本身是被 ``uv run`` 之类包装启动时，它的 stdout 可能
    已被上层接管；此时再开管道会拿到空的 stdout，服务会静默卡住。因此
    直接让子进程以文件句柄作为 stdout（DETACHED + 独立进程组）。
    """
    argv, use_shell = resolve_cmd(cmd)
    log(f"{label} (日志: {log_file})")
    if os.environ.get("DRAMACLAW_DEPLOY_VERBOSE"):
        log(f"  argv={argv} shell={use_shell}")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handle = log_file.open("a", encoding="utf-8", errors="replace")
    # 输出直接落到文件句柄：上层若已接管 stdout，再开管道会断链
    direct = os.environ.get("DRAMACLAW_DEPLOY_DETACHED") == "1"
    try:
        if IS_WINDOWS:
            proc = subprocess.Popen(
                argv, cwd=str(cwd), env=env, shell=use_shell,
                stdout=handle if direct else subprocess.PIPE,
                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        else:
            proc = subprocess.Popen(
                argv, cwd=str(cwd), env=env, shell=use_shell,
                stdout=handle if direct else subprocess.PIPE,
                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                start_new_session=True,
            )
    except FileNotFoundError:
        handle.close()
        log(f"{label} 失败：找不到可执行文件 {cmd[0]}", "error")
        return None

    if not direct:
        def _pump() -> None:
            """把子进程输出持续写入日志文件。"""
            try:
                assert proc.stdout is not None
                for raw in iter(lambda: proc.stdout.readline(), b""):
                    if not raw:
                        break
                    handle.write(raw.decode("utf-8", "replace"))
                    handle.flush()
            except Exception:
                pass

        threading.Thread(target=_pump, daemon=True).start()
    return proc


def _api_command(cfg: DeployConfig, env: dict[str, str]) -> list[str]:
    """构造启动 API 的命令。

    优先直接用当前解释器跑 ``novelvideo.cli``，避免再套一层 ``uv run``：
    多一层包装会让 uv 接管子进程 stdout，导致前端的日志管道拿不到输出，
    表现为前端进程存在但端口不监听。
    """
    cmd = [sys.executable, "-m", "novelvideo.cli", "api",
           "--host", cfg.host, "--port", str(cfg.api_port)]
    if cfg.reload:
        cmd.append("--reload")
    return cmd


def start_api(cfg: DeployConfig, env: dict[str, str]) -> Optional[subprocess.Popen]:
    """启动后端 API 服务进程。

    返回 Popen 句柄供后续等待就绪与停止使用；启动失败返回 None。
    """
    cmd = _api_command(cfg, env)
    proc = _spawn(cmd, cfg.root, env, cfg.log_dir / "api.log",
                  f"启动 API -> {cfg.api_url}")
    if proc:
        log(f"启动 API -> {cfg.api_url}  (pid={proc.pid})")
    return proc


def _vite_command(cfg: DeployConfig) -> list[str]:
    """构造启动前端 dev server 的命令。

    优先直接调用 node_modules 里的 vite 入口，绕开 pnpm：
    pnpm 在部分环境（被上层包装、PATH 被精简等）下会静默挂起，
    而直接跑 vite 更短更稳。若找不到本地 vite，再退回 pnpm dev。
    """
    frontend = cfg.root / "frontend"
    node_exe = shutil.which("node")
    vite_js = frontend / "node_modules" / "vite" / "bin" / "vite.js"
    if node_exe and vite_js.is_file():
        return [node_exe, str(vite_js), "--host", cfg.host,
                "--port", str(cfg.fe_port)]
    # 退回 pnpm
    return ["pnpm", "dev", "--host", cfg.host, "--port", str(cfg.fe_port)]


def start_frontend(cfg: DeployConfig, env: dict[str, str]) -> Optional[subprocess.Popen]:
    """启动前端 dev server 进程。

    前端代理必须指向 API 的**实际**端口——端口被占用时部署流程会顺延，
    所以这里用 cfg 顺延后的值构造 ``VITE_API_URL``，而不是默认值。
    """
    frontend = cfg.root / "frontend"
    fe_env = dict(env)
    # API 端口可能因占用被顺延，前端代理必须指向实际端口
    fe_env["VITE_API_URL"] = cfg.api_url
    fe_env["VITE_API_PORT"] = str(cfg.api_port)
    # 某些 IDE / 工具链会通过 NODE_OPTIONS 注入文件操作钩子（--require ...），
    # 这些钩子会干扰 Vite 的依赖预构建与文件监听，导致进程存活但端口不监听。
    # 部署到用户本机时不应携带这类注入，因此在子进程环境里移除。
    fe_env.pop("NODE_OPTIONS", None)
    cmd = _vite_command(cfg)
    proc = _spawn(cmd, frontend, fe_env, cfg.log_dir / "frontend.log",
                  f"启动前端 -> {cfg.fe_url}")
    if proc:
        log(f"启动前端 -> {cfg.fe_url}  (pid={proc.pid})")
    return proc


def stop_processes(procs: Iterable[Optional[subprocess.Popen]]) -> None:
    """停止一批子进程（跳过 None 与已退出的进程）。

    Windows 用 ``taskkill /T`` 连同子孙进程一起结束；其它平台先 SIGTERM，
    10 秒未退出再 SIGKILL。任何异常都吞掉——停止流程不应因单个进程
    失败而中断。
    """
    for proc in procs:
        if proc is None or proc.poll() is not None:
            continue
        try:
            if IS_WINDOWS:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                               capture_output=True)
            else:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
        except Exception:
            pass


def stop_all(cfg: DeployConfig) -> int:
    """停止本项目的全部服务实例（含历史残留的孤儿进程）。"""
    stopped = 0
    pid_file = cfg.log_dir / "pids.json"
    # 先写停止标记再杀进程：守护循环据此判断"这是主动停止"而非崩溃
    stop_flag = cfg.log_dir / "stop.requested"
    try:
        stop_flag.parent.mkdir(parents=True, exist_ok=True)
        stop_flag.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass
    if pid_file.exists():
        try:
            info = json.loads(pid_file.read_text(encoding="utf-8"))
        except Exception:
            info = {}
        for key in ("api", "frontend"):
            pid = info.get(key)
            if pid and _kill_tree(int(pid)):
                log(f"已停止 {key} (pid={pid})", "ok")
                stopped += 1
        pid_file.unlink(missing_ok=True)
    for pid, _cmd in _find_orphan_processes(cfg.root):
        if _kill_tree(pid):
            log(f"已停止残留进程 (pid={pid})", "ok")
            stopped += 1
    if not stopped:
        log("没有正在运行的服务", "warn")
    else:
        log("全部服务已停止", "ok")
    return stopped


def kill_port_listener(host: str, port: int) -> bool:
    """杀掉占用指定端口的进程。返回是否真的杀了东西。

    Windows 上优先用 ``netstat`` 拿 PID（不依赖 WMI 枚举，不会被权限或
    会话边界过滤掉），再 ``taskkill /T`` 连同子进程一起结束。
    """
    if not IS_WINDOWS:
        return False
    pids = _pids_listening_on(port)
    killed = False
    for pid in pids:
        if _kill_tree(pid):
            killed = True
        else:
            # 进程本身已消失（父进程退出留下的记录），清理其孤儿子进程
            orphans = _kill_orphans_of(pid)
            if orphans:
                killed = True
                # 孤儿子进程被杀后端口会释放，稍后再确认一次
                time.sleep(0.5)
                for orphan in orphans:
                    _kill_orphans_of(orphan)
    if not killed:
        # 退路：用 PowerShell 按连接对象定位
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-NetTCPConnection -LocalPort {port} -State Listen "
                 f"-ErrorAction SilentlyContinue).OwningProcess | "
                 f"ForEach-Object {{ Stop-Process -Id $_ -Force "
                 f"-ErrorAction SilentlyContinue }}"],
                capture_output=True, text=True, timeout=30,
            )
            killed = bool(result.stdout and result.stdout.strip())
        except Exception:
            pass
    return killed


def _pids_listening_on(port: int) -> list[int]:
    """返回监听指定端口的所有进程 PID（跨会话可见）。

    同时把监听进程的**父进程**也纳入候选：uvicorn --reload 的 worker
    才是真正持有 socket 的进程，而 netstat 有时只报父进程。
    """
    pids: list[int] = []
    if IS_WINDOWS:
        try:
            result = subprocess.run(["netstat", "-ano"], capture_output=True,
                                    text=True, timeout=30, errors="replace")
            for line in (result.stdout or "").splitlines():
                if f":{port} " not in line or "LISTENING" not in line:
                    continue
                parts = line.split()
                if parts and parts[-1].isdigit():
                    pid = int(parts[-1])
                    if pid and pid not in pids:
                        pids.append(pid)
        except Exception:
            pass
    # 补充父进程与子孙进程
    extra: list[int] = []
    for pid in list(pids):
        extra.extend(_related_pids(pid))
    for pid in extra:
        if pid not in pids:
            pids.append(pid)
    return pids


def _related_pids(pid: int) -> list[int]:
    """返回与 pid 有父子关系的其他进程 PID。"""
    related: list[int] = []
    try:
        if IS_WINDOWS:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}'; "
                 f"if ($p) {{ $p.ParentProcessId }}; "
                 f"Get-CimInstance Win32_Process | "
                 f"Where-Object {{ $_.ParentProcessId -eq {pid} }} | "
                 f"ForEach-Object {{ $_.ProcessId }}"],
                capture_output=True, text=True, timeout=45,
            )
            for line in (result.stdout or "").splitlines():
                line = line.strip()
                if line.isdigit():
                    related.append(int(line))
        else:
            result = subprocess.run(["ps", "-eo", "pid,ppid"], capture_output=True,
                                    text=True, timeout=30)
            for line in (result.stdout or "").splitlines()[1:]:
                parts = line.split()
                if len(parts) == 2 and parts[1].isdigit():
                    if int(parts[1]) == pid:
                        related.append(int(parts[0]))
                    elif int(parts[0]) == pid:
                        related.append(int(parts[1]))
    except Exception:
        pass
    return related


def cleanup_stale(cfg: DeployConfig) -> None:
    """清理上一次部署留下的残留进程。

    上次若被强杀（Ctrl+C / 任务管理器），vite / uvicorn 的子进程会变成
    孤儿并继续占着端口，导致新实例起不来。

    **只清理孤儿**：父进程已死、自己还在跑的进程属于残留，可以安全终止；
    父进程仍存活的进程是另一个**正常运行中**的实例，不能误杀——那种情况
    由部署流程顺延端口来处理。
    """
    killed: list[str] = []

    # 1) pids.json 记录的进程（当前 data_root 自己的实例）
    pid_file = cfg.log_dir / "pids.json"
    if pid_file.exists():
        try:
            info = json.loads(pid_file.read_text(encoding="utf-8"))
        except Exception:
            info = {}
        for key in ("api", "frontend"):
            pid = info.get(key)
            if not pid:
                continue
            if _kill_tree(int(pid)):
                killed.append(f"{key}(pid={pid})")
        pid_file.unlink(missing_ok=True)

    # 2) 找孤儿进程（父进程已死、自己还在跑）
    for pid, _cmd in _find_orphan_processes(cfg.root):
        if _kill_tree(pid):
            killed.append(f"孤儿进程({pid})")

    if killed:
        log(f"已清理残留: {', '.join(killed)}")
        time.sleep(2)


def _find_orphan_processes(scope: Optional[Path] = None) -> list[tuple[int, str]]:
    """查找父进程已死、自己却还在运行的孤儿进程。

    上一轮部署被强杀时，uvicorn / vite 的子进程会变成孤儿并继续持有
    监听端口。反过来，若父进程还活着，说明那是另一个**正常运行中**的
    实例，不应误杀——那种情况应改为顺延端口。
    """
    live_pids: set[int] = set()
    try:
        if IS_WINDOWS:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-CimInstance Win32_Process).ProcessId"],
                capture_output=True, text=True, timeout=45,
            )
            for line in (result.stdout or "").splitlines():
                line = line.strip()
                if line.isdigit():
                    live_pids.add(int(line))
        else:
            result = subprocess.run(["ps", "-eo", "pid"], capture_output=True,
                                    text=True, timeout=30)
            for line in (result.stdout or "").splitlines()[1:]:
                line = line.strip()
                if line.isdigit():
                    live_pids.add(int(line))
    except Exception:
        live_pids = set()

    orphans: list[tuple[int, str]] = []
    for pid, parent, cmd in _find_dramaclaw_processes_with_parent(scope):
        if parent and parent not in live_pids:
            orphans.append((pid, cmd))
    return orphans


def _find_dramaclaw_processes_with_parent(
    scope: Optional[Path] = None,
) -> list[tuple[int, int, str]]:
    """返回 (pid, parent_pid, 命令行) 三元组列表。"""
    markers = ("novelvideo.cli api", "novelvideo.api.app", "vite.js",
               "vite/bin/vite", "pnpm.mjs")
    found: list[tuple[int, int, str]] = []
    try:
        if IS_WINDOWS:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | "
                 "Where-Object { $_.CommandLine -like '*novelvideo.cli api*' "
                 "-or $_.CommandLine -like '*vite*bin*vite.js*' "
                 "-or $_.CommandName -like '*pnpm.mjs*dev*' } | "
                 "ForEach-Object { \"$($_.ProcessId)`t$($_.ParentProcessId)`t"
                 "$($_.CommandLine)\" }"],
                capture_output=True, text=True, timeout=45,
            )
            for line in (result.stdout or "").splitlines():
                parts = line.split("\t")
                if len(parts) < 3 or not parts[0].strip().isdigit():
                    continue
                pid = int(parts[0].strip())
                parent = int(parts[1].strip()) if parts[1].strip().isdigit() else 0
                found.append((pid, parent, parts[2]))
        else:
            result = subprocess.run(["ps", "-eo", "pid,ppid,args"],
                                    capture_output=True, text=True, timeout=30)
            for line in (result.stdout or "").splitlines()[1:]:
                parts = line.strip().split(None, 2)
                if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
                    cmd = parts[2]
                    if any(m in cmd for m in markers):
                        found.append((int(parts[0]), int(parts[1]), cmd))
    except Exception:
        return found
    me = os.getpid()
    result_triples = [t for t in found if t[0] != me]
    if scope is not None:
        needle = str(Path(scope)).replace("\\", "/").lower()
        result_triples = [
            t for t in result_triples
            if needle in t[2].replace("\\", "/").lower()
        ]
    return result_triples


def _kill_tree(pid: int) -> bool:
    """终止进程及其子进程树。"""
    try:
        if IS_WINDOWS:
            result = subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True, timeout=30,
            )
            return result.returncode == 0
        os.kill(pid, signal.SIGTERM)
        return True
    except Exception:
        return False


def _kill_orphans_of(pid: int) -> list[int]:
    """杀掉父进程已退出、但自身仍在运行的孤儿子进程。

    uvicorn --reload 会 fork 一个 worker 子进程；父进程被强杀后，worker
    会变成孤儿并继续持有监听端口，导致端口永远"被占用"却找不到进程。
    """
    killed: list[int] = []
    try:
        if IS_WINDOWS:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"Get-CimInstance Win32_Process | "
                 f"Where-Object {{ $_.ParentProcessId -eq {pid} }} | "
                 f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force "
                 f"-ErrorAction SilentlyContinue; $_.ProcessId }}"],
                capture_output=True, text=True, timeout=45,
            )
            for line in (result.stdout or "").splitlines():
                line = line.strip()
                if line.isdigit():
                    killed.append(int(line))
        else:
            result = subprocess.run(["ps", "-eo", "pid,ppid"], capture_output=True,
                                    text=True, timeout=30)
            for line in (result.stdout or "").splitlines()[1:]:
                parts = line.split()
                if len(parts) == 2 and parts[1].isdigit() and int(parts[1]) == pid:
                    child = int(parts[0])
                    try:
                        os.kill(child, signal.SIGTERM)
                        killed.append(child)
                    except Exception:
                        pass
    except Exception:
        pass
    return killed


def write_pids(cfg: DeployConfig, api: Optional[subprocess.Popen],
               fe: Optional[subprocess.Popen]) -> None:
    """把本次部署的进程信息与实际端口写入 ``pids.json``。

    除 PID 外一并记录端口与 URL，因为端口可能被顺延——后续的
    ``deploy stop`` / ``deploy check`` 需要靠它知道当时用的是哪组端口。
    """
    pids = {
        "api": api.pid if api else None,
        "frontend": fe.pid if fe else None,
        "api_port": cfg.api_port,
        "fe_port": cfg.fe_port,
        "api_url": cfg.api_url,
        "fe_url": cfg.fe_url,
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    (cfg.log_dir / "pids.json").write_text(
        json.dumps(pids, ensure_ascii=False, indent=2), encoding="utf-8")


def status(cfg: DeployConfig) -> dict:
    """查询当前服务状态。

    返回 ``api`` / ``frontend`` 两个布尔值（HTTP 可达即视为在运行）
    以及两个基地址，供 ``deploy check`` 与调用方展示。
    """
    return {
        "api": http_ok(f"{cfg.api_url}/api/v1/config"),
        "frontend": http_ok(cfg.fe_url),
        "api_url": cfg.api_url,
        "fe_url": cfg.fe_url,
    }


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------


def deploy(cfg: DeployConfig) -> int:
    """执行完整部署流程。返回进程退出码。

    若当前进程是经由 ``uv run`` 之类包装启动的，它会接管子进程的 stdout，
    导致前端工具链拿不到可用的输出管道（进程存活但端口不监听）。
    因此这里检测到可疑包装时，改为派生出完全独立的子进程来跑服务。
    """
    if os.environ.get("DRAMACLAW_DEPLOY_DETACHED") == "1":
        # 已经是派生出来的干净进程，直接内联执行
        return _deploy_inline(cfg)
    if _needs_detach(cfg):
        return _deploy_detached(cfg)
    return _deploy_inline(cfg)


def _needs_detach(cfg: DeployConfig) -> bool:
    """判断当前进程是否处于会干扰子进程 stdout 的包装环境。

    典型场景：``uv run novelvideo deploy run``。uv 会接管子进程的 stdout，
    前端工具链（pnpm / vite）在这种管道下拿不到可用的输出，会卡住不监听端口。

    判据：当前 stdout 不是终端（TTY），说明输出已被上层重定向/接管，
    此时新起的子进程再套一层管道就会被吞掉。
    """
    # 显式要求时永远不脱离
    if os.environ.get("DRAMACLAW_DEPLOY_DETACHED") == "1":
        return False
    # 已经是终端，直接内联执行
    if sys.stdout is not None and getattr(sys.stdout, "isatty", lambda: False)():
        return False
    # stdout 被重定向：需要脱离，否则子进程输出链路会断
    return True


def _deploy_detached(cfg: DeployConfig) -> int:
    """派生出独立进程执行部署，父进程等待其结束。

    子进程的 stdout 指向独立日志文件，避免与上层（uv / CI 等）的输出
    管道互相干扰——这正是前端起不来的根因。
    """
    log("检测到上层接管了输出通道，改为在独立进程中启动服务 ...")
    cfg.log_dir.mkdir(parents=True, exist_ok=True)
    detached_log = cfg.log_dir / "deploy.log"
    env = dict(os.environ)
    env["DRAMACLAW_DEPLOY_DETACHED"] = "1"
    cmd = [
        sys.executable, "-m", "novelvideo.cli", "deploy", "run",
        "--root", str(cfg.root), "--data-root", str(cfg.data_root),
        "--api-port", str(cfg.api_port), "--fe-port", str(cfg.fe_port),
        "--host", cfg.host, "--timeout", str(cfg.timeout),
        "--no-reload" if not cfg.reload else "--reload",
        "--skip-sync" if cfg.skip_sync else "--sync",
        "--skip-frontend" if cfg.skip_frontend else "--with-frontend",
        "--no-build-canvas" if not cfg.build_canvas else "--build-canvas",
        "--chat-backend", cfg.chat_backend,
    ]
    try:
        with detached_log.open("a", encoding="utf-8", errors="replace") as handle:
            proc = subprocess.Popen(cmd, cwd=str(cfg.root), env=env,
                                    stdout=handle, stderr=subprocess.STDOUT)
    except FileNotFoundError:
        log("派生子进程失败", "error")
        return 9
    try:
        code = proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
        return 0
    # 把子进程日志回显到当前终端
    try:
        tail = detached_log.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in tail[-40:]:
            print(line)
    except Exception:
        pass
    return code


def _deploy_inline(cfg: DeployConfig) -> int:
    """在当前进程内执行部署。"""
    log("=" * 62)
    log("DramaClaw / SuperTale CE —— 本地开发环境部署")
    log("=" * 62)
    log(f"项目根目录: {cfg.root}")
    log(f"数据目录:   {cfg.data_root}")

    if not check_tools():
        log("环境检查未通过，请先补齐缺失的必需工具。", "error")
        return 2

    prepare_dirs(cfg)
    ensure_dotenv(cfg)

    env = cfg.env()
    load_dotenv(cfg, env)

    # 清理上一次部署的残留进程，避免端口被占导致新实例起不来
    cleanup_stale(cfg)
    # 清掉上一次的停止标记，避免误判本次为"主动停止"
    try:
        (cfg.log_dir / "stop.requested").unlink(missing_ok=True)
    except OSError:
        pass

    # 端口检查
    if port_in_use(cfg.host, cfg.api_port):
        log(f"端口 {cfg.api_port} 已被占用，尝试顺延 ...", "warn")
        cfg.api_port = find_free_port(cfg.host, cfg.api_port)
    if not cfg.skip_frontend and port_in_use(cfg.host, cfg.fe_port):
        log(f"端口 {cfg.fe_port} 已被占用，尝试顺延 ...", "warn")
        cfg.fe_port = find_free_port(cfg.host, cfg.fe_port)
    # 端口确定后再生成环境变量，保证前端与后端指向同一个实际端口
    env = cfg.env()
    env["DRAMACLAW_CHAT_BACKEND"] = resolve_chat_backend(cfg)

    if not ensure_python_env(cfg, env):
        return 3
    if not ensure_frontend_env(cfg, env):
        return 4

    log("=" * 62)
    log("启动服务 ...")
    api_proc = start_api(cfg, env)
    fe_proc = None

    ready = wait_ready(f"{cfg.api_url}/api/v1/config", api_proc, cfg.timeout, "API")
    if not ready:
        log(f"API 未在 {cfg.timeout}s 内就绪，请查看 {cfg.log_dir / 'api.log'}", "error")
        stop_processes([api_proc, fe_proc])
        return 5
    log(f"API 就绪 -> {cfg.api_url}", "ok")

    if not cfg.skip_frontend:
        fe_proc = start_frontend(cfg, env)
        fe_ready = wait_ready(cfg.fe_url, fe_proc, cfg.timeout, "前端")
        if fe_ready:
            log(f"前端就绪 -> {cfg.fe_url}", "ok")
        else:
            log(f"前端未在 {cfg.timeout}s 内就绪，请查看 {cfg.log_dir / 'frontend.log'}", "error")
            stop_processes([api_proc, fe_proc])
            return 6

    write_pids(cfg, api_proc, fe_proc)

    log("=" * 62)
    log("部署完成", "ok")
    log(f"  前端界面: {cfg.fe_url}")
    log(f"  API 根路径: {cfg.api_url}/api/v1")
    log(f"  健康检查: {cfg.api_url}/healthz")
    log(f"  日志目录: {cfg.log_dir}")
    log("  停止: Ctrl+C")
    log("=" * 62)

    if cfg.open_browser:
        try:
            import webbrowser
            webbrowser.open(cfg.fe_url)
        except Exception:
            pass

    try:
        while True:
            time.sleep(2)
            if api_proc.poll() is not None:
                if _stop_was_requested(cfg):
                    log("服务已被停止", "ok")
                    return 0
                log(f"API 进程退出（code={api_proc.returncode}）", "error")
                return 7
            if fe_proc is not None and fe_proc.poll() is not None:
                if _stop_was_requested(cfg):
                    log("服务已被停止", "ok")
                    return 0
                log(f"前端进程退出（code={fe_proc.returncode}）", "error")
                return 8
    except KeyboardInterrupt:
        log("正在停止服务 ...")
    finally:
        stop_processes([api_proc, fe_proc])
        log("已停止", "ok")
    return 0


def _stop_was_requested(cfg: DeployConfig) -> bool:
    """判断服务是否被 ``deploy stop`` 主动停止。

    以停止标记文件为准：``deploy stop`` 会先写标记再杀进程，守护循环
    看到标记即认为这是主动停止，而非服务意外崩溃。
    不能用 "pids.json 不存在" 作判据——服务尚未写盘时它同样不存在。
    """
    return (cfg.log_dir / "stop.requested").exists()
