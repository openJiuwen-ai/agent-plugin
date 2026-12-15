"""Run EvoScientist in a project and return a compact JSON research result."""

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Iterable


def read_result(lines: Iterable[str], graded: bool) -> dict:
    agents = []
    pending = []
    verdict = None
    response = None
    error = None
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except ValueError as exc:
            raise ValueError(f"Invalid JSON from EvoSci on line {number}") from exc
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise ValueError(f"Invalid EvoSci event on line {number}")
        kind = event["type"]
        if kind == "subagent_start":
            name = event.get("name")
            if isinstance(name, str) and name not in agents:
                agents.append(name)
        elif kind == "ask_user":
            pending.append({"type": kind, "questions": event.get("questions", [])})
        elif kind == "interrupt":
            actions = event.get("action_requests") or []
            names = [action.get("name") for action in actions if isinstance(action, dict)]
            pending.append({"type": kind, "actions": names})
        elif kind == "rubric_evaluation":
            verdict = event.get("result")
        elif kind == "error":
            error = event.get("message") or "EvoSci reported an error"
        elif kind == "done":
            response = event.get("response")
            if not isinstance(response, str):
                raise ValueError("EvoSci done event has no final response")

    result = {"agents_started": agents, "rubric": verdict}
    if error is not None:
        return {**result, "status": "failed", "error": error}
    if pending:
        return {**result, "status": "needs_input", "pending": pending}
    if response is None:
        return {**result, "status": "failed", "error": "Stream ended without a done event"}
    status = "not_verified" if graded and verdict != "satisfied" else "finished"
    return {**result, "status": status, "response": response}


def run(workspace: Path, brief: Path, criteria: Path | None) -> dict:
    if not workspace.is_dir():
        raise ValueError(f"Project directory not found: {workspace}")
    for path in (brief, criteria):
        if path is not None and not path.is_file():
            raise ValueError(f"Input file not found: {path}")
    command = [
        "EvoSci", "--workdir", str(workspace.resolve()),
        "--prompt-file", str(brief.resolve()),
        "--output-format", "stream-json", "--no-auto-mode",
    ]
    if criteria is not None:
        command.extend(["--rubric", "@" + str(criteria.resolve())])

    with subprocess.Popen(
        command, cwd=workspace, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        text=True, encoding="utf-8",
    ) as process:
        try:
            result = read_result(process.stdout, graded=criteria is not None)
        except BaseException:
            process.kill()
            raise
        code = process.wait()
    if code:
        result["exit_code"] = code
        # Upstream also uses exit 3 when a graded run pauses before the verdict.
        if not (criteria and code == 3 and result["status"] in {"needs_input", "not_verified"}):
            result["status"] = "failed"
            result.setdefault("error", f"EvoSci exited with status {code}. See stderr for details.")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--brief", type=Path, required=True)
    parser.add_argument("--criteria", type=Path)
    args = parser.parse_args()
    try:
        result = run(args.workspace, args.brief, args.criteria)
    except (OSError, ValueError) as exc:
        result = {"status": "failed", "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return {"finished": 0, "failed": 1, "needs_input": 2, "not_verified": 3}[result["status"]]


if __name__ == "__main__":
    sys.exit(main())
