# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""ComfyUI 直连出图。

虾驿网关的 ComfyUI 适配器只挂在 task 通道（``/v1/video/generations``），
图片生成走 ``/v1/images/generations`` 会被原样转发给 ComfyUI 实例，
ComfyUI 对该路径返回 405。

所以图片走**直连**：直接向 ComfyUI 的 ``/prompt`` 提交工作流，轮询
``/history`` 取结果，再从 ``/view`` 拉图片字节。整个过程不经过 NewAPI。
"""

from __future__ import annotations

import asyncio
import secrets
import time
import uuid
from typing import Any

import httpx

from novelvideo.model_gateway_settings import get_newapi_provider_channel

# ComfyUI 出图通常一分多钟，但本机内存吃紧时模型加载 + 采样会明显变慢
# （实测 768x1152 的 Qwen Image 2.1 在 34GB 内存 / RTX 3080 上花了约 6.5 分钟）。
# 给足时间，避免误判为失败而中断正在出图的任务。
DEFAULT_TIMEOUT_SECONDS = 1200
_POLL_INTERVAL_SECONDS = 2.0

# 注入提示词 / 尺寸 / 种子时找这些节点
_TEXT_NODE = "CLIPTextEncode"
_LATENT_NODES = {"EmptySD3LatentImage", "EmptyLatentImage", "EmptyImage"}
_SAMPLER_NODES = {"KSampler", "KSamplerAdvanced", "SamplerCustom"}
_VAE_NODES = {"VAELoader"}
_VAE_DECODE_NODE = "VAEDecode"
_REFERENCE_LOAD_NODE = "LoadImage"
_REFERENCE_ENCODE_NODE = "VAEEncode"

# 参考图 img2img 的重绘强度：Qwen Image turbo 是 8 步蒸馏模型。
# 0.7 几乎只是复刻参考图；0.85 能实质重绘且保住材质 / 光影；
# >=0.95 时模型会把长 prompt 的文字画进画面（实测乱码图），故封顶 0.9。
DEFAULT_REFERENCE_DENOISE = 0.85
_MIN_REFERENCE_DENOISE = 0.4
_MAX_REFERENCE_DENOISE = 0.9


class ComfyUiImageError(RuntimeError):
    """ComfyUI 直连出图失败。"""


def _comfyui_base_url() -> str:
    """ComfyUI 渠道地址（渠道的 Base URL 覆盖优先）。"""
    channel = get_newapi_provider_channel("comfyui") or {}
    return str(channel.get("baseUrl") or "").strip().rstrip("/")


def _resolve_workflow(model: str) -> dict[str, Any]:
    """按模型名找出 ComfyUI 渠道里对应的图片工作流。

    路由的 ``match.models`` 用的是媒体模型 ID（与 NewAPI 渠道 models 一致），
    网关也是靠它把请求分发到对应的工作流。同一个模型可能同时挂了视频路由，
    因此优先取 ``mediaType == "image"`` 的路由。
    """
    channel = get_newapi_provider_channel("comfyui") or {}
    settings = channel.get("settings") or {}
    comfyui = settings.get("comfyui") or {}
    routes = comfyui.get("workflow_routes") or []
    candidates: list[dict[str, Any]] = []
    for route in routes:
        if not isinstance(route, dict):
            continue
        match = route.get("match") or {}
        models = match.get("models") if isinstance(match, dict) else None
        matched = isinstance(models, list) and model in models
        if not matched and str(route.get("id") or "") == model:
            matched = True
        if not matched:
            continue
        workflow = route.get("workflow")
        if isinstance(workflow, dict) and workflow:
            candidates.append(route)
    for route in candidates:
        if str(route.get("mediaType") or "").strip().lower() == "image":
            return dict(route["workflow"])
    if candidates:
        return dict(candidates[0]["workflow"])

    # 兼容老配置的 workflow_by_model 结构。
    workflows = comfyui.get("workflow_by_model") or {}
    if isinstance(workflows, dict):
        workflow = workflows.get(model)
        if isinstance(workflow, dict) and workflow:
            return dict(workflow)

    raise ComfyUiImageError(
        f"ComfyUI 渠道里没有模型 {model} 对应的工作流；"
        "请在「供应商渠道 → ComfyUI Workflows」里给该路由填写匹配的模型名"
    )


def _sampler_links(workflow: dict[str, Any]) -> tuple[set[str], set[str]]:
    """从采样器读出 positive / negative 条件所指向的节点 ID。"""
    positive: set[str] = set()
    negative: set[str] = set()
    for node in workflow.values():
        if not isinstance(node, dict) or node.get("class_type") not in _SAMPLER_NODES:
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for key, target in (("positive", positive), ("negative", negative)):
            link = inputs.get(key)
            if isinstance(link, list) and link and link[0] is not None:
                target.add(str(link[0]))
    return positive, negative


def _inject_prompt(workflow: dict[str, Any], prompt: str) -> None:
    """只写正向提示词节点，保留 negative 节点原本的空串/反向词。"""
    positive_ids, negative_ids = _sampler_links(workflow)
    text_nodes = [
        node_id
        for node_id, node in workflow.items()
        if isinstance(node, dict) and node.get("class_type") == _TEXT_NODE
    ]
    targets = [node_id for node_id in text_nodes if node_id in positive_ids]
    if not targets:
        # 工作流没接采样器（或条件经过中间节点）时，排除明确的 negative 节点，
        # 剩下的都当作正向条件写入。
        targets = [node_id for node_id in text_nodes if node_id not in negative_ids]
    if not targets and text_nodes:
        targets = text_nodes[:1]
    for node_id in targets:
        inputs = workflow[node_id].get("inputs")
        if isinstance(inputs, dict) and isinstance(inputs.get("text"), str):
            inputs["text"] = prompt


def _inject_size(workflow: dict[str, Any], width: int, height: int) -> None:
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        if node.get("class_type") not in _LATENT_NODES:
            continue
        inputs = node.get("inputs")
        if isinstance(inputs, dict):
            inputs["width"] = int(width)
            inputs["height"] = int(height)


def _inject_seed(workflow: dict[str, Any], seed: int) -> None:
    for node in workflow.values():
        if not isinstance(node, dict):
            continue
        if node.get("class_type") not in _SAMPLER_NODES:
            continue
        inputs = node.get("inputs")
        if isinstance(inputs, dict) and "seed" in inputs:
            inputs["seed"] = int(seed)


def _next_node_id(workflow: dict[str, Any]) -> str:
    """分配一个不与原工作流冲突的节点 ID。"""
    used = {str(key) for key in workflow}
    candidate = max(
        [int(key) for key in used if str(key).isdigit()] + [0]
    ) + 1
    while str(candidate) in used:
        candidate += 1
    return str(candidate)


def _vae_link(workflow: dict[str, Any]) -> list[Any] | None:
    """找出工作流里可复用的 VAE 输出链接。

    优先取 VAEDecode 引用的那个 VAE —— 它就是主出图链路用的 VAE，
    编码与解码用同一个才能保证 latent 空间一致。
    """
    for node in workflow.values():
        if not isinstance(node, dict) or node.get("class_type") != _VAE_DECODE_NODE:
            continue
        link = (node.get("inputs") or {}).get("vae")
        if isinstance(link, list) and len(link) >= 2 and link[0] is not None:
            return [str(link[0]), link[1]]
    for node_id, node in workflow.items():
        if isinstance(node, dict) and node.get("class_type") in _VAE_NODES:
            return [str(node_id), 0]
    return None


def _inject_reference(
    workflow: dict[str, Any],
    image_name: str,
    denoise: float,
) -> tuple[str, str]:
    """把采样器的 latent 起点从空 latent 改成参考图编码结果（img2img）。

    新增 ``LoadImage -> VAEEncode``，把采样器的 ``latent_image`` 指过去，
    并将 ``denoise`` 调到重绘强度。原 EmptySD3LatentImage 节点保留但不被
    引用，ComfyUI 只会执行输出节点依赖链，不会跑它。
    """
    vae_link = _vae_link(workflow)
    if vae_link is None:
        raise ComfyUiImageError(
            "ComfyUI 工作流里找不到 VAE 节点，无法用参考图做 img2img"
        )

    load_id = _next_node_id(workflow)
    workflow[load_id] = {
        "class_type": _REFERENCE_LOAD_NODE,
        "inputs": {"image": image_name},
    }
    encode_id = _next_node_id(workflow)
    workflow[encode_id] = {
        "class_type": _REFERENCE_ENCODE_NODE,
        "inputs": {"pixels": [load_id, 0], "vae": vae_link},
    }

    relinked = 0
    for node in workflow.values():
        if not isinstance(node, dict) or node.get("class_type") not in _SAMPLER_NODES:
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        if "latent_image" in inputs:
            inputs["latent_image"] = [encode_id, 0]
            relinked += 1
        if "denoise" in inputs:
            inputs["denoise"] = min(
                _MAX_REFERENCE_DENOISE,
                max(_MIN_REFERENCE_DENOISE, float(denoise)),
            )
    if not relinked:
        raise ComfyUiImageError(
            "ComfyUI 工作流里没有采样器的 latent_image 输入，无法注入参考图"
        )
    return load_id, encode_id


def _fit_reference_image(image_bytes: bytes, width: int, height: int) -> bytes:
    """把参考图对齐到出图尺寸并转成 RGB。

    VAEEncode 产出的 latent 分辨率由输入图像决定，尺寸不对会直接让
    采样器拿到与目标不符的 latent。上传源图可能是任意尺寸 / RGBA。
    """
    import io

    from PIL import Image

    with Image.open(io.BytesIO(image_bytes)) as image:
        if image.size == (width, height) and image.mode == "RGB":
            return image_bytes
        fitted = image.convert("RGB").resize((width, height), Image.LANCZOS)
        buffer = io.BytesIO()
        fitted.save(buffer, format="PNG")
        return buffer.getvalue()


async def _upload_image(
    client: httpx.AsyncClient,
    base_url: str,
    image_bytes: bytes,
) -> str:
    """上传参考图到 ComfyUI 的 input 目录，返回 LoadImage 可用的名字。"""
    # 文件名必须每次唯一：出图任务可并发（imageConcurrency 默认 2），
    # 固定名字 + overwrite=true 会让后上传的参考图覆盖前一个任务正在用的图，
    # 直接导致不同角色 / 不同场景之间串图。
    filename = f"dramaclaw_ref_{uuid.uuid4().hex}.png"
    response = await client.post(
        f"{base_url}/upload/image",
        files={"image": (filename, image_bytes, "image/png")},
        data={"type": "input"},
    )
    if response.status_code != 200:
        raise ComfyUiImageError(
            f"ComfyUI 上传参考图失败: {response.status_code} {response.text[:300]}"
        )
    data = response.json() if response.content else {}
    name = str(data.get("name") or "").strip()
    if not name:
        raise ComfyUiImageError(f"ComfyUI 上传参考图未返回文件名: {data}")
    subfolder = str(data.get("subfolder") or "").strip().strip("/")
    return f"{subfolder}/{name}" if subfolder else name


async def _submit(client: httpx.AsyncClient, base_url: str, workflow: dict[str, Any]) -> str:
    response = await client.post(
        f"{base_url}/prompt",
        json={"prompt": workflow, "client_id": "dramaclaw-comfyui-image"},
    )
    if response.status_code != 200:
        raise ComfyUiImageError(
            f"ComfyUI 提交工作流失败: {response.status_code} {response.text[:400]}"
        )
    data = response.json()
    prompt_id = str(data.get("prompt_id") or "").strip()
    if not prompt_id:
        raise ComfyUiImageError(f"ComfyUI 未返回 prompt_id: {data}")
    return prompt_id


def _history_error(entry: dict[str, Any]) -> str:
    status = entry.get("status")
    if not isinstance(status, dict):
        return ""
    if str(status.get("status_str") or "").strip().lower() != "error":
        return ""
    messages = status.get("messages") or []
    details = [
        str(message[1]).strip()
        for message in messages
        if isinstance(message, (list, tuple)) and len(message) > 1 and message[1]
    ]
    return " | ".join(dict.fromkeys(details))[:800] or "ComfyUI 工作流执行失败"


async def _wait_for_images(
    client: httpx.AsyncClient, base_url: str, prompt_id: str, deadline: float
) -> list[dict[str, Any]]:
    while time.monotonic() < deadline:
        response = await client.get(f"{base_url}/history/{prompt_id}")
        if response.status_code == 200:
            history = response.json() or {}
            entry = history.get(prompt_id) or {}
            if not isinstance(entry, dict):
                entry = {}
            error = _history_error(entry)
            if error:
                raise ComfyUiImageError(f"ComfyUI 出图失败: {error}")
            outputs = entry.get("outputs") or {}
            images: list[dict[str, Any]] = []
            for node_output in outputs.values():
                if not isinstance(node_output, dict):
                    continue
                for item in node_output.get("images") or []:
                    if isinstance(item, dict):
                        images.append(item)
            if images:
                return images
            status = entry.get("status") if isinstance(entry.get("status"), dict) else {}
            if status.get("completed") and not images:
                raise ComfyUiImageError(
                    "ComfyUI 工作流已完成，但没有图片输出；请确认工作流里有 SaveImage 节点"
                )
        await asyncio.sleep(_POLL_INTERVAL_SECONDS)
    raise ComfyUiImageError("ComfyUI 出图超时")


async def _download_image(
    client: httpx.AsyncClient, base_url: str, image: dict[str, Any]
) -> bytes:
    params = {
        "filename": str(image.get("filename") or ""),
        "subfolder": str(image.get("subfolder") or ""),
        "type": str(image.get("type") or "output"),
    }
    response = await client.get(f"{base_url}/view", params=params)
    if response.status_code != 200:
        raise ComfyUiImageError(
            f"ComfyUI 取图失败: {response.status_code} {response.text[:200]}"
        )
    return response.content


def _align_to_step(value: int, step: int = 16) -> int:
    """ComfyUI 的 latent 尺寸要按 16 对齐，否则采样器会拒绝。"""
    return max(step, int(round(value / step)) * step)


def comfyui_image_dimensions(aspect_ratio: str, image_size: str) -> tuple[int, int]:
    """按宽高比与分辨率档位算出出图宽高（对齐到 16）。"""
    from novelvideo.freezone.jobs import _aspect_to_dims

    width, height = _aspect_to_dims(aspect_ratio, image_size)
    return _align_to_step(width), _align_to_step(height)


async def generate_comfyui_image(
    model: str,
    prompt: str,
    *,
    width: int = 1024,
    height: int = 1024,
    seed: int = 0,
    base_url: str = "",
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    reference_image: bytes | None = None,
    reference_denoise: float = DEFAULT_REFERENCE_DENOISE,
) -> bytes:
    """用本机 ComfyUI 生成一张图片，返回图片字节。

    Args:
        model: 媒体模型 ID（对应路由 match.models 里的名字）。
        prompt: 正向提示词。
        width: 宽（像素）。
        height: 高（像素）。
        seed: 随机种子。
        base_url: ComfyUI 实例地址，省略时取已保存的 ComfyUI 渠道地址。
        timeout_seconds: 超时秒数。
        reference_image: 单张参考图字节。提供时把工作流切成 img2img：
            上传图片 -> LoadImage -> VAEEncode 取代空 latent，用于场景
            派生图（背面图 / 空间布局 / 派生场景 master）保持风格一致。
        reference_denoise: img2img 重绘强度，默认 0.7。
    """
    target = (base_url or _comfyui_base_url()).rstrip("/")
    if not target:
        raise ComfyUiImageError(
            "没有配置 ComfyUI 渠道地址；请在「供应商渠道」里填 Base URL 覆盖"
        )

    workflow = _resolve_workflow(model)
    _inject_prompt(workflow, prompt)
    _inject_size(workflow, width, height)
    # 工作流模板里 KSampler.seed 是写死的 0。若调用方不给 seed，
    # 每次都从同一个噪声起点出发：不同角色 / 场景只要 prompt 模板相近，
    # 就会出几乎一样的图（表现为「女性角色生成了男主的形象」）。
    # 未显式指定时随机化，调用方传 seed 仍可复现。
    _inject_seed(workflow, seed or secrets.randbelow(2**31 - 1) or 1)

    deadline = time.monotonic() + max(1, timeout_seconds)
    async with httpx.AsyncClient(timeout=60.0) as client:
        if reference_image:
            prepared = _fit_reference_image(reference_image, width, height)
            image_name = await _upload_image(client, target, prepared)
            _inject_reference(workflow, image_name, reference_denoise)
        prompt_id = await _submit(client, target, workflow)
        images = await _wait_for_images(client, target, prompt_id, deadline)
        return await _download_image(client, target, images[0])
