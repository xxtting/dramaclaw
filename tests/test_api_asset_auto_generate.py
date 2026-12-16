# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""版面级「重新生成」API：与一键续跑编排独立、每个版面全量重刷自己的图片。"""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from novelvideo.api.routes import asset_auto_generate as route
from novelvideo.api.routes import asset_autorun as autorun_route
from novelvideo.asset_autorun import (
    STEP_CHARACTER_IMAGES,
    STEP_CHARACTER_TURNAROUNDS,
    STEP_PROP_IMAGES,
    STEP_PROPS,
    STEP_SCENE_IMAGES,
)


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


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    """干净状态 + 一个挂起的假编排，便于验证「运行中」的互斥与独立性。"""
    store = route.get_section_run_store()
    store._latest.clear()
    autorun_route.get_autorun_store()._runs.clear()
    autorun_route.get_autorun_store()._by_project.clear()

    calls: list[tuple[object, tuple[str, ...]]] = []
    option_snapshots: list[dict] = []

    async def fake_run(ctx, state, *, enqueue, options, steps):
        state.status = "running"
        calls.append((state, tuple(steps)))
        option_snapshots.append(dict(options))
        await asyncio.Event().wait()

    monkeypatch.setattr(route, "run_autorun", fake_run)

    class _FakeBackend:
        async def enqueue_project_task(self, ctx, **kwargs):
            return SimpleNamespace(task_state=SimpleNamespace(task_id="t-1"))

    monkeypatch.setattr(route, "get_task_backend", lambda: _FakeBackend())
    route._hold_calls = calls
    route._hold_options = option_snapshots
    yield
    route._background_tasks.clear()
    store._latest.clear()
    autorun_route.get_autorun_store()._runs.clear()
    autorun_route.get_autorun_store()._by_project.clear()


def test_section_steps_are_disjoint_and_scoped():
    assert route.SECTION_STEPS == {
        "characters": (STEP_CHARACTER_IMAGES, STEP_CHARACTER_TURNAROUNDS),
        "scenes": (STEP_SCENE_IMAGES,),
        "props": (STEP_PROP_IMAGES,),
        "props_extract": (STEP_PROPS,),
        "character_turnarounds": (STEP_CHARACTER_TURNAROUNDS,),
    }
    # 三个主打版面之间步骤互不重叠；额外动作是主版面某一步的独立子集。
    main = [step for key in ("characters", "scenes", "props") for step in route.SECTION_STEPS[key]]
    assert len(main) == len(set(main))
    assert route.SECTION_STEPS["character_turnarounds"] == (STEP_CHARACTER_TURNAROUNDS,)
    assert route.SECTION_STEPS["props_extract"] == (STEP_PROPS,)
    flat = [step for steps in route.SECTION_STEPS.values() for step in steps]
    assert set(flat) == {
        STEP_CHARACTER_IMAGES,
        STEP_CHARACTER_TURNAROUNDS,
        STEP_SCENE_IMAGES,
        STEP_PROP_IMAGES,
        STEP_PROPS,
    }
    assert set(route.SECTION_REGENERATE_FLAGS) == set(route.SECTION_STEPS)


def test_get_returns_null_when_nothing_started(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, ctx=_ctx()) as client:
        res = client.get("/api/v1/projects/demo/assets/auto-generate?section=characters")
        assert res.json() == {"ok": True, "data": None}
        bad = client.get("/api/v1/projects/demo/assets/auto-generate?section=nope")
        assert bad.json()["ok"] is False


def test_start_only_runs_that_section_and_leaves_autorun_alone(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, ctx=_ctx()) as client:
        res = client.post(
            "/api/v1/projects/demo/assets/auto-generate",
            json={"section": "scenes"},
        )
        body = res.json()
        assert body["ok"] is True
        payload = body["data"]
        assert payload["section"] == "scenes"
        assert [s["key"] for s in payload["steps"]] == [STEP_SCENE_IMAGES]
        assert payload["status"] in {"pending", "running"}
        # 一键续跑编排状态完全没被占用
        assert autorun_route.get_autorun_store().latest_for_project("proj_demo") is None

        state = client.get(
            "/api/v1/projects/demo/assets/auto-generate?section=scenes"
        ).json()["data"]
        assert state["runId"] == payload["runId"]
        assert state["status"] in {"pending", "running"}
        for _ in range(20):
            if route._hold_calls:
                break
            time.sleep(0.05)
        assert route._hold_calls[0][1] == (STEP_SCENE_IMAGES,)


def test_sections_are_independent_but_same_section_is_exclusive(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, ctx=_ctx()) as client:
        first = client.post(
            "/api/v1/projects/demo/assets/auto-generate",
            json={"section": "characters"},
        ).json()
        second = client.post(
            "/api/v1/projects/demo/assets/auto-generate",
            json={"section": "props"},
        ).json()
        assert first["ok"] is True and second["ok"] is True
        assert len(route._hold_calls) == 2

        dupe = client.post(
            "/api/v1/projects/demo/assets/auto-generate",
            json={"section": "characters"},
        ).json()
        assert dupe["ok"] is False
        assert "正在运行" in dupe["error"]

        # 三个版面互不覆盖
        store = route.get_section_run_store()
        assert store.latest("proj_demo", "characters") is not None
        assert store.latest("proj_demo", "props") is not None
        assert store.latest("proj_demo", "scenes") is None


def test_progress_is_scoped_to_selected_steps():
    from novelvideo.asset_autorun import AutorunState

    run = route.SectionRun("r1", "proj_demo", "characters", AutorunState("r1", "proj_demo"))
    run.state.step(STEP_CHARACTER_IMAGES).progress = 1.0
    run.state.step(STEP_CHARACTER_TURNAROUNDS).progress = 0.0
    assert run.progress() == 0.5
    run.state.status = "completed"
    assert run.progress() == 1.0


def test_cancel_only_affects_its_section(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, ctx=_ctx()) as client:
        client.post(
            "/api/v1/projects/demo/assets/auto-generate",
            json={"section": "props"},
        )
        res = client.post(
            "/api/v1/projects/demo/assets/auto-generate/cancel",
            json={"section": "props"},
        ).json()
        assert res["cancelled"] is True
        run = route.get_section_run_store().latest("proj_demo", "props")
        assert run.state.cancel_requested is True

        none = client.post(
            "/api/v1/projects/demo/assets/auto-generate/cancel",
            json={"section": "scenes"},
        ).json()
        assert none["cancelled"] is False


ALL_FLAGS = (
    "regenerateCharacterImages",
    "regenerateTurnarounds",
    "regenerateSceneImages",
    "regeneratePropImages",
)


def test_options_force_regeneration_for_each_section():
    """「重新生成」= 该版面所有图片强制重刷，其他版面开关保持关闭。"""
    expected = {
        "characters": {"regenerateCharacterImages", "regenerateTurnarounds"},
        "scenes": {"regenerateSceneImages"},
        "props": {"regeneratePropImages"},
        "props_extract": set(),  # 自动提取不重刷图片
        "character_turnarounds": {"regenerateTurnarounds"},
    }
    for section, enabled in expected.items():
        options = route._options(route.AutoGenerateRequest(section=section))
        for flag in ALL_FLAGS:
            assert options[flag] is (flag in enabled), (section, flag)


def test_options_defaults_and_concurrency_floor():
    options = route._options(route.AutoGenerateRequest(section="characters"))
    assert options["imageConcurrency"] == 2
    assert options["characterStyle"] == ""
    assert options["characterImageModel"] == ""
    assert route._options(
        route.AutoGenerateRequest(section="scenes", imageConcurrency=0)
    )["imageConcurrency"] == 1


def test_regenerate_flags_cannot_be_turned_off_by_request_body():
    """语义由端点固定：即使请求体塞了 false 也不能退化成只补缺失。"""
    options = route._options(
        route.AutoGenerateRequest(
            section="scenes",
            **{"regenerateSceneImages": False},  # type: ignore[arg-type]
        )
    )
    assert options["regenerateSceneImages"] is True


def test_one_click_turnarounds_only_reruns_turnarounds(monkeypatch, tmp_path):
    """一键四视图：单独一步、只重刷四视图，不碰角色肖像。"""
    with _client(monkeypatch, tmp_path, ctx=_ctx()) as client:
        res = client.post(
            "/api/v1/projects/demo/assets/auto-generate",
            json={"section": "character_turnarounds"},
        )
        payload = res.json()
        assert payload["ok"] is True
        assert payload["data"]["title"] == "角色一键四视图"
        assert [s["key"] for s in payload["data"]["steps"]] == [
            STEP_CHARACTER_TURNAROUNDS
        ]
        for _ in range(20):
            if route._hold_calls and route._hold_options:
                break
            time.sleep(0.05)
        assert route._hold_calls[0][1] == (STEP_CHARACTER_TURNAROUNDS,)
        options = route._hold_options[0]
        assert options["regenerateTurnarounds"] is True
        assert options["regenerateCharacterImages"] is False
        assert options["regenerateSceneImages"] is False
        assert options["regeneratePropImages"] is False
        # 与角色版面「重新生成」是两份独立运行状态
        assert route.get_section_run_store().latest("proj_demo", "characters") is None
        assert autorun_route.get_autorun_store().latest_for_project("proj_demo") is None


def test_started_run_passes_regenerate_options_to_orchestrator(monkeypatch, tmp_path):
    with _client(monkeypatch, tmp_path, ctx=_ctx()) as client:
        res = client.post(
            "/api/v1/projects/demo/assets/auto-generate",
            json={"section": "characters"},
        )
        assert res.json()["ok"] is True
        for _ in range(20):
            if route._hold_options:
                break
            time.sleep(0.05)
        assert route._hold_options, "编排器没有被调用"
        options = route._hold_options[0]
        assert options["regenerateCharacterImages"] is True
        assert options["regenerateTurnarounds"] is True
        assert options["regenerateSceneImages"] is False
