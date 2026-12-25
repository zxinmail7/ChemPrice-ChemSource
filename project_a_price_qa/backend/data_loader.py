# -*- coding: utf-8 -*-
"""数据加载模块：读取 data/cleaned 下项目 A 用到的 3 类数据到内存（prices / policies / qa）"""
import os
import threading
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
CLEAN = os.path.join(BASE, "..", "data", "cleaned")
REQUIRED_PRICE_COLS = ("date", "material", "spec", "region", "unit", "price", "change_pct", "source")

_cache = {}
_lock = threading.Lock()


def _load_prices_df(csv_path):
    """读取并校验 prices.csv，过滤无效日期/原料/非正数价格。"""
    df = pd.read_csv(csv_path)
    missing = [col for col in REQUIRED_PRICE_COLS if col not in df.columns]
    if missing:
        raise ValueError(f"prices.csv 缺少必需列：{', '.join(missing)}")
    df = df.copy()
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    df["change_pct"] = pd.to_numeric(df["change_pct"], errors="coerce")
    df["date"] = df["date"].astype(str).str.strip()
    df["material"] = df["material"].astype(str).str.strip()
    valid = (
        df["date"].ne("")
        & df["date"].str.lower().ne("nan")
        & df["material"].ne("")
        & df["material"].str.lower().ne("nan")
        & df["price"].notna()
        & (df["price"] > 0)
    )
    return df[valid].reset_index(drop=True)


def load_all():
    """加载项目 A 的数据，返回 dict，键：prices/policies/qa"""
    if _cache:
        return _cache
    with _lock:
        if _cache:
            return _cache
        _cache["prices"] = _load_prices_df(os.path.join(CLEAN, "prices.csv"))
        _cache["policies"] = pd.read_csv(os.path.join(CLEAN, "policies.csv"))
        _cache["qa"] = pd.read_csv(os.path.join(CLEAN, "qa.csv"))
        # 数值列统一转换
        for col in ["budget", "win_amount", "quantity"]:
            for k, df in _cache.items():
                if col in df.columns:
                    df[col] = pd.to_numeric(df[col], errors="coerce")
        return _cache


def reload_prices(csv_path=None):
    """线程安全原地热刷新内存中的 prices 数据，无需重启服务。"""
    target = csv_path or os.path.join(CLEAN, "prices.csv")
    df = _load_prices_df(target)
    if not _cache:
        load_all()
    with _lock:
        _cache["prices"] = df
    return {
        "rows": int(len(df)),
        "materials": int(df["material"].nunique()) if not df.empty else 0,
        "latest_date": str(df["date"].astype(str).max()) if not df.empty else "",
    }
