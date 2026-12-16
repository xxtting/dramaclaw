# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""ComfyUI 直连的参考图 img2img 路径。

场景派生图（背面图 / 空间布局 / 派生场景 master）都只带 1 张 master 参考图。
本地算力原先是纯文生图（Qwen Image 出图模板无图片输入节点），这里把工作流
临时切成 ``LoadImage -> VAEEncode -> KSampler.latent_image``，用同一个 VAE
保住与 master 的风格 / 光照一致性。
"""

from __future__ import annotations

import copy
import io

import pytest

from novelvideo.generators import comfyui_image
from novelvideo.generators.comfyui_image import (
    ComfyUiImageError,
    _fit_reference_image,
    _inject_reference,
    _next_node_id,
    _upload_image,
    _vae_link,
)


def _workflow_with_vae() -> dict:
    """贴近线上 Qwen Image 2.1 出图模板的最小结构。"""
    return {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "qwen.gguf"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3vl"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_vae"}},
        "4": {
            "class_type": "EmptySD3LatentImage",
            "inputs": {"width": 1024, "height": 576, "batch_size": 1},
        },
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["2", 0]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["2", 0]}},
        "7": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["1", 0],
                "seed": 0,
                "steps": 8,
                "cfg": 1,
                "denoise": 1,
                "positive": ["5", 0],
                "negative": ["6", 0],
                "latent_image": ["4", 0],
            },
        },
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}},
    }


def test_vae_link_prefers_the_decode_vae():
    workflow = _workflow_with_vae()
    assert _vae_link(workflow) == ["3", 0]


def test_vae_link_falls_back_to_vaeloader():
    workflow = _workflow_with_vae()
    workflow["8"]["inputs"].pop("vae")
    assert _vae_link(workflow) == ["3", 0]


def test_vae_link_missing_returns_none():
    workflow = _workflow_with_vae()
    del workflow["3"]
    workflow["8"]["inputs"].pop("vae")
    assert _vae_link(workflow) is None


def test_next_node_id_avoids_collisions():
    assert _next_node_id(_workflow_with_vae()) == "10"
    assert _next_node_id({"abc": {}, "99": {}}) == "100"


def test_inject_reference_relinks_sampler_to_encoded_latent():
    workflow = _workflow_with_vae()
    load_id, encode_id = _inject_reference(workflow, "ref.png", 0.7)

    assert workflow[load_id] == {
        "class_type": "LoadImage",
        "inputs": {"image": "ref.png"},
    }
    assert workflow[encode_id] == {
        "class_type": "VAEEncode",
        "inputs": {"pixels": [load_id, 0], "vae": ["3", 0]},
    }
    assert workflow["7"]["inputs"]["latent_image"] == [encode_id, 0]
    assert workflow["7"]["inputs"]["denoise"] == 0.7
    # 空 latent 节点保留但不被引用，ComfyUI 不会执行它。
    assert workflow["4"]["class_type"] == "EmptySD3LatentImage"
    # 解码仍用同一个 VAE，latent 空间一致。
    assert workflow["8"]["inputs"]["vae"] == ["3", 0]
    assert len(workflow) == 11


@pytest.mark.parametrize(
    ("requested", "expected"),
    [(0.1, 0.4), (0.7, 0.7), (0.85, 0.85), (0.95, 0.9), (2.0, 0.9)],
)
def test_inject_reference_clamps_denoise(requested, expected):
    """Qwen turbo 在接近满去噪时把长 prompt 文字画进画面，必须封顶。"""
    workflow = _workflow_with_vae()
    _inject_reference(workflow, "ref.png", requested)
    assert workflow["7"]["inputs"]["denoise"] == expected


def test_inject_reference_without_vae_fails_loudly():
    workflow = _workflow_with_vae()
    del workflow["3"]
    workflow["8"]["inputs"].pop("vae")
    with pytest.raises(ComfyUiImageError, match="VAE"):
        _inject_reference(workflow, "ref.png", 0.7)


def test_inject_reference_without_sampler_latent_fails_loudly():
    workflow = _workflow_with_vae()
    workflow["7"]["inputs"].pop("latent_image")
    with pytest.raises(ComfyUiImageError, match="latent_image"):
        _inject_reference(workflow, "ref.png", 0.7)


def test_inject_reference_is_idempotent_on_original():
    original = _workflow_with_vae()
    snapshot = copy.deepcopy(original)
    _inject_reference(original, "ref.png", 0.7)
    # 只有 latent_image / denoise 变化，其它节点不动。
    assert original["1"] == snapshot["1"]
    assert original["8"] == snapshot["8"]


def _png_bytes(width: int = 64, height: int = 32) -> bytes:
    from PIL import Image

    image = Image.new("RGB", (width, height), (120, 130, 140))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_fit_reference_image_returns_unchanged_when_already_aligned():
    data = _png_bytes(1024, 576)
    assert _fit_reference_image(data, 1024, 576) is data


def test_fit_reference_image_resizes_and_converts_to_rgb():
    from PIL import Image

    rgba = Image.new("RGBA", (32, 32), (10, 20, 30, 128))
    buffer = io.BytesIO()
    rgba.save(buffer, format="PNG")

    fitted = _fit_reference_image(buffer.getvalue(), 1024, 576)
    with Image.open(io.BytesIO(fitted)) as image:
        assert image.size == (1024, 576)
        assert image.mode == "RGB"


@pytest.mark.asyncio
async def test_upload_image_returns_loadimage_name():
    import httpx

    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["content"] = request.content
        return httpx.Response(200, json={"name": "dramaclaw_ref_abc123.png", "subfolder": ""})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        name = await _upload_image(client, "http://127.0.0.1:8188", _png_bytes())

    assert name == "dramaclaw_ref_abc123.png"
    assert captured["url"].endswith("/upload/image")
    assert b"dramaclaw_ref_" in captured["content"]
    assert b'name="overwrite"' not in captured["content"]


@pytest.mark.asyncio
async def test_upload_image_uses_unique_filename_per_call():
    """并发出图时固定文件名 + overwrite 会让后传的参考图覆盖前一个任务。"""
    import httpx

    names: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import re

        match = re.search(rb'filename="([^"]+)"', request.content)
        names.append(match.group(1).decode() if match else "")
        return httpx.Response(200, json={"name": "ignored.png", "subfolder": ""})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await _upload_image(client, "http://127.0.0.1:8188", _png_bytes())
        await _upload_image(client, "http://127.0.0.1:8188", _png_bytes())

    assert len(names) == 2
    assert names[0] != names[1]
    assert all(n.startswith("dramaclaw_ref_") and n.endswith(".png") for n in names)


@pytest.mark.asyncio
async def test_upload_image_includes_subfolder():
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"name": "ref.png", "subfolder": "dramaclaw"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        name = await _upload_image(client, "http://127.0.0.1:8188", _png_bytes())

    assert name == "dramaclaw/ref.png"


@pytest.mark.asyncio
async def test_upload_image_failure_is_reported():
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="disk full")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ComfyUiImageError, match="上传参考图失败"):
            await _upload_image(client, "http://127.0.0.1:8188", _png_bytes())


@pytest.mark.asyncio
async def test_generate_without_reference_does_not_upload(monkeypatch):
    """纯文生图路径保持原样，不引入任何上传 / 注入开销。"""
    calls: list[str] = []

    monkeypatch.setattr(
        comfyui_image,
        "_resolve_workflow",
        lambda model: _workflow_with_vae(),
    )

    async def fake_upload(*args, **kwargs):
        calls.append("upload")
        return "ref.png"

    async def fake_submit(client, base_url, workflow):
        calls.append("submit")
        return "prompt-1"

    async def fake_wait(client, base_url, prompt_id, deadline):
        return [{"filename": "out.png", "subfolder": "", "type": "output"}]

    async def fake_download(client, base_url, image):
        return b"\x89PNG\r\n\x1a\nout"

    monkeypatch.setattr(comfyui_image, "_upload_image", fake_upload)
    monkeypatch.setattr(comfyui_image, "_submit", fake_submit)
    monkeypatch.setattr(comfyui_image, "_wait_for_images", fake_wait)
    monkeypatch.setattr(comfyui_image, "_download_image", fake_download)
    monkeypatch.setattr(
        comfyui_image.httpx,
        "AsyncClient",
        lambda **kwargs: _NullAsyncClient(),
    )

    result = await comfyui_image.generate_comfyui_image(
        "LingShan-G2", "a city", base_url="http://127.0.0.1:8188"
    )
    assert result.startswith(b"\x89PNG")
    assert calls == ["submit"]


@pytest.mark.asyncio
async def test_generate_randomizes_seed_when_not_provided(monkeypatch):
    """模板里 KSampler.seed=0 写死；不随机化会让所有角色出同一张脸。"""
    submitted: dict = {}

    monkeypatch.setattr(
        comfyui_image, "_resolve_workflow", lambda model: _workflow_with_vae()
    )

    async def fake_submit(client, base_url, workflow):
        submitted.setdefault("seeds", []).append(workflow["7"]["inputs"]["seed"])
        return "prompt-1"

    async def fake_wait(client, base_url, prompt_id, deadline):
        return [{"filename": "out.png", "subfolder": "", "type": "output"}]

    async def fake_download(client, base_url, image):
        return b"\x89PNG\r\n\x1a\nout"

    monkeypatch.setattr(comfyui_image, "_submit", fake_submit)
    monkeypatch.setattr(comfyui_image, "_wait_for_images", fake_wait)
    monkeypatch.setattr(comfyui_image, "_download_image", fake_download)
    monkeypatch.setattr(
        comfyui_image.httpx, "AsyncClient", lambda **kwargs: _NullAsyncClient()
    )

    for _ in range(3):
        await comfyui_image.generate_comfyui_image(
            "LingShan-G2", "a city", base_url="http://127.0.0.1:8188"
        )

    seeds = submitted["seeds"]
    assert all(seed > 0 for seed in seeds)
    assert len(set(seeds)) == 3


@pytest.mark.asyncio
async def test_generate_respects_explicit_seed(monkeypatch):
    submitted: dict = {}

    monkeypatch.setattr(
        comfyui_image, "_resolve_workflow", lambda model: _workflow_with_vae()
    )

    async def fake_submit(client, base_url, workflow):
        submitted["seed"] = workflow["7"]["inputs"]["seed"]
        return "prompt-1"

    async def fake_wait(client, base_url, prompt_id, deadline):
        return [{"filename": "out.png", "subfolder": "", "type": "output"}]

    async def fake_download(client, base_url, image):
        return b"\x89PNG\r\n\x1a\nout"

    monkeypatch.setattr(comfyui_image, "_submit", fake_submit)
    monkeypatch.setattr(comfyui_image, "_wait_for_images", fake_wait)
    monkeypatch.setattr(comfyui_image, "_download_image", fake_download)
    monkeypatch.setattr(
        comfyui_image.httpx, "AsyncClient", lambda **kwargs: _NullAsyncClient()
    )

    await comfyui_image.generate_comfyui_image(
        "LingShan-G2", "a city", seed=12345, base_url="http://127.0.0.1:8188"
    )
    assert submitted["seed"] == 12345


class _NullAsyncClient:
    """给 ``async with`` 用的空壳；被 mock 掉的函数不需要真连接。"""

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


@pytest.mark.asyncio
async def test_generate_with_reference_uploads_then_relinks(monkeypatch):
    """带参考图时：上传 -> 注入 img2img -> 提交，且提交的工作流已改造。"""
    submitted: dict = {}

    monkeypatch.setattr(
        comfyui_image,
        "_resolve_workflow",
        lambda model: _workflow_with_vae(),
    )

    async def fake_upload(client, base_url, image_bytes):
        submitted["uploaded"] = image_bytes
        return "dramaclaw_scene_ref.png"

    async def fake_submit(client, base_url, workflow):
        submitted["workflow"] = workflow
        return "prompt-1"

    async def fake_wait(client, base_url, prompt_id, deadline):
        return [{"filename": "out.png", "subfolder": "", "type": "output"}]

    async def fake_download(client, base_url, image):
        return b"\x89PNG\r\n\x1a\nout"

    monkeypatch.setattr(comfyui_image, "_upload_image", fake_upload)
    monkeypatch.setattr(comfyui_image, "_submit", fake_submit)
    monkeypatch.setattr(comfyui_image, "_wait_for_images", fake_wait)
    monkeypatch.setattr(comfyui_image, "_download_image", fake_download)
    monkeypatch.setattr(
        comfyui_image.httpx,
        "AsyncClient",
        lambda **kwargs: _NullAsyncClient(),
    )

    await comfyui_image.generate_comfyui_image(
        "LingShan-G2",
        "back view of the same city",
        width=1024,
        height=576,
        base_url="http://127.0.0.1:8188",
        reference_image=_png_bytes(1024, 576),
    )

    workflow = submitted["workflow"]
    load_nodes = [
        n for n in workflow.values() if n.get("class_type") == "LoadImage"
    ]
    encode_nodes = [
        n for n in workflow.values() if n.get("class_type") == "VAEEncode"
    ]
    assert len(load_nodes) == 1
    assert len(encode_nodes) == 1
    assert load_nodes[0]["inputs"]["image"] == "dramaclaw_scene_ref.png"
    assert workflow["7"]["inputs"]["latent_image"][0] in workflow
    assert workflow[workflow["7"]["inputs"]["latent_image"][0]]["class_type"] == "VAEEncode"
    assert workflow["7"]["inputs"]["denoise"] == comfyui_image.DEFAULT_REFERENCE_DENOISE
    assert submitted["uploaded"]
