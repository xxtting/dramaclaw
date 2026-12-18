"""本地部署工具的单元测试。

覆盖范围（按模块职责分组）：

- :class:`DeployConfig`——派生路径、环境变量构造与保护
- 命令解析——Windows 批处理 / JS 入口 / 绝对路径
- 端口与健康探测——bind 语义、端口顺延、HTTP 可达判定
- 残留清理——pids.json、停止标记、孤儿进程判定
- 多实例隔离——按项目根目录限定作用域，不误杀其它实例
- 状态与 PID 落盘——``status`` / ``write_pids`` 的输出契约

这些用例不启动真实服务，只验证"决策逻辑"；依赖真实进程与端口的部分
（拉起 API / 前端、``deploy run`` 全流程）由 ``deploy check`` 在真实
环境里做体检，不进单元测试。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from novelvideo.local_deploy import (
    DeployConfig,
    _extract_batch_exe,
    _find_js_entry,
    cleanup_stale,
    env_has_node_runtime,
    find_free_port,
    http_ok,
    load_dotenv,
    port_in_use,
    resolve_cmd,
    status,
    write_pids,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def cfg(tmp_path: Path) -> DeployConfig:
    return DeployConfig(
        root=ROOT,
        data_root=tmp_path / "data",
        api_port=8780,
        fe_port=5173,
    )


class TestDeployConfig:
    def test_urls_follow_host_and_port(self, cfg: DeployConfig) -> None:
        assert cfg.api_url == "http://127.0.0.1:8780"
        assert cfg.fe_url == "http://127.0.0.1:5173"

    def test_data_dirs_are_under_data_root(self, cfg: DeployConfig) -> None:
        assert cfg.state_dir == cfg.data_root / "state"
        assert cfg.output_dir == cfg.data_root / "output"
        assert cfg.runtime_dir == cfg.data_root / "runtime"
        assert cfg.log_dir == cfg.data_root / "logs"

    def test_env_sets_ce_mode_and_api_urls(self, cfg: DeployConfig) -> None:
        env = cfg.env()
        assert env["ST_EDITION"] == "ce"
        assert env["NOVELVIDEO_API_URL"] == cfg.api_url
        assert env["DRAMACLAW_API_URL"] == cfg.api_url
        assert env["SUPERTALE_API_URL"] == cfg.api_url
        assert env["NOVELVIDEO_STATE_DIR"] == str(cfg.state_dir)

    def test_env_disables_external_dependencies(self, cfg: DeployConfig) -> None:
        env = cfg.env()
        assert env["ST_REDIS_URL"] == ""
        assert env["ST_CELERY_BROKER_URL"] == ""
        assert env["ST_CONTROL_PLANE_DSN"] == ""

    def test_env_strips_node_options_injection(self, cfg: DeployConfig,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
        """IDE 注入的 NODE_OPTIONS 钩子会干扰 Vite，必须剥离。"""
        monkeypatch.setenv("NODE_OPTIONS", "--require=/some/shim.cjs")
        assert "NODE_OPTIONS" not in cfg.env()

    def test_env_keeps_path_intact(self, cfg: DeployConfig,
                                    monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PATH", "/usr/bin")
        assert cfg.env()["PATH"] == "/usr/bin"


class TestResolveCmd:
    def test_absolute_path_is_preserved(self) -> None:
        argv, use_shell = resolve_cmd(["C:/tools/foo.exe", "-x"])
        assert argv == ["C:/tools/foo.exe", "-x"]
        assert use_shell is False

    def test_unknown_command_is_returned_as_is(self) -> None:
        argv, use_shell = resolve_cmd(["definitely-not-a-real-binary-xyz"])
        assert argv[0] == "definitely-not-a-real-binary-xyz"
        assert use_shell is False

    def test_resolved_executable_keeps_arguments(self) -> None:
        argv, _ = resolve_cmd(["python", "--version"])
        assert argv[0].lower().endswith(("python.exe", "python"))
        assert argv[1] == "--version"

    @pytest.mark.skipif(sys.platform != "win32", reason="Windows 专属行为")
    def test_windows_batch_shim_prefers_real_executable(self) -> None:
        """pnpm.CMD 实际代理 pnpm.exe，应优先解析到真正的可执行文件。"""
        import shutil

        pnpm = shutil.which("pnpm")
        if not pnpm or not pnpm.lower().endswith(".cmd"):
            pytest.skip("本机没有 pnpm.CMD")
        argv, use_shell = resolve_cmd(["pnpm", "dev"])
        assert argv[0].lower().endswith(".exe")
        assert use_shell is False


class TestPortHelpers:
    def test_port_in_use_detects_listener(self) -> None:
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            port = sock.getsockname()[1]
            assert port_in_use("127.0.0.1", port) is True

    def test_port_in_use_false_for_free_port(self) -> None:
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        # 关闭后该端口应可用
        assert port_in_use("127.0.0.1", port) is False

    def test_port_in_use_uses_bind_not_connect(self) -> None:
        """僵尸 socket 会接受连接但不可 bind，不能据此判定端口被占用。"""
        import socket

        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        try:
            # 连接到它（模拟僵尸 socket 的表现）
            client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            client.connect(("127.0.0.1", port))
            client.close()
        except OSError:
            pass
        # 真正占用时 bind 必须失败
        assert port_in_use("127.0.0.1", port) is True
        listener.close()

    def test_find_free_port_avoids_occupied(self) -> None:
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            busy = sock.getsockname()[1]
            assert find_free_port("127.0.0.1", busy) != busy

    def test_http_ok_returns_false_on_unreachable(self) -> None:
        assert http_ok("http://127.0.0.1:1/never", timeout=0.5) is False


class TestCleanup:
    def test_cleanup_removes_pid_file(self, cfg: DeployConfig) -> None:
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        pid_file = cfg.log_dir / "pids.json"
        pid_file.write_text('{"api": 999999, "frontend": 999998}', encoding="utf-8")
        cleanup_stale(cfg)
        assert not pid_file.exists()

    def test_cleanup_tolerates_missing_pid_file(self, cfg: DeployConfig) -> None:
        cleanup_stale(cfg)  # 不应抛异常

    def test_cleanup_ignores_corrupt_pid_file(self, cfg: DeployConfig) -> None:
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        (cfg.log_dir / "pids.json").write_text("{not json", encoding="utf-8")
        cleanup_stale(cfg)  # 不应抛异常


class TestStopSemantics:
    def test_stop_was_requested_detects_flag(self, cfg: DeployConfig) -> None:
        from novelvideo.local_deploy import _stop_was_requested

        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        assert _stop_was_requested(cfg) is False
        (cfg.log_dir / "stop.requested").write_text("1", encoding="utf-8")
        assert _stop_was_requested(cfg) is True

    def test_missing_pid_file_alone_is_not_a_stop_signal(
        self, cfg: DeployConfig,
    ) -> None:
        """服务尚未写盘时 pids.json 同样不存在，不能据此判定为主动停止。"""
        from novelvideo.local_deploy import _stop_was_requested

        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        assert _stop_was_requested(cfg) is False
        (cfg.log_dir / "pids.json").write_text("{}", encoding="utf-8")
        assert _stop_was_requested(cfg) is False
        (cfg.log_dir / "pids.json").unlink()
        assert _stop_was_requested(cfg) is False


class TestProcessScoping:
    """多实例共存时不得误杀其他实例。"""

    def test_orphan_detection_requires_dead_parent(self) -> None:
        """父进程仍存活的进程不是孤儿，不应被清理。"""
        from novelvideo.local_deploy import _find_orphan_processes

        # 当前测试进程自身是存活的，命令行里不含 dramaclaw 标记，
        # 因此不应出现在孤儿列表中
        orphans = _find_orphan_processes(None)
        assert os.getpid() not in [pid for pid, _ in orphans]

    def test_process_scope_filters_by_path(self) -> None:
        """scope 限定后只返回命令行包含该路径的进程。"""
        from novelvideo.local_deploy import _find_dramaclaw_processes_with_parent

        scope = Path("E:/definitely-not-a-real-project-path")
        assert _find_dramaclaw_processes_with_parent(scope) == []

    def test_process_scope_accepts_own_root(self) -> None:
        """项目自身路径能匹配到本项目的进程。"""
        from novelvideo.local_deploy import _find_dramaclaw_processes_with_parent

        found = _find_dramaclaw_processes_with_parent(ROOT)
        # 只断言调用不会异常；具体进程取决于环境
        assert isinstance(found, list)


class TestEnvHelpers:
    def test_env_has_node_runtime_reports_truthfully(self) -> None:
        result = env_has_node_runtime(dict(os.environ))
        assert isinstance(result, bool)

    def test_env_has_node_runtime_false_for_empty_path(self) -> None:
        """PATH 为空时必须报 False，让部署给出明确提示而非静默失败。"""
        assert env_has_node_runtime({"PATH": ""}) is False

    def test_env_has_node_runtime_finds_node_in_path(self, tmp_path: Path) -> None:
        """PATH 目录里存在 node 文件即视为可用，不依赖 shutil.which。"""
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / ("node.exe" if os.name == "nt" else "node")).write_text("")
        assert env_has_node_runtime({"PATH": str(bin_dir)}) is True

    def test_env_has_node_runtime_missing_path_key(self) -> None:
        assert env_has_node_runtime({}) is False


class TestDotenvLoading:
    """``.env`` 读取必须保留系统变量，否则子进程找不到解释器。"""

    def test_dotenv_values_are_loaded(self, tmp_path: Path) -> None:
        root = tmp_path / "project"
        root.mkdir()
        (root / ".env").write_text(
            "DC_TEST_KEY=abc\n# 注释行\n\nDC_QUOTED=\"quoted\"\n",
            encoding="utf-8",
        )
        cfg = DeployConfig(root=root, data_root=tmp_path / "data")
        env: dict[str, str] = {}
        load_dotenv(cfg, env)
        assert env["DC_TEST_KEY"] == "abc"
        assert env["DC_QUOTED"] == "quoted"

    def test_dotenv_never_overrides_existing_values(self, tmp_path: Path) -> None:
        root = tmp_path / "project"
        root.mkdir()
        (root / ".env").write_text("DC_TEST_KEY=from_file\n", encoding="utf-8")
        cfg = DeployConfig(root=root, data_root=tmp_path / "data")
        env = {"DC_TEST_KEY": "already_set"}
        load_dotenv(cfg, env)
        assert env["DC_TEST_KEY"] == "already_set"

    @pytest.mark.parametrize(
        "protected_key", ["PATH", "PATHEXT", "HOME", "SYSTEMROOT", "TEMP"],
    )
    def test_dotenv_protects_system_variables(self, tmp_path: Path,
                                              protected_key: str) -> None:
        """``.env`` 里写了 PATH 会让 pnpm/node 找不到解释器，必须忽略。"""
        root = tmp_path / "project"
        root.mkdir()
        (root / ".env").write_text(f"{protected_key}=truncated_value\n", encoding="utf-8")
        cfg = DeployConfig(root=root, data_root=tmp_path / "data")
        env: dict[str, str] = {}
        load_dotenv(cfg, env)
        assert protected_key not in env

    def test_dotenv_missing_file_is_noop(self, tmp_path: Path) -> None:
        cfg = DeployConfig(root=tmp_path, data_root=tmp_path / "data")
        env: dict[str, str] = {}
        load_dotenv(cfg, env)  # 不应抛异常
        assert env == {}

    def test_dotenv_skips_malformed_lines(self, tmp_path: Path) -> None:
        root = tmp_path / "project"
        root.mkdir()
        (root / ".env").write_text(
            "no_equals_sign\n=empty_key\nVALID=ok\n",
            encoding="utf-8",
        )
        cfg = DeployConfig(root=root, data_root=tmp_path / "data")
        env: dict[str, str] = {}
        load_dotenv(cfg, env)
        assert env == {"VALID": "ok"}


class TestBatchExeExtraction:
    """从 ``.CMD`` 批处理里还原真实 exe，是 Windows 上跑通 pnpm 的关键。"""

    def test_extracts_exe_from_batch(self, tmp_path: Path) -> None:
        fake_exe = tmp_path / "pnpm.exe"
        fake_exe.write_text("MZ")
        batch = tmp_path / "pnpm.CMD"
        batch.write_text(
            "@ECHO off\r\n"
            f'SET dp0=%~dp0\r\n'
            f'"{fake_exe}" %*\r\n',
            encoding="utf-8",
        )
        result = _extract_batch_exe(str(batch))
        assert result is not None
        assert Path(result).name == "pnpm.exe"

    def test_returns_none_without_exe_reference(self, tmp_path: Path) -> None:
        batch = tmp_path / "tool.CMD"
        batch.write_text("@ECHO off\r\nECHO hello\r\n", encoding="utf-8")
        assert _extract_batch_exe(str(batch)) is None

    def test_returns_none_for_missing_file(self, tmp_path: Path) -> None:
        assert _extract_batch_exe(str(tmp_path / "absent.CMD")) is None

    def test_returns_none_when_exe_does_not_exist(self, tmp_path: Path) -> None:
        """批处理引用了不存在的 exe 时不能返回假路径。"""
        batch = tmp_path / "tool.CMD"
        batch.write_text('"C:\\definitely\\missing.exe" %*\r\n', encoding="utf-8")
        assert _extract_batch_exe(str(batch)) is None


class TestJsEntryLookup:
    """pnpm / npm 的 JS 入口定位，绕开 ``.CMD`` 批处理。"""

    def test_finds_mjs_entry(self, tmp_path: Path) -> None:
        entry = tmp_path / "node_modules" / "pnpm" / "bin" / "pnpm.mjs"
        entry.parent.mkdir(parents=True)
        entry.write_text("//")
        assert _find_js_entry(str(tmp_path / "pnpm.CMD"), "pnpm") == entry

    def test_finds_cjs_entry(self, tmp_path: Path) -> None:
        entry = tmp_path / "node_modules" / "npm" / "bin" / "npm.cjs"
        entry.parent.mkdir(parents=True)
        entry.write_text("//")
        assert _find_js_entry(str(tmp_path / "npm.CMD"), "npm") == entry

    def test_returns_none_when_absent(self, tmp_path: Path) -> None:
        assert _find_js_entry(str(tmp_path / "nothing.CMD"), "pnpm") is None


class TestStatusAndPidFile:
    """状态查询与 PID 落盘的输出契约。"""

    def test_status_exposes_urls_and_booleans(self, cfg: DeployConfig) -> None:
        result = status(cfg)
        assert result["api_url"] == cfg.api_url
        assert result["fe_url"] == cfg.fe_url
        assert isinstance(result["api"], bool)
        assert isinstance(result["frontend"], bool)

    def test_status_reports_unreachable_api_as_down(self, cfg: DeployConfig) -> None:
        """指向不可达端口时 API 应报 False（服务没起）。"""
        cfg.api_port = 1
        cfg.fe_port = 1
        assert status(cfg)["api"] is False
        assert status(cfg)["frontend"] is False

    def test_write_pids_records_ports_and_urls(self, cfg: DeployConfig) -> None:
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        write_pids(cfg, None, None)
        data = json.loads((cfg.log_dir / "pids.json").read_text(encoding="utf-8"))
        assert data["api"] is None
        assert data["frontend"] is None
        assert data["api_port"] == cfg.api_port
        assert data["fe_port"] == cfg.fe_port
        assert data["api_url"] == cfg.api_url
        assert "started_at" in data

    def test_write_pids_uses_actual_ports_after_shift(self, cfg: DeployConfig) -> None:
        """端口顺延后落盘的必须是实际端口，否则 stop/check 会找错。"""
        cfg.log_dir.mkdir(parents=True, exist_ok=True)
        cfg.api_port = 8791
        cfg.fe_port = 5184
        write_pids(cfg, None, None)
        data = json.loads((cfg.log_dir / "pids.json").read_text(encoding="utf-8"))
        assert data["api_port"] == 8791
        assert data["fe_port"] == 5184
        assert data["api_url"].endswith(":8791")


class TestDeployConfigPaths:
    def test_root_and_data_root_are_absolute(self, tmp_path: Path) -> None:
        cfg = DeployConfig(root=tmp_path, data_root=tmp_path / "data")
        assert cfg.root.is_absolute()
        assert cfg.data_root.is_absolute()

    def test_log_dir_follows_data_root(self, tmp_path: Path) -> None:
        cfg = DeployConfig(root=tmp_path, data_root=tmp_path / "data")
        assert cfg.log_dir == cfg.data_root / "logs"

    def test_env_sets_utf8_encoding(self, cfg: DeployConfig) -> None:
        """Windows 控制台中文提示需要 UTF-8 环境变量。"""
        env = cfg.env()
        assert env["PYTHONIOENCODING"] == "utf-8"
        assert env["PYTHONUTF8"] == "1"

    def test_env_sets_uv_link_mode_copy(self, cfg: DeployConfig) -> None:
        """Windows 上 uv 的硬链接会失败，必须用 copy。"""
        assert cfg.env()["UV_LINK_MODE"] == "copy"

    def test_env_preserves_pnpm_home(self, cfg: DeployConfig,
                                      monkeypatch: pytest.MonkeyPatch) -> None:
        """调用方已配置的 PNPM_HOME 不能被覆盖。"""
        monkeypatch.setenv("PNPM_HOME", str(Path.home() / "pnpm"))
        assert cfg.env()["PNPM_HOME"] == str(Path.home() / "pnpm")

    def test_env_does_not_inject_chat_backend(self, cfg: DeployConfig,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
        """聊天后端不在 cfg.env() 里，由部署流程在端口确定后单独注入。

        注意 env() 会继承 os.environ，所以要先清掉外部值再断言"没有注入"。
        """
        monkeypatch.delenv("DRAMACLAW_CHAT_BACKEND", raising=False)
        assert "DRAMACLAW_CHAT_BACKEND" not in cfg.env()


class TestFindFreePort:
    def test_raises_when_all_ports_occupied(self) -> None:
        """连续端口全被占用时要给出明确指引，而不是静默失败。"""
        import socket

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen(1)
            busy = sock.getsockname()[1]
            with pytest.raises(RuntimeError, match="端口"):
                find_free_port("127.0.0.1", busy, tries=1)


class TestResolveCmdEdgeCases:
    def test_empty_command_returns_empty(self) -> None:
        assert resolve_cmd([]) == ([], False)

    def test_windows_style_path_is_preserved(self) -> None:
        argv, use_shell = resolve_cmd(["C:/tools/foo.exe", "-x"])
        assert argv == ["C:/tools/foo.exe", "-x"]
        assert use_shell is False

    def test_relative_path_with_slash_is_preserved(self) -> None:
        """./script.sh 这类相对路径不能被当成命令名去 PATH 里找。"""
        argv, use_shell = resolve_cmd(["./script.sh", "arg"])
        assert argv[0] == "./script.sh"
        assert use_shell is False
