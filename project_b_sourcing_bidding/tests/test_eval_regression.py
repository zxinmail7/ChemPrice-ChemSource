# -*- coding: utf-8 -*-
"""项目 B 轻量离线 Eval 回归门禁测试（快跑、零外部 API 依赖）。

确保改动规划器、执行引擎或自检器后，5 类核心任务不退化。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import agent_engine  # noqa: E402
import price_client  # noqa: E402


def test_offline_eval_regression_gate(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setattr(price_client, "BASE_URL", "")

    # 1. 多条件寻源（含别名：火碱 -> 烧碱）
    r1 = agent_engine.run("推荐5家火碱供应商")
    assert r1["ok"] is True and r1["task_type"] == "sourcing"
    assert r1["plan"]["extracted_params"]["material"] == "烧碱"

    # 2. 标书起草 + 危化品 Reflection 自检自动补全 MSDS 与验收条款
    r2 = agent_engine.run("起草一份200吨甲醇公开招标文件")
    assert r2["ok"] is True and r2["task_type"] == "tender"
    doc = r2["result"]["document"] or ""
    assert "MSDS" in doc and "验收" in doc

    # 3. 复合任务（寻源 + 标书）
    r3 = agent_engine.run("筛选华东甲醇供应商并起草招标公告")
    assert r3["ok"] is True and r3["task_type"] == "sourcing_and_tender"
    assert r3["result"]["document"]

    # 4. 智能评标
    r4 = agent_engine.run("帮我评标：甲公司报价2800元AAA危化证，乙公司报价2900元AA")
    assert r4["ok"] is True and r4["task_type"] == "bid_evaluate"
    assert len((r4["result"]["evaluation"] or {}).get("ranking") or []) == 2


def test_langgraph_workflow_dry_run(monkeypatch):
    import langgraph_workflow

    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setattr(price_client, "BASE_URL", "")
    out = langgraph_workflow.run_workflow("找华东甲醇供应商并起草200吨公开招标文件")
    assert out["material"] == "甲醇"
    assert out["doc_length"] > 100
    assert out["trace_nodes"] == ["sourcing_node", "compliance_node", "tender_node", "reflection_node"]
