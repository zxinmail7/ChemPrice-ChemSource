# -*- coding: utf-8 -*-
"""跨项目独立拷贝协议漂移检测脚本（根目录工具，不引入任何跨项目 runtime import）。

背景：
  project_a_price_qa 与 project_b_sourcing_bidding 必须完全独立部署，因此各自维护了
  独立拷贝的 trace_log.py 与契约文档。本脚本以静态 AST / 文本解析方式检查两边必须在
  协议层面保持一致的约定是否发生意外漂移：
    1. trace_log.py 必须具备相同的公开函数集合（record / stats / recent）与核心留痕字段；
    2. 两边 tools.py 的错误码枚举（ERROR_SPEC）必须保持完全一致；
    3. 两边 docs/接口契约.md 与根目录 接口文档.md 索引状态必须存在且非空；
    4. 两边项目代码中严禁出现跨项目目录 import（project_a_price_qa <-> project_b_sourcing_bidding）。

用法：
  python scripts/check_shared_drift.py
"""
import ast
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJ_A = os.path.join(ROOT, "project_a_price_qa")
PROJ_B = os.path.join(ROOT, "project_b_sourcing_bidding")


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _top_level_funcs(py_path):
    tree = ast.parse(_read(py_path), filename=py_path)
    return {
        node.name
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")
    }


def _extract_error_codes(tools_py):
    text = _read(tools_py)
    return set(re.findall(r'^ERR_[A-Z_]+\s*=\s*"([A-Z_]+)"', text, re.MULTILINE))


def check_trace_log_parity():
    a_trace = os.path.join(PROJ_A, "backend", "trace_log.py")
    b_trace = os.path.join(PROJ_B, "backend", "trace_log.py")
    fa = _top_level_funcs(a_trace)
    fb = _top_level_funcs(b_trace)
    required = {"record", "stats", "recent"}
    assert required.issubset(fa), f"项目 A trace_log.py 缺少公开函数：{required - fa}"
    assert required.issubset(fb), f"项目 B trace_log.py 缺少公开函数：{required - fb}"
    assert fa == fb, f"A/B trace_log.py 公开函数集合漂移：A={sorted(fa)}, B={sorted(fb)}"

    for label, p in (("A", a_trace), ("B", b_trace)):
        txt = _read(p)
        for key in ('"ts"', '"endpoint"', '"status"', '"duration_ms"', '"pid"'):
            assert key in txt, f"项目 {label} trace_log.py 缺少统一留痕字段 {key}"


def check_tool_error_codes_parity():
    a_codes = _extract_error_codes(os.path.join(PROJ_A, "backend", "tools.py"))
    b_codes = _extract_error_codes(os.path.join(PROJ_B, "backend", "tools.py"))
    assert a_codes and a_codes == b_codes, f"A/B tools.py 错误码枚举不一致：A={sorted(a_codes)}, B={sorted(b_codes)}"


def check_contract_docs_single_source():
    for label, base in (("A", PROJ_A), ("B", PROJ_B)):
        auth_doc = os.path.join(base, "docs", "接口契约.md")
        idx_doc = os.path.join(base, "接口文档.md")
        assert os.path.isfile(auth_doc) and os.path.getsize(auth_doc) > 500, f"项目 {label} 缺少权威 docs/接口契约.md"
        assert os.path.isfile(idx_doc), f"项目 {label} 缺少根目录索引 接口文档.md"
        idx_text = _read(idx_doc)
        assert "docs/接口契约.md" in idx_text, f"项目 {label} 根目录 接口文档.md 未指向单一权威源 docs/接口契约.md"


def check_no_cross_project_imports():
    checks = [
        ("A", os.path.join(PROJ_A, "backend"), "project_b_sourcing_bidding"),
        ("B", os.path.join(PROJ_B, "backend"), "project_a_price_qa"),
    ]
    for label, folder, forbidden in checks:
        for cur, _, files in os.walk(folder):
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                fp = os.path.join(cur, fn)
                tree = ast.parse(_read(fp), filename=fp)
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            assert forbidden not in alias.name, f"项目 {label} 出现跨项目 import：{fp}"
                    elif isinstance(node, ast.ImportFrom):
                        mod = node.module or ""
                        assert forbidden not in mod, f"项目 {label} 出现跨项目 from import：{fp}"


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    tasks = [
        ("1. 双端 trace_log.py 公开接口与核心字段一致", check_trace_log_parity),
        ("2. 双端 tools.py 错误码枚举一致", check_tool_error_codes_parity),
        ("3. 双端接口文档单一权威源（docs/接口契约.md）", check_contract_docs_single_source),
        ("4. 双项目严禁跨目录 import 隔离检查", check_no_cross_project_imports),
    ]
    for name, fn in tasks:
        fn()
        print(f"  [PASS] {name}")
    print(f"\n汇总：{len(tasks)}/{len(tasks)} 项跨项目协议漂移与隔离检查全部通过！")
    return 0


if __name__ == "__main__":
    sys.exit(main())
