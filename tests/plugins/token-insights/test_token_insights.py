"""Offline checks for the WorkSwarm extension. Never read the user's ledgers."""
from __future__ import annotations

import importlib.util
import json
import socket
import sqlite3
import sys
from datetime import datetime, timezone
from http.client import HTTPResponse
from pathlib import Path
from urllib.parse import parse_qsl
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[3] / "extensions" / "token-insights"


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load_module("build_token_insights", ROOT / "build.py")
usage = load_module("token_insights_usage", ROOT / "package/insights/usage.py")


def test_workswarm_zip(tmp_path):
    first = builder.build(tmp_path / "first")
    second = builder.build(tmp_path / "second")
    assert first.read_bytes() == second.read_bytes()
    with ZipFile(first) as archive:
        assert archive.testzip() is None
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["package_type"] == "extension"
        assert manifest["package"]["domain"] == "agentserver"
        assert manifest["package"]["id"] == "webui.token-insights"
        assert manifest["enable"] is True
        assert {item["slot"] for item in manifest["ui"]["items"]} == {
            "application.menu", "application.menu.main",
        }
        expected = {
            "manifest.json", manifest["display"]["avatar"], manifest["extensions"][0]["module"],
            "insights/__init__.py", "insights/transport.py", "insights/usage.py",
            "assets/index.html", "assets/style.css", "assets/app.js", "assets/details.js",
        }
        assert set(archive.namelist()) == expected
        for name in expected:
            assert archive.read(name) == (ROOT / "package" / name).read_bytes()


@pytest.fixture
def ledger(tmp_path):
    folder = tmp_path / "agent/sessions/test-session"
    folder.mkdir(parents=True)
    (folder / "metadata.json").write_text(
        json.dumps({"mode": "team.work.normal", "project_id": "p1"}), encoding="utf-8"
    )
    (tmp_path / "agent/projects.json").write_text(
        json.dumps({"projects": [{"project_id": "p1", "name": "Project 1"}]}), encoding="utf-8"
    )
    conn = sqlite3.connect(folder / usage.LEDGER)
    try:
        conn.execute("PRAGMA journal_mode=wal")
        conn.execute("CREATE TABLE usage_events(request_id TEXT PRIMARY KEY, category TEXT,"
                     "input_tokens INTEGER, output_tokens INTEGER)")
        conn.execute("INSERT INTO usage_events VALUES ('a', 'main', 100, 3)")
        conn.commit()
        yield folder, conn, usage.Report(tmp_path, tmp_path / "state/categories.json")
    finally:
        conn.close()


def test_wal_deduplication_cache_and_dates(ledger):
    folder, conn, report = ledger
    now = datetime(2026, 12, 23, 16, 45, tzinfo=timezone.utc)
    event = dict(request_id="a", phase="post_call", event_type="context.usage",
                 timestamp=now.isoformat(), model="test-model",
                 kv_cache={"request": dict(authoritative=True, input_tokens=100, cache_read_tokens=90)})
    history = [event, event, {"content": "chat must stay private"}]
    (folder / "history.jsonl").write_text("\n".join(map(json.dumps, history)), encoding="utf-8")
    before = (folder / usage.LEDGER).read_bytes()
    conn.execute("INSERT INTO usage_events VALUES ('b', 'others', NULL, 19)")
    data = report.snapshot()
    assert "chat must stay private" not in json.dumps(data)
    assert data["sessions"][0]["project"] == "Project 1"
    row, = data["rows"]
    assert (row["calls"], row["input"], row["output"], row["read"]) == (1, 100, 3, 90)
    assert row["date"] == now.astimezone().date().isoformat()
    assert row["model"] == "test-model"
    conn.commit()
    rows = report.snapshot()["rows"]
    assert len(rows) == 2
    other = next(r for r in rows if r["role"] == "others")
    assert (other["date"], other["partial"], other["input"], other["output"]) == ("", 1, 0, 19)
    assert (folder / usage.LEDGER).read_bytes() == before


def test_log_metadata_fallback_and_unreliable_cache(ledger):
    _, _, report = ledger
    logs = report.home / "logs/agent"
    logs.mkdir(parents=True)
    event = dict(request_id="a", event_type="context.usage", phase="post_call",
                 timestamp=1798051200, model="fallback",
                 kv_cache={"request": dict(authoritative=True, input_tokens=200, cache_read_tokens=60)})
    (logs / "context_usage.jsonl").write_text(
        "bad json\n" + json.dumps({"payload": event}), encoding="utf-8"
    )
    row, = report.snapshot()["rows"]
    assert row["model"] == "fallback" and row["date"]
    assert (row["input"], row["read"], row["observed"]) == (100, 0, 0)


def test_label_persistence_reset_and_validation(ledger):
    folder, _, report = ledger
    meta = (folder / "metadata.json").read_bytes()
    session, = report.snapshot()["sessions"]
    assert session["business"] == "团队协作"
    key = session["id"]
    for bad_id, bad_value in [(key, "全部"), (key, "x" * 29), (key, "a\nb"), ("missing", "OK")]:
        with pytest.raises(ValueError):
            report.rename(bad_id, bad_value)
    assert not report.state.exists()
    report.rename(key, "研发")
    fresh = usage.Report(report.home, report.state)
    assert fresh.snapshot()["sessions"][0]["business"] == "研发"
    fresh.rename(key, "")
    assert fresh.snapshot()["sessions"][0]["business"] == "团队协作"
    assert (folder / "metadata.json").read_bytes() == meta


@pytest.mark.parametrize(("meta", "label"), [
    ({"cron_id": "scheduled", "team_name": "team"}, "定时任务"),
    ({"team_name": "team", "work_mode": "code"}, "团队协作"),
    ({"work_mode": "code"}, "代码开发"),
    ({"channel_id": "web"}, "日常对话"),
    ({}, "其他业务"),
])
def test_business_priority(meta, label):
    assert usage.classify(meta, "session") == label


def test_empty_invalid_and_removed_sessions(ledger):
    folder, conn, report = ledger
    conn.execute("INSERT INTO usage_events VALUES ('x', 'main', -1, NULL)")
    conn.commit()
    broken = folder.parent / "broken"
    broken.mkdir()
    (broken / usage.LEDGER).write_bytes(b"bad database")
    data = report.snapshot()
    assert (data["invalid"], data["skipped"], len(data["rows"])) == (1, 1, 1)
    conn.close()
    (folder / usage.LEDGER).unlink()
    (broken / usage.LEDGER).unlink()
    data = report.snapshot()
    assert data["sessions"] == [] and data["rows"] == []


def test_cached_data_marked_stale_when_busy(ledger, monkeypatch):
    _, conn, report = ledger
    initial = report.snapshot()["rows"]

    def busy(path):
        raise sqlite3.OperationalError("busy")

    with monkeypatch.context() as patch:
        patch.setattr(usage, "read_ledger", busy)
        conn.execute("INSERT INTO usage_events VALUES ('b', 'others', 7, 2)")
        conn.commit()
        data = report.snapshot()
        assert data["stale"] == 1 and data["rows"] == initial
    assert len(report.snapshot()["rows"]) == 2


def test_packaged_channel_requires_valid_key_and_origin(tmp_path, ledger, monkeypatch):
    _, _, report = ledger
    with ZipFile(builder.build(tmp_path / "dist")) as archive:
        archive.extractall(tmp_path / "unpacked")
    monkeypatch.syspath_prepend(str(tmp_path / "unpacked"))
    from insights.transport import UsageChannel

    class Owner:
        pass

    owner = Owner()
    channel = UsageChannel(owner, report)
    params = dict(parse_qsl(channel.fragment[1:]))

    def request(route, payload, origin="null", key=params["key"]):
        # Send the small JSON body with the headers. A denied request can
        # close before a second send on Windows, masking the HTTP status.
        port = int(params["port"])
        body = json.dumps(payload).encode("ascii")
        header = (
            f"POST {route} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
            f"Origin: {origin}\r\nX-Insights: {key}\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
        )
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(header.encode("ascii") + body)
            with HTTPResponse(conn) as response:
                response.begin()
                return response.status, json.loads(response.read())

    try:
        assert request("/api/usage", {}, key="wrong")[0] == 403
        assert request("/api/usage", {}, origin="https://example.org")[0] == 403
        status, data = request("/api/usage", {})
        assert status == 200 and data["rows"][0]["input"] == 100
        key = data["sessions"][0]["id"]
        change = {"id": key, "label": "研发"}
        assert request("/api/business", change, key="wrong")[0] == 403
        assert not report.state.exists()
        assert request("/api/business", change) == (200, {"label": "研发"})
        assert json.loads(report.state.read_text(encoding="utf-8")) == {key: "研发"}
    finally:
        del owner
        for name in ("insights.transport", "insights.usage", "insights"):
            sys.modules.pop(name, None)
