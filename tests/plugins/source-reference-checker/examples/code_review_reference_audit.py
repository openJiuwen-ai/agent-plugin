"""Offline engine demo: code review reference integrity audit.

NOTE: This script invokes ``reference_engine.verify_source_references`` directly
for deterministic offline demonstration. It does NOT claim to be a live
JiuwenSwarm host session.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ENGINE_DIR = (
    Path(__file__).resolve().parents[4]
    / "plugins"
    / "source-reference-checker"
    / "tools"
)
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from reference_engine import verify_source_references


def run_demo() -> dict:
    sources = [
        {
            "id": "service/payment.py",
            "format": "code",
            "text": (
                "def charge(amount: int) -> str:\n"
                "    # Added idempotency guard\n"
                "    if amount <= 0:\n"
                "        return 'invalid'\n"
                "    if amount > 10_000:\n"
                "        return 'review'\n"
                "    return 'ok'\n"
                "\n"
                "def refund(amount: int) -> str:\n"
                "    if amount <= 0:\n"
                "        return 'invalid'\n"
                "    return 'refunded'\n"
            ),
        }
    ]
    references = [
        {
            "ref_id": "CR-1",
            "source_id": "service/payment.py",
            "quote": "return 'ok'",
            "location": {"start_line": 7, "end_line": 7},
            "label": "Nominal return branch",
        },
        {
            "ref_id": "CR-2",
            "source_id": "service/payment.py",
            "quote": "if amount > 10_000:",
            "location": {"start_line": 4, "end_line": 4},
            "label": "Review comment with drifted line number",
        },
        {
            "ref_id": "CR-3",
            "source_id": "service/payment.py",
            "quote": "return 'invalid'",
            "location": {"start_line": 1, "end_line": 12},
            "label": "Ambiguous quote repeated in charge() and refund()",
        },
        {
            "ref_id": "CR-4",
            "source_id": "service/payment.py",
            "quote": "raise ValueError('negative')",
            "location": {"start_line": 3, "end_line": 4},
            "label": "Hallucinated exception quote",
        },
    ]
    return verify_source_references(sources, references)


if __name__ == "__main__":
    print(json.dumps(run_demo(), ensure_ascii=False, indent=2))
