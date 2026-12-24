"""改完代码之后，拿测试报告来对账。"""

from __future__ import annotations

from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard

from ..runtime.report import check


class CheckTestReportTool(Tool):
    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="check_test_report",
                name="check_test_report",
                description=(
                    "核对测试报告，看“改好了，测试都过了”这句话站不站得住。读JUnit格式的XML报告，pytest加 --junitxml=文件 就能生成，多数语言的测试工具也能导出。"
                    "会看：该过的过了没有，点名的测试到底跑没跑，报告是不是改完代码之后才跑的，和改之前比有没有测试悄悄少了、跳过了。"
                    "改完代码准备说“测试通过”之前用它。它只读报告，不替你跑测试。"
                ),
                input_params={
                    "type": "object",
                    "properties": {
                        "report_path": {"type": "string", "description": "改完之后跑出来的报告，写绝对路径"},
                        "code_paths": {"type": "array", "items": {"type": "string"}, "description": "这次改过的文件，写绝对路径。用来看报告是不是改完之后跑的，不写就下不了“成立”的结论"},
                        "tests": {"type": "array", "items": {"type": "string"}, "description": "特别要看的测试，例如 test_pay 或 tests/test_shop.py::TestPay::test_full。不写就看全部"},
                        "said": {"type": "string", "enum": ["pass", "fail"], "description": "原来说的是它们会过还是不会过，默认pass。写复现问题的测试时用fail，此时必须写tests"},
                        "before_path": {"type": "string", "description": "改之前的报告，写绝对路径。给了就会逐条比较前后变化"},
                        "lang": {"type": "string", "enum": ["zh", "en"], "description": "结果用中文还是英文，默认zh"},
                    },
                    "required": ["report_path"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        return await check(inputs)

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
