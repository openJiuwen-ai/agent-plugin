"""Offline engine demo: synthetic research report reference audit.

NOTE: This script invokes ``reference_engine.verify_source_references`` directly
using synthetic materials. It does NOT verify source authenticity or semantic
entailment, and does NOT claim to be a live JiuwenSwarm or ProofPilot runtime run.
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
            "id": "synthetic_report_A.md",
            "format": "markdown",
            "text": (
                "# Pilot Benchmark Notes (Synthetic)\n"
                "Sample size: 42 synthetic tasks.\n"
                "All tasks ran offline without network access.\n"
            ),
        }
    ]
    references = [
        {
            "ref_id": "PP-1",
            "source_id": "synthetic_report_A.md",
            "quote": "Sample size: 42 synthetic tasks.",
            "location": {"start_line": 2, "end_line": 2},
        },
        {
            "ref_id": "PP-2",
            "source_id": "synthetic_report_A.md",
            "location": {"start_line": 3, "end_line": 3},
            "label": "Location-only citation (no quote text provided)",
        },
        {
            "ref_id": "PP-3",
            "source_id": "synthetic_report_A.md",
            "quote": "All tasks ran offline without network access.",
            "location": {"start_line": 25, "end_line": 25},
            "label": "Out-of-range citation with relocation suggestion",
        },
        {
            "ref_id": "PP-4",
            "source_id": "missing_appendix_B.md",
            "quote": "Appendix figure",
            "location": {"start_line": 1, "end_line": 1},
        },
    ]
    return verify_source_references(sources, references)


if __name__ == "__main__":
    print(json.dumps(run_demo(), ensure_ascii=False, indent=2))
