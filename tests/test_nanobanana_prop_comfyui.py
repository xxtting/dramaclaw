# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""道具三视图的本地 ComfyUI 直连路径。

与场景源图 / 360 全景同源：模型在「图片 / 视频 / 音频生成模型」里被映射到
ComfyUI 时，不能把请求发给 NewAPI 的 /v1/images/generations（网关会原样转发
给 ComfyUI 并被拒为 405），必须直接调 ComfyUI 的 /prompt。
"""

from __future__ import annotations

import pytest

from novelvideo.generators import comfyui_image, nanobanana_prop


@pytest.fixture()
def _mapped(monkeypatch):
    monkeypatch.setattr(
        "novelvideo.model_gateway_settings.resolve_comfyui_mapped_image_model",
        lambda model: "LingShan-G2" if model == "LingShan-G2" else "",
    )


@pytest.mark.asyncio
async def test_mapped_model_uses_comfyui_direct(monkeypatch, tmp_path, _mapped):
    captured: dict = {}

    async def fake_generate(model, prompt, *, width, height, **kwargs):
        captured.update(model=model, prompt=prompt, width=width, height=height)
        return b"\x89PNG\r\n\x1a\ncomfyui"

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", fake_generate)

    output = tmp_path / "assets" / "props" / "屠龙刀" / "reference_3view.png"
    result = await nanobanana_prop.generate_prop_reference(
        visual_prompt="一柄厚背单刀，青铜护手",
        output_path=str(output),
        model="newapi_gpt_image2",
        project_dir=str(tmp_path),
    )

    assert result == str(output)
    assert output.read_bytes() == b"\x89PNG\r\n\x1a\ncomfyui"
    assert captured["model"] == "LingShan-G2"
    assert (captured["width"], captured["height"]) == (1024, 576)
    assert "屠龙刀" in captured["prompt"] or "青铜护手" in captured["prompt"]


@pytest.mark.asyncio
async def test_unmapped_model_does_not_touch_comfyui(monkeypatch, tmp_path, _mapped):
    """没映射到本地算力时走原来的网关/API 路径，行为不变。"""
    called = []

    async def fake_generate(*args, **kwargs):
        called.append(True)
        return b""

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", fake_generate)
    async def fake_via_newapi(**kwargs):
        return str(kwargs.get("output_path") or "")

    monkeypatch.setattr(nanobanana_prop, "_generate_via_newapi", fake_via_newapi)
    monkeypatch.setattr(
        nanobanana_prop,
        "get_grid_generation_config",
        lambda: {"provider": "newapi", "api_key": "dummy"},
    )
    monkeypatch.setattr(
        "novelvideo.config.get_effective_newapi_gateway_config",
        lambda: type("G", (), {"api_key": "dummy", "base_url": "http://gateway"})(),
    )
    monkeypatch.setattr(
        nanobanana_prop,
        "resolve_prop_reference_image_model",
        lambda: "gpt-image-2",
    )

    output = tmp_path / "ref.png"
    result = await nanobanana_prop.generate_prop_reference(
        visual_prompt="一柄厚背单刀",
        output_path=str(output),
        model="",
        project_dir=str(tmp_path),
    )

    assert called == []
    assert result == str(output)
