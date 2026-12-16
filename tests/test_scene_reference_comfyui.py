# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""场景参考图的 ComfyUI 直连路径。

背景：场景图源选择 ``newapi_gpt_image2`` 指向的模型（``LingShan-G2``）在
「图片 / 视频 / 音频生成模型」里被映射到了本机 ComfyUI。但场景生成器原先
只会走 NewAPI，网关会把请求原样转发给 ComfyUI 的 ``/v1/images/generations``
——那个路径不存在（网关的 ComfyUI 适配器只挂在 task 通道），用户看到的是
一句没有线索的 ``upstream error: do request failed``。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from novelvideo.generators import scene_reference_images as sri


@pytest.fixture()
def _mapped_comfyui(monkeypatch):
    """假装 ``LingShan-G2`` 被映射到 ComfyUI 本地直连。"""
    monkeypatch.setattr(
        "novelvideo.model_gateway_settings.resolve_comfyui_mapped_image_model",
        lambda model: "LingShan-G2" if model == "LingShan-G2" else "",
    )


def test_comfyui_mapped_model_is_detected(monkeypatch):
    from novelvideo import model_gateway_settings as mgs

    monkeypatch.setattr(
        mgs,
        "get_newapi_media_model_mappings",
        lambda: {
            "LingShan-G2": {
                "provider": "comfyui",
                "mediaType": "image",
                "enabled": True,
            },
            "MiniMax-H3-local": {
                "provider": "comfyui",
                "mediaType": "video",
                "enabled": True,
            },
        },
    )

    assert mgs.resolve_comfyui_mapped_image_model("LingShan-G2") == "LingShan-G2"
    # 视频模型不能被当成图像模型直连。
    assert mgs.resolve_comfyui_mapped_image_model("MiniMax-H3-local") == ""
    assert mgs.resolve_comfyui_mapped_image_model("gpt-image-2") == ""
    assert mgs.resolve_comfyui_mapped_image_model("") == ""


def test_disabled_mapping_is_not_used(monkeypatch):
    from novelvideo import model_gateway_settings as mgs

    monkeypatch.setattr(
        mgs,
        "get_newapi_media_model_mappings",
        lambda: {
            "LingShan-G2": {
                "provider": "comfyui",
                "mediaType": "image",
                "enabled": False,
            }
        },
    )
    assert mgs.resolve_comfyui_mapped_image_model("LingShan-G2") == ""


@pytest.mark.asyncio
async def test_scene_reference_switches_to_comfyui_direct(
    monkeypatch,
    tmp_path,
    _mapped_comfyui,
):
    """NewAPI 路径 + ComfyUI 映射 → 实际走 ComfyUI 直连。"""
    from novelvideo.models import NovelScene

    scene = NovelScene(
        name="比奇城",
        scene_type="exterior",
        environment_prompt="主街正面，宽阔青石大道。",
    )

    captured: dict = {}

    async def _fake_generate(model, prompt, **kwargs):
        captured["model"] = model
        captured["prompt"] = prompt
        captured.update(kwargs)
        return b"\x89PNG\r\n\x1a\nfake"

    monkeypatch.setattr(
        "novelvideo.generators.comfyui_image.generate_comfyui_image",
        _fake_generate,
    )

    output_path = await sri.generate_scene_reference_image(
        project_dir=tmp_path,
        scene=scene,
        kind="master",
        provider="newapi",
        model="LingShan-G2",
        style_name="国漫玄幻 (guoman_fantasy)",
        style_prompt="国漫风格",
        avoid_instructions="模糊",
    )

    assert captured["model"] == "LingShan-G2"
    assert "比奇城" in captured["prompt"] or "青石" in captured["prompt"]
    # 16:9 的 1K 图，宽高按 16 对齐。
    assert captured["width"] > captured["height"]
    assert captured["width"] % 16 == 0
    assert output_path.exists()
    assert output_path.read_bytes().startswith(b"\x89PNG")


@pytest.mark.asyncio
async def test_scene_reference_without_mapping_still_uses_newapi(
    monkeypatch,
    tmp_path,
):
    """没有 ComfyUI 映射时，行为不变 —— 仍走 NewAPI。"""
    from novelvideo.models import NovelScene

    scene = NovelScene(
        name="街道",
        scene_type="exterior",
        environment_prompt="深灰车道。",
    )

    called: dict = {}

    async def _fake_newapi(**kwargs):
        called.update(kwargs)
        return b"\x89PNG\r\n\x1a\nfake", "", ""

    monkeypatch.setattr(sri, "_call_newapi_image_api", _fake_newapi)
    monkeypatch.setattr(
        "novelvideo.model_gateway_settings.resolve_comfyui_mapped_image_model",
        lambda model: "",
    )

    output_path = await sri.generate_scene_reference_image(
        project_dir=tmp_path,
        scene=scene,
        kind="master",
        provider="newapi",
        model="some-remote-model",
    )

    assert called, "未映射时应当仍然调用 NewAPI"
    assert output_path.exists()


@pytest.mark.asyncio
async def test_scene_reference_with_references_uses_comfyui_img2img(
    monkeypatch,
    tmp_path,
    _mapped_comfyui,
):
    """派生的 master / 背面图把唯一那张 master 参考图交给直连做 img2img。"""
    from novelvideo.models import NovelScene

    reference_bytes = b"\x89PNG\r\n\x1a\nref"
    scene = NovelScene(
        name="街道",
        scene_type="exterior",
        environment_prompt="深灰车道。",
        base_scene_id="街道_底图",
    )
    base = NovelScene(
        name="街道_底图",
        scene_type="exterior",
        environment_prompt="深灰车道。",
    )

    # 让 base master 存在，制造出参考图。
    master_dir = tmp_path / "assets" / "scenes" / "街道_底图"
    master_dir.mkdir(parents=True, exist_ok=True)
    (master_dir / "master.png").write_bytes(reference_bytes)

    captured: dict = {}

    async def _fake_generate(model, prompt, **kwargs):
        captured.update(kwargs)
        return b"\x89PNG\r\n\x1a\nfake"

    monkeypatch.setattr(
        "novelvideo.generators.comfyui_image.generate_comfyui_image",
        _fake_generate,
    )

    output_path = await sri.generate_scene_reference_image(
        project_dir=tmp_path,
        scene=scene,
        kind="master",
        provider="newapi",
        model="LingShan-G2",
        base_scene=base,
    )

    assert captured["reference_image"] == reference_bytes
    assert output_path.exists()


@pytest.mark.asyncio
async def test_reverse_master_passes_own_master_as_reference(
    monkeypatch,
    tmp_path,
    _mapped_comfyui,
):
    """背面图（背景图）拿自己的 master 做参考，走同一条 img2img 直连。"""
    from novelvideo.models import NovelScene

    reference_bytes = b"\x89PNG\r\n\x1a\nmy-master"
    scene = NovelScene(
        name="比奇城",
        scene_type="exterior",
        environment_prompt="主街正面，宽阔青石大道。",
    )
    master_dir = tmp_path / "assets" / "scenes" / "比奇城"
    master_dir.mkdir(parents=True, exist_ok=True)
    (master_dir / "master.png").write_bytes(reference_bytes)

    captured: dict = {}

    async def _fake_generate(model, prompt, **kwargs):
        captured.update(kwargs)
        return b"\x89PNG\r\n\x1a\nfake"

    monkeypatch.setattr(
        "novelvideo.generators.comfyui_image.generate_comfyui_image",
        _fake_generate,
    )

    await sri.generate_scene_reference_image(
        project_dir=tmp_path,
        scene=scene,
        kind="reverse_master",
        provider="newapi",
        model="LingShan-G2",
    )

    assert captured["reference_image"] == reference_bytes


@pytest.mark.asyncio
async def test_scene_reference_denoise_override(monkeypatch, tmp_path, _mapped_comfyui):
    """SCENE_REFERENCE_COMFYUI_DENOISE 可覆盖本地 img2img 重绘强度。"""
    from novelvideo.models import NovelScene

    scene = NovelScene(name="街道", scene_type="exterior", environment_prompt="深灰车道。")
    captured: dict = {}

    async def _fake_generate(model, prompt, **kwargs):
        captured.update(kwargs)
        return b"\x89PNG\r\n\x1a\nfake"

    monkeypatch.setattr(
        "novelvideo.generators.comfyui_image.generate_comfyui_image",
        _fake_generate,
    )
    monkeypatch.setenv("SCENE_REFERENCE_COMFYUI_DENOISE", "0.8")

    await sri.generate_scene_reference_image(
        project_dir=tmp_path,
        scene=scene,
        kind="master",
        provider="newapi",
        model="LingShan-G2",
    )

    assert captured["reference_denoise"] == 0.8


@pytest.mark.asyncio
async def test_scene_reference_invalid_denoise_override_is_ignored(
    monkeypatch, tmp_path, _mapped_comfyui
):
    """非法覆盖值不传给直连客户端，走它自己的默认值。"""
    from novelvideo.models import NovelScene

    scene = NovelScene(name="街道", scene_type="exterior", environment_prompt="深灰车道。")
    captured: dict = {}

    async def _fake_generate(model, prompt, **kwargs):
        captured.update(kwargs)
        return b"\x89PNG\r\n\x1a\nfake"

    monkeypatch.setattr(
        "novelvideo.generators.comfyui_image.generate_comfyui_image",
        _fake_generate,
    )
    monkeypatch.setenv("SCENE_REFERENCE_COMFYUI_DENOISE", "not-a-number")

    await sri.generate_scene_reference_image(
        project_dir=tmp_path,
        scene=scene,
        kind="master",
        provider="newapi",
        model="LingShan-G2",
    )

    assert "reference_denoise" not in captured
