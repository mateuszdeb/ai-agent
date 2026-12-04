"""Deterministic receipt matching on an isolated transaction snapshot."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from typing import Literal, NotRequired, TypedDict
from unicodedata import normalize

from agent_project.tools import DEFAULT_DATA_PATH, load_effective_transactions
from agent_project.vision.actions import MatchReceiptArgs


class MatchObservation(TypedDict):
    status: Literal["matched", "no_match", "ambiguous"]
    candidate_count: int
    receipt: dict[str, str | int]
    transaction_id: NotRequired[str]


def _merchant_key(name: str) -> str:
    return " ".join(normalize("NFKC", name).casefold().split())


def _same_amount(amount: object, total_minor: int) -> bool:
    if type(amount) not in (int, float):
        return False
    value = Decimal(str(amount))
    if not value.is_finite():
        return False
    numerator, denominator = value.as_integer_ratio()
    return numerator * 100 == total_minor * denominator


@dataclass(frozen=True)
class ReceiptSandbox:
    data_path: Path
    changes_path: Path

    def match_receipt(self, receipt: MatchReceiptArgs) -> MatchObservation:
        merchant = _merchant_key(receipt.merchant)
        candidates = [
            row["id"]
            for row in load_effective_transactions(self.data_path, self.changes_path)
            if isinstance(row.get("merchant"), str)
            and _merchant_key(row["merchant"]) == merchant
            and row.get("date") == receipt.purchase_date
            and row.get("currency") == receipt.currency
            and _same_amount(row.get("amount"), receipt.total_minor)
        ]
        result: MatchObservation = {
            "status": "ambiguous" if candidates else "no_match",
            "candidate_count": len(candidates),
            "receipt": receipt.model_dump(),
        }
        if len(candidates) == 1:
            result["status"] = "matched"
            result["transaction_id"] = candidates[0]
        return result


@contextmanager
def receipt_sandbox(data_path: Path = DEFAULT_DATA_PATH) -> Iterator[ReceiptSandbox]:
    """Copy the requested dataset and create a fresh ledger for one run."""
    with TemporaryDirectory(prefix="vision_") as temp:
        root = Path(temp)
        local_data = root / "transactions.json"
        local_changes = root / "changes.jsonl"
        copyfile(data_path, local_data)
        local_changes.touch()
        yield ReceiptSandbox(local_data, local_changes)
