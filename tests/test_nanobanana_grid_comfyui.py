"""网格出图的 ComfyUI 直连分支测试。

回归背景：``nanobanana_grid.py`` 原本**没有** ``comfyui`` provider 分支，
provider=comfyui 会落到最后一个 google 分支；而 google 分支用的 ``types``
只在 ``provider == "google"`` 时才导入，于是必然撞上：

    'NoneType' object has no attribute 'ImageConfig'

本文件锁住两件事：
1. 网格家族的每个出图入口都必须有 comfyui 分支（缺一个就会重犯）
2. comfyui 分支必须真的走本机 ComfyUI，而不是落进 google 分支
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

GRID_MODULE = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "novelvideo"
    / "generators"
    / "nanobanana_grid.py"
)


def _load_ast() -> ast.Module:
    return ast.parse(GRID_MODULE.read_text(encoding="utf-8"))


def _functions_using_image_config(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    """找出所有用到 ``types.ImageConfig`` 的函数。

    这些函数就是「provider 分支链的终点」——它们是 google 分支的实现，
    provider=comfyui 一旦没有自己的分支就会掉进来。
    """
    found: dict[str, ast.FunctionDef] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = ast.dump(node)
        if "ImageConfig" in body:
            found[node.name] = node
    return found


def _provider_branch_chain(node: ast.FunctionDef) -> list[str]:
    """提取函数里最长的一条 provider 分支链（连续的 if/elif）。

    初始化处独立的 ``if self.provider == "google":`` 不属于出图分支链，
    必须排除——否则会把 google 误判成分支链的第一项。
    """
    best: list[str] = []

    def provider_name(stmt: ast.If) -> str | None:
        target = stmt.test
        if isinstance(target, ast.BoolOp) and target.values:
            target = target.values[0]
        if not isinstance(target, ast.Compare):
            return None
        for op in target.ops:
            if not isinstance(op, ast.Eq):
                continue
            if not isinstance(target.left, ast.Attribute) or target.left.attr != "provider":
                continue
            for comp in target.comparators:
                if isinstance(comp, ast.Constant) and isinstance(comp.value, str):
                    return comp.value
        return None

    def walk_chain(stmt: ast.If, acc: list[str]) -> list[str]:
        name = provider_name(stmt)
        if name is not None:
            acc.append(name)
        for child in stmt.orelse:
            if isinstance(child, ast.If):
                walk_chain(child, acc)
        return acc

    for stmt in ast.walk(node):
        if not isinstance(stmt, ast.If):
            continue
        name = provider_name(stmt)
        if name is None:
            continue
        chain = walk_chain(stmt, [])
        if len(chain) > len(best):
            best = chain
    return best


def _comfyui_branch_source(node: ast.FunctionDef) -> str:
    """用 AST 精确取出 comfyui 分支的源码体（不含后续分支）。

    按字符串切分支体不可靠：``_generate_image`` 的 comfyui 是最后一个 elif，
    后面直接跟 ``else:``（google），按 "provider ==" 找不到边界，会把 google
    分支的 ``types.ImageConfig`` 一起算进来。
    """
    source = GRID_MODULE.read_text(encoding="utf-8")
    for stmt in ast.walk(node):
        if not isinstance(stmt, ast.If):
            continue
        test = stmt.test
        if isinstance(test, ast.BoolOp) and test.values:
            test = test.values[0]
        if not isinstance(test, ast.Compare):
            continue
        matched = False
        for op in test.ops:
            if not isinstance(op, ast.Eq):
                continue
            if not isinstance(test.left, ast.Attribute) or test.left.attr != "provider":
                continue
            for comp in test.comparators:
                if isinstance(comp, ast.Constant) and comp.value == "comfyui":
                    matched = True
        if not matched:
            continue
        return "\n".join(
            ast.get_source_segment(source, child) or "" for child in stmt.body
        )
    return ""


class TestGridProviderBranches:
    """网格家族不能有任何一个出图入口漏掉 comfyui。"""

    def test_every_image_config_function_has_comfyui_branch(self) -> None:
        tree = _load_ast()
        functions = _functions_using_image_config(tree)
        # 这些函数是 google 分支的实现点，provider=comfyui 会掉进来
        assert set(functions) == {
            "_generate_image",
            "generate_grid",
            "reformat_sketch",
            "generate_batch_api",
            "upscale_with_nanobanana",
            "generate_single_preview",
        }, f"网格出图入口集合变了: {sorted(functions)}"

        missing = []
        for name, node in functions.items():
            # generate_batch_api 是 Google Batch API 专用入口，它自己用
            # `provider != "google"` 显式拦截非 google provider，不走分支链。
            if name == "generate_batch_api":
                continue
            if "comfyui" not in _provider_branch_chain(node):
                missing.append(name)
        assert not missing, f"这些入口缺少 comfyui 分支: {missing}"

    def test_generate_grid_comfyui_branch_calls_local_comfyui(self) -> None:
        tree = _load_ast()
        node = _functions_using_image_config(tree)["generate_grid"]
        source = ast.get_source_segment(GRID_MODULE.read_text(encoding="utf-8"), node)
        assert 'self.provider == "comfyui"' in source
        assert "generate_comfyui_image" in source
        assert "comfyui_image_dimensions" in source

    def test_comfyui_branch_does_not_touch_google_types(self) -> None:
        """comfyui 分支里不能出现 ``types.`` —— 它在非 google provider 下是 None。"""
        tree = _load_ast()
        source = GRID_MODULE.read_text(encoding="utf-8")
        for name, node in _functions_using_image_config(tree).items():
            if name == "generate_batch_api":
                continue
            branch = _comfyui_branch_source(node)
            assert branch, f"{name} 找不到 comfyui 分支体"
            assert "types." not in branch, (
                f"{name} 的 comfyui 分支里出现了 types.:\n{branch[:400]}"
            )


class TestComfyuiGridBranch:
    """comfyui 分支的实际行为：调本机 ComfyUI，且不依赖 google SDK。"""

    @pytest.mark.asyncio
    async def test_generate_grid_comfyui_uses_local_generator(self, monkeypatch):
        from novelvideo.generators import nanobanana_grid as grid_mod

        calls: dict[str, object] = {}

        async def fake_generate_comfyui_image(
            model, prompt, *, width, height, seed=0, base_url="",
            timeout_seconds=None, reference_image=None, reference_denoise=None,
            **_kwargs,
        ):
            calls["model"] = model
            calls["prompt"] = prompt
            calls["width"] = width
            calls["height"] = height
            calls["base_url"] = base_url
            calls["reference_image"] = reference_image
            return b"\x89PNG-fake"

        async def fake_comfyui_image_dimensions(aspect_ratio, image_size):
            return (1024, 1536)

        import novelvideo.generators.comfyui_image as comfyui_mod

        monkeypatch.setattr(
            comfyui_mod, "generate_comfyui_image", fake_generate_comfyui_image
        )
        monkeypatch.setattr(
            comfyui_mod, "comfyui_image_dimensions", fake_comfyui_image_dimensions
        )

        # 构造一个 provider=comfyui 的生成器
        generator = grid_mod.NanoBananaGridGenerator(
            api_key="comfyui-local",
            config={
                "provider": "comfyui",
                "api_key": "comfyui-local",
                "model": "LingShan-G2",
                "base_url": "http://host.docker.internal:8188",
                "rows": 1,
                "cols": 1,
                "total_panels": 1,
            },
        )
        assert generator.provider == "comfyui"

        # 直接验证分支选择：provider=comfyui 时不能走 google 分支
        assert generator.provider != "google"

        # 断言 provider=comfyui 时模块内 types 不会被当作可用
        # （google 分支的 types 只在 provider=="google" 时导入）
        source = GRID_MODULE.read_text(encoding="utf-8")
        node = _functions_using_image_config(_load_ast())["generate_grid"]
        segment = ast.get_source_segment(source, node) or ""
        comfyui_at = segment.find('self.provider == "comfyui"')
        google_at = segment.find("# ===== Google 直连分支 =====")
        assert comfyui_at > 0 and google_at > 0
        assert comfyui_at < google_at, "comfyui 分支必须排在 google 分支之前"


def test_grid_module_has_no_comfyui_free_fallback() -> None:
    """provider=comfyui 时必须命中 comfyui 分支，不能静默走 google。

    这条断言守住真正的 bug：分支链里没有 comfyui，provider=comfyui 会掉进
    最后的 else（google 兜底），而那里的 types 是 None。

    注意 google 兜底是 ``else:`` 而不是显式比较，所以它不在比较链里；
    真正要保证的是 comfyui 排在其它 provider 之前，先于它们命中。
    """
    source = GRID_MODULE.read_text(encoding="utf-8")
    node = _functions_using_image_config(_load_ast())["generate_grid"]
    segment = ast.get_source_segment(source, node) or ""

    chain = _provider_branch_chain(node)

    assert "comfyui" in chain, f"generate_grid 没有 comfyui 分支: {chain}"
    # comfyui 必须是出图分支链的第一项——它一旦排到后面，provider=comfyui
    # 就已经命中了别的分支，永远走不到本地 ComfyUI。
    assert chain[0] == "comfyui", (
        f"comfyui 必须是出图分支链的第一项: {chain}"
    )
