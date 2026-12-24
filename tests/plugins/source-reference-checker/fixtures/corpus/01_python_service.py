"""Minimal payment retry service used as an independent test corpus."""

from __future__ import annotations


def parse_amount(raw: str) -> int | None:
    if not raw.strip():
        return None
    value = int(raw)
    if value < 0:
        return None
    return value


def compute_backoff(attempt: int) -> int:
    if attempt <= 0:
        return 0
    return min(60, 2 ** attempt)
