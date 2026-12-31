# -*- coding: utf-8 -*-
"""二期 Agent HTTP 接口与 SSE 流式端点集成测试。"""
import json
import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import main          # noqa: E402
import price_client  # noqa: E402

client = TestClient(main.app)


def _mock_offline_market(monkeypatch):
    monkeypatch.setattr(
        price_client,
        "market",
        lambda mat, days=30: {
            "material": mat,
            "available": False,
            "source": "none",
            "profile": None,
            "forecast": None,
            "fetched_at": None,
            "error": price_client.ERR_UNREACHABLE,
        },
    )


def _parse_sse(text):
    frames = []
    for block in text.strip().split("\n\n"):
        if not block.strip():
            continue
        evt = None
        data_lines = []
        for line in block.splitlines():
            if line.startswith("event:"):
                evt = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data_lines.append(line[len("data:"):].strip())
        if evt:
            frames.append((evt, json.loads("\n".join(data_lines))))
    return frames


def test_agent_status_endpoint(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    resp = client.get("/api/agent/status")
    assert resp.status_code == 200
    body = resp.json()
    assert "llm" in body and "project_a_configured" in body
    assert body["llm"]["configured"] is False
    assert "api_key" not in body["llm"]


def test_agent_run_sourcing_and_tender(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    _mock_offline_market(monkeypatch)

    resp = client.post(
        "/api/agent/run",
        json={"query": "帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {
        "ok", "mode", "task_type", "plan", "steps", "reflection", "result", "warnings"
    }
    assert body["ok"] is True
    assert body["mode"] == "rule_fallback"
    assert body["task_type"] == "sourcing_and_tender"
    assert body["reflection"]["passed"] is True
    assert "MSDS" in body["result"]["document"]
    assert len(body["result"]["suppliers"]) > 0


def test_agent_stream_sse_frames(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    _mock_offline_market(monkeypatch)

    resp = client.post(
        "/api/agent/stream",
        json={"query": "查询甲醇行情走势并生成100吨公开招标书"},
    )
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers.get("content-type", "")

    frames = _parse_sse(resp.text)
    events = [f[0] for f in frames]
    assert events[0] == "plan"
    assert events[-1] == "final"
    assert "reflection" in events
    starts = [f for f in frames if f[0] == "step_start"]
    ends = [f for f in frames if f[0] == "step_end"]
    assert len(starts) == len(ends) and len(starts) >= 2

    final_payload = frames[-1][1]
    assert set(final_payload.keys()) == {
        "ok", "mode", "task_type", "plan", "steps", "reflection", "result", "warnings"
    }


def test_agent_run_and_stream_blank_query(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")

    r_sync = client.post("/api/agent/run", json={"query": "   "})
    assert r_sync.status_code == 200
    assert r_sync.json()["ok"] is False

    r_stream = client.post("/api/agent/stream", json={"query": "   "})
    assert r_stream.status_code == 200
    frames = _parse_sse(r_stream.text)
    assert frames[0][0] == "error"
    assert frames[0][1]["code"] == "INVALID_INPUT"


def test_agent_run_bid_evaluate_via_params(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    resp = client.post(
        "/api/agent/run",
        json={
            "query": "帮我对比评标",
            "params": {
                "bids": [
                    {"supplier": "甲公司", "price": 2400, "qualification": "危化证", "credit": "AAA"},
                    {"supplier": "乙公司", "price": 2650, "qualification": "危化证", "credit": "AA"},
                ]
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["task_type"] == "bid_evaluate"
    ranking = body["result"]["evaluation"]["ranking"]
    assert len(ranking) == 2
    assert ranking[0]["supplier"] == "甲公司"


def test_phase1_endpoints_unchanged():
    r1 = client.post("/api/sourcing", json={"material": "甲醇", "top_k": 3})
    assert r1.status_code == 200
    assert set(r1.json().keys()) == {"suppliers"}

    r2 = client.post("/api/tender/generate", json={"material": "硫酸"})
    assert r2.status_code == 200
    assert set(r2.json().keys()) == {"document", "material", "method"}


def test_tenders_with_nan_does_not_500(monkeypatch):
    import pandas as pd

    df_nan = pd.DataFrame([
        {"material": "甲醇", "win_amount": float("nan"), "remark": None},
        {"material": "甲醇", "win_amount": 128000.0, "remark": "正常"},
    ])
    monkeypatch.setitem(main.DATA, "tenders", df_nan)

    resp = client.get("/api/tenders?material=甲醇&limit=10")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert body["tenders"][0]["win_amount"] is None

