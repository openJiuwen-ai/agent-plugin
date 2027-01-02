# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""tool-result-projection 行为测试。"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import inspect
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_DIR = REPO_ROOT / "plugins" / "tool-result-projection"
TOOL_PATH = PLUGIN_DIR / "tools" / "project_tool_result_tool.py"
RAIL_PATH = PLUGIN_DIR / "rails" / "tool_result_budget_rail.py"

_DUMMY_SECRET = "sk-live-" + "abcdefgh"
_DUMMY_AWS = "AKIA" + "IOSFODNN7EXAMPLE"
_PEM_BEGIN = "-----BEGIN " + "RSA PRIVATE KEY-----"
_PEM_END = "-----END " + "RSA PRIVATE KEY-----"
_DUMMY_ACCESS_TOKEN = "secretVal" + "ue123456"
_DUMMY_KV_KEY = "x-api-" + "key"
_DUMMY_KV_SECRET = "secret" + "Value123456"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load(TOOL_PATH, "project_tool_result_tool_under_test").ProjectToolResultTool()


@pytest.fixture(scope="module")
def rail_module():
    return _load(RAIL_PATH, "tool_result_budget_rail_under_test")


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "project_tool_result"
    assert tool.card.input_params["properties"]["result"]["type"] == "string"


def test_missing_result(tool):
    assert _invoke(tool)["success"] is False


def test_invalid_budget(tool):
    for name in ("max_chars", "max_array_items", "max_object_keys", "max_depth", "max_total_chars"):
        for bad in (0, -1):
            assert _invoke(tool, result="{}", **{name: bad})["success"] is False
    assert _invoke(tool, result="{}", max_depth=101)["success"] is False
    assert _invoke(tool, result="{}", sensitive_keys="bad")["success"] is False


def test_redacts_bearer_and_nested_keys(tool):
    payload = {
        "headers": {"Authorization": "Bearer abcDEF123456xyz", "Content-Type": "application/json"},
        "nested": [{"api_key": _DUMMY_SECRET, "note": "Token secretTokenValue123"}],
    }
    res = _invoke(tool, result=json.dumps(payload))
    assert res["success"] is True
    assert res["redacted"] is True
    assert "abcDEF123456xyz" not in res["projected"]
    assert _DUMMY_SECRET not in res["projected"]
    assert "secretTokenValue123" not in res["projected"]
    data = json.loads(res["projected"])
    assert data["headers"]["Authorization"] == "[REDACTED]"
    assert data["headers"]["Content-Type"] == "application/json"
    assert data["nested"][0]["api_key"] == "[REDACTED]"
    assert "Token [REDACTED]" in data["nested"][0]["note"]
    assert res["stats"]["redacted_keys"] == 2
    assert res["stats"]["redacted_values"] == 1


def test_safe_token_fields_are_not_over_redacted(tool):
    res = _invoke(
        tool,
        result=json.dumps(
            {
                "max_tokens": 4096,
                "token_count": 12,
                "tokenizer": "bpe",
                "access_token": _DUMMY_ACCESS_TOKEN,
            }
        ),
    )
    assert res["success"] is True
    data = json.loads(res["projected"])
    assert data["max_tokens"] == 4096
    assert data["token_count"] == 12
    assert data["tokenizer"] == "bpe"
    assert data["access_token"] == "[REDACTED]"


def test_embedded_json_string_keys_are_redacted(tool):
    inner = json.dumps({"api_key": _DUMMY_SECRET, "authorization": "Bearer xyzABC123456"})
    res = _invoke(tool, result=json.dumps({"body": inner}))
    assert res["success"] is True
    assert _DUMMY_SECRET not in res["projected"]
    assert "xyzABC123456" not in res["projected"]
    assert res["redacted"] is True


def test_redacts_kv_aws_and_pem_without_scheme(tool):
    text = (
        "query ?api_key=" + _DUMMY_SECRET
        + " AWS AccessKeyId=" + _DUMMY_AWS + " "
        + _PEM_BEGIN + "FAKEKEYDATA" + _PEM_END
    )
    res = _invoke(tool, result=text)
    assert res["success"] is True
    assert _DUMMY_SECRET not in res["projected"]
    assert _DUMMY_AWS not in res["projected"]
    assert "FAKEKEYDATA" not in res["projected"]
    assert res["redacted"] is True


def test_bytes_value_is_redacted(tool):
    # 真正传 bytes 入参（工具输入允许任意 JSON 值），验证脱敏与裁剪行为。
    res = asyncio.run(tool.invoke({"result": {"blob": b"Bearer SUPERSECRETVALUE123"}}))
    assert res["success"] is True
    assert json.loads(res["projected"])["blob"] == "[REDACTED]"
    assert "SUPERSECRETVALUE123" not in res["projected"]
    assert res["redacted"] is True
    assert res["stats"]["redacted_values"] == 1
    assert res["truncated"] is False

    # 多个 bytes 值与裁剪预算同时生效时，bytes 脱敏且统计真实裁剪数
    # （max_array_items=1 时预留 1 个标记槽，不保留原条目）。
    res2 = asyncio.run(
        tool.invoke({"result": {"blobs": [b"raw-secret-" + b"x" * 20] * 5}, "max_array_items": 1})
    )
    assert res2["success"] is True
    data = json.loads(res2["projected"])
    assert data["blobs"] == [{"__truncated__": "5 array item(s) omitted"}]
    assert res2["stats"]["redacted_values"] == 0
    assert res2["stats"]["array_items_dropped"] == 5
    assert res2["truncated"] is True

    # 预算 > 1 时保留条目并真实脱敏 bytes，同时裁掉其余条目。
    res3 = asyncio.run(
        tool.invoke({"result": {"blobs": [b"raw-secret-" + b"x" * 20] * 5}, "max_array_items": 3})
    )
    assert res3["success"] is True
    data3 = json.loads(res3["projected"])
    assert data3["blobs"] == ["[REDACTED]", "[REDACTED]", {"__truncated__": "3 array item(s) omitted"}]
    assert res3["stats"]["redacted_values"] == 2
    assert res3["stats"]["array_items_dropped"] == 3
    assert res3["truncated"] is True


def test_basic_and_uppercase_keys(tool):
    res = _invoke(
        tool,
        result=json.dumps({"AUTHORIZATION": "Basic dXNlcjpwYXNzMTIzNDU2", "Set-Cookie": "sid=abc123456"}),
    )
    assert res["success"] is True
    data = json.loads(res["projected"])
    assert data["AUTHORIZATION"] == "[REDACTED]"
    assert data["Set-Cookie"] == "[REDACTED]"
    assert res["redacted"] is True


def test_caps_arrays_objects_depth_chars_and_total(tool):
    payload = {"items": list(range(100)), "meta": {f"k{i}": i for i in range(80)}, "text": "x" * 500}
    res = _invoke(
        tool,
        result=json.dumps(payload),
        max_array_items=5,
        max_object_keys=6,
        max_chars=20,
        max_total_chars=200,
    )
    assert res["success"] is True
    assert res["truncated"] is True
    assert len(res["projected"]) <= 200
    assert res["stats"]["total_chars_truncated"] == 216 - len(res["projected"])
    assert res["stats"]["total_chars_truncated"] > 0
    assert res["stats"]["array_items_dropped"] == 96
    assert res["stats"]["object_keys_dropped"] == 75
    assert res["stats"]["chars_truncated"] == 480


def test_reserved_marker_slots_keep_key_and_item_caps(tool):
    payload = {"items": list(range(30)), "meta": {f"k{i}": i for i in range(30)}}
    res = _invoke(tool, result=json.dumps(payload), max_array_items=5, max_object_keys=6)
    assert res["success"] is True
    data = json.loads(res["projected"])
    assert len(data["items"]) == 5
    assert len(data["meta"]) == 6
    assert "__truncated__" in data["items"][-1]
    assert "__truncated__" in data["meta"]


def test_one_slot_caps_keep_truncated_marker_only(tool):
    payload = {"items": list(range(10)), "meta": {f"k{i}": i for i in range(10)}}
    obj_res = _invoke(tool, result=json.dumps(payload["meta"]), max_object_keys=1)
    assert obj_res["success"] is True
    obj = json.loads(obj_res["projected"])
    assert len(obj) == 1
    assert "__truncated__" in obj
    assert obj_res["stats"]["object_keys_dropped"] == 10

    arr_res = _invoke(tool, result=json.dumps(payload["items"]), max_array_items=1)
    assert arr_res["success"] is True
    arr = json.loads(arr_res["projected"])
    assert len(arr) == 1
    assert "__truncated__" in arr[0]
    assert arr_res["stats"]["array_items_dropped"] == 10


def test_depth_cap(tool):
    nested = "leaf"
    for _ in range(10):
        nested = {"n": nested}
    res = _invoke(tool, result=json.dumps(nested), max_depth=3)
    assert res["success"] is True
    assert res["truncated"] is True
    assert res["stats"]["depth_truncated"] >= 1


def test_extra_sensitive_keys(tool):
    res = _invoke(tool, result=json.dumps({"tenant_cred": "VALUE123456"}), sensitive_keys=["tenant_cred"])
    assert res["success"] is True
    assert json.loads(res["projected"])["tenant_cred"] == "[REDACTED]"


def test_plain_text_credential_redaction(tool):
    res = _invoke(tool, result="request sent with Authorization: Bearer SUPERSECRETVALUE123 done")
    assert res["success"] is True
    assert "SUPERSECRETVALUE123" not in res["projected"]
    assert "Bearer [REDACTED]" in res["projected"]


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"result": '{"a": 1}'})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True


def test_rail_injects_and_removes_section(rail_module):
    from openjiuwen.harness.rails.base import DeepAgentRail
    from openjiuwen.harness.prompts import PromptSection

    rail = rail_module.ToolResultBudgetRail()
    assert isinstance(rail, DeepAgentRail)
    sections = {}
    add_calls: list[str] = []
    remove_calls: list[str] = []

    class Builder:
        def __init__(self, store=None):
            self.store = sections if store is None else store

        def add_section(self, section):
            assert isinstance(section, PromptSection)
            add_calls.append(section.name)
            self.store[section.name] = section

        def remove_section(self, name):
            remove_calls.append(name)
            self.store.pop(name, None)

    agent = SimpleNamespace(system_prompt_builder=Builder())
    rail.init(agent)
    ctx = SimpleNamespace(agent=agent)
    asyncio.run(rail.before_model_call(ctx))
    assert "tool_result_budget_guide" in sections
    asyncio.run(rail.before_model_call(ctx))
    assert add_calls.count("tool_result_budget_guide") == 1
    assert "tool_result_budget_guide" in remove_calls
    assert len(sections) == 1

    # 同一 rail 实例复用到新 agent 时，init 应清理旧 builder 并允许再次注入
    # （不先调用 uninit，直接断言 init 的清理效果）。
    sections2: dict[str, object] = {}
    builder2 = Builder(sections2)
    agent2 = SimpleNamespace(system_prompt_builder=builder2)
    rail.init(agent2)
    assert "tool_result_budget_guide" not in sections
    asyncio.run(rail.before_model_call(SimpleNamespace(agent=agent2)))
    assert "tool_result_budget_guide" in sections2
    assert add_calls.count("tool_result_budget_guide") == 2
    rail.uninit(agent2)
    assert "tool_result_budget_guide" not in sections2

    # 显式 uninit 也应清理当前注入的 builder。
    sections4: dict[str, object] = {}
    builder4 = Builder(sections4)
    agent4 = SimpleNamespace(system_prompt_builder=builder4)
    rail.init(agent4)
    asyncio.run(rail.before_model_call(SimpleNamespace(agent=agent4)))
    assert "tool_result_budget_guide" in sections4
    rail.uninit(agent4)
    assert "tool_result_budget_guide" not in sections4

    # 即使 ctx 未带 agent，也不应把提示注入到旧 agent 的 builder。
    sections3: dict[str, object] = {}
    builder3 = Builder(sections3)
    agent3 = SimpleNamespace(system_prompt_builder=builder3)
    rail.init(agent3)
    asyncio.run(rail.before_model_call(SimpleNamespace()))
    assert rail._builder is builder3
    assert "tool_result_budget_guide" in sections3
    rail.uninit(agent3)


def test_camel_case_sensitive_keys_are_redacted(tool):
    payload = json.dumps({
        "apiKey": _DUMMY_SECRET,
        "accessToken": _DUMMY_ACCESS_TOKEN,
        "refreshToken": _DUMMY_ACCESS_TOKEN,
        "clientSecret": _DUMMY_SECRET,
        "privateKey": _DUMMY_SECRET,
    })
    res = _invoke(tool, result=payload)
    assert res["success"] is True
    assert res["redacted"] is True
    assert _DUMMY_SECRET not in res["projected"]
    assert _DUMMY_ACCESS_TOKEN not in res["projected"]
    assert res["projected"].count("[REDACTED]") == 5


def test_extra_sensitive_camelcase_keys_are_redacted(tool):
    payload = json.dumps({
        "tenantCred": "VALUE123456",
        "apiKey": _DUMMY_SECRET,
        "setCookie": "sid=abc123456",
    })
    res = _invoke(tool, result=payload, sensitive_keys=["tenantCred"])
    assert res["success"] is True
    data = json.loads(res["projected"])
    assert all(value == "[REDACTED]" for value in data.values())
    assert res["stats"]["redacted_keys"] == 3


def test_extra_camelcase_sensitive_keys_in_embedded_json(tool):
    inner = json.dumps({"tenantCred": "VALUE123456", "authorization": "Bearer abcDEF123456xyz"})
    res = _invoke(tool, result=json.dumps({"body": inner}), sensitive_keys=["tenantCred"])
    assert res["success"] is True
    assert "VALUE123456" not in res["projected"]
    assert "abcDEF123456xyz" not in res["projected"]
    assert res["stats"]["redacted_keys"] == 2


def test_lowercase_scheme_and_basic_base64_credentials_are_redacted(tool):
    basic = base64.b64encode(b"user:pass123456").decode("ascii")
    res = _invoke(tool, result=f"bearer abcDEF123456xyz basic {basic}")
    assert res["success"] is True
    assert "abcDEF123456xyz" not in res["projected"]
    assert basic not in res["projected"]
    assert res["projected"].count("[REDACTED]") == 2


def test_kv_prefix_and_plain_text_credentials(tool):
    res = _invoke(tool, result="api_key=secretValue123456")
    assert res["success"] is True
    assert "secretValue123456" not in res["projected"]
    assert res["projected"] == '"api_key=[REDACTED]"'

    fragment = 'log: {"password":"secretvalue123"}'
    res2 = _invoke(tool, result=fragment)
    assert res2["success"] is True
    assert "secretvalue123" not in res2["projected"]
    assert '\\"password\\":[REDACTED]' in res2["projected"]


def test_kv_prefix_variants_and_hyphenated_keys(tool):
    for key, value in (
        ("SecretAccessKey", _DUMMY_KV_SECRET),
        (_DUMMY_KV_KEY, _DUMMY_KV_SECRET),
        ("-api_key", _DUMMY_KV_SECRET),
    ):
        res = _invoke(tool, result=f"{key}={value}")
        assert res["success"] is True
        assert value not in res["projected"]
        assert f"{key}=[REDACTED]" in res["projected"]
        assert res["stats"]["redacted_values"] == 1

    quoted = _invoke(tool, result=f'"{_DUMMY_KV_KEY}": "{_DUMMY_KV_SECRET}"')
    assert quoted["success"] is True
    assert _DUMMY_KV_SECRET not in quoted["projected"]
    assert '\\"' + _DUMMY_KV_KEY + '\\": [REDACTED]' in quoted["projected"]


def test_pure_alpha_long_bearer_and_apikey_credentials_are_redacted(tool):
    cred = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for prefix in ("Bearer", "bearer", "Token", "ApiKey"):
        res = _invoke(tool, result=f"Authorization: {prefix} {cred}")
        assert res["success"] is True
        assert cred not in res["projected"]
        assert f"{prefix} [REDACTED]" in res["projected"]
        assert res["stats"]["redacted_values"] == 1


def test_embedded_json_honors_budget_and_extra_sensitive_keys(tool):
    inner = json.dumps({"tenantCred": "VALUE123456", "k0": 0, "k1": 1, "k2": 2})
    res = _invoke(tool, result=json.dumps({"body": inner}), sensitive_keys=["tenantCred"], max_object_keys=2)
    assert res["success"] is True
    assert "VALUE123456" not in res["projected"]
    assert res["truncated"] is True
    assert res["stats"]["object_keys_dropped"] == 3


def test_embedded_json_honors_caller_max_depth(tool):
    deep_inner = json.dumps({"l1": {"l2": {"l3": {"l4": {"l5": {"l6": {"tenantCred": "VALUE123456"}}}}}}})
    res = _invoke(tool, result=json.dumps({"body": deep_inner}), sensitive_keys=["tenantCred"], max_depth=3)
    assert res["success"] is True
    assert res["stats"]["depth_truncated"] >= 1
    assert "VALUE123456" not in res["projected"]


def test_total_chars_budget_never_exceeded(tool):
    suffix = "...[TOTAL_TRUNCATED]"
    for budget in (20, 40, 200):
        raw = json.dumps({"a": 1, "b": 2}) + " " + "x" * 500
        res = _invoke(tool, result=raw, max_total_chars=budget)
        assert res["success"] is True
        assert len(res["projected"]) <= budget
        assert res["projected"].endswith(suffix) is (budget > len(suffix))
        assert res["truncated"] is True
        assert res["stats"]["total_chars_truncated"] == len(json.dumps(raw)) - len(res["projected"])
        assert res["stats"]["total_chars_truncated"] > 0


def test_total_chars_budget_smaller_than_suffix(tool):
    raw = json.dumps({"a": 1, "b": 2}) + " " + "x" * 500
    serialized_len = len(json.dumps(raw))
    for budget in (1, 5, 10, 19):
        res = _invoke(tool, result=raw, max_total_chars=budget)
        assert res["success"] is True
        assert len(res["projected"]) == budget
        assert "...[TOTAL_TRUNCATED]" not in res["projected"]
        assert res["truncated"] is True
        assert res["stats"]["total_chars_truncated"] == serialized_len - budget


def test_total_chars_budget_exact_payload_length(tool):
    payload = json.dumps({"a": 1, "b": 2})
    res = _invoke(tool, result=payload, max_total_chars=len(payload))
    assert res["success"] is True
    assert res["projected"] == payload
    assert len(res["projected"]) == len(payload)
    assert res["stats"]["total_chars_truncated"] == 0
    assert res["truncated"] is False


def test_plain_english_is_not_over_redacted(tool):
    text = (
        "Basic configuration, Token budget, token counting, API key rotation are normal terms. "
        "Please send Basic authentication. Token rate-limit applies."
    )
    res = _invoke(tool, result=text)
    assert res["success"] is True
    assert res["redacted"] is False
    assert text in res["projected"]


def test_deep_json_and_high_depth_degrade_without_crash(tool):
    deep = "[" * 2000 + "]" * 2000
    res = _invoke(tool, result=deep)
    assert res["success"] is True
    assert "projected" in res
    assert _invoke(tool, result=deep, max_total_chars=200)["truncated"] is True
    assert _invoke(tool, result="{}", max_depth=101)["success"] is False


def test_rail_without_init_does_not_crash(rail_module):
    rail = rail_module.ToolResultBudgetRail()
    asyncio.run(rail.before_model_call(SimpleNamespace()))
    rail.uninit(SimpleNamespace())


def test_rail_hook_is_async_and_overridden(rail_module):
    from openjiuwen.harness.rails.base import DeepAgentRail

    rail = rail_module.ToolResultBudgetRail()
    assert inspect.iscoroutinefunction(type(rail).before_model_call)
    assert getattr(type(rail), "before_model_call", None) is not getattr(DeepAgentRail, "before_model_call", None)


def test_uppercase_scheme_and_bare_kv_keys_are_redacted(tool):
    text = "BEARER abcdefgh12345678 ?token=abcdefgh12345678 private_key=abcdefgh12345678 id_token=abcdefgh12345678"
    res = _invoke(tool, result=text)
    assert res["success"] is True
    assert "abcdefgh12345678" not in res["projected"]
    assert res["projected"].count("[REDACTED]") >= 4


def test_authorization_kv_variants_without_scheme_are_redacted(tool):
    for text in ("Authorization: dXNlcjpwYXNzMTIzNDU2", "authorization=abcdef123456"):
        res = _invoke(tool, result=text)
        assert res["success"] is True
        assert "dXNlcjpwYXNzMTIzNDU2" not in res["projected"]
        assert "abcdef123456" not in res["projected"]
        assert "= [REDACTED]" not in res["projected"]
        assert res["projected"].count("[REDACTED]") == 1
        assert res["redacted"] is True
    for text in ("Proxy-Authorization: pdq12345", "x-auth-token: xa123456"):
        res2 = _invoke(tool, result=text)
        assert res2["success"] is True
        assert "pdq12345" not in res2["projected"]
        assert "xa123456" not in res2["projected"]
        assert res2["stats"]["redacted_values"] == 1


def test_short_credential_kv_is_redacted_without_ordinary_text_collateral(tool):
    for text in ("api_key=abcd", "password=ab12", "token=xyz9"):
        res = _invoke(tool, result=text)
        assert res["success"] is True
        assert res["projected"].endswith('=[REDACTED]"')
        assert res["stats"]["redacted_values"] == 1
    ordinary = "status=ok mode=fast limit=1000 retry=3"
    res2 = _invoke(tool, result=ordinary)
    assert res2["success"] is True
    assert res2["redacted"] is False
    assert ordinary in json.loads(res2["projected"])


def test_redaction_and_reserialization_alone_do_not_set_truncated(tool):
    redacted_text = "Authorization: dXNlcjpwYXNzMTIzNDU2"
    res = _invoke(tool, result=redacted_text)
    assert res["success"] is True
    assert res["redacted"] is True
    assert res["truncated"] is False
    assert all(res["stats"][k] == 0 for k in (
        "array_items_dropped", "object_keys_dropped", "depth_truncated",
        "chars_truncated", "total_chars_truncated",
    ))

    # 缩进 JSON 重新序列化后体积变大/变小，都不应判为裁剪。
    pretty = '{\n  "a": 1,\n  "b": "hello"\n}'
    res2 = _invoke(tool, result=pretty)
    assert res2["success"] is True
    assert res2["truncated"] is False
    assert json.loads(res2["projected"]) == {"a": 1, "b": "hello"}

    # 仅脱敏与 JSON 转义导致变短时，truncated 仍为 False。
    res3 = _invoke(tool, result=json.dumps({"password": "abcdefgh123456"}))
    assert res3["success"] is True
    assert res3["redacted"] is True
    assert res3["truncated"] is False
    assert len(res3["projected"]) < len(json.dumps({"password": "abcdefgh123456"}))

    # 纯文本脱敏后变短也不应判为裁剪。
    res3b = _invoke(tool, result="Authorization: dXNlcjpwYXNzMTIzNDU2 extra")
    assert res3b["success"] is True
    assert res3b["redacted"] is True
    assert res3b["truncated"] is False
    assert len(res3b["projected"]) < len(json.dumps("Authorization: dXNlcjpwYXNzMTIzNDU2 extra"))

    # 真正裁剪（total_chars_truncated）仍必须置 truncated=True。
    res4 = _invoke(tool, result=pretty, max_total_chars=10)
    assert res4["truncated"] is True
    assert res4["stats"]["total_chars_truncated"] > 0


def test_rail_uses_zh_content_key_and_renders_chinese(rail_module):
    from openjiuwen.harness.prompts import PromptSection

    content = rail_module._SECTION_CONTENT
    assert "zh" in content and "en" in content
    assert "cn" not in content
    assert "投影" in content["zh"]

    sections = {}

    class Builder:
        def add_section(self, section):
            sections[section.name] = section

        def remove_section(self, name):
            sections.pop(name, None)

    agent = SimpleNamespace(system_prompt_builder=Builder())
    rail = rail_module.ToolResultBudgetRail()
    rail.init(agent)
    asyncio.run(rail.before_model_call(SimpleNamespace(agent=agent)))
    section = sections["tool_result_budget_guide"]
    assert isinstance(section, PromptSection)
    assert section.render("zh") == content["zh"]
    assert section.render("cn") == content["zh"]
    assert section.render("en") == content["en"]
    rail.uninit(agent)


def test_kv_credential_symbols_and_short_values_are_redacted(tool):
    text = "api_key=ab@!cd$12 authorization=abc x-auth-token=p@ss!word#99"
    res = _invoke(tool, result=text)
    assert res["success"] is True
    assert "ab@!cd$12" not in res["projected"]
    assert "p@ss!word#99" not in res["projected"]
    assert res["redacted"] is True


def test_bearer_special_chars_secret_key_and_tuple_are_handled(tool):
    text = "Bearer tok!@#$%abc12345"
    res = _invoke(tool, result=text)
    assert res["success"] is True
    assert "tok!@#$%abc12345" not in res["projected"]
    assert "!@#$%abc12345" not in res["projected"]
    payload = {"secret_key": "s3cr3t-value-123", "secret_access_key": "AKIA1234567890ABCDEF", "apikey": "k3y-value-999"}
    res2 = _invoke(tool, result=json.dumps(payload))
    d = json.loads(res2["projected"])
    assert d["secret_key"] == "[REDACTED]"
    assert d["secret_access_key"] == "[REDACTED]"
    assert d["apikey"] == "[REDACTED]"
    import dataclasses
    @dataclasses.dataclass
    class Obj:
        x: int
    res3 = _invoke(tool, result=(Obj(1), "Bearer abcdefgh1234"))
    assert res3["success"] is True
    assert "abcdefgh1234" not in res3["projected"]


def test_kv_spaces_colons_and_unknown_object_char_budget(tool):
    for text in (
        "password: p@ss word:2026",
        "api_key: tok:en with spaces",
        'config: {"password": "p@ss word:2026", "next": "ok"}',
    ):
        res = _invoke(tool, result=text)
        assert res["success"] is True
        assert "p@ss word:2026" not in res["projected"]
        assert "tok:en with spaces" not in res["projected"]
        assert res["stats"]["redacted_values"] >= 1

    class Obj:
        def __str__(self):
            return "plain-payload=" + "abcdefghij" * 20

    res2 = _invoke(tool, result=Obj(), max_chars=40)
    assert res2["success"] is True
    assert len(json.loads(res2["projected"])) <= 40 + len("...[TRUNCATED]")
    assert res2["stats"]["chars_truncated"] > 0


def test_kv_semicolon_comma_and_escaped_quote_values_are_redacted(tool):
    for text in (
        "password: p@ss;word,2026",
        'api_key: "tok;en,more"',
        'api_key: "p@ss;word,2026" and token=abcdefgh1234',
    ):
        res = _invoke(tool, result=text)
        assert res["success"] is True
        assert "p@ss;word,2026" not in res["projected"]
        assert "tok;en,more" not in res["projected"]
        assert res["stats"]["redacted_values"] >= 1

    # 引号内转义引号的场景：凭据体整体掩码，不残留前后缀。
    escaped = _invoke(tool, result='config: {"password": "p@ss\\"word123"}')
    assert escaped["success"] is True
    assert "p@ss" not in escaped["projected"]
    assert "word123" not in escaped["projected"]


def test_embedded_json_and_repeated_kv_do_not_blow_up(tool):
    payload = json.dumps({"password": "secretvalue123", "note": "hello " * 40})
    res = _invoke(tool, result=payload, max_chars=40)
    assert res["success"] is True
    assert len(json.loads(res["projected"])) <= 40 + len("...[TRUNCATED]")
    assert res["stats"]["chars_truncated"] > 0

    noisy = "api_key=abcdefgh1234;" * 40
    res2 = _invoke(tool, result=noisy)
    assert res2["success"] is True
    assert "abcdefgh1234" not in res2["projected"]

    # 内嵌 JSON 截断只统计一次，不再重复累加 14 个后缀字符。
    nested = json.dumps({"body": json.dumps({"a": "x" * 200})})
    res3 = _invoke(tool, result=nested, max_chars=20)
    assert res3["success"] is True
    assert res3["stats"]["chars_truncated"] == 203

    # Bearer / ApiKey 后跟含 '-' / '.' 的纯字母令牌也应掩码。
    for text in (
        "Authorization: Bearer my-secret-token-value",
        "curl -H 'Authorization: ApiKey abc.def-ghi-jkl'",
    ):
        res4 = _invoke(tool, result=text)
        assert res4["success"] is True
        assert "my-secret-token-value" not in res4["projected"]
        assert "abc.def-ghi-jkl" not in res4["projected"]
        assert "-value" not in res4["projected"]
        assert "ghi-jkl" not in res4["projected"]

    # 凭据键后跟短 scheme 令牌（<8 位）也整体掩码。
    short_scheme = _invoke(tool, result="api_key: Bearer abc")
    assert short_scheme["success"] is True
    assert "abc" not in short_scheme["projected"]

    # 纯文本路径也遵守调用方自定义敏感键（key=value 与 key: value，兼容 camelCase/连字符）。
    for text in ("log: tenant_cred=abcDEF123456", "log: tenant_cred: abcDEF123456"):
        custom_text = _invoke(tool, result=text, sensitive_keys=["tenant_cred"])
        assert custom_text["success"] is True
        assert "abcDEF123456" not in custom_text["projected"]
        assert custom_text["stats"]["redacted_values"] >= 1
    for text in ("log: tenantCred=abcDEF123456", "log: tenant-cred: abcDEF123456"):
        custom_variant = _invoke(tool, result=text, sensitive_keys=["tenant_cred"])
        assert custom_variant["success"] is True
        assert "abcDEF123456" not in custom_variant["projected"]

    # 结构化路径 session 等敏感键与文本路径判定一致。
    session_payload = _invoke(tool, result=json.dumps({"session": "sess123456789", "session_id": "sess123456789"}))
    assert session_payload["success"] is True
    assert all(json.loads(session_payload["projected"])[k] == "[REDACTED]" for k in ("session", "session_id"))

    # Basic/Token 英文短语规避时，凭据键后仍由 KV 整体掩码，不留明文。
    english_guard = _invoke(tool, result="api_key: Basic configuration")
    assert english_guard["success"] is True
    assert "configuration" not in english_guard["projected"]

    # 非凭据键不应误脱敏。
    benign = _invoke(tool, result=json.dumps({
        "sort_key": "id", "primary_key": "pk", "foreign_key": "fk", "token_count": 42,
        "token_budget": 1000, "tokens_used": 12,
    }))
    assert benign["success"] is True
    assert json.loads(benign["projected"]) == {
        "sort_key": "id", "primary_key": "pk", "foreign_key": "fk", "token_count": 42,
        "token_budget": 1000, "tokens_used": 12,
    }
    benign_text = _invoke(tool, result="token_count=42 & token_budget=1000")
    assert benign_text["success"] is True
    assert "42" in benign_text["projected"] and "1000" in benign_text["projected"]

    # 结构化路径键名本身含凭据时也要脱敏；SAFE_TOKEN_KEY_PARTS 不豁免凭据键。
    cred_key = _invoke(tool, result=json.dumps({"user:secretpass123": "ok", "tokenizer_api_key": "abcDEF123456"}))
    assert cred_key["success"] is True
    d = json.loads(cred_key["projected"])
    assert "secretpass123" not in cred_key["projected"]
    assert d["tokenizer_api_key"] == "[REDACTED]"

    # URL / host:port / 版本号等普通字典键不截断、不折叠丢数据；token_usage 等元数据键不误脱敏。
    benign_keys = _invoke(tool, result=json.dumps({
        "https://api.example.com/v1": "a", "https://api.example.com/v2": "b",
        "host:10.0.0.1": "c", "config:v2.0.1": "d", "token_usage": 10, "token_limit": 100,
    }))
    assert benign_keys["success"] is True
    benign_d = json.loads(benign_keys["projected"])
    assert benign_d == {
        "https://api.example.com/v1": "a", "https://api.example.com/v2": "b",
        "host:10.0.0.1": "c", "config:v2.0.1": "d", "token_usage": 10, "token_limit": 100,
    }

    # 敏感键集合覆盖 pwd/pass/auth/credential；裸 KV 值含 ()<>[]{}|^ 不残留后半段。
    extra_keys = _invoke(tool, result=json.dumps({
        "pwd": "abcDEF123456", "pass": "abcDEF123456", "auth": "abcDEF123456",
        "credential": "abcDEF123456", "token_limit": 100, "token_usage": 10,
    }))
    assert extra_keys["success"] is True
    extra_d = json.loads(extra_keys["projected"])
    assert all(extra_d[k] == "[REDACTED]" for k in ("pwd", "pass", "auth", "credential"))
    assert extra_d["token_limit"] == 100 and extra_d["token_usage"] == 10
    special_chars = _invoke(tool, result="pwd=p@ss(2026)<!>{x}|^end and token_limit=100")
    assert special_chars["success"] is True
    assert "p@ss(2026)<!>{x}|^end" not in special_chars["projected"]
    # 追加片段级否定断言，确保不是只掩码前半段。
    for tail in ("(2026)", "<!>{x}", "^end", "p@ss"):
        assert tail not in special_chars["projected"]
    assert "token_limit=100" in special_chars["projected"]

    # 短凭据键仅精确匹配，不误伤 auth_mode / pass_rate / pwd_policy 等正常字段。
    benign_short = _invoke(tool, result=json.dumps({
        "auth_mode": "oauth2", "pass_rate": 0.95, "pwd_policy": "strong", "credential_type": "api",
        "session_count": 3, "secret_note": "hello",
    }))
    assert benign_short["success"] is True
    assert json.loads(benign_short["projected"]) == {
        "auth_mode": "oauth2", "pass_rate": 0.95, "pwd_policy": "strong", "credential_type": "api",
        "session_count": 3, "secret_note": "hello",
    }

    # 复合凭据键 admin_pwd / db_pass / basic_auth 在结构化与纯文本路径都脱敏，元数据后缀不误伤。
    compound = _invoke(tool, result=json.dumps({
        "admin_pwd": "abcDEF123456", "db_pass": "abcDEF123456", "basic_auth": "abcDEF123456",
        "session_count": 3, "secret_note": "hello",
    }))
    assert compound["success"] is True
    compound_d = json.loads(compound["projected"])
    assert all(compound_d[k] == "[REDACTED]" for k in ("admin_pwd", "db_pass", "basic_auth"))
    assert compound_d["session_count"] == 3 and compound_d["secret_note"] == "hello"
    compound_text = _invoke(tool, result="db_pass=abcDEF123456 basic_auth=xyzUVW789012 session_count=3 secret_note=hello")
    assert compound_text["success"] is True
    assert "abcDEF123456" not in compound_text["projected"]
    assert "xyzUVW789012" not in compound_text["projected"]
    assert "session_count=3" in compound_text["projected"]
    assert "secret_note=hello" in compound_text["projected"]

    # 裸 KV 值含反斜杠或不成对引号时仍整体掩码。
    messy = _invoke(tool, result=r"pwd=p@ss\word'2026 and token=abc")
    assert messy["success"] is True
    assert "p@ss" not in messy["projected"]
    assert "2026" not in messy["projected"]

    # 前缀形态凭据键与点号分隔键在结构化/文本路径均脱敏，文档承诺与实现一致。
    dotted = _invoke(tool, result=json.dumps({
        "credentialValue": "abcDEF123456", "authInfo": "abcDEF123456",
        "app.token": "abcDEF123456", "cfg.password": "abcDEF123456",
    }))
    assert dotted["success"] is True
    assert all(json.loads(dotted["projected"])[k] == "[REDACTED]"
               for k in ("credentialValue", "authInfo", "app.token", "cfg.password"))
    dotted_text = _invoke(tool, result="app.token=abcDEF123456 cfg.password=xyzUVW789012")
    assert dotted_text["success"] is True
    assert "abcDEF123456" not in dotted_text["projected"]
    assert "xyzUVW789012" not in dotted_text["projected"]

    # 关键字居中的敏感键（my_secret_value / x_api_key_token）也要掩码。
    inner_keys = _invoke(tool, result=json.dumps({"my_secret_value": "abcdefgh123456", "x_api_key_token": "abcdefgh123456"}))
    assert inner_keys["success"] is True
    assert all(json.loads(inner_keys["projected"])[k] == "[REDACTED]" for k in ("my_secret_value", "x_api_key_token"))

    # KV 取值中的 & 是查询参数分隔符，掩码只覆盖凭据本身，不吞掉后续参数。
    query = _invoke(tool, result="api_key=tok123456&next=hello")
    assert query["success"] is True
    assert "tok123456" not in query["projected"]
    assert "next=hello" in query["projected"]

    # access_key= 等 *_key 与 auth_token= 等 *_token 形态凭据在纯文本路径也要脱敏。
    suffix_key = _invoke(tool, result="access_key=abcDEF123456 and auth_token=xyzUVW789012 and tokenValue=qqqWWW123456")
    assert suffix_key["success"] is True
    assert "abcDEF123456" not in suffix_key["projected"]
    assert "xyzUVW789012" not in suffix_key["projected"]
    assert "qqqWWW123456" not in suffix_key["projected"]

    # 结构化路径 authorizationHeader / cookieValue / sessionData 等前缀形态键同样脱敏。
    prefixed_structured = _invoke(tool, result=json.dumps({
        "authorizationHeader": "abcdefgh123456", "cookieValue": "abcdefgh123456", "sessionData": "abcdefgh123456",
        "x_api_key_foo": "abcdefgh123456", "set_cookie_foo": "abcdefgh123456", "x_auth_token_foo": "abcdefgh123456",
    }))
    assert prefixed_structured["success"] is True
    assert all(json.loads(prefixed_structured["projected"])[k] == "[REDACTED]"
               for k in ("authorizationHeader", "cookieValue", "sessionData",
                         "x_api_key_foo", "set_cookie_foo", "x_auth_token_foo"))

    # 敏感词位于前缀的键名也要掩码，分隔符 ; ( [ | 后的凭据也要脱敏。
    prefixed = _invoke(tool, result=json.dumps({"secretValue": _DUMMY_SECRET, "passwordHash": _DUMMY_SECRET, "tokenValue": _DUMMY_SECRET}))
    assert prefixed["success"] is True
    assert all(json.loads(prefixed["projected"])[k] == "[REDACTED]" for k in ("secretValue", "passwordHash", "tokenValue"))
    delimited = _invoke(tool, result='meta;api_key="tok;en2026" | token=abcdefgh1234')
    assert delimited["success"] is True
    assert "tok;en2026" not in delimited["projected"]
    assert "abcdefgh1234" not in delimited["projected"]

    short_bare = _invoke(tool, result="Bearer abc123")
    assert short_bare["success"] is True
    assert "abc123" not in short_bare["projected"]

    escaped_fragment = r'log: {\"password\": \"p@ss word:2026\"}'
    res5 = _invoke(tool, result=escaped_fragment)
    assert res5["success"] is True
    assert "p@ss word:2026" not in res5["projected"]
