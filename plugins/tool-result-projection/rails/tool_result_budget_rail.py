# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""PromptSection rail reminding the agent to project bulky or sensitive tool output."""

from __future__ import annotations

from typing import Any

from openjiuwen.harness.rails.base import DeepAgentRail

_SECTION_NAME = "tool_result_budget_guide"
_SECTION_CONTENT = {
    "zh": (
        "工具结果入模前先做投影：当工具返回超过 25 条数组、50 个对象键、32 层嵌套或"
        "8000 字符，或含 authorization / api_key / token / password / cookie 等凭据字段时，"
        "先调用 project_tool_result 脱敏并裁剪，再复述结果；不要把原始凭据原样带入回复。"
    ),
    "en": (
        "Project tool results before quoting them: when a tool return exceeds 25 array items, "
        "50 object keys, 32 nesting levels or 8000 characters, or contains authorization / "
        "api_key / token / password / cookie credentials, call project_tool_result to redact "
        "and bound it first; never repeat raw credentials in the reply."
    ),
}


class ToolResultBudgetRail(DeepAgentRail):
    """在模型调用前注入结果预算提示，并在 uninit 时清理，避免跨会话泄漏。"""

    def __init__(self) -> None:
        super().__init__()
        self._agent: Any | None = None
        self._builder: Any | None = None
        self._injected: bool = False
        self._injected_builders: list[Any] = []

    def _builder_of(self, agent: Any) -> Any | None:
        """Resolve a prompt builder with explicit None checks (falsy builders stay valid)."""
        if agent is None:
            return None
        builder = getattr(agent, "system_prompt_builder", None)
        if builder is None:
            builder = getattr(agent, "prompt_builder", None)
        return builder

    def _cleanup_builders(self, keep: Any | None = None) -> None:
        """清理本 rail 注入过的所有 builder，避免跨会话残留。"""
        for builder in self._injected_builders:
            if builder is not keep and hasattr(builder, "remove_section"):
                builder.remove_section(_SECTION_NAME)
        self._injected_builders = [keep] if keep is not None else []

    def init(self, agent: Any) -> None:
        self._cleanup_builders()
        self._agent = agent
        self._builder = self._builder_of(agent)
        # 同一 rail 实例被新 agent 复用时，重新注入提示段。
        self._injected = False

    def uninit(self, agent: Any) -> None:
        builder = self._builder_of(agent)
        if builder is None:
            builder = self._builder
        self._cleanup_builders()
        self._builder = None
        self._agent = None
        self._injected = False

    async def before_model_call(self, ctx: Any) -> None:
        agent = getattr(ctx, "agent", None)
        builder = self._builder_of(agent)
        if builder is None:
            builder = self._builder_of(self._agent)
        if builder is None:
            builder = self._builder
        if builder is None or not hasattr(builder, "add_section"):
            return
        try:
            from openjiuwen.harness.prompts import PromptSection
        except ImportError:
            return
        # 同一 rail 实例被 init 到新 agent 时，允许重新注入；同一 agent 上重复
        # before_model_call 不重复注入，避免真实 system_prompt_builder 按列表累积提示语。
        if self._injected and builder is self._builder:
            return
        if hasattr(builder, "remove_section"):
            builder.remove_section(_SECTION_NAME)
        content = dict(_SECTION_CONTENT)
        # SDK PromptSection.render("cn") 以 "cn" 为用户中文键；manifest/catalog 统一用 "zh"。
        # 同时提供两键，保证 zh 约定与 SDK 默认 cn 渲染都能命中中文文案。
        content["cn"] = content["zh"]
        builder.add_section(PromptSection(name=_SECTION_NAME, content=content))
        self._builder = builder
        if builder not in self._injected_builders:
            self._injected_builders.append(builder)
        self._injected = True
