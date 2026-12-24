"""提醒：说自己跑过，可这次对话里没有任何一次可能真的跑过，就请它去跑或者改口。

一次提问最多提醒一次。只认说得很明白的自称，出任何意外都放过，不拦、不改回答。
"""

from __future__ import annotations

from typing import Any

from openjiuwen.harness.rails.base import DeepAgentRail

from ..runtime.said import unproven

MARK = "run_and_see_reminded"
ASK = (
    "先停一下：你刚才说“{said}”，但这次对话里没有任何一次真的运行。"
    "能跑就现在去跑，按真实结果说；跑不了就改口，直说哪些没有验证过。只补充更正的部分，不要重复前面的内容。"
)


class RunFirstRail(DeepAgentRail):
    """只在最后的回答里看一眼，不记录对话内容。"""

    def __init__(self) -> None:
        super().__init__()

    async def after_model_call(self, ctx: Any) -> None:
        try:
            said = "" if ctx.extra.get(MARK) else unproven(ctx)
            if said:
                ctx.push_steering(ASK.format(said=said))
                ctx.extra[MARK] = True  # 送出去了才算提醒过；没送成，下次还能提醒
                ctx.request_model_continue()
        except Exception:  # noqa: BLE001 提醒是锦上添花，出错不能影响正常回答
            return
