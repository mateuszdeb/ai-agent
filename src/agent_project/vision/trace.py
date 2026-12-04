"""Persist the public metadata of a receipt analysis as JSON Lines."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_project.tracing import append_trace_record, make_trace_record
from agent_project.vision.runner import VisionRunResult


def write_run_trace(
    result: VisionRunResult, trace_dir: Path, *, started_at: datetime
) -> Path:
    """Publish a complete trace using only explicitly selected fields."""
    path = trace_dir / f"vision_{result.run_id}.jsonl"
    trace_dir.mkdir(parents=True, exist_ok=True)
    started = make_trace_record(
        "vision_run_started", {"run_id": result.run_id, "mode": "read_only"}
    )
    started["timestamp"] = started_at.isoformat()
    with TemporaryDirectory(dir=trace_dir, prefix=".vision_") as temporary:
        pending = Path(temporary) / path.name
        append_trace_record(pending, started)
        for step in result.observations:
            decision = "not_evaluated"
            if step.status == "action_denied":
                decision = "rejected"
            elif step.action is not None:
                decision = "allowed"
            payload = {
                "run_id": result.run_id,
                "step": step.step,
                "action": step.action,
                "decision": decision,
                "status": step.status,
                "latency_ms": step.latency_ms,
                "candidate_count": step.candidate_count,
                "usage": step.usage,
                "reason": step.reason,
            }
            append_trace_record(pending, make_trace_record("vision_step", payload))
        append_trace_record(
            pending,
            make_trace_record(
                "vision_run_finished",
                {
                    "run_id": result.run_id,
                    "status": result.status,
                    "steps": result.steps,
                    "inference_calls": result.inference_calls,
                    "latency_ms": result.latency_ms,
                    "ledger_writes": 0,
                },
            ),
        )
        pending.replace(path)
    return path
