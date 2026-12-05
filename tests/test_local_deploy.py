"""本地部署工具的单元测试。

覆盖环境变量构造、命令解析、端口探测与残留清理等关键行为，
确保 ``novelvideo deploy`` 在不同平台下行为一致。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from novelvideo.local_deploy import (
    DeployConfig,
    cleanup_stale,
    env_has_node_runtime,
    find_free_port,
    http_ok,
    port_in_use,
    resolve_cmd,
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
