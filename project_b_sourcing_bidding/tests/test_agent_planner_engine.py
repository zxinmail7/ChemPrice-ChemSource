# -*- coding: utf-8 -*-
"""二期 Plan-and-Solve 核心编排（agent_planner + agent_engine）离线单元测试。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import agent_engine   # noqa: E402
import agent_planner  # noqa: E402
import llm_client     # noqa: E402
import price_client   # noqa: E402


def test_planner_longest_material_match():
    assert agent_planner._extract_material("需要采购聚乙烯颗粒100吨") == "聚乙烯"
    assert agent_planner._extract_material("查询丙二醇近期价格") == "丙二醇"
    assert agent_planner._extract_material("帮我找二甲苯供应商") == "二甲苯"
    assert agent_planner._extract_material("采购硫酸铵50吨") == "硫酸铵"


def test_planner_sourcing_and_tender_extraction(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    query = "帮我找华东地区有危化证、信用AA级以上的甲醇供应商，并起草一份200吨邀请招标书，截止15天"
    mode, plan, warnings = agent_planner.make_plan(query)

    assert mode == "rule_fallback"
    assert plan["task_type"] == "sourcing_and_tender"
    ext = plan["extracted_params"]
    assert ext["material"] == "甲醇"
    assert ext["province"] == "华东"
    assert ext["qualification"] == "危险化学品经营许可证"
    assert ext["min_credit"] == "AA"
    assert ext["quantity"] == "200"
    assert ext["unit"] == "吨"
    assert ext["method"] == "邀请招标"
    assert ext["deadline"] == "15"
    assert len(plan["outline"]) == 7
    assert [s["tool"] for s in plan["steps"]] == [
        "get_market_with_fallback",
        "lookup_tender_history",
        "search_suppliers_filtered",
        "generate_tender_draft",
    ]
    assert len(warnings) >= 1


def test_planner_llm_fallback_on_error(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "fake-key")
    monkeypatch.setattr(
        llm_client,
        "chat",
        lambda *a, **k: {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": llm_client.ERR_UNREACHABLE,
            "detail": "mock network error",
        },
    )
    mode, plan, warnings = agent_planner.make_plan("推荐甲醇供应商")
    assert mode == "rule_fallback"
    assert plan["task_type"] == "sourcing"
    assert any("降级" in w for w in warnings)


def test_engine_sourcing_and_tender_offline_fallback(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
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

    res = agent_engine.run("帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书")
    assert set(res.keys()) == {
        "ok", "mode", "task_type", "plan", "steps", "reflection", "result", "warnings"
    }
    assert res["ok"] is True
    assert res["mode"] == "rule_fallback"
    assert res["task_type"] == "sourcing_and_tender"
    assert res["result"]["result_type"] == "composite"
    assert any(s["status"] == "degraded" for s in res["steps"])

    doc = res["result"]["document"]
    assert "# 招标公告" in doc
    assert "- 技术规格：" in doc
    assert "本地历史成交参考" in doc

    dumped = json.dumps(res, ensure_ascii=False, allow_nan=False)
    assert "甲醇" in dumped


def test_engine_stream_events_order(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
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
            "error": price_client.ERR_NOT_CONFIGURED,
        },
    )

    events = list(agent_engine.stream_run("查询甲醇近期行情走势"))
    names = [e[0] for e in events]
    assert names[0] == "plan"
    assert names[-1] == "final"
    assert "reflection" in names
    starts = [e for e in events if e[0] == "step_start"]
    ends = [e for e in events if e[0] == "step_end"]
    assert len(starts) == len(ends) and len(starts) >= 2


def test_engine_bid_evaluate_and_empty_query(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")

    ok_eval = agent_engine.run(
        "帮我评标",
        params={
            "bids": [
                {"supplier": "甲公司", "price": 2500, "qualification": "危化证", "credit": "AAA"},
                {"supplier": "乙公司", "price": 2700, "qualification": "危化证", "credit": "AA"},
            ]
        },
    )
    assert ok_eval["ok"] is True
    assert ok_eval["task_type"] == "bid_evaluate"
    assert ok_eval["result"]["result_type"] == "table"
    assert len(ok_eval["result"]["evaluation"]["ranking"]) == 2

    bad_eval = agent_engine.run(
        "帮我评标",
        params={"bids": [{"supplier": "甲公司", "price": -1, "credit": "AAA"}]},
    )
    assert bad_eval["ok"] is True
    assert bad_eval["steps"][0]["status"] == "error"
    assert bad_eval["result"]["evaluation"] is None

    empty_res = agent_engine.run("   ")
    assert empty_res["ok"] is False
    assert set(empty_res.keys()) == {
        "ok", "mode", "task_type", "plan", "steps", "reflection", "result", "warnings"
    }


def test_extract_bids_from_text_rich_formats(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")

    q1 = "帮我评标：甲公司报价2500元 AAA 有危化证，乙公司报价2700元/吨 AA 安许证，丙公司报价2850元 A 无资质"
    bids1 = agent_planner._extract_bids_from_text(q1)
    assert len(bids1) == 3
    assert bids1[0]["supplier"] == "甲公司" and bids1[0]["price"] == 2500.0
    assert bids1[0]["qualification"] == "危险化学品经营许可证" and bids1[0]["credit"] == "AAA"
    assert bids1[1]["supplier"] == "乙公司" and bids1[1]["price"] == 2700.0
    assert bids1[1]["qualification"] == "安全生产许可证" and bids1[1]["credit"] == "AA"
    assert bids1[2]["supplier"] == "丙公司" and bids1[2]["price"] == 2850.0
    assert "qualification" not in bids1[2] and bids1[2]["credit"] == "A"

    res1 = agent_engine.run(q1)
    assert res1["ok"] is True
    assert len(res1["result"]["evaluation"]["ranking"]) == 3

    q2 = "对比万华化学报价2600元/吨 AA 危化证；巴斯夫报价2800元 AAA"
    bids2 = agent_planner._extract_bids_from_text(q2)
    assert len(bids2) == 2
    assert bids2[0]["supplier"] == "万华化学" and bids2[1]["supplier"] == "巴斯夫"

    q_neg = "帮我评标：甲公司报价-100元 AAA"
    bids_neg = agent_planner._extract_bids_from_text(q_neg)
    assert len(bids_neg) == 1 and bids_neg[0]["price"] == -100.0
    res_neg = agent_engine.run(q_neg)
    assert res_neg["steps"][0]["status"] == "error"


def test_extract_province_fallback_and_no_false_positive():
    p1 = agent_planner._extract_params("帮我找火星省有危化证的双氧水供应商")
    assert p1["province"] == "火星省"

    p2 = agent_planner._extract_params("推荐月球市甲醇供应商")
    assert p2["province"] == "月球市"

    p3 = agent_planner._extract_params("帮我省点钱买100吨甲醇，查一下市场价格")
    assert p3["province"] is None


def test_planner_colloquial_bid_intent_and_llm_guardrails(monkeypatch):
    # 1) AG13 口语“评个标”在规则与 LLM 试图篡改为 sourcing / 伪造报价时均受护栏保护
    monkeypatch.setenv("LLM_API_KEY", "fake-key")
    monkeypatch.setattr(
        llm_client,
        "chat",
        lambda *a, **k: {
            "ok": True,
            "content": "{}",
            "parsed": {
                "task_type": "sourcing",
                "extracted_params": {
                    "material": "甲醇, 硫酸, 液碱",
                    "bids": [{"supplier": "万华化学", "price": 9999}],
                },
                "outline": [],
            },
            "error": None,
            "detail": "",
        },
    )
    res_ag13 = agent_engine.run("帮我给万华化学和巴斯夫评个标，看看选哪家")
    assert res_ag13["task_type"] == "bid_evaluate"
    assert res_ag13["plan"]["extracted_params"]["bids"] == []
    assert res_ag13["plan"]["extracted_params"]["material"] == ""
    assert res_ag13["reflection"]["passed"] is False
    assert any(i["code"] == "BID_EVAL_INCOMPLETE" for i in res_ag13["reflection"]["issues"])

    # 2) AG07 无原料评标句：拦截 LLM 整串抄入或猜测无关原料名
    res_ag07 = agent_engine.run("帮我评标：甲公司报价2500元 AAA，乙公司报价2700元 AA，丙公司报价2850元 A")
    assert res_ag07["task_type"] == "bid_evaluate"
    assert res_ag07["plan"]["extracted_params"]["material"] == ""

    # 3) AG09 口语“最多给4家”抽到 top_k=4，且不被 LLM 默认值 10 冲掉
    monkeypatch.setattr(
        llm_client,
        "chat",
        lambda *a, **k: {
            "ok": True,
            "content": "{}",
            "parsed": {
                "task_type": "sourcing",
                "extracted_params": {"top_k": 10},
                "outline": [],
            },
            "error": None,
            "detail": "",
        },
    )
    mode, plan, _ = agent_planner.make_plan("帮我挑几家靠谱的华北卖烧碱的厂家，最好带安许证，最多给4家")
    assert mode == "llm"
    assert plan["extracted_params"]["top_k"] == 4


