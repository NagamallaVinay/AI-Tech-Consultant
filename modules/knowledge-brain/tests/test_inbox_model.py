"""Inbox model calls share the existing registry and fail closed."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ai_assistant_shared.model_policy import ModelLimitError
from knowledge_brain.api.routes_inbox_model import router


def test_inbox_bridge_validates_access_provider_and_returns_bounded_usage():
    app = FastAPI()
    app.include_router(router)
    model = AsyncMock()
    model.complete.return_value = SimpleNamespace(
        content="{}", model="mock", provider="gemini", input_tokens=4, output_tokens=2,
        cost_usd=0.01, cached=True,
    )
    app.state.model_registry = Mock()
    app.state.model_registry.get_llm.return_value = model
    payload = {"provider": "gemini", "system": "System instruction", "prompt": "Synthetic content"}
    headers = {"x-inbox-client": "local"}
    path = "/internal/inbox/completion"

    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post(path, json=payload).status_code == 403
        assert client.post(path, json=payload, headers={**headers, "origin": "https://external.invalid"}).status_code == 403
        assert client.post(path, json=payload, headers={**headers, "host": "external.invalid"}).status_code == 403
        assert client.post(path, json={**payload, "provider": "unconfigured"}, headers=headers).status_code == 422
        assert client.post(path, json={**payload, "prompt": "x" * 10001}, headers=headers).status_code == 422
        model.complete.assert_not_called()

        response = client.post(path, json=payload, headers=headers)
        assert response.status_code == 200
        assert response.json() == {"content": "{}", "model": "mock", "provider": "gemini",
                                   "input_tokens": 4, "output_tokens": 2, "estimated_usd": 0, "cached": True}
        app.state.model_registry.get_llm.assert_called_once_with("gemini")
        model.complete.assert_awaited_once_with(
            "Synthetic content", system_prompt="System instruction", temperature=0, max_tokens=512, json_mode=True)
        model.complete.side_effect = ModelLimitError("provider budget")
        assert client.post(path, json=payload, headers=headers).status_code == 429
