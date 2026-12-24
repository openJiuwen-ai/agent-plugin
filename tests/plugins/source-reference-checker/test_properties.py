"""Property-based & round-2 adversarial regression tests for reference_engine."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ENGINE_DIR = (
    Path(__file__).resolve().parents[3]
    / "plugins"
    / "source-reference-checker"
    / "tools"
)
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import reference_engine
from reference_engine import (
    MAX_SOURCE_CHARS,
    MAX_TOTAL_SCAN_CHARS,
    SourceIndex,
    _detect_normalizations_applied,
    _normalize_text_simple,
    verify_source_references,
)


# ---------------------------------------------------------------------------
# Property 1: Any returned matched_location or declared_location round-trips
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("source_text", "quote", "expected_first", "expected_recheck"),
    [
        ("a\n", "a\n", "located", "exact"),
        ("A\r\nB", "A\n", "located", "normalized_match"),
        ("A\r\nB", "\nB", "located", "exact"),
        ("a\r\n", "a\r", "located", "exact"),
        ("first\r\nsecond\r\nthird", "first\nsecond", "located", "normalized_match"),
        ("alpha\n\nbeta\n", "alpha\n", "located", "exact"),
        ("01234567890123456789END\nmid\n12345rest\n", "END\nmid\n12345", "located", "exact"),
    ],
)
def test_property_returned_coordinates_round_trip(
    source_text: str,
    quote: str,
    expected_first: str,
    expected_recheck: str,
):
    first = verify_source_references(
        sources=[{"id": "s", "text": source_text}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": quote}],
    )
    item1 = first["results"][0]
    assert item1["status"] == expected_first
    loc = item1["matched_location"]
    assert loc is not None

    recheck = verify_source_references(
        sources=[{"id": "s", "text": source_text}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": quote, "location": loc}],
    )
    item2 = recheck["results"][0]
    assert item2["status"] == expected_recheck
    assert item2["status"] in {"exact", "normalized_match"}


def test_property_location_only_newline_line_round_trips_without_fake_cols():
    first = verify_source_references(
        sources=[{"id": "s", "text": "\n"}],
        references=[{"ref_id": "R1", "source_id": "s", "location": {"start_line": 1, "end_line": 1}}],
    )
    item1 = first["results"][0]
    assert item1["status"] == "location_only"
    assert item1["declared_location"] == {"start_line": 1, "end_line": 1}

    recheck = verify_source_references(
        sources=[{"id": "s", "text": "\n"}],
        references=[{"ref_id": "R1", "source_id": "s", "location": item1["declared_location"]}],
    )
    assert recheck["results"][0]["status"] == "location_only"


# ---------------------------------------------------------------------------
# Property 2: NFC matches must satisfy post-match equivalence & no false flags
# ---------------------------------------------------------------------------

def test_nfc_combining_cluster_does_not_overmatch_or_fabricate_line_endings():
    report = verify_source_references(
        sources=[{"id": "s", "text": "e\u0301\u0307"}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "\u00e9"}],
        options={"normalize_unicode_nfc": True},
    )
    item = report["results"][0]
    assert item["status"] == "mismatch"
    assert "line_endings" not in item["normalizations_applied"]


def test_nfc_hangul_jamo_syllable_boundaries_and_consistency():
    # Two syllables: 가 (L+V) + 나 (L+V)
    r_jamo = verify_source_references(
        sources=[{"id": "s", "text": "\u1100\u1161\u1102\u1161"}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "가"}],
        options={"normalize_unicode_nfc": True},
    )
    item = r_jamo["results"][0]
    assert item["status"] == "located"
    assert item["matched_location"] == {
        "start_line": 1,
        "end_line": 1,
        "start_col": 1,
        "end_col": 2,
    }
    assert item["normalizations_applied"] == ["unicode_nfc"]
    # Round-trip check on returned raw span
    recheck = verify_source_references(
        sources=[{"id": "s", "text": "\u1100\u1161\u1102\u1161"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "가",
                "location": item["matched_location"],
            }
        ],
        options={"normalize_unicode_nfc": True},
    )
    assert recheck["results"][0]["status"] == "normalized_match"

    # Precomposed LV + trailing T: 가\u11a8 == 각 in BOTH unanchored and explicit-col modes.
    r_unanchored = verify_source_references(
        sources=[{"id": "s", "text": "가\u11a8"}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "각"}],
        options={"normalize_unicode_nfc": True},
    )
    r_col = verify_source_references(
        sources=[{"id": "s", "text": "가\u11a8"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "각",
                "location": {"start_line": 1, "end_line": 1, "start_col": 1, "end_col": 2},
            }
        ],
        options={"normalize_unicode_nfc": True},
    )
    assert r_unanchored["results"][0]["status"] == "located"
    assert r_unanchored["results"][0]["matched_location"] == {
        "start_line": 1,
        "end_line": 1,
        "start_col": 1,
        "end_col": 2,
    }
    assert r_col["results"][0]["status"] == "normalized_match"


def test_detect_normalizations_returns_none_when_unprovable():
    opts = reference_engine.Options(
        normalize_line_endings=True,
        normalize_whitespace=False,
        normalize_unicode_nfc=True,
    )
    assert _detect_normalizations_applied("e\u0301\u0307", "\u00e9", opts) is None


def test_nfc_indic_combining_and_false_unique_downgrade_conservatively():
    import unicodedata

    # Bengali & Tamil canonical decompositions whose combining class is 0.
    for src_text, quote_text in [("\u09c7\u09be", "\u09cb"), ("\u0bc6\u0bbe", "\u0bca")]:
        assert unicodedata.normalize("NFC", src_text) == quote_text
        # Unanchored search must downgrade to unsupported instead of false mismatch.
        r_un = verify_source_references(
            sources=[{"id": "s", "text": src_text}],
            references=[{"ref_id": "R1", "source_id": "s", "quote": quote_text}],
            options={"normalize_unicode_nfc": True},
        )
        assert r_un["results"][0]["status"] == "unsupported"
        assert r_un["results"][0]["reason_code"] == "normalization_mapping_unavailable"
        assert r_un["results"][0]["matched_location"] is None
        # Explicit column span still succeeds via direct _normalize_text_simple comparison.
        r_col = verify_source_references(
            sources=[{"id": "s", "text": src_text}],
            references=[
                {
                    "ref_id": "R1",
                    "source_id": "s",
                    "quote": quote_text,
                    "location": {"start_line": 1, "end_line": 1, "start_col": 1, "end_col": 2},
                }
            ],
            options={"normalize_unicode_nfc": True},
        )
        assert r_col["results"][0]["status"] == "normalized_match"

    # Two-line false-unique reproducer: MUST NOT claim located/relocated to line 2!
    two_line = "\u09c7\u09be café\n\u09cb cafe\u0301"
    target = "\u09cb café"
    assert unicodedata.normalize("NFC", two_line).count(target) == 2

    r_full = verify_source_references(
        sources=[{"id": "s", "text": two_line}],
        references=[{"ref_id": "F1", "source_id": "s", "quote": target}],
        options={"normalize_unicode_nfc": True},
    )
    assert r_full["results"][0]["status"] == "unsupported"
    assert r_full["results"][0]["reason_code"] == "normalization_mapping_unavailable"

    r_line1 = verify_source_references(
        sources=[{"id": "s", "text": two_line}],
        references=[
            {
                "ref_id": "L1",
                "source_id": "s",
                "quote": target,
                "location": {"start_line": 1, "end_line": 1},
            }
        ],
        options={"normalize_unicode_nfc": True},
    )
    assert r_line1["results"][0]["status"] == "unsupported"
    assert r_line1["results"][0]["reason_code"] == "normalization_mapping_unavailable"

    r_oor = verify_source_references(
        sources=[{"id": "s", "text": two_line}],
        references=[
            {
                "ref_id": "O1",
                "source_id": "s",
                "quote": target,
                "location": {"start_line": 9, "end_line": 9},
            }
        ],
        options={"normalize_unicode_nfc": True},
    )
    assert r_oor["results"][0]["status"] == "out_of_range"
    assert r_oor["results"][0]["suggestion"]["kind"] == "normalization_mapping_unavailable"

    # Explicit column spans on BOTH lines still verify cleanly as normalized_match.
    r_both_cols = verify_source_references(
        sources=[{"id": "s", "text": two_line}],
        references=[
            {
                "ref_id": "C1",
                "source_id": "s",
                "quote": target,
                "location": {"start_line": 1, "end_line": 1, "start_col": 1, "end_col": 7},
            },
            {
                "ref_id": "C2",
                "source_id": "s",
                "quote": target,
                "location": {"start_line": 2, "end_line": 2, "start_col": 1, "end_col": 7},
            },
        ],
        options={"normalize_unicode_nfc": True},
    )
    assert [r["status"] for r in r_both_cols["results"]] == ["normalized_match", "normalized_match"]


def test_unicode_full_roundtrip_nfc_no_silent_miss():
    """Enumerate all reducible NFD->NFC characters: either located accurately or safely downgraded."""
    import unicodedata

    checked = 0
    downgraded = 0
    for cp in range(sys.maxunicode + 1):
        ch = chr(cp)
        if not unicodedata.decomposition(ch):
            continue
        raw = unicodedata.normalize("NFD", ch)
        if len(raw) <= 1 or unicodedata.normalize("NFC", raw) != ch:
            continue
        checked += 1
        res = verify_source_references(
            sources=[{"id": "u", "text": raw}],
            references=[{"ref_id": "R1", "source_id": "u", "quote": ch}],
            options={"normalize_unicode_nfc": True},
        )["results"][0]
        if res["status"] == "unsupported":
            assert res["reason_code"] == "normalization_mapping_unavailable", (
                f"U+{cp:04X}: unexpected unsupported reason {res['reason_code']}"
            )
            downgraded += 1
        else:
            assert res["status"] == "located", f"U+{cp:04X}: got {res['status']}"
            assert res["matched_location"] == {
                "start_line": 1,
                "end_line": 1,
                "start_col": 1,
                "end_col": len(raw),
            }, f"U+{cp:04X}: bad span {res['matched_location']}"
    assert checked > 10_000
    assert downgraded >= 0


# ---------------------------------------------------------------------------
# Property 3: source_coverage_rate is independent of status precedence
# ---------------------------------------------------------------------------

def test_property_source_coverage_independent_of_status_precedence():
    report = verify_source_references(
        sources=[{"id": "present", "text": "hello\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "absent",
                "quote": "a",
                "location": {"kind": "page"},
            },
            {
                "ref_id": "R2",
                "source_id": "absent",
                "quote": "   ",
            },
            {
                "ref_id": "R3",
                "source_id": "absent",
            },
            {
                "ref_id": "R4",
                "source_id": "present",
                "quote": "hello",
                "location": {"start_line": 1, "end_line": 1},
            },
        ],
    )
    by_id = {r["ref_id"]: r for r in report["results"]}
    assert by_id["R1"]["status"] == "unsupported"
    assert by_id["R2"]["status"] == "unsupported"
    assert by_id["R3"]["status"] == "unsupported"
    assert by_id["R4"]["status"] == "exact"

    cov = report["summary"]["metrics"]["source_coverage_rate"]
    assert cov["numerator"] == 1
    assert cov["denominator"] == 4
    assert cov["value"] == 0.25


# ---------------------------------------------------------------------------
# Property 4: Unified budget accounting, cap disclosure, safe JSON types, cache
# ---------------------------------------------------------------------------

def test_explicit_column_span_consumes_scan_budget():
    big = "x" * MAX_SOURCE_CHARS
    refs = [
        {
            "ref_id": f"C{i}",
            "source_id": "big",
            "quote": "NO_MATCH_AT_ALL",
            "location": {"start_line": 1, "end_line": 1, "start_col": 1, "end_col": MAX_SOURCE_CHARS},
        }
        for i in range(81)
    ]
    report = verify_source_references(
        sources=[{"id": "big", "text": big}],
        references=refs,
        options={"allow_relocation": False},
    )
    assert report["input_stats"]["scan_chars_used"] > 0
    assert report["input_stats"]["scan_budget_exhausted"] is True
    assert report["summary"]["status_counts"]["unsupported"] >= 1
    assert any(r["reason_code"] == "scan_budget_exhausted" for r in report["results"])


def test_budget_truncated_ambiguity_marks_candidate_count_capped(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(reference_engine, "MAX_TOTAL_SCAN_CHARS", 5)
    report = verify_source_references(
        sources=[{"id": "s", "text": "abaxxax"}],
        references=[{"ref_id": "R1", "source_id": "s", "quote": "a"}],
    )
    item = report["results"][0]
    assert item["status"] == "ambiguous"
    assert item["candidate_count"] == 2
    assert item["candidate_count_capped"] is True
    assert report["input_stats"]["scan_budget_exhausted"] is True
    assert report["warnings"]


def test_non_hashable_location_kind_does_not_raise():
    report = verify_source_references(
        sources=[{"id": "s", "text": "x\n"}],
        references=[
            {
                "ref_id": "R1",
                "source_id": "s",
                "quote": "x",
                "location": {"kind": []},
            },
            {
                "ref_id": "R2",
                "source_id": "s",
                "quote": "x",
                "location": {"kind": {"nested": True}},
            },
        ],
    )
    assert report["success"] is True
    assert report["results"][0]["status"] == "unsupported"
    assert report["results"][0]["reason_code"] == "unsupported_location_kind"
    assert report["results"][1]["status"] == "unsupported"


def test_declared_line_range_reuses_cached_normalized_view():
    src = "alpha   beta\r\ngamma   delta\r\n"
    idx = SourceIndex("s", src, "plain_text")
    s1 = idx.get_normalized_slice(0, len(src), norm_le=True, norm_ws=True, norm_nfc=False)
    s2 = idx.get_normalized_slice(0, len(src), norm_le=True, norm_ws=True, norm_nfc=False)
    assert len(idx._norm_cache) == 1
    assert s1.text == s2.text == _normalize_text_simple(
        src, norm_le=True, norm_ws=True, norm_nfc=False
    )

    # Also verify repeated anchored normalized refs work identically via cache.
    report = verify_source_references(
        sources=[{"id": "s", "text": src}],
        references=[
            {
                "ref_id": f"R{i}",
                "source_id": "s",
                "quote": "alpha beta",
                "location": {"start_line": 1, "end_line": 1},
            }
            for i in range(10)
        ],
        options={"normalize_whitespace": True},
    )
    assert report["summary"]["status_counts"]["normalized_match"] == 10
    assert MAX_TOTAL_SCAN_CHARS == 20_000_000
