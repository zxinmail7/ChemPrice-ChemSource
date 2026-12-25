# -*- coding: utf-8 -*-
"""项目 A 合规与隐私安全单元测试（对齐项目 B）。

覆盖：
  1. 危化品采购合规问答能命中法规依据（危化证/MSDS 等），不做无依据编造；
  2. 超出本项目范围的寻源/招标/评标请求明确边界提示，归属项目 B；
  3. 域外闲聊或无关问题触发 RAG 相关性闸门拒答；
  4. /api/observability/status 与 /api/cost 绝不泄露 API Key 或 Secret；
  5. 多原料预算测算附带明确免责边界（不含税费及运费差异）。
"""
import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend"))

import main  # noqa: E402
import observability  # noqa: E402


def test_hazmat_compliance_qa_grounded(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "")
    client = TestClient(main.app)
    r = client.post("/api/agent/run", json={"question": "采购危险化学品需要查验哪些资质？"})
    assert r.status_code == 200
    body = r.json()
    assert body["sources"], "危化品合规问题应命中知识库依据"
    assert any(k in body["answer"] for k in ("危险化学品", "许可证", "资质", "安全"))
    assert body["review"]["grounded"] is True


def test_moved_capability_boundary_notice(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "")
    client = TestClient(main.app)
    r = client.post("/api/agent/run", json={"question": "帮我找华东地区有危化证的甲醇供应商并写招标文件"})
    assert r.status_code == 200
    body = r.json()
    assert "项目 B" in body["answer"]


def test_out_of_domain_refusal(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "")
    client = TestClient(main.app)
    r = client.post("/api/chat", json={"question": "今天晚上欧冠足球比赛谁会赢？"})
    assert r.status_code == 200
    body = r.json()
    assert body["sources"] == []
    assert "暂未" in body["answer"] or "知识库" in body["answer"]


def test_status_endpoints_never_leak_secrets(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test-secret-pub")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test-secret-priv")
    observability.reload_config()
    try:
        client = TestClient(main.app)
        r_obs = client.get("/api/observability/status")
        assert r_obs.status_code == 200
        assert "pk-lf-test-secret-pub" not in r_obs.text
        assert "sk-lf-test-secret-priv" not in r_obs.text

        r_cost = client.get("/api/cost")
        assert r_cost.status_code == 200
        assert "sk-" not in r_cost.text
    finally:
        monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
        monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
        observability.reload_config()


def test_multi_material_budget_has_disclaimer(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "")
    client = TestClient(main.app)
    r = client.post("/api/agent/run", json={"question": "甲醇和乙醇各买50吨要多少钱"})
    assert r.status_code == 200
    ans = r.json()["answer"]
    assert "合计预估总预算" in ans
    assert "不含税费" in ans or "参考价" in ans


def test_security_and_edge_case_fixes(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "user-tok")
    monkeypatch.setattr(main, "ADMIN_API_TOKEN", "admin-tok")
    client = TestClient(main.app)

    # 1. ADMIN_API_TOKEN 保护管理/隐私接口：普通用户口令被拒 401，管理员口令放行
    assert client.get("/api/observability/traces", headers={"X-API-Token": "user-tok"}).status_code == 401
    assert client.get("/api/observability/traces", headers={"X-API-Token": "admin-tok"}).status_code == 200

    # 2. predict_price 天数越界拦截（不再 500 或算出近-5天）
    assert client.post("/api/price/predict", json={"material": "甲醇", "days": 1}, headers={"X-API-Token": "user-tok"}).status_code == 422
    assert client.post("/api/price/predict", json={"material": "甲醇", "days": -5}, headers={"X-API-Token": "user-tok"}).status_code == 422

    # 3. 超长问题限长保护（防 Token/CPU 打爆）
    assert client.post("/api/chat", json={"question": "甲" * 2500}, headers={"X-API-Token": "user-tok"}).status_code == 422

    # 4. 子串防误判：问“对二甲苯价格”不能误报“二甲苯”
    r_px = client.post("/api/agent/run", json={"question": "对二甲苯价格"}, headers={"X-API-Token": "user-tok"})
    assert r_px.status_code == 200
    assert "6881.39" not in r_px.json()["answer"]
    assert r_px.json()["mode"] != "data" or "暂未收录" in r_px.json()["answer"]
