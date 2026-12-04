import json
from pathlib import Path

import pytest

from agent_project.vision.actions import (
    VISION_TOOL_DEFINITIONS,
    FinishArgs,
    InvalidActionArgumentsError,
    MatchReceiptArgs,
    RequestClarificationArgs,
    UnknownActionError,
    validate_action,
)
from agent_project.vision.matching import receipt_sandbox

FIXTURE_PATH = Path(__file__).parent / "data" / "vision" / "transactions.json"
RECEIPT = {
    "merchant": "SKLEP TESTOWY",
    "purchase_date": "2026-11-12",
    "total_minor": 1234,
    "currency": "PLN",
}


def test_action_schemas_come_from_the_validation_models() -> None:
    schemas = {
        tool["function"]["name"]: tool["function"]["parameters"]
        for tool in VISION_TOOL_DEFINITIONS
    }
    assert schemas == {
        "match_receipt": MatchReceiptArgs.model_json_schema(),
        "request_clarification": RequestClarificationArgs.model_json_schema(),
        "finish": FinishArgs.model_json_schema(),
    }
    assert all(not schema["additionalProperties"] for schema in schemas.values())
    assert validate_action("match_receipt", json.dumps(RECEIPT)) == MatchReceiptArgs(
        **RECEIPT
    )
    assert validate_action(
        "request_clarification", {"fields": ["total_minor"]}
    ) == RequestClarificationArgs(fields=["total_minor"])
    assert validate_action("finish", "{}") == FinishArgs()


@pytest.mark.parametrize(
    "override",
    [
        {"merchant": "   "},
        {"merchant": "a" * 121},
        {"merchant": 42},
        {"purchase_date": "2026-11-31"},
        {"purchase_date": "2026-1-12"},
        {"total_minor": "1234"},
        {"total_minor": 1234.0},
        {"total_minor": True},
        {"total_minor": 0},
        {"total_minor": -1},
        {"currency": "EUR"},
        {"transaction_id": "private record"},
    ],
)
def test_rejects_invalid_match_arguments(override: dict) -> None:
    with pytest.raises(InvalidActionArgumentsError, match="Invalid receipt action"):
        validate_action("match_receipt", RECEIPT | override)


@pytest.mark.parametrize(
    ("action", "arguments"),
    [
        ("match_receipt", {"merchant": "SKLEP TESTOWY"}),
        ("match_receipt", "[]"),
        (
            "match_receipt",
            json.dumps(RECEIPT).replace(
                '"total_minor": 1234', '"total_minor": 12, "total_minor": 1234'
            ),
        ),
        ("request_clarification", {"fields": []}),
        ("request_clarification", {"fields": ["transaction_id"]}),
        ("request_clarification", {"fields": ("total_minor",)}),
        ("finish", '{"private":1,"private":2}'),
        ("finish", {"transaction_id": "private record"}),
    ],
)
def test_rejects_malformed_action_payloads(action: str, arguments: object) -> None:
    with pytest.raises(InvalidActionArgumentsError) as error:
        validate_action(action, arguments)
    assert str(error.value) == "Invalid receipt action arguments."


def test_rejects_action_outside_vision_allowlist() -> None:
    with pytest.raises(UnknownActionError):
        validate_action("delete_flagged_transaction", {"confirmed": True})


@pytest.mark.parametrize(
    ("amount", "status", "count", "identifier"),
    [
        (1234, "matched", 1, "tx_vision_a"),
        (5678, "matched", 1, "tx_vision_b"),
        (4420, "ambiguous", 2, None),
        (9125, "no_match", 0, None),
    ],
)
def test_matches_fixture_and_preserves_isolation(
    amount: int, status: str, count: int, identifier: str | None, tmp_path: Path
) -> None:
    source = tmp_path / "transactions.json"
    initial_data = FIXTURE_PATH.read_bytes()
    source.write_bytes(initial_data)
    outside_ledger = tmp_path / "changes.jsonl"
    outside_ledger.write_text("This ledger belongs to another run.", encoding="utf-8")

    with receipt_sandbox(source) as sandbox:
        root = sandbox.data_path.parent
        assert root != tmp_path
        assert sandbox.data_path.read_bytes() == initial_data
        assert sandbox.changes_path.read_bytes() == b""
        receipt = MatchReceiptArgs.model_validate(
            RECEIPT | {"merchant": " ＳＫＬＥＰ\tTestowy  ", "total_minor": amount}
        )
        result = sandbox.match_receipt(receipt)
        assert result["status"] == status
        assert result["candidate_count"] == count
        assert result.get("transaction_id") == identifier
        assert result["receipt"]["total_minor"] == amount
        assert sandbox.changes_path.read_bytes() == b""
        assert sandbox.data_path.read_bytes() == initial_data

    assert not root.exists()
    assert source.read_bytes() == initial_data
    assert outside_ledger.read_text(encoding="utf-8") == (
        "This ledger belongs to another run."
    )


def test_does_not_round_amounts_or_match_other_dates_and_currencies(
    tmp_path: Path,
) -> None:
    record = json.loads(FIXTURE_PATH.read_bytes())[0]
    source = tmp_path / "transactions.json"
    source.write_text(
        json.dumps(
            [
                record | {"id": "fractional-cent", "amount": 12.341},
                record | {"id": "other-date", "date": "2026-11-13"},
                record | {"id": "other-currency", "currency": "EUR"},
                record | {"id": "other-merchant", "merchant": "INNY SKLEP"},
            ]
        ),
        encoding="utf-8",
    )
    with receipt_sandbox(source) as sandbox:
        result = sandbox.match_receipt(MatchReceiptArgs.model_validate(RECEIPT))
    assert result["status"] == "no_match"
    assert result["candidate_count"] == 0
    assert "transaction_id" not in result


def test_sandbox_is_cleaned_up_when_a_run_fails() -> None:
    with pytest.raises(RuntimeError, match="simulated failure"):
        with receipt_sandbox(FIXTURE_PATH) as sandbox:
            root = sandbox.changes_path.parent
            raise RuntimeError("simulated failure")
    assert not root.exists()
