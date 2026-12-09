"""Exercise the plugin CLI against EvoScientist's documented JSONL contract."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "evoscientist-research"
SCRIPT = PLUGIN / "skills" / "evoscientist-research" / "scripts" / "run_research.py"
spec = importlib.util.spec_from_file_location("evoscientist_research_adapter", SCRIPT)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)


def read(*events, graded=False):
    return adapter.read_result((json.dumps(event) for event in events), graded=graded)


@pytest.mark.parametrize("kind", ["ask_user", "interrupt"])
def test_pending_decision_survives_final_done(kind):
    data = {"type": kind, "questions": [{"question": "Which dataset?"}],
            "action_requests": [{"name": "execute", "args": {"command": "example"}}]}
    result = read(data, {"type": "done", "response": ""})
    assert result["status"] == "needs_input"
    expected = {"questions": data["questions"]} if kind == "ask_user" else {"actions": ["execute"]}
    assert result["pending"] == [{"type": kind, **expected}]


@pytest.mark.parametrize("events", [
    [], [{"type": "text", "content": "an unfinished result"}],
    [{"type": "error", "message": "provider failed"}, {"type": "done", "response": ""}],
])
def test_incomplete_or_failed_stream(events):
    assert read(*events)["status"] == "failed"


@pytest.mark.parametrize("line", ["broken json", "[]", "{}", '{"type":"done"}'])
def test_malformed_protocol(line):
    with pytest.raises(ValueError):
        adapter.read_result([line], graded=False)


@pytest.mark.parametrize("verdict", [None, "needs_revision", "max_iterations_reached", "grader_error"])
def test_graded_task_requires_satisfied_verdict(verdict):
    events = [{"type": "rubric_evaluation", "result": verdict}] if verdict else []
    result = read(*events, {"type": "done", "response": "Work so far"}, graded=True)
    assert (result["status"], result["rubric"]) == ("not_verified", verdict)


def run_cli(tmp_path, events, *, child_exit=0, graded=False):
    if os.name == "nt":
        pytest.skip("fixture executable uses a POSIX shebang")
    workspace = tmp_path / "project with spaces"
    workspace.mkdir()
    brief = workspace / "brief.md"
    brief.write_text("Compare these baselines.")
    command = [sys.executable, str(SCRIPT), "--workspace", str(workspace), "--brief", str(brief)]
    expected_argv = [
        "--workdir", str(workspace.resolve()), "--prompt-file", str(brief.resolve()),
        "--output-format", "stream-json", "--no-auto-mode",
    ]
    if graded:
        criteria = workspace / "criteria.md"
        criteria.write_text("Both baselines cite a source.")
        command.extend(["--criteria", str(criteria)])
        expected_argv.extend(["--rubric", "@" + str(criteria.resolve())])

    executable = tmp_path / "EvoSci"
    stream = "\n".join(json.dumps(event) for event in events)
    executable.write_text(
        "#!/usr/bin/env python3\nimport sys, json\nfrom pathlib import Path\n"
        "Path('args.json').write_text(json.dumps(sys.argv[1:]))\n"
        + f"print({stream!r})\nsys.exit({child_exit})\n"
    )
    executable.chmod(0o755)
    proc = subprocess.run(
        command, env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"]},
        capture_output=True, text=True,
    )
    assert json.loads((workspace / "args.json").read_text()) == expected_argv
    return proc


@pytest.mark.parametrize(("child_exit", "event", "expected_exit", "expected_status"), [
    (0, {"type": "rubric_evaluation", "result": "satisfied"}, 0, "finished"),
    (7, {"type": "rubric_evaluation", "result": "satisfied"}, 1, "failed"),
    (3, {"type": "rubric_evaluation", "result": "max_iterations_reached"}, 3, "not_verified"),
    (3, {"type": "interrupt", "action_requests": [{"name": "execute"}]}, 2, "needs_input"),
])
def test_launches_cli_with_project_and_returns_observed_result(
    tmp_path, child_exit, event, expected_exit, expected_status
):
    events = [
        {"type": "subagent_start", "name": "research-agent"},
        {"type": "subagent_start", "name": "research-agent"},
        {"type": "future_event", "value": 1},
        {"type": "thinking", "content": "internal-stream-marker"},
        event,
        {"type": "done", "response": "See report.md"},
    ]
    proc = run_cli(tmp_path, events, child_exit=child_exit, graded=True)
    result = json.loads(proc.stdout)
    assert result["agents_started"] == ["research-agent"]
    if expected_status != "needs_input":
        assert result["response"] == "See report.md"
    assert "internal-stream-marker" not in proc.stdout
    assert (proc.returncode, result["status"]) == (expected_exit, expected_status)
    if child_exit:
        assert result["exit_code"] == child_exit


@pytest.mark.parametrize(("event", "pending"), [
    ({"type": "interrupt", "action_requests": [{"name": "execute"}]},
     {"type": "interrupt", "actions": ["execute"]}),
    ({"type": "ask_user", "questions": [{"question": "Which dataset?"}]},
     {"type": "ask_user", "questions": [{"question": "Which dataset?"}]}),
], ids=["tool-approval", "user-question"])
def test_ungraded_cli_pause_returns_pending_input(tmp_path, event, pending):
    proc = run_cli(tmp_path, [event, {"type": "done", "response": ""}])
    result = json.loads(proc.stdout)
    assert proc.returncode == 2
    assert result["status"] == "needs_input"
    assert result["pending"] == [pending]
    assert result["rubric"] is None


def test_ungraded_cli_child_failure_after_interrupt_is_reported(tmp_path):
    proc = run_cli(tmp_path, [{"type": "interrupt", "action_requests": [{"name": "execute"}]}],
                   child_exit=1)
    result = json.loads(proc.stdout)
    assert proc.returncode == 1
    assert result["status"] == "failed"
    assert result["exit_code"] == 1
