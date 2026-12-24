from __future__ import annotations

import sys
from pathlib import Path

ENGINE_DIR = (
    Path(__file__).resolve().parents[3]
    / "plugins"
    / "source-reference-checker"
    / "tools"
)
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from reference_engine import (
    ALL_STATUSES,
    SEMANTIC_SUPPORT,
    SOURCE_AUTHENTICITY,
    VERIFICATION_SCOPE,
    SourceIndex,
    verify_source_references,
)


def _by_id(report: dict) -> dict[str, dict]:
    return {item["ref_id"]: item for item in report["results"]}


def test_top_level_honesty_contract():
    report = verify_source_references(
        sources=[{"id": "a.txt", "text": "hello world\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "a.txt",
                "quote": "hello",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert report["success"] is True
    assert report["verification_scope"] == VERIFICATION_SCOPE == "reference_integrity"
    assert report["semantic_support"] == SEMANTIC_SUPPORT == "not_evaluated"
    assert report["source_authenticity"] == SOURCE_AUTHENTICITY == "not_verified"
    assert set(report["summary"]["status_counts"].keys()) == set(ALL_STATUSES)
    assert report["results"][0]["semantic_support"] == "not_evaluated"


def test_exact_single_line_and_column_span():
    src = "alpha beta gamma\nsecond line\n"
    report = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "beta",
                "location": {"start_line": 1, "end_line": 1, "start_col": 7, "end_col": 10},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "exact"
    assert item["match_layer"] == "L1_exact"
    assert item["line_delta"] == 0
    assert item["matched_location"] == {
        "start_line": 1,
        "end_line": 1,
        "start_col": 7,
        "end_col": 10,
    }


def test_multiline_span_allows_end_col_less_than_start_col():
    src = "01234567890123456789END\nmiddle line\n12345rest\n"
    report = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "END\nmiddle line\n12345",
                "location": {"start_line": 1, "end_line": 3, "start_col": 21, "end_col": 5},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "exact"
    assert item["matched_location"] == {
        "start_line": 1,
        "end_line": 3,
        "start_col": 21,
        "end_col": 5,
    }


def test_same_line_reversed_columns_unsupported():
    report = verify_source_references(
        sources=[{"id": "s1", "text": "abcdef\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "cd",
                "location": {"start_line": 1, "end_line": 1, "start_col": 4, "end_col": 2},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "unsupported"
    assert item["reason_code"] == "invalid_column_span"


def test_incomplete_column_span_unsupported():
    report = verify_source_references(
        sources=[{"id": "s1", "text": "abcdef\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "ab",
                "location": {"start_line": 1, "end_line": 1, "start_col": 1},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "unsupported"
    assert _by_id(report)["R1"]["reason_code"] == "incomplete_column_span"


def test_empty_file_has_zero_lines():
    idx = SourceIndex("empty", "", "plain_text")
    assert idx.line_count == 0
    report = verify_source_references(
        sources=[{"id": "empty", "text": ""}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "empty",
                "quote": "x",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "out_of_range"


def test_trailing_eof_newline_does_not_create_extra_line():
    idx1 = SourceIndex("s1", "a\n", "plain_text")
    idx2 = SourceIndex("s2", "a\n\n", "plain_text")
    assert idx1.line_count == 1
    assert idx2.line_count == 2
    assert idx2.lines[1].content == ""
    assert idx2.lines[1].raw_len == 1  # holds its own '\n'

    report = verify_source_references(
        sources=[{"id": "s1", "text": "a\n"}, {"id": "s2", "text": "a\n\n"}],
        references=[
            {"ref_id": "R1", "source_id": "s1", "location": {"start_line": 2, "end_line": 2}},
            {
                "ref_id": "R2",
                "source_id": "s2",
                "location": {"start_line": 2, "end_line": 2, "start_col": 1, "end_col": 1},
            },
            {
                "ref_id": "R3",
                "source_id": "s2",
                "location": {"start_line": 2, "end_line": 2, "start_col": 2, "end_col": 2},
            },
        ],
    )
    res = _by_id(report)
    assert res["R1"]["status"] == "out_of_range"
    # Bijective contract: line 2 col 1 is '\n' (valid), col 2 is out_of_range.
    assert res["R2"]["status"] == "location_only"
    assert res["R3"]["status"] == "out_of_range"


def test_tab_and_unicode_code_point_columns():
    src = "\t你好世界😀!\n"
    # col 1='\t', col 2='你', col 3='好', col 4='世', col 5='界', col 6='😀', col 7='!'
    report = verify_source_references(
        sources=[{"id": "u", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "u",
                "quote": "你好世界😀",
                "location": {"start_line": 1, "end_line": 1, "start_col": 2, "end_col": 6},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "exact"


def test_normalized_match_line_endings_default():
    src = "line1\r\nline2\r\n"
    report = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "line1\nline2",
                "location": {"start_line": 1, "end_line": 2},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "normalized_match"
    assert item["match_layer"] == "L2_normalized"
    assert item["normalizations_applied"] == ["line_endings"]


def test_normalized_match_whitespace_explicit_only():
    src = "    foo   bar\n    baz   qux\n"
    # Default must NOT match.
    r_strict = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "foo bar",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert _by_id(r_strict)["R1"]["status"] == "mismatch"

    # Explicit normalize_whitespace=True matches within line and maps back accurately.
    r_norm = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "foo bar",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
        options={"normalize_whitespace": True},
    )
    item = _by_id(r_norm)["R1"]
    assert item["status"] == "normalized_match"
    assert item["normalizations_applied"] == ["whitespace_collapse"]
    assert item["matched_location"] == {
        "start_line": 1,
        "end_line": 1,
        "start_col": 5,
        "end_col": 13,
    }


def test_whitespace_normalization_does_not_collapse_across_lines():
    src = "foo\nbar\n"
    report = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "foo bar",
                "location": {"start_line": 1, "end_line": 2},
            }
        ],
        options={"normalize_whitespace": True},
    )
    assert _by_id(report)["R1"]["status"] == "mismatch"


def test_normalized_match_unicode_nfc_explicit_only():
    nfd_word = "cafe\u0301"
    nfc_word = "caf\u00e9"
    src = f"drink {nfd_word} now\n"
    r_default = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": nfc_word,
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert _by_id(r_default)["R1"]["status"] == "mismatch"

    r_nfc = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": nfc_word,
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
        options={"normalize_unicode_nfc": True},
    )
    item = _by_id(r_nfc)["R1"]
    assert item["status"] == "normalized_match"
    assert item["normalizations_applied"] == ["unicode_nfc"]
    # raw "cafe\u0301" spans cols 7..11 (5 code points)
    assert item["matched_location"] == {
        "start_line": 1,
        "end_line": 1,
        "start_col": 7,
        "end_col": 11,
    }


def test_relocated_unique_match_reports_line_delta():
    src = "line1\nline2\nline3\nUNIQUE_TOKEN = 99\nline5\n"
    report = verify_source_references(
        sources=[{"id": "cfg.py", "text": src, "format": "code"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "cfg.py",
                "quote": "UNIQUE_TOKEN = 99",
                "location": {"start_line": 2, "end_line": 2},
            }
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "relocated"
    assert item["match_layer"] == "L3_relocated"
    assert item["line_delta"] == 2
    assert item["matched_location"]["start_line"] == 4


def test_located_without_declared_location():
    src = "a = 1\nb = 2\nMAX_RETRIES = 3\n"
    report = verify_source_references(
        sources=[{"id": "cfg.py", "text": src, "format": "code"}],
        references=[
            {"ref_id": "R1", "source_id": "cfg.py", "quote": "MAX_RETRIES = 3"},
        ],
    )
    item = _by_id(report)["R1"]
    assert item["status"] == "located"
    assert item["match_layer"] == "L3_located"
    assert item["declared_location"] is None
    assert item["line_delta"] is None
    assert item["matched_location"]["start_line"] == 3


def test_allow_relocation_false_returns_mismatch():
    src = "line1\nTARGET\n"
    report = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s1",
                "quote": "TARGET",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
        options={"allow_relocation": False},
    )
    assert _by_id(report)["R1"]["status"] == "mismatch"


def test_ambiguous_relocation_and_unanchored_ambiguity():
    src = "return None\nprint(1)\nreturn None\n"
    report = verify_source_references(
        sources=[{"id": "s1", "text": src}],
        references=[
            {"ref_id": "R1", "source_id": "s1", "quote": "return None"},
            {
                "ref_id": "R2",
                "source_id": "s1",
                "quote": "return None",
                "location": {"start_line": 2, "end_line": 2},
            },
        ],
    )
    res = _by_id(report)
    assert res["R1"]["status"] == "ambiguous"
    assert res["R1"]["candidate_count"] == 2
    assert res["R1"]["matched_location"] is None
    assert [c["start_line"] for c in res["R1"]["candidates"]] == [1, 3]
    assert res["R2"]["status"] == "ambiguous"
    assert res["R2"]["candidate_count"] == 2


def test_missing_source_and_location_only():
    report = verify_source_references(
        sources=[{"id": "doc.md", "text": "# Title\nBody\n", "format": "markdown"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "missing.md",
                "quote": "something",
                "location": {"start_line": 1, "end_line": 1},
            },
            {
                "ref_id": "R2",
                "source_id": "doc.md",
                "location": {"start_line": 2, "end_line": 2},
            },
            {
                "ref_id": "R3",
                "source_id": "doc.md",
                "location": {"start_line": 9, "end_line": 9},
            },
        ],
    )
    res = _by_id(report)
    assert res["R1"]["status"] == "missing_source"
    assert res["R2"]["status"] == "location_only"
    assert res["R3"]["status"] == "out_of_range"


def test_unsupported_source_format_and_location_kind():
    report = verify_source_references(
        sources=[
            {"id": "img.png", "text": "opaque", "format": "binary"},
            {"id": "doc.txt", "text": "hello\n", "format": "plain_text"},
        ],
        references=[
            {
                "ref_id": "R1",
                "source_id": "img.png",
                "quote": "opaque",
                "location": {"start_line": 1, "end_line": 1},
            },
            {
                "ref_id": "R2",
                "source_id": "doc.txt",
                "quote": "hello",
                "location": {"kind": "page", "start_line": 1, "end_line": 1},
            },
            {"ref_id": "R3", "source_id": "doc.txt"},
        ],
    )
    res = _by_id(report)
    assert res["R1"]["status"] == "unsupported"
    assert res["R1"]["reason_code"] == "unsupported_source_format"
    assert res["R2"]["status"] == "unsupported"
    assert res["R2"]["reason_code"] == "unsupported_location_kind"
    assert res["R3"]["status"] == "unsupported"
    assert res["R3"]["reason_code"] == "missing_quote_and_location"


def test_metrics_all_six_denominators_and_null_on_zero():
    src = "alpha\nbeta\ngamma\nbeta\n"
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {"ref_id": "R1", "source_id": "s", "quote": "alpha", "location": {"start_line": 1, "end_line": 1}},
            {"ref_id": "R2", "source_id": "s", "quote": "gamma", "location": {"start_line": 1, "end_line": 1}},
            {"ref_id": "R3", "source_id": "s", "quote": "beta"},
            {"ref_id": "R4", "source_id": "missing", "quote": "alpha", "location": {"start_line": 1, "end_line": 1}},
            {"ref_id": "R5", "source_id": "s", "location": {"start_line": 2, "end_line": 2}},
        ],
    )
    m = report["summary"]["metrics"]
    assert m["overall_exact_rate"]["numerator"] == 1
    assert m["overall_exact_rate"]["denominator"] == 5
    assert m["overall_match_rate"]["numerator"] == 2  # exact + relocated
    assert m["overall_match_rate"]["denominator"] == 5
    assert m["anchored_quote_match_rate"]["numerator"] == 1
    assert m["anchored_quote_match_rate"]["denominator"] == 3  # R1, R2, R4
    assert m["source_coverage_rate"]["numerator"] == 4
    assert m["source_coverage_rate"]["denominator"] == 5
    assert m["quote_coverage_rate"]["numerator"] == 4
    assert m["quote_coverage_rate"]["denominator"] == 5
    assert m["unverifiable_rate"]["numerator"] == 1  # R5 location_only
    assert m["unverifiable_rate"]["denominator"] == 5

    # Zero denominator for anchored_quote_match_rate -> value is None
    r_zero = verify_source_references(
        sources=[{"id": "s", "text": "alpha\n"}],
        references=[{"ref_id": "R1", "source_id": "s", "location": {"start_line": 1, "end_line": 1}}],
    )
    assert r_zero["summary"]["metrics"]["anchored_quote_match_rate"]["denominator"] == 0
    assert r_zero["summary"]["metrics"]["anchored_quote_match_rate"]["value"] is None


def test_excerpt_preview_and_truncation():
    src = "0123456789ABCDEFGHIJKLMNOPQRST\n"
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "0123456789ABCDEFGHIJ",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
        options={"include_excerpt_preview": True, "preview_max_chars": 10},
    )
    assert report["results"][0]["status"] == "exact"
    assert report["results"][0]["excerpt_preview"] == "0123456789..."


def test_explicit_trailing_newline_in_line_span_quote():
    src = "alpha\nbeta\n"
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "alpha\n",
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
    )
    assert _by_id(report)["R1"]["status"] == "exact"


def test_error_envelopes_for_invalid_inputs_and_removed_case_sensitive():
    assert verify_source_references([], [{"ref_id": "R1", "source_id": "s"}])["error_code"] == "INVALID_SOURCES"
    assert verify_source_references([{"id": "s", "text": "x"}], [])["error_code"] == "INVALID_REFERENCES"
    assert (
        verify_source_references(
            [{"id": "s", "text": "a"}, {"id": "s", "text": "b"}],
            [{"ref_id": "R1", "source_id": "s"}],
        )["error_code"]
        == "DUPLICATE_SOURCE_ID"
    )
    assert (
        verify_source_references(
            [{"id": "s", "text": "a"}],
            [{"ref_id": "R1", "source_id": "s"}, {"ref_id": "R1", "source_id": "s"}],
        )["error_code"]
        == "DUPLICATE_REF_ID"
    )
    res = verify_source_references(
        sources=[{"id": "s", "text": "Hello\n"}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "hello"}],
        options={"case_sensitive": False},
    )
    assert res["success"] is False
    assert res["error_code"] == "UNSUPPORTED_OPTION"


def test_invalid_line_bounds_and_non_integer_bool():
    report = verify_source_references(
        sources=[{"id": "s", "text": "a\nb\n"}],
        references=[
            {"ref_id": "R1", "source_id": "s", "location": {"start_line": 0, "end_line": 1}},
            {"ref_id": "R2", "source_id": "s", "location": {"start_line": 2, "end_line": 1}},
            {"ref_id": "R3", "source_id": "s", "location": {"start_line": True, "end_line": 1}},
        ],
    )
    res = _by_id(report)
    assert res["R1"]["status"] == "unsupported"
    assert res["R2"]["status"] == "unsupported"
    assert res["R3"]["status"] == "unsupported"
