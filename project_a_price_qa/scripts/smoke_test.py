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
    expected = {"prices": 3240, "policies": 30, "qa": 101}
    if counts != expected:
        fails.append(f"cleaned 数据量不符：{counts}")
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
