"""``novelvideo deploy`` 命令行层的单元测试。

只验证 CLI 层的职责：参数解析、根目录探测、命令注册与退出码。
真正的部署流程（拉起服务、端口顺延、残留清理）由
``tests/test_local_deploy.py`` 覆盖底层函数，这里不重复。
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from novelvideo import local_deploy_cli as cli

ROOT = Path(__file__).resolve().parents[1]
runner = CliRunner()


class TestResolveRoot:
    """根目录探测的三级回退。"""

    def test_explicit_root_wins(self, tmp_path: Path) -> None:
        assert cli._resolve_root(str(tmp_path)) == tmp_path.resolve()

    def test_finds_project_root_by_walking_up(self, tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
        """从子目录向上找同时含 pyproject.toml 与 src/ 的祖先。"""
        project = tmp_path / "project"
        (project / "src").mkdir(parents=True)
        (project / "pyproject.toml").write_text("[project]\n")
        nested = project / "a" / "b"
        nested.mkdir(parents=True)
        monkeypatch.chdir(nested)
        assert cli._resolve_root(None) == project.resolve()

    def test_falls_back_to_package_location(self, tmp_path: Path,
                                            monkeypatch: pytest.MonkeyPatch) -> None:
        """不在项目树内时从包安装位置反推。"""
        monkeypatch.chdir(tmp_path)
        resolved = cli._resolve_root(None)
        assert isinstance(resolved, Path)
        assert resolved.is_absolute()

    def test_returns_absolute_path(self, tmp_path: Path) -> None:
        resolved = cli._resolve_root(str(tmp_path))
        assert resolved.is_absolute()


class TestCommandRegistration:
    """三个子命令必须都注册在 deploy_app 上。"""

    def test_deploy_app_has_run_check_stop(self) -> None:
        names = {command.name for command in cli.deploy_app.registered_commands}
        assert {"run", "check", "stop"} <= names

    def test_help_is_not_empty(self) -> None:
        result = runner.invoke(cli.deploy_app, ["--help"])
        assert result.exit_code == 0
        assert "deploy" in result.output


class TestDeployCheck:
    """``deploy check`` 只做体检，不启动任何服务。"""

    def test_check_reports_environment(self, tmp_path: Path) -> None:
        result = runner.invoke(
            cli.deploy_app,
            ["check", "--root", str(ROOT), "--data-root", str(tmp_path / "data")],
        )
        # 退出码取决于本机是否装了 uv/node/pnpm：0=就绪，2=缺工具
        assert result.exit_code in (0, 2)
        assert "DramaClaw 本地部署体检" in result.output

    def test_check_creates_data_directories(self, tmp_path: Path) -> None:
        data = tmp_path / "data"
        runner.invoke(
            cli.deploy_app,
            ["check", "--root", str(ROOT), "--data-root", str(data)],
        )
        assert (data / "state").is_dir()
        assert (data / "output").is_dir()
        assert (data / "logs").is_dir()

    def test_check_does_not_start_services(self, tmp_path: Path) -> None:
        """体检不应拉起 API / 前端——这是它与 ``deploy run`` 的根本区别。"""
        data = tmp_path / "data"
        result = runner.invoke(
            cli.deploy_app,
            ["check", "--root", str(ROOT), "--data-root", str(data)],
        )
        assert "部署完成" not in result.output
        # 体检不写 pids.json
        assert not (data / "logs" / "pids.json").exists()


class TestDeployStop:
    """``deploy stop`` 在没有实例时也不应报错。"""

    def test_stop_without_running_instance_is_safe(self, tmp_path: Path) -> None:
        result = runner.invoke(
            cli.deploy_app,
            ["stop", "--root", str(ROOT), "--data-root", str(tmp_path / "data")],
        )
        assert result.exit_code == 0
        assert "没有正在运行的服务" in result.output

    def test_stop_writes_stop_marker(self, tmp_path: Path) -> None:
        """停止标记是守护循环判定"主动停止"的依据，必须落盘。"""
        data = tmp_path / "data"
        runner.invoke(
            cli.deploy_app,
            ["stop", "--root", str(ROOT), "--data-root", str(data)],
        )
        assert (data / "logs" / "stop.requested").exists()


class TestDeployRunArguments:
    """``deploy run`` 的参数解析，不真正拉起服务。"""

    def test_run_accepts_all_documented_flags(self) -> None:
        result = runner.invoke(
            cli.deploy_app,
            [
                "run", "--help",
            ],
        )
        assert result.exit_code == 0
        for flag in (
            "--root", "--data-root", "--api-port", "--fe-port", "--host",
            "--reload", "--skip-sync", "--skip-frontend", "--build-canvas",
            "--chat-backend", "--open", "--timeout",
        ):
            assert flag in result.output

    def test_run_help_documents_exit_codes(self) -> None:
        """退出码约定写在模块 docstring 里，help 至少要能正常渲染。"""
        result = runner.invoke(cli.deploy_app, ["run", "--help"])
        assert result.exit_code == 0
        assert "一键启动本地开发环境" in result.output


class TestCliModuleDocs:
    """CLI 模块必须自带说明——它是用户读到的第一手文档。"""

    def test_module_docstring_documents_exit_codes(self) -> None:
        doc = cli.__doc__ or ""
        assert "退出码约定" in doc
        for code in ("2", "3", "4", "5", "6", "7", "8", "9"):
            assert code in doc

    def test_every_command_has_docstring(self) -> None:
        for command in cli.deploy_app.registered_commands:
            assert command.callback is not None
            assert (command.callback.__doc__ or "").strip(), (
                f"命令 {command.name} 缺少说明"
            )
