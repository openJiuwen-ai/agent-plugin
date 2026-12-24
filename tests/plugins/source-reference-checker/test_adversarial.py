from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

PLUGIN_DIR = (
    Path(__file__).resolve().parents[3] / "plugins" / "source-reference-checker"
)
ENGINE_DIR = PLUGIN_DIR / "tools"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import reference_engine
from reference_engine import (
    MAX_CANDIDATE_SCAN,
    MAX_QUOTE_CHARS,
    MAX_REFERENCES,
    MAX_SOURCE_CHARS,
    MAX_SOURCES,
    MAX_TOTAL_QUOTE_CHARS,
    MAX_TOTAL_SOURCE_CHARS,
    verify_source_references,
)


def _by_id(report: dict) -> dict[str, dict]:
    return {item["ref_id"]: item for item in report["results"]}


def test_python_indentation_change_not_masked_by_defaults():
    src = "if authorized:\n    delete_record()\nwrite_log()\n"
    cited = "if authorized:\n    delete_record()\n    write_log()"
    report = verify_source_references(
        sources=[{"id": "auth.py", "text": src, "format": "code"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "auth.py",
                "quote": cited,
                "location": {"start_line": 1, "end_line": 3},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "mismatch"


def test_string_literal_space_change_not_masked_by_defaults():
    src = 'label = "hello  world"\n'
    cited = 'label = "hello world"'
    report = verify_source_references(
        sources=[{"id": "cfg.py", "text": src, "format": "code"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "cfg.py",
                "quote": cited,
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "mismatch"


def test_case_difference_always_mismatch():
    report = verify_source_references(
        sources=[{"id": "s", "text": "Enabled = True\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "enabled = true",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "mismatch"


def test_overlapping_substring_counts_both_hits():
    report = verify_source_references(
        sources=[{"id": "s", "text": "aaa\n"}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "aa"}],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "ambiguous"
    assert item["candidate_count"] == 2
    assert [c["start_col"] for c in item["candidates"]] == [1, 2]


def test_duplicate_hits_inside_declared_slice_is_ambiguous():
    src = "def f():\n    x = 1\n    x = 1\n    return x\n"
    report = verify_source_references(
        sources=[{"id": "s.py", "text": src, "format": "code"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s.py",
                "quote": "x = 1",
                "location": {"start_line": 1, "end_line": 4},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "ambiguous"
    assert item["candidate_count"] == 2


def test_mixed_crlf_cr_lf_and_disable_line_ending_norm():
    src = "a\r\nb\rc\n"
    r_on = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "a\nb\nc",
                "location": {"start_line": 1, "end_line": 3},
            }
        ],
    )
    assert _by_id(r_on)["R1"]["status"] == "normalized_match"
    assert _by_id(r_on)["R1"]["normalizations_applied"] == ["line_endings"]

    r_off = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "a\nb\nc",
                "location": {"start_line": 1, "end_line": 3},
            }
        ],
        options={"normalize_line_endings": False},
    )
    assert _by_id(r_off)["R1"]["status"] == "mismatch"


def test_blank_quote_rejected_as_unsupported():
    report = verify_source_references(
        sources=[{"id": "s", "text": "a   b\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "   ",
                "location": {"start_line": 1, "end_line": 1},
            },
            {"ref_id": "R2", "source_id": "s", "quote": "\t\n"},
        ],
    )
    res = _by_id(report)
    assert res["R1"]["status"] == "unsupported"
    assert res["R1"]["reason_code"] == "blank_quote"
    assert res["R2"]["status"] == "unsupported"
    assert res["R2"]["reason_code"] == "blank_quote"


def test_path_string_spoofing_never_reads_disk():
    real_path = str((PLUGIN_DIR / "manifest.json").resolve())
    report = verify_source_references(
        sources=[{"id": real_path, "text": "not manifest content\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": real_path,
                "quote": "source-reference-checker",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "mismatch"


def test_out_of_range_preserves_status_with_unique_suggestion():
    src = "\n".join(f"line {i}" for i in range(1, 55)) + "\n"
    src = src.replace("line 30", "UNIQUE_REFACTORED_LINE")
    report = verify_source_references(
        sources=[{"id": "s.py", "text": src, "format": "code"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s.py",
                "quote": "UNIQUE_REFACTORED_LINE",
                "location": {"start_line": 120, "end_line": 120},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "out_of_range"
    assert item["matched_location"] is None
    assert item["suggestion"]["kind"] == "unique_exact_match"
    assert item["suggestion"]["location"]["start_line"] == 30
    assert report["summary"]["metrics"]["overall_match_rate"]["numerator"] == 0


def test_out_of_range_with_multiple_matches_returns_ambiguous_suggestion():
    src = "dup\nother\ndup\n"
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "dup",
                "location": {"start_line": 10, "end_line": 10},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "out_of_range"
    assert item["suggestion"]["kind"] == "ambiguous_candidates"
    assert item["suggestion"]["candidate_count"] == 2


def test_metrics_cannot_be_gamed_by_99_missing_sources():
    refs = [
        {
            "ref_id": f"M{i}",
            "source_id": "missing",
            "quote": "x",
            "location": {"start_line": 1, "end_line": 1},
        }
        for i in range(99)
    ]
    refs.append(
        {
            "ref_id": "OK",
            "source_id": "real",
            "quote": "x",
            "location": {"start_line": 1, "end_line": 1},
        }
    )
    report = verify_source_references(
        sources=[{"id": "real", "text": "x\n"}],
        references=refs,
    )
    m = report["summary"]["metrics"]
    assert m["overall_exact_rate"]["value"] == 0.01
    assert m["overall_match_rate"]["value"] == 0.01
    assert m["anchored_quote_match_rate"]["value"] == 0.01
    assert m["source_coverage_rate"]["value"] == 0.01


def test_input_hard_limits_rejected():
    assert (
        verify_source_references(
            [{"id": f"s{i}", "text": "x"} for i in range(MAX_SOURCES + 1)],
            [{"ref_id": "R1", "source_id": "s0"}],
        )["error_code"]
        == "INPUT_LIMIT_EXCEEDED"
    )
    assert (
        verify_source_references(
            [{"id": "s0", "text": "x"}],
            [{"ref_id": f"R{i}", "source_id": "s0"} for i in range(MAX_REFERENCES + 1)],
        )["error_code"]
        == "INPUT_LIMIT_EXCEEDED"
    )
    assert (
        verify_source_references(
            [{"id": "s0", "text": "x" * (MAX_SOURCE_CHARS + 1)}],
            [{"ref_id": "R1", "source_id": "s0"}],
        )["error_code"]
        == "INPUT_LIMIT_EXCEEDED"
    )
    big_sources = [
        {"id": f"s{i}", "text": "x" * MAX_SOURCE_CHARS}
        for i in range((MAX_TOTAL_SOURCE_CHARS // MAX_SOURCE_CHARS) + 1)
    ]
    assert (
        verify_source_references(big_sources, [{"ref_id": "R1", "source_id": "s0"}])[
            "error_code"
        ]
        == "INPUT_LIMIT_EXCEEDED"
    )
    assert (
        verify_source_references(
            [{"id": "s0", "text": "x"}],
            [{"ref_id": "R1", "source_id": "s0", "quote": "q" * (MAX_QUOTE_CHARS + 1)}],
        )["error_code"]
        == "INPUT_LIMIT_EXCEEDED"
    )
    too_many_quotes = [
        {"ref_id": f"R{i}", "source_id": "s0", "quote": "q" * MAX_QUOTE_CHARS}
        for i in range((MAX_TOTAL_QUOTE_CHARS // MAX_QUOTE_CHARS) + 1)
    ]
    assert (
        verify_source_references([{"id": "s0", "text": "x"}], too_many_quotes)["error_code"]
        == "INPUT_LIMIT_EXCEEDED"
    )
    assert (
        verify_source_references(
            [{"id": "s0", "text": "x"}],
            [{"ref_id": "R1", "source_id": "s0"}],
            options={"max_ambiguous_candidates": 11},
        )["error_code"]
        == "INVALID_OPTIONS"
    )


def test_candidate_scan_cap_boundary_50_vs_51():
    # Exactly 50 occurrences: hits cap at 50 and marks candidate_count_capped=True.
    src_50 = "dup\n" * MAX_CANDIDATE_SCAN
    r50 = verify_source_references(
        sources=[{"id": "s", "text": src_50}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "dup"}],
        options={"max_ambiguous_candidates": 5},
    )
    i50 = r50["results"][0]
    assert i50["status"] == "ambiguous"
    assert i50["candidate_count"] == MAX_CANDIDATE_SCAN
    assert len(i50["candidates"]) == 5
    assert i50["candidate_count_capped"] is True
    assert r50["warnings"]

    src_51 = "dup\n" * (MAX_CANDIDATE_SCAN + 1)
    r51 = verify_source_references(
        sources=[{"id": "s", "text": src_51}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "dup"}],
        options={"max_ambiguous_candidates": 10},
    )
    i51 = r51["results"][0]
    assert i51["status"] == "ambiguous"
    assert i51["candidate_count"] == MAX_CANDIDATE_SCAN
    assert len(i51["candidates"]) == 10
    assert i51["candidate_count_capped"] is True


def test_scan_budget_exhausted_never_claims_unique_located(monkeypatch: pytest.MonkeyPatch):
    # Source has NEEDLE at offset 10 AND again at offset 900.
    # Budget only covers first 300 chars -> must NOT return 'located' (false unique)!
    src = ("x" * 10) + "NEEDLE" + ("x" * 884) + "NEEDLE" + ("x" * 50)
    monkeypatch.setattr(reference_engine, "MAX_TOTAL_SCAN_CHARS", 300)
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "NEEDLE"}],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "unsupported"
    assert item["reason_code"] == "scan_budget_exhausted"
    assert item["matched_location"] is None
    assert report["input_stats"]["scan_budget_exhausted"] is True


def test_scan_budget_exhausted_in_out_of_range_suggestion(monkeypatch: pytest.MonkeyPatch):
    src = ("y" * 10) + "NEEDLE" + ("y" * 500) + "NEEDLE" + "\n"
    monkeypatch.setattr(reference_engine, "MAX_TOTAL_SCAN_CHARS", 200)
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "NEEDLE",
                "location": {"start_line": 99, "end_line": 99},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "out_of_range"
    assert item["suggestion"]["kind"] == "scan_budget_exhausted"


def test_worst_case_200_misses_and_similar_prefixes_performance():
    block = ("prefix_" * 10 + "A\n") * 1000  # ~72KB
    refs_miss = [
        {"ref_id": f"M{i}", "source_id": "s", "quote": "prefix_" * 10 + f"Z{i}"}
        for i in range(MAX_REFERENCES)
    ]
    t0 = time.perf_counter()
    report = verify_source_references(
        sources=[{"id": "s", "text": block}],
        references=refs_miss,
    )
    elapsed = time.perf_counter() - t0
    assert report["success"] is True
    assert report["summary"]["status_counts"]["mismatch"] == MAX_REFERENCES
    assert elapsed < 3.0


def test_heavy_overlapping_matches_capped_fast():
    src = "a" * 5000
    t0 = time.perf_counter()
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "aa"}],
    )
    elapsed = time.perf_counter() - t0
    item = report["results"][0]
    assert item["status"] == "ambiguous"
    assert item["candidate_count"] == MAX_CANDIDATE_SCAN
    assert item["candidate_count_capped"] is True
    assert elapsed < 1.0


def test_repeated_normalized_lookups_reuse_cache():
    src = ("  alpha   beta\n" * 500) + "  target   value\n"
    refs = [
        {"ref_id": f"R{i}", "source_id": "s", "quote": "target value"}
        for i in range(50)
    ]
    idx = reference_engine.SourceIndex("s", src, "plain_text")
    v1 = idx.get_normalized_view(norm_le=True, norm_ws=True, norm_nfc=False)
    v2 = idx.get_normalized_view(norm_le=True, norm_ws=True, norm_nfc=False)
    assert v1 is v2

    t0 = time.perf_counter()
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=refs,
        options={"normalize_whitespace": True},
    )
    elapsed = time.perf_counter() - t0
    assert report["summary"]["status_counts"]["located"] == 50
    assert elapsed < 1.0


def test_zero_unsafe_patterns_and_manifest_invariants():
    engine_text = (ENGINE_DIR / "reference_engine.py").read_text(encoding="utf-8")
    tool_text = (ENGINE_DIR / "verify_source_references_tool.py").read_text(encoding="utf-8")
    for bad in ("Path.cwd(", "os.getcwd(", "artifact_root", "output_root", "workspace_root", "base_output_dir", "absolute_path", "eval(", "exec("):
        assert bad not in engine_text, f"Forbidden token {bad!r} in reference_engine.py"
        assert bad not in tool_text, f"Forbidden token {bad!r} in verify_source_references_tool.py"

    manifest = json.loads((PLUGIN_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["id"] == "source-reference-checker"
    assert manifest["default_init_input"] == manifest["quick_inputs"][0]
    assert "rails" not in manifest
    for forbidden in ("persona", "agent_card", "model", "subagents", "memories", "rubrics", "mcps"):
        assert forbidden not in manifest
