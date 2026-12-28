# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""openapi-endpoint-guide 行为测试：真实导入 openjiuwen 运行时执行 OpenApiEndpointGuideTool。

无 openjiuwen 环境时整体跳过（CI 的 hot-load 节点负责全量执行）。
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "openapi-endpoint-guide" / "tools" / "openapi_endpoint_guide_tool.py"


@pytest.fixture(scope="module")
def tool_module():
    spec = importlib.util.spec_from_file_location("openapi_endpoint_guide_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _invoke(tool_module, payload):
    tool = tool_module.OpenApiEndpointGuideTool()
    return asyncio.run(tool.invoke(payload))


def _spec_v3():
    return json.dumps(
        {
            "openapi": "3.0.3",
            "servers": [{"url": "https://api.example.com/v1"}],
            "security": [{"bearerAuth": []}],
            "paths": {
                "/pets/{petId}": {
                    "parameters": [{"name": "petId", "in": "path", "required": True}],
                    "get": {
                        "summary": "查询宠物",
                        "responses": {"200": {"description": "OK"}, "404": {"description": "Not Found"}},
                    },
                    "delete": {
                        "summary": "删除宠物",
                        "security": [],
                        "responses": {"204": {"description": "Deleted"}},
                    },
                },
                "/pets": {
                    "post": {
                        "summary": "创建宠物",
                        "parameters": [{"name": "verbose", "in": "query", "required": True}],
                        "requestBody": {"content": {"application/json": {}}},
                        "responses": {"201": {"description": "Created"}},
                    }
                },
            },
        },
        ensure_ascii=False,
    )


def test_lists_endpoints_with_curl_and_metadata(tool_module):
    res = _invoke(tool_module, {"spec": _spec_v3()})
    assert res["success"] is True
    assert res["spec_version"] == "3.0.3"
    assert res["base_url"] == "https://api.example.com/v1"
    assert res["base_url_from_spec"] is True
    assert res["base_url_source"] == "spec"
    assert res["counts"] == {"endpoints": 3, "truncated_endpoints": 0, "skipped_operations": 0}
    eps = res["items"]["endpoints"]
    assert [e["method"] for e in eps] == ["POST", "GET", "DELETE"]
    get_ep = next(e for e in eps if e["method"] == "GET")
    assert get_ep["status_codes"] == ["200", "404"]
    assert get_ep["auth_required"] is True
    assert "'https://api.example.com/v1/pets/{petId}'" in get_ep["curl"]
    assert "-X GET" in get_ep["curl"]
    delete_ep = next(e for e in eps if e["method"] == "DELETE")
    assert delete_ep["auth_required"] is False
    post_ep = next(e for e in eps if e["method"] == "POST")
    assert post_ep["request_body"] is True
    assert "verbose=<value>" in post_ep["curl"]
    assert "-d '<request body>'" in post_ep["curl"]
    assert "| 方法 | 路径 |" in res["markdown"]
    assert "```sh" in res["markdown"]


def test_swagger2_host_and_base_path(tool_module):
    spec = json.dumps(
        {
            "swagger": "2.0",
            "host": "legacy.example.com:8443",
            "basePath": "/api",
            "schemes": ["http"],
            "paths": {
                "/users/{id}": {
                    "get": {
                        "parameters": [{"name": "id", "in": "path", "required": True}],
                        "responses": {"200": {"description": "OK"}},
                    }
                }
            },
        }
    )
    res = _invoke(tool_module, {"spec": spec})
    assert res["success"] is True
    assert res["spec_version"] == "2.0"
    assert res["base_url"] == "http://legacy.example.com:8443/api"
    assert "http://legacy.example.com:8443/api/users/{id}" in res["items"]["endpoints"][0]["curl"]


def test_base_url_override_and_method_filter(tool_module):
    res = _invoke(tool_module, {"spec": _spec_v3(), "base_url": "https://staging.example.com/", "method": "GET"})
    assert res["success"] is True
    assert res["base_url"] == "https://staging.example.com"
    assert res["base_url_source"] == "input"
    assert res["base_url_from_spec"] is False
    assert len(res["items"]["endpoints"]) == 1
    assert res["items"]["endpoints"][0]["curl"].startswith("curl -X GET 'https://staging.example.com/pets/{petId}'")


def test_invalid_inputs_degrade_honestly(tool_module):
    assert _invoke(tool_module, {})["success"] is False
    assert _invoke(tool_module, {"spec": "   "})["success"] is False
    assert _invoke(tool_module, {"spec": "{bad json"})["success"] is False
    assert _invoke(tool_module, {"spec": "[]"})["success"] is False
    assert _invoke(tool_module, {"spec": '{"info": {"title": "x"}}'})["success"] is False
    assert _invoke(tool_module, {"spec": '{"openapi":"3.0.0"}'})["success"] is False
    assert _invoke(tool_module, {"spec": _spec_v3(), "base_url": "ftp://example.com"})["success"] is False
    assert _invoke(tool_module, {"spec": _spec_v3(), "base_url": "https://a.com/ x"})["success"] is False
    assert _invoke(tool_module, {"spec": _spec_v3(), "method": "BREW"})["success"] is False
    assert "整数" in _invoke(tool_module, {"spec": _spec_v3(), "max_endpoints": "abc"})["error"]


def test_oversized_spec_degrades(tool_module):
    res = _invoke(tool_module, {"spec": "x" * 200_001})
    assert res["success"] is False and "上限" in res["error"]


def test_max_endpoints_truncation_is_reported(tool_module):
    res = _invoke(tool_module, {"spec": _spec_v3(), "max_endpoints": 2})
    assert res["success"] is True
    assert res["counts"]["endpoints"] == 2
    assert res["counts"]["truncated_endpoints"] == 1
    assert "因上限截断端点：1" in res["markdown"]


def test_illegal_paths_and_operations_are_skipped(tool_module):
    spec = json.dumps(
        {
            "openapi": "3.0.0",
            "paths": {
                "no-leading-slash": {"get": {"responses": {"200": {}}}},
                "/bad?query=1": {"get": {"responses": {"200": {}}}},
                "/broken": {"get": "not-an-object"},
                "/ok": {"get": {"responses": {"200": {}}}},
            },
        }
    )
    res = _invoke(tool_module, {"spec": spec})
    assert res["success"] is True
    assert res["base_url_from_spec"] is False
    assert res["base_url_source"] == "default"
    assert res["base_url"] == "https://api.example.com"
    assert res["counts"]["endpoints"] == 1
    assert res["counts"]["skipped_operations"] == 3
    assert "跳过的非法路径/操作：3" in res["markdown"]


def test_base_url_query_fragment_and_swagger2_host_validation(tool_module):
    for bad in ("https://api.example.com?x=1", "https://api.example.com#frag"):
        assert _invoke(tool_module, {"spec": _spec_v3(), "base_url": bad})["success"] is False
    for bad_host in ("api.example.com?x=1", "api.example.com/v1", "api.example.com#x", "api.example.com|evil"):
        spec = json.dumps({"swagger": "2.0", "host": bad_host, "paths": {"/ok": {"get": {"responses": {"200": {}}}}}})
        res = _invoke(tool_module, {"spec": spec})
        assert res["success"] is True
        assert res["base_url_from_spec"] is False
        assert res["base_url"] == "https://api.example.com"
    for bad_base in ("/api?x=1", "/api#frag", "/api|evil"):
        spec = json.dumps(
            {"swagger": "2.0", "host": "api.example.com", "basePath": bad_base,
             "paths": {"/ok": {"get": {"responses": {"200": {}}}}}}
        )
        res = _invoke(tool_module, {"spec": spec})
        assert res["success"] is True
        assert res["base_url_source"] == "spec"
        assert res["base_url"] == "https://api.example.com"


def test_anonymous_security_and_heading_safety(tool_module):
    spec = json.dumps(
        {
            "openapi": "3.0.0",
            "servers": [{"url": "https://api.example.com"}],
            "security": [{"bearerAuth": []}],
            "paths": {
                "/public": {"get": {"security": [{}], "responses": {"200": {}}}},
                "/a](https://evil.example)": {"get": {"responses": {"200": {}}}},
                "/private": {"get": {"responses": {"200": {}}}},
            },
        }
    )
    res = _invoke(tool_module, {"spec": spec})
    assert res["success"] is True
    eps = res["items"]["endpoints"]
    assert len(eps) == 2
    public = next(e for e in eps if e["path"] == "/public")
    private = next(e for e in eps if e["path"] == "/private")
    assert public["auth_required"] is False
    assert private["auth_required"] is True
    assert "https://evil.example" not in res["markdown"]
    assert "### GET `/private`" in res["markdown"]


def test_operation_parameters_override_path_level(tool_module):
    spec = json.dumps(
        {
            "openapi": "3.0.0",
            "servers": [{"url": "https://api.example.com"}],
            "paths": {
                "/items/{id}": {
                    "parameters": [
                        {"name": "id", "in": "path", "required": True},
                        {"name": "mode", "in": "query", "required": False},
                    ],
                    "get": {
                        "parameters": [
                            {"name": "mode", "in": "query", "required": True},
                        ],
                        "responses": {"200": {}},
                    },
                }
            },
        }
    )
    res = _invoke(tool_module, {"spec": spec})
    assert res["success"] is True
    params = res["items"]["endpoints"][0]["parameters"]
    assert len(params) == 2
    mode = next(p for p in params if p["name"] == "mode")
    assert mode["required"] is True
    assert "mode=<value>" in res["items"]["endpoints"][0]["curl"]


def test_markdown_injection_vectors_are_rejected_or_cleaned(tool_module):
    bad_version = json.dumps({"openapi": "3.0\n> 伪造内容", "paths": {"/ok": {"get": {"responses": {"200": {}}}}}})
    assert _invoke(tool_module, {"spec": bad_version})["success"] is False

    # Legal version so path sanitization in _collect is actually exercised.
    bad_paths = json.dumps(
        {
            "openapi": "3.0.0",
            "paths": {
                "/a|b": {"get": {"responses": {"200": {}}}},
                "/a`<img/src=x/onerror=...>": {"get": {"responses": {"200": {}}}},
                "/ok": {"get": {"summary": "x\n## 伪造标题", "responses": {"200": {}}}},
            },
        }
    )
    res = _invoke(tool_module, {"spec": bad_paths})
    assert res["success"] is True
    assert res["counts"]["endpoints"] == 1
    assert res["counts"]["skipped_operations"] == 2
    assert "<img" not in res["markdown"]
    assert "## 伪造标题" not in res["markdown"]
    assert res["markdown"].count("## curl 示例") == 1


def test_shell_metacharacters_are_quoted(tool_module):
    spec = json.dumps(
        {
            "openapi": "3.0.0",
            "servers": [{"url": "https://api.example.com"}],
            "paths": {
                "/run;rm -rf /;$(whoami)": {
                    "get": {
                        "parameters": [{"name": "q;id", "in": "query", "required": True}],
                        "responses": {"200": {}},
                    }
                }
            },
        }
    )
    res = _invoke(tool_module, {"spec": spec})
    assert res["success"] is True
    curl = res["items"]["endpoints"][0]["curl"]
    assert "q;id=<value>" in curl
    assert "'https://api.example.com/run;rm -rf /;$(whoami)?q;id=<value>'" in curl
    assert res["markdown"].count("未从规范中识别到端点") == 0


def test_empty_paths_is_honest(tool_module):
    res = _invoke(tool_module, {"spec": '{"openapi":"3.0.0","paths":{}}'})
    assert res["success"] is True
    assert "未从规范中识别到端点" in res["markdown"]


def test_stream_yields_same_result(tool_module):
    tool = tool_module.OpenApiEndpointGuideTool()

    async def _collect():
        return [chunk async for chunk in tool.stream({"spec": _spec_v3()})]

    chunks = asyncio.run(_collect())
    assert len(chunks) == 1
    assert chunks[0]["success"] is True
    assert len(chunks[0]["items"]["endpoints"]) == 3
