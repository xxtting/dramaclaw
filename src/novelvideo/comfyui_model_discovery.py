"""ComfyUI / Comfy Desktop 的模型清单发现。

ComfyUI 把工作流路由到本地模型文件，但**模型文件本身不在 DramaClaw 里**——
它们躺在 ComfyUI 实例的 models/ 目录。想让用户在「模型配置」里直接选用
Comfy Desktop 上已装好的 checkpoint，就得从 ComfyUI 实例把清单拉回来。

ComfyUI 提供了两个可用端点，按新到旧回退：

* ``GET /models`` —— ComfyUI 0.3.x+，返回按目录分类的模型清单
  （``{"checkpoints": [...], "loras": [...]}``）。
* ``GET /object_info`` —— 老版本也有，返回全部节点定义。各 loader 节点
  （CheckpointLoaderSimple 等）的 ``input.required`` 里带着可选模型列表，
  解析它即可拿到 checkpoint 名称。

本模块只做只读探测：不会提交工作流，不会改动 ComfyUI 任何状态。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

DEFAULT_TIMEOUT_SECONDS = 15.0
MAX_MODELS = 500

#: 值得展示给用户的模型目录（ComfyUI /models 返回的 key）。
INTERESTING_FOLDERS = (
    "checkpoints",
    "unet",
    "diffusion_models",
    "vae",
    "loras",
    "embeddings",
)

#: 从 /object_info 里解析时关注的节点类名 -> 展示分组。
_LOADER_NODE_GROUPS = {
    "CheckpointLoaderSimple": "checkpoints",
    "CheckpointLoader": "checkpoints",
    "UNETLoader": "unet",
    "DiffusionModelLoader": "diffusion_models",
    "VAELoader": "vae",
    "LoraLoader": "loras",
    "LoraLoaderModelOnly": "loras",
    "TextEncodeClipboardEmbedding": "embeddings",
}

#: loader 节点里**存放模型文件**的参数名。同一节点上还有 device、strength
#: 之类的控制参数，可选值是 cpu/gpu/1.0 之类，绝不能当成模型名。
_MODEL_PARAM_NAMES = {
    "ckpt_name",
    "unet_name",
    "model_name",
    "vae_name",
    "lora_name",
    "clip_name",
    "embedding",
    "control_net_name",
    "upscale_model_name",
    "style_model_name",
    "ipadapter_file",
}


class ComfyUiDiscoveryError(RuntimeError):
    """ComfyUI 模型发现失败。

    ``code`` 用于前端区分失败原因，``message`` 已脱敏，可安全展示。
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ComfyUiModel:
    """一个 ComfyUI 模型。"""

    id: str
    folder: str = ""
    node_type: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "folder": self.folder,
            "nodeType": self.node_type,
        }


@dataclass
class ComfyUiDiscoveryResult:
    """一次 ComfyUI 模型发现的完整结果。"""

    models: list[ComfyUiModel] = field(default_factory=list)
    base_url: str = ""
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "models": [m.to_dict() for m in self.models],
            "baseUrl": self.base_url,
            "source": self.source,
        }


def normalize_comfyui_base_url(base_url: str) -> str:
    """规整 ComfyUI 实例地址。

    兼容 ``http://127.0.0.1:8188`` / 带尾斜杠 / 带 ``/api`` 等写法。
    ComfyUI 的接口都在根路径下，所以这里剥掉多余的路径段。
    """
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        raise ComfyUiDiscoveryError("base_url_required", "ComfyUI address is required")
    if not cleaned.lower().startswith(("http://", "https://")):
        raise ComfyUiDiscoveryError(
            "base_url_invalid",
            "ComfyUI address must start with http:// or https://",
        )
    # 去掉常见的尾部路径（用户可能粘贴了 /api 或 /prompt 之类）
    for suffix in ("/api", "/prompt", "/ws"):
        if cleaned.lower().endswith(suffix):
            cleaned = cleaned[: -len(suffix)]
    return cleaned.rstrip("/")


def _models_from_folder_payload(payload: Any) -> list[ComfyUiModel]:
    """解析 ``GET /models`` 的响应。

    两种形态都见过：

    * ``{"checkpoints": ["a.safetensors"], "loras": [...]}``
    * ``[{"name": "a.safetensors", "folder": "checkpoints"}, ...]``
    """
    models: list[ComfyUiModel] = []
    seen: set[tuple[str, str]] = set()

    if isinstance(payload, dict):
        for folder, entries in payload.items():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                name = entry if isinstance(entry, str) else ""
                if isinstance(entry, dict):
                    name = str(entry.get("name") or entry.get("id") or "").strip()
                name = name.strip()
                if not name or len(name) > 255:
                    continue
                key = (folder, name)
                if key in seen:
                    continue
                seen.add(key)
                models.append(ComfyUiModel(id=name, folder=str(folder)))
        return models

    if isinstance(payload, list):
        for entry in payload:
            if isinstance(entry, str):
                name = entry.strip()
                folder = ""
            elif isinstance(entry, dict):
                name = str(entry.get("name") or entry.get("id") or "").strip()
                folder = str(entry.get("folder") or entry.get("type") or "").strip()
            else:
                continue
            if not name or len(name) > 255:
                continue
            key = (folder, name)
            if key in seen:
                continue
            seen.add(key)
            models.append(ComfyUiModel(id=name, folder=folder))
        return models

    return models


def _models_from_object_info(payload: Any) -> list[ComfyUiModel]:
    """解析 ``GET /object_info`` 的响应，提取各 loader 节点的可选模型。

    只看已知的 loader 节点类——``/object_info`` 会返回**全部**节点定义，
    其中 KSampler 的 seed、Loader 的 device 等参数的可选值（random、cpu、
    gpu）根本不是模型名。全量扫描会把这些垃圾也当成模型。
    """
    if not isinstance(payload, dict):
        return []
    models: list[ComfyUiModel] = []
    seen: set[tuple[str, str]] = set()
    for node_type, node_def in payload.items():
        folder = _LOADER_NODE_GROUPS.get(node_type)
        if folder is None or not isinstance(node_def, dict):
            continue
        input_spec = node_def.get("input", {})
        if not isinstance(input_spec, dict):
            continue
        required = input_spec.get("required", {})
        if not isinstance(required, dict):
            continue
        for param, spec in required.items():
            # 只认存放模型文件的参数名
            if param not in _MODEL_PARAM_NAMES:
                continue
            # loader 节点的可选值形如 [["a.safetensors", "b.safetensors"], {...}]
            if not isinstance(spec, list) or not spec:
                continue
            options = spec[0]
            if not isinstance(options, list):
                continue
            for option in options:
                if not isinstance(option, str):
                    continue
                name = option.strip()
                if not name or len(name) > 255:
                    continue
                key = (folder, name)
                if key in seen:
                    continue
                seen.add(key)
                models.append(
                    ComfyUiModel(id=name, folder=folder, node_type=node_type)
                )
    return models


def fetch_comfyui_models(
    base_url: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    client: Optional[httpx.Client] = None,
) -> ComfyUiDiscoveryResult:
    """从 ComfyUI 实例拉取可用模型清单。

    :param base_url: ComfyUI 实例地址，如 ``http://127.0.0.1:8188``
    :param timeout: 超时秒数
    :param client: 可注入的 ``httpx.Client``，便于测试
    """
    normalized = normalize_comfyui_base_url(base_url)
    owns_client = client is None
    # trust_env=False: ComfyUI 通常跑在局域网另一台机器上，而宿主往往配了
    # HTTP 代理。走代理访问局域网地址会被代理拦截（实测返回 502 Bad
    # Gateway），因此这里必须绕过环境里的代理设置。
    http = client or httpx.Client(
        timeout=timeout, follow_redirects=True, trust_env=False
    )

    try:
        models, source = _fetch_with_fallback(http, normalized)
    finally:
        if owns_client:
            try:
                http.close()
            except Exception:
                pass

    return ComfyUiDiscoveryResult(
        models=models[:MAX_MODELS], base_url=normalized, source=source
    )


def _fetch_with_fallback(
    http: httpx.Client, base_url: str
) -> tuple[list[ComfyUiModel], str]:
    """先试 ``/models``，失败再退回 ``/object_info``。"""
    last_error: Optional[ComfyUiDiscoveryError] = None

    for path, parser, source in (
        ("/models", _models_from_folder_payload, "models"),
        ("/object_info", _models_from_object_info, "object_info"),
    ):
        url = f"{base_url}{path}"
        try:
            response = http.get(url)
        except httpx.TimeoutException as exc:
            last_error = ComfyUiDiscoveryError(
                "timeout", "ComfyUI did not respond in time; check the address"
            )
            raise last_error from exc
        except httpx.HTTPError as exc:
            # 连接被拒 / DNS 失败等；异常文本可能含地址细节，脱敏
            last_error = ComfyUiDiscoveryError(
                "network_error",
                "cannot reach ComfyUI; is it running at this address?",
            )
            raise last_error from exc

        if response.status_code in (401, 403):
            raise ComfyUiDiscoveryError(
                "unauthorized", "ComfyUI rejected the request"
            )
        if response.status_code == 404:
            # 这个端点不存在，试下一个
            last_error = ComfyUiDiscoveryError(
                "not_found", f"ComfyUI has no {path} endpoint"
            )
            continue
        if response.status_code >= 400:
            raise ComfyUiDiscoveryError(
                "comfyui_error", f"ComfyUI returned HTTP {response.status_code}"
            )

        try:
            payload = response.json()
        except ValueError:
            last_error = ComfyUiDiscoveryError(
                "invalid_response", "ComfyUI response is not valid JSON"
            )
            continue

        models = parser(payload)
        if models:
            return models, source
        # 端点存在但没有模型，继续试下一个

    if last_error is not None and last_error.code == "not_found":
        raise ComfyUiDiscoveryError(
            "unsupported",
            "this ComfyUI version exposes no model list endpoint",
        )
    return [], "models"
