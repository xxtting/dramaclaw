"""360 全景走本地 ComfyUI 直连（与角色肖像 / 场景源图一致的自适应规则）。

背景：网关的 ComfyUI 适配器只挂在 task 通道，/v1/images/generations 会被原样
转发给 ComfyUI 并拒为 405。当图像模型在「图片 / 视频 / 音频生成模型」里被
映射到 ComfyUI 本地直连时，360 全景必须同样绕过网关。
"""

from __future__ import annotations

import argparse
import asyncio
from io import BytesIO

import pytest
from PIL import Image

from novelvideo import stage_asset_tasks
from novelvideo.director_world import scene_360_builder


def _args(tmp_path, **overrides) -> argparse.Namespace:
    values = dict(
        scene_name="比奇城",
        master=str(tmp_path / "does-not-exist.png"),
        reverse_master="",
        spatial_layout="",
        spatial_contract="none",
        overlap_analysis="none",
        output_dir=str(tmp_path / "scene_360_generation"),
        provider="comfyui",
        model="LingShan-G2",
        scene_description="比奇城主街，宽阔青石大道向纵深延伸。",
        text_only=False,
        quality="medium",
        image_size="2K",
        style="realistic",
        layer_mode="full",
    )
    values.update(overrides)
    return argparse.Namespace(**values)


@pytest.fixture(autouse=True)
def _clean_local_size_override(monkeypatch):
    monkeypatch.delenv("SCENE_360_COMFYUI_IMAGE_SIZE", raising=False)


def _png_bytes() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (64, 32), (40, 60, 90)).save(buf, format="PNG")
    return buf.getvalue()


def test_provider_switches_to_comfyui_when_model_is_mapped(monkeypatch):
    """模型映射到 ComfyUI 时，默认 provider 从 newapi 自适应切到 comfyui。"""
    from novelvideo import model_gateway_settings

    monkeypatch.setenv("SCENE_360_IMAGE_PROVIDER", "")
    monkeypatch.setenv("SCENE_360_PROVIDER", "")
    monkeypatch.setenv("NANOBANANA_PROVIDER", "")
    monkeypatch.setattr(
        model_gateway_settings,
        "resolve_comfyui_mapped_image_model",
        lambda model: "LingShan-G2" if model == "LingShan-G2" else "",
    )

    assert stage_asset_tasks.resolve_scene_360_image_provider() == "comfyui"


def test_provider_stays_newapi_when_model_is_not_mapped(monkeypatch):
    from novelvideo import model_gateway_settings

    monkeypatch.setenv("SCENE_360_IMAGE_PROVIDER", "")
    monkeypatch.setenv("SCENE_360_PROVIDER", "")
    monkeypatch.setenv("NANOBANANA_PROVIDER", "")
    monkeypatch.setattr(
        model_gateway_settings,
        "resolve_comfyui_mapped_image_model",
        lambda model: "",
    )

    assert stage_asset_tasks.resolve_scene_360_image_provider() == "newapi"


def test_explicit_non_gateway_provider_is_not_rewritten(monkeypatch):
    from novelvideo import model_gateway_settings

    monkeypatch.setattr(
        model_gateway_settings,
        "resolve_comfyui_mapped_image_model",
        lambda model: "LingShan-G2",
    )

    assert stage_asset_tasks.resolve_scene_360_image_provider("openai") == "openai"


def test_model_for_comfyui_provider_uses_media_model_id(monkeypatch):
    from novelvideo import model_gateway_settings

    monkeypatch.setattr(
        model_gateway_settings,
        "resolve_comfyui_mapped_image_model",
        lambda model: "LingShan-G2" if model == "LingShan-G2" else "",
    )

    assert (
        stage_asset_tasks.resolve_scene_360_image_model(provider="comfyui")
        == "LingShan-G2"
    )


def test_comfyui_selection_key_is_accepted():
    """前端选 comfyui_local_image 时，模型解析不能被 selection 校验挡下。"""
    assert (
        stage_asset_tasks.resolve_scene_360_image_model(
            provider="comfyui", model="comfyui_local_image"
        )
        == "LingShan-G2"
    )


def test_build_prompt_without_references_has_no_dangling_image_roles():
    prompt = scene_360_builder.build_prompt(
        scene_name="比奇城",
        scene_description="比奇城主街，宽阔青石大道向纵深延伸。",
        style="realistic",
        has_master=False,
    )

    assert "No image reference is attached" in prompt
    assert "Reference image 1" not in prompt
    assert "比奇城主街" in prompt


def test_comfyui_branch_generates_from_text_without_reference_files(monkeypatch, tmp_path):
    """走直连时跳过参考图准备，用 2:1 尺寸直连出图并落盘。"""
    from novelvideo.generators import comfyui_image

    captured: dict = {}

    async def fake_generate(model, prompt, *, width, height, **kwargs):
        captured.update(
            model=model, prompt=prompt, width=width, height=height, **kwargs
        )
        return _png_bytes()

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", fake_generate)

    args = _args(tmp_path)
    assert asyncio.run(scene_360_builder.run(args)) == 0

    assert captured["model"] == "LingShan-G2"
    # 本地直连默认降到 1K，避免 10GB 级显卡在 2K latent 上 offload 卡十几分钟。
    assert (captured["width"], captured["height"]) == (1024, 512)
    # 超时必须与 360 任务整体超时对齐，不能用默认 600s。
    assert captured["timeout_seconds"] == 1500
    assert "No image reference is attached" in captured["prompt"]
    assert "Reference image 1" not in captured["prompt"]
    assert "比奇城主街" in captured["prompt"]

    out_dir = tmp_path / "scene_360_generation"
    assert (out_dir / "scene_panorama_2to1.png").read_bytes() == _png_bytes()
    assert not list(out_dir.glob("reference_*"))

    import json

    manifest = json.loads((out_dir / "scene_360_manifest.json").read_text("utf-8"))
    assert manifest["provider"] == "comfyui"
    assert manifest["model"] == "LingShan-G2"


def test_comfyui_error_is_wrapped_with_upstream_status(monkeypatch, tmp_path):
    from novelvideo.generators import comfyui_image

    async def failing_generate(model, prompt, *, width, height, **kwargs):
        raise comfyui_image.ComfyUiImageError("ComfyUI 队列超时")

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", failing_generate)

    with pytest.raises(Exception, match="ComfyUI 队列超时"):
        asyncio.run(scene_360_builder.run(_args(tmp_path)))


def test_comfyui_size_override_allows_2k_on_capable_gpu(monkeypatch, tmp_path):
    """显存充裕时可显式开回 2K，manifest 记录实际使用的档位。"""
    from novelvideo.generators import comfyui_image

    captured: dict = {}

    async def fake_generate(model, prompt, *, width, height, **kwargs):
        captured.update(width=width, height=height, **kwargs)
        return _png_bytes()

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", fake_generate)
    monkeypatch.setenv("SCENE_360_COMFYUI_IMAGE_SIZE", "2K")

    assert asyncio.run(scene_360_builder.run(_args(tmp_path))) == 0

    assert (captured["width"], captured["height"]) == (2048, 1024)

    import json

    out_dir = tmp_path / "scene_360_generation"
    manifest = json.loads((out_dir / "scene_360_manifest.json").read_text("utf-8"))
    assert manifest["image_size"] == "2K"
