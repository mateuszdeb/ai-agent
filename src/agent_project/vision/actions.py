"""Typed actions for the read-only receipt planner."""

import json
from datetime import date
from typing import Any, Literal

from pydantic import ConfigDict, Field, field_validator

from agent_project.models import ToolArgsModel

ReceiptField = Literal["merchant", "purchase_date", "total_minor", "currency"]


class VisionArgs(ToolArgsModel):
    model_config = ConfigDict(strict=True)


class MatchReceiptArgs(VisionArgs):
    merchant: str = Field(
        min_length=1, max_length=120, description="Merchant name on the receipt."
    )
    purchase_date: str = Field(
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Purchase date on the receipt in YYYY-MM-DD format.",
    )
    total_minor: int = Field(
        gt=0, description="Final receipt total in grosze (1 PLN = 100 grosze)."
    )
    currency: Literal["PLN"]

    @field_validator("merchant", mode="before")
    @classmethod
    def trim_merchant(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("purchase_date")
    @classmethod
    def validate_calendar_date(cls, value: str) -> str:
        return date.fromisoformat(value).isoformat()


class RequestClarificationArgs(VisionArgs):
    fields: list[ReceiptField] = Field(
        min_length=1, max_length=4, description="Required receipt fields to clarify."
    )


class FinishArgs(VisionArgs):
    pass


type ActionArgs = MatchReceiptArgs | RequestClarificationArgs | FinishArgs

_ACTIONS = {
    "match_receipt": (MatchReceiptArgs, "Find a transaction matching the receipt."),
    "request_clarification": (
        RequestClarificationArgs,
        "Ask for the required receipt fields that cannot be determined.",
    ),
    "finish": (FinishArgs, "Finish using the latest matching observation."),
}

VISION_TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": model.model_json_schema(),
        },
    }
    for name, (model, description) in _ACTIONS.items()
]


class UnknownActionError(ValueError):
    """Action outside the Vision allowlist."""


class InvalidActionArgumentsError(ValueError):
    """Arguments could not be decoded or did not match the action schema."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field.")
        result[key] = value
    return result


def validate_action(name: str, arguments: object) -> ActionArgs:
    """Validate arguments against the same model that advertises the action."""
    if name not in _ACTIONS:
        raise UnknownActionError("Action is not allowed in receipt analysis.")
    model, _ = _ACTIONS[name]
    try:
        if isinstance(arguments, str):
            arguments = json.loads(arguments, object_pairs_hook=_unique_object)
        if not isinstance(arguments, dict):
            raise ValueError("Expected a JSON object.")
        return model.model_validate(arguments)
    except (ValueError, RecursionError):
        raise InvalidActionArgumentsError("Invalid receipt action arguments.") from None
