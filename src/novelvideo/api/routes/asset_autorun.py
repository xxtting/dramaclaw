"""一键续跑 API：虾塘资产的串行编排入口。

对外三个动作：

- ``POST /projects/{project}/assets/auto-run``        启动一次续跑
- ``GET  /projects/{project}/assets/auto-run``        查询当前续跑状态
- ``POST /projects/{project}/assets/auto-run/cancel`` 取消正在跑的续跑

编排本身不放进 task backend 的队列里跑，而是由 API 进程内的后台协程驱动：
续跑要串行等四五个子任务，每个子任务都是自己排的队。走队列意味着编排占用
一个执行通道去等子任务，而子任务也在同一个通道里排队 —— 父子互相等死。
放在 API 进程里跑，编排只读子任务状态，不占任何通道。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from novelvideo.api.auth import get_api_user
from novelvideo.api.deps import resolve_project_scope
from novelvideo.asset_autorun import (
    STEP_ORDER,
    AutorunCancelled,
    AutorunState,
    get_autorun_store,
    run_autorun,
)
from novelvideo.ports import get_task_backend

logger = logging.getLogger("novelvideo.api.asset_autorun")

router = APIRouter()


class AutoRunRequest(BaseModel):
    """一键续跑参数。"""

    # 只跑其中几步；为空表示按默认顺序全跑。
    steps: list[str] | None = None
    # 角色已有肖像时是否重画。
    regenerateCharacterImages: bool = False
    # 角色已有四视图时是否重画。
    regenerateTurnarounds: bool = False
    # 场景已有 master 源图 / 道具已有三视图时是否重画。
    regenerateSceneImages: bool = False
    regeneratePropImages: bool = False
    # 图片并发上限。太高会把本地算力打满，太低又拖时间。
    imageConcurrency: int = 2
    # 角色出图风格与模型；留空表示沿用项目设置。
    characterStyle: str | None = None
    characterImageModel: str | None = None


class AutoRunCancelResponse(BaseModel):
    ok: bool
    cancelled: bool = False
    message: str = ""


# 编排协程的强引用。asyncio 只持有弱引用，不留一份的话协程可能在跑到
# 一半时被回收，续跑就会静默停在中途。
_background_tasks: set[asyncio.Task] = set()


def _selected_steps(steps: list[str] | None) -> tuple[str, ...]:
    if not steps:
        return STEP_ORDER
    selected = tuple(step for step in STEP_ORDER if step in set(steps))
    return selected or STEP_ORDER


@router.post("/projects/{project}/assets/auto-run")
async def start_asset_autorun(
    project: str,
    body: AutoRunRequest | None = None,
    user: dict = Depends(get_api_user),
):
    """启动一次一键续跑。"""
    resolved = await resolve_project_scope(project, user, required_role="editor")
    ctx = resolved.ctx
    if ctx is None:
        return {
            "ok": False,
            "error": "一键续跑需要 project context",
        }

    body = body or AutoRunRequest()
    store = get_autorun_store()
    existing = store.latest_for_project(ctx.project_id)
    if existing is not None and existing.status in {"pending", "running"}:
        return {
            "ok": False,
            "error": "该项目已有正在运行的续跑任务",
            "data": existing.to_payload(),
        }

    state = store.create(ctx.project_id, str(uuid.uuid4()))
    steps = _selected_steps(body.steps)
    options: dict[str, Any] = {
        "regenerateCharacterImages": bool(body.regenerateCharacterImages),
        "regenerateTurnarounds": bool(body.regenerateTurnarounds),
        "regenerateSceneImages": bool(body.regenerateSceneImages),
        "regeneratePropImages": bool(body.regeneratePropImages),
        "imageConcurrency": max(1, int(body.imageConcurrency or 2)),
        "characterStyle": str(body.characterStyle or ""),
        "characterImageModel": str(body.characterImageModel or ""),
    }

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
                steps=steps,
            )
        except AutorunCancelled:
            state.status = "cancelled"
            state.error = ""
            logger.info("[asset_autorun] 运行 %s 已取消", state.run_id)
        except Exception as exc:  # noqa: BLE001 - 后台协程不能把异常吞掉
            state.status = "failed"
            state.error = str(exc)
            logger.exception("[asset_autorun] 运行 %s 异常", state.run_id)
        finally:
            state.updated_at = time.time()

    # 编排协程挂在 API 进程的事件循环上。它不持有任何执行通道，只负责等
    # 子任务的 task_state 变终态。
    task = asyncio.create_task(_drive())
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return {
        "ok": True,
        "data": state.to_payload(),
        "run_id": state.run_id,
        "message": "续跑任务已启动",
    }


@router.get("/projects/{project}/assets/auto-run")
async def get_asset_autorun(
    project: str,
    user: dict = Depends(get_api_user),
):
    """查询当前续跑状态。"""
    resolved = await resolve_project_scope(project, user, required_role="viewer")
    ctx = resolved.ctx
    if ctx is None:
        return {"ok": False, "error": "一键续跑需要 project context"}

    store = get_autorun_store()
    state = store.latest_for_project(ctx.project_id)
    if state is None:
        return {"ok": True, "data": None}
    return {"ok": True, "data": state.to_payload()}


@router.post("/projects/{project}/assets/auto-run/cancel")
async def cancel_asset_autorun(
    project: str,
    user: dict = Depends(get_api_user),
):
    """取消正在跑的续跑。

    取消是协作式的：编排在每个步骤边界检查取消标记。已经在跑的那一步会被
    跑完（图片生成这类任务没法安全地中途掐断），然后不再进入下一步。
    """
    resolved = await resolve_project_scope(project, user, required_role="editor")
    ctx = resolved.ctx
    if ctx is None:
        return {"ok": False, "error": "一键续跑需要 project context"}

    store = get_autorun_store()
    state = store.latest_for_project(ctx.project_id)
    if state is None:
        return {"ok": False, "error": "当前没有正在运行的续跑任务"}
    if state.status not in {"pending", "running"}:
        return {
            "ok": True,
            "cancelled": False,
            "message": f"续跑已处于 {state.status} 状态",
            "data": state.to_payload(),
        }

    state.cancel_requested = True
    return {
        "ok": True,
        "cancelled": True,
        "message": "已请求取消，当前步骤完成后停止",
        "data": state.to_payload(),
    }
