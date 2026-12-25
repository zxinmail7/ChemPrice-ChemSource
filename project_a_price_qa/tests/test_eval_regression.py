# -*- coding: utf-8 -*-
"""项目 A 轻量离线 Eval 回归门禁测试（快跑、零外部 API 依赖）。

确保改代码或 Prompt 后，核心问价、别名容错、多原料预算计算、法规检索与域外拒答不退化。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import agent_runtime  # noqa: E402
import agents  # noqa: E402
from llm import llm  # noqa: E402


def test_offline_eval_regression_gate(monkeypatch):
    monkeypatch.setattr(llm, "mode", "rule")

    # 1. 基础问价
    r1 = agent_runtime.orchestrator.run("甲醇现在多少钱一吨？")
    assert r1["mode"] == "data" and "甲醇" in r1["answer"] and r1["review"]["numeric_ok"] is True

    # 2. 化工别名 + 错别字容错
    r2 = agent_runtime.orchestrator.run("火碱最近行情怎么样？")
    assert "烧碱" in r2["answer"]

    # 3. 多原料预算测算
    r3 = agent_runtime.orchestrator.run("甲醇和乙醇各买50吨要多少钱")
    assert "合计预估总预算" in r3["answer"]

    # 4. 法规 RAG 命中
    r4 = agents.answer_question("什么是框架协议采购？")
    assert r4["sources"] and "框架协议" in r4["answer"]

    # 5. 域外拒答
    r5 = agents.answer_question("明天火星天气怎么样？")
    assert r5["sources"] == []


def test_sse_and_mcp_self_test(monkeypatch):
    from fastapi.testclient import TestClient
    import main
    import mcp_server

    monkeypatch.setattr(main, "API_TOKEN", "")
    client = TestClient(main.app)
    r = client.post("/api/agent/sse", json={"question": "甲醇现在多少钱？"})
    assert r.status_code == 200
    assert "text/event-stream" in r.headers.get("content-type", "")
    assert "event: answer" in r.text

    assert mcp_server.run_self_test() == 0
