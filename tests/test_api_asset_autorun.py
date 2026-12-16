# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""一键续跑 API 路由的行为约束。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from novelvideo.api.routes import asset_autorun as route
from novelvideo.asset_autorun import STEP_ORDER


def _client(monkeypatch, tmp_path, *, ctx=None):
    resolved = SimpleNamespace(
        ctx=ctx,
        username="alice",
        project_name="demo",
        project_dir=tmp_path,
        output_dir=str(tmp_path),
        state_dir=str(tmp_path / "_state"),
        runtime_dir=str(tmp_path / "_runtime"),
    )

    async def fake_resolve(project: str, user: dict, required_role: str = "editor"):
        return resolved

    monkeypatch.setattr(route, "resolve_project_scope", fake_resolve)

    app = FastAPI()
    app.include_router(route.router, prefix="/api/v1")
    app.dependency_overrides[route.get_api_user] = lambda: {"username": "alice"}
    return TestClient(app)


def _ctx():
    return SimpleNamespace(
        project_id="proj_demo",
        owner_username="alice",
        project_name="demo",
        output_dir="/tmp/demo",
        state_dir="/tmp/demo/state",
        runtime_dir="/tmp/demo/runtime",
        is_home_node=True,
    )


@pytest.fixture(autouse=True)
def _clear_store():
    """每个用例都从干净的编排状态开始。"""
    route.get_autorun_store()._runs.clear()
    route.get_autorun_store()._by_project.clear()
    yield
    route.get_autorun_store()._runs.clear()
    route.get_autorun_store()._by_project.clear()


def test_get_returns_null_when_nothing_started(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, ctx=_ctx())
    res = client.get("/api/v1/projects/demo/assets/auto-run")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["data"] is None


def test_start_requires_project_context(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, ctx=None)
    res = client.post("/api/v1/projects/demo/assets/auto-run", json={})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is False
    assert "project context" in body["error"]


def test_start_creates_run_and_rejects_duplicate(monkeypatch, tmp_path):
    ctx = _ctx()
    client = _client(monkeypatch, tmp_path, ctx=ctx)

    started: list[dict] = []

    class _FakeBackend:
        async def enqueue_project_task(self, ctx, **kwargs):
            started.append(kwargs)
            return SimpleNamespace(task_state=SimpleNamespace(task_id="t-1"))

    monkeypatch.setattr(route, "get_task_backend", lambda: _FakeBackend())

    # 让编排协程停在第一步等着，不让它真的跑完。
    import novelvideo.asset_autorun as autorun

    async def _never_finish(*_args, **_kwargs):
        await asyncio.sleep(3600)

    monkeypatch.setattr(autorun, "run_autorun", _never_finish)

    res = client.post(
        "/api/v1/projects/demo/assets/auto-run",
        json={"steps": ["characters"], "imageConcurrency": 3},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["run_id"]

    # 同一个项目不允许并发起两次续跑。
    again = client.post("/api/v1/projects/demo/assets/auto-run", json={})
    assert again.json()["ok"] is False
    assert "正在运行" in again.json()["error"]

    # 状态查询要能拿到这轮运行。
    status = client.get("/api/v1/projects/demo/assets/auto-run").json()
    assert status["data"]["runId"] == body["run_id"]
    assert [step["key"] for step in status["data"]["steps"]] == list(STEP_ORDER)


def test_cancel_marks_run_for_cancellation(monkeypatch, tmp_path):
    ctx = _ctx()
    client = _client(monkeypatch, tmp_path, ctx=ctx)

    class _FakeBackend:
        async def enqueue_project_task(self, ctx, **kwargs):
            return SimpleNamespace(task_state=SimpleNamespace(task_id="t-1"))

    monkeypatch.setattr(route, "get_task_backend", lambda: _FakeBackend())

    import novelvideo.asset_autorun as autorun

    async def _never_finish(*_args, **_kwargs):
        await asyncio.sleep(3600)

    monkeypatch.setattr(autorun, "run_autorun", _never_finish)

    client.post("/api/v1/projects/demo/assets/auto-run", json={})
    res = client.post("/api/v1/projects/demo/assets/auto-run/cancel")
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["cancelled"] is True

    status = client.get("/api/v1/projects/demo/assets/auto-run").json()
    assert status["data"]["cancelRequested"] is True


def test_cancel_without_run_reports_error(monkeypatch, tmp_path):
    client = _client(monkeypatch, tmp_path, ctx=_ctx())
    res = client.post("/api/v1/projects/demo/assets/auto-run/cancel")
    assert res.status_code == 200
    assert res.json()["ok"] is False
