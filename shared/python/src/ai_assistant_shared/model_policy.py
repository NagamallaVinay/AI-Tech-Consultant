"""Request and estimated token limits shared by a provider's text and vision clients."""
import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from typing import Any

import httpx

from .config import Settings
from .workspace_controls import PROVIDERS, effective_budget


class ModelLimitError(RuntimeError):
    """A configured outbound model limit was reached."""


def _request_size(value: Any) -> int:
    """Conservatively estimate text from UTF-8 and reserve separately for inline images."""
    if isinstance(value, dict):
        if "data" in value and (value.get("type") == "base64" or "mimeType" in value):
            if len(value["data"]) > 5_600_000:
                raise ModelLimitError("Inline model images must be at most 4 MiB")
            return 8192
        if isinstance(value.get("url"), str) and value["url"].startswith("data:image/"):
            if len(value["url"]) > 5_600_100:
                raise ModelLimitError("Inline model images must be at most 4 MiB")
            return 8192
        return 4 + sum(len(key) + _request_size(part) for key, part in value.items())
    if isinstance(value, list):
        return sum(_request_size(part) + 4 for part in value)
    if isinstance(value, str):
        return len(value.encode("utf-8")) + 2
    return len(str(value))


class ModelRequestPolicy:
    """Track caps per provider and registry lifetime, and cache bounded successful replies."""

    def __init__(self, settings: Settings, provider: str):
        self.settings = settings
        self.provider = provider
        self.max_requests = getattr(settings, f"{provider}_max_requests_per_run", 12)
        self.max_output_tokens = getattr(settings, f"{provider}_max_output_tokens", 1024)
        self.token_budget = getattr(settings, f"{provider}_token_budget_per_run", 60000)
        self.cache_size = settings.model_response_cache_size
        self.cache_ttl = settings.model_response_cache_ttl_seconds
        self.requests = 0
        self.reserved_tokens = 0
        self.lock = asyncio.Lock()
        self.cache: OrderedDict[bytes, tuple[float, bytes]] = OrderedDict()

    def reserve(self, payload: dict, output_tokens: int) -> None:
        estimate = _request_size(payload) + 64 + output_tokens
        caps = (effective_budget(self.settings, self.provider) if self.provider in PROVIDERS
                else {"requests": self.max_requests, "tokens": self.token_budget})
        if self.requests >= min(self.max_requests, caps["requests"]):
            raise ModelLimitError("Provider request limit reached for this run")
        if self.reserved_tokens + estimate > min(self.token_budget, caps["tokens"]):
            raise ModelLimitError("Provider token budget reached for this run")
        self.requests += 1
        self.reserved_tokens += estimate


class ModelPolicyTransport(httpx.AsyncBaseTransport):
    """Enforce the budget immediately before each outbound HTTP attempt."""

    def __init__(self, policy: ModelRequestPolicy, upstream: httpx.AsyncBaseTransport | None = None):
        self.policy = policy
        self.upstream = upstream if upstream is not None else httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        options = payload.get("generationConfig", payload.get("options", {}))
        tokens = payload.get("max_tokens", options.get("maxOutputTokens", options.get("num_predict", payload.get("num_predict"))))
        if type(tokens) is not int or tokens < 1:
            raise ModelLimitError("An explicit positive output token limit is required")
        if tokens > self.policy.max_output_tokens:
            raise ModelLimitError("Request exceeds the provider's maximum output tokens")
        streaming = payload.get("stream") is True or request.url.path.endswith(":streamGenerateContent")
        if streaming or not self.policy.cache_size or not self.policy.cache_ttl:
            async with self.policy.lock:
                self.policy.reserve(payload, tokens)
            return await self.upstream.handle_async_request(request)

        key = hashlib.sha256(str(request.url).encode() + b"\\0" + request.content).digest()
        # Keep lookup and fill together so concurrent identical requests are billed once.
        async with self.policy.lock:
            entry = self.policy.cache.pop(key, None)
            if entry and time.monotonic() < entry[0]:
                self.policy.cache[key] = entry
                return httpx.Response(200, content=entry[1], headers={"x-model-cache": "hit"})
            self.policy.reserve(payload, tokens)
            response = await self.upstream.handle_async_request(request)
            if response.status_code != 200:
                return response
            try:
                body = await response.aread()
            finally:
                await response.aclose()
            if len(body) <= 256_000:
                try:
                    data = json.loads(body)
                except ValueError:
                    data = {}
                if isinstance(data, dict) and _complete_reply(data):
                    self.policy.cache[key] = (time.monotonic() + self.policy.cache_ttl, body)
                    if len(self.policy.cache) > self.policy.cache_size:
                        self.policy.cache.popitem(last=False)
            return httpx.Response(200, content=body, headers={"content-type": "application/json"})

    async def aclose(self) -> None:
        await self.upstream.aclose()


def _complete_reply(data: dict) -> bool:
    """Cache successful completed generations rather than safety blocks or partial replies."""
    if "content" in data:
        return data.get("stop_reason") in {"end_turn", "stop_sequence"} and any(
            part.get("type") == "text" and part.get("text") for part in data["content"]
        )
    if data.get("candidates"):
        candidate = data["candidates"][0]
        return candidate.get("finishReason") == "STOP" and any(
            part.get("text") and not part.get("thought")
            for part in candidate.get("content", {}).get("parts", [])
        )
    if data.get("choices"):
        choice = data["choices"][0]
        return choice.get("finish_reason") == "stop" and bool(choice.get("message", {}).get("content"))
    return bool(data.get("done") and data.get("response"))
