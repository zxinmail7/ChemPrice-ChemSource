import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from fastapi.testclient import TestClient

import agent_runtime
from llm import LLMClient, llm
import main
import session_store


def test_missing_material_triggers_clarification():
    events = list(agent_runtime.orchestrator.stream_run("帮我查一下最近价格"))
    final = events[-1]
    assert final["type"] == "answer"
    assert final["needs_clarification"] is True
    assert "material" in final["missing"]
    assert final["options"]


def test_price_query_checks_profile_before_answering():
    events = list(agent_runtime.orchestrator.stream_run("甲醇现在什么价格？"))
    tool_calls = [e["tool"] for e in events if e["type"] == "tool_call"]
    assert tool_calls == ["get_material_profile", "query_price"]
    final = events[-1]
    assert final["needs_clarification"] is False
    assert "99.9%" in final["answer"]
    assert final["structured"]["kind"] == "price"


def test_spec_mismatch_triggers_clarification():
    events = list(agent_runtime.orchestrator.stream_run("95%甲醇现在多少钱？"))
    tool_calls = [e["tool"] for e in events if e["type"] == "tool_call"]
    assert tool_calls == ["get_material_profile"]
    final = events[-1]
    assert final["needs_clarification"] is True
    assert final["missing"] == ["spec"]
    assert "99.9%" in final["options"]


def test_forecast_query_uses_profile_and_predict():
    events = list(agent_runtime.orchestrator.stream_run("预测甲醇近15天价格趋势"))
    tool_calls = [e["tool"] for e in events if e["type"] == "tool_call"]
    assert tool_calls == ["get_material_profile", "predict_price"]
    final = events[-1]
    assert final["structured"]["kind"] == "forecast"
    assert len(final["structured"]["forecast"]["history"]) == 15


def test_llm_unavailable_fallback(monkeypatch):
    monkeypatch.setattr(llm, "mode", "api")
    monkeypatch.setattr(llm, "base_url", "http://127.0.0.1:59999")
    monkeypatch.setattr(llm, "chat_with_tools", lambda *a, **kw: None)

    events = list(agent_runtime.orchestrator.stream_run("甲醇现在多少钱？"))
    final = events[-1]
    assert final["type"] == "answer"
    assert "甲醇" in final["answer"]
    assert any(e["type"] == "tool_call" and e["tool"] == "get_material_profile" for e in events)


def test_agent_run_and_stream_endpoints():
    client = TestClient(main.app)

    r1 = client.post("/api/agent/run", json={"question": "甲醇现在多少钱？"})
    assert r1.status_code == 200
    assert set(r1.json().keys()) == {"answer", "sources", "mode", "steps", "review", "plan_reason"}

    r2 = client.post("/api/agent/stream", json={"question": "预测甲醇趋势"})
    assert r2.status_code == 200
    lines = [json.loads(line) for line in r2.text.strip().splitlines() if line.strip()]
    assert any(ev["type"] == "thought" for ev in lines)
    assert any(ev["type"] == "tool_call" for ev in lines)
    assert lines[-1]["type"] == "answer"


def test_frontend_app_served():
    client = TestClient(main.app)
    r = client.get("/app/")
    assert r.status_code == 200
    assert '<div id="root"></div>' in r.text


def test_llm_chat_url_deduplicates_v1():
    c = LLMClient()
    c.base_url = "https://api.deepseek.com"
    assert c._chat_url() == "https://api.deepseek.com/v1/chat/completions"
    c.base_url = "https://api.openai.com/v1"
    assert c._chat_url() == "https://api.openai.com/v1/chat/completions"
    c.base_url = "http://127.0.0.1:8000/v1/"
    assert c._chat_url() == "http://127.0.0.1:8000/v1/chat/completions"


def test_multi_turn_price_then_regulation_no_leak():
    sid = "test_price_then_reg"
    session_store.reset(sid)
    try:
        client = TestClient(main.app)
        r1 = client.post("/api/agent/stream", json={"question": "甲醇现在什么价格？", "session_id": sid})
        assert r1.status_code == 200

        r2 = client.post("/api/agent/stream", json={"question": "危险化学品经营需要什么资质？", "session_id": sid})
        assert r2.status_code == 200
        lines = [json.loads(line) for line in r2.text.strip().splitlines() if line.strip()]
        tool_calls = [ev["tool"] for ev in lines if ev["type"] == "tool_call"]
        final = lines[-1]
        assert tool_calls == ["ask_question"]
        assert "元/吨" not in final["answer"]
    finally:
        session_store.reset(sid)


def test_multi_turn_clarify_preserves_forecast_intent():
    sid = "test_clarify_forecast"
    session_store.reset(sid)
    try:
        client = TestClient(main.app)
        r1 = client.post("/api/agent/stream", json={"question": "预测95%甲醇近15天价格趋势", "session_id": sid})
        assert r1.status_code == 200
        lines1 = [json.loads(line) for line in r1.text.strip().splitlines() if line.strip()]
        assert lines1[-1]["needs_clarification"] is True

        r2 = client.post("/api/agent/stream", json={"question": "99.9%", "session_id": sid})
        assert r2.status_code == 200
        lines2 = [json.loads(line) for line in r2.text.strip().splitlines() if line.strip()]
        tool_calls = [ev["tool"] for ev in lines2 if ev["type"] == "tool_call"]
        final = lines2[-1]
        assert tool_calls == ["get_material_profile", "predict_price"]
        assert final["structured"]["kind"] == "forecast"
        assert len(final["structured"]["forecast"]["history"]) == 15
    finally:
        session_store.reset(sid)


def test_unknown_material_gives_not_found_hint():
    events = list(agent_runtime.orchestrator.stream_run("稀土现在什么价格？"))
    final = events[-1]
    assert final["needs_clarification"] is True
    assert "稀土" in final["answer"]
    assert "暂未收录" in final["answer"]


def test_session_history_not_duplicated():
    sid = "test_no_dup_hist"
    session_store.reset(sid)
    try:
        session_store.append(sid, "user", "甲醇现在什么价格？")
        session_store.append(sid, "bot", "甲醇最新报价 2523.9 元/吨")
        req = main.ChatReq(question="危险化学品需要什么资质？", history=["甲醇现在什么价格？"], session_id=sid)
        resolved = main._resolve_history(req)
        assert resolved == ["甲醇现在什么价格？", "甲醇最新报价 2523.9 元/吨"]
    finally:
        session_store.reset(sid)


def test_missing_material_chaxia_not_treated_as_unknown():
    events = list(agent_runtime.orchestrator.stream_run("帮我查下报价"))
    final = events[-1]
    assert final["needs_clarification"] is True
    assert "哪种" in final["answer"]
    assert "查下" not in final["answer"]
    assert "暂未收录" not in final["answer"]


def test_region_mismatch_triggers_clarification_and_followup():
    sid = "test_region_clarify"
    session_store.reset(sid)
    try:
        client = TestClient(main.app)
        r1 = client.post("/api/agent/stream", json={"question": "华南地区甲醇现在多少钱一吨？", "session_id": sid})
        assert r1.status_code == 200
        lines1 = [json.loads(line) for line in r1.text.strip().splitlines() if line.strip()]
        tools1 = [ev["tool"] for ev in lines1 if ev["type"] == "tool_call"]
        final1 = lines1[-1]
        assert tools1 == ["get_material_profile"]
        assert final1["needs_clarification"] is True
        assert final1["missing"] == ["region"]
        assert "华东市场" in final1["options"]

        r2 = client.post("/api/agent/stream", json={"question": "华东市场", "session_id": sid})
        assert r2.status_code == 200
        lines2 = [json.loads(line) for line in r2.text.strip().splitlines() if line.strip()]
        tools2 = [ev["tool"] for ev in lines2 if ev["type"] == "tool_call"]
        final2 = lines2[-1]
        assert tools2 == ["get_material_profile", "query_price"]
        assert final2["needs_clarification"] is False
        assert "元/吨" in final2["answer"]
    finally:
        session_store.reset(sid)


def test_chemical_alias_and_colloquial_price():
    for question, expected_mat in [
        ("工业酒精近期贵不贵", "乙醇"),
        ("火碱最近什么价位？", "烧碱"),
        ("过氧化氢现在多少钱一吨？", "双氧水"),
    ]:
        events = list(agent_runtime.orchestrator.stream_run(question))
        calls = [e for e in events if e["type"] == "tool_call"]
        assert [c["tool"] for c in calls] == ["get_material_profile", "query_price"]
        assert calls[0]["args"]["material"] == expected_mat
        final = events[-1]
        assert expected_mat in final["answer"]
        assert "元/吨" in final["answer"]


def test_typo_correction_for_material_and_rag():
    events1 = list(agent_runtime.orchestrator.stream_run("甲纯最近价格怎么样？"))
    calls1 = [e for e in events1 if e["type"] == "tool_call"]
    assert [c["tool"] for c in calls1] == ["get_material_profile", "query_price"]
    assert calls1[0]["args"]["material"] == "甲醇"
    assert "元/吨" in events1[-1]["answer"]

    events2 = list(agent_runtime.orchestrator.stream_run("易至毒化学品怎么买"))
    calls2 = [e for e in events2 if e["type"] == "tool_call"]
    assert [c["tool"] for c in calls2] == ["ask_question"]
    ans2 = events2[-1]["answer"]
    assert "公安机关" in ans2 or "备案" in ans2


def test_multi_material_comparison_and_budget_calculation():
    import agents
    events = list(agent_runtime.orchestrator.stream_run("对比一下甲醇和乙醇的最新报价，各买 50 吨大约要多少预算？"))
    calls = [e for e in events if e["type"] == "tool_call"]
    queried = {(c["tool"], (c.get("args") or {}).get("material")) for c in calls}
    assert ("get_material_profile", "甲醇") in queried
    assert ("query_price", "甲醇") in queried
    assert ("get_material_profile", "乙醇") in queried
    assert ("query_price", "乙醇") in queried

    ans = events[-1]["answer"]
    assert "| 原料 |" in ans
    expected_total = 50 * agents.material_profile("甲醇")["latest_price"] + 50 * agents.material_profile("乙醇")["latest_price"]
    assert f"{expected_total:,.2f}" in ans

    # 近似概念对比问法（无问价/预算词）仍应走 ask_question
    events_qa = list(agent_runtime.orchestrator.stream_run("纯碱和烧碱有什么区别？"))
    calls_qa = [e["tool"] for e in events_qa if e["type"] == "tool_call"]
    assert calls_qa == ["ask_question"]


def test_multi_turn_price_history_does_not_break_typo_rag():
    sid = "test_browser_4turn_rag"
    session_store.reset(sid)
    try:
        client = TestClient(main.app)
        for q in (
            "帮我查一下最近价格",
            "甲醇现在什么价格？",
            "对比一下甲醇和乙醇的最新报价，各买 50 吨大约要多少预算",
        ):
            r = client.post("/api/agent/stream", json={"question": q, "session_id": sid})
            assert r.status_code == 200

        r4 = client.post("/api/agent/stream", json={"question": "易至毒化学品怎么买", "session_id": sid})
        assert r4.status_code == 200
        lines = [json.loads(line) for line in r4.text.strip().splitlines() if line.strip()]
        tools4 = [ev["tool"] for ev in lines if ev["type"] == "tool_call"]
        ans4 = lines[-1]["answer"]
        assert tools4 == ["ask_question"]
        assert "公安机关" in ans4 or "备案" in ans4
    finally:
        session_store.reset(sid)


def test_reflection_catches_hallucinated_price_number():
    reviewer = agent_runtime.ReviewAgent()
    res = reviewer.review({
        "answer": "甲醇最新报价为 9999.9 元/吨，涨幅 35.2%。",
        "sources": [{"type": "price", "title": "甲醇", "text": "甲醇最新价 2523.9 元/吨"}],
        "mode": "llm",
        "needs_clarification": False,
        "structured": {"kind": "price", "price": {"material": "甲醇", "price": 2523.9}},
    })
    assert res["numeric_ok"] is False
    assert "9999.9" in res["unverified_numbers"]
    assert res["notes"]


def test_reflection_passes_verified_price_and_logs_span():
    import observability
    observability.clear_recent()
    observability.start_trace("test_reflection_trace", input_data={"question": "甲醇现在什么价格？"})
    try:
        events = list(agent_runtime.orchestrator.stream_run("甲醇现在什么价格？"))
        final = events[-1]
        assert final["review"]["grounded"] is True
        assert final["review"]["numeric_ok"] is True
        assert final["review"]["unverified_numbers"] == []
    finally:
        observability.end_trace()
    evs = observability.recent_events()
    assert any((e.get("body") or {}).get("name") == "reflection_review" for e in evs)
