import json
from copy import deepcopy
from pathlib import Path

import pytest

from agent_project.llm import MockClient
from agent_project.vision import runner
from agent_project.vision.actions import VISION_TOOL_DEFINITIONS
from agent_project.vision.matching import ReceiptSandbox
from agent_project.vision.model import VisionModelError
from agent_project.vision.runner import run_vision_agent

FIXTURES = Path(__file__).parent / "data" / "vision"
GOAL = "Match the receipt in the photo to a transaction."
RECEIPT = {
    "merchant": "SKLEP TESTOWY",
    "purchase_date": "2026-11-12",
    "total_minor": 1234,
    "currency": "PLN",
}


class RecordingClient(MockClient):
    def __init__(self, responses):
        super().__init__(responses)
        self.requests = []

    def complete(self, messages, tools=None):
        self.requests.append((deepcopy(messages), deepcopy(tools)))
        return super().complete(messages, tools)


def _call(step, name="match_receipt", arguments=None):
    if arguments is None:
        arguments = RECEIPT if name == "match_receipt" else {}
    return {"id": f"call_{step}", "name": name, "arguments": json.dumps(arguments)}


def _reply(*calls, **fields):
    return {"tool_calls": list(calls), **fields}


def _run(client):
    return run_vision_agent(
        GOAL,
        FIXTURES / "receipt_a.jpg",
        data_path=FIXTURES / "transactions.json",
        client=client,
    )


def test_sends_image_state_and_correlated_observation() -> None:
    client = RecordingClient(
        [
            _reply(_call(1), usage={"prompt_tokens": 80, "private": "payload"}),
            _reply(_call(2, "finish"), text="The wrong transaction is tx_other"),
        ]
    )
    result = _run(client)

    assert result.status == "matched"
    assert result.match["transaction_id"] == "tx_vision_a"
    assert result.steps == result.inference_calls == 2
    assert [item.action for item in result.observations] == ["match_receipt", "finish"]
    assert result.observations[0].usage == {"prompt_tokens": 80}
    initial, tools = client.requests[0]
    assert tools == VISION_TOOL_DEFINITIONS
    assert len(initial) == 2
    text, image = initial[1]["content"]
    assert GOAL in text["text"]
    assert '"mode":"read_only"' in text["text"]
    assert '"last_observation":null' in text["text"]
    assert image["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assert "tx_vision_a" not in repr(initial)

    continued, _ = client.requests[1]
    assert continued[:2] == initial
    assistant, observation = continued[-2:]
    assert assistant["tool_calls"][0]["id"] == observation["tool_call_id"] == "call_1"
    assert json.loads(observation["content"]) == result.match


@pytest.mark.parametrize(
    ("amount", "observation", "outcome"),
    [
        (4420, "ambiguous", "needs_clarification"),
        (9125, "no_match", "no_match"),
    ],
)
def test_finish_uses_match_observation(amount, observation, outcome) -> None:
    client = RecordingClient(
        [
            _reply(_call(1, arguments=RECEIPT | {"total_minor": amount})),
            _reply(_call(2, "finish")),
        ]
    )
    result = _run(client)
    assert result.status == outcome
    assert result.match["status"] == observation
    assert "transaction_id" not in result.match
    assert result.steps == 2


def test_asks_for_missing_fields() -> None:
    result = _run(
        MockClient(
            [_reply(_call(1, "request_clarification", {"fields": ["total_minor"]}))]
        )
    )
    assert result.status == "needs_clarification"
    assert result.missing_fields == ("total_minor",)
    assert result.match is None


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (_reply(_call(1), _call(2, "finish")), "multiple_actions"),
        (
            _reply(_call(1), _call(2, "delete_flagged_transaction")),
            "multiple_actions",
        ),
        (
            _reply(_call(1, "delete_flagged_transaction", {"confirmed": True})),
            "unknown_action",
        ),
        (_reply(_call(1, "private action text")), "unknown_action"),
        (
            _reply(_call(1, arguments=RECEIPT | {"total_minor": "1234"})),
            "invalid_arguments",
        ),
        (_reply(_call(1, "finish")), "missing_match_observation"),
    ],
)
def test_rejects_entire_proposal_without_matching(
    response, reason, monkeypatch
) -> None:
    def unexpected_match(*_):
        pytest.fail("A rejected proposal reached the sandbox")

    monkeypatch.setattr(ReceiptSandbox, "match_receipt", unexpected_match)
    client = RecordingClient([response])
    result = _run(client)

    assert result.status == "action_denied"
    assert result.reason == reason
    assert result.match is None
    assert result.steps == result.inference_calls == len(client.requests) == 1
    assert "private action text" not in repr(result)


@pytest.mark.parametrize(
    "response",
    [
        _reply(text="I have already matched the receipt"),
        _reply({"name": "match_receipt", "arguments": "{}"}),
        _reply(_call(1) | {"id": " "}),
        _reply(_call(1), finish_reason="length"),
        {"tool_calls": "not a list"},
    ],
)
def test_returns_protocol_error_for_uncorrelatable_response(response) -> None:
    result = _run(MockClient([response]))
    assert result.status == "model_protocol_error"
    assert result.steps == result.inference_calls == 1
    assert result.match is None


def test_duplicate_call_identifier_is_rejected() -> None:
    result = _run(MockClient([_reply(_call(1)), _reply(_call(1, "finish"))]))
    assert result.status == "model_protocol_error"
    assert result.match is None


@pytest.mark.parametrize("recover", [False, True])
def test_failed_matching_invalidates_previous_match(monkeypatch, recover) -> None:
    match_receipt = ReceiptSandbox.match_receipt
    attempts = 0

    def fail_second_match(self, receipt):
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            raise OSError("private filesystem detail")
        return match_receipt(self, receipt)

    monkeypatch.setattr(ReceiptSandbox, "match_receipt", fail_second_match)
    replies = [_reply(_call(1)), _reply(_call(2))]
    if recover:
        replies.append(_reply(_call(3, arguments=RECEIPT | {"total_minor": 5678})))
    replies.append(_reply(_call(len(replies) + 1, "finish")))
    client = RecordingClient(replies)

    result = _run(client)
    messages, _ = client.requests[2]
    assert json.loads(messages[-1]["content"]) == {"status": "tool_error"}
    assert "private filesystem detail" not in repr(client.requests)
    assert result.observations[1].status == "tool_error"
    if recover:
        assert result.status == "matched"
        assert result.match["transaction_id"] == "tx_vision_b"
    else:
        assert result.status == "action_denied"
        assert result.reason == "missing_match_observation"
        assert result.match is None


def test_repeated_read_error_stops_with_tool_error(monkeypatch) -> None:
    def fail_read(self, receipt):
        raise OSError("private read failure")

    monkeypatch.setattr(ReceiptSandbox, "match_receipt", fail_read)
    client = RecordingClient([_reply(_call(step)) for step in range(1, 13)])
    result = _run(client)

    assert result.status == "tool_error"
    assert result.reason == "repeated_tool_error"
    assert result.inference_calls == len(client.requests) == 2
    assert [item.status for item in result.observations] == ["tool_error", "tool_error"]
    assert json.loads(client.requests[1][0][-1]["content"]) == {"status": "tool_error"}
    assert result.match is None
    assert "private read failure" not in repr(result)


def test_step_limit_keeps_observations_without_a_thirteenth_call() -> None:
    client = RecordingClient(
        [_reply(_call(i)) for i in range(1, 13)] + [_reply(_call(13, "finish"))]
    )
    result = _run(client)

    assert result.status == "step_limit_reached"
    assert result.steps == result.inference_calls == len(client.requests) == 12
    assert len(client.responses) == 1
    assert all(item.status == "matched" for item in result.observations)
    assert result.match is None


def test_timeout_counts_as_an_attempt() -> None:
    class TimedOutClient:
        def complete(self, messages, tools=None):
            raise VisionModelError("model_timeout", "private detail")

    result = _run(TimedOutClient())
    assert result.status == "model_timeout"
    assert result.inference_calls == 1
    assert result.observations[0].status == "model_timeout"
    assert "private detail" not in repr(result)


def test_invalid_inputs_do_not_initialize_model(tmp_path, monkeypatch) -> None:
    def unexpected_client():
        pytest.fail("The model client was initialized with invalid input")

    monkeypatch.setattr(runner, "VisionModelClient", unexpected_client)
    missing_image = tmp_path / "receipt.jpg"
    empty = run_vision_agent("   ", missing_image)
    invalid = run_vision_agent(GOAL, missing_image)
    assert empty.status == "invalid_goal"
    assert invalid.status == "invalid_image"
    assert empty.inference_calls == invalid.inference_calls == 0
    assert str(missing_image) not in repr(invalid)


def test_unavailable_data_prevents_model_request(tmp_path) -> None:
    client = RecordingClient([])
    result = run_vision_agent(
        GOAL,
        FIXTURES / "receipt_a.jpg",
        data_path=tmp_path / "transactions.json",
        client=client,
    )
    assert result.status == "tool_error"
    assert not client.requests
