"""Scan and judge without storing per-session state in the package."""

import json
import re
from pathlib import Path

from .literal import LoopDetector, normalize

START = 30000
WINDOW = 4096
STEP = WINDOW // 2
SEMANTIC = 10000
HISTORY = 20000
DETECTOR = LoopDetector(min_text_length=WINDOW)
PROMPTS = {
    name: (Path(__file__).parent / "prompts" / (name + ".md")).read_text(
        encoding="utf8"
    )
    for name in ("semantic", "review")
}


def literal(text, offset, *, reviewed_until=0):
    hit = DETECTOR.detect(text)
    if not hit.detected:
        return None
    if hit.mode == "similar_clauses" and reviewed_until > offset:
        # A shifted final window can still contain the entire reviewed group.
        if hit.end_pos <= len(normalize(text[: reviewed_until - offset])):
            return None
    # Translate a normalized position back into raw channel coordinates.
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        if len(normalize(text[:mid])) <= hit.start_pos:
            lo = mid + 1
        else:
            hi = mid
    start = max(0, lo - 1)
    if not normalize(text[start:]).startswith(normalize(text)[hit.start_pos :][:16]):
        return None
    return {
        "start": offset + start,
        "repetition_mode": hit.mode,
        "repetition_count": hit.count,
        "repetition_threshold": hit.threshold,
        "abnormal": True,
        "primary_fault": "literal_repetition",
    }


def plan(data, window):
    state = dict(data.checkpoint_state or {})
    previous = data.last_background_result
    if previous and previous["job_id"] != state.get("job_id"):
        state.update(previous["state"])
        state["job_id"] = previous["job_id"]
    end = window.end
    last = state.get("evaluated_end", 0)
    next_literal = state.get("next_literal", START)
    hit = None
    excerpt_start = max(window.start, end - WINDOW)
    if end >= next_literal or data.final:
        hit = literal(
            window.text[-WINDOW:],
            end - min(len(window.text), WINDOW),
            reviewed_until=state.get("reviewed_clauses", 0) if data.final else 0,
        )
        next_literal = end + STEP
    state["next_literal"] = next_literal
    payload = None
    semantic_due = (
        end - last >= SEMANTIC
        and not data.in_flight
        and not (data.streaming and data.final)
    )
    start = max(last, window.start)
    if not hit and semantic_due:
        excerpt_start = start
        hit = literal(window.text[start - window.start :], start)
    if hit:
        payload = {"check_type": "review", "evidence": hit, "start": excerpt_start}
    elif semantic_due:
        payload = {"check_type": "semantic", "start": start}
    if payload:
        payload["progress_exempt_count"] = state.get("progress_exempt_count", 0)
    next_semantic = (end if payload else last) + SEMANTIC
    at = min(next_literal, next_semantic) if next_semantic > end else next_literal
    return state, at, payload


def verdict(content):
    if not isinstance(content, str):
        return None
    try:
        data = json.loads(
            re.sub(r"^\x60\x60\x60(?:json)?|\x60\x60\x60$", "", content.strip())
        )
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("abnormal") is not True:
        return None
    fault = data.get("primary_fault")
    confidence = data.get("confidence")
    if fault not in ("semantic_deadlock", "text_degradation"):
        return None
    if type(confidence) not in (float, int) or not 0.9 <= confidence <= 1:
        return None
    if fault == "semantic_deadlock" and type(data.get("has_progress")) is not bool:
        return None
    return data


async def judge(ops, name, excerpt, **evidence):
    messages = [
        {"role": "system", "content": PROMPTS[name]},
        {
            "role": "user",
            "content": json.dumps(
                {"thinking_excerpt": excerpt, **evidence}, ensure_ascii=False
            ),
        },
    ]
    # Thinking models charge reasoning against the same completion budget.
    budget = 2048 if len(excerpt) > WINDOW else 512
    result = await ops.model.invoke(messages=messages, stream=False, max_tokens=budget)
    if result.get("finish_reason") == "length" and budget < 2048:
        result = await ops.model.invoke(messages=messages, stream=False, max_tokens=2048)
    if result.get("finish_reason") == "length":
        return None
    return verdict(result["content"])
