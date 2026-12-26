# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""Lifecycle Rail for the patch-security-gate plugin.

Watches tool calls in the current session to track whether a unified diff has
been produced or inspected without running ``audit_patch_diff``, or whether the
latest security gate verdict is ``BLOCK``. Injects a concise one-shot reminder
via ``PromptSection`` on ``before_model_call`` and cleans it up in ``uninit``.
"""

from __future__ import annotations

import json
from typing import Any

from openjiuwen.harness.rails.base import DeepAgentRail

_SECTION_NAME = "patch_security_gate_reminder"
_GATE_TOOLS = {"audit_patch_diff", "check_test_tampering"}
_DIFF_MARKERS = ("diff --git ", "\n+++ b/", "\n@@ -")


def _extract_tool_name(ctx: Any) -> str:
    inputs = getattr(ctx, "inputs", None)
    if isinstance(inputs, dict):
        for key in ("tool_name", "name", "tool"):
            val = inputs.get(key)
            if isinstance(val, str) and val:
                return val
    for attr in ("tool_name", "name"):
        val = getattr(inputs, attr, None) if inputs is not None else None
        if isinstance(val, str) and val:
            return val
        val = getattr(ctx, attr, None)
        if isinstance(val, str) and val:
            return val
    return ""


def _extract_tool_result(ctx: Any) -> Any:
    inputs = getattr(ctx, "inputs", None)
    if isinstance(inputs, dict):
        for key in ("tool_result", "result", "output"):
            if key in inputs:
                return inputs[key]
    for attr in ("tool_result", "result", "output"):
        if inputs is not None and hasattr(inputs, attr):
            return getattr(inputs, attr)
        if hasattr(ctx, attr):
            return getattr(ctx, attr)
    return None


def _looks_like_diff(payload: Any) -> bool:
    if isinstance(payload, str):
        text = payload
    elif isinstance(payload, dict):
        try:
            text = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError):
            text = str(payload)
    else:
        return False
    return any(marker in text for marker in _DIFF_MARKERS)


def _extract_verdict(payload: Any) -> tuple[str | None, int]:
    data = payload
    if isinstance(payload, str):
        try:
            data = json.loads(payload)
        except ValueError:
            return None, 0
    if not isinstance(data, dict):
        return None, 0
    verdict = data.get("verdict")
    if not isinstance(verdict, str):
        return None, 0
    summary = data.get("summary")
    if isinstance(summary, dict) and isinstance(summary.get("block_count"), int):
        return verdict.upper(), summary["block_count"]
    findings = data.get("tampering_findings") or data.get("findings")
    if isinstance(findings, list):
        blocks = sum(1 for f in findings if isinstance(f, dict) and f.get("severity") == "BLOCK")
        return verdict.upper(), blocks
    return verdict.upper(), 0


class PatchSecurityRail(DeepAgentRail):
    """在会话生命周期内追踪补丁审计状态并在交付前提醒完成门禁复验。"""

    def __init__(self) -> None:
        super().__init__()
        self._agent: Any | None = None
        self._pending_diff: bool = False
        self._audited_since_diff: bool = False
        self._tool_verdicts: dict[str, tuple[str, int]] = {}
        self._last_verdict: str | None = None
        self._last_block_count: int = 0
        self._section_active: bool = False

    def init(self, agent: Any) -> None:
        self._agent = agent

    def uninit(self, agent: Any) -> None:
        self._remove_prompt_section(agent or self._agent)
        self._agent = None
        self._pending_diff = False
        self._audited_since_diff = False
        self._tool_verdicts.clear()
        self._last_verdict = None
        self._last_block_count = 0
        self._section_active = False

    @property
    def last_verdict(self) -> str | None:
        return self._last_verdict

    @property
    def pending_diff(self) -> bool:
        return self._pending_diff

    def after_tool_call(self, ctx: Any) -> None:
        tool_name = _extract_tool_name(ctx)
        result = _extract_tool_result(ctx)

        if tool_name in _GATE_TOOLS:
            verdict, block_count = _extract_verdict(result)
            if verdict in {"PASS", "WARN", "BLOCK"}:
                self._tool_verdicts[tool_name] = (verdict, block_count)
                self._recompute_verdict()
                if tool_name == "audit_patch_diff":
                    self._audited_since_diff = True
                    if self._last_verdict != "BLOCK":
                        self._pending_diff = False
            return

        if _looks_like_diff(result):
            self._pending_diff = True
            self._audited_since_diff = False

    def _recompute_verdict(self) -> None:
        if not self._tool_verdicts:
            self._last_verdict = None
            self._last_block_count = 0
            return
        verdicts = [v for v, _ in self._tool_verdicts.values()]
        total_blocks = sum(c for v, c in self._tool_verdicts.values() if v == "BLOCK")
        if "BLOCK" in verdicts:
            self._last_verdict = "BLOCK"
            self._last_block_count = max(total_blocks, 1)
        elif "WARN" in verdicts:
            self._last_verdict = "WARN"
            self._last_block_count = 0
        else:
            self._last_verdict = "PASS"
            self._last_block_count = 0

    def before_model_call(self, ctx: Any) -> None:
        agent = self._agent
        if agent is None:
            return

        if self._last_verdict == "BLOCK":
            self._set_prompt_section(
                agent,
                zh=(
                    f"【补丁安全门禁阻断】最近一次门禁裁决为 BLOCK（{self._last_block_count} 个阻断项）。"
                    "请先修复所有阻断项并重新调用 audit_patch_diff / check_test_tampering 复验通过，禁止直接宣布补丁可交付。"
                ),
                en=(
                    f"[Patch Security Gate BLOCK] The latest security gate verdict is BLOCK "
                    f"({self._last_block_count} blocking finding(s)). Fix all blocking issues and re-run "
                    "audit_patch_diff / check_test_tampering before declaring the patch ready."
                ),
            )
            return

        if self._pending_diff and not self._audited_since_diff:
            self._set_prompt_section(
                agent,
                zh=(
                    "【补丁安全门禁提醒】检测到会话中产生了未审计的代码补丁（unified diff）。"
                    "在交付补丁或建议提 PR 前，请先调用 audit_patch_diff（含测试改动时一并调用 check_test_tampering）取证。"
                ),
                en=(
                    "[Patch Security Gate Reminder] An unaudited unified diff was observed in this session. "
                    "Run audit_patch_diff (and check_test_tampering if tests changed) before finalizing delivery."
                ),
            )
            return

        if self._section_active:
            self._remove_prompt_section(agent)

    def _get_prompt_builder(self, agent: Any) -> Any | None:
        if agent is None:
            return None
        return getattr(agent, "system_prompt_builder", None) or getattr(agent, "prompt_builder", None)

    def _set_prompt_section(self, agent: Any, *, zh: str, en: str) -> None:
        builder = self._get_prompt_builder(agent)
        if builder is None or not hasattr(builder, "add_section"):
            return
        try:
            try:
                from openjiuwen.harness.prompts import PromptSection
            except ImportError:
                from openjiuwen.harness.prompts.builder import PromptSection

            section = PromptSection(name=_SECTION_NAME, content={"cn": zh, "en": en})
            builder.add_section(section)
            self._section_active = True
        except Exception:  # noqa: BLE001 - degrade silently if runtime lacks PromptSection
            return

    def _remove_prompt_section(self, agent: Any) -> None:
        builder = self._get_prompt_builder(agent)
        if builder is None or not hasattr(builder, "remove_section"):
            self._section_active = False
            return
        try:
            builder.remove_section(_SECTION_NAME)
        except Exception:  # noqa: BLE001 - best-effort cleanup on uninit
            pass
        self._section_active = False
