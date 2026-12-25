# -*- coding: utf-8 -*-
"""二期双轨底座（llm_client）与 Agent 工具层（agent_tools）离线单元测试。"""
import json
import os
import sys

import httpx
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import agent_tools  # noqa: E402
import agents       # noqa: E402
import llm_client   # noqa: E402
import price_client # noqa: E402


def test_llm_not_configured(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    assert llm_client.is_configured() is False

    st = llm_client.status()
    assert st["configured"] is False
    assert "api_key" not in st
    assert "LLM_API_KEY" not in st

    res = llm_client.chat([{"role": "user", "content": "hi"}])
    assert res["ok"] is False
    assert res["error"] == llm_client.ERR_NOT_CONFIGURED
    assert res["content"] is None and res["parsed"] is None


def test_llm_chat_errors_and_fenced_json(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key-only")
    monkeypatch.setenv("LLM_BASE_URL", "https://mock-llm.test/v1")

    def raise_connect(*a, **k):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(llm_client, "_post_chat", raise_connect)
    r1 = llm_client.chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert r1["ok"] is False and r1["error"] == llm_client.ERR_UNREACHABLE

    def fenced_ok(*a, **k):
        return 200, {
            "choices": [{"message": {"content": "```json\n{\"goal\": \"采购甲醇\"}\n```"}}]
        }

    monkeypatch.setattr(llm_client, "_post_chat", fenced_ok)
    r2 = llm_client.chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert r2["ok"] is True
    assert r2["parsed"] == {"goal": "采购甲醇"}

    def bad_json(*a, **k):
        return 200, {"choices": [{"message": {"content": "这不是JSON"}}]}

    monkeypatch.setattr(llm_client, "_post_chat", bad_json)
    r3 = llm_client.chat([{"role": "user", "content": "hi"}], json_mode=True)
    assert r3["ok"] is False and r3["error"] == llm_client.ERR_BAD_RESPONSE


def test_lookup_tender_history():
    res = agent_tools.lookup_tender_history("甲醇", limit=3)
    assert res["found"] is True
    assert res["record_count"] > 0
    assert len(res["common_specs"]) > 0
    assert res["avg_unit_price"] is not None and res["avg_unit_price"] > 0
    assert len(res["recent_tenders"]) <= 3
    # 确保全部值为合法 JSON（无 NaN）
    dumped = json.dumps(res, ensure_ascii=False, allow_nan=False)
    assert "甲醇" in dumped

    miss = agent_tools.lookup_tender_history("不存在原料XYZ")
    assert miss["found"] is False
    assert miss["record_count"] == 0
    assert miss["recent_tenders"] == []


def test_search_suppliers_filtered():
    plain = agent_tools.search_suppliers_filtered("甲醇", top_k=5)
    expected = agents.search_suppliers("甲醇", top_k=5)
    assert plain["suppliers"] == expected
    assert plain["unfiltered_count"] >= len(expected)

    east_keywords = agent_tools._REGION_PROVINCES["华东"]
    east = agent_tools.search_suppliers_filtered("甲醇", top_k=10, province="华东")
    assert len(east["suppliers"]) > 0
    for s in east["suppliers"]:
        assert any(k in (s["province"] + s["city"]) for k in east_keywords)

    hazmat = agent_tools.search_suppliers_filtered("甲醇", top_k=10, qualification="危化")
    assert len(hazmat["suppliers"]) > 0
    for s in hazmat["suppliers"]:
        assert ("危险化学品" in s["qualification"]) or ("危化" in s["qualification"])

    high_credit = agent_tools.search_suppliers_filtered("甲醇", top_k=10, min_credit="AA")
    assert len(high_credit["suppliers"]) > 0
    for s in high_credit["suppliers"]:
        assert s["credit_rating"] in ("AAA", "AA")

    strict_empty = agent_tools.search_suppliers_filtered("甲醇", province="火星省")
    assert strict_empty["suppliers"] == []
    assert strict_empty["total_matched"] == 0
    assert strict_empty["unfiltered_count"] > 0


def test_get_market_with_fallback(monkeypatch):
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
    degraded = agent_tools.get_market_with_fallback("甲醇", 30)
    assert degraded["available"] is False
    assert degraded["degraded"] is True
    assert degraded["degrade_reason"] == price_client.ERR_UNREACHABLE
    assert degraded["degrade_message"]
    assert degraded["source"] == "local_history_fallback"
    assert degraded["local_reference"]["found"] is True

    monkeypatch.setattr(
        price_client,
        "market",
        lambda mat, days=30: {
            "material": mat,
            "available": True,
            "source": "project_a",
            "profile": {"material": mat, "unit": "元/吨", "latest_price": 2523.9},
            "forecast": {"material": mat, "predict_next": 2498.4},
            "fetched_at": "2026-12-18T10:00:00",
            "error": None,
        },
    )
    ok_res = agent_tools.get_market_with_fallback("甲醇", 30)
    assert ok_res["available"] is True
    assert ok_res["degraded"] is False
    assert ok_res["source"] == "project_a"
    assert ok_res["local_reference"] is None


def test_evaluate_bids_tool():
    ok_res = agent_tools.evaluate_bids_tool([
        {"supplier": "甲公司", "price": 2500, "qualification": "危化证", "credit": "AAA"},
        {"supplier": "乙公司", "price": 2700, "qualification": "危化证", "credit": "AA"},
    ])
    assert ok_res["ok"] is True
    assert "ranking" in ok_res["data"]
    assert len(ok_res["data"]["ranking"]) == 2

    bad_res = agent_tools.evaluate_bids_tool([
        {"supplier": "甲公司", "price": 0, "credit": "AAA"},
    ])
    assert bad_res["ok"] is False
    assert bad_res["error"]["code"] == "INVALID_INPUT"
