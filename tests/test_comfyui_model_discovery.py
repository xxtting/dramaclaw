"""ComfyUI 模型发现测试。"""

from __future__ import annotations

import httpx
import pytest

from novelvideo.comfyui_model_discovery import (
    ComfyUiDiscoveryError,
    _models_from_folder_payload,
    _models_from_object_info,
    fetch_comfyui_models,
    normalize_comfyui_base_url,
)


class TestNormalizeBaseUrl:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("http://127.0.0.1:8188", "http://127.0.0.1:8188"),
            ("http://127.0.0.1:8188/", "http://127.0.0.1:8188"),
            ("http://127.0.0.1:8188/api", "http://127.0.0.1:8188"),
            ("  http://127.0.0.1:8188  ", "http://127.0.0.1:8188"),
            ("https://comfy.example.com", "https://comfy.example.com"),
        ],
    )
    def test_normalizes(self, raw: str, expected: str) -> None:
        assert normalize_comfyui_base_url(raw) == expected

    def test_rejects_empty(self) -> None:
        with pytest.raises(ComfyUiDiscoveryError) as exc:
            normalize_comfyui_base_url("")
        assert exc.value.code == "base_url_required"

    def test_rejects_missing_scheme(self) -> None:
        with pytest.raises(ComfyUiDiscoveryError) as exc:
            normalize_comfyui_base_url("127.0.0.1:8188")
        assert exc.value.code == "base_url_invalid"


class TestFolderPayload:
    def test_parses_dict_shape(self) -> None:
        models = _models_from_folder_payload(
            {"checkpoints": ["a.safetensors", "b.safetensors"], "loras": ["l.safetensors"]}
        )
        assert {m.id for m in models} == {"a.safetensors", "b.safetensors", "l.safetensors"}
        assert next(m for m in models if m.id == "a.safetensors").folder == "checkpoints"

    def test_parses_list_shape(self) -> None:
        models = _models_from_folder_payload(
            [{"name": "a.safetensors", "folder": "checkpoints"}]
        )
        assert models[0].id == "a.safetensors"
        assert models[0].folder == "checkpoints"

    def test_deduplicates(self) -> None:
        models = _models_from_folder_payload({"checkpoints": ["a", "a"]})
        assert len(models) == 1

    def test_ignores_non_list_values(self) -> None:
        assert _models_from_folder_payload({"meta": {"x": 1}}) == []


class TestObjectInfo:
    def test_extracts_loader_models(self) -> None:
        payload = {
            "CheckpointLoaderSimple": {
                "input": {
                    "required": {
                        "ckpt_name": [["a.safetensors", "b.safetensors"], {}],
                        "device": [["cpu", "gpu"], {}],
                    }
                }
            },
            "KSampler": {"input": {"required": {"seed": [["random"], {}]}}},
        }
        models = _models_from_object_info(payload)
        ids = {m.id for m in models}
        assert "a.safetensors" in ids
        assert "b.safetensors" in ids
        # 非模型参数不应被当成模型
        assert "cpu" not in ids
        assert "random" not in ids

    def test_ignores_malformed_nodes(self) -> None:
        assert _models_from_object_info({"X": "not a dict"}) == []
        assert _models_from_object_info({"X": {"input": "nope"}}) == []


class TestFetchComfyUiModels:
    def _client(self, handler) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(handler),
            base_url="http://comfy.local",
        )

    def test_uses_models_endpoint(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/models"
            return httpx.Response(
                200, json={"checkpoints": ["wan2.1.safetensors"]}
            )

        with self._client(handler) as client:
            result = fetch_comfyui_models(
                "http://127.0.0.1:8188", client=client
            )
        assert result.source == "models"
        assert result.models[0].id == "wan2.1.safetensors"
        assert result.base_url == "http://127.0.0.1:8188"

    def test_falls_back_to_object_info(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/models":
                return httpx.Response(404)
            assert request.url.path == "/object_info"
            return httpx.Response(
                200,
                json={
                    "CheckpointLoaderSimple": {
                        "input": {
                            "required": {
                                "ckpt_name": [["fallback.safetensors"], {}]
                            }
                        }
                    }
                },
            )

        with self._client(handler) as client:
            result = fetch_comfyui_models(
                "http://127.0.0.1:8188", client=client
            )
        assert result.source == "object_info"
        assert result.models[0].id == "fallback.safetensors"

    def test_reports_unsupported_when_no_endpoint(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404)

        with self._client(handler) as client:
            with pytest.raises(ComfyUiDiscoveryError) as exc:
                fetch_comfyui_models("http://127.0.0.1:8188", client=client)
        assert exc.value.code == "unsupported"

    def test_network_error_is_opaque(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused 127.0.0.1:8188")

        with self._client(handler) as client:
            with pytest.raises(ComfyUiDiscoveryError) as exc:
                fetch_comfyui_models("http://127.0.0.1:8188", client=client)
        assert exc.value.code == "network_error"
        assert "127.0.0.1" not in exc.value.message

    def test_empty_model_list_is_not_an_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"checkpoints": []})

        with self._client(handler) as client:
            result = fetch_comfyui_models(
                "http://127.0.0.1:8188", client=client
            )
        assert result.models == []

class TestProxyBypass:
    """局域网 ComfyUI 必须绕过宿主的环境代理。

    宿主的 NO_PROXY 通常只豁免 127.0.0.1/localhost，不含局域网地址；
    走代理访问局域网 ComfyUI 会被代理拦截（实测 502 Bad Gateway）。
    """

    def test_default_client_disables_env_proxy(self) -> None:
        import httpx as _httpx

        from novelvideo.comfyui_model_discovery import fetch_comfyui_models as _fetch

        created: list[_httpx.Client] = []
        original = _httpx.Client

        def spy(*args, **kwargs):
            client = original(*args, **kwargs)
            created.append(client)
            return client

        _httpx.Client = spy  # type: ignore[assignment]
        try:
            # 地址不可达也没关系，这里只关心 client 的构造参数。实现会在地址
            # 不通时自动尝试本机常见端口，本机 ComfyUI 开着就可能成功返回，
            # 因此不能要求这里一定抛异常。
            _fetch("http://192.168.0.33:8188", timeout=0.2)
        except Exception:
            pass
        finally:
            _httpx.Client = original  # type: ignore[assignment]

        assert created, "应当创建了默认 client"
        assert created[0].trust_env is False

class TestNewComfyUiModelsFormat:
    """新版 ComfyUI（Comfy Desktop）的 /models 只返回目录名。"""

    def test_folder_names_extracted(self) -> None:
        from novelvideo.comfyui_model_discovery import _folder_names_from_payload

        folders = _folder_names_from_payload(
            ["checkpoints", "vae", "loras", "diffusion_models"]
        )
        assert folders == ["checkpoints", "vae", "loras", "diffusion_models"]

    def test_non_model_folders_excluded(self) -> None:
        from novelvideo.comfyui_model_discovery import _folder_names_from_payload

        folders = _folder_names_from_payload(
            ["checkpoints", "custom_nodes", "configs", "vae", "web"]
        )
        assert "custom_nodes" not in folders
        assert "configs" not in folders
        assert "web" not in folders
        assert "checkpoints" in folders
        assert "vae" in folders

    def test_plain_string_list_is_not_treated_as_models(self) -> None:
        from novelvideo.comfyui_model_discovery import _models_from_folder_payload

        # 纯目录名不能被当成模型文件名
        assert _models_from_folder_payload(["checkpoints", "vae"]) == []

    def test_expands_folders_into_models(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/models":
                return httpx.Response(200, json=["vae", "custom_nodes"])
            if request.url.path == "/models/vae":
                return httpx.Response(200, json=["ae.safetensors"])
            return httpx.Response(404)

        with httpx.Client(
            transport=httpx.MockTransport(handler), base_url="http://comfy.local"
        ) as client:
            result = fetch_comfyui_models("http://127.0.0.1:8188", client=client)
        assert [m.id for m in result.models] == ["ae.safetensors"]
        assert result.models[0].folder == "vae"


class TestPortProbing:
    """Comfy Desktop 端口是动态的：8188 被占用时顺延到 8189。"""

    def test_probes_alternate_local_ports(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.port == 8189:
                return httpx.Response(
                    200, json={"checkpoints": ["real.safetensors"]}
                )
            raise httpx.ConnectError("refused")

        with httpx.Client(
            transport=httpx.MockTransport(handler), base_url="http://comfy.local"
        ) as client:
            result = fetch_comfyui_models("http://127.0.0.1:8188", client=client)
        assert result.base_url == "http://127.0.0.1:8189"
        assert [m.id for m in result.models] == ["real.safetensors"]

    def test_probes_for_docker_internal_host(self) -> None:
        """Docker 部署时 host.docker.internal 指向宿主，Comfy Desktop 常在那儿。"""

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.port == 8189:
                return httpx.Response(
                    200, json={"checkpoints": ["real.safetensors"]}
                )
            raise httpx.ConnectError("refused")

        with httpx.Client(
            transport=httpx.MockTransport(handler), base_url="http://comfy.local"
        ) as client:
            result = fetch_comfyui_models(
                "http://host.docker.internal:8188", client=client
            )
        assert result.base_url == "http://host.docker.internal:8189"
        assert [m.id for m in result.models] == ["real.safetensors"]

    def test_does_not_probe_for_remote_hosts(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        with httpx.Client(
            transport=httpx.MockTransport(handler), base_url="http://comfy.local"
        ) as client:
            with pytest.raises(ComfyUiDiscoveryError) as exc:
                fetch_comfyui_models(
                    "http://192.168.0.33:8188", client=client
                )
        assert exc.value.code == "network_error"

    def test_probing_can_be_disabled(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        with httpx.Client(
            transport=httpx.MockTransport(handler), base_url="http://comfy.local"
        ) as client:
            with pytest.raises(ComfyUiDiscoveryError):
                fetch_comfyui_models(
                    "http://127.0.0.1:8188", client=client, probe_ports=False
                )
