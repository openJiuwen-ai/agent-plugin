import asyncio
import importlib.util
import json
import zipfile
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from package.routing import policy
from package.routing.extension import create_extension


def test_artifact(tmp_path):
    path = Path(__file__).resolve().parents[1] / "build.py"
    spec = importlib.util.spec_from_file_location("routing_build", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with zipfile.ZipFile(module.build(tmp_path)) as bundle:
        assert tuple(bundle.namelist()) == module.FILES
        assert "manifest.json" in bundle.namelist()
        assert json.loads(bundle.read("config.json"))["target_model"] == "GLM-5.3"


@pytest.mark.parametrize("mode", ["manual", "image", "low", "success", "rejected"])
def test_handler(mode, caplog):
    caplog.set_level('INFO', logger='model-routing')
    extension = create_extension()
    registrar = Mock()
    extension.register(registrar)
    registrar.register_event_handler.assert_called_once_with("model.before_bind", extension.on_before_bind, {})
    request = SimpleNamespace(
        schema_version=1, enable_routing=mode != "manual",
        has_images=mode == "image", input_status="complete",
        input_text="继续" if mode == "low" else "请分析为什么冬季气温低于夏季，并逐步解释原因。",
        thinking_type="enabled", baseline_model_id="A",
    )
    event = SimpleNamespace(event_input=request)
    ops = SimpleNamespace(model=SimpleNamespace(
        list=AsyncMock(return_value={"models": [
            {"model_id": "B", "model_name": "glm-5.3", "enabled": True}]}),
        select=AsyncMock(return_value={"status": "rejected" if mode == "rejected" else "staged",
                                       "proposal_id": "p"}),
    ))
    forward = AsyncMock(return_value={"status": "default"})
    out = asyncio.run(extension.on_before_bind(event, ops, forward))
    forward.assert_awaited_once_with(event)
    assert out["status"] == ("ack" if mode == "success" else "default")
    assert ops.model.list.await_count == ops.model.select.await_count == int(mode in ("success", "rejected"))
    if mode in ("success", "rejected"):
        ops.model.list.assert_awaited_once_with()
        ops.model.select.assert_awaited_once_with("B", "complex_task")

    record = json.loads(caplog.messages[-1].split("] ", 1)[1])
    assert record["result"] == ("ack" if mode == "success" else "pass")
    assert record["baseline_id"] == "A"
    assert request.input_text not in caplog.text
    if mode in ("success", "rejected"):
        assert record["score"] == record["threshold"] == 40
        assert record["select_status"] == ("staged" if mode == "success" else "rejected")


@pytest.mark.parametrize("mode,reason", [
    ("custom", "complex_task"), ("missing", "target_not_configured"),
    ("absent", "target_unavailable"), ("ambiguous", "target_ambiguous"),
    ("failure", "RuntimeError"), ("cancel", "CancelledError"),
])
def test_configured_decision(tmp_path, monkeypatch, caplog, mode, reason):
    caplog.set_level("INFO", logger="model-routing")
    monkeypatch.setattr(policy, "CONFIG", tmp_path / "config.json")
    if mode != "missing":
        policy.CONFIG.write_text('{"target_model":" Other-Model "}', encoding="utf-8")
    extension = create_extension()
    request = SimpleNamespace(schema_version=1, enable_routing=True, has_images=False,
                              input_status="complete", thinking_type=None, baseline_model_id="A",
                              input_text="请分析为什么冬季气温低于夏季，并逐步解释原因。")
    models = [{"model_name": "GLM-5.3", "model_id": "B", "enabled": True}]
    if mode != "absent":
        models.append(dict(models[0], model_name="other-model", model_id="C"))
    if mode == "ambiguous":
        models.append(dict(models[0], model_name="OTHER-MODEL", model_id="D"))
    api = SimpleNamespace(list=AsyncMock(return_value={"models": models}),
                          select=AsyncMock(return_value={"status": "staged", "proposal_id": "secret"}))
    ops = SimpleNamespace(model=api, session_context=SimpleNamespace(session_id="s1"))
    event = SimpleNamespace(event_input=request)
    forward = AsyncMock(return_value={"status": "default"})
    call = extension.on_before_bind(event, ops, forward)
    if mode in ("failure", "cancel"):
        error = RuntimeError if mode == "failure" else asyncio.CancelledError
        api.list.side_effect = error("secret")
        with pytest.raises(error):
            asyncio.run(call)
    else:
        result = asyncio.run(call)
        forward.assert_awaited_once_with(event)
        assert result["status"] == ("ack" if mode == "custom" else "default")
    if mode == "custom":
        api.select.assert_awaited_once_with("C", "complex_task")
    else:
        api.select.assert_not_awaited()
    if mode == "missing":
        api.list.assert_not_awaited()
    record = json.loads(caplog.messages[-1].split("] ", 1)[1])
    assert record["session_id"] == "s1" and record["reason"] == reason
    assert record["duration_ms"] >= 0
    assert "secret" not in caplog.text and request.input_text not in caplog.text


@pytest.mark.parametrize("catalog,proposal", [
    (None, None), ({}, None), ({"models": [None]}, None), ({"models": {}}, None),
    ("valid", None), ("valid", {"status": "staged"}),
    ("valid", {"status": "duplicate", "proposal_id": " "}),
])
def test_invalid_response_preserves_receipt(catalog, proposal):
    if catalog == "valid":
        catalog = {"models": [{"model_name": "GLM-5.3", "enabled": True, "model_id": "B"}]}
    api = SimpleNamespace(list=AsyncMock(return_value=catalog), select=AsyncMock(return_value=proposal))
    request = SimpleNamespace(schema_version=1, enable_routing=True, has_images=False,
                              input_status="complete", thinking_type=None, baseline_model_id="A",
                              input_text="请分析为什么冬季气温低于夏季，并逐步解释原因。")
    event = SimpleNamespace(event_input=request)
    forward = AsyncMock(return_value={"status": "default"})
    result = asyncio.run(create_extension().on_before_bind(event, SimpleNamespace(model=api), forward))
    assert result is forward.return_value
    forward.assert_awaited_once_with(event)
