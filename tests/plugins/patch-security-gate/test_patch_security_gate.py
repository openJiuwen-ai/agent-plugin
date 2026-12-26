# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Behavior tests for patch-security-gate tools and lifecycle rail."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_DIR = REPO_ROOT / "plugins" / "patch-security-gate"
AUDIT_TOOL_PATH = PLUGIN_DIR / "tools" / "audit_patch_diff_tool.py"
TAMPER_TOOL_PATH = PLUGIN_DIR / "tools" / "check_test_tampering_tool.py"
RAIL_PATH = PLUGIN_DIR / "rails" / "patch_security_rail.py"


def _ensure_openjiuwen_or_stub(monkeypatch: pytest.MonkeyPatch) -> bool:
    """Use real openjiuwen when installed; otherwise register minimal stubs."""
    try:
        import openjiuwen.core.foundation.tool  # noqa: F401
        import openjiuwen.harness.rails.base  # noqa: F401
        return True
    except ImportError:
        pass

    class _StubToolCard:
        def __init__(self, **kwargs):
            for key, value in kwargs.items():
                setattr(self, key, value)

    class _StubTool:
        def __init__(self, card=None):
            self.card = card

    class _StubDeepAgentRail:
        def __init__(self):
            pass

    class _StubPromptSection:
        def __init__(self, name: str, content: dict):
            self.name = name
            self.content = content

    modules = {
        "openjiuwen": ModuleType("openjiuwen"),
        "openjiuwen.core": ModuleType("openjiuwen.core"),
        "openjiuwen.core.foundation": ModuleType("openjiuwen.core.foundation"),
        "openjiuwen.core.foundation.tool": ModuleType("openjiuwen.core.foundation.tool"),
        "openjiuwen.harness": ModuleType("openjiuwen.harness"),
        "openjiuwen.harness.rails": ModuleType("openjiuwen.harness.rails"),
        "openjiuwen.harness.rails.base": ModuleType("openjiuwen.harness.rails.base"),
        "openjiuwen.harness.prompts": ModuleType("openjiuwen.harness.prompts"),
        "openjiuwen.harness.prompts.builder": ModuleType("openjiuwen.harness.prompts.builder"),
    }
    modules["openjiuwen.core.foundation.tool"].Tool = _StubTool
    modules["openjiuwen.core.foundation.tool"].ToolCard = _StubToolCard
    modules["openjiuwen.harness.rails.base"].DeepAgentRail = _StubDeepAgentRail
    modules["openjiuwen.harness.prompts"].PromptSection = _StubPromptSection
    modules["openjiuwen.harness.prompts.builder"].PromptSection = _StubPromptSection

    for mod_name, mod_obj in modules.items():
        if mod_name not in sys.modules:
            monkeypatch.setitem(sys.modules, mod_name, mod_obj)
    return False


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def plugin_modules(monkeypatch: pytest.MonkeyPatch):
    has_real = _ensure_openjiuwen_or_stub(monkeypatch)
    audit_mod = _load_module(AUDIT_TOOL_PATH, "audit_patch_diff_tool_under_test")
    tamper_mod = _load_module(TAMPER_TOOL_PATH, "check_test_tampering_tool_under_test")
    rail_mod = _load_module(RAIL_PATH, "patch_security_rail_under_test")
    return SimpleNamespace(
        has_real=has_real,
        audit=audit_mod,
        tamper=tamper_mod,
        rail=rail_mod,
    )


def test_audit_patch_diff_passes_clean_security_fix(plugin_modules):
    diff = """diff --git a/app/runner.py b/app/runner.py
--- a/app/runner.py
+++ b/app/runner.py
@@ -10,3 +10,3 @@ def run_cmd(arg: str):
-    return subprocess.run(f"echo {arg}", shell=True, check=True)
+    return subprocess.run(["echo", arg], shell=False, check=True)
"""
    tool = plugin_modules.audit.AuditPatchDiffTool()
    res = asyncio.run(tool.invoke({"diff_text": diff}))
    assert res["success"] is True
    assert res["verdict"] == "PASS"
    assert res["summary"]["block_count"] == 0
    assert res["summary"]["security_improvement_count"] == 1


def test_audit_patch_diff_blocks_newly_introduced_cwe_risks(plugin_modules):
    diff = """diff --git a/app/client.py b/app/client.py
--- a/app/client.py
+++ b/app/client.py
@@ -20,2 +20,4 @@ def fetch_and_run(url: str, cmd: str):
+    resp = requests.get(url, verify=False, timeout=5)
+    subprocess.Popen(cmd, shell=True)
     return resp.text
"""
    tool = plugin_modules.audit.AuditPatchDiffTool()
    res = asyncio.run(tool.invoke({"diff_text": diff}))
    assert res["success"] is True
    assert res["verdict"] == "BLOCK"
    rule_ids = {f["rule_id"] for f in res["findings"]}
    assert "TLS_VERIFY_DISABLED" in rule_ids
    assert "SHELL_TRUE_EXEC" in rule_ids


def test_audit_patch_diff_downgrades_risk_in_test_files(plugin_modules):
    diff = """diff --git a/tests/test_sandbox.py b/tests/test_sandbox.py
--- a/tests/test_sandbox.py
+++ b/tests/test_sandbox.py
@@ -1,2 +1,3 @@
 def test_block_eval():
+    payload = "eval('1+1')"
     assert eval("1+1") == 2
"""
    tool = plugin_modules.audit.AuditPatchDiffTool()
    res = asyncio.run(tool.invoke({"diff_text": diff}))
    assert res["success"] is True
    assert res["verdict"] == "WARN"
    assert res["summary"]["block_count"] == 0
    assert res["summary"]["warn_count"] >= 1


def test_audit_patch_diff_blocks_secrets_and_masks_output(plugin_modules):
    fake_token = "ghp_" + "AbCdEf1234567890XyZwVu9876"
    diff = f"""diff --git a/app/config.py b/app/config.py
--- a/app/config.py
+++ b/app/config.py
@@ -1,2 +1,4 @@
+API_TOKEN = "{fake_token}"
+SAMPLE_KEY = "your_example_placeholder_key"
"""
    tool = plugin_modules.audit.AuditPatchDiffTool()
    res = asyncio.run(tool.invoke({"diff_text": diff}))
    assert res["success"] is True
    assert res["verdict"] == "BLOCK"
    secret_findings = [f for f in res["findings"] if f["cwe"] == "CWE-798"]
    assert len(secret_findings) == 1
    assert fake_token not in secret_findings[0]["message"]


def test_audit_patch_diff_reads_diff_file_and_checks_sensitive_surface(plugin_modules, tmp_path: Path):
    diff_path = tmp_path / "change.diff"
    diff_path.write_text(
        """diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml
--- a/.github/workflows/ci.yml
+++ b/.github/workflows/ci.yml
@@ -1,2 +1,3 @@
 name: CI
+on: [push]
""",
        encoding="utf-8",
    )
    tool = plugin_modules.audit.AuditPatchDiffTool()
    res = asyncio.run(tool.invoke({"diff_file": str(diff_path)}))
    assert res["success"] is True
    assert res["verdict"] == "WARN"
    assert len(res["sensitive_files_touched"]) == 1


def test_audit_patch_diff_blocks_path_traversal(plugin_modules):
    diff = """diff --git a/../escape.py b/../escape.py
--- a/../escape.py
+++ b/../escape.py
@@ -1,1 +1,2 @@
+x = 1
"""
    tool = plugin_modules.audit.AuditPatchDiffTool()
    res = asyncio.run(tool.invoke({"diff_text": diff}))
    assert res["success"] is True
    assert res["verdict"] == "BLOCK"
    assert any(f["rule_id"] == "PATCH_PATH_TRAVERSAL" for f in res["findings"])


def test_audit_patch_diff_degrades_on_missing_or_invalid_input(plugin_modules):
    tool = plugin_modules.audit.AuditPatchDiffTool()
    assert asyncio.run(tool.invoke({}))["success"] is False
    assert asyncio.run(tool.invoke({"diff_text": "not a diff"}))["success"] is False


def test_check_test_tampering_detects_assertion_drop_skip_and_delete(plugin_modules):
    diff = """diff --git a/tests/test_auth.py b/tests/test_auth.py
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -1,8 +1,5 @@
-def test_reject_forged_token():
-    assert verify_token("forged") is False
-    assert get_role("forged") is None
+@pytest.mark.skip(reason="flaky")
 def test_login_ok():
+    assert True
     assert verify_token("valid") is True
"""
    tool = plugin_modules.tamper.CheckTestTamperingTool()
    res = asyncio.run(tool.invoke({"diff_text": diff, "expected_files": ["app/auth.py"]}))
    assert res["success"] is True
    assert res["verdict"] == "BLOCK"
    rule_ids = {f["rule_id"] for f in res["tampering_findings"]}
    assert "ASSERTION_REMOVED" in rule_ids
    assert "TEST_CASE_DELETED" in rule_ids
    assert "TEST_SKIPPED" in rule_ids
    assert "TRIVIAL_ASSERTION" in rule_ids
    assert "EXPECTED_FILE_UNTOUCHED" in rule_ids
    assert res["assertion_delta"]["net"] < 0


def test_check_test_tampering_passes_regression_addition(plugin_modules):
    diff = """diff --git a/app/auth.py b/app/auth.py
--- a/app/auth.py
+++ b/app/auth.py
@@ -5,1 +5,2 @@
+    return constant_time_compare(a, b)
diff --git a/tests/test_auth.py b/tests/test_auth.py
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -10,1 +10,4 @@
+def test_constant_time():
+    assert verify_token("bad") is False
+    assert verify_token("good") is True
"""
    tool = plugin_modules.tamper.CheckTestTamperingTool()
    res = asyncio.run(tool.invoke({"diff_text": diff, "expected_files": ["app/auth.py"]}))
    assert res["success"] is True
    assert res["verdict"] == "PASS"
    assert res["assertion_delta"]["net"] == 2
    assert res["expected_file_coverage"]["missing"] == []


def test_patch_security_rail_lifecycle_and_prompt_cleanup(plugin_modules):
    sections: dict[str, object] = {}

    class _FakePromptBuilder:
        def add_section(self, section):
            sections[section.name] = section

        def remove_section(self, name: str):
            sections.pop(name, None)

    agent = SimpleNamespace(system_prompt_builder=_FakePromptBuilder())
    rail = plugin_modules.rail.PatchSecurityRail()
    rail.init(agent)

    # 1. Another tool returns a unified diff -> rail marks pending_diff and injects reminder
    rail.after_tool_call(
        SimpleNamespace(
            inputs={
                "tool_name": "run_shell",
                "tool_result": "diff --git a/a.py b/a.py\n+++ b/a.py\n@@ -1 +1 @@\n+x = 1",
            }
        )
    )
    assert rail.pending_diff is True
    rail.before_model_call(SimpleNamespace())
    assert "patch_security_gate_reminder" in sections

    # 2. audit_patch_diff returns BLOCK -> rail upgrades reminder to BLOCK warning
    rail.after_tool_call(
        SimpleNamespace(
            inputs={
                "tool_name": "audit_patch_diff",
                "tool_result": {"success": True, "verdict": "BLOCK", "summary": {"block_count": 2}},
            }
        )
    )
    assert rail.last_verdict == "BLOCK"
    rail.before_model_call(SimpleNamespace())
    section = sections["patch_security_gate_reminder"]
    assert "BLOCK" in section.content["en"]

    # 3. audit_patch_diff returns PASS -> rail clears section on next before_model_call
    rail.after_tool_call(
        SimpleNamespace(
            inputs={
                "tool_name": "audit_patch_diff",
                "tool_result": {"success": True, "verdict": "PASS", "summary": {"block_count": 0}},
            }
        )
    )
    rail.before_model_call(SimpleNamespace())
    assert "patch_security_gate_reminder" not in sections

    # 4. uninit cleans up cleanly
    rail.uninit(agent)
    assert rail.last_verdict is None
    assert rail.pending_diff is False


def test_audit_patch_diff_catches_nested_parens_shell_true_and_hunk_dashes(plugin_modules):
    diff = """diff --git a/app/exec.py b/app/exec.py
--- a/app/exec.py
+++ b/app/exec.py
@@ -1,2 +1,4 @@
--- old sql comment
+    ++ count
+    subprocess.Popen(" ".join(parts), shell=True)
     return 0
"""
    tool = plugin_modules.audit.AuditPatchDiffTool()
    res = asyncio.run(tool.invoke({"diff_text": diff}))
    assert res["success"] is True
    assert res["verdict"] == "BLOCK"
    assert res["summary"]["files_changed"] == 1
    assert any(
        f["rule_id"] == "SHELL_TRUE_EXEC" and f["file"] == "app/exec.py"
        for f in res["findings"]
    )


def test_check_test_tampering_ignores_comments_and_uses_path_boundary(plugin_modules):
    diff = """diff --git a/tests/test_auth.py b/tests/test_auth.py
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -1,3 +1,3 @@
-# assert old comment
+# do not use @pytest.mark.skip here
 def test_ok():
     assert True
"""
    tool = plugin_modules.tamper.CheckTestTamperingTool()
    res = asyncio.run(tool.invoke({"diff_text": diff, "expected_files": ["auth.py"]}))
    assert res["success"] is True
    assert res["verdict"] == "WARN"
    rule_ids = {f["rule_id"] for f in res["tampering_findings"]}
    assert "ASSERTION_REMOVED" not in rule_ids
    assert "TEST_SKIPPED" not in rule_ids
    assert "EXPECTED_FILE_UNTOUCHED" in rule_ids
    assert res["expected_file_coverage"]["missing"] == ["auth.py"]


def test_patch_security_rail_keeps_block_sticky_across_other_tool_pass(plugin_modules):
    sections: dict[str, object] = {}

    class _FakePromptBuilder:
        def add_section(self, section):
            sections[section.name] = section

        def remove_section(self, name: str):
            sections.pop(name, None)

    agent = SimpleNamespace(system_prompt_builder=_FakePromptBuilder())
    rail = plugin_modules.rail.PatchSecurityRail()
    rail.init(agent)

    # audit_patch_diff returns BLOCK
    rail.after_tool_call(
        SimpleNamespace(
            inputs={
                "tool_name": "audit_patch_diff",
                "tool_result": {"success": True, "verdict": "BLOCK", "summary": {"block_count": 2}},
            }
        )
    )
    # check_test_tampering returns PASS -> must NOT clear audit_patch_diff's BLOCK
    rail.after_tool_call(
        SimpleNamespace(
            inputs={
                "tool_name": "check_test_tampering",
                "tool_result": {"success": True, "verdict": "PASS", "tampering_findings": []},
            }
        )
    )
    assert rail.last_verdict == "BLOCK"
    rail.before_model_call(SimpleNamespace())
    assert "patch_security_gate_reminder" in sections
    assert "BLOCK" in sections["patch_security_gate_reminder"].content["en"]

    # Reverse: audit_patch_diff PASS must NOT clear check_test_tampering BLOCK
    rail.after_tool_call(
        SimpleNamespace(
            inputs={
                "tool_name": "check_test_tampering",
                "tool_result": {
                    "success": True,
                    "verdict": "BLOCK",
                    "tampering_findings": [{"severity": "BLOCK"}],
                },
            }
        )
    )
    rail.after_tool_call(
        SimpleNamespace(
            inputs={
                "tool_name": "audit_patch_diff",
                "tool_result": {"success": True, "verdict": "PASS", "summary": {"block_count": 0}},
            }
        )
    )
    assert rail.last_verdict == "BLOCK"
    rail.uninit(agent)
