"""Package configuration and local routing policy."""

import json
from pathlib import Path

from .classifier import CONTINUATION_CATEGORY, classify

THRESHOLD = 40
CONFIG = Path(__file__).resolve().parents[1] / "config.json"


def load_target():
    """Only the shipped config supplies the default. Never guess a replacement."""
    try:
        config = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None
    name = config.get("target_model") if isinstance(config, dict) else None
    return name.strip() if isinstance(name, str) and name.strip() else None


async def evaluate(text):
    score, category, difficulty = await classify(text)
    eligible = (category != CONTINUATION_CATEGORY and type(score) is int
                and THRESHOLD <= score <= 100)
    return eligible, score, category, difficulty


def choose(models, baseline_id, target_name):
    """Resolve exactly one enabled name, retaining the catalog's actual ID."""
    matches = [
        item for item in models if item.get("enabled") is True
        and isinstance(item.get("model_name"), str)
        and item["model_name"].casefold() == target_name.casefold()
    ]
    if not matches:
        return None, "target_unavailable"
    if len(matches) > 1:
        return None, "target_ambiguous"
    target = matches[0].get("model_id")
    if not isinstance(target, str) or not target.strip():
        return None, "invalid_model_id"
    if target == baseline_id:
        return None, "already_baseline"
    return target, "candidate"
