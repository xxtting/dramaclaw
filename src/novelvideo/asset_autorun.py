"""一键续跑：虾塘资产的串行编排器。

虾塘（资产页）里角色、场景、道具三条链路各自是独立的异步任务，但用户真正想要
的是「按顺序把资产补齐」这件事本身。手工点四轮，每轮都要等一轮任务跑完再点
下一轮，中间还得自己判断「该点哪个了」。本模块把这串流程收进一个可观测、
可中断、可续跑的编排里。

流程：

1. ``characters``      自动获取角色（从知识图谱/结构化分析补齐角色表）
2. ``character_images`` 为所有角色生成肖像图
3. ``scenes``          自动构建场景
4. ``props``           根据剧本自动获取道具

每一步都复用既有 task backend（``build_characters`` / ``character_portrait`` /
``build_scenes`` / ``episode_prop_planner``），而不是在这里重写一遍业务逻辑。
这样「一键续跑」和用户手工点按钮走的是同一批代码与同一套计费口径。

编排本身也是一个 project task（``asset_autorun``），并且登记为 lane-exempt：
它要等的子任务也在 default 通道里，如果编排占用 default 通道，子任务就永远
排不上队。登记成 orchestration 池后，父子可以同时推进。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable

from novelvideo.project_context import ProjectContext
from novelvideo.task_state import get_task_manager
from novelvideo.utils.path_resolver import (
    compute_portrait_path,
    compute_turnaround_path,
)

logger = logging.getLogger("novelvideo.asset_autorun")

# 编排步骤的稳定标识。前端按这个 key 渲染步骤条，不要改名字。
STEP_CHARACTERS = "characters"
STEP_CHARACTER_IMAGES = "character_images"
STEP_CHARACTER_TURNAROUNDS = "character_turnarounds"
STEP_SCENES = "scenes"
STEP_SCENE_IMAGES = "scene_images"
STEP_PROPS = "props"
STEP_PROP_IMAGES = "prop_images"

STEP_ORDER: tuple[str, ...] = (
    STEP_CHARACTERS,
    STEP_CHARACTER_IMAGES,
    STEP_CHARACTER_TURNAROUNDS,
    STEP_SCENES,
    STEP_SCENE_IMAGES,
    STEP_PROPS,
    STEP_PROP_IMAGES,
)

# 每一步对应的展示标题由前端 i18n 提供，后端只给稳定 key。
STEP_TITLES: dict[str, str] = {
    STEP_CHARACTERS: "自动获取角色",
    STEP_CHARACTER_IMAGES: "生成角色图片",
    STEP_CHARACTER_TURNAROUNDS: "生成角色四视图",
    STEP_SCENES: "自动构建场景",
    STEP_SCENE_IMAGES: "生成场景源图",
    STEP_PROPS: "根据剧本获取道具",
    STEP_PROP_IMAGES: "生成道具参考图",
}

# 步骤在总进度里占的权重。出图步骤按资产数量给更多权重。
STEP_WEIGHTS: dict[str, float] = {
    STEP_CHARACTERS: 0.12,
    STEP_CHARACTER_IMAGES: 0.22,
    STEP_CHARACTER_TURNAROUNDS: 0.18,
    STEP_SCENES: 0.10,
    STEP_SCENE_IMAGES: 0.16,
    STEP_PROPS: 0.07,
    STEP_PROP_IMAGES: 0.15,
}

STEP_PENDING = "pending"
STEP_RUNNING = "running"
STEP_COMPLETED = "completed"
STEP_FAILED = "failed"
STEP_SKIPPED = "skipped"

TERMINAL_STEP_STATUSES = frozenset({STEP_COMPLETED, STEP_FAILED, STEP_SKIPPED})

# 子任务轮询参数。子任务通过 task_state 表读终态，不走 Celery 的 result backend，
# 所以这里用短间隔轮询，避免把 API 线程池塞满。
_CHILD_POLL_INTERVAL = 1.5
_CHILD_POLL_TIMEOUT = 3600.0


@dataclass
class StepState:
    """单个步骤的运行态。"""

    key: str
    status: str = STEP_PENDING
    message: str = ""
    detail: str = ""
    progress: float = 0.0
    started_at: float | None = None
    finished_at: float | None = None
    # 该步骤实际产出/处理的条目数，用于前端展示「补了 12 个角色」。
    counts: dict[str, int] = field(default_factory=dict)
    # 失败原因。只在 status == failed 时有意义。
    error: str = ""

    def to_payload(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": STEP_TITLES.get(self.key, self.key),
            "status": self.status,
            "message": self.message,
            "detail": self.detail,
            "progress": round(self.progress, 4),
            "counts": dict(self.counts),
            "error": self.error,
            "startedAt": self.started_at,
            "finishedAt": self.finished_at,
        }


@dataclass
class AutorunState:
    """整条编排的运行态。"""

    run_id: str
    project_id: str
    status: str = STEP_PENDING
    steps: dict[str, StepState] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    error: str = ""
    # 用户主动取消时置位，编排循环在每步边界检查它。
    cancel_requested: bool = False

    def step(self, key: str) -> StepState:
        if key not in self.steps:
            self.steps[key] = StepState(key=key)
        return self.steps[key]

    def overall_progress(self) -> float:
        """按权重折算总进度。

        失败的步骤按其已走完的比例计入，不能直接算 0 —— 否则用户看到进度条
        突然回退到 0%，以为整个流程被重置了。
        """
        total = 0.0
        for key in STEP_ORDER:
            weight = STEP_WEIGHTS.get(key, 0.0)
            step = self.steps.get(key)
            if step is None:
                continue
            if step.status == STEP_COMPLETED or step.status == STEP_SKIPPED:
                total += weight
            elif step.status == STEP_FAILED:
                total += weight * min(max(step.progress, 0.0), 1.0)
            elif step.status == STEP_RUNNING:
                total += weight * min(max(step.progress, 0.0), 1.0)
        return round(min(total, 1.0), 4)

    def to_payload(self) -> dict[str, Any]:
        return {
            "runId": self.run_id,
            "projectId": self.project_id,
            "status": self.status,
            "progress": self.overall_progress(),
            "error": self.error,
            "cancelRequested": self.cancel_requested,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "steps": [self.step(key).to_payload() for key in STEP_ORDER],
        }


class AutorunCancelled(RuntimeError):
    """用户请求取消编排。"""


class AutorunStore:
    """编排运行态的进程内存储。

    编排是「跑几分钟」级别的短命状态，不是需要长期留存的业务数据，所以放在
    进程内的字典里：多副本部署时前端轮询可能落到另一个副本上，那种情况下
    返回「没有正在跑的编排」比返回半个状态更安全 —— 前端会展示为已结束。
    """

    def __init__(self) -> None:
        self._runs: dict[str, AutorunState] = {}
        self._by_project: dict[str, str] = {}

    def create(self, project_id: str, run_id: str) -> AutorunState:
        state = AutorunState(run_id=run_id, project_id=project_id)
        self._runs[run_id] = state
        self._by_project[project_id] = run_id
        return state

    def get(self, run_id: str) -> AutorunState | None:
        return self._runs.get(run_id)

    def latest_for_project(self, project_id: str) -> AutorunState | None:
        run_id = self._by_project.get(project_id)
        if not run_id:
            return None
        return self._runs.get(run_id)

    def drop(self, run_id: str) -> None:
        state = self._runs.get(run_id)
        if state is None:
            return
        self._runs.pop(run_id, None)
        if self._by_project.get(state.project_id) == run_id:
            self._by_project.pop(state.project_id, None)


_store = AutorunStore()


def get_autorun_store() -> AutorunStore:
    return _store


# ── 子任务等待 ───────────────────────────────────────────────────────────────


async def _await_child_task(
    ctx: ProjectContext,
    *,
    task_type: str,
    episode: int = 0,
    scope: str | None = None,
    timeout: float = _CHILD_POLL_TIMEOUT,
) -> dict[str, Any]:
    """等待一个子任务跑到终态，返回它的快照。

    子任务是别人（API 或 runner）排的队，我们只读状态。这里刻意不碰
    ``get_task_manager().get_task_for_project`` 之外的写接口：编排没有资格
    替子任务决定成败。
    """
    manager = get_task_manager()
    deadline = time.monotonic() + timeout
    while True:
        snapshot = manager.get_task_for_project(ctx, task_type, episode, scope=scope)
        if snapshot is not None:
            status = str(getattr(snapshot, "status", "") or "")
            if status in {"completed", "failed", "cancelled"}:
                return {
                    "status": status,
                    "result": getattr(snapshot, "result", None) or {},
                    "error": str(getattr(snapshot, "error", "") or ""),
                    "metadata": getattr(snapshot, "metadata", None) or {},
                }
        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"等待子任务超时: {task_type}/ep{episode}/scope={scope or '-'}"
            )
        await asyncio.sleep(_CHILD_POLL_INTERVAL)


def _result_count(result: dict[str, Any], *keys: str) -> int:
    """从任务结果里取一个计数，取不到就返回 0。

    不同 runner 的结果字段名不统一（``added_characters`` / ``characters`` /
    ``added_scenes`` / ``scenes`` / ``props``），所以这里按候选列表找。
    """
    if not isinstance(result, dict):
        return 0
    for key in keys:
        value = result.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            return value
        if isinstance(value, (list, tuple, set)):
            return len(value)
    return 0


def _child_failed(child: dict[str, Any], label: str) -> str:
    error = str(child.get("error") or "").strip()
    if error:
        return error
    return f"{label}任务失败"


# ── 各步骤实现 ───────────────────────────────────────────────────────────────


async def _step_characters(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
) -> StepState:
    """自动获取角色：复用 ``build_characters`` 任务。"""
    step = state.step(STEP_CHARACTERS)
    step.status = STEP_RUNNING
    step.started_at = time.time()
    step.message = "正在从剧本与知识图谱提取角色"
    step.progress = 0.1

    queued = await enqueue(
        task_type="build_characters",
        product_surface="mainline",
        queue_kind="default",
        episode=0,
        payload={"output_dir": str(ctx.output_dir)},
    )
    if getattr(queued, "task_state", None) is None:
        step.status = STEP_FAILED
        step.error = "角色提取任务入队失败"
        step.finished_at = time.time()
        return step

    step.progress = 0.5
    child = await _await_child_task(ctx, task_type="build_characters")
    if child["status"] != "completed":
        step.status = STEP_FAILED
        step.error = _child_failed(child, "角色提取")
        step.finished_at = time.time()
        return step

    count = _result_count(child["result"], "added_characters", "characters")
    step.status = STEP_COMPLETED
    step.progress = 1.0
    step.counts = {"characters": count}
    step.message = f"已获取 {count} 个角色"
    step.detail = step.message
    step.finished_at = time.time()
    return step


async def _step_character_images(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
) -> StepState:
    """为所有角色生成肖像图。

    每个角色排一个 ``character_portrait`` 任务。为了不让本地算力被一次几十个
    出图任务打满，图片任务并发上限由 ``options['imageConcurrency']`` 控制。
    """
    return await _run_character_image_step(
        ctx,
        state,
        enqueue=enqueue,
        step_key=STEP_CHARACTER_IMAGES,
        task_type="character_portrait",
        mode="portrait",
        scope_suffix="portrait",
        options=options,
        exists_check=lambda name: compute_portrait_path(Path(ctx.output_dir), name),
        label="肖像",
        regenerate_flag="regenerateCharacterImages",
    )


async def _step_character_turnarounds(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
) -> StepState:
    """为所有角色生成四视图（turnaround）。

    四视图是一张「全脸特写 + 正面全身 + 45° 三分全身 + 背面全身」的
    reference sheet，供后续视频生成当角色参照图。它以角色肖像为身份锚点，
    所以肖像那一步必须先跑完。
    """
    return await _run_character_image_step(
        ctx,
        state,
        enqueue=enqueue,
        step_key=STEP_CHARACTER_TURNAROUNDS,
        task_type="character_turnaround",
        mode="turnaround",
        scope_suffix="turnaround",
        options=options,
        exists_check=lambda name: compute_turnaround_path(Path(ctx.output_dir), name),
        label="四视图",
        regenerate_flag="regenerateTurnarounds",
        # 四视图必须有肖像当锚点。没有肖像的角色直接跳过——排队一个注定
        # 失败的任务只会让用户等一轮再看到报错。
        requires_portrait=True,
    )


async def _run_character_image_step(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    step_key: str,
    task_type: str,
    mode: str,
    scope_suffix: str,
    options: dict[str, Any],
    exists_check: Callable[[str], str],
    label: str,
    regenerate_flag: str,
    requires_portrait: bool = False,
) -> StepState:
    """逐角色跑一个出图任务（肖像 / 四视图共用）。"""
    step = state.step(step_key)
    step.status = STEP_RUNNING
    step.started_at = time.time()
    step.message = f"正在准备角色{label}"
    step.progress = 0.05

    from novelvideo.sqlite_store import SQLiteStore

    store = SQLiteStore(
        ctx.owner_project_label,
        output_dir=str(ctx.output_dir),
        state_dir=str(ctx.state_dir),
    )
    try:
        await store.initialize()
        characters = await store.list_characters()
    finally:
        await store.close()

    # 已有图的角色默认跳过，除非用户显式要求重画。
    # 这些图不在角色模型里，是按目录算出来的固定槽位，所以要自己查文件。
    regenerate = bool(options.get(regenerate_flag))
    targets: list[str] = []
    skipped = 0
    missing_anchor = 0
    for character in characters:
        name = str(getattr(character, "name", "") or "").strip()
        if not name:
            continue
        if requires_portrait and not compute_portrait_path(Path(ctx.output_dir), name):
            missing_anchor += 1
            continue
        if not regenerate and exists_check(name):
            skipped += 1
            continue
        targets.append(name)

    step.counts = {"skipped": skipped}
    if not targets:
        step.status = STEP_COMPLETED
        step.progress = 1.0
        if missing_anchor:
            step.counts["missingPortrait"] = missing_anchor
            step.message = (
                f"跳过 {missing_anchor} 个没有肖像的角色，"
                f"其余 {skipped} 个已有{label}跳过"
            )
        else:
            step.message = (
                f"所有角色已有{label}，跳过 {skipped} 个"
                if skipped
                else f"没有需要生成{label}的角色"
            )
        step.detail = step.message
        step.finished_at = time.time()
        return step

    step.message = f"正在为 {len(targets)} 个角色生成{label}"
    style = str(options.get("characterStyle") or "").strip()
    model = str(options.get("characterImageModel") or "").strip()
    if not style or not model:
        # 没显式指定就沿用项目设置，和用户手工点「生成肖像」走同一套默认。
        # 这里不能空着传：出图 runner 拿到空 model 不会自己回落到项目选中的
        # 图像源，会拿默认选择去跑，绕开了用户配好的 ComfyUI 直连。
        from novelvideo.project_config import load_project_config_file_from_state_dir

        config = load_project_config_file_from_state_dir(str(ctx.state_dir))
        if not style:
            style = str(config.get("visual_style") or "chinese_period_drama")
        if not model:
            model = str(
                config.get("character_image_selection")
                or config.get("characterImageSelection")
                or ""
            )
            if model:
                # 存进配置的值可能是过期的选项名。归一化之后才是 runner
                # 真正能用的选择，跟「生成肖像」接口走同一套解析。
                from novelvideo.config import normalize_character_image_selection

                model = normalize_character_image_selection(model)

    concurrency = max(1, int(options.get("imageConcurrency") or 2))
    semaphore = asyncio.Semaphore(concurrency)
    done = 0
    failed = 0
    failures: list[str] = []

    async def _one(name: str) -> None:
        nonlocal done, failed
        async with semaphore:
            scope = f"character:{name}:{scope_suffix}"
            payload: dict[str, Any] = {
                "mode": mode,
                "task_type": task_type,
                "character_name": name,
                "scope": scope,
                "output_dir": str(ctx.output_dir),
            }
            if style:
                payload["style"] = style
            if model:
                payload["model"] = model
            try:
                queued = await enqueue(
                    task_type=task_type,
                    product_surface="mainline",
                    queue_kind="default",
                    episode=0,
                    scope=scope,
                    payload=payload,
                )
                if getattr(queued, "task_state", None) is None:
                    failed += 1
                    failures.append(name)
                    return
                child = await _await_child_task(ctx, task_type=task_type, scope=scope)
                if child["status"] != "completed":
                    failed += 1
                    failures.append(name)
            except Exception as exc:  # noqa: BLE001 - 单个角色失败不应中断整批
                failed += 1
                failures.append(name)
                logger.warning("[asset_autorun] 角色 %s %s失败: %s", name, label, exc)
            finally:
                done += 1
                step.progress = 0.05 + 0.95 * (done / max(len(targets), 1))
                step.message = f"已处理 {done}/{len(targets)} 个角色"

    await asyncio.gather(*(_one(name) for name in targets))

    step.counts = {
        "targets": len(targets),
        "succeeded": len(targets) - failed,
        "failed": failed,
        "skipped": skipped,
    }
    if missing_anchor:
        # 有肖像但没锚点的角色，四视图跑不了。单独标出来，用户能一眼看出
        # 是哪一步没跟上，而不是看到「0 个四视图」猜不出原因。
        step.counts["missingPortrait"] = missing_anchor
    step.finished_at = time.time()
    step.progress = 1.0
    if failed and not (len(targets) - failed):
        step.status = STEP_FAILED
        step.error = f"全部 {failed} 个角色生成{label}失败"
        return step
    if failed:
        # 部分失败不算整步失败：已经有图的角色对用户仍然有用，全盘否定会让
        # 用户丢掉已经生成的资产。
        step.status = STEP_COMPLETED
        step.message = f"成功 {len(targets) - failed} 个，失败 {failed} 个"
        step.detail = "失败角色：" + "、".join(failures[:10])
        return step
    step.status = STEP_COMPLETED
    step.message = f"已为 {len(targets)} 个角色生成{label}"
    step.detail = step.message
    return step


async def _step_scenes(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
) -> StepState:
    """自动构建场景：复用 ``build_scenes`` 任务。"""
    step = state.step(STEP_SCENES)
    step.status = STEP_RUNNING
    step.started_at = time.time()
    step.message = "正在构建场景"
    step.progress = 0.1

    queued = await enqueue(
        task_type="build_scenes",
        product_surface="mainline",
        queue_kind="default",
        episode=0,
        payload={"output_dir": str(ctx.output_dir)},
    )
    if getattr(queued, "task_state", None) is None:
        step.status = STEP_FAILED
        step.error = "场景构建任务入队失败"
        step.finished_at = time.time()
        return step

    step.progress = 0.5
    child = await _await_child_task(ctx, task_type="build_scenes")
    if child["status"] != "completed":
        step.status = STEP_FAILED
        step.error = _child_failed(child, "场景构建")
        step.finished_at = time.time()
        return step

    count = _result_count(child["result"], "added_scenes", "scenes")
    step.status = STEP_COMPLETED
    step.progress = 1.0
    step.counts = {"scenes": count}
    step.message = f"已构建 {count} 个场景"
    step.detail = step.message
    step.finished_at = time.time()
    return step


async def _step_props(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
) -> StepState:
    """根据剧本自动获取道具。

    道具是「按分集发现」的：一个道具是否值得建参考图，取决于本集剧本拿它
    干了什么。所以这里按已有分集逐集跑 ``episode_prop_planner``，由既有的
    ``promote_episode_props_to_global`` 把有情节意义的道具提升成全局道具。

    没有分集时退回到 ``build_props``（图谱全量提取），保证「还没规划分集」的
    项目也能拿到道具。
    """
    step = state.step(STEP_PROPS)
    step.status = STEP_RUNNING
    step.started_at = time.time()
    step.message = "正在按剧本提取道具"
    step.progress = 0.05

    from novelvideo.sqlite_store import SQLiteStore

    store = SQLiteStore(
        ctx.owner_project_label,
        output_dir=str(ctx.output_dir),
        state_dir=str(ctx.state_dir),
    )
    try:
        await store.initialize()
        episodes = await store.list_episodes()
    finally:
        await store.close()

    episode_numbers = sorted(
        {
            int(getattr(ep, "number", 0) or 0)
            for ep in episodes
            if int(getattr(ep, "number", 0) or 0) > 0
        }
    )

    if not episode_numbers:
        step.progress = 0.3
        queued = await enqueue(
            task_type="build_props",
            product_surface="mainline",
            queue_kind="default",
            episode=0,
            payload={},
        )
        if getattr(queued, "task_state", None) is None:
            step.status = STEP_FAILED
            step.error = "道具提取任务入队失败"
            step.finished_at = time.time()
            return step
        child = await _await_child_task(ctx, task_type="build_props")
        if child["status"] != "completed":
            step.status = STEP_FAILED
            step.error = _child_failed(child, "道具提取")
            step.finished_at = time.time()
            return step
        count = _result_count(child["result"], "props")
        step.status = STEP_COMPLETED
        step.progress = 1.0
        step.counts = {"props": count, "episodes": 0}
        step.message = f"已获取 {count} 个道具"
        step.detail = step.message
        step.finished_at = time.time()
        return step

    total = 0
    for index, episode in enumerate(episode_numbers):
        scope = f"prop_run_ep{episode:03d}"
        queued = await enqueue(
            task_type="episode_prop_planner",
            product_surface="mainline",
            queue_kind="default",
            episode=episode,
            scope=scope,
            payload={"asset_kind": "prop", "episode": episode},
        )
        if getattr(queued, "task_state", None) is None:
            logger.warning("[asset_autorun] 第 %s 集道具任务入队失败", episode)
            continue
        child = await _await_child_task(
            ctx, task_type="episode_prop_planner", episode=episode, scope=scope
        )
        if child["status"] != "completed":
            logger.warning(
                "[asset_autorun] 第 %s 集道具任务失败: %s",
                episode,
                child.get("error") or "-",
            )
            continue
        result = child.get("result") or {}
        total += _result_count(result, "total_count", "props")
        step.progress = 0.05 + 0.95 * ((index + 1) / len(episode_numbers))
        step.message = f"已处理 {index + 1}/{len(episode_numbers)} 集"

    step.status = STEP_COMPLETED
    step.progress = 1.0
    step.counts = {"props": total, "episodes": len(episode_numbers)}
    step.message = f"已按剧本获取 {total} 个道具"
    step.detail = step.message
    step.finished_at = time.time()
    return step


def _asset_image_selection(state_dir: Path, config_key: str) -> str:
    """读资产级图源选择，归一化成 runner 能用的选项名。

    编排器不能把 model 留空：出图 runner 拿到空 model 不会回落到项目选中的
    图像源，会拿默认选择去跑，绕开用户配好的本地 ComfyUI 直连。
    """
    from novelvideo.config import normalize_image_generation_selection
    from novelvideo.project_config import load_project_config_file_from_state_dir

    config = load_project_config_file_from_state_dir(str(state_dir))
    saved = str(config.get(config_key) or "").strip()
    return normalize_image_generation_selection(saved) if saved else ""


async def _run_asset_image_batch(
    ctx: ProjectContext,
    step: StepState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
    targets: list[str],
    label: str,
    task_type: str,
    scope_fn: Callable[[str], str],
    payload_fn: Callable[[str], dict[str, Any]],
) -> StepState:
    """并发排一批出图子任务并等终态，与角色图片共用并发与容错口径。

    ``scope_fn`` 复用 ``task_scopes`` 里的稳定标识，让批量入队的任务和
    用户手工点「生成」按钮排的是同一个 key，任务中心不会重复计数。
    """
    concurrency = max(1, int(options.get("imageConcurrency") or 2))
    semaphore = asyncio.Semaphore(concurrency)
    done = 0
    failed = 0
    failures: list[str] = []

    async def _one(name: str) -> None:
        nonlocal done, failed
        async with semaphore:
            scope = scope_fn(name)
            try:
                queued = await enqueue(
                    task_type=task_type,
                    product_surface="mainline",
                    queue_kind="default",
                    episode=0,
                    scope=scope,
                    payload=payload_fn(name),
                )
                if getattr(queued, "task_state", None) is None:
                    failed += 1
                    failures.append(name)
                    return
                child = await _await_child_task(ctx, task_type=task_type, scope=scope)
                if child["status"] != "completed":
                    failed += 1
                    failures.append(name)
            except Exception as exc:  # noqa: BLE001 - 单个资产失败不应中断整批
                failed += 1
                failures.append(name)
                logger.warning(
                    "[asset_autorun] %s %s生成失败: %s", name, label, exc
                )
            finally:
                done += 1
                step.progress = 0.05 + 0.95 * (done / max(len(targets), 1))
                step.message = f"已处理 {done}/{len(targets)} 个{label}"

    await asyncio.gather(*(_one(name) for name in targets))

    step.counts.update(
        {
            "targets": len(targets),
            "succeeded": len(targets) - failed,
            "failed": failed,
        }
    )
    step.finished_at = time.time()
    step.progress = 1.0
    if failed and failed == len(targets):
        step.status = STEP_FAILED
        step.error = f"全部 {failed} 个{label}生成失败"
        return step
    if failed:
        step.status = STEP_COMPLETED
        step.message = f"成功 {len(targets) - failed} 个，失败 {failed} 个"
        step.detail = f"失败{label}：" + "、".join(failures[:10])
        return step
    step.status = STEP_COMPLETED
    step.message = f"已生成 {len(targets)} 个{label}"
    step.detail = step.message
    return step


async def _step_scene_images(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
) -> StepState:
    """为所有场景生成 master 源图（16:9）。"""
    step = state.step(STEP_SCENE_IMAGES)
    step.status = STEP_RUNNING
    step.started_at = time.time()
    step.message = "正在准备场景源图"
    step.progress = 0.05

    from novelvideo.sqlite_store import SQLiteStore
    from novelvideo.utils.path_resolver import compute_scene_master_path

    store = SQLiteStore(
        ctx.owner_project_label,
        output_dir=str(ctx.output_dir),
        state_dir=str(ctx.state_dir),
    )
    try:
        await store.initialize()
        scenes = await store.list_scenes()
    finally:
        await store.close()

    regenerate = bool(options.get("regenerateSceneImages"))
    targets: list[str] = []
    skipped = 0
    for scene in scenes:
        name = str(getattr(scene, "name", "") or "").strip()
        if not name:
            continue
        if not regenerate and compute_scene_master_path(Path(ctx.output_dir), name):
            skipped += 1
            continue
        targets.append(name)

    step.counts = {"skipped": skipped}
    if not targets:
        step.status = STEP_COMPLETED
        step.progress = 1.0
        step.message = f"所有场景已有源图，跳过 {skipped} 个" if skipped else "没有需要生成源图的场景"
        step.detail = step.message
        step.finished_at = time.time()
        return step

    from novelvideo.task_scopes import scene_reference_asset_scope

    style = str(options.get("sceneStyle") or "").strip()
    model = str(options.get("sceneImageModel") or "").strip()
    if not style or not model:
        from novelvideo.project_config import load_project_config_file_from_state_dir

        config = load_project_config_file_from_state_dir(str(ctx.state_dir))
        if not style:
            style = str(config.get("visual_style") or config.get("project_style") or "")
        if not model:
            model = _asset_image_selection(Path(ctx.state_dir), "scene_image_selection")

    step.message = f"正在为 {len(targets)} 个场景生成源图"

    def payload(name: str) -> dict[str, Any]:
        return {
            "scene_name": name,
            "kind": "master",
            "style": style,
            "model": model,
            "output_dir": str(ctx.output_dir),
        }

    return await _run_asset_image_batch(
        ctx,
        step,
        enqueue=enqueue,
        options=options,
        targets=targets,
        label="场景源图",
        task_type="scene_reference_asset",
        scope_fn=lambda name: scene_reference_asset_scope(name, "master"),
        payload_fn=payload,
    )


async def _step_prop_images(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any],
) -> StepState:
    """为所有道具生成三视图参考图。"""
    step = state.step(STEP_PROP_IMAGES)
    step.status = STEP_RUNNING
    step.started_at = time.time()
    step.message = "正在准备道具参考图"
    step.progress = 0.05

    from novelvideo.sqlite_store import SQLiteStore
    from novelvideo.utils.path_resolver import compute_prop_reference_path

    store = SQLiteStore(
        ctx.owner_project_label,
        output_dir=str(ctx.output_dir),
        state_dir=str(ctx.state_dir),
    )
    try:
        await store.initialize()
        props = await store.list_props()
    finally:
        await store.close()

    regenerate = bool(options.get("regeneratePropImages"))
    targets: list[str] = []
    skipped = 0
    for prop in props:
        name = str(getattr(prop, "name", "") or "").strip()
        if not name:
            continue
        if not regenerate and compute_prop_reference_path(Path(ctx.output_dir), name):
            skipped += 1
            continue
        targets.append(name)

    step.counts = {"skipped": skipped}
    if not targets:
        step.status = STEP_COMPLETED
        step.progress = 1.0
        step.message = f"所有道具已有参考图，跳过 {skipped} 个" if skipped else "没有需要生成参考图的道具"
        step.detail = step.message
        step.finished_at = time.time()
        return step

    from novelvideo.task_scopes import prop_reference_asset_scope

    style = str(options.get("propStyle") or "").strip()
    model = str(options.get("propImageModel") or "").strip()
    if not style or not model:
        from novelvideo.project_config import load_project_config_file_from_state_dir

        config = load_project_config_file_from_state_dir(str(ctx.state_dir))
        if not style:
            style = str(config.get("visual_style") or config.get("project_style") or "")
        if not model:
            model = _asset_image_selection(Path(ctx.state_dir), "prop_image_selection")

    step.message = f"正在为 {len(targets)} 个道具生成参考图"

    def payload(name: str) -> dict[str, Any]:
        return {
            "prop_name": name,
            "style": style,
            "model": model,
            "output_dir": str(ctx.output_dir),
        }

    return await _run_asset_image_batch(
        ctx,
        step,
        enqueue=enqueue,
        options=options,
        targets=targets,
        label="道具参考图",
        task_type="prop_reference_asset",
        scope_fn=prop_reference_asset_scope,
        payload_fn=payload,
    )


_STEP_IMPLEMENTATIONS: dict[str, Callable[..., Awaitable[StepState]]] = {
    STEP_CHARACTERS: _step_characters,
    STEP_CHARACTER_IMAGES: _step_character_images,
    STEP_CHARACTER_TURNAROUNDS: _step_character_turnarounds,
    STEP_SCENES: _step_scenes,
    STEP_SCENE_IMAGES: _step_scene_images,
    STEP_PROPS: _step_props,
    STEP_PROP_IMAGES: _step_prop_images,
}


# ── 编排主循环 ───────────────────────────────────────────────────────────────


async def run_autorun(
    ctx: ProjectContext,
    state: AutorunState,
    *,
    enqueue: Callable[..., Awaitable[Any]],
    options: dict[str, Any] | None = None,
    steps: Iterable[str] | None = None,
) -> AutorunState:
    """按顺序跑完各步骤。

    ``steps`` 用于「只跑其中几步」的续跑场景：用户已经跑过角色，只需要继续
    跑剩下的。
    """
    options = options or {}
    selected = tuple(steps) if steps else STEP_ORDER
    state.status = STEP_RUNNING
    state.updated_at = time.time()

    for key in selected:
        if state.cancel_requested:
            raise AutorunCancelled("用户取消了续跑")
        implementation = _STEP_IMPLEMENTATIONS.get(key)
        if implementation is None:
            logger.warning("[asset_autorun] 未知步骤 %s，跳过", key)
            continue
        try:
            await implementation(ctx, state, enqueue=enqueue, options=options)
        except AutorunCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - 单步异常不应让编排进程崩掉
            step = state.step(key)
            step.status = STEP_FAILED
            step.error = str(exc)
            step.finished_at = time.time()
            logger.exception("[asset_autorun] 步骤 %s 异常", key)
        state.updated_at = time.time()
        if state.step(key).status == STEP_FAILED:
            # 后续步骤依赖前一步的产物，前面失败就停在这里，而不是让后面
            # 拿着空数据继续跑出一堆无意义的结果。
            state.status = STEP_FAILED
            state.error = state.step(key).error
            state.updated_at = time.time()
            return state

    state.status = STEP_COMPLETED
    state.updated_at = time.time()
    return state
