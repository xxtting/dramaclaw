"""Celery runner for character portrait and identity image assets."""

from __future__ import annotations

import asyncio
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from novelvideo.project_context import ProjectContext
from novelvideo.task_backend.cancel import await_envelope_with_cancel_watch
from novelvideo.task_backend.registry import register_project_task_runner
from novelvideo.task_state import get_task_manager
from novelvideo.egress_context import (
    TRUSTED_EGRESS_CONTEXT_KEY,
    TrustedEgressContext,
    TrustedRunnerEnvelope,
)


def _image_egress_context(envelope: dict[str, Any]) -> TrustedEgressContext | None:
    if type(envelope) is not TrustedRunnerEnvelope:
        return None
    context = envelope.get(TRUSTED_EGRESS_CONTEXT_KEY)
    if type(context) is not TrustedEgressContext:
        raise TypeError("trusted runner envelope is missing egress context")
    return context


def _safe_asset_name(name: str) -> str:
    return re.sub(r'[/\\:*?"<>|]', "_", str(name or "").strip()) or "untitled"


# 人物参数里性别/年龄段存的是枚举原值（男/女、child/youth/middle/elder）。
# 图像模型对中英双写的自然语言更稳，出提示词时补一层可读标签。
_GENDER_LABELS = {
    "男": "男性 (male)",
    "女": "女性 (female)",
    "male": "男性 (male)",
    "female": "女性 (female)",
}
_AGE_GROUP_LABELS = {
    "child": "儿童 (child)",
    "youth": "青年 (young adult)",
    "middle": "中年 (middle-aged)",
    "elder": "老年 (elderly)",
}


def _build_turnaround_prompt(character) -> str:
    """把角色「人物参数」拼成四视图的总提示词。

    四视图是角色级资产，外貌描述必须来自角色档案本身的人物参数，而不是
    某个 identity 的服装描述，也不是角色级的默认服装字段：
    性别 + 年龄段 + 身形 + 描述 + 面部提示词，按这个顺序拼接，缺失的字段跳过。
    """

    def field(name: str) -> str:
        return str(getattr(character, name, "") or "").strip()

    lines: list[str] = []
    gender = field("gender")
    if gender:
        lines.append(f"性别/Gender: {_GENDER_LABELS.get(gender.lower(), gender)}")
    age_group = field("age_group")
    if age_group:
        lines.append(
            f"年龄段/Age group: {_AGE_GROUP_LABELS.get(age_group.lower(), age_group)}"
        )
    body_type = field("body_type")
    if body_type:
        lines.append(f"身形/Body build: {body_type}")
    description = field("description")
    if description:
        lines.append(f"角色描述/Description: {description}")
    face_prompt = field("face_prompt")
    if face_prompt:
        lines.append(f"面部特征/Face: {face_prompt}")
    return "\n".join(lines)


def _strip_known_style_prefix(prompt: str) -> str:
    text = str(prompt or "").strip()
    prefixes = [
        "写实古装剧风格，",
        "写实古装剧风格,",
        "anime style,",
        "anime风格，",
        "动漫风格，",
        "蜘蛛宇宙风格，",
        "蜘蛛宇宙风格,",
        "realistic style,",
        "chinese period drama style,",
    ]
    for prefix in prefixes:
        if text.lower().startswith(prefix.lower()):
            return text[len(prefix) :].strip()
    return text


def _asset_suffix() -> str:
    return datetime.now().strftime("%Y%m%d%H%M%S%f")


def _archive_existing_asset(path: Path) -> Path | None:
    if not path.exists():
        return None
    archived = path.with_name(f"{path.stem}_{_asset_suffix()}{path.suffix}")
    path.replace(archived)
    return archived


def _replace_canonical_asset(source_path: Path, target_path: Path) -> Path:
    if not source_path.exists() or source_path.stat().st_size <= 0:
        raise RuntimeError("图像模型未返回有效文件")
    target_path.parent.mkdir(parents=True, exist_ok=True)
    archived = _archive_existing_asset(target_path)
    try:
        shutil.move(str(source_path), str(target_path))
    except Exception:
        if archived is not None and archived.exists() and not target_path.exists():
            archived.replace(target_path)
        raise
    return target_path


def _find_identity(character, identity_id: str, identity_name: str):
    for identity in character.identities or []:
        if identity_id and identity.identity_id == identity_id:
            return identity
        if identity_name and identity.identity_name == identity_name:
            return identity
    return None


def run_character_image(envelope: dict[str, Any], ctx: ProjectContext) -> dict[str, Any] | None:
    return asyncio.run(
        await_envelope_with_cancel_watch(
            _run_character_image(envelope, ctx),
            envelope,
            task_type=str(envelope.get("task_type") or "character_portrait"),
        )
    )


async def _run_character_image(
    envelope: dict[str, Any],
    ctx: ProjectContext,
) -> dict[str, Any] | None:
    from novelvideo.cognee import CogneeStore
    from novelvideo.project_config import load_project_config_file_from_state_dir

    payload = envelope.get("payload") or {}
    mode = str(payload["mode"])
    character_name = str(payload["character_name"])
    identity_id = str(payload.get("identity_id") or "")
    identity_name = str(payload.get("identity_name") or "")
    style = str(payload.get("style") or "")
    model = str(payload.get("model") or "")
    output_dir = Path(str(payload.get("output_dir") or ctx.output_dir))
    task_type = str(envelope.get("task_type") or payload.get("task_type") or "character_portrait")
    scope = envelope.get("scope") or payload.get("scope")
    manager = get_task_manager()
    egress_context = _image_egress_context(envelope)

    def update(progress: float, current_task: str) -> None:
        manager.update_progress_for_project(
            ctx,
            task_type,
            0,
            scope=scope,
            progress=progress,
            current_task=current_task,
            logs=[current_task],
        )

    update(0.10, "加载角色数据...")
    store = CogneeStore(
        ctx.owner_project_label,
        output_dir=str(output_dir),
        state_dir=str(ctx.state_dir),
    )
    await store.initialize()
    await store.load_graph_state()
    try:
        character = await store.get_character_from_graph(character_name)
        if character is None:
            raise RuntimeError(f"找不到角色: {character_name}")
        project_config = load_project_config_file_from_state_dir(ctx.state_dir)
        ethnicity = project_config.get("ethnicity", "Chinese")

        update(0.25, "准备生成参数...")
        if mode == "portrait":
            output_path = await _generate_character_portrait(
                character=character,
                ethnicity=ethnicity,
                state_dir=str(ctx.state_dir),
                output_dir=output_dir,
                style=style,
                model=model,
                task_type=task_type,
                scope=str(scope or ""),
                update=update,
                egress_context=egress_context,
            )
        elif mode == "identity_portrait":
            output_path = await _generate_identity_portrait(
                store=store,
                character=character,
                ethnicity=ethnicity,
                state_dir=str(ctx.state_dir),
                identity_id=identity_id,
                identity_name=identity_name,
                output_dir=output_dir,
                style=style,
                model=model,
                task_type=task_type,
                scope=str(scope or ""),
                update=update,
                egress_context=egress_context,
            )
        elif mode == "identity_image":
            output_path = await _generate_identity_image(
                character=character,
                ethnicity=ethnicity,
                state_dir=str(ctx.state_dir),
                identity_id=identity_id,
                identity_name=identity_name,
                output_dir=output_dir,
                style=style,
                model=model,
                task_type=task_type,
                scope=str(scope or ""),
                update=update,
                egress_context=egress_context,
            )
        elif mode == "turnaround":
            output_path = await _generate_character_turnaround(
                character=character,
                ethnicity=ethnicity,
                state_dir=str(ctx.state_dir),
                output_dir=output_dir,
                style=style,
                model=model,
                task_type=task_type,
                scope=str(scope or ""),
                update=update,
                egress_context=egress_context,
            )
        else:
            raise RuntimeError(f"未知角色图像生成模式: {mode}")
        if mode in {"portrait", "turnaround"}:
            await store.sqlite_store.touch_character_asset(character.name)
        return {
            "mode": mode,
            "character_name": character.name,
            "identity_id": identity_id,
            "identity_name": identity_name,
            "path": str(output_path),
        }
    finally:
        await store.close()


async def _generate_character_portrait(
    *,
    character,
    ethnicity: str,
    state_dir: str,
    output_dir: Path,
    style: str,
    model: str,
    task_type: str,
    scope: str,
    update,
    egress_context: TrustedEgressContext | None = None,
) -> Path:
    from novelvideo.generators import generate_character_reference_unified

    face_prompt = str(character.face_prompt or "").strip()
    if not face_prompt:
        raise RuntimeError("请先设置面部特征 (face_prompt)")
    char_assets_dir = output_dir / "assets" / "characters" / character.name
    portrait_path = char_assets_dir / "portrait.png"
    temp_dir = char_assets_dir / f".tmp_portrait_{_asset_suffix()}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        update(0.45, "调用图像模型生成角色 Portrait...")
        paths = await generate_character_reference_unified(
            character_name=character.name,
            appearance_prompt=_strip_known_style_prefix(face_prompt),
            output_dir=str(temp_dir),
            count=1,
            use_mock=False,
            style=style,
            ethnicity=ethnicity,
            model=model,
            project_dir=str(output_dir),
            state_dir=state_dir,
            usage_task_type=task_type,
            usage_scope=scope,
            raise_on_error=True,
            egress_context=egress_context,
        )
        if not paths:
            raise RuntimeError("角色 Portrait 生成失败")
        return _replace_canonical_asset(Path(paths[0]), portrait_path)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


async def _generate_identity_portrait(
    *,
    store,
    character,
    ethnicity: str,
    state_dir: str,
    identity_id: str,
    identity_name: str,
    output_dir: Path,
    style: str,
    model: str,
    task_type: str,
    scope: str,
    update,
    egress_context: TrustedEgressContext | None = None,
) -> Path:
    from novelvideo.generators import generate_character_reference_unified

    identity = _find_identity(character, identity_id, identity_name)
    if identity is None:
        raise RuntimeError(f"找不到身份: {identity_id or identity_name}")
    face_prompt = str(identity.face_prompt or "").strip()
    if not face_prompt:
        raise RuntimeError("该身份无 face_prompt，无需独立 Portrait")
    safe_name = _safe_asset_name(identity.identity_name)
    id_dir = output_dir / "assets" / "characters" / character.name / "identities"
    portrait_path = id_dir / f"{character.name}_{safe_name}_portrait.png"
    temp_dir = id_dir / f".tmp_identity_portrait_{safe_name}_{_asset_suffix()}"
    temp_dir.mkdir(parents=True, exist_ok=True)
    try:
        update(0.45, "调用图像模型生成身份 Portrait...")
        paths = await generate_character_reference_unified(
            character_name=character.name,
            appearance_prompt=_strip_known_style_prefix(face_prompt),
            output_dir=str(temp_dir),
            count=1,
            use_mock=False,
            style=style,
            ethnicity=ethnicity,
            model=model,
            project_dir=str(output_dir),
            state_dir=state_dir,
            usage_task_type=task_type,
            usage_scope=scope,
            identity_name=identity.identity_name,
            raise_on_error=True,
            egress_context=egress_context,
        )
        if not paths:
            raise RuntimeError("身份 Portrait 生成失败")
        _replace_canonical_asset(Path(paths[0]), portrait_path)
        await store.update_character_identity(
            character.name,
            identity.identity_id,
            portrait_image=str(portrait_path),
        )
        return portrait_path
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


async def _generate_identity_image(
    *,
    character,
    ethnicity: str,
    state_dir: str,
    identity_id: str,
    identity_name: str,
    output_dir: Path,
    style: str,
    model: str,
    task_type: str,
    scope: str,
    update,
    egress_context: TrustedEgressContext | None = None,
) -> Path:
    from novelvideo.generators import generate_identity_image_unified
    from novelvideo.utils.path_resolver import (
        compute_identity_costume_path,
        compute_identity_portrait_path,
        compute_portrait_path,
    )

    identity = _find_identity(character, identity_id, identity_name)
    if identity is None:
        raise RuntimeError(f"找不到身份: {identity_id or identity_name}")

    appearance_details = str(identity.appearance_details or "").strip()
    costume_image = compute_identity_costume_path(
        output_dir, character.name, identity.identity_name
    ) or str(identity.costume_image or "")
    identity_portrait = compute_identity_portrait_path(
        output_dir, character.name, identity.identity_name
    ) or str(identity.portrait_image or "")
    has_costume_image = bool(costume_image and Path(costume_image).exists())
    has_identity_portrait = bool(identity_portrait and Path(identity_portrait).exists())
    if not appearance_details and not has_costume_image:
        raise RuntimeError("请先设置身份服装描述或上传服装参考图")

    safe_name = _safe_asset_name(identity.identity_name)
    char_assets_dir = output_dir / "assets" / "characters" / character.name
    identity_dir = char_assets_dir / "identities"
    identity_dir.mkdir(parents=True, exist_ok=True)
    output_path = identity_dir / f"{safe_name}.png"
    temp_output_path = identity_dir / f".tmp_{safe_name}_{_asset_suffix()}.png"

    if identity.is_age_variant(character.age_group):
        if has_identity_portrait:
            identity_prompt = "" if has_costume_image else appearance_details
            reference_image_path = identity_portrait
        else:
            face_override = str(identity.face_prompt or "").strip()
            identity_prompt = (
                face_override
                if has_costume_image
                else "\n".join(part for part in [face_override, appearance_details] if part)
            )
            reference_image_path = ""
    else:
        reference_image_path = compute_portrait_path(output_dir, character.name)
        if not reference_image_path:
            raise RuntimeError(f"请先为角色「{character.name}」生成 Portrait（面部特写）")
        identity_prompt = "" if has_costume_image else appearance_details

    update(0.45, "调用图像模型生成身份图...")
    try:
        result = await generate_identity_image_unified(
            character_name=character.name,
            identity_prompt=_strip_known_style_prefix(identity_prompt),
            reference_image_path=reference_image_path,
            output_path=str(temp_output_path),
            character_tag=str(identity.character_tag or ""),
            ethnicity=ethnicity,
            style=style,
            model=model,
            project_dir=str(output_dir),
            state_dir=state_dir,
            costume_image_path=costume_image if has_costume_image else "",
            usage_task_type=task_type,
            usage_scope=scope,
            identity_name=identity.identity_name,
            raise_on_error=True,
            egress_context=egress_context,
        )
        success = bool(result.get("success", False)) if isinstance(result, dict) else bool(result)
        if not success:
            raise RuntimeError("身份图生成失败")
        return _replace_canonical_asset(temp_output_path, output_path)
    finally:
        temp_output_path.unlink(missing_ok=True)
        temp_body_path = temp_output_path.with_name(f"{temp_output_path.stem}_body_temp.png")
        temp_body_path.unlink(missing_ok=True)


async def _generate_character_turnaround(
    *,
    character,
    ethnicity: str,
    state_dir: str,
    output_dir: Path,
    style: str,
    model: str,
    task_type: str,
    scope: str,
    update,
    egress_context: TrustedEgressContext | None = None,
) -> Path:
    """生成角色四视图 reference sheet。

    四视图 = 全脸特写 + 正面全身 + 45° 三分全身 + 背面全身，一张图里四个
    视角。它是角色级资产（不像身份图那样绑在某个年龄段/造型上），视频生成
    拿它当参照图时，模型能同时看到正面、侧面和背面，比单张面部特写稳得多。

    复用 identity_image 那条 4 面板 prompt 构造 —— 那套 prompt 本来就是
    按「四面板 reference sheet」写的，只是过去只挂在 identity 上。
    """
    from novelvideo.generators import generate_identity_image_unified
    from novelvideo.utils.path_resolver import (
        canonical_turnaround_path,
        compute_portrait_path,
    )

    # 身份锚点：角色的正面基准图。没有它就没法锁脸，必须先有 portrait。
    reference_image_path = compute_portrait_path(output_dir, character.name)
    if not reference_image_path:
        raise RuntimeError(f"请先为角色「{character.name}」生成 Portrait（面部特写）")

    # 总提示词只读角色档案的人物参数：性别 + 年龄段 + 身形 + 描述 + 面部提示词。
    # 过去这里还掺了 appearance_details（角色级默认服装），而那个字段在界面上
    # 根本没有编辑入口，且属于身份/服装层，会把四视图的常态造型带偏。
    identity_prompt = _build_turnaround_prompt(character)

    output_path = canonical_turnaround_path(output_dir, character.name)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_output_path = output_path.with_name(
        f".tmp_turnaround_{_asset_suffix()}.png"
    )

    update(0.45, "调用图像模型生成角色四视图...")
    try:
        result = await generate_identity_image_unified(
            character_name=character.name,
            identity_prompt=_strip_known_style_prefix(identity_prompt),
            reference_image_path=reference_image_path,
            output_path=str(temp_output_path),
            character_tag="",
            ethnicity=ethnicity,
            style=style,
            model=model,
            project_dir=str(output_dir),
            state_dir=state_dir,
            costume_image_path="",
            usage_task_type=task_type,
            usage_scope=scope,
            identity_name="turnaround",
            raise_on_error=True,
            egress_context=egress_context,
        )
        success = (
            bool(result.get("success", False))
            if isinstance(result, dict)
            else bool(result)
        )
        if not success:
            raise RuntimeError("角色四视图生成失败")
        return _replace_canonical_asset(temp_output_path, output_path)
    finally:
        temp_output_path.unlink(missing_ok=True)
        temp_body_path = temp_output_path.with_name(
            f"{temp_output_path.stem}_body_temp.png"
        )
        temp_body_path.unlink(missing_ok=True)


register_project_task_runner("character_portrait", run_character_image)
register_project_task_runner("identity_image", run_character_image)
register_project_task_runner("character_turnaround", run_character_image)
