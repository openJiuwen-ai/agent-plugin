"""One subscriber. The host retains exclusive authority to bind a model."""

import asyncio
import json
import logging
from time import monotonic

from .policy import THRESHOLD, choose, evaluate, load_target

_log = logging.getLogger("model-routing")


def create_extension():
    return ModelRouting()


class ModelRouting:
    def __init__(self):
        self.target = load_target()
        if not self.target:
            _log.warning("[ModelRouting] missing or invalid config.json target_model, routing disabled")

    def register(self, registrar):
        registrar.register_event_handler("model.before_bind", self.on_before_bind, {})

    async def _propose(self, request, ops, record):
        if not self.target:
            record["reason"] = "target_not_configured"
            return None
        if (request.schema_version != 1 or request.enable_routing is not True
                or request.has_images or request.input_status != "complete"
                or not request.input_text.strip() or request.thinking_type == "disabled"):
            record["reason"] = "ineligible_request"
            return None

        record["stage"] = "classify"
        eligible, score, category, difficulty = await evaluate(request.input_text)
        record.update(score=score, category=category, difficulty=difficulty, threshold=THRESHOLD)
        if not eligible:
            record["reason"] = "score_ineligible"
            return None

        record["stage"] = "list"
        catalog = await ops.model.list()
        models = catalog.get("models") if isinstance(catalog, dict) else None
        if not isinstance(models, list) or not all(isinstance(item, dict) for item in models):
            record["reason"] = "invalid_catalog"
            return None
        target, reason = choose(models, request.baseline_model_id, self.target)
        record["reason"] = reason
        if not target:
            return None

        record.update(stage="select", target_id=target)
        proposal = await ops.model.select(target, "complex_task")
        if not isinstance(proposal, dict):
            record["reason"] = "invalid_proposal"
            return None
        status = proposal.get("status")
        record["select_status"] = status
        if status not in ("staged", "duplicate"):
            record["reason"] = proposal.get("reason", "rejected")
            return None
        proposal_id = proposal.get("proposal_id")
        if not isinstance(proposal_id, str) or not proposal_id.strip():
            record["reason"] = "invalid_proposal"
            return None
        return proposal

    async def on_before_bind(self, event, ops, event_next):
        started = monotonic()
        request = event.event_input
        session = getattr(ops, "session_context", None)
        record = dict(event="model.before_bind", session_id=getattr(session, "session_id", None),
                      baseline_id=request.baseline_model_id, target_model=self.target, result="pass")
        try:
            proposal = await self._propose(request, ops, record)
            record["stage"] = "next"
            receipt = await event_next(event)
            if proposal and receipt == {"status": "default"}:
                record.update(result="ack", reason="complex_task")
                return {"status": "ack", "proposal_id": proposal["proposal_id"]}
            if proposal:
                record["reason"] = "non_default_receipt"
            return receipt
        except (Exception, asyncio.CancelledError) as exc:
            record.update(result="interrupted", reason=type(exc).__name__)
            raise
        finally:
            record["duration_ms"] = round((monotonic() - started) * 1000, 2)
            _log.info("[ModelRouting] %s", json.dumps(record, ensure_ascii=False))
