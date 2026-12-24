"""Minimal payment retry service (refactored with header comments)."""

from __future__ import annotations

DEFAULT_MAX_BACKOFF = 60


def normalize_currency(code: str) -> str:
    return code.strip().upper()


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
    return min(DEFAULT_MAX_BACKOFF, 2 ** attempt)
