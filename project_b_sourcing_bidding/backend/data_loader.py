# -*- coding: utf-8 -*-
"""数据加载模块：读取 data/cleaned 下项目 B 用到的 2 类数据到内存（tenders / suppliers）"""
import os
import pandas as pd

BASE = os.path.dirname(os.path.abspath(__file__))
CLEAN = os.path.join(BASE, "..", "data", "cleaned")

_cache = {}


def load_all():
    """加载项目 B 的数据，返回 dict，键：tenders/suppliers"""
    if _cache:
        return _cache
    _cache["tenders"] = pd.read_csv(os.path.join(CLEAN, "tenders.csv"))
    _cache["suppliers"] = pd.read_csv(
        os.path.join(CLEAN, "suppliers.csv"),
        dtype={"credit_code": str, "contact": str},
    )
    # 数值列统一转换
    for col in ["price", "budget", "win_amount", "quantity"]:
        for k, df in _cache.items():
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
    return _cache
