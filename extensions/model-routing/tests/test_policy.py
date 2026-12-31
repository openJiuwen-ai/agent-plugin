import asyncio
from unittest.mock import AsyncMock

import pytest

from package.routing import policy


@pytest.mark.parametrize("prompt,score", [
    ("继续", -1),
    ("用Python实现快速排序", 25),
    ("请分析为什么冬季气温低于夏季，并逐步解释原因。", 40),
    ("请用 Python 写一个函数，解析 CSV 文件并按日期排序，给出完整测试用例。", 45),
])
def test_source_parity(prompt, score):
    assert asyncio.run(policy.classify(prompt))[0] == score
    assert asyncio.run(policy.evaluate(prompt))[0] is (score >= 40)


@pytest.mark.parametrize("score", [39, 40, 101, None, True, "40"])
def test_threshold(monkeypatch, score):
    monkeypatch.setattr(policy, "classify", AsyncMock(return_value=(score, "coding", "medium")))
    assert asyncio.run(policy.evaluate("test"))[0] is (score == 40)


def test_unique_target():
    item = {"model_name": "glm-5.3", "model_id": "B", "enabled": True}
    name = policy.load_target()
    assert name == "GLM-5.3"
    assert policy.choose([item], "A", name) == ("B", "candidate")
    assert policy.choose([item], "B", name) == (None, "already_baseline")
    for patch in ({"model_id": ""}, {"enabled": False}, {"model_name": "glm-5.30"}):
        assert policy.choose([{**item, **patch}], "A", name)[0] is None
    duplicate = dict(item, model_name="GLM-5.3", model_id="C")
    assert policy.choose([item, duplicate], "A", name) == (None, "target_ambiguous")


@pytest.mark.parametrize("content", [None, "{", "null", "{}", '{"target_model": 1}', '{"target_model":" "}'])
def test_missing_or_invalid_config(monkeypatch, tmp_path, content):
    monkeypatch.setattr(policy, "CONFIG", tmp_path / "config.json")
    if content is not None:
        policy.CONFIG.write_text(content, encoding="utf-8")
    assert policy.load_target() is None
