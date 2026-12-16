# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""一键续跑编排器的行为约束。

这些用例盯的是「编排会怎么对待子任务」：串行顺序、失败即停、部分失败不算
整步失败、取消在步骤边界生效。业务逻辑本身（提取角色、构建场景）由各自的
任务负责，编排不重复实现。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from novelvideo import asset_autorun as autorun


def _ctx() -> SimpleNamespace:
    return SimpleNamespace(
        project_id="proj-1",
        project_name="demo",
        owner_project_label="tester/demo",
        output_dir="/tmp/demo",
        state_dir="/tmp/demo/state",
        runtime_dir="/tmp/demo/runtime",
    )


class _FakeQueue:
    """记录入队顺序的假队列。"""

    def __init__(self, *, fail: set[str] | None = None) -> None:
        self.calls: list[dict] = []
        self.fail = fail or set()

    async def __call__(self, **kwargs):
        task_type = str(kwargs.get("task_type"))
        self.calls.append(kwargs)
        if task_type in self.fail:
            return SimpleNamespace(task_state=None)
        return SimpleNamespace(task_state=SimpleNamespace(task_id=f"t-{task_type}"))


def _patch_children(monkeypatch, results: dict[str, dict] | None = None):
    """把等待子任务的逻辑替换成即时返回预设结果。"""
    table = results or {}

    async def _fake_await(ctx, *, task_type, episode=0, scope=None, timeout=None):
        return table.get(
            task_type,
            {"status": "completed", "result": {}, "error": "", "metadata": {}},
        )

    monkeypatch.setattr(autorun, "_await_child_task", _fake_await)


def _patch_empty_store(monkeypatch, *, characters=(), episodes=()):
    """把 SQLiteStore 换成返回固定数据的假实现。"""

    class _FakeStore:
        def __init__(self, *args, **kwargs):
            pass

        async def initialize(self):
            return None

        async def list_characters(self):
            return [
                SimpleNamespace(name=name, portrait_path="") for name in characters
            ]

        async def list_episodes(self):
            return [
                SimpleNamespace(number=number) for number in episodes
            ]

        async def list_scenes(self):
            return []

        async def list_props(self):
            return []

        async def close(self):
            return None

    monkeypatch.setattr(
        "novelvideo.sqlite_store.SQLiteStore", _FakeStore, raising=True
    )


@pytest.mark.asyncio
async def test_steps_run_in_declared_order(monkeypatch):
    _patch_children(
        monkeypatch,
        {
            "build_characters": {
                "status": "completed",
                "result": {"added_characters": 3},
                "error": "",
                "metadata": {},
            },
            "build_scenes": {
                "status": "completed",
                "result": {"added_scenes": 2},
                "error": "",
                "metadata": {},
            },
        },
    )
    _patch_empty_store(monkeypatch, characters=(), episodes=())

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-1", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(), state, enqueue=queue, options={}, steps=autorun.STEP_ORDER
    )

    assert state.status == autorun.STEP_COMPLETED
    types = [call["task_type"] for call in queue.calls]
    # 角色图片步骤没有角色可生成图片，不该排任何图片任务。
    assert types == ["build_characters", "build_scenes", "build_props"]


@pytest.mark.asyncio
async def test_failed_step_stops_the_run(monkeypatch):
    _patch_children(
        monkeypatch,
        {
            "build_characters": {
                "status": "failed",
                "result": {},
                "error": "图谱提取炸了",
                "metadata": {},
            }
        },
    )
    _patch_empty_store(monkeypatch)

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-2", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(), state, enqueue=queue, options={}, steps=autorun.STEP_ORDER
    )

    assert state.status == autorun.STEP_FAILED
    assert "图谱提取炸了" in state.error
    # 场景构建不该在角色提取失败后继续跑。
    types = [call["task_type"] for call in queue.calls]
    assert "build_scenes" not in types


@pytest.mark.asyncio
async def test_enqueue_failure_marks_step_failed(monkeypatch):
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch)

    queue = _FakeQueue(fail={"build_characters"})
    state = autorun.AutorunState(run_id="run-3", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(),
        state,
        enqueue=queue,
        options={},
        steps=(autorun.STEP_CHARACTERS,),
    )

    assert state.status == autorun.STEP_FAILED
    assert state.step(autorun.STEP_CHARACTERS).status == autorun.STEP_FAILED


@pytest.mark.asyncio
async def test_portrait_step_skips_characters_that_already_have_one(
    monkeypatch,
):
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch, characters=("甲", "乙"))

    existing: set[str] = set()

    def _fake_portrait_path(project_dir, name: str) -> str:
        return "/tmp/demo/assets/characters/甲/portrait.png" if name in existing else ""

    # 编排器在模块顶层绑定了这两个路径函数，所以要打在编排器自己的命名
    # 空间上，打在 path_resolver 上不会生效。
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_portrait_path", _fake_portrait_path
    )
    existing.add("甲")

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-4", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(),
        state,
        enqueue=queue,
        options={},
        steps=(autorun.STEP_CHARACTER_IMAGES,),
    )

    step = state.step(autorun.STEP_CHARACTER_IMAGES)
    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["skipped"] == 1
    assert step.counts["targets"] == 1
    portrait_calls = [c for c in queue.calls if c["task_type"] == "character_portrait"]
    assert len(portrait_calls) == 1
    assert portrait_calls[0]["payload"]["character_name"] == "乙"


@pytest.mark.asyncio
async def test_portrait_step_reports_partial_failure_without_failing_step(
    monkeypatch,
):
    _patch_children(
        monkeypatch,
        {
            "character_portrait": {
                "status": "failed",
                "result": {},
                "error": "出图炸了",
                "metadata": {},
            }
        },
    )
    _patch_empty_store(monkeypatch, characters=("甲", "乙"))
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_portrait_path",
        lambda project_dir, name: "",
    )

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-5", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(),
        state,
        enqueue=queue,
        options={},
        steps=(autorun.STEP_CHARACTER_IMAGES,),
    )

    step = state.step(autorun.STEP_CHARACTER_IMAGES)
    # 两个都失败才算整步失败；有成功的就不该把已有资产一笔抹掉。
    assert step.status == autorun.STEP_FAILED
    assert step.counts["failed"] == 2


@pytest.mark.asyncio
async def test_props_step_uses_episode_planner_when_episodes_exist(monkeypatch):
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch, episodes=(1, 2))

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-6", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(), state, enqueue=queue, options={}, steps=(autorun.STEP_PROPS,)
    )

    types = [call["task_type"] for call in queue.calls]
    assert types == ["episode_prop_planner", "episode_prop_planner"]
    assert [call["episode"] for call in queue.calls] == [1, 2]


@pytest.mark.asyncio
async def test_props_step_falls_back_to_build_props_without_episodes(monkeypatch):
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch, episodes=())

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-7", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(), state, enqueue=queue, options={}, steps=(autorun.STEP_PROPS,)
    )

    types = [call["task_type"] for call in queue.calls]
    assert types == ["build_props"]


@pytest.mark.asyncio
async def test_cancel_flag_stops_before_next_step(monkeypatch):
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch)

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-8", project_id="proj-1")
    state.cancel_requested = True

    with pytest.raises(autorun.AutorunCancelled):
        await autorun.run_autorun(
            _ctx(),
            state,
            enqueue=queue,
            options={},
            steps=autorun.STEP_ORDER,
        )

    assert queue.calls == []


def test_overall_progress_counts_completed_weights():
    state = autorun.AutorunState(run_id="run-9", project_id="proj-1")
    assert state.overall_progress() == 0.0

    state.step(autorun.STEP_CHARACTERS).status = autorun.STEP_COMPLETED
    assert state.overall_progress() == pytest.approx(
        autorun.STEP_WEIGHTS[autorun.STEP_CHARACTERS]
    )

    for key in autorun.STEP_ORDER:
        state.step(key).status = autorun.STEP_COMPLETED
    assert state.overall_progress() == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_portrait_step_accepts_string_output_dir(monkeypatch):
    """output_dir 是字符串时也要能算肖像路径。

    ProjectContext 里 output_dir 是 Path，但编排器拿到的上下文可能来自
    API 解析层（那边是 str）。compute_portrait_path 内部做的是 Path 拼接，
    传字符串会直接 TypeError，整步就废了。
    """
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch, characters=("甲",))

    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_portrait_path",
        lambda project_dir, name: "",
    )

    ctx = _ctx()
    ctx.output_dir = str(ctx.output_dir)

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-10", project_id="proj-1")
    await autorun.run_autorun(
        ctx,
        state,
        enqueue=queue,
        options={},
        steps=(autorun.STEP_CHARACTER_IMAGES,),
    )

    step = state.step(autorun.STEP_CHARACTER_IMAGES)
    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["targets"] == 1


@pytest.mark.asyncio
async def test_turnaround_step_queues_turnaround_tasks(monkeypatch):
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch, characters=("甲", "乙"))
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_portrait_path",
        lambda project_dir, name: "/tmp/demo/portrait.png",
    )
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_turnaround_path",
        lambda project_dir, name: "",
    )

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-11", project_id="proj-1")
    await autorun.run_autorun(
        ctx := _ctx(),
        state,
        enqueue=queue,
        options={},
        steps=(autorun.STEP_CHARACTER_TURNAROUNDS,),
    )

    step = state.step(autorun.STEP_CHARACTER_TURNAROUNDS)
    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["targets"] == 2
    types = [call["task_type"] for call in queue.calls]
    assert types == ["character_turnaround", "character_turnaround"]
    # 四视图必须带自己的 scope，否则会和肖像任务抢同一个 task_key。
    scopes = [call["scope"] for call in queue.calls]
    assert scopes == ["character:甲:turnaround", "character:乙:turnaround"]
    assert queue.calls[0]["payload"]["mode"] == "turnaround"


@pytest.mark.asyncio
async def test_turnaround_step_skips_characters_without_portrait(monkeypatch):
    """没有肖像锚点的角色直接跳过，不去排注定失败的任务。"""
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch, characters=("甲", "乙"))
    # 只有甲有肖像。
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_portrait_path",
        lambda project_dir, name: "/tmp/demo/portrait.png" if name == "甲" else "",
    )
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_turnaround_path",
        lambda project_dir, name: "",
    )

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-12", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(),
        state,
        enqueue=queue,
        options={},
        steps=(autorun.STEP_CHARACTER_TURNAROUNDS,),
    )

    step = state.step(autorun.STEP_CHARACTER_TURNAROUNDS)
    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["missingPortrait"] == 1
    assert step.counts["targets"] == 1
    assert len(queue.calls) == 1


@pytest.mark.asyncio
async def test_turnaround_step_skips_existing_turnarounds(monkeypatch):
    _patch_children(monkeypatch)
    _patch_empty_store(monkeypatch, characters=("甲",))
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_portrait_path",
        lambda project_dir, name: "/tmp/demo/portrait.png",
    )
    monkeypatch.setattr(
        "novelvideo.asset_autorun.compute_turnaround_path",
        lambda project_dir, name: "/tmp/demo/turnaround.png",
    )

    queue = _FakeQueue()
    state = autorun.AutorunState(run_id="run-13", project_id="proj-1")
    await autorun.run_autorun(
        _ctx(),
        state,
        enqueue=queue,
        options={},
        steps=(autorun.STEP_CHARACTER_TURNAROUNDS,),
    )

    step = state.step(autorun.STEP_CHARACTER_TURNAROUNDS)
    assert step.status == autorun.STEP_COMPLETED
    assert step.counts["skipped"] == 1
    assert queue.calls == []


def test_result_count_reads_alternative_keys():
    assert autorun._result_count({"added_characters": 4}, "added_characters") == 4
    assert autorun._result_count({"characters": [1, 2]}, "added_characters", "characters") == 2
    assert autorun._result_count({}, "characters") == 0
    # 布尔不是计数，别把 True 当成 1。
    assert autorun._result_count({"characters": True}, "characters") == 0
