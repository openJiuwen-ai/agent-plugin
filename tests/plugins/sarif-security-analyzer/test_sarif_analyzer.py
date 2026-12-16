# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""sarif-security-analyzer 行为测试。

- 在未安装 openjiuwen 运行时的 CI 节点，使用轻量 stub 完整执行全部解析、去重、过滤与降级逻辑测试；
- 在具备 openjiuwen 运行时的 L2 热加载节点，额外断言其为真实 Tool 子类。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = (
    REPO_ROOT
    / "plugins"
    / "sarif-security-analyzer"
    / "tools"
    / "sarif_analyzer_tool.py"
)


def _load_tool_module(monkeypatch: pytest.MonkeyPatch):
    """加载工具模块；无 openjiuwen 时临时注入最小 Tool/ToolCard stub。"""
    if importlib.util.find_spec("openjiuwen") is None:
        oj = types.ModuleType("openjiuwen")
        core = types.ModuleType("openjiuwen.core")
        foundation = types.ModuleType("openjiuwen.core.foundation")
        tool_mod = types.ModuleType("openjiuwen.core.foundation.tool")

        class _StubToolCard:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

        class _StubTool:
            def __init__(self, card):
                self.card = card

        tool_mod.Tool = _StubTool
        tool_mod.ToolCard = _StubToolCard
        monkeypatch.setitem(sys.modules, "openjiuwen", oj)
        monkeypatch.setitem(sys.modules, "openjiuwen.core", core)
        monkeypatch.setitem(sys.modules, "openjiuwen.core.foundation", foundation)
        monkeypatch.setitem(sys.modules, "openjiuwen.core.foundation.tool", tool_mod)

    spec = importlib.util.spec_from_file_location("sarif_analyzer_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _sample_sarif() -> dict:
    return {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "CodeQL",
                        "rules": [
                            {
                                "id": "py/command-injection",
                                "properties": {
                                    "security-severity": "9.8",
                                    "tags": ["security", "external/cwe/cwe-078"],
                                },
                            },
                            {
                                "id": "py/path-injection",
                                "defaultConfiguration": {"level": "error"},
                                "properties": {"tags": ["CWE-22"]},
                            },
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": "py/command-injection",
                        "level": "error",
                        "message": {"text": "Unsanitized shell command"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "src/runner.py"},
                                    "region": {"startLine": 42},
                                }
                            }
                        ],
                    },
                    {
                        "ruleId": "py/command-injection",
                        "level": "error",
                        "message": {"text": "Duplicate entry"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "src/runner.py"},
                                    "region": {"startLine": 42},
                                }
                            }
                        ],
                    },
                    {
                        "ruleId": "py/path-injection",
                        "message": {"text": "Path traversal in download"},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": "src/files.py"},
                                    "region": {"startLine": 19},
                                }
                            }
                        ],
                    },
                ],
            }
        ],
    }


def _sample_semgrep() -> dict:
    return {
        "results": [
            {
                "check_id": "python.lang.security.audit.sqli",
                "path": "app/db.py",
                "start": {"line": 88},
                "extra": {
                    "severity": "ERROR",
                    "message": "Possible SQL injection",
                    "metadata": {"cwe": ["CWE-89: SQL Injection"]},
                },
            },
            {
                "check_id": "python.lang.best-practice.debug",
                "path": "app/config.py",
                "start": {"line": 12},
                "extra": {
                    "severity": "WARNING",
                    "message": "Debug mode enabled",
                    "metadata": {"impact": "LOW"},
                },
            },
        ]
    }


def test_parse_sarif_dedup_and_cwe(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.SarifAnalyzerTool()
    res = asyncio.run(tool.invoke({"content": json.dumps(_sample_sarif())}))

    assert res["success"] is True
    assert res["summary"]["report_format"] == "sarif"
    assert res["summary"]["raw_count"] == 3
    assert res["summary"]["dedup_count"] == 2
    assert res["summary"]["severity_counts"]["critical"] == 1
    assert res["summary"]["severity_counts"]["high"] == 1
    assert res["findings"][0]["rule_id"] == "py/command-injection"
    assert "CWE-078" in res["findings"][0]["cwe"]
    assert "src/runner.py:42" in res["markdown_report"]


def test_parse_semgrep_with_min_severity_filter(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.SarifAnalyzerTool()
    res = asyncio.run(
        tool.invoke({"content": json.dumps(_sample_semgrep()), "min_severity": "high"})
    )

    assert res["success"] is True
    assert res["summary"]["report_format"] == "semgrep"
    assert res["summary"]["dedup_count"] == 2
    assert res["summary"]["filtered_count"] == 1
    assert res["findings"][0]["cwe"] == ["CWE-89"]


def test_read_report_from_file(monkeypatch, tmp_path: Path):
    mod = _load_tool_module(monkeypatch)
    report_file = tmp_path / "scan.sarif"
    report_file.write_text(json.dumps(_sample_sarif()), encoding="utf-8")

    tool = mod.SarifAnalyzerTool()
    res = asyncio.run(tool.invoke({"report_path": str(report_file)}))
    assert res["success"] is True
    assert res["summary"]["dedup_count"] == 2


def test_missing_input_degrades(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.SarifAnalyzerTool()
    res = asyncio.run(tool.invoke({}))
    assert res["success"] is False
    assert "content" in res["error"]


def test_invalid_json_and_unknown_schema_degrade(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.SarifAnalyzerTool()

    bad_json = asyncio.run(tool.invoke({"content": "{not-json"}))
    assert bad_json["success"] is False

    unknown = asyncio.run(tool.invoke({"content": json.dumps({"hello": "world"})}))
    assert unknown["success"] is False


def test_nonexistent_file_degrades(monkeypatch, tmp_path: Path):
    mod = _load_tool_module(monkeypatch)
    tool = mod.SarifAnalyzerTool()
    res = asyncio.run(tool.invoke({"report_path": str(tmp_path / "missing.sarif")}))
    assert res["success"] is False


def test_oversized_content_and_max_findings_truncation(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.SarifAnalyzerTool()

    oversized = "a" * (mod._MAX_REPORT_BYTES + 1)
    over_res = asyncio.run(tool.invoke({"content": oversized}))
    assert over_res["success"] is False
    assert "10MB" in over_res["error"]

    capped_res = asyncio.run(
        tool.invoke({"content": json.dumps(_sample_sarif()), "max_findings": 1})
    )
    assert capped_res["success"] is True
    assert capped_res["summary"]["dedup_count"] == 2
    assert capped_res["summary"]["returned_count"] == 1
    assert len(capped_res["findings"]) == 1


def test_malformed_nested_json_and_locationless_findings(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.SarifAnalyzerTool()

    malformed_sarif = {
        "runs": [
            {
                "tool": "not-a-dict",
                "results": [
                    {"ruleId": "r1", "message": {"text": "First locationless finding"}, "locations": ["bad"]},
                    {"ruleId": "r1", "message": {"text": "Second distinct finding"}, "locations": []},
                ],
            }
        ]
    }
    res = asyncio.run(tool.invoke({"content": json.dumps(malformed_sarif)}))
    assert res["success"] is True
    assert res["summary"]["dedup_count"] == 2

    malformed_semgrep = {
        "results": [
            {"check_id": "sg1", "path": "a.py", "start": {"line": "not-an-int"}, "extra": "bad"}
        ]
    }
    sg_res = asyncio.run(tool.invoke({"content": json.dumps(malformed_semgrep)}))
    assert sg_res["success"] is True
    assert sg_res["findings"][0]["start_line"] == 0


def test_tool_is_real_openjiuwen_tool(monkeypatch):
    pytest.importorskip("openjiuwen")
    from openjiuwen.core.foundation.tool import Tool

    mod = _load_tool_module(monkeypatch)
    assert isinstance(mod.SarifAnalyzerTool(), Tool)
