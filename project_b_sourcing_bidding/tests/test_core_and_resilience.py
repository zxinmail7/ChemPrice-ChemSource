# -*- coding: utf-8 -*-
"""核心后端接口、Agent 工具正常调用与异常兜底自动化测试（离线可跑）。"""
import json
import os
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import agent_tools   # noqa: E402
import llm_client    # noqa: E402
import main          # noqa: E402
import price_client  # noqa: E402

client = TestClient(main.app)


@pytest.fixture(autouse=True)
def reset_external_state(monkeypatch):
    """每次用例前重置外部依赖状态，防止冷静期或环境变量相互污染。"""
    monkeypatch.setattr(price_client, "BASE_URL", "http://project-a.test")
    monkeypatch.setattr(price_client, "_down_until", 0.0)
    monkeypatch.setenv("LLM_API_KEY", "")


# ---------------------------------------------------------------------------
# 1. 核心后端接口正常调用全覆盖
# ---------------------------------------------------------------------------
def test_health_and_data_browse_endpoints():
    r_root = client.get("/")
    assert r_root.status_code == 200
    body_root = r_root.json()
    assert body_root["status"] == "ok"
    assert body_root["data_count"] == {"tenders": 1488, "suppliers": 500}

    r_tenders = client.get("/api/tenders", params={"material": "甲醇", "limit": 5})
    assert r_tenders.status_code == 200
    t_body = r_tenders.json()
    assert set(t_body.keys()) == {"tenders", "total"}
    assert len(t_body["tenders"]) <= 5 and t_body["total"] > 0

    r_sup = client.get("/api/suppliers", params={"limit": 5})
    assert r_sup.status_code == 200
    assert set(r_sup.json().keys()) == {"suppliers"}
    assert len(r_sup.json()["suppliers"]) == 5

    r_trace = client.get("/api/trace/stats")
    assert r_trace.status_code == 200
    assert "enabled" in r_trace.json()


def test_core_sourcing_tender_bid_normal(monkeypatch):
    monkeypatch.setattr(
        price_client,
        "market",
        lambda mat, days=30: {
            "material": mat,
            "available": True,
            "source": "project_a",
            "profile": {"material": mat, "unit": "元/吨", "latest_price": 2520.0, "latest_date": "2026-12-18"},
            "forecast": {"material": mat, "trend": "平稳", "change_pct": 0.5, "predict_next": 2530.0},
            "fetched_at": "2026-12-18T10:00:00",
            "error": None,
        },
    )

    r_src = client.post("/api/sourcing", json={"material": "甲醇", "top_k": 3})
    assert r_src.status_code == 200
    assert len(r_src.json()["suppliers"]) == 3

    r_ten = client.post("/api/tender/generate", json={"material": "甲醇", "quantity": "100", "budget": ""})
    assert r_ten.status_code == 200
    ten_body = r_ten.json()
    assert set(ten_body.keys()) == {"document", "material", "method"}
    assert "七、行情参考" in ten_body["document"]

    r_bid = client.post(
        "/api/bid/evaluate",
        json={
            "bids": [
                {"supplier": "甲公司", "price": 2500, "qualification": "危化证", "credit": "AAA"},
                {"supplier": "乙公司", "price": 2700, "qualification": "危化证", "credit": "AA"},
            ]
        },
    )
    assert r_bid.status_code == 200
    bid_body = r_bid.json()
    assert set(bid_body.keys()) == {"ranking", "advice"}
    assert bid_body["ranking"][0]["supplier"] == "甲公司"


def test_tools_gateway_normal_calls(monkeypatch):
    monkeypatch.setattr(price_client, "BASE_URL", "")
    r_list = client.get("/api/tools")
    assert r_list.status_code == 200
    names = {t["name"] for t in r_list.json()["tools"]}
    assert names == {"search_suppliers", "generate_tender_doc", "evaluate_bids"}

    r1 = client.post("/api/tools/search_suppliers", json={"material": "硫酸", "top_k": 2})
    assert r1.status_code == 200 and r1.json()["ok"] is True

    r2 = client.post("/api/tools/generate_tender_doc", json={"material": "硫酸"})
    assert r2.status_code == 200 and r2.json()["ok"] is True

    r3 = client.post(
        "/api/tools/evaluate_bids",
        json={"bids": [{"supplier": "甲公司", "price": 3000, "credit": "AA"}]},
    )
    assert r3.status_code == 200 and r3.json()["ok"] is True


def test_materials_online_and_offline_fallback(monkeypatch):
    class OkResp:
        status_code = 200

        def json(self):
            return {"materials": ["甲醇", "硫酸"]}

    class OkClient:
        def request(self, *a, **k):
            return OkResp()

    monkeypatch.setattr(price_client, "_get_client", lambda: OkClient())
    r_ok = client.get("/api/materials")
    assert r_ok.status_code == 200
    assert r_ok.json() == {"materials": ["甲醇", "硫酸"]}

    price_client._down_until = 0.0

    class TimeoutClient:
        def request(self, *a, **k):
            raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(price_client, "_get_client", lambda: TimeoutClient())
    r_fb = client.get("/api/materials")
    assert r_fb.status_code == 200
    fb_body = r_fb.json()
    assert set(fb_body.keys()) == {"materials"}
    assert len(fb_body["materials"]) > 10
    assert "甲醇" in fb_body["materials"]


# ---------------------------------------------------------------------------
# 2. 外部行情接口超时 / 未启动 / 异常状态码兜底
# ---------------------------------------------------------------------------
def test_market_timeout_and_connect_error_degrade(monkeypatch):
    class TimeoutClient:
        def request(self, *a, **k):
            raise httpx.ReadTimeout("read timeout")

    monkeypatch.setattr(price_client, "_get_client", lambda: TimeoutClient())
    r_to = client.get("/api/market/甲醇")
    assert r_to.status_code == 200
    b_to = r_to.json()
    assert set(b_to.keys()) == {
        "material", "available", "source", "profile", "forecast", "fetched_at", "error"
    }
    assert b_to["available"] is False and b_to["error"] == "project_a_unreachable"

    # 重置冷静期再验证 ConnectError（项目 A 未启动）
    price_client._down_until = 0.0

    class DownClient:
        def request(self, *a, **k):
            raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(price_client, "_get_client", lambda: DownClient())
    r_down = client.get("/api/market/甲醇")
    assert r_down.status_code == 200
    assert r_down.json()["available"] is False
    assert r_down.json()["error"] == "project_a_unreachable"

    r_tender = client.post("/api/tender/generate", json={"material": "甲醇", "quantity": "100", "budget": ""})
    assert r_tender.status_code == 200
    assert set(r_tender.json().keys()) == {"document", "material", "method"}

    r_agent = client.post(
        "/api/agent/run",
        json={"query": "帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书"},
    )
    assert r_agent.status_code == 200
    ag = r_agent.json()
    assert ag["ok"] is True
    market_steps = [s for s in ag["steps"] if s["tool"] == "get_market_with_fallback"]
    assert market_steps and market_steps[0]["status"] == "degraded"
    assert ag["result"]["tender_history"]["found"] is True
    assert any("降级" in w or "未连接" in w for w in ag["warnings"])


def test_market_upstream_http_errors_degrade(monkeypatch):
    for status_code, expected_err in [
        (401, "project_a_unauthorized"),
        (404, "unknown_material"),
        (500, "project_a_error"),
    ]:
        price_client._down_until = 0.0
        monkeypatch.setattr(
            price_client,
            "_request",
            lambda m, p, j=None, sc=status_code: (sc, {"detail": "err"}),
        )
        r = client.get("/api/market/甲醇")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is False
        assert body["error"] == expected_err


# ---------------------------------------------------------------------------
# 3. 空输入与非法入参兜底（绝不 500）
# ---------------------------------------------------------------------------
def test_empty_and_invalid_agent_inputs():
    for bad_q in ("", "   "):
        r_sync = client.post("/api/agent/run", json={"query": bad_q})
        assert r_sync.status_code == 200
        body = r_sync.json()
        assert body["ok"] is False
        assert set(body.keys()) == {
            "ok", "mode", "task_type", "plan", "steps", "reflection", "result", "warnings"
        }

        r_stream = client.post("/api/agent/stream", json={"query": bad_q})
        assert r_stream.status_code == 200
        assert "event: error" in r_stream.text
        assert "INVALID_INPUT" in r_stream.text


def test_phase1_edge_and_invalid_inputs():
    r_unknown = client.post("/api/sourcing", json={"material": "火星超导材料XYZ", "top_k": 5})
    assert r_unknown.status_code == 200
    assert r_unknown.json() == {"suppliers": []}

    r_empty_bids = client.post("/api/bid/evaluate", json={"bids": []})
    assert r_empty_bids.status_code == 200
    assert r_empty_bids.json() == {"ranking": [], "advice": "无投标数据"}

    r_neg = client.post("/api/bid/evaluate", json={"bids": [{"supplier": "甲", "price": -10}]})
    assert r_neg.status_code == 422

    r_bad_credit = client.post(
        "/api/bid/evaluate",
        json={"bids": [{"supplier": "甲", "price": 1000, "credit": "SSSS"}]},
    )
    assert r_bad_credit.status_code == 422

    r_tool_empty = client.post("/api/tools/search_suppliers", json={"material": ""})
    assert r_tool_empty.status_code == 400
    assert r_tool_empty.json()["error"]["code"] == "INVALID_INPUT"


# ---------------------------------------------------------------------------
# 4. 关键 Agent 工具边界与大模型超时兜底
# ---------------------------------------------------------------------------
def test_agent_tools_empty_and_unknown_inputs():
    h1 = agent_tools.lookup_tender_history("")
    assert h1["found"] is False and h1["record_count"] == 0

    h2 = agent_tools.lookup_tender_history("不存在原料XYZ")
    assert h2["found"] is False and h2["record_count"] == 0

    s1 = agent_tools.search_suppliers_filtered("")
    assert s1["suppliers"] == [] and s1["total_matched"] == 0

    e1 = agent_tools.evaluate_bids_tool([])
    assert e1["ok"] is True and e1["data"]["ranking"] == []


def test_llm_timeout_graceful_fallback_in_agent_run(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake-key")
    monkeypatch.setattr(price_client, "BASE_URL", "")

    def raise_timeout(*a, **k):
        raise httpx.ReadTimeout("llm timeout")

    monkeypatch.setattr(llm_client, "_post_chat", raise_timeout)
    r = client.post("/api/agent/run", json={"query": "起草一份100吨甲醇公开招标书"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["mode"] == "rule_fallback"
    assert "# 招标公告" in body["result"]["document"]
    assert any("降级" in w or "异常" in w for w in body["warnings"])
    json.dumps(body, ensure_ascii=False, allow_nan=False)
