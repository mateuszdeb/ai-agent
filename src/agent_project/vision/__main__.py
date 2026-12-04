"""Run local receipt analysis from the terminal."""

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from agent_project.tools import DEFAULT_DATA_PATH
from agent_project.vision.runner import RunStatus, run_vision_agent
from agent_project.vision.trace import write_run_trace

_MESSAGES: dict[RunStatus, str] = {
    "matched": "The receipt matched one transaction.",
    "no_match": "No transaction matches the receipt.",
    "needs_clarification": "More information is needed to match the receipt.",
    "invalid_goal": "Enter a non-empty analysis goal.",
    "invalid_image": "Provide a readable JPEG file up to 5 MiB and 12 megapixels.",
    "model_configuration_error": "Check MODEL_NAME and the loopback LLM_BASE_URL.",
    "model_unavailable": "The local model is unavailable or rejected the request.",
    "model_timeout": "The local model request timed out.",
    "model_protocol_error": "The local model returned an unusable response.",
    "action_denied": "The proposed action was blocked.",
    "tool_error": "The isolated transaction data could not be processed.",
    "step_limit_reached": "The run stopped at the 12-step limit.",
}
_COMPLETED = {"matched", "no_match", "needs_clarification"}
_INVALID_INPUT = {"invalid_goal", "invalid_image", "model_configuration_error"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agent_project.vision",
        description="Match a receipt to an isolated transaction dataset locally.",
    )
    parser.add_argument("goal", help="Analysis goal")
    parser.add_argument("--image", type=Path, required=True, help="Local JPEG receipt")
    parser.add_argument(
        "--data-path",
        type=Path,
        default=DEFAULT_DATA_PATH,
        help="Transaction JSON file",
    )
    args = parser.parse_args(argv)

    started_at = datetime.now(UTC)
    result = run_vision_agent(args.goal, args.image, data_path=args.data_path)
    trace_path = None
    try:
        trace_path = write_run_trace(result, Path("traces"), started_at=started_at)
    except OSError:
        print("The Vision trace could not be saved.", file=sys.stderr)

    payload = {
        "run_id": result.run_id,
        "status": result.status,
        "message": _MESSAGES[result.status],
        "steps": result.steps,
        "inference_calls": result.inference_calls,
        "trace_path": str(trace_path) if trace_path is not None else None,
    }
    if result.match is not None:
        payload["match"] = result.match
        if result.reason == "ambiguous":
            payload["message"] = (
                "Multiple transactions match. Provide more information."
            )
    if result.missing_fields:
        payload["missing_fields"] = result.missing_fields
    print(json.dumps(payload, indent=2))

    if trace_path is None:
        return 1
    if result.status in _COMPLETED:
        return 0
    return 2 if result.status in _INVALID_INPUT else 1


if __name__ == "__main__":
    raise SystemExit(main())
