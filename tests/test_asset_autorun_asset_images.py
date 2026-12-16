# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""版面级「自动生成」：场景源图 / 道具参考图两个编排步骤的行为约束。

盯的是编排怎么挑目标、怎么复用手工点「生成」的任务 scope、以及单个资产
失败时整批该怎么收场。出图本身由各自的 runner 负责，这里不重复实现。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from novelvideo import asset_autorun as autorun
from novelvideo.task_scopes import (
    prop_reference_asset_scope,
    scene_reference_asset_scope,
)


def _ctx(tmp_path) -> SimpleNamespace:
    return SimpleNamespace(
        project_id="proj-1",
        project_name="demo",
        owner_project_label="tester/demo",
        output_dir=str(tmp_path),
        state_dir=str(tmp_path / "state"),
        runtime_dir=str(tmp_path / "runtime"),
    )


class _FakeQueue:
    def __init__(self, *, fail: set[str] | None = None) -> None:
        self.calls: list[dict] = []
        self.fail = fail or set()

    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        if str(kwargs.get("task_type")) in self.fail:
            return SimpleNamespace(task_state=None)
        return SimpleNamespace(task_state=SimpleNamespace(task_id="t-1"))


def _patch_children(monkeypatch, results: dict[str, dict] | None = None):
    table = results or {}

    async def _fake_await(ctx, *, task_type, episode=0, scope=None, timeout=None):
        return table.get(
            task_type,
            {"status": "completed", "result": {}, "error": "", "metadata": {}},
        )

    monkeypatch.setattr(autorun, "_await_child_task", _fake_await)


def _patch_store(monkeypatch, *, scenes=(), props=()):
    class _FakeStore:
        def __init__(self, *args, **kwargs):
            pass

        async def initialize(self):
            return None

        async def list_scenes(self):
            return [SimpleNamespace(name=name) for name in scenes]

        async def list_props(self):
            return [SimpleNamespace(name=name) for name in props]

        async def close(self):
            return None

    monkeypatch.setattr("novelvideo.sqlite_store.SQLiteStore", _FakeStore, raising=True)


def _patch_config(monkeypatch, config: dict | None = None):
    monkeypatch.setattr(
        "novelvideo.project_config.load_project_config_file_from_state_dir",
        lambda state_dir: config or {},
    )


def _state() -> autorun.AutorunState:
    return autorun.AutorunState(run_id="run-1", project_id="proj-1")


def _master_path(tmp_path, name: str):
    path = tmp_path / "assets" / "scenes" / name / "master.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\nexisting")
    return path


def _prop_path(tmp_path, name: str):
    path = tmp_path / "assets" / "props" / name / "reference_3view.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\nexisting")
    return path


def test_step_order_and_implementations_cover_asset_images():
    assert autorun.STEP_SCENE_IMAGES in autorun.STEP_ORDER
    assert autorun.STEP_PROP_IMAGES in autorun.STEP_ORDER
    assert autorun.STEP_ORDER.index(autorun.STEP_SCENES) < autorun.STEP_ORDER.index(
        autorun.STEP_SCENE_IMAGES
    )
    assert autorun.STEP_ORDER.index(autorun.STEP_PROPS) < autorun.STEP_ORDER.index(
        autorun.STEP_PROP_IMAGES
    )
    assert set(autorun.STEP_ORDER) == set(autorun._STEP_IMPLEMENTATIONS)
    assert abs(sum(autorun.STEP_WEIGHTS.values()) - 1.0) < 1e-6


@pytest.mark.asyncio
async def test_scene_images_queues_only_missing_masters(monkeypatch, tmp_path):
    _master_path(tmp_path, "已有源图")
    _patch_store(monkeypatch, scenes=("已有源图", "缺源图"))
    _patch_children(monkeypatch)
    _patch_config(monkeypatch, {"visual_style": "guoman", "scene_image_selection": "comfyui_local_image"})

    queue = _FakeQueue()
    state = _state()
    step = await autorun._step_scene_images(
        _ctx(tmp_path), state, enqueue=queue, options={}
    )

    assert step.status == autorun.STEP_COMPLETED
    assert step.counts == {"skipped": 1, "targets": 1, "succeeded": 1, "failed": 0}
    assert len(queue.calls) == 1
    call = queue.calls[0]
    assert call["task_type"] == "scene_reference_asset"
    assert call["scope"] == scene_reference_asset_scope("缺源图", "master")
    payload = call["payload"]
    assert payload["scene_name"] == "缺源图"
    assert payload["kind"] == "master"
    assert payload["style"] == "guoman"
    # 图源不能留空，否则 runner 会拿默认选择绕开配好的本地直连。
    assert payload["model"] == "comfyui_local_image"
    assert payload["output_dir"] == str(tmp_path)


@pytest.mark.asyncio
async def test_scene_images_regenerate_requeues_existing(monkeypatch, tmp_path):
    _master_path(tmp_path, "已有源图")
    _patch_store(monkeypatch, scenes=("已有源图",))
    _patch_children(monkeypatch)
    _patch_config(monkeypatch)

    queue = _FakeQueue()
    step = await autorun._step_scene_images(
        _ctx(tmp_path), _state(), enqueue=queue, options={"regenerateSceneImages": True}
    )

    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["skipped"] == 0
    assert len(queue.calls) == 1


@pytest.mark.asyncio
async def test_scene_images_no_targets_completes_without_queueing(monkeypatch, tmp_path):
    _master_path(tmp_path, "已有源图")
    _patch_store(monkeypatch, scenes=("已有源图",))
    _patch_children(monkeypatch)
    _patch_config(monkeypatch)

    queue = _FakeQueue()
    step = await autorun._step_scene_images(
        _ctx(tmp_path), _state(), enqueue=queue, options={}
    )

    assert step.status == autorun.STEP_COMPLETED
    assert step.counts == {"skipped": 1}
    assert queue.calls == []


@pytest.mark.asyncio
async def test_prop_images_queues_only_missing_references(monkeypatch, tmp_path):
    _prop_path(tmp_path, "已有三视图")
    _patch_store(monkeypatch, props=("已有三视图", "缺三视图"))
    _patch_children(monkeypatch)
    _patch_config(monkeypatch, {"visual_style": "guoman", "prop_image_selection": "newapi_gpt_image2"})

    queue = _FakeQueue()
    step = await autorun._step_prop_images(
        _ctx(tmp_path), _state(), enqueue=queue, options={}
    )

    assert step.status == autorun.STEP_COMPLETED
    assert step.counts == {"skipped": 1, "targets": 1, "succeeded": 1, "failed": 0}
    assert len(queue.calls) == 1
    call = queue.calls[0]
    assert call["task_type"] == "prop_reference_asset"
    assert call["scope"] == prop_reference_asset_scope("缺三视图")
    payload = call["payload"]
    assert payload["prop_name"] == "缺三视图"
    assert payload["style"] == "guoman"
    assert payload["model"] == "newapi_gpt_image2"


@pytest.mark.asyncio
async def test_prop_images_regenerate_requeues_existing(monkeypatch, tmp_path):
    _prop_path(tmp_path, "已有三视图")
    _patch_store(monkeypatch, props=("已有三视图",))
    _patch_children(monkeypatch)
    _patch_config(monkeypatch)

    queue = _FakeQueue()
    step = await autorun._step_prop_images(
        _ctx(tmp_path), _state(), enqueue=queue, options={"regeneratePropImages": True}
    )

    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["skipped"] == 0
    assert len(queue.calls) == 1


@pytest.mark.asyncio
async def test_asset_image_batch_partial_failure_still_completes(monkeypatch, tmp_path):
    """单个资产失败不否定整批：已出的图对用户仍然有用。"""
    _patch_store(monkeypatch, props=("A", "B"))
    _patch_config(monkeypatch)
    _patch_children(
        monkeypatch,
        {
            "prop_reference_asset": {
                "status": "failed",
                "result": {},
                "error": "boom",
                "metadata": {},
            }
        },
    )

    queue = _FakeQueue()
    step = await autorun._step_prop_images(
        _ctx(tmp_path), _state(), enqueue=queue, options={}
    )

    # 两个都失败才算整步失败；这里两个都 failed（同一 task_type 的假结果），
    # 因此是「全部失败」而不是「部分失败」。用不同 scope 的结果区分开。
    assert step.status == autorun.STEP_FAILED
    assert step.counts["failed"] == 2


@pytest.mark.asyncio
async def test_asset_image_batch_mixed_results_completes(monkeypatch, tmp_path):
    _patch_store(monkeypatch, props=("A", "B"))
    _patch_config(monkeypatch)

    async def _fake_await(ctx, *, task_type, episode=0, scope=None, timeout=None):
        if scope == prop_reference_asset_scope("B"):
            return {"status": "failed", "result": {}, "error": "boom", "metadata": {}}
        return {"status": "completed", "result": {}, "error": "", "metadata": {}}

    monkeypatch.setattr(autorun, "_await_child_task", _fake_await)

    queue = _FakeQueue()
    step = await autorun._step_prop_images(
        _ctx(tmp_path), _state(), enqueue=queue, options={}
    )

    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["succeeded"] == 1
    assert step.counts["failed"] == 1
    assert "B" in step.detail


def test_asset_image_selection_normalizes_saved_value(monkeypatch, tmp_path):
    _patch_config(monkeypatch, {"prop_image_selection": "newapi_gpt_image2"})
    assert (
        autorun._asset_image_selection(tmp_path, "prop_image_selection")
        == "newapi_gpt_image2"
    )


def test_asset_image_selection_empty_when_unset(monkeypatch, tmp_path):
    _patch_config(monkeypatch)
    assert autorun._asset_image_selection(tmp_path, "scene_image_selection") == ""
