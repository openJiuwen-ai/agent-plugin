from __future__ import annotations

import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
CORPUS_DIR = TESTS_DIR / "fixtures" / "corpus"
ENGINE_DIR = TESTS_DIR.parents[2] / "plugins" / "source-reference-checker" / "tools"
if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

from reference_engine import verify_source_references


def _load_corpus() -> list[dict]:
    mapping = [
        ("01_python_service.py", "code"),
        ("02_rfc_clauses.txt", "plain_text"),
        ("03_markdown_spec.md", "markdown"),
        ("04_chinese_policy.md", "markdown"),
        ("05_config_repeated.ini", "plain_text"),
        ("06_refactored_service.py", "code"),
    ]
    sources = []
    for filename, fmt in mapping:
        raw = (CORPUS_DIR / filename).read_bytes().decode("utf-8")
        if filename == "03_markdown_spec.md":
            # Ensure CRLF source lines on all platforms (Linux git checkout uses LF)
            raw = raw.replace("\r\n", "\n").replace("\n", "\r\n")
        sources.append({"id": filename, "text": raw, "format": fmt})
    return sources


def test_real_corpus_six_files_mixed_statuses():
    sources = _load_corpus()
    # Build an NFD variant of a phrase from 04_chinese_policy.md (which contains NFC 'café')
    nfd_cafe = "cafe\u0301"
    report = verify_source_references(
        sources=sources,
        references=[
            # 1. Exact match in Python source
            {
                "ref_id": "C1",
                "source_id": "01_python_service.py",
                "quote": "return min(60, 2 ** attempt)",
                "location": {"start_line": 18, "end_line": 18},
            },
            # 2. Ambiguous repeated 'return None' in Python source
            {
                "ref_id": "C2",
                "source_id": "01_python_service.py",
                "quote": "return None",
            },
            # 3. Exact RFC clause
            {
                "ref_id": "C3",
                "source_id": "02_rfc_clauses.txt",
                "quote": "MUST validate request integrity before persisting state.",
                "location": {"start_line": 3, "end_line": 3},
            },
            # 4. CRLF/LF normalized match in Markdown spec
            {
                "ref_id": "C4",
                "source_id": "03_markdown_spec.md",
                "quote": "All services must expose a readiness endpoint returning HTTP 200 only when\ndownstream storage is reachable.",
                "location": {"start_line": 5, "end_line": 6},
            },
            # 5. NFC vs NFD mismatch under strict default
            {
                "ref_id": "C5",
                "source_id": "04_chinese_policy.md",
                "quote": f"如 {nfd_cafe} 样例",
                "location": {"start_line": 9, "end_line": 9},
            },
            # 6. Ambiguous repeated config block across alpha & beta
            {
                "ref_id": "C6",
                "source_id": "05_config_repeated.ini",
                "quote": "enabled = true\ntimeout_sec = 30\nretry_mode = linear",
            },
            # 7. Relocated after refactor (+6 lines shift in 06_refactored_service.py)
            {
                "ref_id": "C7",
                "source_id": "06_refactored_service.py",
                "quote": "if value < 0:",
                "location": {"start_line": 10, "end_line": 10},
            },
        ],
    )
    assert report["success"] is True
    by_id = {r["ref_id"]: r for r in report["results"]}
    assert by_id["C1"]["status"] == "exact"
    assert by_id["C2"]["status"] == "ambiguous"
    assert by_id["C2"]["candidate_count"] == 2
    assert by_id["C3"]["status"] == "exact"
    assert by_id["C4"]["status"] == "normalized_match"
    assert by_id["C4"]["normalizations_applied"] == ["line_endings"]
    assert by_id["C5"]["status"] == "mismatch"
    assert by_id["C6"]["status"] == "ambiguous"
    assert by_id["C6"]["candidate_count"] == 2
    assert by_id["C7"]["status"] == "relocated"
    assert by_id["C7"]["line_delta"] == 6


def test_real_corpus_nfc_enabled_matches_chinese_policy():
    sources = _load_corpus()
    nfd_cafe = "cafe\u0301"
    report = verify_source_references(
        sources=sources,
        references=[
            {
                "ref_id": "C5_NFC",
                "source_id": "04_chinese_policy.md",
                "quote": f"如 {nfd_cafe} 样例",
                "location": {"start_line": 9, "end_line": 9},
            }
        ],
        options={"normalize_unicode_nfc": True},
    )
    item = report["results"][0]
    assert item["status"] == "normalized_match"
    assert item["normalizations_applied"] == ["unicode_nfc"]
