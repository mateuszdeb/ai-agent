"""Minimal live and mock model clients. Build your agent around this interface."""

import base64
import mimetypes
import os
import time
from collections import deque
from pathlib import Path
from typing import Any, Protocol

import httpx
from dotenv import load_dotenv
from openai import OpenAI
from openai.types.shared import ReasoningEffort

# Chat-template tokens that some providers leak instead of a parsed tool call.
_TEMPLATE_MARKERS = ("<|channel>", "<tool_call|>", "<|tool_call>", "<end_of_turn>")
_SUMMED_USAGE = ("prompt_tokens", "completion_tokens", "total_tokens", "cost")


class ModelClient(Protocol):
    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]: ...


def image_part(path: str | Path) -> dict[str, Any]:
    """Build a content part for a local image with a recognized file extension."""
    path = Path(path)
    mime, _ = mimetypes.guess_type(path.name)
    if mime is None or not mime.startswith("image/"):
        raise ValueError("Expected a recognized image file extension")
    return image_bytes_part(path.read_bytes(), mime=mime)


def image_bytes_part(data: bytes, *, mime: str) -> dict[str, Any]:
    """Build an image content part from already prepared bytes."""
    encoded = base64.b64encode(data).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}}


def is_broken_reply(text: str | None, tool_calls: list | None) -> bool:
    """An empty reply or leaked template tokens is a provider failure."""
    if tool_calls:
        return False
    return not (text or "").strip() or any(m in text for m in _TEMPLATE_MARKERS)


class OpenRouterClient:
    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        api_key: str | None = None,
        max_tokens: int = 1024,
        reasoning_effort: ReasoningEffort | None = None,
    ) -> None:
        load_dotenv()
        self.model = model or os.getenv("MODEL_NAME")
        self.max_tokens = max_tokens
        self.reasoning_effort = reasoning_effort
        resolved_base_url = (
            base_url
            or os.getenv("LLM_BASE_URL")
            or os.getenv("OPENAI_BASE_URL")
            or "https://openrouter.ai/api/v1"
        )
        is_local = "localhost" in resolved_base_url or "127.0.0.1" in resolved_base_url
        resolved_api_key = (
            api_key
            or os.getenv("OPENROUTER_API_KEY")
            or os.getenv("LLM_API_KEY")
            or ("local" if is_local else None)
        )
        if not resolved_api_key or not self.model:
            raise ValueError(
                "Set OPENROUTER_API_KEY (or LLM_BASE_URL) and MODEL_NAME in .env"
            )
        self.provider = "local" if is_local else "openrouter"
        self.client = OpenAI(
            api_key=resolved_api_key,
            base_url=resolved_base_url,
            timeout=httpx.Timeout(connect=10.0, read=300.0, write=10.0, pool=5.0),
            max_retries=0,
        )

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        request: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "extra_body": {"usage": {"include": True}},
        }
        if tools:
            request["tools"] = tools
        if self.reasoning_effort is not None:
            request["reasoning_effort"] = self.reasoning_effort

        started = time.perf_counter()
        response = self.client.chat.completions.create(**request)
        usage = response.usage.model_dump() if response.usage else {}
        retried_after = None
        message = response.choices[0].message
        if is_broken_reply(message.content, message.tool_calls):
            # Retry once on another provider; the model itself did not fail.
            retried_after = getattr(response, "provider", None)
            if retried_after:
                request["extra_body"] = {
                    **request["extra_body"],
                    "provider": {"ignore": [retried_after]},
                }
            response = self.client.chat.completions.create(**request)
            message = response.choices[0].message
            retry_usage = response.usage.model_dump() if response.usage else {}
            for key in _SUMMED_USAGE:
                usage[key] = (usage.get(key) or 0) + (retry_usage.get(key) or 0)

        return {
            "text": message.content,
            "tool_calls": [
                {
                    "id": call.id,
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                }
                for call in message.tool_calls or []
            ],
            "finish_reason": response.choices[0].finish_reason,
            "model": response.model,
            "provider": getattr(response, "provider", None) or self.provider,
            "retried_after": retried_after,
            "latency_ms": round((time.perf_counter() - started) * 1000),
            "usage": usage,
        }


class MockClient:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = deque(responses)
        self.model = "mock"
        self.provider = "mock"

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        del messages, tools
        if not self.responses:
            raise RuntimeError("Mock response queue is empty")
        return self.responses.popleft()


LocalClient = OpenRouterClient

