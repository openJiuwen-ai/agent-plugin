from __future__ import annotations

import importlib.util
from pathlib import Path

EXAMPLES_DIR = Path(__file__).resolve().parent / "examples"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_code_review_offline_example():
    mod = _load_module(
        "code_review_reference_audit",
        EXAMPLES_DIR / "code_review_reference_audit.py",
    )
    report = mod.run_demo()
    by_id = {r["ref_id"]: r for r in report["results"]}
    assert report["semantic_support"] == "not_evaluated"
    assert report["source_authenticity"] == "not_verified"
    assert by_id["CR-1"]["status"] == "exact"
    assert by_id["CR-2"]["status"] == "relocated"
    assert by_id["CR-2"]["line_delta"] == 1
    assert by_id["CR-3"]["status"] == "ambiguous"
    assert by_id["CR-4"]["status"] == "mismatch"


def test_synthetic_report_offline_example():
    mod = _load_module(
        "synthetic_report_reference_audit",
        EXAMPLES_DIR / "synthetic_report_reference_audit.py",
    )
    report = mod.run_demo()
    by_id = {r["ref_id"]: r for r in report["results"]}
    assert by_id["PP-1"]["status"] == "exact"
    assert by_id["PP-2"]["status"] == "location_only"
    assert by_id["PP-3"]["status"] == "out_of_range"
    assert by_id["PP-3"]["suggestion"]["kind"] == "unique_exact_match"
    assert by_id["PP-3"]["suggestion"]["location"]["start_line"] == 3
    assert by_id["PP-4"]["status"] == "missing_source"
    assert report["summary"]["metrics"]["overall_match_rate"]["numerator"] == 1
    assert report["summary"]["metrics"]["overall_match_rate"]["denominator"] == 4
