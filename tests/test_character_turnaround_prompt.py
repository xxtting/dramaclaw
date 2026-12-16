"""角色四视图的总提示词必须来自角色档案的人物参数。"""

from types import SimpleNamespace

import pytest

from novelvideo.task_backend.runners.character_image import _build_turnaround_prompt


def _character(**overrides):
    base = {
        "name": "沈砚",
        "gender": "女",
        "age_group": "youth",
        "body_type": "纤细高挑",
        "description": "青衣素裙，气质清冷",
        "face_prompt": "鹅蛋脸，细眉杏眼，黑发低束",
        "appearance_details": "红色宫装（身份级服装，不应进入四视图）",
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def test_turnaround_prompt_reads_parameters_in_order():
    assert _build_turnaround_prompt(_character()).splitlines() == [
        "性别/Gender: 女性 (female)",
        "年龄段/Age group: 青年 (young adult)",
        "身形/Body build: 纤细高挑",
        "角色描述/Description: 青衣素裙，气质清冷",
        "面部特征/Face: 鹅蛋脸，细眉杏眼，黑发低束",
    ]


def test_turnaround_prompt_excludes_appearance_details():
    """appearance_details 是身份/服装层字段，不属于人物参数。"""
    assert "红色宫装" not in _build_turnaround_prompt(_character())


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("男", "男性 (male)"),
        ("女", "女性 (female)"),
        ("male", "男性 (male)"),
        ("female", "女性 (female)"),
        ("MALE", "男性 (male)"),
        ("其他", "其他"),
    ],
)
def test_gender_label(raw, expected):
    prompt = _build_turnaround_prompt(_character(gender=raw))
    assert f"性别/Gender: {expected}" in prompt


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("child", "儿童 (child)"),
        ("youth", "青年 (young adult)"),
        ("middle", "中年 (middle-aged)"),
        ("elder", "老年 (elderly)"),
        ("少年", "少年"),
    ],
)
def test_age_group_label(raw, expected):
    prompt = _build_turnaround_prompt(_character(age_group=raw))
    assert f"年龄段/Age group: {expected}" in prompt


def test_turnaround_prompt_skips_empty_parameters():
    prompt = _build_turnaround_prompt(
        _character(gender="", age_group="", body_type="", description="", face_prompt="面部特征")
    )
    assert prompt == "面部特征/Face: 面部特征"


def test_turnaround_prompt_handles_plain_object_without_optional_fields():
    prompt = _build_turnaround_prompt(SimpleNamespace(gender="男", description="短打劲装"))
    assert prompt.splitlines() == [
        "性别/Gender: 男性 (male)",
        "角色描述/Description: 短打劲装",
    ]


@pytest.mark.asyncio
async def test_turnaround_runner_passes_parameters_prompt(monkeypatch, tmp_path):
    """跑一次四视图，确认落到图像生成器的 identity_prompt 是人物参数总提示词。"""
    import novelvideo.generators as generators
    from novelvideo.task_backend.runners import character_image
    from novelvideo.utils import path_resolver

    portrait = tmp_path / "portrait.png"
    portrait.write_bytes(b"fake-portrait")
    turnaround = tmp_path / "assets" / "characters" / "沈砚" / "turnaround.png"

    monkeypatch.setattr(
        path_resolver, "compute_portrait_path", lambda *_args, **_kwargs: str(portrait)
    )
    monkeypatch.setattr(
        path_resolver, "canonical_turnaround_path", lambda *_args, **_kwargs: turnaround
    )

    captured: dict = {}

    async def fake_generate(**kwargs):
        captured.update(kwargs)
        from pathlib import Path

        Path(kwargs["output_path"]).write_bytes(b"fake-turnaround")
        return {"success": True}

    monkeypatch.setattr(generators, "generate_identity_image_unified", fake_generate)

    result = await character_image._generate_character_turnaround(
        character=_character(),
        ethnicity="Chinese",
        state_dir=str(tmp_path / "state"),
        output_dir=tmp_path,
        style="",
        model="",
        task_type="character_turnaround",
        scope="character:沈砚:turnaround",
        update=lambda *_args, **_kwargs: None,
    )

    assert result == turnaround
    assert captured["identity_prompt"] == _build_turnaround_prompt(_character())
    assert "红色宫装" not in captured["identity_prompt"]
    assert captured["identity_name"] == "turnaround"
