"""Agent 模型的第三方服务商快捷预设。

用户在「模型配置 → 第三方 → Agent 模型」里不想手填地址和模型名，本模块
提供一批开箱即用的大品牌选项：点一下就填好网关地址，再从推荐的模型里挑一个。

设计取舍：

* 只收录**兼容 OpenAI Responses API** 的服务商。虾导的 Agent 运行时需要
  Responses API + 工具调用，普通 Chat Completions 服务商不适用。
* 预设里的 baseUrl 都是官方文档给出的稳定入口，方便用户核对。
* ``models`` 是**推荐**而非全部——真实可用模型取决于用户的账号与套餐，
  所以前端始终保留"拉取模型列表"和"手动输入"两条路。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AgentLlmPreset:
    """一个服务商快捷预设。"""

    id: str
    label: str
    base_url: str
    models: tuple[str, ...]
    docs_url: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "baseUrl": self.base_url,
            "models": list(self.models),
            "docsUrl": self.docs_url,
            "note": self.note,
        }


# 只收录兼容 OpenAI Responses API 的服务商。
AGENT_LLM_PRESETS: tuple[AgentLlmPreset, ...] = (
    AgentLlmPreset(
        id="openai",
        label="OpenAI",
        base_url="https://api.openai.com/v1",
        models=("gpt-5.2", "gpt-5.1", "gpt-5", "gpt-4.1", "gpt-4o"),
        docs_url="https://platform.openai.com/docs/api-reference/responses",
    ),
    AgentLlmPreset(
        id="deepseek",
        label="DeepSeek",
        base_url="https://api.deepseek.com/v1",
        models=("deepseek-chat", "deepseek-reasoner"),
        docs_url="https://api-docs.deepseek.com/",
    ),
    AgentLlmPreset(
        id="siliconflow",
        label="硅基流动",
        base_url="https://api.siliconflow.cn/v1",
        models=("deepseek-ai/DeepSeek-V3", "Qwen/Qwen2.5-72B-Instruct"),
        docs_url="https://docs.siliconflow.cn/",
    ),
    AgentLlmPreset(
        id="moonshot",
        label="Moonshot / Kimi",
        base_url="https://api.moonshot.cn/v1",
        models=("kimi-k2-turbo-preview", "kimi-k2-0905-preview"),
        docs_url="https://platform.moonshot.cn/docs/",
    ),
    AgentLlmPreset(
        id="dashscope",
        label="阿里云百炼 DashScope",
        base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        models=("qwen3-max", "qwen3-coder-plus", "qwen-plus"),
        docs_url="https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope",
        note="兼容模式地址，需使用百炼平台的 API Key",
    ),
    AgentLlmPreset(
        id="zhipu",
        label="智谱 GLM",
        base_url="https://open.bigmodel.cn/api/paas/v4",
        models=("glm-4.6", "glm-4.5"),
        docs_url="https://open.bigmodel.cn/dev/api",
    ),
    AgentLlmPreset(
        id="volcengine",
        label="火山方舟 Ark",
        base_url="https://ark.cn-beijing.volces.com/api/v3",
        models=("doubao-seed-1-6", "kimi-k2-0905-preview"),
        docs_url="https://www.volcengine.com/docs/82379",
    ),
    AgentLlmPreset(
        id="minimax-global",
        label="MiniMax（国际版）",
        base_url="https://api.minimax.io/v1",
        models=("MiniMax-M2", "MiniMax-M1"),
        docs_url="https://platform.minimax.io/docs/api-reference/text-openai-api",
        note="国际版平台，账号与国内版不互通",
    ),
    AgentLlmPreset(
        id="minimax-cn",
        label="MiniMax（国内版）",
        base_url="https://api.minimaxi.com/v1",
        models=("MiniMax-M2", "MiniMax-M1"),
        docs_url="https://platform.minimaxi.com/document/guides/chat-model/V2",
        note="国内版平台，账号与国际版不互通",
    ),
    AgentLlmPreset(
        id="openrouter",
        label="OpenRouter",
        base_url="https://openrouter.ai/api/v1",
        models=("openai/gpt-5.2", "anthropic/claude-sonnet-4.5"),
        docs_url="https://openrouter.ai/docs",
    ),
    AgentLlmPreset(
        id="custom-openai",
        label="自建 / 其他兼容网关",
        base_url="",
        models=(),
        docs_url="",
        note="任何兼容 OpenAI Responses API 的网关，填入地址后可拉取模型列表",
    ),
)


def list_agent_llm_presets() -> list[dict[str, Any]]:
    """返回预设列表（供 API 下发给前端）。"""
    return [preset.to_dict() for preset in AGENT_LLM_PRESETS]
