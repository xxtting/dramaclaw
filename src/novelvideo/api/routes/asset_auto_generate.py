"""版面级「重新生成」API：把某个虾塘版面的所有图片按当前配置重新出一遍。

和 ``asset_autorun`` 的区别：

- 一键续跑是**项目级单例编排**：状态写在 ``AutorunStore``，前端用续跑面板
  展示整条链路的 7 个步骤，一个项目同时只能跑一次，且默认只补缺失的图片。
- 这里是**版面级独立运行**：按 ``(project_id, section)`` 各持一份运行态，
  不写 ``AutorunStore``、不打开续跑面板、不拦截其他版面；不同版面可以各自
  启动，互不阻塞，也不会把一键续跑的状态覆盖掉。

语义是「重新生成」而非「补全」：启动时按版面把编排器对应的 ``regenerate*``
开关全部打开，跳过「已有图就跳过」的检查，该版面的每一张图片都会重新出。
这样用户改完项目风格 / 图源后，点一次即可把整版图片按新配置重刷。

步骤实现直接复用 ``asset_autorun.run_autorun``（只传该版面的 steps），所以
每个子任务仍走与用户手工点「生成」相同的 task_type / scope / 出图配置。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from novelvideo.api.auth import get_api_user
from novelvideo.api.deps import resolve_project_scope
from novelvideo.asset_autorun import (
    STEP_CHARACTER_IMAGES,
    STEP_CHARACTER_TURNAROUNDS,
    STEP_PROP_IMAGES,
    STEP_PROPS,
    STEP_SCENE_IMAGES,
    AutorunCancelled,
    AutorunState,
    run_autorun,
)
from novelvideo.ports import get_task_backend

logger = logging.getLogger("novelvideo.api.asset_auto_generate")

router = APIRouter()

# 每个版面只跑自己需要的图片步骤；「自动提取」「一键四视图」是版面里的
# 额外独立动作，各占一个 section，不与主打版面共用运行状态。
SECTION_STEPS: dict[str, tuple[str, ...]] = {
    "characters": (STEP_CHARACTER_IMAGES, STEP_CHARACTER_TURNAROUNDS),
    "scenes": (STEP_SCENE_IMAGES,),
    "props": (STEP_PROP_IMAGES,),
    "props_extract": (STEP_PROPS,),
    "character_turnarounds": (STEP_CHARACTER_TURNAROUNDS,),
}

# 「重新生成」的核心：把该 section 图片步骤的 regenerate 开关全部打开。
# 编排器里每个图片步骤都读对应的 flag，True 时不再检查已有成品图，
# 于是该版面所有角色 / 场景 / 道具都会被重新排队出图。
# 「一键四视图」= 只重刷四视图这一步：没有四视图的会生成，已有的会重画。
SECTION_REGENERATE_FLAGS: dict[str, tuple[str, ...]] = {
    "characters": ("regenerateCharacterImages", "regenerateTurnarounds"),
    "scenes": ("regenerateSceneImages",),
    "props": ("regeneratePropImages",),
    "props_extract": (),
    "character_turnarounds": ("regenerateTurnarounds",),
}

SECTION_TITLES: dict[str, str] = {
    "characters": "角色版面重新生成",
    "scenes": "场景版面重新生成",
    "props": "道具版面重新生成",
    "props_extract": "道具自动提取",
    "character_turnarounds": "角色一键四视图",
}

ACTIVE_STATUSES = frozenset({"pending", "running"})


class AutoGenerateRequest(BaseModel):
    """启动某个版面的重新生成。

    重新生成是全量重刷，不提供「只补缺失」的开关——那个语义属于一键续跑。
    风格 / 图源留空时由编排器回落到项目当前配置，改完风格点一次即可生效。
    """

    section: str
    imageConcurrency: int = 2
    characterStyle: str | None = None
    characterImageModel: str | None = None


class AutoGenerateCancelRequest(BaseModel):
    section: str


@dataclass
class SectionRun:
    """一次版面级重新生成的运行态。"""

    run_id: str
    project_id: str
    section: str
    state: AutorunState = field(default_factory=lambda: AutorunState("", ""))

    @property
    def steps(self) -> tuple[str, ...]:
        return SECTION_STEPS[self.section]

    def progress(self) -> float:
        # 只按本版面选中的步骤等权折算；不能用 AutorunState.overall_progress()，
        # 那个按整条链路 7 步的权重算，单版面跑到头也到不了 100%。
        values = [
            min(max(self.state.step(key).progress, 0.0), 1.0)
            for key in self.steps
        ]
        if self.state.status in {"completed", "cancelled"}:
            return 1.0
        return round(sum(values) / max(len(values), 1), 4)

    def to_payload(self) -> dict[str, Any]:
        return {
            "runId": self.run_id,
            "projectId": self.project_id,
            "section": self.section,
            "title": SECTION_TITLES.get(self.section, self.section),
            "status": self.state.status,
            "progress": self.progress(),
            "error": self.state.error,
            "cancelRequested": self.state.cancel_requested,
            "createdAt": self.state.created_at,
            "updatedAt": self.state.updated_at,
            "steps": [self.state.step(key).to_payload() for key in self.steps],
        }


class SectionRunStore:
    """按 (项目, 版面) 保存最近一次运行，进程内即可（与编排器同口径）。"""

    def __init__(self) -> None:
        self._latest: dict[tuple[str, str], SectionRun] = {}

    def latest(self, project_id: str, section: str) -> SectionRun | None:
        return self._latest.get((project_id, section))

    def put(self, run: SectionRun) -> None:
        self._latest[(run.project_id, run.section)] = run

    def all_for_project(self, project_id: str) -> list[SectionRun]:
        return [
            run
            for (pid, _), run in self._latest.items()
            if pid == project_id
        ]


_store = SectionRunStore()


def get_section_run_store() -> SectionRunStore:
    return _store


# 编排协程的强引用：asyncio 只持弱引用，不留会被中途回收。
_background_tasks: set[asyncio.Task] = set()


def _options(body: AutoGenerateRequest) -> dict[str, Any]:
    """按版面构造编排器选项，强制全量重刷该版面的图片。

    regenerate 开关不接受前端传值：这个端点存在的意义就是「重新生成」，
    允许关掉会让它退化成另一个功能（一键续跑只补缺失）。
    """
    options: dict[str, Any] = {
        "regenerateCharacterImages": False,
        "regenerateTurnarounds": False,
        "regenerateSceneImages": False,
        "regeneratePropImages": False,
        "imageConcurrency": max(1, int(body.imageConcurrency or 1)),
        "characterStyle": str(body.characterStyle or ""),
        "characterImageModel": str(body.characterImageModel or ""),
    }
    for flag in SECTION_REGENERATE_FLAGS[body.section]:
        options[flag] = True
    return options


@router.post("/projects/{project}/assets/auto-generate")
async def start_asset_auto_generate(
    project: str,
    body: AutoGenerateRequest,
    user: dict = Depends(get_api_user),
):
    """启动某个版面的重新生成，只跑该版面需要的步骤，且全量重刷。"""
    resolved = await resolve_project_scope(project, user, required_role="editor")
    ctx = resolved.ctx
    if ctx is None:
        return {"ok": False, "error": "重新生成需要 project context"}
    if body.section not in SECTION_STEPS:
        return {"ok": False, "error": f"未知版面 {body.section}"}

    store = get_section_run_store()
    existing = store.latest(ctx.project_id, body.section)
    if existing is not None and existing.state.status in ACTIVE_STATUSES:
        return {
            "ok": False,
            "error": "该版面的重新生成正在运行中",
            "data": existing.to_payload(),
        }

    state = AutorunState(str(uuid.uuid4()), ctx.project_id)
    run = SectionRun(run_id=state.run_id, project_id=ctx.project_id, section=body.section, state=state)
    store.put(run)
    options = _options(body)
    backend = get_task_backend()

    async def _enqueue(**kwargs: Any):
        return await backend.enqueue_project_task(ctx, **kwargs)

    async def _drive() -> None:
        try:
            await run_autorun(
                ctx,
                state,
                enqueue=_enqueue,
                options=options,
                steps=run.steps,
            )
        except AutorunCancelled:
            state.status = "cancelled"
            state.error = ""
            logger.info("[asset_auto_generate] %s %s 已取消", run.section, state.run_id)
        except Exception as exc:  # noqa: BLE001 - 后台协程不能吞异常
            state.status = "failed"
            state.error = str(exc)
            logger.exception("[asset_auto_generate] %s %s 异常", run.section, state.run_id)
        finally:
            state.updated_at = time.time()

    task = asyncio.create_task(_drive())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return {
        "ok": True,
        "data": run.to_payload(),
        "message": "已启动该版面的重新生成",
    }


@router.get("/projects/{project}/assets/auto-generate")
async def get_asset_auto_generate(
    project: str,
    section: str | None = None,
    user: dict = Depends(get_api_user),
):
    """查询某版面（或全部版面）最近一次重新生成的状态。"""
    resolved = await resolve_project_scope(project, user, required_role="viewer")
    ctx = resolved.ctx
    if ctx is None:
        return {"ok": False, "error": "重新生成需要 project context"}

    store = get_section_run_store()
    if section is not None:
        if section not in SECTION_STEPS:
            return {"ok": False, "error": f"未知版面 {section}"}
        run = store.latest(ctx.project_id, section)
        return {"ok": True, "data": run.to_payload() if run else None}
    return {
        "ok": True,
        "data": [run.to_payload() for run in store.all_for_project(ctx.project_id)],
    }


@router.post("/projects/{project}/assets/auto-generate/cancel")
async def cancel_asset_auto_generate(
    project: str,
    body: AutoGenerateCancelRequest,
    user: dict = Depends(get_api_user),
):
    """请求取消某版面的重新生成（协作式，在步骤边界生效）。"""
    resolved = await resolve_project_scope(project, user, required_role="editor")
    ctx = resolved.ctx
    if ctx is None:
        return {"ok": False, "error": "重新生成需要 project context"}
    if body.section not in SECTION_STEPS:
        return {"ok": False, "error": f"未知版面 {body.section}"}

    run = get_section_run_store().latest(ctx.project_id, body.section)
    if run is None or run.state.status not in ACTIVE_STATUSES:
        return {"ok": True, "cancelled": False, "message": "该版面当前没有运行中的重新生成"}

    run.state.cancel_requested = True
    return {
        "ok": True,
        "cancelled": True,
        "message": "已请求取消，当前步骤完成后停止",
        "data": run.to_payload(),
    }
