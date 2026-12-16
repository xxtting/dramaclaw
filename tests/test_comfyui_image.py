# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

"""ComfyUI 直连出图的纯函数部分。"""

from __future__ import annotations

import pytest

from novelvideo.generators import comfyui_image
from novelvideo.generators.comfyui_image import (
    ComfyUiImageError,
    _history_error,
    _inject_prompt,
    _inject_seed,
    _inject_size,
    _resolve_workflow,
    comfyui_image_dimensions,
)

WORKFLOW = {
    "1": {
        "class_type": "UnetLoaderGGUF",
        "inputs": {"unet_name": "qwen-image-2.1-turbo-Q8_0.gguf"},
    },
    "4": {
        "class_type": "EmptySD3LatentImage",
        "inputs": {"width": 1024, "height": 1024, "batch_size": 1},
    },
  "5": {
      "class_type": "CLIPTextEncode",
      "inputs": {"text": "", "clip": ["2", 0]},
  },
  "6": {
      "class_type": "CLIPTextEncode",
      "inputs": {"text": "", "clip": ["2", 0]},
  },
  "7": {
      "class_type": "KSampler",
      "inputs": {
          "model": ["1", 0],
          "seed": 0,
          "steps": 8,
          "cfg": 1.0,
          "sampler_name": "euler",
          "scheduler": "simple",
          "denoise": 1.0,
          "positive": ["5", 0],
          "negative": ["6", 0],
          "latent_image": ["4", 0],
      },
  },
}

SETTINGS = {
    "comfyui": {
        "model_name": "MiniMax-H3-local",
        "workflow_routes": [
            {
                "id": "minimax_h3_t2v",
                "match": {"models": ["MiniMax-H3-local"]},
                "mediaType": "video",
                "workflow": {"9": {"class_type": "SaveVideo", "inputs": {}}},
            },
            {
                "id": "LingShan-G2-video",
                "match": {"models": ["LingShan-G2"]},
                "mediaType": "video",
                "workflow": {"9": {"class_type": "SaveVideo", "inputs": {}}},
            },
            {
                "id": "LingShan-G2",
                "match": {"models": ["LingShan-G2"]},
                "mediaType": "image",
                "workflow": WORKFLOW,
            },
        ],
    }
}


def _fake_channel(monkeypatch, settings=SETTINGS):
    monkeypatch.setattr(
        comfyui_image,
        "get_newapi_provider_channel",
        lambda provider: {"baseUrl": "http://127.0.0.1:8188", "settings": settings},
    )


def test_resolve_workflow_picks_the_route_matching_the_model(monkeypatch):
    _fake_channel(monkeypatch)
    workflow = _resolve_workflow("LingShan-G2")
    assert workflow["1"]["class_type"] == "UnetLoaderGGUF"


def test_resolve_workflow_reports_a_missing_route(monkeypatch):
    _fake_channel(monkeypatch)
    with pytest.raises(ComfyUiImageError) as excinfo:
        _resolve_workflow("LingShan-NB-2")
    assert "LingShan-NB-2" in str(excinfo.value)


def test_prompt_size_and_seed_are_injected():
    workflow = {key: dict(node) for key, node in WORKFLOW.items()}
    for node_id in ("4", "5", "6", "7"):
        workflow[node_id] = dict(WORKFLOW[node_id])
        workflow[node_id]["inputs"] = dict(WORKFLOW[node_id]["inputs"])

    _inject_prompt(workflow, "a red apple")
    _inject_size(workflow, 768, 1024)
    _inject_seed(workflow, 42)

    assert workflow["5"]["inputs"]["text"] == "a red apple"
    # Qwen Image 模板的 6 号节点接 KSampler.negative，不能被提示词覆盖。
    assert workflow["6"]["inputs"]["text"] == ""
    assert workflow["4"]["inputs"]["width"] == 768
    assert workflow["4"]["inputs"]["height"] == 1024
    assert workflow["7"]["inputs"]["seed"] == 42


def test_dimensions_follow_the_aspect_ratio_and_align_to_16():
    width, height = comfyui_image_dimensions("3:4", "1K")
    assert (width, height) == (768, 1024)
    width, height = comfyui_image_dimensions("1:1", "1K")
    assert (width, height) == (1024, 1024)
    # 非 16 倍数的比例也要对齐
    width, height = comfyui_image_dimensions("5:7", "1K")
    assert width % 16 == 0
    assert height % 16 == 0


def test_history_error_reports_comfyui_failure():
    entry = {
        "status": {
            "status_str": "error",
            "messages": [
                ["execution_error", "Prompt execution failed"],
                ["execution_error", "Prompt execution failed"],
            ],
        }
    }
    assert _history_error(entry) == "Prompt execution failed"
    assert _history_error({"status": {"status_str": "success"}}) == ""
