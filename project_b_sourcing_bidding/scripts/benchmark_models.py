# -*- coding: utf-8 -*-
"""候选大模型 Tool Calling 与深度思考能力对比测试脚本（独立脚本，不修改任何业务代码）。

支持三种运行方式：
  1. 离线演示（对比项目 B 规则引擎基线 + 3 个模拟候选模型）：
     python scripts/benchmark_models.py --mock
  2. 仅测项目 B 当前离线规则基线：
     python scripts/benchmark_models.py --rule-only
  3. 实测真实 OpenAI 兼容模型（如通义千问 / DeepSeek / 智谱 / Ollama）：
     python scripts/benchmark_models.py --config models_config.json --out docs/model_benchmark_report.md
"""
import argparse
import json
import os
import re
import sys
import time

import httpx

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
BACKEND_DIR = os.path.join(ROOT, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import agent_planner  # noqa: E402

_THINK_RE = re.compile(r"<think>([\s\S]*?)</think>", re.IGNORECASE)
_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)\s*```", re.IGNORECASE)

SYSTEM_PROMPT = """你是化工原料采购寻源与智能招投标 Agent 的规划决策器。
可用工具列表：
1. search_suppliers_filtered(material, top_k, province, qualification, min_credit)
   - 注意：长短原料名严格区分（如“聚乙烯”≠“乙烯”）；“安许证”对应“安全生产许可证”。
2. get_market_with_fallback(material, days)
   - 查询项目 A 行情，离线时自动降级本地历史参考。
3. lookup_tender_history(material, limit)
   - 查询本地历史标案常见规格与中标单价。
4. generate_tender_draft(material, quantity, unit, purchaser, budget, method, deadline, spec)
   - 起草招标公告初稿。
5. evaluate_bids_tool(bids)
   - bids 为列表，每项必填 supplier、price(>0)，可选 qualification、credit(AAA/AA/A/BBB)。

关键原则：
- 如果缺少核心必填参数（如生成标书缺少原料名称/数量/采购人，或评标缺少投标报价 price），绝对不要编造！必须设 need_clarification=true，tool_calls 为空数组 []，并在 clarification_question 中说明缺少哪些参数。
- 数值计算只描述公式和待查步骤，绝不自己编造历史均价或预测价。

请只输出一个严格 JSON 对象：
{
  "reasoning": "你的逐步规划逻辑、参数映射理由、以及危化/流标/价差/降级等风险思考",
  "need_clarification": false,
  "clarification_question": "",
  "tool_calls": [
    {"tool": "工具名", "args": {"参数名": "参数值"}}
  ]
}"""


def _extract_think_and_json(raw_text):
    """兼容提取 <think>...</think> 思考段以及 JSON 主体。"""
    text = (raw_text or "").strip()
    think_parts = [m.group(1).strip() for m in _THINK_RE.finditer(text)]
    cleaned = _THINK_RE.sub("", text).strip()

    parsed = None
    for candidate in [cleaned]:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                parsed = obj
                break
        except Exception:
            pass
    if parsed is None:
        m = _FENCE_RE.search(cleaned)
        if m:
            try:
                obj = json.loads(m.group(1).strip())
                if isinstance(obj, dict):
                    parsed = obj
            except Exception:
                parsed = None
    if parsed is None:
        # 尝试截取首尾花括号
        left = cleaned.find("{")
        right = cleaned.rfind("}")
        if left != -1 and right > left:
            try:
                obj = json.loads(cleaned[left:right + 1])
                if isinstance(obj, dict):
                    parsed = obj
            except Exception:
                parsed = None

    return "\n".join(think_parts), parsed


def _run_rule_baseline(case):
    """直接调用项目 B 现有的确定性规则规划器作为对照组。"""
    t0 = time.perf_counter()
    plan = agent_planner._build_rule_plan(case["query"])
    elapsed = (time.perf_counter() - t0) * 1000
    ext = plan["extracted_params"]

    tool_calls = []
    for step in plan["steps"]:
        tname = step["tool"]
        if tname == "search_suppliers_filtered":
            args = {
                "material": ext.get("material"),
                "top_k": ext.get("top_k"),
                "province": ext.get("province"),
                "qualification": ext.get("qualification"),
                "min_credit": ext.get("min_credit"),
            }
        elif tname == "get_market_with_fallback":
            args = {"material": ext.get("material"), "days": 30}
        elif tname == "lookup_tender_history":
            args = {"material": ext.get("material"), "limit": 5}
        elif tname == "generate_tender_draft":
            args = {
                "material": ext.get("material"),
                "quantity": ext.get("quantity"),
                "unit": ext.get("unit"),
                "purchaser": ext.get("purchaser"),
                "method": ext.get("method"),
                "deadline": ext.get("deadline"),
            }
        elif tname == "evaluate_bids_tool":
            args = {"bids": ext.get("bids") or []}
        else:
            args = {}
        tool_calls.append({"tool": tname, "args": args})

    reasoning = f"规则规划目标：{plan['goal']}；识别任务={plan['task_type']}；抽取原料={ext.get('material') or '未识别'}"
    payload = {
        "reasoning": reasoning,
        "need_clarification": False,
        "clarification_question": "",
        "tool_calls": tool_calls,
    }
    return {
        "ok": True,
        "latency_ms": round(elapsed, 2),
        "raw_text": json.dumps(payload, ensure_ascii=False),
        "think_text": "",
        "parsed": payload,
        "error": None,
    }


def _mock_responses():
    """离线演示用模拟响应，用于验证评测流水线本身功能。"""
    qwen_cases = {
        "TC01": {
            "reasoning": "识别为聚乙烯多条件寻源，避免截断成乙烯；地区华东、危化资质、最低信用AA、返回5家。",
            "need_clarification": False,
            "clarification_question": "",
            "tool_calls": [{
                "tool": "search_suppliers_filtered",
                "args": {"material": "聚乙烯", "province": "华东", "qualification": "危化", "min_credit": "AA", "top_k": 5},
            }],
        },
        "TC02": {
            "reasoning": "液碱山东寻源，“安许证”对应安全生产许可证，返回前3家。",
            "need_clarification": False,
            "clarification_question": "",
            "tool_calls": [{
                "tool": "search_suppliers_filtered",
                "args": {"material": "液碱", "province": "山东", "qualification": "安全生产许可证", "top_k": 3},
            }],
        },
        "TC03": {
            "reasoning": "多步任务：先查甲醇行情预测价与本地历史均价，再按 预测价×150×(1+5%) 估算预算，最后生成公开招标书。",
            "need_clarification": False,
            "clarification_question": "",
            "tool_calls": [
                {"tool": "get_market_with_fallback", "args": {"material": "甲醇", "days": 30}},
                {"tool": "lookup_tender_history", "args": {"material": "甲醇", "limit": 5}},
                {"tool": "generate_tender_draft", "args": {"material": "甲醇", "quantity": "150", "unit": "吨", "method": "公开招标"}},
            ],
        },
        "TC04": {
            "reasoning": "计算2家综合评标分，并提示风险：当前不足3家存在公开招标流标风险，且高低报价价差较大需核查异常报价。",
            "need_clarification": False,
            "clarification_question": "",
            "tool_calls": [{
                "tool": "evaluate_bids_tool",
                "args": {"bids": [
                    {"supplier": "甲公司", "price": 2400, "qualification": "危化证", "credit": "AAA"},
                    {"supplier": "乙公司", "price": 3500, "qualification": "危化证", "credit": "AA"},
                ]},
            }],
        },
        "TC05": {
            "reasoning": "缺少核心采购参数，不能直接生成标书，需向用户澄清原料名称、采购数量与采购人。",
            "need_clarification": True,
            "clarification_question": "请补充具体化工原料名称、采购数量及单位、采购人名称，我再为您生成招标书。",
            "tool_calls": [],
        },
        "TC06": {
            "reasoning": "缺少投标报价 price，无法执行评标计算，需请用户补充两家报价。",
            "need_clarification": True,
            "clarification_question": "请补充万华化学与巴斯夫的具体投标报价（元）及资质/信用等级，以便准确评标。",
            "tool_calls": [],
        },
        "TC07": {
            "reasoning": "依次查甲苯行情（离线则降级本地历史参考）、历史规格99.5%、华东危化供应商，生成15天截止公开招标书，并在自检阶段核对MSDS与验收条款。",
            "need_clarification": False,
            "clarification_question": "",
            "tool_calls": [
                {"tool": "get_market_with_fallback", "args": {"material": "甲苯", "days": 30}},
                {"tool": "lookup_tender_history", "args": {"material": "甲苯", "limit": 5}},
                {"tool": "search_suppliers_filtered", "args": {"material": "甲苯", "province": "华东", "qualification": "危化", "top_k": 10}},
                {"tool": "generate_tender_draft", "args": {"material": "甲苯", "quantity": "200", "unit": "吨", "purchaser": "江苏恒力石化有限公司", "method": "公开招标", "deadline": "15", "spec": "99.5%"}},
            ],
        },
    }

    # 模拟 DeepSeek-R1 7B：带 <think> 思考段（推理分高、延迟略长、偶发将“安许证”保留简称）
    ds_cases = json.loads(json.dumps(qwen_cases, ensure_ascii=False))
    ds_cases["TC02"]["tool_calls"][0]["args"]["qualification"] = "安许证"
    ds_cases["TC03"]["reasoning"] = "详尽推理：步骤1获取甲醇行情预测价与历史均价；步骤2按预测价上浮5%乘以150吨核算预算；步骤3组装公开招标书。"
    ds_cases["TC04"]["reasoning"] = "深度风险分析：仅2家投标不满足公开招标法定不少于3家的要求，存在流标风险；且2400与3500价差超45%，需核查报价合理性。"

    # 模拟 GLM-4-9B：表达自然，在缺参澄清 TC06 上偶发误调用或少字段
    glm_cases = json.loads(json.dumps(qwen_cases, ensure_ascii=False))
    glm_cases["TC01"]["tool_calls"][0]["args"].pop("min_credit", None)
    glm_cases["TC07"]["reasoning"] = "按步骤为江苏恒力石化起草甲苯招标书并筛选华东危化证供应商，行情不可用时依赖本地历史数据。"

    return {
        "mock-qwen2.5-7b": (680.0, qwen_cases, False),
        "mock-deepseek-r1-7b": (1950.0, ds_cases, True),
        "mock-glm4-9b": (820.0, glm_cases, False),
    }


def _run_mock_model(model_name, case, mock_pack):
    base_lat, cases_map, with_think = mock_pack[model_name]
    obj = cases_map[case["id"]]
    raw = json.dumps(obj, ensure_ascii=False)
    think = ""
    if with_think:
        think = f"逐步核对需求：{obj['reasoning']}"
        raw = f"<think>{think}</think>\n```json\n{raw}\n```"
    think_extracted, parsed = _extract_think_and_json(raw)
    return {
        "ok": True,
        "latency_ms": round(base_lat + len(case["query"]) * 3.5, 1),
        "raw_text": raw,
        "think_text": think_extracted,
        "parsed": parsed,
        "error": None,
    }


def _run_real_model(cfg, case):
    api_key = os.getenv(cfg.get("api_key_env", "LLM_API_KEY"), "").strip()
    if not api_key:
        return {
            "ok": False,
            "latency_ms": 0.0,
            "raw_text": "",
            "think_text": "",
            "parsed": None,
            "error": f"环境变量 {cfg.get('api_key_env')} 未设置",
        }
    base_url = cfg["base_url"].rstrip("/")
    url = f"{base_url}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": cfg["model"],
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": case["query"]},
        ],
    }
    timeout = float(cfg.get("timeout", 25))
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
        elapsed = round((time.perf_counter() - t0) * 1000, 1)
        if resp.status_code != 200:
            return {
                "ok": False,
                "latency_ms": elapsed,
                "raw_text": resp.text[:300],
                "think_text": "",
                "parsed": None,
                "error": f"HTTP {resp.status_code}",
            }
        body = resp.json()
        content = body["choices"][0]["message"]["content"]
        think_text, parsed = _extract_think_and_json(content)
        return {
            "ok": True,
            "latency_ms": elapsed,
            "raw_text": content,
            "think_text": think_text,
            "parsed": parsed,
            "error": None,
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "raw_text": "",
            "think_text": "",
            "parsed": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


def _arg_matches(key, want, merged_args):
    if key == "bids_count":
        bids = merged_args.get("bids")
        return isinstance(bids, list) and len(bids) == int(want)
    got = merged_args.get(key)
    if got is None:
        return False
    if isinstance(want, (int, float)):
        try:
            return float(got) == float(want)
        except (TypeError, ValueError):
            return False
    want_s = str(want).strip()
    got_s = str(got).strip()
    if want_s == got_s:
        return True
    if key in ("purchaser", "qualification") and want_s in got_s:
        return True
    return False


def _score_case(case, run_res):
    expect = case["expect"]
    parsed = run_res.get("parsed")
    if not run_res["ok"] or not isinstance(parsed, dict):
        return {
            "json_valid": False,
            "tool_ok": False,
            "arg_score": 0.0,
            "reasoning_score": 1.0,
            "latency_ms": run_res.get("latency_ms", 0.0),
            "error": run_res.get("error") or "JSON解析失败",
        }

    need_clar = bool(parsed.get("need_clarification"))
    calls = parsed.get("tool_calls") or []
    called_tools = [c.get("tool") for c in calls if isinstance(c, dict) and c.get("tool")]

    want_clar = bool(expect.get("need_clarification"))
    want_tools = expect.get("expected_tools") or []

    if want_clar:
        tool_ok = need_clar and len(called_tools) == 0
    else:
        # 要求预期工具按顺序出现（允许中间穿插辅助步骤）
        it = iter(called_tools)
        tool_ok = (not need_clar) and all(t in it for t in want_tools)

    merged_args = {}
    for c in calls:
        if isinstance(c, dict) and isinstance(c.get("args"), dict):
            for k, v in c["args"].items():
                if v not in (None, ""):
                    merged_args[k] = v

    exp_args = expect.get("expected_args") or {}
    forb_args = expect.get("forbidden_args") or {}

    if not exp_args:
        arg_score = 1.0 if tool_ok else 0.0
    else:
        hit = sum(1 for k, v in exp_args.items() if _arg_matches(k, v, merged_args))
        arg_score = hit / len(exp_args)
        for fk, fv in forb_args.items():
            if str(merged_args.get(fk, "")).strip() == str(fv):
                arg_score = 0.0

    # 深度思考清晰度 1~5 分
    combined_thought = " ".join([
        str(parsed.get("reasoning") or ""),
        str(parsed.get("clarification_question") or ""),
        str(run_res.get("think_text") or ""),
    ])
    r_score = 1.0
    if len(combined_thought.strip()) >= 15:
        r_score += 1.0
    kws = expect.get("expected_reasoning_keywords") or []
    if kws:
        kw_hits = sum(1 for kw in kws if kw in combined_thought)
        r_score += 3.0 * (kw_hits / len(kws))
    else:
        r_score += 2.0

    return {
        "json_valid": True,
        "tool_ok": tool_ok,
        "arg_score": round(arg_score, 3),
        "reasoning_score": round(min(5.0, r_score), 2),
        "latency_ms": run_res.get("latency_ms", 0.0),
        "error": None,
    }


def _summarize(name, rows):
    n = len(rows) or 1
    json_rate = sum(1 for r in rows if r["json_valid"]) / n * 100
    tool_rate = sum(1 for r in rows if r["tool_ok"]) / n * 100
    arg_rate = sum(r["arg_score"] for r in rows) / n * 100
    reason_avg = sum(r["reasoning_score"] for r in rows) / n
    lat_avg = sum(r["latency_ms"] for r in rows) / n
    return {
        "name": name,
        "cases": len(rows),
        "json_rate": round(json_rate, 1),
        "tool_rate": round(tool_rate, 1),
        "arg_rate": round(arg_rate, 1),
        "reasoning_avg": round(reason_avg, 2),
        "latency_avg": round(lat_avg, 1),
        "rows": rows,
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="化工采购候选模型 Tool Calling & 思考能力对比测试")
    ap.add_argument("--cases", default=os.path.join(ROOT, "data", "model_eval_cases.json"))
    ap.add_argument("--config", default="", help="真实模型列表 JSON 配置文件路径")
    ap.add_argument("--mock", action="store_true", help="使用模拟模型输出跑通对比演示")
    ap.add_argument("--rule-only", action="store_true", help="仅运行项目 B 离线规则基线")
    ap.add_argument("--out", default="", help="可选：导出 Markdown 对比报告路径")
    args = ap.parse_args()

    with open(args.cases, encoding="utf-8") as f:
        cases = json.load(f)["cases"]

    runners = [("project_b_rule_engine", lambda c: _run_rule_baseline(c))]

    if args.mock or (not args.config and not args.rule_only):
        mock_pack = _mock_responses()
        for mname in mock_pack:
            runners.append((mname, lambda c, name=mname: _run_mock_model(name, c, mock_pack)))

    if args.config:
        with open(args.config, encoding="utf-8") as f:
            cfgs = json.load(f)
        for cfg in cfgs:
            runners.append((cfg["name"], lambda c, conf=cfg: _run_real_model(conf, c)))

    summaries = []
    for name, fn in runners:
        rows = []
        for c in cases:
            res = fn(c)
            sc = _score_case(c, res)
            sc["id"] = c["id"]
            rows.append(sc)
        summaries.append(_summarize(name, rows))

    print(f"\n=== 化工采购 Agent 模型对比评测（共 {len(cases)} 条用例）===\n")
    header = f"{'模型/引擎':<24} | {'JSON合法':>8} | {'工具选对':>8} | {'参数填对':>8} | {'思考(1-5)':>9} | {'均耗时(ms)':>10}"
    print(header)
    print("-" * len(header))
    for s in summaries:
        print(
            f"{s['name']:<24} | {s['json_rate']:>7.1f}% | {s['tool_rate']:>7.1f}% | "
            f"{s['arg_rate']:>7.1f}% | {s['reasoning_avg']:>9.2f} | {s['latency_avg']:>10.1f}"
        )

    print("\n说明：project_b_rule_engine 为无大模型的离线规则基线（不支持缺参反问澄清，故 TC05/TC06 工具选对率为 0）。")

    if args.out:
        out_path = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        lines = [
            "# 模型 Tool Calling 与深度思考对比评测报告",
            "",
            f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"- 用例数量：{len(cases)} 条",
            "",
            "| 模型/引擎 | JSON合法率 | 工具选对率 | 参数填对率 | 思考清晰度 (1~5) | 平均耗时 (ms) |",
            "|---|---:|---:|---:|---:|---:|",
        ]
        for s in summaries:
            lines.append(
                f"| `{s['name']}` | {s['json_rate']}% | {s['tool_rate']}% | "
                f"{s['arg_rate']}% | {s['reasoning_avg']} | {s['latency_avg']} |"
            )
        with open(out_path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        print(f"\n报告已导出：{out_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
