"""Single-attempt Ollama transport for local receipt analysis."""

import os
from ipaddress import ip_address
from time import perf_counter
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from openai.types.chat import ChatCompletion
from pydantic import ValidationError

from agent_project.llm import is_broken_reply

_TIMEOUT = httpx.Timeout(connect=10.0, read=120.0, write=10.0, pool=5.0)
_USAGE_FIELDS = {"prompt_tokens", "completion_tokens", "total_tokens"}

ModelErrorCode = Literal[
    "model_configuration_error",
    "model_unavailable",
    "model_timeout",
    "model_protocol_error",
]


class VisionModelError(RuntimeError):
    """Local model failure with a stable code and a safe display message."""

    def __init__(self, code: ModelErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def _completion_url(base_url: str) -> httpx.URL:
    try:
        url = httpx.URL(base_url)
        host = "127.0.0.1" if url.host == "localhost" else url.host
        if (
            not ip_address(host).is_loopback
            or url.scheme != "http"
            or url.userinfo
            or url.query
            or url.fragment
        ):
            raise ValueError("Invalid loopback address")
        base_path = url.path.rstrip("/") or "/v1"
        return url.copy_with(host=host, path=f"{base_path}/chat/completions")
    except (ValueError, httpx.InvalidURL):
        raise VisionModelError(
            "model_configuration_error", "Set LLM_BASE_URL to a loopback HTTP address."
        ) from None


class VisionModelClient:
    """Implement ModelClient using one local request per completion."""

    provider = "local"

    def __init__(
        self,
        model: str | None = None,
        base_url: str | None = None,
        *,
        max_tokens: int = 512,
    ) -> None:
        load_dotenv()
        self.model = (model or os.getenv("MODEL_NAME") or "").strip()
        if not self.model:
            raise VisionModelError(
                "model_configuration_error", "Set MODEL_NAME for the local model."
            )
        self._url = _completion_url(base_url or os.getenv("LLM_BASE_URL") or "")
        self._max_tokens = max_tokens

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        request = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": self._max_tokens,
            "reasoning_effort": "none",
            "stream": False,
        }
        if tools:
            request["tools"] = tools

        started = perf_counter()
        try:
            with httpx.Client(
                timeout=_TIMEOUT, trust_env=False, follow_redirects=False
            ) as client:
                response = client.post(self._url, json=request)
        except httpx.TimeoutException:
            raise VisionModelError(
                "model_timeout", "The local model request timed out."
            ) from None
        except httpx.RequestError:
            raise VisionModelError(
                "model_unavailable", "The local model could not be reached."
            ) from None

        latency_ms = round((perf_counter() - started) * 1000)
        if response.is_redirect:
            raise VisionModelError(
                "model_protocol_error", "The local model returned a redirect."
            )
        if not response.is_success:
            raise VisionModelError(
                "model_unavailable", "The local model rejected the request."
            )
        try:
            completion = ChatCompletion.model_validate_json(
                response.content, strict=True
            )
        except ValidationError:
            raise VisionModelError(
                "model_protocol_error",
                "The local model returned invalid response data.",
            ) from None

        if len(completion.choices) != 1:
            raise VisionModelError(
                "model_protocol_error", "Expected one completion from the local model."
            )
        choice = completion.choices[0]
        calls = choice.message.tool_calls or []
        if is_broken_reply(choice.message.content, calls) or any(
            call.type != "function" for call in calls
        ):
            raise VisionModelError(
                "model_protocol_error", "The local model returned an unusable reply."
            )
        return {
            "text": choice.message.content,
            "tool_calls": [
                {
                    "id": call.id,
                    "name": call.function.name,
                    "arguments": call.function.arguments,
                }
                for call in calls
            ],
            "finish_reason": choice.finish_reason,
            "model": completion.model,
            "provider": self.provider,
            "latency_ms": latency_ms,
            "usage": (
                completion.usage.model_dump(include=_USAGE_FIELDS)
                if completion.usage
                else {}
            ),
        }
