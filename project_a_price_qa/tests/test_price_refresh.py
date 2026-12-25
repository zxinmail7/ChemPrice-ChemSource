# -*- coding: utf-8 -*-
"""项目 A 动态行情增量更新与热刷新单测（全程使用临时文件，不改真实数据）。"""
import os
import sys

import pandas as pd
import pytest
from fastapi.testclient import TestClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import agents         # noqa: E402
import data_loader    # noqa: E402
import main           # noqa: E402
import update_prices  # noqa: E402


def _write_csv(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8")


def test_merge_price_csv_dedup_calc_and_backup(tmp_path):
    base = tmp_path / "prices.csv"
    inc = tmp_path / "incoming.csv"
    _write_csv(
        base,
        [
            {
                "date": "2026-12-09",
                "material": "甲醇",
                "spec": "99.9%",
                "region": "华东市场",
                "unit": "元/吨",
                "price": 2500.0,
                "change_pct": 0.0,
                "source": "测试源",
            },
            {
                "date": "2026-12-10",
                "material": "甲醇",
                "spec": "99.9%",
                "region": "华东市场",
                "unit": "元/吨",
                "price": 2520.0,
                "change_pct": 0.8,
                "source": "测试源",
            },
        ],
    )
    # 1 条覆盖 12-10 报价 + 1 条新增 12-11（省略可选列和 change_pct）
    _write_csv(
        inc,
        [
            {"date": "2026-12-10", "material": "甲醇", "price": 2550.0},
            {"date": "2026-12-11", "material": "甲醇", "price": 2601.0},
        ],
    )

    summary = update_prices.merge_price_csv(str(base), str(inc))
    assert summary["added_or_updated"] == 2
    assert summary["total_rows"] == 3
    assert summary["latest_date"] == "2026-12-11"
    assert summary["backup_path"] and os.path.exists(summary["backup_path"])

    merged = pd.read_csv(base)
    assert list(merged.columns) == update_prices.PRICE_COLS
    d10 = merged[merged["date"] == "2026-12-10"].iloc[0]
    d11 = merged[merged["date"] == "2026-12-11"].iloc[0]
    assert d10["price"] == 2550.0
    assert d10["change_pct"] == 2.0
    assert d11["price"] == 2601.0
    assert d11["change_pct"] == 2.0
    assert d11["spec"] == "99.9%"
    assert d11["region"] == "华东市场"


def test_merge_price_csv_rejects_bad_rows(tmp_path):
    base = tmp_path / "prices.csv"
    inc_bad_date = tmp_path / "bad_date.csv"
    inc_bad_price = tmp_path / "bad_price.csv"
    _write_csv(
        base,
        [{
            "date": "2026-12-10", "material": "甲醇", "spec": "99.9%",
            "region": "华东市场", "unit": "元/吨", "price": 2500.0,
            "change_pct": 0.0, "source": "测试源",
        }],
    )
    orig_text = base.read_text(encoding="utf-8")

    _write_csv(inc_bad_date, [{"date": "2026/13/99", "material": "甲醇", "price": 2510}])
    with pytest.raises(ValueError, match="日期格式"):
        update_prices.merge_price_csv(str(base), str(inc_bad_date))
    assert base.read_text(encoding="utf-8") == orig_text

    _write_csv(inc_bad_price, [{"date": "2026-12-11", "material": "甲醇", "price": -10}])
    with pytest.raises(ValueError, match="大于 0"):
        update_prices.merge_price_csv(str(base), str(inc_bad_price))
    assert base.read_text(encoding="utf-8") == orig_text


def test_admin_reload_prices_hot_refreshes_cache(tmp_path, monkeypatch):
    orig_prices = data_loader._cache["prices"].copy()
    temp_csv = tmp_path / "prices.csv"
    _write_csv(
        temp_csv,
        [{
            "date": "2026-12-20", "material": "测试新原料", "spec": "99%",
            "region": "华东市场", "unit": "元/吨", "price": 1234.5,
            "change_pct": 0.0, "source": "热刷新测试",
        }],
    )
    monkeypatch.setattr(data_loader, "CLEAN", str(tmp_path))
    monkeypatch.setattr(main, "API_TOKEN", "")
    client = TestClient(main.app)
    try:
        r_reload = client.post("/api/admin/prices/reload")
        assert r_reload.status_code == 200
        body = r_reload.json()
        assert body["ok"] is True
        assert body["rows"] == 1
        assert body["latest_date"] == "2026-12-20"

        r_mats = client.get("/api/materials")
        assert r_mats.status_code == 200
        assert "测试新原料" in r_mats.json()["materials"]
    finally:
        with data_loader._lock:
            data_loader._cache["prices"] = orig_prices
        agents._SORTED_MATERIALS = None
