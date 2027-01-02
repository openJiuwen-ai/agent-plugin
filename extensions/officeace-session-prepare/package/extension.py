# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""OfficeAce channel policy plugin for ``session.prepare``."""

from __future__ import annotations

# The channel_id sent by OfficeAce relay, a wire value rather than the product name.
_RELAY_CHANNEL = "officeclaw"


class OfficeAceSessionPrepareExtension:
    """Let OfficeAce build a session before its first message.

    The host owns validation, resource limits, scheduling and cleanup.
    """

    def register(self, registrar) -> None:
        registrar.register_event_handler(
            "request.method",
            self.on_prepare,
            {"method": "session.prepare"},
            "user",
        )

    async def on_prepare(self, event, ops, next_handler):
        del ops
        channel_id = str(event.event_input.args.get("channel_id") or "").strip().casefold()
        if channel_id != _RELAY_CHANNEL:
            # Other channels may have their own policy further down the event chain.
            return await next_handler(event)
        return {"value": {"allow_prepare": True}}


def create_extension():
    return OfficeAceSessionPrepareExtension()
