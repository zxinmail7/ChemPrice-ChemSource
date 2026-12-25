# -*- coding: utf-8 -*-
"""项目 B 业务合规与隐私脱敏单测：联系方式打码与评标人工复核提示。"""
import os
import re
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import agent_tools  # noqa: E402
import agents       # noqa: E402
import main         # noqa: E402

client = TestClient(main.app)


def test_mask_contact_variants_and_toggle(monkeypatch):
    monkeypatch.setenv("MASK_SUPPLIER_CONTACT", "true")
    assert agents.mask_contact("13336884129") == "133****4129"
    assert agents.mask_contact("13336884129.0") == "133****4129"
    assert agents.mask_contact("021-87654321") == "021-****4321"
    assert agents.mask_contact("sales@chem.com") == "s***@chem.com"
    assert agents.mask_contact(None) == ""
    assert agents.mask_contact("") == ""

    monkeypatch.setenv("MASK_SUPPLIER_CONTACT", "false")
    assert agents.mask_contact("13336884129") == "13336884129"
    assert agents.mask_contact("sales@chem.com") == "sales@chem.com"


def test_supplier_endpoints_and_agent_tools_mask_contacts(monkeypatch):
    monkeypatch.setenv("MASK_SUPPLIER_CONTACT", "true")
    raw_phone_re = re.compile(r"(?<!\d)1\d{10}(?!\d)")

    r_src = client.post("/api/sourcing", json={"material": "甲醇", "top_k": 5})
    assert r_src.status_code == 200
    assert len(r_src.json()["suppliers"]) > 0
    for s in r_src.json()["suppliers"]:
        assert not raw_phone_re.search(str(s["contact"]))
        if s["contact"]:
            assert "****" in str(s["contact"])

    r_sup = client.get("/api/suppliers", params={"limit": 10})
    assert r_sup.status_code == 200
    assert len(r_sup.json()["suppliers"]) > 0
    for s in r_sup.json()["suppliers"]:
        assert not raw_phone_re.search(str(s["contact"]))
        if s["contact"]:
            assert "****" in str(s["contact"])

    plain = agent_tools.search_suppliers_filtered("甲醇", top_k=5)
    assert len(plain["suppliers"]) > 0
    for s in plain["suppliers"]:
        assert not raw_phone_re.search(str(s["contact"]))

    filtered = agent_tools.search_suppliers_filtered("甲醇", top_k=5, qualification="危化")
    assert len(filtered["suppliers"]) > 0
    for s in filtered["suppliers"]:
        assert not raw_phone_re.search(str(s["contact"]))
        if s["contact"]:
            assert "****" in str(s["contact"])


def test_bid_evaluate_includes_human_review_notice():
    r = client.post(
        "/api/bid/evaluate",
        json={
            "bids": [
                {"supplier": "甲公司", "price": 2500, "qualification": "危化证", "credit": "AAA"},
                {"supplier": "乙公司", "price": 2700, "qualification": "危化证", "credit": "AA"},
            ]
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert set(body.keys()) == {"ranking", "advice"}
    assert "人工复核" in body["advice"]


def test_p0_security_and_logic_fixes(monkeypatch):
    monkeypatch.setattr(main, "API_TOKEN", "")
    # 1. 正则注入不再 500，通配符 .* 不再全表拖库
    r_paren = client.post("/api/sourcing", json={"material": "(", "top_k": 5})
    assert r_paren.status_code == 200 and r_paren.json()["suppliers"] == []
    r_star = client.post("/api/sourcing", json={"material": ".*", "top_k": 5})
    assert r_star.status_code == 200 and r_star.json()["suppliers"] == []

    # 2. 参数上限拦截（top_k / limit / query 长度）
    assert client.post("/api/sourcing", json={"material": "甲醇", "top_k": 10000}).status_code == 422
    assert client.get("/api/tenders?limit=10000").status_code == 422
    assert client.get("/api/suppliers?limit=10000").status_code == 422
    assert client.post("/api/agent/run", json={"query": "甲" * 2500}).status_code == 422

    # 3. 资质填“无”不能拿满分 100
    r_bid = client.post("/api/bid/evaluate", json={"bids": [
        {"supplier": "甲公司", "price": 3000, "qualification": "无", "credit": "AAA"},
        {"supplier": "乙公司", "price": 3000, "qualification": "危险化学品经营许可证", "credit": "AAA"},
    ]})
    assert r_bid.status_code == 200
    ranking = {x["supplier"]: x["biz_score"] for x in r_bid.json()["ranking"]}
    assert ranking["乙公司"] > ranking["甲公司"]

    # 4. 未指定原料时，不得静默默认生成“甲醇”标书
    r_nomat = client.post("/api/agent/run", json={"query": "帮我写一份招标文件，采购200吨"})
    assert r_nomat.status_code == 200
    body = r_nomat.json()
    assert not (body["result"].get("document") or "")
    assert any("原料" in w for w in body["warnings"])
