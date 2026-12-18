import json

import httpx
import pytest

from agent_project.llm import ModelClient
from agent_project.vision import model as vision_model
from agent_project.vision.model import VisionModelClient, VisionModelError

MESSAGES = [
    {
        "role": "user",
        "content": [
            {"type": "text", "text": "Read this receipt"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}},
        ],
    }
]
TOOLS = [
    {
        "type": "function",
        "function": {"name": "finish", "parameters": {"type": "object"}},
    }
]


def _completion(*, content=None, calls=()):
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1,
        "model": "local-gemma",
        "choices": [
            {
                "index": 0,
                "finish_reason": "tool_calls" if calls else "stop",
                "message": {
                    "role": "assistant",
                    "content": content,
                    "tool_calls": list(calls),
                },
            }
        ],
        "usage": {"prompt_tokens": 60, "completion_tokens": 5, "total_tokens": 65},
    }


@pytest.fixture
def capture_requests(monkeypatch):
    real_client = httpx.Client

    def install(handler):
        requests = []

        def capture(request):
            requests.append(request)
            return handler(request)

        def make_client(**kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False
            return real_client(transport=httpx.MockTransport(capture), **kwargs)

        monkeypatch.setattr(vision_model.httpx, "Client", make_client)
        return requests

    return install


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("http://localhost:11434/v1", "http://127.0.0.1:11434/v1/chat/completions"),
        ("http://127.0.0.2:8800", "http://127.0.0.2:8800/v1/chat/completions"),
        ("http://[::1]:11434/v1/", "http://[::1]:11434/v1/chat/completions"),
    ],
)
def test_sends_one_local_multimodal_request(
    capture_requests, monkeypatch, base_url, expected
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "unused-cloud-key")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "X-Private: unused-cloud-header")
    reply = _completion(
        calls=[
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "finish", "arguments": "{}"},
            },
        ]
    )
    requests = capture_requests(lambda _: httpx.Response(200, json=reply))
    client: ModelClient = VisionModelClient(model="local-gemma", base_url=base_url)

    result = client.complete(MESSAGES, tools=TOOLS)

    (request,) = requests
    assert request.method == "POST"
    assert str(request.url) == expected
    assert "authorization" not in request.headers
    assert "x-private" not in request.headers
    assert json.loads(request.content) == {
        "model": "local-gemma",
        "messages": MESSAGES,
        "tools": TOOLS,
        "temperature": 0,
        "max_tokens": 512,
        "reasoning_effort": "none",
        "stream": False,
    }
    assert result["tool_calls"] == [
        {"id": "call_1", "name": "finish", "arguments": "{}"}
    ]
    assert result["provider"] == "local"
    assert result["usage"] == reply["usage"]


@pytest.mark.parametrize(
    "base_url",
    [
        "http://localhost.example.invalid/v1",
        "http://localhost@outside.example.invalid/v1",
        "http://outside.example.invalid/127.0.0.1",
        "http://190.0.0.1/v1",
        "http://0.0.0.0/v1",
        "https://localhost/v1",
        "http://user@localhost/v1",
        "http://localhost/v1?key=secret",
        "http://localhost/v1#fragment",
        "http://[::1",
    ],
)
def test_rejects_invalid_endpoint_before_request(capture_requests, base_url) -> None:
    requests = capture_requests(lambda _: pytest.fail("Unexpected model request"))
    with pytest.raises(VisionModelError) as error:
        VisionModelClient(model="local-gemma", base_url=base_url)

    assert error.value.code == "model_configuration_error"
    assert base_url not in str(error.value)
    assert requests == []


def test_reads_local_configuration(monkeypatch, capture_requests) -> None:
    monkeypatch.setenv("MODEL_NAME", "local-gemma")
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:9000/v1")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://outside.example.invalid")
    requests = capture_requests(
        lambda _: httpx.Response(200, json=_completion(content="ready"))
    )

    assert VisionModelClient().complete(MESSAGES)["text"] == "ready"
    assert str(requests[0].url) == "http://127.0.0.1:9000/v1/chat/completions"


def test_missing_local_endpoint_fails_without_provider_fallback(monkeypatch) -> None:
    monkeypatch.setattr(vision_model, "load_dotenv", lambda: None)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://outside.example.invalid")
    monkeypatch.setenv("OPENROUTER_API_KEY", "unused-cloud-key")

    with pytest.raises(VisionModelError, match="LLM_BASE_URL") as error:
        VisionModelClient(model="local-gemma")
    assert error.value.code == "model_configuration_error"


def test_missing_model_name_fails_before_sending(monkeypatch) -> None:
    monkeypatch.setattr(vision_model, "load_dotenv", lambda: None)
    monkeypatch.delenv("MODEL_NAME", raising=False)
    with pytest.raises(VisionModelError, match="MODEL_NAME") as error:
        VisionModelClient(base_url="http://localhost:11434/v1")
    assert error.value.code == "model_configuration_error"


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            httpx.Response(
                307, headers={"Location": "https://outside.example.invalid"}
            ),
            "model_protocol_error",
        ),
        (httpx.Response(503, text="private failure"), "model_unavailable"),
        (httpx.Response(200, text="private invalid JSON"), "model_protocol_error"),
        (httpx.Response(200, json=_completion()), "model_protocol_error"),
        (
            httpx.Response(200, json={**_completion(content="ready"), "choices": []}),
            "model_protocol_error",
        ),
    ],
)
def test_bad_response_sends_one_request(capture_requests, response, expected) -> None:
    requests = capture_requests(lambda _: response)
    client = VisionModelClient(model="local-gemma", base_url="http://localhost:11434")

    with pytest.raises(VisionModelError) as error:
        client.complete(MESSAGES, tools=TOOLS)

    assert error.value.code == expected
    assert "private" not in str(error.value)
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("error_type", "expected"),
    [(httpx.ReadTimeout, "model_timeout"), (httpx.ConnectError, "model_unavailable")],
)
def test_transport_error_sends_one_request(
    capture_requests, error_type, expected
) -> None:
    def fail(request):
        raise error_type("private failure", request=request)

    requests = capture_requests(fail)
    client = VisionModelClient(model="local-gemma", base_url="http://localhost:11434")

    with pytest.raises(VisionModelError) as error:
        client.complete(MESSAGES, tools=TOOLS)

    assert error.value.code == expected
    assert "private" not in str(error.value)
    assert len(requests) == 1
