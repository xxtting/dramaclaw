"""Add the character turnaround i18n block to every locale.

The locale files are large and several keys repeat across unrelated sections
(``"characters": {`` appears three times, ``"steps": {`` three times). A plain
text search therefore lands in the wrong object. This script resolves the
target by JSON *path* — walking the document's real nesting — and patches only
the intended objects, preserving CRLF endings and the existing indentation.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

LOCALES_DIR = Path(
    r"E:/dramaclaw-dev/dramaclaw-src/dramaclaw-main/frontend/public/locales"
)

TURNAROUND_BLOCKS: dict[str, dict] = {
    "zh": {
        "title": "角色四视图",
        "generate": "生成四视图",
        "regenerate": "重新生成四视图",
        "generating": "四视图生成中",
        "hint": "一张图含全脸特写、正面全身、45° 三分全身与背面全身，可直接作为后续视频生成的角色参照图。",
        "needsPortrait": "需要先生成角色的面部特写（Portrait），四视图以它作为身份锚点。",
    },
    "en": {
        "title": "Character turnaround",
        "generate": "Generate turnaround",
        "regenerate": "Regenerate turnaround",
        "generating": "Generating turnaround",
        "hint": "One sheet with a face close-up, front full body, 45° three-quarter body and back view — usable directly as a character reference for video generation.",
        "needsPortrait": "Generate the character's portrait first; the turnaround uses it as the identity anchor.",
    },
    "ko": {
        "title": "캐릭터 턴어라운드",
        "generate": "턴어라운드 생성",
        "regenerate": "턴어라운드 다시 생성",
        "generating": "턴어라운드 생성 중",
        "hint": "얼굴 클로즈업, 정면 전신, 45도 3/4 전신, 뒷모습을 한 장에 담은 시트입니다. 영상 생성의 캐릭터 참조 이미지로 바로 쓸 수 있습니다.",
        "needsPortrait": "먼저 캐릭터의 초상화를 생성하세요. 턴어라운드는 이를 정체성 앵커로 사용합니다.",
    },
    "pt": {
        "title": "Turnaround do personagem",
        "generate": "Gerar turnaround",
        "regenerate": "Regerar turnaround",
        "generating": "Gerando turnaround",
        "hint": "Uma folha com close do rosto, corpo de frente, corpo em três quartos (45°) e vista de costas — usa direto como referência de personagem na geração de vídeo.",
        "needsPortrait": "Gere antes o retrato do personagem; o turnaround usa essa imagem como âncora de identidade.",
    },
    "vi": {
        "title": "Ảnh bốn góc nhân vật",
        "generate": "Tạo ảnh bốn góc",
        "regenerate": "Tạo lại ảnh bốn góc",
        "generating": "Đang tạo ảnh bốn góc",
        "hint": "Một tấm gồm cận mặt, toàn thân chính diện, toàn thân 3/4 (45°) và mặt sau — dùng làm ảnh tham chiếu nhân vật cho tạo video.",
        "needsPortrait": "Hãy tạo ảnh chân dung nhân vật trước; ảnh bốn góc dùng ảnh đó làm neo nhận dạng.",
    },
    "my": {
        "title": "Pusing pelbagai sudut watak",
        "generate": "Jana pusing pelbagai sudut",
        "regenerate": "Jana semula pusing pelbagai sudut",
        "generating": "Sedang menjana pusing pelbagai sudut",
        "hint": "Satu helaian mengandungi close-up muka, badan penuh hadapan, badan 3/4 (45°) dan pandangan belakang — boleh terus menjadi rujukan watak untuk penjanaan video.",
        "needsPortrait": "Jana potret watak dahulu; pusing pelbagai sudut menggunakannya sebagai penanda identiti.",
    },
}

AUTORUN_PATCHES: dict[str, dict] = {
    "zh": {
        "regenerateTurnarounds": "已有四视图的角色也重新生成",
        "stepTitle": "生成角色四视图",
        "stepHint": "四个视角，供视频生成参照",
    },
    "en": {
        "regenerateTurnarounds": "Regenerate turnarounds that already exist",
        "stepTitle": "Generate character turnarounds",
        "stepHint": "Four views for video references",
    },
    "ko": {
        "regenerateTurnarounds": "이미 있는 턴어라운드도 다시 생성",
        "stepTitle": "캐릭터 턴어라운드 생성",
        "stepHint": "영상 참조용 네 가지 시점",
    },
    "pt": {
        "regenerateTurnarounds": "Regerar turnarounds que já existem",
        "stepTitle": "Gerar turnarounds dos personagens",
        "stepHint": "Quatro vistas para referência de vídeo",
    },
    "vi": {
        "regenerateTurnarounds": "Tạo lại ảnh bốn góc đã có",
        "stepTitle": "Tạo ảnh bốn góc cho nhân vật",
        "stepHint": "Bốn góc nhìn làm tham chiếu video",
    },
    "my": {
        "regenerateTurnarounds": "Jana semula pusing yang sudah ada",
        "stepTitle": "Jana pusing pelbagai sudut watak",
        "stepHint": "Empat paparan untuk rujukan video",
    },
}

_KEY_RE = re.compile(r'"((?:[^"\\]|\\.)*)"\s*:')


def _skip_string(text: str, index: int) -> int:
    """Return the index just past the string literal starting at index."""
    index += 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
            continue
        if char == '"':
            return index + 1
        index += 1
    raise ValueError("字符串未闭合")


def _object_span(text: str, open_index: int) -> tuple[int, int]:
    """Return (open_index, close_index_exclusive) of the object at open_index."""
    depth = 0
    index = open_index
    while index < len(text):
        char = text[index]
        if char == '"':
            index = _skip_string(text, index)
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return open_index, index + 1
        index += 1
    raise ValueError("对象未闭合")


def _direct_members(text: str, open_index: int, close_index: int) -> dict[str, int]:
    """Map direct member names of the object to the index of their value."""
    members: dict[str, int] = {}
    depth = 0
    index = open_index
    while index < close_index:
        char = text[index]
        if char == '"':
            end = _skip_string(text, index)
            # 字符串后面如果紧跟冒号，它就是一个成员名。
            probe = end
            while probe < close_index and text[probe] in " \t\r\n":
                probe += 1
            if probe < close_index and text[probe] == ":":
                name = json.loads(text[index:end])
                value_start = probe + 1
                while value_start < close_index and text[value_start] in " \t\r\n":
                    value_start += 1
                if depth == 1 and name not in members:
                    members[name] = value_start
            index = end
            continue
        if char in "{[":
            depth += 1
        elif char in "}]":
            depth -= 1
        index += 1
    return members


def _resolve(text: str, path: list[str]) -> tuple[int, int]:
    """Resolve a JSON path to the (open, close) span of its object."""
    root_open = text.index("{")
    root_close = len(text)
    open_index = root_open
    close_index = root_close
    for part in path:
        members = _direct_members(text, open_index, close_index)
        if part not in members:
            raise SystemExit(f"路径 {path} 中的 {part} 不存在")
        value_start = members[part]
        if text[value_start] != "{":
            raise SystemExit(f"路径 {path} 中的 {part} 不是对象")
        open_index = value_start
        close_index = _object_span(text, open_index)[1]
    return open_index, close_index


def _indent_of(text: str, index: int) -> str:
    """Return the leading whitespace of the line containing index.

    Only the whitespace — the line may also contain the key name, and that
    must not leak into the indentation we render.
    """
    line_start = text.rfind("\n", 0, index) + 1
    prefix = text[line_start:index]
    return prefix[: len(prefix) - len(prefix.lstrip(" \t"))]


def _insert_members(
    text: str,
    path: list[str],
    members: list[str],
) -> str:
    """Insert rendered member blocks as the last children of the path's object."""
    open_index, close_index = _resolve(text, path)
    member_indent = _indent_of(text, open_index) + "  "
    newline = "\r\n" if "\r\n" in text else "\n"
    # prefix 末尾是最后一个成员的 "}"；tail_ws 是收尾括号原来的缩进上下文
    # （含换行）。两者都要留住，否则闭合括号会掉一级或跟成员挤在一行。
    raw_prefix = text[: close_index - 1]
    prefix = raw_prefix.rstrip()
    tail_ws = raw_prefix[len(prefix) :]
    suffix = tail_ws + text[close_index - 1 :]
    if prefix.endswith(","):
        raise SystemExit(f"{path} 末尾已有逗号")
    body = "," + newline + ("," + newline).join(members)
    rebuilt = prefix + body + suffix
    json.loads(rebuilt)
    return rebuilt


def _render_member(name: str, value: object, indent: str) -> str:
    """Render one object member at the given indent."""
    dumped = json.dumps(value, ensure_ascii=False, indent=2)
    lines = dumped.split("\n")
    inner = lines[1:-1]
    body = "\n".join(indent + "  " + line if line.strip() else line for line in inner)
    return f"{indent}{json.dumps(name)}: {{\n{body}\n{indent}}}"


def main() -> None:
    for locale, block in TURNAROUND_BLOCKS.items():
        path = LOCALES_DIR / locale / "translation.json"
        text = path.read_bytes().decode("utf-8")
        newline = "\r\n" if "\r\n" in text else "\n"

        # 1) characters.turnaround
        chars_open, _ = _resolve(text, ["characters"])
        chars_indent = _indent_of(text, chars_open) + "  "
        text = _insert_members(
            text,
            ["characters"],
            [_render_member("turnaround", block, chars_indent)],
        )

        # 2) characters.autoRun.options.regenerateTurnarounds
        options_open, _ = _resolve(text, ["characters", "autoRun", "options"])
        options_indent = _indent_of(text, options_open) + "  "
        regen = AUTORUN_PATCHES[locale]["regenerateTurnarounds"]
        text = _insert_members(
            text,
            ["characters", "autoRun", "options"],
            [
                f"{options_indent}{json.dumps('regenerateTurnarounds')}: "
                + json.dumps(regen, ensure_ascii=False)
            ],
        )

        # 3) characters.autoRun.steps.character_turnarounds
        steps_open, _ = _resolve(text, ["characters", "autoRun", "steps"])
        steps_indent = _indent_of(text, steps_open) + "  "
        patch = AUTORUN_PATCHES[locale]
        text = _insert_members(
            text,
            ["characters", "autoRun", "steps"],
            [
                _render_member(
                    "character_turnarounds",
                    {"title": patch["stepTitle"], "hint": patch["stepHint"]},
                    steps_indent,
                )
            ],
        )

        path.write_bytes(text.encode("utf-8"))
        print(f"{locale}: turnaround 文案已写入")


if __name__ == "__main__":
    main()
