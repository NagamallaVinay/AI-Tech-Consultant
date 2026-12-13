"""Local Inbox access to the shared provider registry and request budgets."""
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ai_assistant_shared.model_policy import ModelLimitError

router = APIRouter()


class InboxCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["gemini", "anthropic", "nvidia"]
    system: str = Field(min_length=1, max_length=3500)
    prompt: str = Field(min_length=1, max_length=10000)


@router.post("/internal/inbox/completion")
async def inbox_completion(payload: InboxCompletion, request: Request):
    if (request.headers.get("x-inbox-client") != "local"
            or request.headers.get("origin") is not None
            or request.url.hostname not in {"127.0.0.1", "localhost", "::1"}):
        raise HTTPException(403, "Local Inbox client required")
    try:
        model = request.app.state.model_registry.get_llm(payload.provider)
        result = await model.complete(payload.prompt, system_prompt=payload.system, temperature=0,
                                      max_tokens=512, json_mode=True)
    except ModelLimitError:
        raise HTTPException(429, "Provider budget exhausted") from None
    except (KeyError, RuntimeError, httpx.HTTPError, ValueError):
        raise HTTPException(503, "Provider unavailable") from None
    # Reference rates used by the Phase 3D-B comparison, USD per million tokens.
    estimate = result.cost_usd or None
    if result.provider == "gemini" and result.model == "gemini-3.5-flash-lite":
        estimate = (0.30 * result.input_tokens + 2.50 * result.output_tokens) / 1_000_000
    return {
        "content": result.content, "model": result.model, "provider": result.provider,
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "estimated_usd": 0 if result.cached else estimate, "cached": result.cached,
    }
