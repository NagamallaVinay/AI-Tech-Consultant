import asyncio
import json

import httpx
import pytest

from ai_assistant_shared import model_adapter as adapters
from ai_assistant_shared.config import Settings
from ai_assistant_shared.model_policy import ModelLimitError, ModelPolicyTransport, ModelRequestPolicy


def client(policy, handler):
    return httpx.AsyncClient(transport=ModelPolicyTransport(policy, httpx.MockTransport(handler)))


@pytest.mark.asyncio
async def test_official_claude_messages_and_cache_share_budget():
    settings = Settings(_env_file=None, ANTHROPIC_MAX_REQUESTS_PER_RUN=1)
    policy = ModelRequestPolicy(settings, "anthropic")
    observed = []

    def handler(request):
        observed.append(request)
        assert request.url == httpx.URL("https://api.anthropic.com/v1/messages")
        assert request.headers["x-api-key"] == "mock-claude"
        assert request.headers["anthropic-version"] == "2023-06-01"
        body = json.loads(request.content)
        assert body["messages"] == [{"role": "user", "content": "Classify"}]
        assert body["system"].endswith("Return a valid JSON object only.")
        return httpx.Response(200, json={
            "content": [{"type": "text", "text": '{"category":"request"}'}],
            "stop_reason": "end_turn", "usage": {"input_tokens": 14, "output_tokens": 7},
        })

    async with client(policy, handler) as http:
        claude = adapters.AnthropicAdapter("mock-claude", "https://api.anthropic.com/v1", "claude-test", client=http)
        first, second = await asyncio.gather(*(claude.complete("Classify", json_mode=True) for _ in range(2)))
        assert (first.input_tokens, first.output_tokens) == (14, 7)
        assert json.loads(first.content) == {"category": "request"}
        assert {first.cached, second.cached} == {False, True}
        with pytest.raises(ModelLimitError, match="request limit"):
            await claude.complete("Other prompt")
    assert len(observed) == policy.requests == 1


@pytest.mark.asyncio
async def test_gemini_text_vision_and_stream_use_official_api():
    settings = Settings(_env_file=None, GEMINI_MAX_REQUESTS_PER_RUN=3)
    policy = ModelRequestPolicy(settings, "gemini")
    observed = []

    def handler(request):
        assert request.url.host == "generativelanguage.googleapis.com"
        assert request.headers["x-goog-api-key"] == "mock-gemini"
        assert "key" not in request.url.params
        payload = json.loads(request.content)
        observed.append(payload)
        generation = {"content": {"parts": [{"thought": True, "text": "hidden"}, {"text": '{"ok":true}'}]}, "finishReason": "STOP"}
        result = {"candidates": [generation], "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3, "thoughtsTokenCount": 2}}
        if request.url.path.endswith(":streamGenerateContent"):
            assert request.url.params["alt"] == "sse"
            return httpx.Response(200, text="data: " + json.dumps(result) + "\n\n")
        assert request.url.path == "/v1beta/models/gemini-test:generateContent"
        return httpx.Response(200, json=result)

    async with client(policy, handler) as text_http, client(policy, handler) as vision_http:
        text = adapters.GeminiAdapter("mock-gemini", "https://generativelanguage.googleapis.com", "gemini-test", client=text_http)
        vision = adapters.GeminiAdapter("mock-gemini", "https://generativelanguage.googleapis.com/v1beta", "models/gemini-test", client=vision_http)
        result = await text.complete("Summarize", "Be brief", max_tokens=80, json_mode=True)
        assert (result.input_tokens, result.output_tokens) == (5, 5)
        assert observed[0]["generationConfig"]["responseMimeType"] == "application/json"
        assert observed[0]["systemInstruction"]["parts"] == [{"text": "Be brief"}]
        description = await vision.analyze_image("aW1hZ2U=", "Describe", mime_type="image/png")
        assert description.content == '{"ok":true}'
        assert observed[1]["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "image/png"
        assert [part async for part in text.stream_complete("Stream")] == ['{"ok":true}']
        with pytest.raises(ModelLimitError, match="request limit"):
            await vision.analyze_image("aW1hZ2U=", "Different image prompt")
    assert policy.requests == 3


@pytest.mark.asyncio
async def test_gemini_rejects_truncated_text_even_when_json_parses():
    def handler(request):
        return httpx.Response(200, json={"candidates": [{
            "content": {"parts": [{"text": '{"abstain":false}'}]}, "finishReason": "MAX_TOKENS",
        }]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        adapter = adapters.GeminiAdapter("mock-gemini", "https://generativelanguage.googleapis.com/v1beta",
                                         "gemini-test", client=http)
        with pytest.raises(ValueError, match="did not complete"):
            await adapter.complete("Select evidence", max_tokens=80, json_mode=True)


@pytest.mark.asyncio
async def test_token_caps_and_failed_requests_do_not_trigger_fallback():
    settings = Settings(_env_file=None, NVIDIA_MAX_REQUESTS_PER_RUN=5, NVIDIA_MAX_OUTPUT_TOKENS=16,
                        NVIDIA_TOKEN_BUDGET_PER_RUN=280)
    policy = ModelRequestPolicy(settings, "nvidia")
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429)

    async with client(policy, handler) as http:
        nvidia = adapters.NVIDIAAdapter("mock-nvidia", "https://integrate.api.nvidia.com/v1", "nemotron-test", client=http)
        with pytest.raises(ModelLimitError, match="maximum output"):
            await nvidia.complete("Hello", max_tokens=17)
        assert not calls
        with pytest.raises(ModelLimitError, match="token budget"):
            await nvidia.complete("x" * 1000, max_tokens=8)
        assert not calls
        with pytest.raises(ModelLimitError, match="token budget"):
            await nvidia.complete("Hello", max_tokens=8, max_retries=3, base_delay=0.0)
    assert len(calls) == policy.requests > 0


@pytest.mark.asyncio
async def test_missing_primary_never_selects_nvidia(monkeypatch):
    settings = Settings(_env_file=None, ANTHROPIC_API_KEY=None, GEMINI_API_KEY=None, NVIDIA_API_KEY="mock-nvidia",
                        DEFAULT_LLM_PROVIDER="anthropic", DEFAULT_VISION_PROVIDER="gemini")
    monkeypatch.setattr(adapters, "get_settings", lambda: settings)
    registry = adapters.create_model_registry()
    try:
        with pytest.raises(RuntimeError, match="No default LLM"):
            registry.get_llm()
        with pytest.raises(RuntimeError, match="No default vision"):
            registry.get_vision()
        assert registry.get_llm("nvidia").provider_name == "nvidia"
    finally:
        await registry.close_all()


def test_hosted_credentials_are_restricted_to_official_endpoints():
    with pytest.raises(ValueError, match="official HTTPS"):
        adapters.AnthropicAdapter("mock", "https://other.example.com", "claude-test")
    with pytest.raises(ValueError, match="official HTTPS"):
        adapters.GeminiAdapter("mock", "http://generativelanguage.googleapis.com", "gemini-test")
