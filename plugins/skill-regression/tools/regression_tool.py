# Copyright (c) 2026 em.Agent contributors. See ../LICENSE.
"""Read-only checks on recorded skill evaluations."""

from openjiuwen.core.foundation.tool import Tool, ToolCard

from .evaluation import attribute, compare_versions, plan_replay


def _invoke(function, inputs: dict) -> dict:
    try:
        return {"success": True, "result": function(**inputs)}
    except ValueError as exc:
        return {"success": False, "error": str(exc)}
    except (KeyError, TypeError, AttributeError, RecursionError):
        return {"success": False, "error": "输入格式有误，请核对必填字段和样例。"}


class AttributeTool(Tool):
    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="attribute",
                name="attribute",
                description="对失败记录进行分流，识别资料缺失、程序异常或已核实的技能偏差。",
                input_params={
                    "type": "object",
                    "properties": {
                        "failure": {
                            "type": "object",
                            "properties": {
                                "missing_fields": {"type": "array", "items": {"type": "string"}},
                                "exception": {"type": "string"},
                                "invalid_input": {"type": "boolean"},
                                "reviewed": {"type": "boolean"},
                                "reproduced": {"type": "boolean"},
                                "mismatch": {"type": "boolean"},
                            },
                            "minProperties": 1,
                        },
                    },
                    "required": ["failure"],
                    "additionalProperties": False,
                },
            )
        )

    async def invoke(self, inputs: dict, **kwargs) -> dict:
        return _invoke(attribute, inputs)

    async def stream(self, inputs: dict, **kwargs):
        yield await self.invoke(inputs, **kwargs)


class PlanReplayTool(Tool):
    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="plan_replay",
                name="plan_replay",
                description="用有向无环依赖图和已变更节点计算复测范围，不运行工作流。",
                input_params={
                    "type": "object",
                    "properties": {
                        "dependencies": {
                            "type": "object",
                            "description": "节点名映射到直接上游节点名列表，源节点对应空列表。",
                            "additionalProperties": {"type": "array", "items": {"type": "string"}},
                        },
                        "changed": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["dependencies", "changed"],
                    "additionalProperties": False,
                },
            )
        )

    async def invoke(self, inputs: dict, **kwargs) -> dict:
        return _invoke(plan_replay, inputs)

    async def stream(self, inputs: dict, **kwargs):
        yield await self.invoke(inputs, **kwargs)


class CompareVersionsTool(Tool):
    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="compare_versions",
                name="compare_versions",
                description="按用例 ID 比较新旧结果，列出关键差错、错误放行和回退的用例。",
                input_params={
                    "type": "object",
                    "properties": {
                        "cases": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "slice": {"type": "string", "description": "业务场景或数据分组"},
                                    "expected": {"description": "已独立核对的 JSON 期望值"},
                                    "critical": {"type": "boolean"},
                                    "rule_type": {"type": "string"},
                                },
                                "required": ["id", "slice", "expected"],
                            },
                        },
                        "before": {"type": "object", "description": "用例 ID 到旧版结果的映射"},
                        "after": {"type": "object", "description": "同一组 ID 到新版结果的映射"},
                    },
                    "required": ["cases", "before", "after"],
                    "additionalProperties": False,
                },
            )
        )

    async def invoke(self, inputs: dict, **kwargs) -> dict:
        return _invoke(compare_versions, inputs)

    async def stream(self, inputs: dict, **kwargs):
        yield await self.invoke(inputs, **kwargs)
