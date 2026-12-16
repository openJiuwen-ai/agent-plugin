# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""http-security-auditor 行为测试。

- 在未安装 openjiuwen 运行时的 CI 节点，使用轻量 stub 完整执行全部 HTTP/CORS/Cookie/JWT 审计测试；
- 在具备 openjiuwen 运行时的 L2 热加载节点，额外断言其为真实 Tool 子类。
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = (
    REPO_ROOT
    / "plugins"
    / "http-security-auditor"
    / "tools"
    / "http_security_auditor_tool.py"
)


def _load_tool_module(monkeypatch: pytest.MonkeyPatch):
    if importlib.util.find_spec("openjiuwen") is None:
        oj = types.ModuleType("openjiuwen")
        core = types.ModuleType("openjiuwen.core")
        foundation = types.ModuleType("openjiuwen.core.foundation")
        tool_mod = types.ModuleType("openjiuwen.core.foundation.tool")

        class _StubToolCard:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

        class _StubTool:
            def __init__(self, card):
                self.card = card

        tool_mod.Tool = _StubTool
        tool_mod.ToolCard = _StubToolCard
        monkeypatch.setitem(sys.modules, "openjiuwen", oj)
        monkeypatch.setitem(sys.modules, "openjiuwen.core", core)
        monkeypatch.setitem(sys.modules, "openjiuwen.core.foundation", foundation)
        monkeypatch.setitem(sys.modules, "openjiuwen.core.foundation.tool", tool_mod)

    spec = importlib.util.spec_from_file_location("http_security_auditor_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _make_jwt(header: dict, payload: dict, sig: str = "sig") -> str:
    def _enc(obj: dict) -> str:
        raw = json.dumps(obj, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    return f"{_enc(header)}.{_enc(payload)}.{sig}"


def test_audit_insecure_http_response(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.HttpSecurityAuditorTool()
    raw_resp = (
        "HTTP/1.1 200 OK\r\n"
        "Server: nginx/1.24.0\r\n"
        "Access-Control-Allow-Origin: *\r\n"
        "Access-Control-Allow-Credentials: true\r\n"
        "Set-Cookie: sessionid=abc123; Path=/\r\n\r\n"
        "ok"
    )
    res = asyncio.run(tool.invoke({"raw_http": raw_resp}))
    assert res["success"] is True
    assert res["message_kind"] == "response"
    assert res["score"] < 50
    categories = {item["category"] for item in res["findings"]}
    assert {"cors", "cookie", "headers", "fingerprint"} <= categories
    assert any(item["severity"] == "critical" and item["category"] == "cors" for item in res["findings"])
    set_cookie_vals = [h["value"] for h in res["masked_headers"] if h["name"].lower() == "set-cookie"]
    assert set_cookie_vals and "abc123" not in set_cookie_vals[0]


def test_audit_jwt_masks_credit_card_and_rejects_unparseable_http(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.HttpSecurityAuditorTool()
    token = _make_jwt({"alg": "HS256"}, {"sub": "u1", "credit_card": "4111-1111-1111-1111", "exp": 9999999999})
    res = asyncio.run(tool.invoke({"jwt_token": token}))
    assert res["success"] is True
    assert res["jwt_audit"]["payload"]["credit_card"] == "***"
    assert any("credit_card" in item["evidence"] for item in res["findings"])

    bad_http = asyncio.run(tool.invoke({"raw_http": "just some random plain text without headers"}))
    assert bad_http["success"] is False
    assert "无法解析" in bad_http["error"]


def test_audit_request_masks_secrets_and_extracts_jwt(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.HttpSecurityAuditorTool()
    weak_jwt = _make_jwt({"alg": "none", "typ": "JWT"}, {"sub": "admin"}, sig="")
    raw_req = (
        "GET /api/profile?access_token=topsecret123 HTTP/1.1\r\n"
        "Host: example.com\r\n"
        f"Authorization: Bearer {weak_jwt}\r\n"
        "Cookie: sid=super_secret_cookie_value\r\n\r\n"
    )
    res = asyncio.run(tool.invoke({"raw_http": raw_req}))
    assert res["success"] is True
    assert res["message_kind"] == "request"
    assert any(item["category"] == "credential" for item in res["findings"])
    assert any(item["category"] == "jwt" and item["severity"] == "critical" for item in res["findings"])
    header_values = {h["name"].lower(): h["value"] for h in res["masked_headers"]}
    assert "super_secret_cookie_value" not in header_values["cookie"]


def test_audit_standalone_jwt_missing_exp(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.HttpSecurityAuditorTool()
    token = _make_jwt({"alg": "HS256", "typ": "JWT"}, {"sub": "user1", "role": "viewer"}, sig="abc")
    res = asyncio.run(tool.invoke({"jwt_token": token}))
    assert res["success"] is True
    assert res["jwt_audit"]["valid_structure"] is True
    assert any("exp" in item["title"] for item in res["findings"])


def test_missing_input_degrades(monkeypatch):
    mod = _load_tool_module(monkeypatch)
    tool = mod.HttpSecurityAuditorTool()
    res = asyncio.run(tool.invoke({}))
    assert res["success"] is False
    assert "raw_http" in res["error"]


def test_tool_is_real_openjiuwen_tool(monkeypatch):
    pytest.importorskip("openjiuwen")
    from openjiuwen.core.foundation.tool import Tool

    mod = _load_tool_module(monkeypatch)
    assert isinstance(mod.HttpSecurityAuditorTool(), Tool)
