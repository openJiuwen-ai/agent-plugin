# Copyright (c) 2026 openJiuwen Community Contributors. All rights reserved.

"""Deterministic L1-L3 source reference integrity checker (pure Python stdlib).

Honesty boundaries:
- verification_scope  = "reference_integrity" (character / normalization / span checks only)
- semantic_support    = "not_evaluated"
- source_authenticity = "not_verified"

Coordinate contract (bijective 1-based inclusive):
- Lines are split on CRLF / LF / CR without producing a phantom trailing empty line.
- Every line in a non-empty source has ``raw_len = len(content) + len(ending) >= 1``.
- Explicit ``start_col`` / ``end_col`` are 1-based Unicode code-point indices into the
  physical line including its own line-ending characters (``1 <= col <= line.raw_len``).
  This guarantees any returned ``matched_location`` can be fed back as ``location``
  without spuriously producing ``out_of_range``.
- Multi-line spans allow ``end_col < start_col``; same-line spans require
  ``start_col <= end_col``.
- When a caller omits columns, ``declared_location`` only contains ``start_line`` and
  ``end_line`` (no fabricated column bounds).

Safety guarantees:
- Pure in-memory computation on caller-supplied texts.
- Zero filesystem I/O, zero network calls, zero subprocesses, zero LLM calls.
- Bounded input sizes, cached per-source indices & normalized views, C-speed str.find
  scanning, early-stop candidate caps, and explicit scan-character budgets covering
  both full-source scans and explicit column-span checks.
"""

from __future__ import annotations

import bisect
import re
import unicodedata
from dataclasses import dataclass
from typing import Any

SCHEMA_VERSION = "1.0.0"
VERIFICATION_SCOPE = "reference_integrity"
SEMANTIC_SUPPORT = "not_evaluated"
SOURCE_AUTHENTICITY = "not_verified"

ALL_STATUSES: tuple[str, ...] = (
    "exact",
    "normalized_match",
    "relocated",
    "located",
    "ambiguous",
    "mismatch",
    "out_of_range",
    "missing_source",
    "location_only",
    "unsupported",
)

SUPPORTED_SOURCE_FORMATS = frozenset({"plain_text", "markdown", "code"})
UNSUPPORTED_SOURCE_FORMATS = frozenset({"binary", "unsupported"})

# Hard safety caps (caller options can only tighten, never exceed).
MAX_SOURCES = 50
MAX_REFERENCES = 200
MAX_SOURCE_CHARS = 250_000
MAX_TOTAL_SOURCE_CHARS = 1_000_000
MAX_QUOTE_CHARS = 10_000
MAX_TOTAL_QUOTE_CHARS = 100_000
MAX_AMBIGUOUS_CANDIDATES = 10
MAX_CANDIDATE_SCAN = 50
MAX_TOTAL_SCAN_CHARS = 20_000_000
MAX_PREVIEW_CHARS = 400
DEFAULT_PREVIEW_CHARS = 160

MAX_SOURCE_ID_LEN = 256
MAX_REF_ID_LEN = 128
MAX_LABEL_LEN = 256
MAX_SECTION_LEN = 256

_LINE_RE = re.compile(r"([^\r\n]*)(\r\n|\n|\r|$)")
_HSPACE_RUN_RE = re.compile(r"[ \t]+")


@dataclass(frozen=True)
class LineInfo:
    """Metadata for a single 1-based physical line in a source string."""

    line_no: int
    start: int
    content_end: int
    raw_end: int
    content: str
    ending: str

    @property
    def raw_len(self) -> int:
        return self.raw_end - self.start


@dataclass(frozen=True)
class NormalizedView:
    """Normalized representation of a source with exact raw-offset maps.

    ``consistent`` is True only when ``text`` exactly equals the reference
    line-by-line ``_normalize_text_simple`` output. When False, callers MUST
    conservatively refuse to claim ``located``, ``relocated``, ``mismatch``, or
    complete ``ambiguous`` counts from this view.
    """

    text: str
    start_map: tuple[int, ...]
    end_map: tuple[int, ...]
    consistent: bool = True


class SourceIndex:
    """Precomputed line index and lazy normalized-view cache for one source."""

    def __init__(self, source_id: str, text: str, fmt: str) -> None:
        self.source_id = source_id
        self.text = text
        self.format = fmt
        self.lines: list[LineInfo] = _split_lines(text)
        self.line_starts: list[int] = [ln.start for ln in self.lines]
        self._norm_cache: dict[tuple[bool, bool, bool], NormalizedView] = {}

    @property
    def line_count(self) -> int:
        return len(self.lines)

    def offset_to_line_col(self, offset: int) -> tuple[int, int]:
        """Map a 0-based raw character index to 1-based (line, col)."""
        idx = bisect.bisect_right(self.line_starts, offset) - 1
        if idx < 0:
            idx = 0
        line = self.lines[idx]
        return line.line_no, (offset - line.start) + 1

    def raw_span_to_dict(self, raw_start: int, raw_end: int) -> dict[str, int]:
        """Map a non-empty half-open raw char span [raw_start, raw_end) to 1-based inclusive."""
        start_line, start_col = self.offset_to_line_col(raw_start)
        end_line, end_col = self.offset_to_line_col(raw_end - 1)
        return {
            "start_line": start_line,
            "end_line": end_line,
            "start_col": start_col,
            "end_col": end_col,
        }

    def get_normalized_view(
        self,
        *,
        norm_le: bool,
        norm_ws: bool,
        norm_nfc: bool,
    ) -> NormalizedView:
        key = (norm_le, norm_ws, norm_nfc)
        cached = self._norm_cache.get(key)
        if cached is not None:
            return cached
        raw_view = _build_normalized_view(
            self.lines,
            norm_le=norm_le,
            norm_ws=norm_ws,
            norm_nfc=norm_nfc,
        )
        expected_text = _normalize_text_simple(
            self.text,
            norm_le=norm_le,
            norm_ws=norm_ws,
            norm_nfc=norm_nfc,
        )
        view = NormalizedView(
            text=raw_view.text,
            start_map=raw_view.start_map,
            end_map=raw_view.end_map,
            consistent=(raw_view.text == expected_text),
        )
        self._norm_cache[key] = view
        return view

    def get_normalized_slice(
        self,
        raw_start: int,
        raw_end: int,
        *,
        norm_le: bool,
        norm_ws: bool,
        norm_nfc: bool,
    ) -> NormalizedView:
        """Slice the cached normalized view for whole-line range [raw_start, raw_end)."""
        full = self.get_normalized_view(
            norm_le=norm_le,
            norm_ws=norm_ws,
            norm_nfc=norm_nfc,
        )
        v_start = bisect.bisect_left(full.start_map, raw_start)
        v_end = bisect.bisect_right(full.end_map, raw_end)
        if v_start >= v_end:
            expected_empty = _normalize_text_simple(
                self.text[raw_start:raw_end],
                norm_le=norm_le,
                norm_ws=norm_ws,
                norm_nfc=norm_nfc,
            )
            return NormalizedView(
                text="",
                start_map=(),
                end_map=(),
                consistent=(expected_empty == ""),
            )
        slice_text = full.text[v_start:v_end]
        expected_slice = _normalize_text_simple(
            self.text[raw_start:raw_end],
            norm_le=norm_le,
            norm_ws=norm_ws,
            norm_nfc=norm_nfc,
        )
        return NormalizedView(
            text=slice_text,
            start_map=full.start_map[v_start:v_end],
            end_map=full.end_map[v_start:v_end],
            consistent=(slice_text == expected_slice),
        )

    def resolve_line_span_bounds(
        self,
        start_line: int,
        end_line: int,
        start_col: int | None,
        end_col: int | None,
    ) -> tuple[int, int, bool]:
        """Validate a parsed line_span against source bounds (bijective with offset_to_line_col).

        Returns (raw_start, raw_end, in_range).
        Explicit columns range from 1 to ``line.raw_len`` (inclusive of line-ending chars).
        """
        if self.line_count == 0:
            return 0, 0, False
        if start_line > self.line_count or end_line > self.line_count:
            return 0, 0, False

        first = self.lines[start_line - 1]
        last = self.lines[end_line - 1]

        if start_col is not None and end_col is not None:
            if start_col > first.raw_len or end_col > last.raw_len:
                return 0, 0, False
            raw_start = first.start + (start_col - 1)
            raw_end = last.start + end_col
            if raw_end <= raw_start:
                return 0, 0, False
            return raw_start, raw_end, True

        return first.start, last.raw_end, True


@dataclass
class ScanBudget:
    """Mutable per-request character scan budget and truncation tracker."""

    remaining_chars: int
    exhausted_ever: bool = False

    def allocate(self, desired_chars: int) -> tuple[int, bool]:
        """Reserve up to desired_chars from the budget.

        Returns (allowed_chars, truncated).
        """
        if desired_chars <= 0:
            return 0, False
        if self.remaining_chars <= 0:
            self.exhausted_ever = True
            return 0, True
        if desired_chars <= self.remaining_chars:
            self.remaining_chars -= desired_chars
            return desired_chars, False
        allowed = self.remaining_chars
        self.remaining_chars = 0
        self.exhausted_ever = True
        return allowed, True


@dataclass(frozen=True)
class Options:
    normalize_line_endings: bool = True
    normalize_whitespace: bool = False
    normalize_unicode_nfc: bool = False
    allow_relocation: bool = True
    max_ambiguous_candidates: int = MAX_AMBIGUOUS_CANDIDATES
    include_excerpt_preview: bool = False
    preview_max_chars: int = DEFAULT_PREVIEW_CHARS


@dataclass(frozen=True)
class ScanResult:
    matches: list[tuple[int, int]]  # list of (raw_start, raw_end)
    candidate_count_capped: bool
    budget_exhausted: bool
    mapping_unavailable: bool = False


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _error_envelope(message: str, error_code: str) -> dict[str, Any]:
    return {
        "success": False,
        "schema_version": SCHEMA_VERSION,
        "verification_scope": VERIFICATION_SCOPE,
        "semantic_support": SEMANTIC_SUPPORT,
        "source_authenticity": SOURCE_AUTHENTICITY,
        "error": message,
        "error_code": error_code,
    }


def _split_lines(text: str) -> list[LineInfo]:
    """Split text on CRLF / LF / CR without producing a phantom trailing empty line."""
    if not text:
        return []
    lines: list[LineInfo] = []
    pos = 0
    total_len = len(text)
    line_no = 1
    while pos < total_len:
        match = _LINE_RE.match(text, pos)
        if match is None:
            break
        content = match.group(1)
        ending = match.group(2)
        content_end = pos + len(content)
        raw_end = content_end + len(ending)
        lines.append(
            LineInfo(
                line_no=line_no,
                start=pos,
                content_end=content_end,
                raw_end=raw_end,
                content=content,
                ending=ending,
            )
        )
        pos = raw_end
        line_no += 1
    return lines


def _is_hangul_l(cp: int) -> bool:
    return 0x1100 <= cp <= 0x1112


def _is_hangul_v(cp: int) -> bool:
    return 0x1161 <= cp <= 0x1175


def _is_hangul_t(cp: int) -> bool:
    return 0x11A8 <= cp <= 0x11C2


def _is_hangul_lv(cp: int) -> bool:
    return 0xAC00 <= cp <= 0xD7A3 and (cp - 0xAC00) % 28 == 0


def _normalize_line_nfc(content: str, base_offset: int) -> tuple[list[str], list[int], list[int]]:
    """Apply NFC normalization per minimal syllable/combining cluster with raw-offset maps.

    Follows Unicode Hangul syllable composition boundaries (L+V[+T] and LV+T) and
    starter + combining mark runs. Candidates produced from this map are additionally
    verified by post-match equivalence in ``_find_overlapping_normalized`` so callers
    never receive expanded or false normalized matches.
    """
    if not any(ord(c) >= 0x80 for c in content):
        chars = list(content)
        starts = [base_offset + i for i in range(len(chars))]
        ends = [s + 1 for s in starts]
        return chars, starts, ends

    out_chars: list[str] = []
    out_starts: list[int] = []
    out_ends: list[int] = []
    n = len(content)
    i = 0
    while i < n:
        c_start = i
        cp = ord(content[i])
        j = i + 1
        # Compose at most one canonical Hangul syllable: L+V[+T] or LV+T.
        if _is_hangul_l(cp) and j < n and _is_hangul_v(ord(content[j])):
            j += 1
            if j < n and _is_hangul_t(ord(content[j])):
                j += 1
        elif _is_hangul_lv(cp) and j < n and _is_hangul_t(ord(content[j])):
            j += 1
        # Attach contiguous non-zero combining marks to this starter cluster.
        while j < n and unicodedata.combining(content[j]) != 0:
            j += 1
        cluster = content[c_start:j]
        norm_cluster = unicodedata.normalize("NFC", cluster)
        raw_s = base_offset + c_start
        raw_e = base_offset + j
        for nc in norm_cluster:
            out_chars.append(nc)
            out_starts.append(raw_s)
            out_ends.append(raw_e)
        i = j
    return out_chars, out_starts, out_ends


def _normalize_line_content(
    content: str,
    base_offset: int,
    *,
    norm_ws: bool,
    norm_nfc: bool,
) -> tuple[list[str], list[int], list[int]]:
    """Normalize a single line's content (never collapses across line breaks)."""
    if not content:
        return [], [], []

    if not norm_ws:
        if norm_nfc:
            return _normalize_line_nfc(content, base_offset)
        chars = list(content)
        starts = [base_offset + i for i in range(len(chars))]
        ends = [s + 1 for s in starts]
        return chars, starts, ends

    # norm_ws is True: strip leading/trailing horizontal spaces/tabs and collapse
    # within-line runs of [ \t]+ to a single ASCII space.
    n = len(content)
    lead = 0
    while lead < n and content[lead] in (" ", "\t"):
        lead += 1
    trail = n
    while trail > lead and content[trail - 1] in (" ", "\t"):
        trail -= 1
    if lead >= trail:
        return [], [], []

    out_chars: list[str] = []
    out_starts: list[int] = []
    out_ends: list[int] = []
    pos = lead
    while pos < trail:
        ws_match = _HSPACE_RUN_RE.match(content, pos, trail)
        if ws_match is not None:
            out_chars.append(" ")
            out_starts.append(base_offset + ws_match.start())
            out_ends.append(base_offset + ws_match.end())
            pos = ws_match.end()
            continue
        next_ws = _HSPACE_RUN_RE.search(content, pos, trail)
        seg_end = next_ws.start() if next_ws is not None else trail
        segment = content[pos:seg_end]
        if norm_nfc:
            sc, ss, se = _normalize_line_nfc(segment, base_offset + pos)
            out_chars.extend(sc)
            out_starts.extend(ss)
            out_ends.extend(se)
        else:
            out_chars.extend(segment)
            out_starts.extend(range(base_offset + pos, base_offset + seg_end))
            out_ends.extend(range(base_offset + pos + 1, base_offset + seg_end + 1))
        pos = seg_end
    return out_chars, out_starts, out_ends


def _build_normalized_view(
    lines: list[LineInfo],
    *,
    norm_le: bool,
    norm_ws: bool,
    norm_nfc: bool,
) -> NormalizedView:
    out_chars: list[str] = []
    out_starts: list[int] = []
    out_ends: list[int] = []
    for ln in lines:
        cc, cs, ce = _normalize_line_content(
            ln.content, ln.start, norm_ws=norm_ws, norm_nfc=norm_nfc
        )
        out_chars.extend(cc)
        out_starts.extend(cs)
        out_ends.extend(ce)
        if ln.ending:
            if norm_le:
                out_chars.append("\n")
                out_starts.append(ln.content_end)
                out_ends.append(ln.raw_end)
            else:
                for offset, ch in enumerate(ln.ending):
                    out_chars.append(ch)
                    out_starts.append(ln.content_end + offset)
                    out_ends.append(ln.content_end + offset + 1)
    return NormalizedView(
        text="".join(out_chars),
        start_map=tuple(out_starts),
        end_map=tuple(out_ends),
    )


def _normalize_text_simple(
    text: str,
    *,
    norm_le: bool,
    norm_ws: bool,
    norm_nfc: bool,
) -> str:
    """Normalize text line-by-line identically to _build_normalized_view without offset maps."""
    lines = _split_lines(text)
    if not lines:
        return ""
    parts: list[str] = []
    for ln in lines:
        content = ln.content
        if norm_ws:
            stripped = content.strip(" \t")
            content = _HSPACE_RUN_RE.sub(" ", stripped) if stripped else ""
        if norm_nfc and content:
            content = unicodedata.normalize("NFC", content)
        parts.append(content)
        if ln.ending:
            parts.append("\n" if norm_le else ln.ending)
    return "".join(parts)


def _detect_normalizations_applied(
    raw_matched: str,
    quote: str,
    options: Options,
) -> list[str] | None:
    """Find the minimal subset of enabled flags proving raw_matched == quote.

    Returns ``None`` if no enabled subset proves equivalence (refuses to fabricate
    normalization explanations).
    """
    if raw_matched == quote:
        return []
    candidates = [
        ("line_endings", options.normalize_line_endings),
        ("whitespace_collapse", options.normalize_whitespace),
        ("unicode_nfc", options.normalize_unicode_nfc),
    ]
    enabled = [name for name, on in candidates if on]
    if not enabled:
        return None

    def _eq(subset: set[str]) -> bool:
        n_le = "line_endings" in subset
        n_ws = "whitespace_collapse" in subset
        n_nfc = "unicode_nfc" in subset
        return _normalize_text_simple(
            raw_matched, norm_le=n_le, norm_ws=n_ws, norm_nfc=n_nfc
        ) == _normalize_text_simple(
            quote, norm_le=n_le, norm_ws=n_ws, norm_nfc=n_nfc
        )

    for name in enabled:
        if _eq({name}):
            return [name]
    if len(enabled) >= 2:
        for i in range(len(enabled)):
            for j in range(i + 1, len(enabled)):
                pair = {enabled[i], enabled[j]}
                if _eq(pair):
                    return [enabled[i], enabled[j]]
    if len(enabled) == 3 and _eq(set(enabled)):
        return enabled
    return None


def _find_overlapping_raw(
    haystack: str,
    needle: str,
    *,
    base_offset: int = 0,
    max_scan: int = MAX_CANDIDATE_SCAN,
    budget: ScanBudget | None = None,
) -> ScanResult:
    """Find overlapping occurrences using C-speed str.find with cap & budget control."""
    if not haystack or not needle:
        return ScanResult(matches=[], candidate_count_capped=False, budget_exhausted=False)

    h_len = len(haystack)
    n_len = len(needle)
    if n_len > h_len:
        if budget is not None:
            _, truncated = budget.allocate(h_len)
            return ScanResult(matches=[], candidate_count_capped=False, budget_exhausted=truncated)
        return ScanResult(matches=[], candidate_count_capped=False, budget_exhausted=False)

    if budget is not None:
        allowed, truncated = budget.allocate(h_len)
        search_end = allowed
    else:
        truncated = False
        search_end = h_len

    matches: list[tuple[int, int]] = []
    capped = False
    pos = 0
    while pos < search_end:
        idx = haystack.find(needle, pos, search_end)
        if idx == -1:
            break
        matches.append((base_offset + idx, base_offset + idx + n_len))
        if len(matches) >= max_scan:
            capped = True
            break
        pos = idx + 1

    # If budget truncated the scan:
    # - with < 2 matches, completeness is unknown -> report budget_exhausted (no fake unique).
    # - with >= 2 matches, ambiguity is proven, but count is a lower bound -> mark capped.
    if truncated:
        if len(matches) < 2 and not capped:
            return ScanResult(matches=matches, candidate_count_capped=False, budget_exhausted=True)
        return ScanResult(matches=matches, candidate_count_capped=True, budget_exhausted=False)
    return ScanResult(matches=matches, candidate_count_capped=capped, budget_exhausted=False)


def _find_overlapping_normalized(
    raw_text: str,
    view: NormalizedView,
    norm_needle: str,
    options: Options,
    *,
    max_scan: int = MAX_CANDIDATE_SCAN,
    budget: ScanBudget | None = None,
) -> ScanResult:
    """Find overlapping normalized occurrences with post-match raw equivalence verification."""
    if not view.text or not norm_needle:
        return ScanResult(matches=[], candidate_count_capped=False, budget_exhausted=False)

    h_len = len(view.text)
    n_len = len(norm_needle)
    if n_len > h_len:
        if budget is not None:
            _, truncated = budget.allocate(h_len)
            return ScanResult(matches=[], candidate_count_capped=False, budget_exhausted=truncated)
        return ScanResult(matches=[], candidate_count_capped=False, budget_exhausted=False)

    if budget is not None:
        allowed, truncated = budget.allocate(h_len)
        search_end = allowed
    else:
        truncated = False
        search_end = h_len

    matches: list[tuple[int, int]] = []
    seen_raw: set[tuple[int, int]] = set()
    capped = False
    pos = 0
    while pos < search_end:
        idx = view.text.find(norm_needle, pos, search_end)
        if idx == -1:
            break
        raw_start = view.start_map[idx]
        raw_end = view.end_map[idx + n_len - 1]
        pair = (raw_start, raw_end)
        if pair not in seen_raw:
            seen_raw.add(pair)
            # Post-match equivalence check: reject cluster-expanded false matches
            # (e.g., source "e\u0301\u0307" must never match quote "é").
            candidate_norm = _normalize_text_simple(
                raw_text[raw_start:raw_end],
                norm_le=options.normalize_line_endings,
                norm_ws=options.normalize_whitespace,
                norm_nfc=options.normalize_unicode_nfc,
            )
            if candidate_norm == norm_needle:
                matches.append(pair)
                if len(matches) >= max_scan:
                    capped = True
                    break
        pos = idx + 1

    if truncated:
        if len(matches) < 2 and not capped:
            return ScanResult(matches=matches, candidate_count_capped=False, budget_exhausted=True)
        return ScanResult(matches=matches, candidate_count_capped=True, budget_exhausted=False)
    return ScanResult(matches=matches, candidate_count_capped=capped, budget_exhausted=False)


def _parse_options(raw_options: Any) -> tuple[Options | None, str | None, str | None]:
    if raw_options is None:
        return Options(), None, None
    if not isinstance(raw_options, dict):
        return None, "options must be a JSON object.", "INVALID_OPTIONS"

    allowed_keys = {
        "normalize_line_endings",
        "normalize_whitespace",
        "normalize_unicode_nfc",
        "allow_relocation",
        "max_ambiguous_candidates",
        "include_excerpt_preview",
        "preview_max_chars",
    }
    unknown = sorted(set(raw_options.keys()) - allowed_keys)
    if unknown:
        return None, f"Unsupported options field(s): {', '.join(unknown)}.", "UNSUPPORTED_OPTION"

    def _bool_opt(name: str, default: bool) -> tuple[bool | None, str | None]:
        val = raw_options.get(name, default)
        if not isinstance(val, bool):
            return None, f"options.{name} must be a boolean."
        return val, None

    norm_le, err = _bool_opt("normalize_line_endings", True)
    if err:
        return None, err, "INVALID_OPTIONS"
    norm_ws, err = _bool_opt("normalize_whitespace", False)
    if err:
        return None, err, "INVALID_OPTIONS"
    norm_nfc, err = _bool_opt("normalize_unicode_nfc", False)
    if err:
        return None, err, "INVALID_OPTIONS"
    allow_reloc, err = _bool_opt("allow_relocation", True)
    if err:
        return None, err, "INVALID_OPTIONS"
    inc_preview, err = _bool_opt("include_excerpt_preview", False)
    if err:
        return None, err, "INVALID_OPTIONS"

    max_cand = raw_options.get("max_ambiguous_candidates", MAX_AMBIGUOUS_CANDIDATES)
    if not _is_strict_int(max_cand) or not (1 <= max_cand <= MAX_AMBIGUOUS_CANDIDATES):
        return (
            None,
            f"options.max_ambiguous_candidates must be an integer between 1 and {MAX_AMBIGUOUS_CANDIDATES}.",
            "INVALID_OPTIONS",
        )

    preview_max = raw_options.get("preview_max_chars", DEFAULT_PREVIEW_CHARS)
    if not _is_strict_int(preview_max) or not (0 <= preview_max <= MAX_PREVIEW_CHARS):
        return (
            None,
            f"options.preview_max_chars must be an integer between 0 and {MAX_PREVIEW_CHARS}.",
            "INVALID_OPTIONS",
        )

    return (
        Options(
            normalize_line_endings=bool(norm_le),
            normalize_whitespace=bool(norm_ws),
            normalize_unicode_nfc=bool(norm_nfc),
            allow_relocation=bool(allow_reloc),
            max_ambiguous_candidates=max_cand,
            include_excerpt_preview=bool(inc_preview),
            preview_max_chars=preview_max,
        ),
        None,
        None,
    )


def _preview_slice(source_text: str, raw_start: int, raw_end: int, options: Options) -> str | None:
    if not options.include_excerpt_preview or options.preview_max_chars == 0:
        return None
    snippet = source_text[raw_start:raw_end]
    if len(snippet) <= options.preview_max_chars:
        return snippet
    return snippet[: options.preview_max_chars] + "..."


def _make_result(
    *,
    ref_id: str,
    source_id: str,
    status: str,
    match_layer: str = "none",
    declared_location: dict[str, int] | None = None,
    matched_location: dict[str, int] | None = None,
    line_delta: int | None = None,
    candidate_count: int = 0,
    candidates: list[dict[str, int]] | None = None,
    candidate_count_capped: bool = False,
    normalizations_applied: list[str] | None = None,
    suggestion: dict[str, Any] | None = None,
    excerpt_preview: str | None = None,
    reason_code: str,
    message: str,
) -> dict[str, Any]:
    return {
        "ref_id": ref_id,
        "source_id": source_id,
        "status": status,
        "semantic_support": SEMANTIC_SUPPORT,
        "match_layer": match_layer,
        "declared_location": declared_location,
        "matched_location": matched_location,
        "line_delta": line_delta,
        "candidate_count": candidate_count,
        "candidates": candidates or [],
        "candidate_count_capped": candidate_count_capped,
        "normalizations_applied": normalizations_applied or [],
        "suggestion": suggestion,
        "excerpt_preview": excerpt_preview,
        "reason_code": reason_code,
        "message": message,
    }


def _has_any_normalization(options: Options) -> bool:
    return (
        options.normalize_line_endings
        or options.normalize_whitespace
        or options.normalize_unicode_nfc
    )


def _search_full_source(
    src: SourceIndex,
    quote: str,
    options: Options,
    budget: ScanBudget,
) -> tuple[str, ScanResult, list[str]]:
    """Search entire source: L1 exact first, then L2 normalized if enabled and L1 found 0.

    Returns (layer_kind, scan_result, normalizations_applied) where layer_kind is
    'exact' | 'normalized' | 'none'.
    """
    raw_scan = _find_overlapping_raw(
        src.text,
        quote,
        base_offset=0,
        max_scan=MAX_CANDIDATE_SCAN,
        budget=budget,
    )
    if raw_scan.budget_exhausted:
        return "none", raw_scan, []
    if raw_scan.matches:
        return "exact", raw_scan, []

    if _has_any_normalization(options):
        norm_quote = _normalize_text_simple(
            quote,
            norm_le=options.normalize_line_endings,
            norm_ws=options.normalize_whitespace,
            norm_nfc=options.normalize_unicode_nfc,
        )
        if norm_quote:
            view = src.get_normalized_view(
                norm_le=options.normalize_line_endings,
                norm_ws=options.normalize_whitespace,
                norm_nfc=options.normalize_unicode_nfc,
            )
            if not view.consistent:
                # Conservative downgrade: never trust an incomplete mapped view for
                # located / relocated / mismatch or ambiguous counts.
                return (
                    "none",
                    ScanResult(
                        matches=[],
                        candidate_count_capped=False,
                        budget_exhausted=False,
                        mapping_unavailable=True,
                    ),
                    [],
                )
            if norm_quote != quote or view.text != src.text:
                norm_scan = _find_overlapping_normalized(
                    src.text,
                    view,
                    norm_quote,
                    options,
                    max_scan=MAX_CANDIDATE_SCAN,
                    budget=budget,
                )
                if norm_scan.budget_exhausted:
                    return "none", norm_scan, []
                if norm_scan.matches:
                    first_s, first_e = norm_scan.matches[0]
                    norms = _detect_normalizations_applied(
                        src.text[first_s:first_e], quote, options
                    )
                    if norms is not None:
                        return "normalized", norm_scan, norms

    return "none", raw_scan, []


def _format_candidates(
    src: SourceIndex,
    matches: list[tuple[int, int]],
    max_return: int,
) -> tuple[list[dict[str, int]], bool]:
    spans = sorted(
        (src.raw_span_to_dict(s, e) for s, e in matches),
        key=lambda sp: (sp["start_line"], sp["start_col"], sp["end_line"], sp["end_col"]),
    )
    truncated = len(spans) > max_return
    return spans[:max_return], truncated


def _evaluate_reference(
    ref: dict[str, Any],
    sources_by_id: dict[str, SourceIndex],
    options: Options,
    budget: ScanBudget,
    warnings: list[str],
) -> tuple[dict[str, Any], bool, bool]:
    """Evaluate one reference.

    Returns (result_dict, has_location_flag, has_nonblank_quote_flag).
    """
    ref_id = ref["ref_id"]
    source_id = ref["source_id"]
    raw_quote = ref.get("quote")
    raw_loc = ref.get("location")

    has_loc = raw_loc is not None
    quote_is_str = isinstance(raw_quote, str)
    has_nonblank_quote = quote_is_str and raw_quote.strip() != ""

    if quote_is_str and raw_quote != "" and raw_quote.strip() == "":
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="unsupported",
                reason_code="blank_quote",
                message="Quote is whitespace-only and cannot be verified deterministically.",
            ),
            has_loc,
            False,
        )

    if raw_quote is not None and not quote_is_str:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="unsupported",
                reason_code="invalid_quote_type",
                message="Quote must be a string or null.",
            ),
            has_loc,
            False,
        )

    if raw_loc is not None and not isinstance(raw_loc, dict):
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="unsupported",
                reason_code="invalid_location_type",
                message="Location must be an object or null.",
            ),
            True,
            has_nonblank_quote,
        )

    # Validate location structure before checking source bounds.
    declared_loc_dict: dict[str, int] | None = None
    has_cols = False
    start_line = end_line = 0
    start_col: int | None = None
    end_col: int | None = None

    if isinstance(raw_loc, dict):
        kind = raw_loc.get("kind", "line_span")
        if not isinstance(kind, str) or kind != "line_span":
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    reason_code="unsupported_location_kind",
                    message=f"Unsupported location kind: {kind!r}; v1 supports 'line_span' only.",
                ),
                True,
                has_nonblank_quote,
            )
        section = raw_loc.get("section")
        if section is not None and (not isinstance(section, str) or len(section) > MAX_SECTION_LEN):
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    reason_code="invalid_section",
                    message="location.section must be a string within length limit.",
                ),
                True,
                has_nonblank_quote,
            )
        sl = raw_loc.get("start_line")
        el = raw_loc.get("end_line")
        if not _is_strict_int(sl) or not _is_strict_int(el):
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    reason_code="missing_line_bounds",
                    message="line_span requires integer start_line and end_line.",
                ),
                True,
                has_nonblank_quote,
            )
        if sl < 1 or el < 1 or el < sl:
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    reason_code="invalid_line_span",
                    message=f"Invalid line span ({sl}..{el}): requires 1 <= start_line <= end_line.",
                ),
                True,
                has_nonblank_quote,
            )
        sc = raw_loc.get("start_col")
        ec = raw_loc.get("end_col")
        if (sc is None) != (ec is None):
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    reason_code="incomplete_column_span",
                    message="start_col and end_col must either both be provided or both be omitted.",
                ),
                True,
                has_nonblank_quote,
            )
        if sc is not None and ec is not None:
            if not _is_strict_int(sc) or not _is_strict_int(ec) or sc < 1 or ec < 1:
                return (
                    _make_result(
                        ref_id=ref_id,
                        source_id=source_id,
                        status="unsupported",
                        reason_code="invalid_column_span",
                        message="start_col and end_col must be positive integers (1-based).",
                    ),
                    True,
                    has_nonblank_quote,
                )
            # Multi-line spans allow end_col < start_col; same-line spans require start_col <= end_col.
            if sl == el and sc > ec:
                return (
                    _make_result(
                        ref_id=ref_id,
                        source_id=source_id,
                        status="unsupported",
                        reason_code="invalid_column_span",
                        message=f"Same-line span ({sl}:{sc}-{ec}) requires start_col <= end_col.",
                    ),
                    True,
                    has_nonblank_quote,
                )
            has_cols = True
            start_col = sc
            end_col = ec
            declared_loc_dict = {
                "start_line": sl,
                "end_line": el,
                "start_col": sc,
                "end_col": ec,
            }
        else:
            # Never fabricate column bounds the caller did not supply.
            declared_loc_dict = {
                "start_line": sl,
                "end_line": el,
            }
        start_line = sl
        end_line = el

    if not has_loc and not has_nonblank_quote:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="unsupported",
                reason_code="missing_quote_and_location",
                message="Reference must provide at least a non-blank quote or a line_span location.",
            ),
            False,
            False,
        )

    src = sources_by_id.get(source_id)
    if src is None:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="missing_source",
                declared_location=declared_loc_dict,
                reason_code="source_not_found",
                message=f"Source '{source_id}' was not provided in sources.",
            ),
            has_loc,
            has_nonblank_quote,
        )

    if src.format in UNSUPPORTED_SOURCE_FORMATS:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="unsupported",
                declared_location=declared_loc_dict,
                reason_code="unsupported_source_format",
                message=f"Source '{source_id}' has unsupported format '{src.format}'.",
            ),
            has_loc,
            has_nonblank_quote,
        )

    quote = raw_quote if has_nonblank_quote else ""
    assert isinstance(quote, str)

    # Case A: location is omitted, quote is present -> full-source location ('located').
    if not has_loc:
        layer_kind, scan, norms = _search_full_source(src, quote, options, budget)
        if scan.mapping_unavailable:
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    reason_code="normalization_mapping_unavailable",
                    message=(
                        "Normalized offset mapping diverges from standard normalization for this source; "
                        "refusing to return located, relocated, or mismatch. Provide an explicit column span or disable NFC."
                    ),
                ),
                False,
                True,
            )
        if scan.budget_exhausted:
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    reason_code="scan_budget_exhausted",
                    message="Global scan budget exhausted before full source could be verified; cannot claim unique location.",
                ),
                False,
                True,
            )
        if len(scan.matches) == 1:
            raw_s, raw_e = scan.matches[0]
            matched_span = src.raw_span_to_dict(raw_s, raw_e)
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="located",
                    match_layer="L3_located",
                    declared_location=None,
                    matched_location=matched_span,
                    line_delta=None,
                    candidate_count=1,
                    normalizations_applied=norms,
                    excerpt_preview=_preview_slice(src.text, raw_s, raw_e, options),
                    reason_code=(
                        "unanchored_unique_exact_match"
                        if layer_kind == "exact"
                        else "unanchored_unique_normalized_match"
                    ),
                    message="Quote uniquely located in source (no declared location provided).",
                ),
                False,
                True,
            )
        if len(scan.matches) >= 2:
            cands, truncated = _format_candidates(src, scan.matches, options.max_ambiguous_candidates)
            is_capped = scan.candidate_count_capped or truncated
            if is_capped:
                warnings.append(
                    f"{ref_id}: candidate list truncated or scan capped (shown {len(cands)}, scanned {len(scan.matches)}, capped={scan.candidate_count_capped})."
                )
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="ambiguous",
                    match_layer="none",
                    declared_location=None,
                    matched_location=None,
                    line_delta=None,
                    candidate_count=len(scan.matches),
                    candidates=cands,
                    candidate_count_capped=is_capped,
                    normalizations_applied=norms,
                    reason_code="multiple_matches_in_source",
                    message=f"Quote matched at least {len(scan.matches)} locations in source; refusing to guess.",
                ),
                False,
                True,
            )
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="mismatch",
                reason_code="quote_not_found",
                message="Quote was not found anywhere in the provided source text.",
            ),
            False,
            True,
        )

    # Case B: location is provided. Resolve against source bounds first.
    raw_start, raw_end, in_range = src.resolve_line_span_bounds(
        start_line, end_line, start_col, end_col
    )

    if not in_range:
        suggestion: dict[str, Any] | None = None
        if has_nonblank_quote and options.allow_relocation:
            layer_kind, scan, norms = _search_full_source(src, quote, options, budget)
            if scan.mapping_unavailable:
                suggestion = {
                    "kind": "normalization_mapping_unavailable",
                    "location": None,
                    "candidates": [],
                    "candidate_count": 0,
                    "candidate_count_capped": False,
                    "normalizations_applied": [],
                }
            elif scan.budget_exhausted:
                suggestion = {
                    "kind": "scan_budget_exhausted",
                    "location": None,
                    "candidates": [],
                    "candidate_count": 0,
                    "candidate_count_capped": False,
                    "normalizations_applied": [],
                }
            elif len(scan.matches) == 1:
                sug_s, sug_e = scan.matches[0]
                suggestion = {
                    "kind": (
                        "unique_exact_match"
                        if layer_kind == "exact"
                        else "unique_normalized_match"
                    ),
                    "location": src.raw_span_to_dict(sug_s, sug_e),
                    "candidates": [],
                    "candidate_count": 1,
                    "candidate_count_capped": False,
                    "normalizations_applied": norms,
                }
            elif len(scan.matches) >= 2:
                cands, truncated = _format_candidates(
                    src, scan.matches, options.max_ambiguous_candidates
                )
                is_capped = scan.candidate_count_capped or truncated
                if is_capped:
                    warnings.append(
                        f"{ref_id}: out_of_range suggestion candidates truncated or scan capped (shown {len(cands)}, scanned {len(scan.matches)}, capped={scan.candidate_count_capped})."
                    )
                suggestion = {
                    "kind": "ambiguous_candidates",
                    "location": None,
                    "candidates": cands,
                    "candidate_count": len(scan.matches),
                    "candidate_count_capped": is_capped,
                    "normalizations_applied": norms,
                }
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="out_of_range",
                match_layer="none",
                declared_location=declared_loc_dict,
                matched_location=None,
                line_delta=None,
                suggestion=suggestion,
                reason_code="location_out_of_range",
                message=f"Declared location exceeds bounds of source '{source_id}' ({src.line_count} line(s)).",
            ),
            True,
            has_nonblank_quote,
        )

    # In range, no quote -> honest location_only.
    if not has_nonblank_quote:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="location_only",
                match_layer="none",
                declared_location=declared_loc_dict,
                matched_location=None,
                line_delta=None,
                reason_code="no_quote_provided",
                message="Location is within source bounds, but no quote was provided to verify text.",
            ),
            True,
            False,
        )

    # In range with quote: verify declared span first (L1 exact -> L2 normalized).
    declared_slice = src.text[raw_start:raw_end]
    if has_cols:
        # Charge scan budget for explicit column-span comparison as well.
        _, col_truncated = budget.allocate(len(declared_slice))
        if col_truncated:
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    declared_location=declared_loc_dict,
                    reason_code="scan_budget_exhausted",
                    message="Global scan budget exhausted while checking explicit column span.",
                ),
                True,
                True,
            )
        if declared_slice == quote:
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="exact",
                    match_layer="L1_exact",
                    declared_location=declared_loc_dict,
                    matched_location=src.raw_span_to_dict(raw_start, raw_end),
                    line_delta=0,
                    candidate_count=1,
                    excerpt_preview=_preview_slice(src.text, raw_start, raw_end, options),
                    reason_code="exact_span_match",
                    message="Quote exactly matches declared line/column span.",
                ),
                True,
                True,
            )
        if _has_any_normalization(options):
            _, norm_truncated = budget.allocate(len(declared_slice))
            if norm_truncated:
                return (
                    _make_result(
                        ref_id=ref_id,
                        source_id=source_id,
                        status="unsupported",
                        declared_location=declared_loc_dict,
                        reason_code="scan_budget_exhausted",
                        message="Global scan budget exhausted during normalized explicit column-span check.",
                    ),
                    True,
                    True,
                )
            norm_slice = _normalize_text_simple(
                declared_slice,
                norm_le=options.normalize_line_endings,
                norm_ws=options.normalize_whitespace,
                norm_nfc=options.normalize_unicode_nfc,
            )
            norm_quote = _normalize_text_simple(
                quote,
                norm_le=options.normalize_line_endings,
                norm_ws=options.normalize_whitespace,
                norm_nfc=options.normalize_unicode_nfc,
            )
            if norm_quote and norm_slice == norm_quote:
                norms = _detect_normalizations_applied(declared_slice, quote, options)
                if norms is not None:
                    return (
                        _make_result(
                            ref_id=ref_id,
                            source_id=source_id,
                            status="normalized_match",
                            match_layer="L2_normalized",
                            declared_location=declared_loc_dict,
                            matched_location=src.raw_span_to_dict(raw_start, raw_end),
                            line_delta=0,
                            candidate_count=1,
                            normalizations_applied=norms,
                            excerpt_preview=_preview_slice(src.text, raw_start, raw_end, options),
                            reason_code="normalized_span_match",
                            message="Quote matches declared span after enabled normalization.",
                        ),
                        True,
                        True,
                    )
    else:
        # Line-range only: overlapping substring scan inside the declared line slice.
        slice_scan = _find_overlapping_raw(
            declared_slice,
            quote,
            base_offset=raw_start,
            max_scan=MAX_CANDIDATE_SCAN,
            budget=budget,
        )
        if slice_scan.budget_exhausted:
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="unsupported",
                    declared_location=declared_loc_dict,
                    reason_code="scan_budget_exhausted",
                    message="Global scan budget exhausted while checking declared line span.",
                ),
                True,
                True,
            )
        if len(slice_scan.matches) == 1:
            ms, me = slice_scan.matches[0]
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="exact",
                    match_layer="L1_exact",
                    declared_location=declared_loc_dict,
                    matched_location=src.raw_span_to_dict(ms, me),
                    line_delta=0,
                    candidate_count=1,
                    excerpt_preview=_preview_slice(src.text, ms, me, options),
                    reason_code="exact_slice_match",
                    message="Quote uniquely and exactly matches as a substring within declared line range.",
                ),
                True,
                True,
            )
        if len(slice_scan.matches) >= 2:
            cands, truncated = _format_candidates(
                src, slice_scan.matches, options.max_ambiguous_candidates
            )
            is_capped = slice_scan.candidate_count_capped or truncated
            if is_capped:
                warnings.append(
                    f"{ref_id}: candidate list truncated or scan capped inside declared slice (shown {len(cands)}, scanned {len(slice_scan.matches)}, capped={slice_scan.candidate_count_capped})."
                )
            return (
                _make_result(
                    ref_id=ref_id,
                    source_id=source_id,
                    status="ambiguous",
                    match_layer="none",
                    declared_location=declared_loc_dict,
                    matched_location=None,
                    line_delta=None,
                    candidate_count=len(slice_scan.matches),
                    candidates=cands,
                    candidate_count_capped=is_capped,
                    reason_code="multiple_matches_in_declared_span",
                    message=f"Quote appears at least {len(slice_scan.matches)} times inside the declared line range.",
                ),
                True,
                True,
            )

        if _has_any_normalization(options):
            norm_quote = _normalize_text_simple(
                quote,
                norm_le=options.normalize_line_endings,
                norm_ws=options.normalize_whitespace,
                norm_nfc=options.normalize_unicode_nfc,
            )
            if norm_quote:
                # Reuse cached full-source normalized view via O(log N) bisect slice.
                slice_view = src.get_normalized_slice(
                    raw_start,
                    raw_end,
                    norm_le=options.normalize_line_endings,
                    norm_ws=options.normalize_whitespace,
                    norm_nfc=options.normalize_unicode_nfc,
                )
                if not slice_view.consistent:
                    return (
                        _make_result(
                            ref_id=ref_id,
                            source_id=source_id,
                            status="unsupported",
                            declared_location=declared_loc_dict,
                            reason_code="normalization_mapping_unavailable",
                            message=(
                                "Normalized offset mapping diverges from standard normalization for the declared line range; "
                                "provide an explicit column span or disable NFC."
                            ),
                        ),
                        True,
                        True,
                    )
                if norm_quote != quote or slice_view.text != declared_slice:
                    norm_slice_scan = _find_overlapping_normalized(
                        src.text,
                        slice_view,
                        norm_quote,
                        options,
                        max_scan=MAX_CANDIDATE_SCAN,
                        budget=budget,
                    )
                    if norm_slice_scan.budget_exhausted:
                        return (
                            _make_result(
                                ref_id=ref_id,
                                source_id=source_id,
                                status="unsupported",
                                declared_location=declared_loc_dict,
                                reason_code="scan_budget_exhausted",
                                message="Global scan budget exhausted during normalized declared-span check.",
                            ),
                            True,
                            True,
                        )
                    if len(norm_slice_scan.matches) == 1:
                        ms, me = norm_slice_scan.matches[0]
                        norms = _detect_normalizations_applied(src.text[ms:me], quote, options)
                        if norms is not None:
                            return (
                                _make_result(
                                    ref_id=ref_id,
                                    source_id=source_id,
                                    status="normalized_match",
                                    match_layer="L2_normalized",
                                    declared_location=declared_loc_dict,
                                    matched_location=src.raw_span_to_dict(ms, me),
                                    line_delta=0,
                                    candidate_count=1,
                                    normalizations_applied=norms,
                                    excerpt_preview=_preview_slice(src.text, ms, me, options),
                                    reason_code="normalized_slice_match",
                                    message="Quote uniquely matches within declared line range after enabled normalization.",
                                ),
                                True,
                                True,
                            )
                    if len(norm_slice_scan.matches) >= 2:
                        cands, truncated = _format_candidates(
                            src, norm_slice_scan.matches, options.max_ambiguous_candidates
                        )
                        is_capped = norm_slice_scan.candidate_count_capped or truncated
                        ms0, me0 = norm_slice_scan.matches[0]
                        norms = _detect_normalizations_applied(src.text[ms0:me0], quote, options)
                        if norms is not None:
                            if is_capped:
                                warnings.append(
                                    f"{ref_id}: normalized candidate list truncated or scan capped inside declared slice (shown {len(cands)}, scanned {len(norm_slice_scan.matches)}, capped={norm_slice_scan.candidate_count_capped})."
                                )
                            return (
                                _make_result(
                                    ref_id=ref_id,
                                    source_id=source_id,
                                    status="ambiguous",
                                    match_layer="none",
                                    declared_location=declared_loc_dict,
                                    matched_location=None,
                                    line_delta=None,
                                    candidate_count=len(norm_slice_scan.matches),
                                    candidates=cands,
                                    candidate_count_capped=is_capped,
                                    normalizations_applied=norms,
                                    reason_code="multiple_normalized_matches_in_declared_span",
                                    message=f"Quote matches at least {len(norm_slice_scan.matches)} normalized spans inside declared line range.",
                                ),
                                True,
                                True,
                            )

    # Not matched at declared span.
    if not options.allow_relocation:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="mismatch",
                declared_location=declared_loc_dict,
                reason_code="declared_span_mismatch",
                message="Quote did not match at declared location and relocation is disabled.",
            ),
            True,
            True,
        )

    # L3 full-source relocation.
    layer_kind, scan, norms = _search_full_source(src, quote, options, budget)
    if scan.mapping_unavailable:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="unsupported",
                declared_location=declared_loc_dict,
                reason_code="normalization_mapping_unavailable",
                message=(
                    "Normalized offset mapping diverges from standard normalization for this source; "
                    "refusing to return false unique relocation or mismatch. Provide an explicit column span or disable NFC."
                ),
            ),
            True,
            True,
        )
    if scan.budget_exhausted:
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="unsupported",
                declared_location=declared_loc_dict,
                reason_code="scan_budget_exhausted",
                message="Global scan budget exhausted before full source could be checked; cannot claim unique relocation.",
            ),
            True,
            True,
        )
    if len(scan.matches) == 1:
        ms, me = scan.matches[0]
        matched_span = src.raw_span_to_dict(ms, me)
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="relocated",
                match_layer="L3_relocated",
                declared_location=declared_loc_dict,
                matched_location=matched_span,
                line_delta=matched_span["start_line"] - start_line,
                candidate_count=1,
                normalizations_applied=norms,
                excerpt_preview=_preview_slice(src.text, ms, me, options),
                reason_code=(
                    "relocated_exact_unique"
                    if layer_kind == "exact"
                    else "relocated_normalized_unique"
                ),
                message="Quote did not match at declared location, but uniquely matched elsewhere in source.",
            ),
            True,
            True,
        )
    if len(scan.matches) >= 2:
        cands, truncated = _format_candidates(src, scan.matches, options.max_ambiguous_candidates)
        is_capped = scan.candidate_count_capped or truncated
        if is_capped:
            warnings.append(
                f"{ref_id}: relocation candidate list truncated or scan capped (shown {len(cands)}, scanned {len(scan.matches)}, capped={scan.candidate_count_capped})."
            )
        return (
            _make_result(
                ref_id=ref_id,
                source_id=source_id,
                status="ambiguous",
                match_layer="none",
                declared_location=declared_loc_dict,
                matched_location=None,
                line_delta=None,
                candidate_count=len(scan.matches),
                candidates=cands,
                candidate_count_capped=is_capped,
                normalizations_applied=norms,
                reason_code="multiple_relocation_candidates",
                message=f"Quote did not match at declared location and matched at least {len(scan.matches)} locations in source.",
            ),
            True,
            True,
        )

    return (
        _make_result(
            ref_id=ref_id,
            source_id=source_id,
            status="mismatch",
            declared_location=declared_loc_dict,
            reason_code="quote_not_found",
            message="Quote did not match declared location and was not found elsewhere in source.",
        ),
        True,
        True,
    )


def _ratio(numerator: int, denominator: int, definition: str) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "value": None if denominator == 0 else round(numerator / denominator, 6),
        "definition": definition,
    }


def verify_source_references(
    sources: Any,
    references: Any,
    options: Any = None,
) -> dict[str, Any]:
    """Deterministically verify source quotes and line spans (L1-L3 only)."""
    parsed_opts, err_msg, err_code = _parse_options(options)
    if parsed_opts is None:
        return _error_envelope(err_msg or "Invalid options.", err_code or "INVALID_OPTIONS")

    if not isinstance(sources, list) or len(sources) == 0:
        return _error_envelope("sources must be a non-empty array.", "INVALID_SOURCES")
    if len(sources) > MAX_SOURCES:
        return _error_envelope(
            f"sources count exceeds limit ({MAX_SOURCES}).", "INPUT_LIMIT_EXCEEDED"
        )

    if not isinstance(references, list) or len(references) == 0:
        return _error_envelope("references must be a non-empty array.", "INVALID_REFERENCES")
    if len(references) > MAX_REFERENCES:
        return _error_envelope(
            f"references count exceeds limit ({MAX_REFERENCES}).", "INPUT_LIMIT_EXCEEDED"
        )

    sources_by_id: dict[str, SourceIndex] = {}
    total_source_chars = 0
    for idx, src in enumerate(sources):
        if not isinstance(src, dict):
            return _error_envelope(f"sources[{idx}] must be an object.", "INVALID_SOURCES")
        sid = src.get("id")
        if not isinstance(sid, str) or not sid.strip() or len(sid) > MAX_SOURCE_ID_LEN:
            return _error_envelope(
                f"sources[{idx}].id must be a non-empty string (<= {MAX_SOURCE_ID_LEN} chars).",
                "INVALID_SOURCES",
            )
        if sid in sources_by_id:
            return _error_envelope(f"Duplicate source.id: '{sid}'.", "DUPLICATE_SOURCE_ID")
        text = src.get("text")
        if not isinstance(text, str):
            return _error_envelope(f"sources[{idx}].text must be a string.", "INVALID_SOURCES")
        if len(text) > MAX_SOURCE_CHARS:
            return _error_envelope(
                f"sources[{idx}].text length exceeds limit ({MAX_SOURCE_CHARS} chars).",
                "INPUT_LIMIT_EXCEEDED",
            )
        total_source_chars += len(text)
        if total_source_chars > MAX_TOTAL_SOURCE_CHARS:
            return _error_envelope(
                f"Total source text length exceeds limit ({MAX_TOTAL_SOURCE_CHARS} chars).",
                "INPUT_LIMIT_EXCEEDED",
            )
        fmt = src.get("format", "plain_text")
        if not isinstance(fmt, str) or (
            fmt not in SUPPORTED_SOURCE_FORMATS and fmt not in UNSUPPORTED_SOURCE_FORMATS
        ):
            return _error_envelope(
                f"sources[{idx}].format must be one of plain_text/markdown/code/binary/unsupported.",
                "INVALID_SOURCES",
            )
        sources_by_id[sid] = SourceIndex(sid, text, fmt)

    seen_ref_ids: set[str] = set()
    total_quote_chars = 0
    refs_with_source = 0
    for idx, ref in enumerate(references):
        if not isinstance(ref, dict):
            return _error_envelope(f"references[{idx}] must be an object.", "INVALID_REFERENCES")
        rid = ref.get("ref_id")
        if not isinstance(rid, str) or not rid.strip() or len(rid) > MAX_REF_ID_LEN:
            return _error_envelope(
                f"references[{idx}].ref_id must be a non-empty string (<= {MAX_REF_ID_LEN} chars).",
                "INVALID_REFERENCES",
            )
        if rid in seen_ref_ids:
            return _error_envelope(f"Duplicate reference ref_id: '{rid}'.", "DUPLICATE_REF_ID")
        seen_ref_ids.add(rid)
        sid = ref.get("source_id")
        if not isinstance(sid, str) or not sid.strip() or len(sid) > MAX_SOURCE_ID_LEN:
            return _error_envelope(
                f"references[{idx}].source_id must be a non-empty string (<= {MAX_SOURCE_ID_LEN} chars).",
                "INVALID_REFERENCES",
            )
        if sid in sources_by_id:
            refs_with_source += 1
        label = ref.get("label")
        if label is not None and (not isinstance(label, str) or len(label) > MAX_LABEL_LEN):
            return _error_envelope(
                f"references[{idx}].label must be a string (<= {MAX_LABEL_LEN} chars) or null.",
                "INVALID_REFERENCES",
            )
        quote = ref.get("quote")
        if isinstance(quote, str):
            if len(quote) > MAX_QUOTE_CHARS:
                return _error_envelope(
                    f"references[{idx}].quote length exceeds limit ({MAX_QUOTE_CHARS} chars).",
                    "INPUT_LIMIT_EXCEEDED",
                )
            total_quote_chars += len(quote)
            if total_quote_chars > MAX_TOTAL_QUOTE_CHARS:
                return _error_envelope(
                    f"Total quote length exceeds limit ({MAX_TOTAL_QUOTE_CHARS} chars).",
                    "INPUT_LIMIT_EXCEEDED",
                )

    budget = ScanBudget(remaining_chars=MAX_TOTAL_SCAN_CHARS)
    warnings: list[str] = []
    results: list[dict[str, Any]] = []
    status_counts: dict[str, int] = {status: 0 for status in ALL_STATUSES}
    refs_with_location_and_quote = 0
    refs_with_quote = 0

    for ref in references:
        item, has_loc, has_quote = _evaluate_reference(ref, sources_by_id, parsed_opts, budget, warnings)
        results.append(item)
        status_counts[item["status"]] += 1
        if has_quote:
            refs_with_quote += 1
        if has_loc and has_quote:
            refs_with_location_and_quote += 1

    total_refs = len(results)
    exact_n = status_counts["exact"]
    norm_n = status_counts["normalized_match"]
    reloc_n = status_counts["relocated"]
    loc_n = status_counts["located"]
    loc_only_n = status_counts["location_only"]
    unsup_n = status_counts["unsupported"]

    metrics = {
        "overall_exact_rate": _ratio(
            exact_n,
            total_refs,
            "exact / total_references",
        ),
        "overall_match_rate": _ratio(
            exact_n + norm_n + reloc_n + loc_n,
            total_refs,
            "(exact + normalized_match + relocated + located) / total_references",
        ),
        "anchored_quote_match_rate": _ratio(
            exact_n + norm_n,
            refs_with_location_and_quote,
            "(exact + normalized_match) / refs_with_location_and_quote (includes missing_source and out_of_range)",
        ),
        "source_coverage_rate": _ratio(
            refs_with_source,
            total_refs,
            "refs_whose_source_id_exists_in_sources / total_references (independent of status precedence)",
        ),
        "quote_coverage_rate": _ratio(
            refs_with_quote,
            total_refs,
            "refs_with_nonblank_quote / total_references",
        ),
        "unverifiable_rate": _ratio(
            loc_only_n + unsup_n,
            total_refs,
            "(location_only + unsupported) / total_references (excludes ambiguous, mismatch, out_of_range, missing_source)",
        ),
    }

    return {
        "success": True,
        "schema_version": SCHEMA_VERSION,
        "verification_scope": VERIFICATION_SCOPE,
        "semantic_support": SEMANTIC_SUPPORT,
        "source_authenticity": SOURCE_AUTHENTICITY,
        "results": results,
        "summary": {
            "total_references": total_refs,
            "status_counts": status_counts,
            "metrics": metrics,
            "metrics_note": (
                "Each metric explicitly provides numerator, denominator, and value (null when denominator == 0). "
                "overall_match_rate does not imply uniqueness or semantic entailment."
            ),
        },
        "input_stats": {
            "source_count": len(sources_by_id),
            "reference_count": total_refs,
            "total_source_chars": total_source_chars,
            "total_quote_chars": total_quote_chars,
            "scan_chars_used": MAX_TOTAL_SCAN_CHARS - budget.remaining_chars,
            "scan_budget_chars": MAX_TOTAL_SCAN_CHARS,
            "scan_budget_exhausted": budget.exhausted_ever,
        },
        "warnings": warnings,
    }
