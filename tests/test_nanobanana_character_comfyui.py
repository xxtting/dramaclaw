"""角色四视图走本机 ComfyUI 时是纯文生图：人物参数文字 + 随机 seed 区分角色。

Portrait 不能当 img2img 起点：竖版面部特写被拉伸成 16:9 latent 后，
8 步蒸馏模型重构不出 4 个全身面板，实机验证只会出一张大脸。
"""

from __future__ import annotations

import pytest

from novelvideo.generators import comfyui_image
from novelvideo.generators.nanobanana_character import NanoBananaCharacterGenerator


def _comfyui_generator() -> NanoBananaCharacterGenerator:
    generator = NanoBananaCharacterGenerator(api_key="test-key")
    generator.provider = "comfyui"
    generator.model = "LingShan-G2"
    generator.base_url = ""
    return generator


@pytest.mark.asyncio
async def test_turnaround_stays_text_to_image_even_with_portrait(monkeypatch):
    captured: dict = {}

    async def fake_generate(model, prompt, **kwargs):
        captured.update(kwargs)
        captured["model"] = model
        captured["prompt"] = prompt
        return b"\x89PNG\r\n\x1a\nout"

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", fake_generate)

    result = await _comfyui_generator()._generate_with_reference(
        client=None,
        prompt="4-panel turnaround",
        reference_image=None,
        reference_image_bytes=b"portrait-bytes",
        reference_image_name="portrait.png",
        aspect_ratio="16:9",
        image_size="1K",
    )

    assert result
    assert captured.get("reference_image") is None
    assert captured["width"] == 1024
    assert captured["height"] == 576
    assert "turnaround" in captured["prompt"]


@pytest.mark.asyncio
async def test_without_reference_does_not_ask_for_img2img(monkeypatch):
    captured: dict = {}

    async def fake_generate(model, prompt, **kwargs):
        captured.update(kwargs)
        return b"\x89PNG\r\n\x1a\nout"

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", fake_generate)

    await _comfyui_generator()._generate_with_reference(
        client=None,
        prompt="4-panel turnaround",
        reference_image=None,
        reference_image_bytes=None,
    )

    assert captured.get("reference_image") is None


@pytest.mark.asyncio
async def test_single_image_stays_text_to_image(monkeypatch):
    """无参考图的肖像生成不该凭空造一个 img2img 起点。"""
    captured: dict = {}

    async def fake_generate(model, prompt, **kwargs):
        captured.update(kwargs)
        return b"\x89PNG\r\n\x1a\nout"

    monkeypatch.setattr(comfyui_image, "generate_comfyui_image", fake_generate)

    await _comfyui_generator()._generate_single_image(
        client=None,
        prompt="portrait",
        aspect_ratio="3:4",
    )

    assert "reference_image" not in captured


def _identity_prompt(generator, monkeypatch, family):
    monkeypatch.setattr(
        "novelvideo.generators.nanobanana_character.StyleService.get_style_branch",
        lambda *args, **kwargs: (family, None),
    )
    return generator._build_identity_locked_prompt(
        character_name="陆星",
        character_prompt="性别/Gender: 女性 (female)\n身形/Body build: 纤细娇小，瘦弱单薄",
        character_tag="CH_01",
        target_view="front",
        style_name="",
        project_dir="",
        style_keywords="",
        negative_keywords="",
        state_dir="",
        ethnicity="Chinese",
        has_costume_reference=False,
    )


@pytest.mark.parametrize("family", ["animation", "realistic"])
def test_comfyui_frontloads_character_spec(monkeypatch, family):
    """无参考图时人物参数必须排在最前，否则长模板会让模型忽略性别/身形。"""
    prompt = _identity_prompt(_comfyui_generator(), monkeypatch, family)

    assert prompt.startswith("CHARACTER SPEC")
    assert "女性 (female)" in prompt[:300]
    assert "纤细娇小" in prompt[:400]
    assert "4-panel" in prompt
    assert prompt.count("性别/Gender") == 2  # 前置规格 + 原有 CHARACTER DETAILS


def test_other_providers_keep_reference_template(monkeypatch):
    """有真实参考图的供应商不受前置规格影响。"""
    generator = NanoBananaCharacterGenerator(api_key="test-key")
    generator.provider = "google"
    prompt = _identity_prompt(generator, monkeypatch, "animation")

    assert prompt.startswith("Animated character turnaround")
    assert "CHARACTER SPEC" not in prompt
