# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.
"""Stateless literal checks ported from agent-core dev-stable llm_thinking_loop."""

import logging
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Optional

logger = logging.getLogger(__name__)
# --- LoopDetector constants (thinking_loop_lock_rail.py) ---
MIN_CLAUSE_LEN = 5
SUFFIX_CYCLE_MIN_PATTERN_LEN = 10
SUFFIX_CYCLE_MAX_PATTERN_LEN = 150
SUFFIX_CYCLE_TAIL_WINDOW = 600

# --- L2 fuzzy tier guardrails (incident 23a3d8a4 / obs-wiki) ---
# Exact canonical grouping runs first; fuzzy clustering is a fallback only,
# and must clear: digit-preserving keys, min window coverage, and extra
# evidence when the cluster differs in numbering alone.
FUZZY_CLUSTER_MIN_COVERAGE = 0.4
FUZZY_CLUSTER_MAX_CLAUSES = 200

_CODE_FENCE_RE = re.compile(r"```[\w]*\n.*?```", re.DOTALL)
_CLAUSE_SPLIT_RE = re.compile(r"[。！？\n]+")
# Delete separators (underscore, punctuation, whitespace) — do NOT replace with
# spaces — so xxx_0 → xxx0 and stays one identifier token after findall.
_NON_LEXICAL_CHAR_RE = re.compile(r"[^a-zA-Z0-9\u4e00-\u9fff]+")
# Keep digits glued to letters (p2, v1, xxx0); bare counts (2650字) stay out.
_LEXICAL_TOKEN_RE = re.compile(r"[a-zA-Z]+[0-9]*|[0-9]+[a-zA-Z]+|[\u4e00-\u9fff]+")
_NORMALIZE_PREFIX_RE = re.compile(r"(^|\n)\s*(\d+[.)]\s*|step\s+[\dA-Z]+:\s*)")


@dataclass
class DetectionResult:
    detected: bool = False
    start_pos: int = 0
    mode: str = ""
    count: int = 0
    threshold: int = 0
    end_pos: int = 0


def is_degenerate(text: str) -> bool:
    if not text:
        return True
    stripped = text.strip()
    if not stripped:
        return True
    unique_chars = set(stripped.replace(" ", "").replace("\n", "").replace("\t", ""))
    if len(unique_chars) <= 2:
        return True
    total = len(text)
    whitespace = sum(1 for c in text if c.isspace())
    if total > 0 and whitespace / total >= 0.7:
        return True
    return False


def _strip_code_fences(text: str) -> str:
    return _CODE_FENCE_RE.sub("", text)


def _extract_lexical_key(clause: str) -> str:
    if not clause:
        return ""
    lowered = clause.lower()
    compact = _NON_LEXICAL_CHAR_RE.sub("", lowered)
    tokens = _LEXICAL_TOKEN_RE.findall(compact)
    return " ".join(tokens)


def _clause_lexical_char_len(clause: str) -> int:
    return len(_extract_lexical_key(clause).replace(" ", ""))


def _split_clauses(text: str) -> list[str]:
    cleaned = _strip_code_fences(text)
    parts = _CLAUSE_SPLIT_RE.split(cleaned)
    clauses: list[str] = []
    for part in parts:
        stripped = part.strip()
        if len(stripped) <= MIN_CLAUSE_LEN:
            continue
        if _clause_lexical_char_len(stripped) <= MIN_CLAUSE_LEN:
            continue
        clauses.append(stripped)
    return clauses


def _clause_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    key_a = _extract_lexical_key(a)
    key_b = _extract_lexical_key(b)
    if not key_a or not key_b:
        return 0.0
    if (
        len(key_a.replace(" ", "")) <= MIN_CLAUSE_LEN
        or len(key_b.replace(" ", "")) <= MIN_CLAUSE_LEN
    ):
        return 0.0
    return SequenceMatcher(None, key_a, key_b).ratio()


def _clause_positions_in_text(text: str, clauses: list[str]) -> list[int]:
    positions: list[int] = []
    search_from = 0
    for clause in clauses:
        idx = text.find(clause, search_from)
        if idx < 0:
            idx = search_from
        positions.append(idx)
        search_from = idx + max(1, len(clause))
    return positions


def normalize(text: str) -> str:
    if not text:
        return text
    try:
        text = text.lower()
        text = re.sub(r"[^\S\n]+", " ", text)
        text = _NORMALIZE_PREFIX_RE.sub(r"\1", text)
        return text
    except Exception:
        return text


def _strategy_suffix_cycle(
    text: str,
    threshold: int,
    tail: int = SUFFIX_CYCLE_TAIL_WINDOW,
    min_p: int = SUFFIX_CYCLE_MIN_PATTERN_LEN,
    max_p: int = SUFFIX_CYCLE_MAX_PATTERN_LEN,
) -> Optional[DetectionResult]:
    if len(text) < threshold * min_p:
        return None
    tail_text = text[-tail:]
    max_period = min(max_p, len(tail_text) // threshold)
    if max_period < min_p:
        return None
    for p_len in range(min_p, max_period + 1):
        pat = tail_text[-p_len:]
        if is_degenerate(pat):
            continue
        repeats = 0
        i = len(tail_text) - p_len
        while i >= 0:
            if tail_text[i : i + p_len] == pat:
                repeats += 1
                if repeats >= threshold:
                    break
                i -= p_len
            else:
                break
        if repeats >= threshold:
            offset_in_tail = len(tail_text) - repeats * p_len
            start_pos = max(0, len(text) - len(tail_text) + offset_in_tail)
            return DetectionResult(
                detected=True,
                start_pos=start_pos,
                mode="suffix_cycle",
                count=repeats,
                threshold=threshold,
            )
    return None


def _clause_canonical(clause: str) -> str:
    """Canonical clause form for the byte-identity repetition edge.

    Reuses window-level normalize semantics at clause granularity — case
    folding, whitespace collapsing, clause-head enumerating prefixes
    (``1.`` / ``2)`` / ``Step 3:``) are stripped — while digits stay
    PRESERVED, unlike the digit-collapsing lexical key. Enumerated
    variants (``第1步：检查配置`` vs ``第2步：检查配置``) therefore remain
    distinct and no longer fold into one repetition group.
    """
    if not clause:
        return ""
    return normalize(clause).strip()


def _fuzzy_clause_key(clause: str) -> str:
    """Digit-preserving clause key for the L2 fuzzy tier.

    Unlike ``_extract_lexical_key`` (which drops bare digits), order markers
    and numbers stay in the key so ``第1步：检查配置`` and ``第2步：检查配置``
    never collapse into the same token.
    """
    if not clause:
        return ""
    return re.sub(r"\s+", " ", clause.lower()).strip()


def _digit_free_key(key: str) -> str:
    return re.sub(r"[0-9]+", "", key)


def _largest_fuzzy_cluster(
    clauses: list[str],
    sim_threshold: float,
) -> Optional[list[int]]:
    """Union-find near-duplicate clustering (L2 fuzzy tier).

    Returns the largest connected component, or None when the window is too
    large to bound the O(n^2) comparison cost.
    """
    if not clauses or len(clauses) > FUZZY_CLUSTER_MAX_CLAUSES:
        return None
    keys = [_fuzzy_clause_key(clause) for clause in clauses]
    # Each distinct character absent on the other side costs at least
    # one unmatched character. Colliding buckets can only weaken this bound.
    masks = [sum(1 << bucket for bucket in {ord(c) % 256 for c in key}) for key in keys]
    n = len(clauses)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i in range(n):
        ki = keys[i]
        if len(ki) <= MIN_CLAUSE_LEN:
            continue
        for j in range(i + 1, n):
            kj = keys[j]
            if len(kj) <= MIN_CLAUSE_LEN:
                continue
            # ratio <= 2*min/(len_i+len_j); skip impossible pairs cheaply.
            if 2 * min(len(ki), len(kj)) / (len(ki) + len(kj)) < sim_threshold:
                continue
            possible = min(
                len(ki) - (masks[i] & ~masks[j]).bit_count(),
                len(kj) - (masks[j] & ~masks[i]).bit_count(),
            )
            if 2 * possible / (len(ki) + len(kj)) < sim_threshold:
                continue
            if SequenceMatcher(None, ki, kj).ratio() >= sim_threshold:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[rj] = ri

    clusters: dict[int, list[int]] = {}
    for i in range(n):
        clusters.setdefault(find(i), []).append(i)
    return max(clusters.values(), key=len) if clusters else None


def _strategy_similar_clauses(
    text: str,
    threshold: int,
    sim_threshold: float,
) -> Optional[DetectionResult]:
    clauses = _split_clauses(text)
    if len(clauses) < threshold:
        return None

    # Tier 1 (exact, incident 23a3d8a4): only byte-identical canonical
    # clauses count — enum variants and paraphrases must not fold here.
    groups: dict[str, list[int]] = {}
    for idx, clause in enumerate(clauses):
        canonical = _clause_canonical(clause)
        if not canonical:
            continue
        groups.setdefault(canonical, []).append(idx)
    best_group = max(groups.values(), key=len) if groups else []
    if len(best_group) >= threshold:
        positions = _clause_positions_in_text(text, clauses)
        return DetectionResult(
            detected=True,
            start_pos=min(positions[i] for i in best_group),
            end_pos=max(positions[i] + len(clauses[i]) for i in best_group),
            mode="similar_clauses",
            count=len(best_group),
            threshold=threshold,
        )

    # Tier 2 (fuzzy): non-contiguous near-duplicates with digit-preserving
    # keys. Guardrails: the cluster must cover a meaningful share of the
    # window, and a cluster that differs only in numbering needs extra
    # evidence (it may just be an enumerated list, not a loop).
    cluster = _largest_fuzzy_cluster(clauses, sim_threshold)
    if cluster is None or len(cluster) < threshold:
        return None
    if len(cluster) / len(clauses) < FUZZY_CLUSTER_MIN_COVERAGE:
        return None
    fuzzy_keys = [_fuzzy_clause_key(clauses[i]) for i in cluster]
    if len({_digit_free_key(key) for key in fuzzy_keys}) == 1:
        # Only numbering differs — an enumerated list, not a loop.
        # Leave these gray shapes to the L3 semantic judge.
        return None

    positions = _clause_positions_in_text(text, clauses)
    return DetectionResult(
        detected=True,
        start_pos=min(positions[i] for i in cluster),
        end_pos=max(positions[i] + len(clauses[i]) for i in cluster),
        mode="similar_clauses",
        count=len(cluster),
        threshold=threshold,
    )


@dataclass
class LoopDetector:
    """Literal loop detector — suffix_cycle → similar_clauses (stateless)."""

    min_text_length: int = 80
    # Applies to the L2 fuzzy fallback tier only; the exact canonical tier
    # (which runs first) does not use it.
    similar_clause_sim_threshold: float = 0.95
    tail_window_chars: int = SUFFIX_CYCLE_TAIL_WINDOW
    min_pattern_chars: int = SUFFIX_CYCLE_MIN_PATTERN_LEN
    max_pattern_chars: int = SUFFIX_CYCLE_MAX_PATTERN_LEN
    _strategies: list = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        sim_th = self.similar_clause_sim_threshold
        tail = self.tail_window_chars
        min_p = self.min_pattern_chars
        max_p = self.max_pattern_chars
        self._strategies = [
            (
                "suffix_cycle",
                lambda text, threshold: _strategy_suffix_cycle(
                    text,
                    threshold,
                    tail=tail,
                    min_p=min_p,
                    max_p=max_p,
                ),
            ),
            (
                "similar_clauses",
                lambda text, threshold: _strategy_similar_clauses(
                    text,
                    threshold,
                    sim_threshold=sim_th,
                ),
            ),
        ]

    def detect(self, text: str, threshold: int = 5) -> DetectionResult:
        if not text or len(text) < self.min_text_length:
            return DetectionResult(detected=False, threshold=threshold)
        if is_degenerate(text):
            return DetectionResult(detected=False, threshold=threshold)
        norm = normalize(text)
        for _mode_name, strategy in self._strategies:
            try:
                result = strategy(norm, threshold)
            except Exception:
                logger.debug(
                    "[LoopDetector] strategy %s failed",
                    _mode_name,
                    exc_info=True,
                )
                result = None
            if result is not None:
                return result
        return DetectionResult(detected=False, threshold=threshold)
