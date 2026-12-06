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
    "unet_gguf",
    "diffusion_models",
    "vae",
    "loras",
    "embeddings",
    "text_encoders",
    "clip",
    "clip_vision",
    "upscale_models",
    "style_models",
    "controlnet",
)

#: 明确**不是**模型文件的目录。ComfyUI 的 /models 会列出所有目录，
#: custom_nodes 里是插件源码、configs 里是配置文件——把它们当模型展示
#: 会让清单变成噪音（实测 custom_nodes 有 560 个文件）。
NON_MODEL_FOLDERS = frozenset(
    {
        "custom_nodes",
        "configs",
        "web",
        "user",
        "input",
        "output",
        "temp",
        "tmp",
        "logs",
        "extensions",
    }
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


def fetch_comfyui_models(
    base_url: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    client: Optional[httpx.Client] = None,
    probe_ports: bool = True,
) -> ComfyUiDiscoveryResult:
    """从 ComfyUI 实例拉取可用模型清单。

    :param base_url: ComfyUI 实例地址，如 ``http://127.0.0.1:8188``
    :param timeout: 超时秒数
    :param client: 可注入的 ``httpx.Client``，便于测试
    :param probe_ports: 地址不可达时，是否在本机尝试常见端口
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
        try:
            models, source = _fetch_with_fallback(http, normalized)
        except ComfyUiDiscoveryError as exc:
            if exc.code not in ("network_error", "timeout") or not probe_ports:
                raise
            # Comfy Desktop 的端口是动态的：8188 被占用时会自动顺延到
            # 8189 / 8190……（实测本机 Comfy Desktop 跑在 8189）。用户填的
            # 默认地址常常因此失效，这里替他试一遍常见端口。
            alternate = _probe_alternate_ports(http, normalized)
            if alternate is None:
                raise
            models, source, normalized = alternate
    finally:
        if owns_client:
            try:
                http.close()
            except Exception:
                pass

    return ComfyUiDiscoveryResult(
        models=models[:MAX_MODELS], base_url=normalized, source=source
    )


#: ComfyUI / Comfy Desktop 常见端口。8188 是标准端口；8189+ 是被占用后
#: 顺延的；8000 是部分桌面封装版用的。
COMMON_COMFYUI_PORTS = (8188, 8189, 8190, 8000, 8180)

#: 指向本机的主机名。host.docker.internal 在容器里解析到宿主——
#: Docker 部署时 Comfy Desktop 常跑在宿主机上，这个地址最常见。
LOCAL_COMFYUI_HOSTS = frozenset(
    {
        "127.0.0.1",
        "localhost",
        "::1",
        "0.0.0.0",
        "host.docker.internal",
    }
)


def _probe_alternate_ports(
    http: httpx.Client, base_url: str
) -> Optional[tuple[list[ComfyUiModel], str, str]]:
    """在同机常见端口上找一个能用的 ComfyUI 实例。

    只对本机地址生效——局域网另一台机器的端口我们无从得知。
    ``host.docker.internal`` 也算本机：它在容器里指向宿主，而 Comfy
    Desktop 恰恰常跑在宿主机上（这是 Docker 部署最常见的组合）。
    """
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(base_url)
    host = parts.hostname or ""
    if host not in LOCAL_COMFYUI_HOSTS:
        return None

    current_port = parts.port
    for port in COMMON_COMFYUI_PORTS:
        if port == current_port:
            continue
        candidate = urlunsplit(
            (parts.scheme, f"{host}:{port}", parts.path, parts.query, parts.fragment)
        )
        try:
            models, source = _fetch_with_fallback(http, candidate)
        except ComfyUiDiscoveryError:
            continue
        if models:
            return models, source, candidate
    return None


def _models_from_folder_payload(payload: Any) -> list[ComfyUiModel]:
    """解析 ``GET /models`` 的响应。

    ComfyUI 有三种返回形态：

    * ``{"checkpoints": ["a.safetensors"], "loras": [...]}``
      —— 老版本，直接就是「目录 → 文件」映射。
    * ``[{"name": "a.safetensors", "folder": "checkpoints"}, ...]``
      —— 已经展开的文件列表。
    * ``["checkpoints", "configs", "loras", ...]``
      —— 新版本（Comfy Desktop）只返回**目录名**，文件要用
      ``GET /models/{folder}`` 逐个取。

    第三种形态在这里返回空列表，由调用方去逐目录抓取。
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
            if not isinstance(entry, dict):
                # 纯字符串元素是**目录名**（新版 ComfyUI 的 /models 只给
                # 目录列表），不是模型文件——由 _folder_names_from_payload
                # 接手逐目录抓取。
                continue
            name = str(entry.get("name") or entry.get("id") or "").strip()
            folder = str(entry.get("folder") or entry.get("type") or "").strip()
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

    只看已知的 loader 节点——``/object_info`` 会返回**全部**节点定义，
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


def _folder_names_from_payload(payload: Any) -> list[str]:
    """从 ``/models`` 的响应里提取目录名列表。

    新版 ComfyUI 返回 ``["checkpoints", "configs", ...]`` 这样的目录名数组。
    """
    if not isinstance(payload, list):
        return []
    folders: list[str] = []
    for entry in payload:
        if not isinstance(entry, str):
            continue
        name = entry.strip()
        if not name or name in NON_MODEL_FOLDERS:
            continue
        if name not in folders:
            folders.append(name)
    return folders


def _fetch_folder_models(
    http: httpx.Client, base_url: str, folder: str
) -> list[ComfyUiModel]:
    """读取单个目录下的模型文件（``GET /models/{folder}``）。"""
    try:
        response = http.get(f"{base_url}/models/{folder}")
    except httpx.HTTPError:
        return []
    if response.status_code >= 400:
        return []
    try:
        payload = response.json()
    except ValueError:
        return []
    if not isinstance(payload, list):
        return []
    models: list[ComfyUiModel] = []
    for entry in payload:
        if isinstance(entry, str):
            name = entry.strip()
        elif isinstance(entry, dict):
            name = str(entry.get("name") or entry.get("id") or "").strip()
        else:
            continue
        if not name or len(name) > 255:
            continue
        models.append(ComfyUiModel(id=name, folder=folder))
    return models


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

        # 新版 ComfyUI：/models 只给目录名，逐个目录取文件
        folders = _folder_names_from_payload(payload)
        if folders:
            collected: list[ComfyUiModel] = []
            for folder in folders:
                collected.extend(_fetch_folder_models(http, base_url, folder))
                if len(collected) >= MAX_MODELS:
                    break
            if collected:
                return collected, "models"

        # 端点存在但没有模型，继续试下一个

    if last_error is not None and last_error.code == "not_found":
        raise ComfyUiDiscoveryError(
            "unsupported",
            "this ComfyUI version exposes no model list endpoint",
        )
    return [], "models"
