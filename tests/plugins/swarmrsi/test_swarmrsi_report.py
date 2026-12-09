import asyncio
import importlib.util
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")


@pytest.fixture
def tool():
    plugin = Path(__file__).resolve().parents[3] / "plugins/swarmrsi"
    spec = importlib.util.spec_from_file_location("swarmrsi_report_tool", plugin / "tools/swarmrsi_report_tool.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SwarmRSIReportTool()


@pytest.mark.parametrize("inputs", [{}, {"run_dirs": "a"}, {"run_dirs": []}, {"run_dirs": [" "]}])
def test_rejects_invalid_inputs(tool, inputs):
    assert not asyncio.run(tool.invoke(inputs))["success"]


def test_missing_or_repeated_directory_is_not_a_trial(tool, tmp_path):
    missing = tmp_path / "missing"
    for paths in ([str(missing)], [str(tmp_path), str(tmp_path / ".")]):
        assert not asyncio.run(tool.invoke({"run_dirs": paths}))["success"]
    assert not missing.exists()


def test_missing_dependency_has_install_hint(tool, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "swarmrsi.run_report", None)
    result = asyncio.run(tool.invoke({"run_dirs": [str(tmp_path)]}))
    assert not result["success"]
    assert "Install SwarmRSI" in result["error"]


def test_verified_and_unfinished_runs_share_denominator(tool, tmp_path):
    contracts = pytest.importorskip("swarmrsi.contracts")
    delivered, unfinished = tmp_path / "seed-0", tmp_path / "seed-1"
    delivered.mkdir()
    unfinished.mkdir()
    delivery = {"result": {"status": "completed", "task_id": "demo", "score": 0.7}, "refs": []}
    delivery["delivery_sha256"] = contracts.canonical_sha256(delivery)
    (delivered / "result.json").write_text(json.dumps(delivery))
    (unfinished / "inputs.json").write_text(json.dumps({"config": {"task": "demo", "seed": 1}}))

    result = asyncio.run(tool.invoke({"run_dirs": [str(delivered), str(unfinished)]}))
    assert result["success"]
    report = result["report"]
    assert (report["denominator"], report["completed"], report["new_program_wins"]) == (2, 1, 0)
    complete, pending = report["rows"]
    assert complete["evidence"] == "sealed_delivery" and complete["score"] == 0.7
    assert complete["new_program_beats_reference"] is None
    assert pending["status"] == "unfinished" and "score" not in pending


def test_invalid_delivery_cannot_produce_a_verified_report(tool, tmp_path):
    pytest.importorskip("swarmrsi.run_report")
    (tmp_path / "result.json").write_text('{"delivery_sha256": "invalid"}')
    result = asyncio.run(tool.invoke({"run_dirs": [str(tmp_path)]}))
    assert not result["success"]
    assert "delivery_sha256" in result["error"]
