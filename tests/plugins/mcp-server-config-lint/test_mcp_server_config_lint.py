# Copyright (c) Huawei Technologies Co., Ltd. 2026. All rights reserved.

"""mcp-server-config-lint 行为测试。"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest

pytest.importorskip("openjiuwen")

REPO_ROOT = Path(__file__).resolve().parents[3]
TOOL_PATH = REPO_ROOT / "plugins" / "mcp-server-config-lint" / "tools" / "lint_mcp_server_config_tool.py"


def _load():
    spec = importlib.util.spec_from_file_location("lint_mcp_server_config_tool_under_test", TOOL_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def tool():
    return _load().LintMcpServerConfigTool()


def _invoke(tool, **kwargs):
    return asyncio.run(tool.invoke(kwargs))


def _checks(result):
    return {item["check"] for item in result["errors"]}


def test_is_real_tool(tool):
    from openjiuwen.core.foundation.tool import Tool

    assert isinstance(tool, Tool)
    assert tool.card.id == "lint_mcp_server_config"


def test_missing_config(tool):
    assert _invoke(tool)["success"] is False
    assert _invoke(tool, config="")["success"] is False


def test_clean_json_and_yaml_pass(tool):
    cfg = {"mcp": {"servers": [{"name": "local", "transport": "stdio", "command": "python", "args": ["server.py"]},
                               {"name": "remote", "transport": "streamable-http", "url": "https://example.com/mcp", "allowed_tools": ["get_info"]}]}}
    res = _invoke(tool, config=json.dumps(cfg))
    assert res["success"] is True, res
    assert res["server_count"] == 2
    yaml_text = "mcp:\n  servers:\n    - name: local\n      transport: stdio\n      command: python\n"
    res2 = _invoke(tool, config=yaml_text)
    assert res2["success"] is True, res2
    assert res2["server_count"] == 1


def test_detects_null_servers_in_yaml(tool):
    res = _invoke(tool, config="mcp:\n  servers:\n")
    assert res["success"] is False
    assert "mcp.servers_null" in _checks(res)


def test_detects_duplicate_names_and_invalid_transport(tool):
    cfg = {"mcp": {"servers": [
        {"name": "dup", "transport": "stdio", "command": "python"},
        {"name": "dup", "transport": "bogus", "command": "python"},
    ]}}
    res = _invoke(tool, config=cfg)
    assert res["success"] is False
    assert {"mcp.duplicate_name", "mcp.invalid_transport"} <= _checks(res)


def test_detects_missing_command_and_url(tool):
    cfg = {"mcp": {"servers": [
        {"name": "s1", "transport": "stdio"},
        {"name": "s2", "transport": "sse"},
    ]}}
    res = _invoke(tool, config=cfg)
    assert res["success"] is False
    assert {"mcp.missing_command", "mcp.missing_url"} <= _checks(res)


def test_detects_invalid_allowed_tools_and_env(tool):
    cfg = {"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "py", "allowed_tools": "get_info", "env": ["bad"]}]}}
    res = _invoke(tool, config=cfg)
    assert res["success"] is False
    assert {"mcp.invalid_allowed_tools", "mcp.invalid_env"} <= _checks(res)


def test_detects_plaintext_secret_but_allows_env_ref(tool):
    dummy = "abcDEF" + "1234567890"
    cfg = {"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "py", "env": {"API_KEY": dummy}}]}}
    assert "mcp.plaintext_secret" in _checks(_invoke(tool, config=cfg))
    cfg["mcp"]["servers"][0]["env"]["API_KEY"] = "${API_KEY}"
    assert _invoke(tool, config=cfg)["success"] is True


def test_bounds_and_map_form(tool):
    assert _invoke(tool, config="x" * 100_001)["success"] is False
    map_form = {"mcp": {"servers": {"named": {"transport": "stdio", "command": "python"}}}}
    assert _invoke(tool, config=map_form)["success"] is True
    assert _invoke(tool, config={"mcp": {"servers": 123}})["success"] is False


def test_env_ref_does_not_mask_plaintext_secret_and_duplicate_keys(tool):
    dummy = "abcDEF" + "1234567890"
    cfg = {"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "py",
                                "args": ["${HOME}/x"], "env": {"API_KEY": dummy}}]}}
    res = _invoke(tool, config=cfg)
    assert res["success"] is False
    assert "mcp.plaintext_secret" in _checks(res)
    dup = _invoke(tool, config="mcp:\n  servers: []\n  servers: []\n")
    assert "yaml.duplicate_key" in _checks(dup)
    no_echo = _invoke(tool, config="mcp:\n  servers: []\n  bad line with " + dummy + "\n")
    text = json.dumps(no_echo, ensure_ascii=False)
    assert dummy not in text
    null_fields = _invoke(tool, config={"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "py", "args": None}]}})
    assert "mcp.invalid_args" in _checks(null_fields)


def test_stream_yields_one_result(tool):
    async def _run():
        return [x async for x in tool.stream({"config": {"mcp": {"servers": []}}})]

    out = asyncio.run(_run())
    assert len(out) == 1
    assert out[0]["success"] is True


def test_missing_servers_key_reports_null_and_early_returns_have_full_shape(tool):
    res = _invoke(tool, config="mcp:\n  transport: stdio\n")
    assert res["success"] is False
    assert "mcp.servers_null" in _checks(res)

    expected_keys = {"success", "server_count", "truncated", "total_findings", "error_count", "warning_count", "errors", "warnings"}
    for kw in [{}, {"config": ""}, {"config": "x" * 100_001}]:
        early = _invoke(tool, **kw)
        assert expected_keys <= set(early.keys())
        assert early["success"] is False
        assert early["errors"]


def test_prefixed_credential_and_yaml_inline_comment(tool):
    """Prefixed env-style credential names and trailing YAML comments must be handled."""
    dummy = "abcDEF" + "1234567890"
    yaml_text = (
        "mcp: # top comment\n"
        "  servers: # list below\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      env:\n"
        "        OPENAI_API_KEY: " + dummy + " # inline secret\n"
    )
    res = _invoke(tool, config=yaml_text)
    assert res["success"] is False
    assert "mcp.plaintext_secret" in _checks(res)
    assert "yaml.syntax" not in _checks(res)

def test_yaml_same_indent_sequence_and_nested_same_keys(tool):
    """PyYAML-valid unindented sequence and repeated nested env keys must not be misreported."""
    unindented = (
        "mcp:\n"
        "  servers:\n"
        "  - name: local\n"
        "    transport: stdio\n"
        "    command: python\n"
        "  - name: remote\n"
        "    transport: streamable-http\n"
        "    url: https://example.com/mcp\n"
    )
    res = _invoke(tool, config=unindented)
    assert res["success"] is True, res
    assert res["server_count"] == 2

    nested_same_keys = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      env:\n"
        "        PATH: /usr/bin\n"
        "    - name: s2\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      env:\n"
        "        PATH: /usr/bin\n"
    )
    res2 = _invoke(tool, config=nested_same_keys)
    assert res2["success"] is True, res2
    assert res2["server_count"] == 2


def test_yaml_colon_strings_in_sequences_are_scalars(tool):
    """Colon-containing scalar sequence items must not be parsed as mappings."""
    yaml_text = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      allowed_tools:\n"
        "        - \"fs:read_file\"\n"
        "        - 'http:get'\n"
        "        - -Dfoo:bar\n"
        "        - https://example.com/mcp\n"
    )
    res = _invoke(tool, config=yaml_text)
    assert res["success"] is True, res
    assert res["server_count"] == 1

    inline = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      args:\n"
        "        - -Dfoo:bar\n"
        "        - [INTERNAL_URL]\n"
        "        - \"fs:read_file\"\n"
    )
    res2 = _invoke(tool, config=inline)
    assert res2["success"] is True, res2


def test_prefixed_credential_without_leading_word_boundary(tool):
    """SECRET_RE must still detect prefixed credential names like X-API-KEY."""
    dummy = "abcDEF" + "1234567890"
    cfg = {"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "py",
                                "env": {"X-API-KEY": dummy}}]}}
    res = _invoke(tool, config=cfg)
    assert res["success"] is False
    assert "mcp.plaintext_secret" in _checks(res)

    # The bounded regex must still match credential keywords embedded in long values.
    long_cfg = {"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "py",
                                     "env": {"NOISE": "a" * 90_000, "X-API-KEY": dummy}}]}}
    assert "mcp.plaintext_secret" in _checks(_invoke(tool, config=long_cfg))


def test_large_config_does_not_block_on_secret_regex(tool):
    """A ~100k-char config with credential-like keywords must finish quickly."""
    import time

    noisy = "api_key" + "a" * 99_000
    cfg = {"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "py",
                                "env": {"NOISE": noisy}}]}}
    t0 = time.monotonic()
    res = _invoke(tool, config=cfg)
    assert time.monotonic() - t0 < 2.0
    assert res["success"] is True


def test_yaml_nested_mapping_at_same_indent_is_not_flattened(tool):
    """Nested 'key:' at the same indent as a sibling server key belongs to that server."""
    yaml_text = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      env:\n"
        "        PATH: /usr/bin\n"
        "      command: python\n"
    )
    res = _invoke(tool, config=yaml_text)
    assert res["success"] is True, res
    assert res["server_count"] == 1
    assert "yaml.duplicate_key" not in _checks(res)
    assert "mcp.missing_command" not in _checks(res)

    # Same-indent duplicate env keys inside one server must still be reported.
    dup_env = yaml_text.replace("      command: python\n", "      env:\n        HOME: /home\n")
    res_dup = _invoke(tool, config=dup_env)
    assert "yaml.duplicate_key" in _checks(res_dup)
    assert "mcp.missing_command" in _checks(res_dup)

    missing_cmd = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      env:\n"
        "        PATH: /usr/bin\n"
    )
    res2 = _invoke(tool, config=missing_cmd)
    assert "mcp.missing_command" in _checks(res2)
    assert "yaml.duplicate_key" not in _checks(res2)


def test_yaml_duplicate_keys_reported_only_at_same_indent(tool):
    """Repeated keys in different nested mappings are legal; same-indent duplicates are not."""
    dup = _invoke(tool, config="mcp:\n  servers: []\n  servers: []\n")
    assert "yaml.duplicate_key" in _checks(dup)
    ok = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "    - name: s2\n"
        "      transport: stdio\n"
        "      command: python\n"
    )
    res = _invoke(tool, config=ok)
    assert res["success"] is True, res


def test_yaml_three_level_nested_mapping_is_preserved(tool):
    """A 'key:'-only chain must keep nested maps instead of flattening to root."""
    mod = _load()
    findings: list[dict] = []
    parsed = mod._parse_simple_yaml(
        "mcp:\n  servers:\n    local:\n      transport: bogus\n      command: \"\"\n",
        findings,
    )
    assert parsed == {"mcp": {"servers": {"local": {"transport": "bogus", "command": ""}}}}
    assert findings == []

    res = _invoke(tool, config="mcp:\n  servers:\n    local:\n      transport: bogus\n      command: \"\"\n")
    assert res["success"] is False
    assert "mcp.invalid_transport" in _checks(res)
    assert "mcp.missing_url" in _checks(res)
    assert "yaml.syntax" not in _checks(res)
    assert res["server_count"] == 1

    valid = (
        "mcp:\n"
        "  servers:\n"
        "    local:\n"
        "      transport: stdio\n"
        "      command: python\n"
        "    remote:\n"
        "      transport: sse\n"
        "      url: https://example.com/mcp\n"
        "      allowed_tools:\n"
        "        - \"fs:read_file\"\n"
        "        - -Dfoo:bar\n"
        "      command: unused\n"
    )
    good = _invoke(tool, config=valid)
    assert good["success"] is True, good
    assert good["server_count"] == 2
    assert "yaml.duplicate_key" not in _checks(good)

    dup = (
        "mcp:\n"
        "  servers:\n"
        "    local:\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      transport: sse\n"
    )
    assert "yaml.duplicate_key" in _checks(_invoke(tool, config=dup))


def test_yaml_empty_servers_with_sibling_key_reports_servers_null(tool):
    """'servers:' followed by a same-indent sibling key must be None, not a nested map."""
    for yaml_text in (
        "mcp:\n  servers:\n  transport: stdio\n",
        "mcp:\n  servers:\n  name: sibling\n  transport: stdio\n",
    ):
        res = _invoke(tool, config=yaml_text)
        assert res["success"] is False, res
        assert "mcp.servers_null" in _checks(res)
        assert "yaml.syntax" not in _checks(res)


def test_yaml_first_sequence_key_depth_and_map_item_sibling_isolation(tool):
    """First '- key: value' key and same-column sibling keys must be tracked accurately."""
    dup_first_key = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      name: s2\n"
    )
    res = _invoke(tool, config=dup_first_key)
    assert "yaml.duplicate_key" in _checks(res)

    dup_body_key = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      command: node\n"
    )
    res2 = _invoke(tool, config=dup_body_key)
    assert "yaml.duplicate_key" in _checks(res2)
    assert "mcp.missing_command" not in _checks(res2)


def test_yaml_doubled_quotes_allow_trailing_comment_stripping(tool):
    """YAML doubled quotes inside a scalar must not hide the trailing '#' comment."""
    mod = _load()
    assert mod._strip_inline_comment('command: "it\'s fine" # trailing comment') == 'command: "it\'s fine"'
    assert mod._strip_inline_comment("command: 'it''s ok' # trailing comment") == "command: 'it''s ok'"
    assert mod._strip_inline_comment('command: "a # b" # trailing comment') == 'command: "a # b"'

    yaml_text = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: \"it''s fine\" # trailing comment\n"
    )
    res = _invoke(tool, config=yaml_text)
    assert res["success"] is True, res
    assert res["server_count"] == 1


def test_result_truncation_at_max_findings(tool):
    """MAX_FINDINGS truncation must prioritize errors, set truncated and force success=false."""
    mod = _load()
    assert mod.MAX_FINDINGS == 500
    findings = [
        {"severity": "warning" if i % 2 else "error", "check": "mcp.test", "line": i, "message": f"f{i}"}
        for i in range(mod.MAX_FINDINGS + 26)
    ]
    res = mod._result(list(findings), server_count=1)
    assert res["truncated"] is True
    assert res["success"] is False
    assert res["total_findings"] == mod.MAX_FINDINGS + 26
    assert len(res["errors"]) + len(res["warnings"]) == mod.MAX_FINDINGS
    assert res["error_count"] + res["warning_count"] == mod.MAX_FINDINGS
    # 所有 error（263 条）优先保留，其余额度给 warning。
    assert res["error_count"] == 263
    assert res["warning_count"] == mod.MAX_FINDINGS - 263
    assert all(f["severity"] == "error" for f in res["errors"])
    assert all(f["severity"] == "warning" for f in res["warnings"])

    # 全 warning 也能被截断并强制 success=false。
    warnings_only = mod._result([{"severity": "warning", "check": "mcp.test", "message": "w"}] * (mod.MAX_FINDINGS + 5))
    assert warnings_only["truncated"] is True
    assert warnings_only["success"] is False
    assert len(warnings_only["warnings"]) == mod.MAX_FINDINGS

def test_secret_with_special_chars_is_detected(tool):
    config = (
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      env:\n"
        "        API_PASSWORD: p@ss!word#99$%\n"
    )
    res = _invoke(tool, config=config)
    assert res["success"] is False
    assert "mcp.plaintext_secret" in _checks(res)


def test_legitimate_non_credential_fields_are_not_plaintext_secrets(tool):
    """Keyword-substring / min-length=1 matching must not flag ordinary config fields."""
    cfg = {"mcp": {"servers": [{"name": "s1", "transport": "stdio", "command": "python",
                                "author": "Alice",
                                "args": ["-Dapi_key=debug"],
                                "env": {"AUTHOR": "Alice", "AUTH_MODE": "oauth2",
                                        "TOKEN_TTL": "300", "PATH": "/usr/bin",
                                        "MY_SECRET_KEY": "${MY_SECRET_KEY}"}}]}}
    res = _invoke(tool, config=cfg)
    assert res["success"] is True, res
    assert "mcp.plaintext_secret" not in _checks(res)


def test_yaml_list_item_first_key_nested_block(tool):
    """A '- key:' first entry may itself own a nested mapping or sequence."""
    yaml_text = (
        "mcp:\n"
        "  servers:\n"
        "    - env:\n"
        "        PATH: /usr/bin\n"
        "      name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "    - args:\n"
        "        - --verbose\n"
        "      name: s2\n"
        "      transport: stdio\n"
        "      command: python\n"
    )
    res = _invoke(tool, config=yaml_text)
    assert res["success"] is True, res
    assert res["server_count"] == 2
    assert "mcp.invalid_env" not in _checks(res)
    assert "yaml.syntax" not in _checks(res)


def test_yaml_document_markers_block_scalars_and_uppercase_null(tool):
    """Document markers, block scalars and NULL spellings must parse cleanly."""
    doc = (
        "---\n"
        "mcp:\n"
        "  servers:\n"
        "    - name: s1\n"
        "      transport: stdio\n"
        "      command: python\n"
        "      description: |\n"
        "        line one: value\n"
        "        line two: value\n"
        "      env:\n"
        "        NULL_VAL: NULL\n"
        "...\n"
    )
    res = _invoke(tool, config=doc)
    assert res["success"] is True, res
    assert "yaml.syntax" not in _checks(res)
    # 此处 env 是映射且其中某个键的值为 NULL，不是 env: null 本身。
    assert "mcp.invalid_env" not in _checks(res)
    findings: list = []
    parsed = _load()._parse_simple_yaml(doc, findings)
    assert parsed["mcp"]["servers"][0]["env"]["NULL_VAL"] is None
    assert "line one: value" in parsed["mcp"]["servers"][0]["description"]


def test_escaped_secret_url_credential_quoted_yaml_keys_and_null_env(tool):
    """Escaped JSON secrets, URL credentials, quoted YAML keys and null env must be checked."""
    escaped = {"mcp": {"servers": [{"name": "s1", "command": "python",
                                    "env": {"API_PASSWORD": 'p@ss\\"word123'}}]}}
    res = _invoke(tool, config=escaped)
    assert res["success"] is False
    assert "mcp.plaintext_secret" in _checks(res)

    escaped_inline = 'mcp:\n  servers:\n    - name: s1\n      command: python\n      env:\n        API_PASSWORD: "p@ss\\"word123"\n'
    res_inline = _invoke(tool, config=escaped_inline)
    assert "mcp.plaintext_secret" in _checks(res_inline)

    benign_escaped = {"mcp": {"servers": [{"name": "s1", "command": "python",
                                          "env": {"NOTE": 'a "quoted" note with \\ backslash'}}]}}
    assert "mcp.plaintext_secret" not in _checks(_invoke(tool, config=benign_escaped))

    cookie_cfg = {"mcp": {"servers": [{"name": "s1", "command": "python",
                                       "env": {"COOKIE": "sessionid=abcdefgh123456"}}]}}
    assert "mcp.plaintext_secret" in _checks(_invoke(tool, config=cookie_cfg))

    url_cfg = {"mcp": {"servers": [{"name": "s1", "transport": "streamable-http",
                                    "url": "https://user:secretpass123@host/mcp"}]}}
    res2 = _invoke(tool, config=url_cfg)
    assert res2["success"] is False
    assert "mcp.plaintext_secret" in _checks(res2)

    quoted = (
        "mcp:\n"
        '  "servers":\n'
        '    - "name": s1\n'
        '      "command": python\n'
        '      "env":\n'
        '        "PATH": /usr/bin\n'
    )
    res3 = _invoke(tool, config=quoted)
    assert res3["success"] is True, res3
    assert res3["server_count"] == 1

    null_env = {"mcp": {"servers": [{"name": "s1", "command": "python", "env": None}]}}
    res4 = _invoke(tool, config=null_env)
    assert "mcp.invalid_env" in _checks(res4)

    # JSON 引号紧跟凭据值末尾时也不漏报。
    inline_quoted = '{"mcp": {"servers": [{"name": "s1", "command": "python", "env": {"TOKEN": "sk-abcdefgh123456"}}]}}'
    assert "mcp.plaintext_secret" in _checks(_invoke(tool, config=inline_quoted))

    # 合规的环境变量引用 URL 不误报（含混合 userinfo）。
    for url in ("https://${MCP_USER}:${MCP_PASS}@host/mcp", "https://user:${MCP_PASS}@host/mcp"):
        env_url = {"mcp": {"servers": [{"name": "s1", "transport": "streamable-http", "url": url}]}}
        assert "mcp.plaintext_secret" not in _checks(_invoke(tool, config=env_url))
    mixed_secret = {"mcp": {"servers": [{"name": "s1", "transport": "streamable-http",
                                        "url": "https://${MCP_USER}:secretpass123@host/mcp"}]}}
    assert "mcp.plaintext_secret" in _checks(_invoke(tool, config=mixed_secret))

    # Bearer ${VAR} 引用不误报，Bearer + 明文令牌仍检出。
    bearer_env = {"mcp": {"servers": [{"name": "s1", "command": "python",
                                       "env": {"TOKEN": "Bearer ${TOKEN}"}}]}}
    assert "mcp.plaintext_secret" not in _checks(_invoke(tool, config=bearer_env))
    bearer_plain = {"mcp": {"servers": [{"name": "s1", "command": "python",
                                         "env": {"TOKEN": "Bearer abcdefgh123456"}}]}}
    assert "mcp.plaintext_secret" in _checks(_invoke(tool, config=bearer_plain))

    # 超长 JWT / base64 明文凭据同样检出。
    long_jwt = {"mcp": {"servers": [{"name": "s1", "command": "python",
                                     "env": {"ACCESS_TOKEN": "eyJhbGciOiJIUzI1NiJ9." + "A" * 500 + ".sig"}}]}}
    assert "mcp.plaintext_secret" in _checks(_invoke(tool, config=long_jwt))
