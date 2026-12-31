# -*- coding: utf-8 -*-
"""二期 Reflection 自检与自动修正模块（agent_reflector）离线单元测试。"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import agent_engine     # noqa: E402
import llm_client       # noqa: E402
import price_client     # noqa: E402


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


def test_reflect_tender_auto_fixes_hazmat_budget_and_qa(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    _mock_offline_market(monkeypatch)

    res = agent_engine.run("起草一份100吨甲醇公开招标书")
    refl = res["reflection"]
    doc = res["result"]["document"]

    assert refl["passed"] is True
    assert refl["mode"] == "rule"
    codes = {i["code"]: i for i in refl["issues"]}

    assert "HAZMAT_COMPLIANCE" in codes and codes["HAZMAT_COMPLIANCE"]["auto_fixed"] is True
    assert "BUDGET_UNSPECIFIED" in codes and codes["BUDGET_UNSPECIFIED"]["auto_fixed"] is True
    assert "MISSING_DELIVERY_QA_CLAUSE" in codes and codes["MISSING_DELIVERY_QA_CLAUSE"]["auto_fixed"] is True
    assert "PLACEHOLDER_PURCHASER" in codes and codes["PLACEHOLDER_PURCHASER"]["auto_fixed"] is False

    assert "MSDS" in doc
    assert "危险货物道路运输" in doc
    assert "本地历史均价估算约" in doc
    assert "验收" in doc


def test_reflect_sourcing_empty_auto_relaxes_filters(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    _mock_offline_market(monkeypatch)

    res = agent_engine.run("帮我找火星省有危化证的甲醇供应商")
    refl = res["reflection"]
    codes = {i["code"]: i for i in refl["issues"]}

    assert "SOURCING_EMPTY_RELAXED" in codes
    assert codes["SOURCING_EMPTY_RELAXED"]["auto_fixed"] is True
    assert len(res["result"]["suppliers"]) > 0
    # 只能放宽地区，绝不能放宽法定危化资质红线
    for s in res["result"]["suppliers"]:
        assert "危险化学品" in s["qualification"]
    assert res["result"]["meta"].get("sourcing_relaxed") is True
    assert any("放宽" in w for w in res["warnings"])


def test_reflect_bid_disqualifies_unqualified_low_price_bidder(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    res = agent_engine.run(
        "帮我对甲醇投标进行评标",
        params={
            "material": "甲醇",
            "bids": [
                {"supplier": "低价无证厂", "price": 1800, "qualification": "无资质", "credit": "AAA"},
                {"supplier": "合规持证厂", "price": 2600, "qualification": "危险化学品经营许可证", "credit": "AA"},
            ],
        },
    )
    ranking = res["result"]["evaluation"]["ranking"]
    assert ranking[0]["supplier"] == "合规持证厂"
    assert ranking[0]["disqualified"] is False
    assert ranking[1]["supplier"] == "低价无证厂"
    assert ranking[1]["disqualified"] is True
    codes = {i["code"] for i in res["reflection"]["issues"]}
    assert "UNQUALIFIED_BIDDER" in codes


def test_reflect_bid_evaluate_warnings_and_error(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")

    spread_res = agent_engine.run(
        "帮我评标",
        params={
            "bids": [
                {"supplier": "甲公司", "price": 2000, "qualification": "危化证", "credit": "AAA"},
                {"supplier": "乙公司", "price": 3000, "qualification": "危化证", "credit": "AA"},
            ]
        },
    )
    codes = {i["code"] for i in spread_res["reflection"]["issues"]}
    assert "INSUFFICIENT_BIDDERS" in codes
    assert "PRICE_SPREAD_ALERT" in codes
    assert spread_res["reflection"]["passed"] is True

    bad_res = agent_engine.run(
        "帮我评标",
        params={"bids": [{"supplier": "甲公司", "price": -1, "credit": "AAA"}]},
    )
    assert bad_res["reflection"]["passed"] is False
    bad_codes = {i["code"] for i in bad_res["reflection"]["issues"]}
    assert "BID_EVAL_INCOMPLETE" in bad_codes


def test_reflect_can_be_disabled(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    _mock_offline_market(monkeypatch)

    res = agent_engine.run("起草一份100吨甲醇公开招标书", enable_reflection=False)
    assert res["reflection"]["issues"] == []
    assert "跳过" in res["reflection"]["summary"]
    assert "补充商务与质量验收条款" not in res["result"]["document"]


def test_reflect_llm_semantic_review_and_fallback(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    _mock_offline_market(monkeypatch)

    def fake_chat(messages, temperature=0.2, json_mode=False, timeout=None):
        sys_text = messages[0]["content"]
        if "Plan-and-Solve" in sys_text:
            return {
                "ok": True,
                "content": "{}",
                "parsed": {
                    "goal": "生成甲醇招标文件",
                    "task_type": "tender",
                    "extracted_params": {"material": "甲醇"},
                    "outline": ["一、项目概况", "二、资格要求"],
                },
                "error": None,
                "detail": None,
            }
        return {
            "ok": True,
            "content": "{}",
            "parsed": {
                "extra_issues": [
                    {
                        "code": "PACKAGING_CHECK",
                        "severity": "info",
                        "field": "document",
                        "message": "建议明确槽车或桶装交货包装要求",
                    }
                ],
                "review_note": "ok",
            },
            "error": None,
            "detail": None,
        }

    monkeypatch.setattr(llm_client, "chat", fake_chat)
    ok_res = agent_engine.run("起草一份100吨甲醇公开招标书")
    assert ok_res["reflection"]["mode"] == "llm"
    assert any(i["code"] == "PACKAGING_CHECK" for i in ok_res["reflection"]["issues"])

    def fail_review(messages, temperature=0.2, json_mode=False, timeout=None):
        sys_text = messages[0]["content"]
        if "Plan-and-Solve" in sys_text:
            return fake_chat(messages, temperature, json_mode, timeout)
        return {
            "ok": False,
            "content": None,
            "parsed": None,
            "error": llm_client.ERR_UNREACHABLE,
            "detail": "timeout",
        }

    monkeypatch.setattr(llm_client, "chat", fail_review)
    fb_res = agent_engine.run("起草一份100吨甲醇公开招标书")
    assert fb_res["reflection"]["mode"] == "rule"
    assert any("大模型语义自检异常" in w for w in fb_res["warnings"])


def test_reflect_composite_json_safe(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    _mock_offline_market(monkeypatch)

    res = agent_engine.run("帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书")
    assert res["ok"] is True
    assert res["reflection"]["passed"] is True
    sups = res["result"]["suppliers"]
    assert len(sups) > 0
    # 精准命中真实华东持证供应商，不再触发放宽也不混入无证企业
    assert not res["result"]["meta"].get("sourcing_relaxed")
    for s in sups:
        assert "危险化学品" in s["qualification"]
    assert "补充商务与质量验收条款" in res["result"]["document"]

    dumped = json.dumps(res, ensure_ascii=False, allow_nan=False)
    assert "甲醇" in dumped


def test_reflect_crash_blocks_approval(monkeypatch):
    import agent_reflector

    def _boom(*args, **kwargs):
        raise RuntimeError("simulated crash")

    monkeypatch.setattr(agent_reflector, "_check_and_fix_document", _boom)
    warnings = []
    refl, _ = agent_reflector.reflect(
        {"task_type": "tender", "extracted_params": {"material": "甲醇"}},
        [],
        {"document": "# 招标公告"},
        warnings,
    )
    assert refl["passed"] is False
    assert any(
        i["code"] == "REFLECTION_CRASHED" and i["severity"] == "error" and not i["auto_fixed"]
        for i in refl["issues"]
    )

