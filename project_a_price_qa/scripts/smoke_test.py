# -*- coding: utf-8 -*-
"""离线冒烟测试：不依赖 FastAPI/httpx/jieba，校验语法、数据与 RAG 闸门。

全量验收（目标环境）另需：
    python scripts/eval.py
    python scripts/check_contract.py
    python -m pytest tests
"""
import csv
import os
import py_compile
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read_rows(rel):
    path = os.path.join(ROOT, rel)
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def compile_all():
    fails = []
    for sub in ("backend", "scripts", "tests"):
        base = os.path.join(ROOT, sub)
        for fn in os.listdir(base):
            if fn.endswith(".py"):
                try:
                    py_compile.compile(os.path.join(base, fn), doraise=True)
                except Exception as exc:
                    fails.append(f"{sub}/{fn}: {exc}")
    return fails


def check_data():
    fails = []
    prices = read_rows("data/cleaned/prices.csv")
    policies = read_rows("data/cleaned/policies.csv")
    qa = read_rows("data/cleaned/qa.csv")
    counts = {"prices": len(prices), "policies": len(policies), "qa": len(qa)}
    if counts["prices"] < 3240:
        fails.append(f"prices.csv 数据量不足（需 >= 3240）：实际 {counts['prices']}")
    if counts["policies"] < 30:
        fails.append(f"policies.csv 数据量不足（需 >= 30）：实际 {counts['policies']}")
    if counts["qa"] < 101:
        fails.append(f"qa.csv 数据量不足（需 >= 101）：实际 {counts['qa']}")

    bad_rows = 0
    for idx, row in enumerate(prices, start=2):
        date_val = (row.get("date") or "").strip()
        mat_val = (row.get("material") or "").strip()
        raw_price = (row.get("price") or "").strip()
        try:
            p_val = float(raw_price)
        except ValueError:
            p_val = -1.0
        if not date_val or not mat_val or p_val <= 0:
            bad_rows += 1
            if bad_rows <= 3:
                fails.append(
                    f"prices.csv 第 {idx} 行存在空值或非正价格：date={date_val!r}, material={mat_val!r}, price={raw_price!r}"
                )
    if bad_rows > 3:
        fails.append(f"prices.csv 共有 {bad_rows} 行存在空值或非正价格")
    return fails


def check_rag_guard():
    sys.path.insert(0, os.path.join(ROOT, "tests"))
    import test_rag_guard as t
    t.test_low_overlap_rejected()
    t.test_relevant_hit_kept()
    t.test_min_score_filters()
    return []


def main():
    fails = compile_all()
    try:
        fails += check_data()
    except Exception as exc:
        fails.append(f"数据校验异常：{exc}")
    try:
        fails += check_rag_guard()
    except Exception as exc:
        fails.append(f"RAG 闸门校验异常：{exc}")

    print("=== 项目 A 离线冒烟测试 ===")
    if fails:
        print("FAIL")
        for f in fails:
            print(" -", f)
        return 1
    print("PASS：语法 / 数据量 / RAG 闸门 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
