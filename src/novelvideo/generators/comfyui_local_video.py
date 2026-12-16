# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""本机 ComfyUI 视频直连生成器。

媒体模型映射里 ``provider == "comfyui"`` 的视频模型不走 NewAPI task 网关，
直接向 ComfyUI 实例提交保存好的工作流路由，轮询 ``/history`` 后用 ``/view``
下载成片。这样本地 ComfyUI 的算力和工作流可以直接在 DramaClaw 配置里使用。
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Callable, Optional

import httpx

from novelvideo.generators.video_generator import (
    VideoGenResult,
    VideoGenStatus,
    VideoGeneratorBase,
)
from novelvideo.model_gateway_settings import get_newapi_provider_channel

DEFAULT_TIMEOUT_SECONDS = 900
_POLL_INTERVAL_SECONDS = 3.0

_TEXT_NODE_TYPES = {"PrimitiveStringMultiline", "CLIPTextEncode"}
_OUTPUT_KEYS = ("gifs", "videos", "images")


class ComfyUiLocalVideoError(RuntimeError):
    """本机 ComfyUI 视频生成失败。"""


def _comfyui_base_url() -> str:
    channel = get_newapi_provider_channel("comfyui") or {}
    return str(channel.get("baseUrl") or "").strip().rstrip("/")


def _resolve_video_workflow(model: str) -> dict[str, Any]:
    """按媒体模型 ID 找到视频工作流路由。"""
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
        if str(route.get("mediaType") or "").strip().lower() == "video":
            return dict(route["workflow"])
    if candidates:
        return dict(candidates[0]["workflow"])

    raise ComfyUiLocalVideoError(
        f"ComfyUI 渠道里没有模型 {model} 对应的视频工作流；"
        "请在「供应商渠道 → ComfyUI Workflows」里给该路由填写匹配的模型名"
    )


def wrap_video_prompt(prompt: str) -> str:
    """MiniMax-H3 系列工作流要求的提示词契约。"""
    text = str(prompt or "").strip()
    if not text:
        return text
    if "integrated_multimodal_description:" in text:
        return text
    return (
        "integrated_multimodal_description: "
        f"{text}\n"
        "overall_soundscape: quiet room tone. "
        "non_diegetic_music: none."
    )


def inject_video_prompt(workflow: dict[str, Any], prompt: str) -> None:
    """把提示词写进工作流的文本节点。"""
    text = wrap_video_prompt(prompt)
    targets: list[dict[str, Any]] = []
    for node in workflow.values():
        if not isinstance(node, dict) or node.get("class_type") not in _TEXT_NODE_TYPES:
            continue
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        key = "value" if "value" in inputs else "text"
        if isinstance(inputs.get(key), str):
            targets.append(inputs)
    if not targets:
        raise ComfyUiLocalVideoError(
            "视频工作流里没有可写入的文本节点（PrimitiveStringMultiline / CLIPTextEncode）"
        )
    for inputs in targets:
        key = "value" if "value" in inputs else "text"
        inputs[key] = text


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


def _video_output(entry: dict[str, Any]) -> dict[str, Any] | None:
    outputs = entry.get("outputs") or {}
    for node_output in outputs.values():
        if not isinstance(node_output, dict):
            continue
        for key in _OUTPUT_KEYS:
            for item in node_output.get(key) or []:
                if isinstance(item, dict) and item.get("filename"):
                    return item
    return None


class LocalComfyUIVideoGenerator(VideoGeneratorBase):
    """用已保存的 ComfyUI 工作流直接生成视频。"""

    def __init__(
        self,
        model: str,
        base_url: str = "",
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        **kwargs,
    ) -> None:
        # 其它视频后端可能透传 resolution / generate_audio / egress_context，
        # 本机 ComfyUI 工作流不需要这些参数。
        self.model = str(model or "").strip()
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.timeout_seconds = max(1, int(timeout_seconds))
        self.workflow = _resolve_video_workflow(self.model)
        if not self.base_url:
            self.base_url = _comfyui_base_url()
        if not self.base_url:
            raise ComfyUiLocalVideoError(
                "没有配置 ComfyUI 渠道地址；请在「供应商渠道」里填 Base URL 覆盖"
            )

    async def generate(
        self,
        image_path: Optional[str],
        prompt: str,
        output_path: str,
        aspect_ratio: str = "16:9",
        duration: float = 5.0,
        poll_interval: float = _POLL_INTERVAL_SECONDS,
        max_polls: int = 300,
        on_log: Optional[Callable[[str], None]] = None,
        on_progress: Optional[Callable[[float], None]] = None,
        last_frame_path: Optional[str] = None,
        **kwargs,
    ) -> VideoGenResult:
        def log(message: str) -> None:
            if on_log:
                on_log(message)

        prompt_id = ""
        try:
            if image_path or last_frame_path:
                log("本机 ComfyUI 视频工作流是文生视频，已忽略首帧/尾帧图片")
            workflow = dict(self.workflow)
            inject_video_prompt(workflow, prompt)
            deadline = time.monotonic() + min(
                self.timeout_seconds,
                max(1, int(poll_interval)) * max(1, int(max_polls)),
            )
            async with httpx.AsyncClient(timeout=60.0) as client:
                submitted = await client.post(
                    f"{self.base_url}/prompt",
                    json={"prompt": workflow, "client_id": "dramaclaw-comfyui-video"},
                )
                if submitted.status_code != 200:
                    raise ComfyUiLocalVideoError(
                        "ComfyUI 提交视频工作流失败: "
                        f"{submitted.status_code} {submitted.text[:400]}"
                    )
                prompt_id = str(submitted.json().get("prompt_id") or "").strip()
                if not prompt_id:
                    raise ComfyUiLocalVideoError("ComfyUI 未返回 prompt_id")
                log(f"ComfyUI 视频任务已提交: {prompt_id}")
                if on_progress:
                    on_progress(0.1)

                video: dict[str, Any] | None = None
                while time.monotonic() < deadline:
                    history_response = await client.get(
                        f"{self.base_url}/history/{prompt_id}"
                    )
                    if history_response.status_code == 200:
                        history = history_response.json() or {}
                        entry = history.get(prompt_id) or {}
                        if isinstance(entry, dict):
                            error = _history_error(entry)
                            if error:
                                raise ComfyUiLocalVideoError(
                                    f"ComfyUI 视频生成失败: {error}"
                                )
                            video = _video_output(entry)
                            if video:
                                break
                    await asyncio.sleep(max(0.5, float(poll_interval)))
                if not video:
                    raise ComfyUiLocalVideoError("ComfyUI 视频生成超时")
                if on_progress:
                    on_progress(0.9)

                params = {
                    "filename": str(video.get("filename") or ""),
                    "subfolder": str(video.get("subfolder") or ""),
                    "type": str(video.get("type") or "output"),
                }
                downloaded = await client.get(f"{self.base_url}/view", params=params)
                if downloaded.status_code != 200:
                    raise ComfyUiLocalVideoError(
                        "ComfyUI 下载视频失败: "
                        f"{downloaded.status_code} {downloaded.text[:200]}"
                    )
                target = Path(output_path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(downloaded.content)
                log(f"ComfyUI 视频已保存: {target} ({len(downloaded.content)} bytes)")
                if on_progress:
                    on_progress(1.0)
                return VideoGenResult(
                    status=VideoGenStatus.DONE,
                    video_path=str(target),
                    task_id=prompt_id,
                    provider_task_id=prompt_id,
                    duration_seconds=float(duration),
                )
        except Exception as exc:
            return VideoGenResult(
                status=VideoGenStatus.FAILED,
                error=str(exc),
                task_id=prompt_id or None,
                provider_task_id=prompt_id or None,
                duration_seconds=float(duration),
            )
