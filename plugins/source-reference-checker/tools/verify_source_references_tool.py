# Copyright (c) 2026 openJiuwen Community Contributors. All rights reserved.

"""openJiuwen Tool adapter for deterministic source reference verification.

Pure verification logic lives in ``reference_engine.py`` (stdlib-only) and is
bound at module import time so it remains available after ``hot_load_worker.py``
cleans up temporary ``sys.path`` / ``sys.modules`` entries.
"""

from __future__ import annotations

from typing import Any

from openjiuwen.core.foundation.tool import Tool, ToolCard
from .reference_engine import verify_source_references


class VerifySourceReferencesTool(Tool):
    """Verify quotes and line spans deterministically against caller-supplied sources."""

    def __init__(self) -> None:
        super().__init__(
            ToolCard(
                id="verify_source_references",
                name="verify_source_references",
                description=(
                    "Deterministic L1-L3 source reference integrity checker. "
                    "Accepts caller-supplied sources [{id, text, format?}] and references "
                    "[{ref_id, source_id, quote?, location?}]. Returns 10 explicit statuses "
                    "(exact, normalized_match, relocated, located, ambiguous, mismatch, "
                    "out_of_range, missing_source, location_only, unsupported), denominator-explicit "
                    "metrics, semantic_support='not_evaluated', and source_authenticity='not_verified'. "
                    "No disk I/O, no network calls, no LLM calls."
                ),
                input_params={
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "sources": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 50,
                            "description": "Explicit source texts supplied by the caller (no local file paths).",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "id": {"type": "string", "minLength": 1, "maxLength": 256},
                                    "text": {"type": "string", "maxLength": 250000},
                                    "format": {
                                        "type": "string",
                                        "enum": ["plain_text", "markdown", "code", "binary", "unsupported"],
                                        "default": "plain_text",
                                    },
                                },
                                "required": ["id", "text"],
                            },
                        },
                        "references": {
                            "type": "array",
                            "minItems": 1,
                            "maxItems": 200,
                            "description": "Reference claims to check against sources.",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "ref_id": {"type": "string", "minLength": 1, "maxLength": 128},
                                    "source_id": {"type": "string", "minLength": 1, "maxLength": 256},
                                    "quote": {"type": ["string", "null"], "maxLength": 10000},
                                    "location": {
                                        "type": ["object", "null"],
                                        "additionalProperties": False,
                                        "properties": {
                                            "kind": {
                                                "type": "string",
                                                "enum": ["line_span", "page", "timestamp", "bbox", "other"],
                                                "default": "line_span",
                                            },
                                            "start_line": {"type": "integer", "minimum": 1},
                                            "end_line": {"type": "integer", "minimum": 1},
                                            "start_col": {"type": ["integer", "null"], "minimum": 1},
                                            "end_col": {"type": ["integer", "null"], "minimum": 1},
                                            "section": {"type": ["string", "null"], "maxLength": 256},
                                        },
                                    },
                                    "label": {"type": ["string", "null"], "maxLength": 256},
                                },
                                "required": ["ref_id", "source_id"],
                            },
                        },
                        "options": {
                            "type": "object",
                            "additionalProperties": False,
                            "description": "Optional deterministic controls (code-safe strict defaults).",
                            "properties": {
                                "normalize_line_endings": {"type": "boolean", "default": True},
                                "normalize_whitespace": {"type": "boolean", "default": False},
                                "normalize_unicode_nfc": {"type": "boolean", "default": False},
                                "allow_relocation": {"type": "boolean", "default": True},
                                "max_ambiguous_candidates": {
                                    "type": "integer",
                                    "minimum": 1,
                                    "maximum": 10,
                                    "default": 10,
                                },
                                "include_excerpt_preview": {"type": "boolean", "default": False},
                                "preview_max_chars": {
                                    "type": "integer",
                                    "minimum": 0,
                                    "maximum": 400,
                                    "default": 160,
                                },
                            },
                        },
                    },
                    "required": ["sources", "references"],
                },
            )
        )

    async def invoke(self, inputs: Any, **kwargs: Any) -> dict[str, Any]:
        if isinstance(inputs, dict):
            sources = inputs.get("sources")
            references = inputs.get("references")
            options = inputs.get("options")
        else:
            sources = getattr(inputs, "sources", None)
            references = getattr(inputs, "references", None)
            options = getattr(inputs, "options", None)
        return verify_source_references(sources, references, options)

    async def stream(self, inputs: Any, **kwargs: Any):
        yield await self.invoke(inputs, **kwargs)
