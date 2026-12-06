"""第三方模型列表发现与 Agent 服务商预设的测试。"""

from __future__ import annotations

import httpx
import pytest

from novelvideo.agent_llm_presets import AGENT_LLM_PRESETS, list_agent_llm_presets
from novelvideo.model_discovery import (
    ModelDiscoveryError,
    _normalize_base_url,
    _parse_models,
    fetch_models,
)


class TestNormalizeBaseUrl:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("https://api.openai.com", "https://api.openai.com/v1"),
            ("https://api.openai.com/", "https://api.openai.com/v1"),
            ("https://api.openai.com/v1", "https://api.openai.com/v1"),
            ("https://api.openai.com/v1/", "https://api.openai.com/v1"),
            ("https://api.openai.com/v1/models", "https://api.openai.com/v1"),
            ("  https://api.deepseek.com/v1  ", "https://api.deepseek.com/v1"),
        ],
    )
    def test_normalizes_common_shapes(self, raw: str, expected: str) -> None:
        assert _normalize_base_url(raw) == expected

    def test_rejects_empty(self) -> None:
        with pytest.raises(ModelDiscoveryError) as exc:
            _normalize_base_url("   ")
        assert exc.value.code == "base_url_required"

    def test_rejects_missing_scheme(self) -> None:
        with pytest.raises(ModelDiscoveryError) as exc:
            _normalize_base_url("api.openai.com/v1")
        assert exc.value.code == "base_url_invalid"


class TestParseModels:
    def test_parses_openai_shape(self) -> None:
        models = _parse_models(
            {
                "data": [
                    {"id": "gpt-5.2", "owned_by": "openai"},
                    {"id": "gpt-4o"},
                ]
            }
        )
        assert [m.id for m in models] == ["gpt-5.2", "gpt-4o"]
        assert models[0].owned_by == "openai"

    def test_accepts_plain_string_entries(self) -> None:
        models = _parse_models({"data": ["model-a", "model-b"]})
        assert [m.id for m in models] == ["model-a", "model-b"]

    def test_accepts_bare_array_payload(self) -> None:
        models = _parse_models({"models": [{"name": "m1"}]})
        assert [m.id for m in models] == ["m1"]

    def test_deduplicates(self) -> None:
        models = _parse_models({"data": [{"id": "a"}, {"id": "a"}, {"id": "b"}]})
        assert [m.id for m in models] == ["a", "b"]

    def test_rejects_unexpected_shape(self) -> None:
        with pytest.raises(ModelDiscoveryError) as exc:
            _parse_models({"nope": 1})
        assert exc.value.code == "invalid_response"


class TestFetchModels:
    def _client(self, handler) -> httpx.Client:
        return httpx.Client(
            transport=httpx.MockTransport(handler),
            base_url="https://mock.local",
        )

    def test_returns_models(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.url.path == "/v1/models"
            assert request.headers["Authorization"] == "Bearer sk-test"
            return httpx.Response(
                200, json={"data": [{"id": "m1"}, {"id": "m2"}]}
            )

        with self._client(handler) as client:
            result = fetch_models("https://api.openai.com", "sk-test", client=client)
        assert [m.id for m in result.models] == ["m1", "m2"]
        assert result.base_url == "https://api.openai.com/v1"

    def test_omits_authorization_without_key(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert "Authorization" not in request.headers
            return httpx.Response(200, json={"data": []})

        with self._client(handler) as client:
            fetch_models("https://api.openai.com", "", client=client)

    def test_unauthorized_is_opaque(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, text="invalid key sk-secret")

        with self._client(handler) as client:
            with pytest.raises(ModelDiscoveryError) as exc:
                fetch_models("https://api.openai.com", "sk-secret", client=client)
        assert exc.value.code == "unauthorized"
        # 错误信息绝不能包含密钥
        assert "sk-secret" not in exc.value.message

    def test_not_found_suggests_manual_entry(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(404)

        with self._client(handler) as client:
            with pytest.raises(ModelDiscoveryError) as exc:
                fetch_models("https://api.openai.com", "k", client=client)
        assert exc.value.code == "not_found"
        assert "manually" in exc.value.message

    def test_gateway_error_reports_status(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500)

        with self._client(handler) as client:
            with pytest.raises(ModelDiscoveryError) as exc:
                fetch_models("https://api.openai.com", "k", client=client)
        assert exc.value.code == "gateway_error"
        assert "500" in exc.value.message

    def test_invalid_json(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="not json at all")

        with self._client(handler) as client:
            with pytest.raises(ModelDiscoveryError) as exc:
                fetch_models("https://api.openai.com", "k", client=client)
        assert exc.value.code == "invalid_response"

    def test_network_failure_is_opaque(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("connection refused to sk-secret-host")

        with self._client(handler) as client:
            with pytest.raises(ModelDiscoveryError) as exc:
                fetch_models("https://api.openai.com", "sk-secret", client=client)
        assert exc.value.code == "network_error"
        assert "sk-secret" not in exc.value.message


class TestAgentLlmPresets:
    def test_presets_are_unique_by_id(self) -> None:
        ids = [preset.id for preset in AGENT_LLM_PRESETS]
        assert len(ids) == len(set(ids))

    def test_preset_ids_are_slug_safe(self) -> None:
        for preset in AGENT_LLM_PRESETS:
            assert preset.id.replace("-", "").replace("_", "").isalnum()

    def test_non_custom_presets_have_base_url(self) -> None:
        for preset in AGENT_LLM_PRESETS:
            if preset.id == "custom-openai":
                continue
            assert preset.base_url.startswith("https://")

    def test_non_custom_presets_offer_models(self) -> None:
        for preset in AGENT_LLM_PRESETS:
            if preset.id == "custom-openai":
                continue
            assert preset.models, f"{preset.id} 应给出推荐模型"

    def test_serializes_all_fields(self) -> None:
        items = list_agent_llm_presets()
        assert len(items) == len(AGENT_LLM_PRESETS)
        for item in items:
            assert set(item) == {
                "id",
                "label",
                "baseUrl",
                "models",
                "docsUrl",
                "note",
            }
            assert isinstance(item["models"], list)
