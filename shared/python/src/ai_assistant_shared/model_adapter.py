"""Provider-independent model adapters for LLM and vision models."""
import abc
import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass
from typing import Any, AsyncIterator, Optional

import httpx
from pydantic import BaseModel

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.model_policy import ModelLimitError, ModelPolicyTransport, ModelRequestPolicy

logger = logging.getLogger(__name__)


def _model_client(policy: ModelRequestPolicy) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=120.0, transport=ModelPolicyTransport(policy), trust_env=False)


def _official_endpoint(base_url: str, host: str, version: str) -> str:
    parsed = httpx.URL(base_url)
    if (
        parsed.scheme != "https" or parsed.host != host or parsed.port is not None
        or parsed.userinfo or parsed.query or parsed.fragment
        or parsed.path.rstrip("/") not in ("", "/" + version)
    ):
        raise ValueError(f"Configure the official HTTPS endpoint for {host}")
    return f"https://{host}/{version}"



@dataclass
class ModelResponse:
    """Standardized model response."""
    content: str
    model: str
    provider: str
    latency_ms: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    raw_response: dict[str, Any]
    cached: bool = False


@dataclass
class VisionResponse:
    """Standardized vision model response."""
    content: str
    model: str
    provider: str
    latency_ms: int
    cost_usd: float


class ModelAdapter(abc.ABC):
    """Abstract base class for LLM adapters."""

    @property
    @abc.abstractmethod
    def provider_name(self) -> str:
        """Provider identifier."""
        pass

    @property
    @abc.abstractmethod
    def model_name(self) -> str:
        """Model identifier."""
        pass

    @abc.abstractmethod
    async def complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> ModelResponse:
        """Generate completion."""
        pass

    @abc.abstractmethod
    async def stream_complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        """Stream completion tokens."""
        pass

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        """Calculate estimated cost in USD. Override in subclasses."""
        return 0.0


class NVIDIAAdapter(ModelAdapter):
    """NVIDIA NIM / Nemotron adapter."""

    def __init__(self, api_key: str, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "nvidia"

    @property
    def model_name(self) -> str:
        return self._model

    async def complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        json_mode: bool = False,
        max_retries: int = 3,
        base_delay: float = 1.0,
    ) -> ModelResponse:
        start = time.perf_counter()

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        last_exception = None
        for attempt in range(max_retries + 1):
            try:
                response = await self._client.post(
                    f"{self._base_url}/chat/completions",
                    json=payload,
                    headers=headers,
                )
                if response.status_code == 429:
                    # Rate limited - retry with exponential backoff
                    if attempt < max_retries:
                        delay = base_delay * (2 ** attempt)
                        logger.warning(f"Rate limited, retrying in {delay}s (attempt {attempt + 1}/{max_retries})")
                        await asyncio.sleep(delay)
                        continue
                response.raise_for_status()
                data = response.json()
                break
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429 and attempt < max_retries:
                    delay = base_delay * (2 ** attempt)
                    logger.warning(f"Rate limited, retrying in {delay}s (attempt {attempt + 1}/{max_retries})")
                    await asyncio.sleep(delay)
                    continue
                last_exception = e
                if attempt == max_retries or e.response.status_code < 500:
                    raise
                delay = base_delay * (2 ** attempt)
                logger.warning(f"HTTP error {e.response.status_code}, retrying in {delay}s (attempt {attempt + 1}/{max_retries})")
                await asyncio.sleep(delay)
            except ModelLimitError:
                raise
            except httpx.RequestError as e:
                last_exception = e
                if attempt == max_retries:
                    raise
                delay = base_delay * (2 ** attempt)
                logger.warning(f"Request failed: {e}, retrying in {delay}s (attempt {attempt + 1}/{max_retries})")
                await asyncio.sleep(delay)
        else:
            # All retries exhausted
            if last_exception:
                raise last_exception
            raise RuntimeError("All retries exhausted")

        latency_ms = int((time.perf_counter() - start) * 1000)
        choice = data["choices"][0]
        content = choice["message"]["content"]
        usage = data.get("usage", {})
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)

        return ModelResponse(
            content=content,
            model=self._model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=0.0 if response.headers.get("x-model-cache") == "hit" else self._calculate_cost(input_tokens, output_tokens),
            raw_response=data,
            cached=response.headers.get("x-model-cache") == "hit",
        )

    async def stream_complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        async with self._client.stream(
            "POST",
            f"{self._base_url}/chat/completions",
            json=payload,
            headers=headers,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        delta = data["choices"][0]["delta"]
                        if "content" in delta:
                            yield delta["content"]
                    except json.JSONDecodeError:
                        continue

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        # NVIDIA NIM pricing (approximate)
        return (input_tokens * 0.000001) + (output_tokens * 0.000002)

    async def close(self):
        await self._client.aclose()


class OpenAIAdapter(ModelAdapter):
    """OpenAI API adapter."""

    def __init__(self, api_key: str, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return self._model

    async def complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> ModelResponse:
        start = time.perf_counter()

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        response = await self._client.post(
            f"{self._base_url}/chat/completions",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()

        latency_ms = int((time.perf_counter() - start) * 1000)
        choice = data["choices"][0]
        content = choice["message"]["content"]
        usage = data.get("usage", {})
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)

        return ModelResponse(
            content=content,
            model=self._model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=0.0 if response.headers.get("x-model-cache") == "hit" else self._calculate_cost(input_tokens, output_tokens),
            raw_response=data,
            cached=response.headers.get("x-model-cache") == "hit",
        )

    async def stream_complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        async with self._client.stream(
            "POST",
            f"{self._base_url}/chat/completions",
            json=payload,
            headers=headers,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        delta = data["choices"][0]["delta"]
                        if "content" in delta:
                            yield delta["content"]
                    except json.JSONDecodeError:
                        continue

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        # GPT-4o-mini pricing
        if "gpt-4o-mini" in self._model:
            return (input_tokens * 0.00000015) + (output_tokens * 0.0000006)
        # GPT-4o pricing
        return (input_tokens * 0.000005) + (output_tokens * 0.000015)

    async def close(self):
        await self._client.aclose()


class AnthropicAdapter(ModelAdapter):
    """Anthropic API adapter."""

    def __init__(self, api_key: str, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._base_url = _official_endpoint(base_url, "api.anthropic.com", "v1")
        self._model = model
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self._model

    async def complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> ModelResponse:
        start = time.perf_counter()

        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            system_prompt = ((system_prompt + "\n") if system_prompt else "") + "Return a valid JSON object only."
        if system_prompt:
            payload["system"] = system_prompt

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

        response = await self._client.post(
            f"{self._base_url}/messages",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()

        latency_ms = int((time.perf_counter() - start) * 1000)
        content = "".join(block["text"] for block in data["content"] if block["type"] == "text")
        if not content:
            raise RuntimeError("Claude returned no text")
        if json_mode and not isinstance(json.loads(content), dict):
            raise ValueError("Claude did not return a JSON object")
        usage = data.get("usage", {})
        input_tokens = usage.get("input_tokens", 0)
        output_tokens = usage.get("output_tokens", 0)

        return ModelResponse(
            content=content,
            model=self._model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=0.0 if response.headers.get("x-model-cache") == "hit" else self._calculate_cost(input_tokens, output_tokens),
            raw_response=data,
            cached=response.headers.get("x-model-cache") == "hit",
        )

    async def stream_complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        payload = {
            "model": self._model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if system_prompt:
            payload["system"] = system_prompt

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

        async with self._client.stream(
            "POST",
            f"{self._base_url}/messages",
            json=payload,
            headers=headers,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        if data["type"] == "error":
                            raise RuntimeError("Claude returned a streaming error")
                        if data["type"] == "content_block_delta" and data["delta"].get("type") == "text_delta":
                            yield data["delta"]["text"]
                    except json.JSONDecodeError:
                        continue

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return 0.0  # Provider pricing is not configured for this model.

    async def close(self):
        await self._client.aclose()


class OllamaAdapter(ModelAdapter):
    """Local Ollama adapter."""

    def __init__(self, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model

    async def complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        json_mode: bool = False,
    ) -> ModelResponse:
        start = time.perf_counter()

        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        payload = {
            "model": self._model,
            "prompt": full_prompt,
            "temperature": temperature,
            "num_predict": max_tokens,
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"

        response = await self._client.post(
            f"{self._base_url}/api/generate",
            json=payload,
        )
        response.raise_for_status()
        data = response.json()

        latency_ms = int((time.perf_counter() - start) * 1000)
        content = data.get("response", "")

        # Ollama doesn't return token counts reliably
        input_tokens = len(full_prompt) // 4
        output_tokens = len(content) // 4

        return ModelResponse(
            content=content,
            model=self._model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=0.0,  # Local model
            raw_response=data,
        )

    async def stream_complete(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        full_prompt = prompt
        if system_prompt:
            full_prompt = f"{system_prompt}\n\n{prompt}"

        payload = {
            "model": self._model,
            "prompt": full_prompt,
            "temperature": temperature,
            "num_predict": max_tokens,
            "stream": True,
        }

        async with self._client.stream(
            "POST",
            f"{self._base_url}/api/generate",
            json=payload,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.strip():
                    try:
                        data = json.loads(line)
                        if "response" in data:
                            yield data["response"]
                        if data.get("done", False):
                            break
                    except json.JSONDecodeError:
                        continue

    def _calculate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return 0.0

    async def close(self):
        await self._client.aclose()


class VisionAdapter(abc.ABC):
    """Abstract base class for vision model adapters."""

    @property
    @abc.abstractmethod
    def provider_name(self) -> str:
        pass

    @property
    @abc.abstractmethod
    def model_name(self) -> str:
        pass

    @abc.abstractmethod
    async def analyze_image(
        self,
        image_base64: str,
        prompt: str,
        system_prompt: Optional[str] = None,
    ) -> VisionResponse:
        pass


class NVIDIAVisionAdapter(VisionAdapter):
    """NVIDIA LLaVA vision adapter."""

    def __init__(self, api_key: str, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "nvidia"

    @property
    def model_name(self) -> str:
        return self._model

    async def analyze_image(
        self,
        image_base64: str,
        prompt: str,
        system_prompt: Optional[str] = None,
    ) -> VisionResponse:
        start = time.perf_counter()

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
            ]
        })

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 1024,
        }

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        response = await self._client.post(
            f"{self._base_url}/chat/completions",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()

        latency_ms = int((time.perf_counter() - start) * 1000)
        content = data["choices"][0]["message"]["content"]

        return VisionResponse(
            content=content,
            model=self._model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            cost_usd=0.001,  # Approximate
        )

    async def close(self):
        await self._client.aclose()


class AnthropicVisionAdapter(VisionAdapter):
    """Anthropic Claude vision adapter."""

    def __init__(self, api_key: str, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._base_url = _official_endpoint(base_url, "api.anthropic.com", "v1")
        self._model = model
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self._model

    async def analyze_image(
        self,
        image_base64: str,
        prompt: str,
        system_prompt: Optional[str] = None,
    ) -> VisionResponse:
        start = time.perf_counter()

        messages = []
        messages.append({
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image_base64}}
            ]
        })

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 1024,
        }

        if system_prompt:
            payload["system"] = system_prompt

        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }

        response = await self._client.post(
            f"{self._base_url}/messages",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()

        latency_ms = int((time.perf_counter() - start) * 1000)
        content = "".join(block["text"] for block in data["content"] if block["type"] == "text")

        return VisionResponse(
            content=content,
            model=self._model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            cost_usd=0.0,
        )

    async def close(self):
        await self._client.aclose()


class OpenAIVisionAdapter(VisionAdapter):

    def __init__(self, api_key: str, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return self._model

    async def analyze_image(
        self,
        image_base64: str,
        prompt: str,
        system_prompt: Optional[str] = None,
    ) -> VisionResponse:
        start = time.perf_counter()

        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}}
            ]
        })

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 1024,
        }

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        response = await self._client.post(
            f"{self._base_url}/chat/completions",
            json=payload,
            headers=headers,
        )
        response.raise_for_status()
        data = response.json()

        latency_ms = int((time.perf_counter() - start) * 1000)
        content = data["choices"][0]["message"]["content"]
        usage = data.get("usage", {})
        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)

        return VisionResponse(
            content=content,
            model=self._model,
            provider=self.provider_name,
            latency_ms=latency_ms,
            cost_usd=(input_tokens * 0.000005) + (output_tokens * 0.000015),
        )

    async def close(self):
        await self._client.aclose()


class GeminiAdapter(ModelAdapter, VisionAdapter):
    """Google Gemini text and inline-image generation via the official REST API."""

    def __init__(self, api_key: str, base_url: str, model: str, *, client: httpx.AsyncClient | None = None):
        self._base_url = _official_endpoint(base_url, "generativelanguage.googleapis.com", "v1beta")
        self._model = model.removeprefix("models/")
        if not self._model or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-._" for char in self._model):
            raise ValueError("Invalid Gemini model identifier")
        self._headers = {"x-goog-api-key": api_key}
        self._client = client if client is not None else _model_client(ModelRequestPolicy(get_settings(), self.provider_name))

    @property
    def provider_name(self) -> str:
        return "gemini"

    @property
    def model_name(self) -> str:
        return self._model

    def _payload(self, parts, system_prompt, temperature, max_tokens, json_mode=False):
        generation = {"temperature": temperature, "maxOutputTokens": max_tokens}
        if json_mode:
            generation["responseMimeType"] = "application/json"
        payload = {"contents": [{"role": "user", "parts": parts}], "generationConfig": generation}
        if system_prompt:
            payload["systemInstruction"] = {"parts": [{"text": system_prompt}]}
        return payload

    @staticmethod
    def _text(data: dict) -> str:
        candidates = data.get("candidates") or []
        if not candidates:
            return ""
        return "".join(
            part.get("text", "") for part in candidates[0].get("content", {}).get("parts", [])
            if not part.get("thought")
        )

    async def _generate(self, payload: dict) -> ModelResponse:
        start = time.perf_counter()
        response = await self._client.post(
            f"{self._base_url}/models/{self._model}:generateContent", json=payload, headers=self._headers,
        )
        latency_ms = round(1000 * (time.perf_counter() - start))
        if response.is_error:
            logger.warning("Gemini model=%s HTTP status=%d latency_ms=%d", self._model, response.status_code, latency_ms)
        response.raise_for_status()
        data = response.json()
        candidates = data.get("candidates") or []
        finish = candidates[0].get("finishReason") if candidates else None
        usage = data.get("usageMetadata", {})
        logger.info("Gemini model=%s HTTP status=%d finish=%s input=%d output=%d thought=%d latency_ms=%d cached=%s",
                    self._model, response.status_code,
                    finish if finish in ("STOP", "MAX_TOKENS", "SAFETY", "RECITATION") else "other_or_missing",
                    usage.get("promptTokenCount", 0), usage.get("candidatesTokenCount", 0),
                    usage.get("thoughtsTokenCount", 0), latency_ms, response.headers.get("x-model-cache") == "hit")
        content = self._text(data)
        if not content:
            raise RuntimeError("Gemini returned no text")
        return ModelResponse(
            content=content, model=self._model, provider=self.provider_name,
            latency_ms=latency_ms,
            input_tokens=usage.get("promptTokenCount", 0),
            output_tokens=usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
            cost_usd=0.0, raw_response=data, cached=response.headers.get("x-model-cache") == "hit",
        )

    async def complete(
        self, prompt: str, system_prompt: str | None = None, temperature: float = 0.0,
        max_tokens: int = 1024, json_mode: bool = False,
    ) -> ModelResponse:
        result = await self._generate(self._payload([{"text": prompt}], system_prompt, temperature, max_tokens, json_mode))
        if result.raw_response["candidates"][0].get("finishReason") != "STOP":
            raise ValueError("Gemini did not complete the text response")
        if json_mode and not isinstance(json.loads(result.content), dict):
            raise ValueError("Gemini did not return a JSON object")
        return result

    async def stream_complete(
        self, prompt: str, system_prompt: str | None = None, temperature: float = 0.0,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        payload = self._payload([{"text": prompt}], system_prompt, temperature, max_tokens)
        async with self._client.stream(
            "POST", f"{self._base_url}/models/{self._model}:streamGenerateContent",
            params={"alt": "sse"}, json=payload, headers=self._headers,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data = json.loads(line[6:])
                    if "error" in data:
                        raise RuntimeError("Gemini returned a streaming error")
                    content = self._text(data)
                    if content:
                        yield content

    async def analyze_image(
        self, image_base64: str, prompt: str, system_prompt: str | None = None,
        *, mime_type: str = "image/jpeg", max_tokens: int = 1024,
    ) -> VisionResponse:
        if mime_type not in {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}:
            raise ValueError("Unsupported Gemini image MIME type")
        parts = [{"text": prompt}, {"inlineData": {"mimeType": mime_type, "data": image_base64}}]
        result = await self._generate(self._payload(parts, system_prompt, 0.0, max_tokens))
        if result.raw_response["candidates"][0].get("finishReason") != "STOP":
            raise RuntimeError("Gemini did not complete the image description")
        return VisionResponse(result.content, result.model, result.provider, result.latency_ms, result.cost_usd)

    async def close(self):
        await self._client.aclose()


class ModelRegistry:
    """Registry for managing model adapters."""

    def __init__(self):
        self._llm_adapters: dict[str, ModelAdapter] = {}
        self._vision_adapters: dict[str, VisionAdapter] = {}
        self._default_llm: Optional[ModelAdapter] = None
        self._default_vision: Optional[VisionAdapter] = None
        self.policies: dict[str, ModelRequestPolicy] = {}

    def status(self):
        return {name: {"requests": policy.requests, "reserved_tokens": policy.reserved_tokens}
                for name, policy in self.policies.items()}

    def register_llm(self, name: str, adapter: ModelAdapter, default: bool = False):
        self._llm_adapters[name] = adapter
        if default:
            self._default_llm = adapter

    def register_vision(self, name: str, adapter: VisionAdapter, default: bool = False):
        self._vision_adapters[name] = adapter
        if default:
            self._default_vision = adapter

    def get_llm(self, name: Optional[str] = None) -> ModelAdapter:
        if name:
            return self._llm_adapters[name]
        if self._default_llm is None:
            raise RuntimeError("No default LLM adapter configured")
        return self._default_llm

    def get_vision(self, name: Optional[str] = None) -> VisionAdapter:
        if name:
            return self._vision_adapters[name]
        if self._default_vision is None:
            raise RuntimeError("No default vision adapter configured")
        return self._default_vision

    async def close_all(self):
        for adapter in self._llm_adapters.values():
            if hasattr(adapter, "close"):
                await adapter.close()
        for adapter in self._vision_adapters.values():
            if hasattr(adapter, "close"):
                await adapter.close()


def create_model_registry() -> ModelRegistry:
    """Configure explicit provider selection and share request budgets across text and vision."""
    settings = get_settings()
    registry = ModelRegistry()
    providers = (
        ("anthropic", settings.anthropic_api_key, settings.anthropic_base_url, settings.anthropic_model,
         settings.anthropic_vision_model, AnthropicAdapter, AnthropicVisionAdapter),
        ("gemini", settings.gemini_api_key, settings.gemini_base_url, settings.gemini_model,
         settings.gemini_vision_model or settings.gemini_model, GeminiAdapter, GeminiAdapter),
        ("nvidia", settings.nvidia_api_key, settings.nvidia_base_url, settings.nvidia_model,
         settings.nvidia_vision_model, NVIDIAAdapter, NVIDIAVisionAdapter),
        ("openai", settings.openai_api_key, settings.openai_base_url, settings.openai_model,
         settings.openai_vision_model, OpenAIAdapter, OpenAIVisionAdapter),
    )
    for name, key, base, text_model, vision_model, text_adapter, vision_adapter in providers:
        if not key or key.startswith("your_"):
            continue
        policy = ModelRequestPolicy(settings, name)
        registry.policies[name] = policy
        registry.register_llm(
            name, text_adapter(key, base, text_model, client=_model_client(policy)),
            default=name == settings.default_llm_provider,
        )
        registry.register_vision(
            name, vision_adapter(key, base, vision_model, client=_model_client(policy)),
            default=name == settings.default_vision_provider,
        )
    registry.register_llm(
        "ollama", OllamaAdapter(settings.ollama_base_url, settings.ollama_model),
        default=settings.default_llm_provider == "ollama",
    )
    return registry
