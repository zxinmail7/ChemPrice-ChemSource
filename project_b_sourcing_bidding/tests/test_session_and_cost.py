# -*- coding: utf-8 -*-
"""项目 B 断点续跑（session_store）、成本计量（usage_meter）与化工别名标准化单测。"""
import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import agent_engine  # noqa: E402
import agent_tools  # noqa: E402
import chem_normalize  # noqa: E402
import main  # noqa: E402
import price_client  # noqa: E402
import session_store  # noqa: E402
import usage_meter  # noqa: E402


def test_session_store_checkpoint_and_resume(tmp_path, monkeypatch):
    db_file = tmp_path / "b_sessions_test.db"
    monkeypatch.setenv("SESSION_DB", str(db_file))
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setattr(price_client, "BASE_URL", "")

    calls = {"sourcing": 0, "market": 0}
    orig_sourcing = agent_tools.search_suppliers_filtered
    orig_market = agent_tools.get_market_with_fallback

    def counted_sourcing(*a, **kw):
        calls["sourcing"] += 1
        return orig_sourcing(*a, **kw)

    fail_first = {"flag": True}

    def flaky_market(*a, **kw):
        calls["market"] += 1
        if fail_first["flag"]:
            fail_first["flag"] = False
            raise RuntimeError("simulated transient network drop")
        return orig_market(*a, **kw)

    monkeypatch.setattr(agent_tools, "search_suppliers_filtered", counted_sourcing)
    monkeypatch.setattr(agent_tools, "get_market_with_fallback", flaky_market)

    run_id = "run_resume_demo_001"
    # 第一次执行：step_1（寻源）成功落盘，step_2（行情）模拟异常失败
    res1 = agent_engine.run("帮我找甲醇供应商", run_id=run_id, session_id="sess_1")
    assert res1["ok"] is True
    assert calls["sourcing"] == 1
    assert calls["market"] == 1

    saved = session_store.get_run(run_id)
    assert saved is not None
    assert saved["status"] == "failed"
    done_map = session_store.completed_steps(run_id)
    assert "step_1" in done_map
    assert "step_2" not in done_map

    # 第二次携同一 run_id + resume=True 续跑：step_1 应直接复用断点不重跑，仅重跑 step_2
    res2 = agent_engine.run("帮我找甲醇供应商", run_id=run_id, session_id="sess_1", resume=True)
    assert res2["ok"] is True
    assert calls["sourcing"] == 1, "已完成的 step_1 不应重复执行"
    assert calls["market"] == 2, "失败的 step_2 应被重跑"
    assert "[断点复用]" in res2["steps"][0]["summary"]
    assert session_store.get_run(run_id)["status"] == "completed"


def test_usage_meter_offline_zero_and_priced_llm(monkeypatch):
    usage_meter.reset()
    monkeypatch.setenv("LLM_COST_MODE", "token")
    monkeypatch.setenv("LLM_PRICE_IN_PER_M", "2.0")
    monkeypatch.setenv("LLM_PRICE_OUT_PER_M", "8.0")

    # 1. 离线规则模式：未调用模型，Token=0 且记入 offline_rule_requests
    usage_meter.begin("test_rule")
    rule_summary = usage_meter.end(tier="rule_fallback")
    assert rule_summary["calls"] == 0
    assert rule_summary["total_tokens"] == 0
    snap1 = usage_meter.snapshot()
    assert snap1["total"]["offline_rule_requests"] == 1
    assert snap1["total"]["cost_cny"] == 0.0

    # 2. 模拟真实 API 返回 usage，按单价准确折算
    usage_meter.begin("test_llm")
    obs = usage_meter.observe(
        prompt="hello",
        completion="world",
        usage={"prompt_tokens": 1000, "completion_tokens": 500},
        model="deepseek-chat",
        latency_ms=320.0,
    )
    usage_meter.end(tier="llm")
    assert obs["prompt_tokens"] == 1000
    assert obs["completion_tokens"] == 500
    assert obs["estimated"] is False
    # 1000/1e6 * 2.0 + 500/1e6 * 8.0 = 0.002 + 0.004 = 0.006
    assert abs(obs["cost_cny"] - 0.006) < 1e-6


def test_chem_normalize_and_cost_api(monkeypatch):
    norm, notes = chem_normalize.normalize_for_material("帮我找火碱和木精供应商")
    assert "烧碱" in norm and "甲醇" in norm
    assert len(notes) >= 2
    assert chem_normalize.normalize_spec("99.9％") == "99.9%"

    monkeypatch.setattr(main, "API_TOKEN", "")
    client = TestClient(main.app)
    r_cost = client.get("/api/cost")
    assert r_cost.status_code == 200
    assert "total" in r_cost.json() and "pricing" in r_cost.json()
    r_runs = client.get("/api/agent/runs")
    assert r_runs.status_code == 200
    assert "runs" in r_runs.json()
