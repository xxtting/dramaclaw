"""第三方 OpenAI 兼容网关的模型列表发现。

用于「模型配置 → 第三方 / Agent 模型」场景：用户填入网关地址与 API Key 后，
无需手敲模型名，直接从网关拉取可用模型列表。

设计要点：

* 只依赖 OpenAI 兼容的 ``GET {base}/models``，因此任何兼容该协议的
  网关（NewAPI、OneAPI、各家云厂商、聚合平台）都能直接用。
* 拉取失败时抛出 :class:`ModelDiscoveryError`，由路由层转成不泄露密钥的
  对外错误信息——上游异常里常常带着请求头，绝不能原样返回。
* 同步实现，由调用方放进 ``asyncio.to_thread``，避免阻塞事件循环。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

DEFAULT_TIMEOUT_SECONDS = 20.0
MAX_MODELS = 500


class ModelDiscoveryError(RuntimeError):
    """模型列表拉取失败。

    ``code`` 用于前端区分失败原因，``message`` 已做脱敏，可安全展示。
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class DiscoveredModel:
    """一个可用模型。"""

    id: str
    owned_by: str = ""
    display_name: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "ownedBy": self.owned_by,
            "displayName": self.display_name or self.id,
        }


@dataclass
class DiscoveryResult:
    """一次模型发现的完整结果。"""

    models: list[DiscoveredModel] = field(default_factory=list)
    base_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "models": [m.to_dict() for m in self.models],
            "baseUrl": self.base_url,
        }


def _normalize_base_url(base_url: str) -> str:
    """把用户填的网关地址规整成可以直接拼 ``/models`` 的形式。

    兼容这几种写法：

    * ``https://api.openai.com``          -> ``https://api.openai.com/v1/models``
    * ``https://api.openai.com/v1``       -> ``https://api.openai.com/v1/models``
    * ``https://api.openai.com/v1/``      -> ``https://api.openai.com/v1/models``
    """
    cleaned = (base_url or "").strip().rstrip("/")
    if not cleaned:
        raise ModelDiscoveryError("base_url_required", "gateway base url is required")
    if not cleaned.lower().startswith(("http://", "https://")):
        raise ModelDiscoveryError(
            "base_url_invalid",
            "gateway base url must start with http:// or https://",
        )
    if cleaned.lower().endswith("/models"):
        cleaned = cleaned[: -len("/models")]
    if not cleaned.lower().endswith("/v1"):
        cleaned = f"{cleaned}/v1"
    return cleaned


def _parse_models(payload: Any) -> list[DiscoveredModel]:
    """从 OpenAI 兼容响应里提取模型列表。"""
    if not isinstance(payload, dict):
        raise ModelDiscoveryError("invalid_response", "unexpected models response shape")
    raw_models = payload.get("data")
    if not isinstance(raw_models, list):
        # 有些网关直接返回数组
        raw_models = payload.get("models") if isinstance(payload.get("models"), list) else None
    if raw_models is None:
        raise ModelDiscoveryError("invalid_response", "models response has no data list")

    models: list[DiscoveredModel] = []
    seen: set[str] = set()
    for entry in raw_models:
        if isinstance(entry, str):
            model_id = entry.strip()
            owner = ""
        elif isinstance(entry, dict):
            model_id = str(entry.get("id") or entry.get("name") or "").strip()
            owner = str(entry.get("owned_by") or entry.get("ownedBy") or "").strip()
        else:
            continue
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        models.append(DiscoveredModel(id=model_id, owned_by=owner))
        if len(models) >= MAX_MODELS:
            break
    return models


def fetch_models(
    base_url: str,
    api_key: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    client: Optional[httpx.Client] = None,
) -> DiscoveryResult:
    """从 OpenAI 兼容网关拉取模型列表。

    :param base_url: 网关地址，可带或不带 ``/v1``
    :param api_key: 访问密钥；为空时按匿名请求处理（部分本地网关允许）
    :param timeout: 超时秒数
    :param client: 可注入的 ``httpx.Client``，便于测试
    """
    normalized = _normalize_base_url(base_url)
    headers = {"Accept": "application/json"}
    key = (api_key or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"

    url = f"{normalized}/models"
    owns_client = client is None
    # trust_env=False: 第三方网关常在局域网或内网，走宿主的环境代理会被
    # 代理拦截（实测局域网地址返回 502 Bad Gateway）。
    http = client or httpx.Client(
        timeout=timeout, follow_redirects=True, trust_env=False
    )
    try:
        try:
            response = http.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            raise ModelDiscoveryError(
                "timeout", "model discovery timed out; check the gateway address"
            ) from exc
        except httpx.HTTPError as exc:
            # 异常文本里可能含请求头与密钥，统一脱敏
            raise ModelDiscoveryError(
                "network_error", "cannot reach the gateway; check the address"
            ) from exc

        if response.status_code in (401, 403):
            raise ModelDiscoveryError(
                "unauthorized", "the gateway rejected this API key"
            )
        if response.status_code == 404:
            raise ModelDiscoveryError(
                "not_found",
                "this gateway does not expose /v1/models; enter the model name manually",
            )
        if response.status_code >= 400:
            raise ModelDiscoveryError(
                "gateway_error",
                f"the gateway returned HTTP {response.status_code}",
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ModelDiscoveryError(
                "invalid_response", "the gateway response is not valid JSON"
            ) from exc

        models = _parse_models(payload)
        return DiscoveryResult(models=models, base_url=normalized)
    finally:
        if owns_client:
            try:
                http.close()
            except Exception:
                pass
