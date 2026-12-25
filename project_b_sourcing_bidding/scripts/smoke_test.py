# -*- coding: utf-8 -*-
"""离线冒烟测试：不依赖 FastAPI/httpx，校验语法与数据。

全量验收（目标环境）另需：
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
    tenders = read_rows("data/cleaned/tenders.csv")
    suppliers = read_rows("data/cleaned/suppliers.csv")
    counts = {"tenders": len(tenders), "suppliers": len(suppliers)}
    expected = {"tenders": 1488, "suppliers": 500}
    if counts != expected:
        fails.append(f"cleaned 数据量不符：{counts}")
    if any(r.get("unit") != "吨" for r in tenders):
        fails.append("tenders.unit 存在非「吨」值")
    return fails


def main():
    fails = compile_all()
    try:
        fails += check_data()
    except Exception as exc:
        fails.append(f"数据校验异常：{exc}")

    print("=== 项目 B 离线冒烟测试 ===")
    if fails:
        print("FAIL")
        for f in fails:
            print(" -", f)
        return 1
    print("PASS：语法 / 数据量 / tenders.unit 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
