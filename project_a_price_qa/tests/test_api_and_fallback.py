import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient
import httpx

from llm import llm
import main
import observability


def test_core_endpoints_and_tools_normal():
    client = TestClient(main.app)

    r_root = client.get("/")
    assert r_root.status_code == 200
    assert r_root.json()["status"] == "ok"

    r_mats = client.get("/api/materials")
    assert r_mats.status_code == 200
    assert len(r_mats.json()["materials"]) >= 50

    r_prof = client.get("/api/materials/甲醇")
    assert r_prof.status_code == 200
    assert r_prof.json()["material"] == "甲醇"
    assert "99.9%" in r_prof.json()["specs"]

    r_chat_price = client.post("/api/chat", json={"question": "甲醇现在什么价格？"})
    assert r_chat_price.status_code == 200
    assert r_chat_price.json()["mode"] == "data"

    r_chat_rag = client.post("/api/chat", json={"question": "什么是框架协议采购？"})
    assert r_chat_rag.status_code == 200
    assert r_chat_rag.json()["sources"]

    r_pred = client.post("/api/price/predict", json={"material": "甲醇", "days": 15})
    assert r_pred.status_code == 200
    assert len(r_pred.json()["history"]) == 15

    r_tools = client.get("/api/tools")
    assert r_tools.status_code == 200
    names = {t["name"] for t in r_tools.json()["tools"]}
    assert {"ask_question", "predict_price", "get_material_profile", "query_price"} <= names

    for tool_name, payload in [
        ("get_material_profile", {"material": "甲醇"}),
        ("query_price", {"material": "甲醇", "days": 30}),
        ("predict_price", {"material": "甲醇", "days": 15}),
        ("ask_question", {"question": "投标保证金一般是多少？"}),
    ]:
        rt = client.post(f"/api/tools/{tool_name}", json=payload)
        assert rt.status_code == 200
        body = rt.json()
        assert body["ok"] is True
        assert body["tool"] == tool_name

    r_obs = client.get("/api/observability/status")
    assert r_obs.status_code == 200
    assert set(r_obs.json().keys()) >= {"enabled", "configured", "host", "sent", "failed"}


def test_empty_and_invalid_input_fallbacks():
    client = TestClient(main.app)

    r_empty_run = client.post("/api/agent/run", json={"question": "   "})
    assert r_empty_run.status_code == 200
    assert r_empty_run.json()["answer"]

    r_empty_stream = client.post("/api/agent/stream", json={"question": ""})
    assert r_empty_stream.status_code == 200
    last = json.loads(r_empty_stream.text.strip().splitlines()[-1])
    assert last["needs_clarification"] is True

    r_bad_ask = client.post("/api/tools/ask_question", json={"question": ""})
    assert r_bad_ask.status_code == 400
    assert r_bad_ask.json()["error"]["code"] == "INVALID_INPUT"

    r_bad_days = client.post("/api/tools/predict_price", json={"material": "甲醇", "days": 1})
    assert r_bad_days.status_code == 400
    assert r_bad_days.json()["error"]["code"] == "INVALID_INPUT"

    r_unknown_mat = client.get("/api/materials/不存在的稀土原料")
    assert r_unknown_mat.status_code == 404

    r_bad_spec = client.post("/api/tools/query_price", json={"material": "甲醇", "days": 30, "spec": "80%"})
    assert r_bad_spec.status_code == 404
    assert r_bad_spec.json()["error"]["code"] == "NOT_FOUND"


def test_external_llm_timeout_and_connect_error_fallback(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(llm, "mode", "api")
    monkeypatch.setattr(llm, "base_url", "http://127.0.0.1:59999")
    monkeypatch.setattr(llm, "max_retries", 0)

    def raise_timeout(*args, **kwargs):
        raise httpx.TimeoutException("simulated timeout")

    monkeypatch.setattr(httpx, "post", raise_timeout)
    r1 = client.post("/api/chat", json={"question": "什么是框架协议采购？"})
    assert r1.status_code == 200
    assert r1.json()["mode"] == "rule"
    assert r1.json()["answer"]

    def raise_connect(*args, **kwargs):
        raise httpx.ConnectError("simulated unstarted external service")

    monkeypatch.setattr(httpx, "post", raise_connect)
    r2 = client.post("/api/agent/stream", json={"question": "甲醇现在什么价格？"})
    assert r2.status_code == 200
    lines = [json.loads(line) for line in r2.text.strip().splitlines() if line.strip()]
    assert lines[-1]["type"] == "answer"
    assert "甲醇" in lines[-1]["answer"]


def test_langfuse_unstarted_service_does_not_break_chat(monkeypatch):
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "true")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setenv("LANGFUSE_HOST", "http://127.0.0.1:59998")
    observability.reload_config()
    try:
        client = TestClient(main.app)
        r = client.post("/api/chat", json={"question": "投标保证金一般是多少？"})
        assert r.status_code == 200
        assert r.json()["answer"]
    finally:
        monkeypatch.delenv("LANGFUSE_TRACING_ENABLED", raising=False)
        monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
        monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
        monkeypatch.delenv("LANGFUSE_HOST", raising=False)
        observability.reload_config()


def test_observability_traces_nodes_and_rag_spans():
    client = TestClient(main.app)

    observability.clear_recent()
    r1 = client.post("/api/agent/stream", json={"question": "甲醇现在什么价格？"})
    assert r1.status_code == 200
    evs1 = observability.recent_events()
    types1 = {e["type"] for e in evs1}
    names1 = {(e.get("body") or {}).get("name") for e in evs1}
    assert "trace-create" in types1
    assert "span-create" in types1
    assert "tool:get_material_profile" in names1
    assert "tool:query_price" in names1
    tool_span = next(e for e in evs1 if (e.get("body") or {}).get("name") == "tool:get_material_profile")
    assert tool_span["body"]["input"] == {"material": "甲醇"}
    assert tool_span["body"]["output"]["ok"] is True
    assert "duration_ms" in tool_span["body"]["metadata"]

    observability.clear_recent()
    r2 = client.post("/api/agent/stream", json={"question": "危险化学品经营需要什么资质？"})
    assert r2.status_code == 200
    evs2 = observability.recent_events()
    names2 = {(e.get("body") or {}).get("name") for e in evs2}
    trace_ids = {
        (e.get("body") or {}).get("traceId") or (e.get("body") or {}).get("id")
        for e in evs2
    }
    assert "tool:ask_question" in names2
    assert "rag_retrieve" in names2
    assert len(trace_ids) == 1


def test_local_jsonl_trace_written_when_langfuse_disabled(monkeypatch, tmp_path):
    trace_file = tmp_path / "traces.jsonl"
    monkeypatch.setenv("LANGFUSE_TRACING_ENABLED", "false")
    monkeypatch.setenv("LOCAL_TRACE_ENABLED", "true")
    monkeypatch.setenv("LOCAL_TRACE_FILE", str(trace_file))
    observability.reload_config()
    try:
        assert observability.is_enabled() is False
        client = TestClient(main.app)

        r1 = client.post("/api/agent/stream", json={"question": "甲醇现在什么价格？"})
        assert r1.status_code == 200
        r2 = client.post("/api/chat", json={"question": "危险化学品经营需要什么资质？"})
        assert r2.status_code == 200

        lines = [json.loads(line) for line in trace_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(lines) == 2

        t_agent, t_chat = lines[0], lines[1]
        assert "tool:get_material_profile" in t_agent["nodes"]
        assert "tool:query_price" in t_agent["nodes"]
        assert t_agent["duration_ms"] is not None
        prof_span = next(s for s in t_agent["spans"] if s["name"] == "tool:get_material_profile")
        assert prof_span["input"] == {"material": "甲醇"}
        assert prof_span["output"]["ok"] is True

        assert "rag_retrieve" in t_chat["nodes"]

        r_api = client.get("/api/observability/traces?limit=5")
        assert r_api.status_code == 200
        assert len(r_api.json()["traces"]) == 2
    finally:
        monkeypatch.delenv("LANGFUSE_TRACING_ENABLED", raising=False)
        monkeypatch.delenv("LOCAL_TRACE_ENABLED", raising=False)
        monkeypatch.delenv("LOCAL_TRACE_FILE", raising=False)
        observability.reload_config()
