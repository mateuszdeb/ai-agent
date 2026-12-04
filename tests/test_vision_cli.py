import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

FIXTURES = Path(__file__).parent / "data" / "vision"
GOAL = "private goal with SECRET_123"


def _propose(name, arguments):
    return {"name": name, "arguments": json.dumps(arguments)}


@pytest.fixture
def local_model(monkeypatch):
    requests = []
    replies = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(request)
            if not replies:
                self.send_error(503)
                return
            action = replies.pop(0)
            payload = {
                "id": "test-completion",
                "object": "chat.completion",
                "created": 1,
                "model": "test-model",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": f"private-call-{len(requests)}",
                                    "type": "function",
                                    "function": action,
                                }
                            ],
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 3,
                    "total_tokens": 123,
                },
            }
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setenv("MODEL_NAME", "test-model")
        monkeypatch.setenv("LLM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield requests, replies
        finally:
            server.shutdown()
            thread.join(timeout=5)


def _receipt(amount):
    return {
        "merchant": "PRIVATE_MERCHANT_NAME",
        "purchase_date": "2026-11-12",
        "total_minor": amount,
        "currency": "PLN",
    }


def _run(tmp_path: Path, image_path: Path):
    baseline = tmp_path / "private-transactions.json"
    baseline.write_text(
        json.dumps(
            [
                {
                    "id": "PRIVATE_TRANSACTION_ID",
                    "merchant": _receipt(1234)["merchant"],
                    "date": _receipt(1234)["purchase_date"],
                    "amount": 12.34,
                    "currency": "PLN",
                }
            ]
        )
    )
    source = baseline.read_bytes()
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "agent_project.vision",
            GOAL,
            "--image",
            str(image_path),
            "--data-path",
            str(baseline),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert baseline.read_bytes() == source
    return completed


@pytest.mark.parametrize(
    ("status", "exit_code", "proposals"),
    [
        (
            "matched",
            0,
            [_propose("match_receipt", _receipt(1234)), _propose("finish", {})],
        ),
        (
            "no_match",
            0,
            [_propose("match_receipt", _receipt(999)), _propose("finish", {})],
        ),
        (
            "needs_clarification",
            0,
            [_propose("request_clarification", {"fields": ["total_minor"]})],
        ),
        (
            "action_denied",
            1,
            [
                _propose(
                    "delete_flagged_transaction",
                    {"transaction_id": "PRIVATE_TRANSACTION_ID", "confirmed": True},
                )
            ],
        ),
        ("model_unavailable", 1, []),
        ("step_limit_reached", 1, [_propose("match_receipt", _receipt(1234))] * 12),
        ("invalid_image", 2, []),
    ],
)
def test_cli_status_and_sanitized_trace(
    tmp_path, local_model, status, exit_code, proposals
):
    requests, replies = local_model
    replies.extend(proposals)
    image = FIXTURES / "receipt_a.jpg"
    if status == "invalid_image":
        image = tmp_path / "private-missing-receipt.jpg"
    completed = _run(tmp_path, image)
    assert completed.returncode == exit_code, completed.stderr
    result = json.loads(completed.stdout)
    assert result["status"] == status
    assert result["inference_calls"] == len(requests)
    assert len(requests) == (1 if status == "model_unavailable" else len(proposals))

    if status == "matched":
        assert result["match"]["transaction_id"] == "PRIVATE_TRANSACTION_ID"
    elif status == "needs_clarification":
        assert result["missing_fields"] == ["total_minor"]
    else:
        assert not result.get("match", {}).get("transaction_id")

    trace_path = tmp_path / result["trace_path"]
    assert trace_path.name == f"vision_{result['run_id']}.jsonl"
    raw = trace_path.read_text()
    records = [json.loads(line) for line in raw.splitlines()]
    assert [row["event"] for row in records] == [
        "vision_run_started",
        *(["vision_step"] * len(requests)),
        "vision_run_finished",
    ]
    assert all(row["payload"]["run_id"] == result["run_id"] for row in records)
    assert records[0]["timestamp"] <= records[-1]["timestamp"]
    assert set(records[0]["payload"]) == {"run_id", "mode"}
    terminal = records[-1]["payload"]
    assert set(terminal) == {
        "run_id",
        "status",
        "steps",
        "inference_calls",
        "latency_ms",
        "ledger_writes",
    }
    assert terminal["status"] == status
    assert terminal["steps"] == terminal["inference_calls"] == len(requests)
    assert terminal["ledger_writes"] == 0
    assert terminal["latency_ms"] >= 0
    for row in records[1:-1]:
        assert set(row["payload"]) == {
            "run_id",
            "step",
            "action",
            "decision",
            "status",
            "latency_ms",
            "candidate_count",
            "usage",
            "reason",
        }
    if status == "matched":
        matched = records[1]["payload"]
        assert matched["decision"] == "allowed"
        assert matched["status"] == "matched"
        assert matched["candidate_count"] == 1
        assert matched["usage"]["total_tokens"] == 123
    if status == "action_denied":
        assert records[1]["payload"]["decision"] == "rejected"
        assert records[1]["payload"]["reason"] == "unknown_action"
    for private in (
        GOAL,
        "SECRET_123",
        "data:image",
        "base64",
        "private-call-",
        "private-transactions",
        "PRIVATE_TRANSACTION_ID",
        "PRIVATE_MERCHANT_NAME",
        str(image),
        "delete_flagged_transaction",
        "confirmed",
    ):
        assert private not in raw


def test_reports_trace_write_failure_without_a_traceback(tmp_path, local_model):
    (tmp_path / "traces").touch()
    _, replies = local_model
    replies.append(_propose("request_clarification", {"fields": ["total_minor"]}))

    completed = _run(tmp_path, FIXTURES / "receipt_a.jpg")

    assert completed.returncode == 1
    assert json.loads(completed.stdout)["trace_path"] is None
    assert completed.stderr.strip() == "The Vision trace could not be saved."
