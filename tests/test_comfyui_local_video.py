# SPDX-License-Identifier: Elastic-2.0
# Copyright (c) 2026 ClaymoreLab

from __future__ import annotations

import pytest

from novelvideo.generators import comfyui_local_video as local_video
from novelvideo.generators.video_generator import create_video_generator


@pytest.fixture
def channel(monkeypatch):
    workflow = {
        "1": {
            "class_type": "PrimitiveStringMultiline",
            "inputs": {"value": "PASTE YOUR PROMPT HERE"},
        },
        "92": {"class_type": "SaveVideo", "inputs": {"video": ["130", 0]}},
    }
    payload = {
        "provider": "comfyui",
        "baseUrl": "http://127.0.0.1:8188",
        "settings": {
            "comfyui": {
                "workflow_routes": [
                    {
                        "id": "minimax_h3_4step_sla",
                        "match": {"models": ["MiniMax-H3-local"]},
                        "mediaType": "video",
                        "workflow": workflow,
                    },
                    {
                        "id": "LingShan-G2",
                        "match": {"models": ["LingShan-G2"]},
                        "mediaType": "image",
                        "workflow": {"9": {"class_type": "SaveImage", "inputs": {}}},
                    },
                ]
            }
        },
    }
    monkeypatch.setattr(local_video, "get_newapi_provider_channel", lambda name: payload)
    return payload


def test_wrap_video_prompt_adds_contract_once():
    wrapped = local_video.wrap_video_prompt("a red apple rotating")
    assert wrapped.startswith("integrated_multimodal_description: a red apple rotating")
    assert "overall_soundscape:" in wrapped
    assert local_video.wrap_video_prompt(wrapped) == wrapped


def test_inject_video_prompt_writes_multiline_node(channel):
    workflow = local_video._resolve_video_workflow("MiniMax-H3-local")
    local_video.inject_video_prompt(workflow, "a red apple rotating")
    assert workflow["1"]["inputs"]["value"].startswith(
        "integrated_multimodal_description: a red apple rotating"
    )
    assert workflow["92"]["inputs"]["video"] == ["130", 0]


def test_resolve_video_workflow_prefers_video_route(channel):
    workflow = local_video._resolve_video_workflow("MiniMax-H3-local")
    assert workflow["1"]["class_type"] == "PrimitiveStringMultiline"


def test_resolve_video_workflow_rejects_missing_model(channel):
    with pytest.raises(local_video.ComfyUiLocalVideoError, match="没有模型"):
        local_video._resolve_video_workflow("unknown-model")


def test_generator_initializes_from_saved_channel(channel):
    generator = local_video.LocalComfyUIVideoGenerator(
        model="MiniMax-H3-local", resolution="720p", generate_audio=False
    )
    assert generator.base_url == "http://127.0.0.1:8188"
    assert generator.workflow["1"]["class_type"] == "PrimitiveStringMultiline"


def test_factory_routes_mapped_comfyui_model_direct(monkeypatch):
    monkeypatch.setattr(
        "novelvideo.shared.runtime_env.is_ce_effective", lambda: True
    )
    monkeypatch.setattr(
        "novelvideo.model_gateway_settings.get_newapi_media_model_mappings",
        lambda: {
            "MiniMax-H3-local": {
                "provider": "comfyui",
                "mediaType": "video",
                "enabled": True,
            }
        },
    )
    monkeypatch.setattr(
        local_video,
        "get_newapi_provider_channel",
        lambda name: {
            "baseUrl": "http://127.0.0.1:8188",
            "settings": {
                "comfyui": {
                    "workflow_routes": [
                        {
                            "id": "minimax_h3_4step_sla",
                            "match": {"models": ["MiniMax-H3-local"]},
                            "mediaType": "video",
                            "workflow": {
                                "1": {
                                    "class_type": "PrimitiveStringMultiline",
                                    "inputs": {"value": "prompt"},
                                }
                            },
                        }
                    ]
                }
            },
        },
    )
    generator = create_video_generator(
        backend="newapi_MiniMax-H3-local", resolution="720p"
    )
    assert isinstance(generator, local_video.LocalComfyUIVideoGenerator)
