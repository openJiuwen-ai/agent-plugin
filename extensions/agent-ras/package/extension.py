"""One stateless V2 handler for both stages of a model-output check."""

import asyncio
import os

from .policy import START, STEP, HISTORY, judge, plan, literal


class AgentRAS:
    def __init__(self):
        self.enforce = os.getenv("JIUWEN_RAS_MODE") == "enforce"

    def register(self, registrar):
        registrar.register_event_handler(
            "model.output.checkpoint",
            self.on_checkpoint,
            {
                "channels": ["reasoning", "content"],
                "start_chars": START,
                "interval_chars": STEP,
                "history_chars": HISTORY,
                "final": True,
                "max_continues": 2,
            },
            "user",
        )

    async def on_checkpoint(self, event, ops, next_handler):
        d = event.event_input
        window = await ops.model.read_output(d.snapshot_id, d.channel)
        if d.phase == "scan":
            await self.scan(d, window, ops)
        else:
            await self.background(d, window, ops)
        return await next_handler(event)

    async def scan(self, d, window, ops):
        state, at, payload = await asyncio.to_thread(plan, d, window)
        if payload and payload["check_type"] == "review":
            if not self.enforce:
                payload = None
            else:
                ack = await ops.model.hold_output(d.channel, payload["evidence"])
                if ack.status != "staged":
                    payload = None
        await ops.model.schedule_checkpoint(
            d.channel,
            at_chars=None if d.final else at,
            state=state,
            background=payload is not None,
            background_input=payload,
        )

    async def background(self, d, window, ops):
        payload = d.background_input
        count = payload["progress_exempt_count"]
        state = {"evaluated_end": window.end, "progress_exempt_count": count}
        evidence = payload.get("evidence")
        if evidence:
            first = evidence
            layer = "L1" if first["repetition_mode"] == "suffix_cycle" else "L2"
            excerpt = window.text[payload["start"] - window.start :]
        else:
            layer = "L3"
            excerpt = window.text[payload["start"] - window.start :]
            first = await judge(ops, "semantic", excerpt)
            if (
                first
                and first.get("has_progress")
                and count < 3
                and window.end < 200000
            ):
                state["progress_exempt_count"] += 1
                first = None
            if first and self.enforce:
                evidence = {"start": payload["start"]}
                ack = await ops.model.hold_output(d.channel, evidence)
                if ack.status != "active":
                    first = None
        if first and self.enforce:
            review = await judge(
                ops,
                "review",
                excerpt,
                first_verdict=first,
                detection_layer=layer,
                hit_type=first["primary_fault"],
                progress_evidence={
                    "first_verdict_has_progress": first.get("has_progress")
                },
            )
            if layer == "L2" and not review:
                state["reviewed_clauses"] = window.end
            if review and not review.get("has_progress"):
                latest = await ops.model.read_output(
                    d.snapshot_id, d.channel, latest=True
                )
                if await asyncio.to_thread(still_repeating, window, latest):
                    await ops.loop.soft_stop(
                        d.channel, evidence["start"], review["primary_fault"], evidence
                    )
        await ops.model.schedule_checkpoint(d.channel, completed_state=state)


def still_repeating(original, latest):
    if latest.end == original.end:
        return True
    if original.end < latest.start:
        return False
    # A fresh answer must not be dropped based on an old semantic snapshot.
    added = latest.text[original.end - latest.start :]
    if not added.strip():
        return True
    tail = latest.text[-4096:]
    hit = literal(tail, latest.end - len(tail))
    if not hit or hit["repetition_mode"] != "suffix_cycle":
        return False
    if hit["start"] <= original.end:
        return True
    # The suffix detector reports only the last threshold cycles. When the
    # stream advances farther, require every added character to follow the
    # same period across the original snapshot boundary.
    period, remainder = divmod(latest.end - hit["start"], hit["repetition_count"])
    if remainder or not period or period > len(original.text):
        return False
    return (original.text[-period:] + added)[: len(added)] == added


def create_extension():
    return AgentRAS()
