# -*- coding: utf-8 -*-
"""工具契约漂移检查（本文件为新增）

## 它回答一个问题

「工具层声明的契约，和接口层实际返回的东西，还是同一件东西吗？」

只写文档不足以守住这件事：改 agents.py 少返回一个字段，文档不会红，前端也不会红。
本脚本做四组断言，任一组失败即非零退出，可直接挂到发版前：

  A. 契约自检      —— 每个工具声明的 output_keys 必须与处理器实际输出**精确相等**
  B. 层级同构      —— 工具输出字段集合必须与对应 HTTP 端点响应**精确相等**
  C. 错误码语义    —— 非法入参 / 不存在对象 / 未注册工具，必须落到声明的错误码与状态码
  D. 已知偏离登记  —— 接口层保留的双形态返回（price 的 error 分支）显式断言，
                      避免它悄悄扩散到别的工具

用法：
    python scripts/check_contract.py                       # 打 http://127.0.0.1:8000
    python scripts/check_contract.py --base http://127.0.0.1:8010
    python scripts/check_contract.py --write               # 同时导出 data/tool_contract.json
    python scripts/check_contract.py --offline             # 不启服务，只跑 A 组
"""
import argparse
import json
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
sys.path.insert(0, os.path.join(ROOT, "backend"))

import httpx            # noqa: E402
import tools            # noqa: E402

# 每个工具的合法样例入参 + 对应 HTTP 端点（用于 B 组同构比对）
SAMPLES = {
    "ask_question": {"payload": {"question": "危险化学品经营需要什么资质"},
                     "http": ("POST", "/api/chat")},
    "predict_price": {"payload": {"material": "甲醇", "days": 30},
                      "http": ("POST", "/api/price/predict")},
    "get_material_profile": {"payload": {"material": "甲醇"},
                             "http": ("GET", "/api/materials/甲醇")},
    "query_price": {"payload": {"material": "甲醇", "days": 30},
                    "http": None},
}

# C 组：非法入参必须命中的错误码
INVALID_CASES = [
    ("ask_question", {"question": ""}, "INVALID_INPUT", 400),
    ("predict_price", {"material": "甲醇", "days": 1}, "INVALID_INPUT", 400),
    ("predict_price", {"material": "稀土", "days": 30}, "NOT_FOUND", 404),
    ("get_material_profile", {"material": "稀土"}, "NOT_FOUND", 404),
    ("query_price", {"material": "稀土", "days": 30}, "NOT_FOUND", 404),
    ("query_price", {"material": "甲醇", "days": 30, "spec": "80%"}, "NOT_FOUND", 404),
    ("__not_a_tool__", {}, "INVALID_INPUT", 400),
]

# 合法但容易被误伤为边界的入参：必须仍然成功（契约收紧不能顺手打死真实用法）
# 项目 A 的两个工具没有这类边界用例（原用例都针对 evaluate_bids，已随项目 B 迁出）
LEGAL_EDGE = []


def ok(msg):
    print(f"  [PASS] {msg}")


def bad(msg, fails):
    print(f"  [FAIL] {msg}")
    for f in fails:
        print(f"         └─ {f}")


def group_a():
    """A. 契约自检：声明输出 == 实际输出"""
    print("\nA. 契约自检（本地直调，不依赖服务）")
    fails = 0
    for name, spec in tools.TOOLS.items():
        sample = SAMPLES.get(name, {}).get("payload", {})
        r = tools.call(name, sample)
        if not r["ok"]:
            bad(f"{name}", [f"合法样例失败：{r['error']['code']} {r['error']['message']}"])
            fails += 1
            continue
        want, got = set(spec["output_keys"]), set(r["data"])
        if want == got:
            ok(f"{name:20} 输出 {len(got)} 字段与声明一致")
        else:
            bad(f"{name}", [f"缺 {sorted(want - got)} / 多 {sorted(got - want)}"])
            fails += 1

    print("\nA2. 合法边界（契约收紧后不得误杀真实用法）")
    for name, payload, want in LEGAL_EDGE:
        label = f"{name:20} {json.dumps(payload, ensure_ascii=False)[:44]}"
        r = tools.call(name, payload)
        if not r["ok"]:
            bad(label, [f"应成功但失败：{r['error']['code']} {r['error']['message']}"])
            fails += 1
        elif set(r["data"]) != want:
            bad(label, [f"输出键集 {sorted(r['data'])} != {sorted(want)}"])
            fails += 1
        else:
            ok(label)
    return fails


def group_b(client):
    """B. 层级同构：工具输出字段 == HTTP 端点响应字段"""
    print("\nB. 层级同构（工具层 vs 接口层，字段集合必须精确相等）")
    fails = 0
    for name, sample in SAMPLES.items():
        if not sample.get("http"):
            continue
        method, path = sample["http"]
        r = tools.call(name, sample["payload"])
        if not r["ok"]:
            bad(f"{name}", [f"工具调用失败：{r['error']['code']}"])
            fails += 1
            continue
        resp = client.get(path) if method == "GET" else client.post(path, json=sample["payload"])
        if resp.status_code != 200:
            bad(f"{name}", [f"端点 {path} 返回 {resp.status_code}"])
            fails += 1
            continue
        http_keys = set(resp.json())
        tool_keys = set(r["data"])
        if http_keys == tool_keys:
            ok(f"{name:20} 端点 {path:30} 字段同构（{len(http_keys)} 个）")
        else:
            bad(f"{name}", [f"端点缺 {sorted(http_keys - tool_keys) or '无'}，"
                            f"工具缺 {sorted(tool_keys - http_keys) or '无'}"])
            fails += 1
    return fails


def group_c(client):
    """C. 错误码语义：非法入参 / 对象不存在 / 未注册"""
    print("\nC. 错误码语义（HTTP 状态必须与错误码声明一致）")
    fails = 0
    for name, payload, want_code, want_status in INVALID_CASES:
        resp = client.post(f"/api/tools/{name}", json=payload)
        try:
            body = resp.json()
        except Exception:
            bad(f"{name} {payload}", ["响应不是 JSON"])
            fails += 1
            continue
        code = (body.get("error") or {}).get("code")
        problems = []
        if code != want_code:
            problems.append(f"错误码 {code!r} != {want_code!r}")
        if resp.status_code != want_status:
            problems.append(f"HTTP {resp.status_code} != {want_status}")
        if set(body) != {"ok", "tool", "data", "error"}:
            problems.append(f"返回体键集异常：{sorted(body)}")
        if problems:
            bad(f"{name} {json.dumps(payload, ensure_ascii=False)[:40]}", problems)
            fails += 1
        else:
            ok(f"{name:20} → {code:14} HTTP {want_status}")
    return fails


def group_d(client):
    """D. 已知偏离登记：接口层的双形态返回（受「不改既有结构」约束，保留在原位）"""
    print("\nD. 已知偏离登记（接口层保留，工具层已归一）")
    fails = 0
    resp = client.post("/api/price/predict", json={"material": "稀土", "days": 30})
    keys = set(resp.json())
    if keys == {"material", "error"}:
        ok("/api/price/predict 未知原料仍返回 {material,error}（双形态，已登记）")
    else:
        bad("/api/price/predict 双形态", [f"实际键集 {sorted(keys)}，与登记不符"])
        fails += 1

    tool_r = tools.call("predict_price", {"material": "稀土", "days": 30})
    if not tool_r["ok"] and tool_r["error"]["code"] == "NOT_FOUND":
        ok("tools.predict_price 已归一为 NOT_FOUND（调用方无需判断 error 键）")
    else:
        bad("tools.predict_price 归一", [f"实际 {tool_r}"])
        fails += 1
    return fails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8010")
    ap.add_argument("--write", action="store_true", help="导出 data/tool_contract.json")
    ap.add_argument("--offline", action="store_true", help="只跑 A 组，不连服务")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    print(f"=== 工具契约检查 · 工具数 {len(tools.TOOLS)} ===")
    fails = group_a()

    if args.offline:
        print("\n（--offline：跳过 B/C/D 组）")
    else:
        client = httpx.Client(base_url=args.base, timeout=60)
        try:
            client.get("/api/tools")
        except Exception as e:
            print(f"\n[无法连接 {args.base}] {type(e).__name__}: {e}")
            print("  先启动服务，或改用 --offline 只跑 A 组")
            return 2
        fails += group_b(client)
        fails += group_c(client)
        fails += group_d(client)

    if args.write:
        out = os.path.join(ROOT, "data", "tool_contract.json")
        with open(out, "w", encoding="utf-8", newline="\n") as f:
            json.dump(tools.describe(), f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(f"\n契约清单已导出 → {out}")

    print(f"\n结果：{'全部通过' if fails == 0 else str(fails) + ' 项失败'}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
