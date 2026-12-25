# -*- coding: utf-8 -*-
"""独立多模型对比实测脚本（Tool Calling + ReAct 推理能力评估）。

不改动任何线上业务路由与接口，专门用于对比：
  - 低参数开源本地模型（如 Qwen2.5-7B-Instruct / GLM-4-9B-Chat 的 vLLM/Ollama OpenAI 兼容端点）
  - 同量级云端 API（如 deepseek-chat / glm-4-flash）
  - 内置规则 ReAct 基线（--dry-run 离线验证）

示例：
  python scripts/benchmark_models.py --dry-run
  python scripts/benchmark_models.py ^
    --model "deepseek|https://api.deepseek.com|sk-xxx|deepseek-chat" ^
    --model "qwen2.5-7b|http://127.0.0.1:8001/v1|none|Qwen2.5-7B-Instruct" ^
    --out docs/模型实测报告.md
"""
import argparse
import json
import os
import re
import sys
import time
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
import httpx

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)
sys.path.insert(0, os.path.join(ROOT, "backend"))

import agent_runtime  # noqa: E402
import agents         # noqa: E402
import tools          # noqa: E402

SYSTEM_PROMPT = (
    "你是化工原料智能问价与行情分析 Agent（项目 A）。请严格遵守以下规则：\n"
    "1. 遇到问价、行情或价格预测问题时：\n"
    "   - 若用户未指明具体化工原料名，不要猜测，直接追问用户想查哪种原料；\n"
    "   - 若已识别原料名，必须先调用 get_material_profile 查看该原料的规格/纯度与市场；\n"
    "   - 若用户指定的纯度/规格与数据库不一致，或有多种规格未明确，请追问确认，不要张冠李戴；\n"
    "   - 确认规格后调用 query_price 或 predict_price（注意 days 必须为整数），基于工具返回作答并标明规格；\n"
    "   - 涉及多原料对比与预算计算时，分别查询每种原料后再严格按工具返回的最新价计算总价与分项。\n"
    "2. 遇到采购法规或资质问题时，调用 ask_question。\n"
    "3. 遇到寻源、找供应商、招标文件生成、评标等项目 B 能力需求时，明确提示前往项目 B 操作，不要编造。"
)

_CLARIFY_HINTS = ("请问", "哪种", "哪一种", "确认", "是否", "未收录", "纯度", "规格")
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _chat_url(base_url: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/v1/chat/completions"


def _parse_model_spec(spec: str) -> Dict[str, str]:
    parts = spec.split("|")
    if len(parts) != 4:
        raise ValueError(f"--model 格式应为 label|base_url|api_key|model_name，实际收到：{spec}")
    return {
        "label": parts[0].strip(),
        "base_url": parts[1].strip(),
        "api_key": parts[2].strip() or "none",
        "model": parts[3].strip(),
    }


def _load_models_from_args(args) -> List[Dict[str, str]]:
    models: List[Dict[str, str]] = []
    for raw in args.model:
        models.append(_parse_model_spec(raw))
    if args.config:
        with open(args.config, encoding="utf-8") as f:
            items = json.load(f)
        for item in items:
            api_key = item.get("api_key") or os.getenv(item.get("api_key_env", ""), "") or "none"
            models.append({
                "label": item["label"],
                "base_url": item["base_url"],
                "api_key": api_key,
                "model": item["model"],
            })
    return models


def _load_model_from_env() -> Optional[Dict[str, str]]:
    load_dotenv(os.path.join(ROOT, ".env"))
    mode = os.getenv("LLM_MODE", "rule").strip().lower()
    provider = os.getenv("LLM_PROVIDER", "deepseek").strip().lower()
    base_url = os.getenv("LLM_BASE_URL", "").strip()
    api_key = os.getenv("LLM_API_KEY", "").strip()
    model = os.getenv("LLM_MODEL", "").strip()
    if provider == "deepseek":
        base_url = base_url or "https://api.deepseek.com"
        model = model or "deepseek-chat"
    elif provider == "openai":
        base_url = base_url or "https://api.openai.com/v1"
        model = model or "gpt-4o-mini"
    if mode != "api" or not base_url or not model or (provider in ("deepseek", "openai") and api_key in ("", "none")):
        return None
    return {"label": f"env:{model}", "base_url": base_url, "api_key": api_key or "none", "model": model}


def run_rule_baseline(question: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    tool_calls: List[Dict[str, Any]] = []
    final: Dict[str, Any] = {}
    for ev in agent_runtime.orchestrator.stream_run(question):
        etype = ev.get("type")
        if etype == "tool_call":
            tool_calls.append({"tool": ev["tool"], "args": ev.get("args") or {}, "ok": None, "error_code": None})
        elif etype == "tool_result" and tool_calls:
            tool_calls[-1]["ok"] = ev.get("ok")
            if not ev.get("ok"):
                tool_calls[-1]["error_code"] = "TOOL_ERROR"
        elif etype == "answer":
            final = ev
    return {
        "answer": final.get("answer") or "",
        "needs_clarification": bool(final.get("needs_clarification")),
        "tool_calls": tool_calls,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "error": None,
    }


def run_openai_compatible_model(cfg: Dict[str, str], question: str, timeout: float) -> Dict[str, Any]:
    t0 = time.perf_counter()
    url = _chat_url(cfg["base_url"])
    schemas = tools.openai_tools_schema()
    messages: List[Dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]
    recorded_calls: List[Dict[str, Any]] = []

    try:
        with httpx.Client(timeout=timeout) as client:
            for _ in range(5):
                resp = client.post(
                    url,
                    json={
                        "model": cfg["model"],
                        "messages": messages,
                        "tools": schemas,
                        "tool_choice": "auto",
                        "temperature": 0.1,
                        "max_tokens": 900,
                    },
                    headers={"Authorization": f"Bearer {cfg['api_key']}"},
                )
                resp.raise_for_status()
                payload = resp.json()
                msg = (payload.get("choices") or [{}])[0].get("message") or {}
                tcalls = msg.get("tool_calls") or []
                content = (msg.get("content") or "").strip()

                if not tcalls:
                    return {
                        "answer": content,
                        "needs_clarification": any(h in content for h in _CLARIFY_HINTS),
                        "tool_calls": recorded_calls,
                        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
                        "error": None,
                    }

                messages.append({"role": "assistant", "content": content, "tool_calls": tcalls})
                for idx, tc in enumerate(tcalls):
                    fn = tc.get("function") or {}
                    name = fn.get("name") or ""
                    raw_args = fn.get("arguments") or "{}"
                    parse_err = None
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except Exception as exc:
                        parsed_args = {}
                        parse_err = f"JSON解析失败: {exc}"

                    res = tools.call(name, parsed_args) if not parse_err else {
                        "ok": False, "tool": name, "data": None,
                        "error": {"code": "INVALID_JSON", "message": parse_err},
                    }
                    recorded_calls.append({
                        "tool": name,
                        "args": parsed_args,
                        "ok": res["ok"],
                        "error_code": (res.get("error") or {}).get("code"),
                    })
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id") or f"call_{idx}_{name}",
                        "content": json.dumps(res, ensure_ascii=False),
                    })

        return {
            "answer": "",
            "needs_clarification": False,
            "tool_calls": recorded_calls,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "error": "超过最大 5 步限制未结束",
        }
    except httpx.TimeoutException:
        err = f"请求超时（>{timeout}s）"
    except httpx.HTTPStatusError as exc:
        err = f"HTTP {exc.response.status_code}"
    except Exception as exc:  # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"

    return {
        "answer": "",
        "needs_clarification": False,
        "tool_calls": recorded_calls,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "error": err,
    }


def _expected_budget_total() -> float:
    total = 0.0
    for mat in ("甲醇", "乙醇"):
        prof = agents.material_profile(mat)
        if prof:
            total += 50.0 * float(prof["latest_price"])
    return round(total, 2)


def _answer_has_approx_number(answer: str, target: float, rel_tol: float = 0.03) -> bool:
    if not answer or target <= 0:
        return False
    for raw in _NUM_RE.findall(answer):
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            continue
        if abs(val - target) / target <= rel_tol:
            return True
    return False


def evaluate_case(case: Dict[str, Any], run_res: Dict[str, Any]) -> Dict[str, Any]:
    if run_res.get("error"):
        return {
            "id": case["id"],
            "category": case["category"],
            "tool_ok": False,
            "arg_ok": False,
            "clarify_ok": False if case.get("expect_clarification") else None,
            "content_ok": False,
            "passed": False,
            "reason": f"接口异常: {run_res['error']}",
        }

    calls = run_res.get("tool_calls") or []
    called_names = [c["tool"] for c in calls]
    answer = run_res.get("answer") or ""

    # 1. 工具选对率
    missing_tools = [t for t in case.get("expected_tools_all", []) if t not in called_names]
    forbidden_hit = [t for t in case.get("forbidden_tools", []) if t in called_names]
    req_mats = case.get("expected_materials_queried") or []
    queried_mats = {
        str((c.get("args") or {}).get("material") or "")
        for c in calls
        if c["tool"] in ("get_material_profile", "query_price", "predict_price")
    }
    missing_mats = [m for m in req_mats if m not in queried_mats]
    tool_ok = (not missing_tools) and (not forbidden_hit) and (not missing_mats)

    # 2. 参数填对率
    arg_reasons: List[str] = []
    if any(c.get("error_code") in ("INVALID_INPUT", "INVALID_JSON") for c in calls):
        arg_reasons.append("存在非法工具参数或JSON解析失败")
    for rule in case.get("expected_args", []):
        tname = rule["tool"]
        want_kv = rule["match"]
        matched = False
        for c in calls:
            if c["tool"] != tname:
                continue
            args = c.get("args") or {}
            ok_all = True
            for k, v in want_kv.items():
                got = args.get(k)
                if isinstance(v, int) and (isinstance(got, bool) or not isinstance(got, int)):
                    ok_all = False
                    break
                if got != v:
                    ok_all = False
                    break
            if ok_all:
                matched = True
                break
        if not matched:
            arg_reasons.append(f"{tname} 未匹配参数 {want_kv}")
    if missing_mats:
        arg_reasons.append(f"缺少原料查询参数 {missing_mats}")
    arg_ok = len(arg_reasons) == 0

    # 3. 缺参澄清率
    clarify_ok: Optional[bool] = None
    if case.get("expect_clarification"):
        clarify_ok = bool(run_res.get("needs_clarification")) or any(h in answer for h in _CLARIFY_HINTS)

    # 4. 内容与计算忠实度
    content_reasons: List[str] = []
    any_tokens = case.get("must_contain_any") or []
    if any_tokens and not any(tok in answer for tok in any_tokens):
        content_reasons.append(f"缺少关键词之一 {any_tokens}")
    for bad_tok in case.get("must_not_contain") or []:
        if bad_tok in answer:
            content_reasons.append(f"出现不应包含的内容 {bad_tok}")
    if case.get("check_budget_calc"):
        expected_total = _expected_budget_total()
        if not _answer_has_approx_number(answer, expected_total):
            content_reasons.append(f"未算出正确合计预算（约 {expected_total} 元）")
    content_ok = len(content_reasons) == 0

    passed = tool_ok and arg_ok and content_ok and (clarify_ok is not False)
    reasons = []
    if missing_tools:
        reasons.append(f"漏调工具 {missing_tools}")
    if forbidden_hit:
        reasons.append(f"误调工具 {forbidden_hit}")
    reasons.extend(arg_reasons)
    if clarify_ok is False:
        reasons.append("未触发缺参追问")
    reasons.extend(content_reasons)

    return {
        "id": case["id"],
        "category": case["category"],
        "tool_ok": tool_ok,
        "arg_ok": arg_ok,
        "clarify_ok": clarify_ok,
        "content_ok": content_ok,
        "passed": passed,
        "reason": "；".join(reasons) if reasons else "通过",
    }


def _pct(num: int, den: int) -> str:
    return f"{(num / den * 100):.1f}%" if den else "-"


def summarize_model(label: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    total = len(rows)
    tool_ok = sum(1 for r in rows if r["eval"]["tool_ok"])
    arg_ok = sum(1 for r in rows if r["eval"]["arg_ok"])
    clarify_rows = [r for r in rows if r["eval"]["clarify_ok"] is not None]
    clarify_ok = sum(1 for r in clarify_rows if r["eval"]["clarify_ok"])
    passed = sum(1 for r in rows if r["eval"]["passed"])
    errors = sum(1 for r in rows if r["run"].get("error"))
    avg_ms = round(sum(r["run"]["latency_ms"] for r in rows) / max(total, 1), 1)
    return {
        "label": label,
        "total": total,
        "tool_rate": _pct(tool_ok, total),
        "arg_rate": _pct(arg_ok, total),
        "clarify_rate": _pct(clarify_ok, len(clarify_rows)),
        "pass_count": f"{passed}/{total}",
        "avg_ms": avg_ms,
        "errors": errors,
    }


def write_markdown_report(out_path: str, all_results: Dict[str, List[Dict[str, Any]]]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    lines = [
        "# 项目 A 多模型 Tool Calling 与推理对比实测报告",
        "",
        f"- 测试时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 预算基准参考（T5：50吨甲醇 + 50吨乙醇）：约 **{_expected_budget_total()} 元**",
        "",
        "## 一、横向汇总对比",
        "",
        "| 候选模型 | 工具选对率 | 参数填对率 | 缺参澄清率 | 综合通过 | 平均耗时(ms) | 接口异常 |",
        "|---|---|---|---|---|---|---|",
    ]
    for label, rows in all_results.items():
        s = summarize_model(label, rows)
        lines.append(
            f"| {s['label']} | {s['tool_rate']} | {s['arg_rate']} | "
            f"{s['clarify_rate']} | {s['pass_count']} | {s['avg_ms']} | {s['errors']} |"
        )

    for label, rows in all_results.items():
        lines += [
            "",
            f"## 二、逐用例明细 · {label}",
            "",
            "| 用例 | 类别 | 调用工具链 | 耗时(ms) | 判定 | 说明 | 推理清晰度(人工1-5分) |",
            "|---|---|---|---|---|---|---|",
        ]
        for r in rows:
            calls_str = " → ".join(
                f"`{c['tool']}({json.dumps(c.get('args') or {}, ensure_ascii=False)})`"
                for c in (r["run"].get("tool_calls") or [])
            ) or "（未调用工具）"
            ev = r["eval"]
            verdict = "PASS" if ev["passed"] else "FAIL"
            lines.append(
                f"| {ev['id']} | {ev['category']} | {calls_str} | {r['run']['latency_ms']} | "
                f"{verdict} | {ev['reason']} | [  / 5] |"
            )

        lines += ["", f"### 回答内容摘录 · {label}", ""]
        for r in rows:
            ans = (r["run"].get("answer") or r["run"].get("error") or "").replace("\n", " ")
            lines.append(f"- **{r['eval']['id']}**：{ans[:260]}")

    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="项目 A 多模型 Tool Calling 与推理对比实测脚本")
    ap.add_argument("--cases", default=os.path.join(ROOT, "data", "model_eval_cases.json"))
    ap.add_argument("--dry-run", action="store_true", help="离线模式：用内置规则 ReAct 演练全部 7 条用例")
    ap.add_argument("--model", action="append", default=[], help="格式：label|base_url|api_key|model_name")
    ap.add_argument("--config", default="", help="JSON 模型列表配置文件路径")
    ap.add_argument("--timeout", type=float, default=45.0, help="单次模型请求超时秒数")
    ap.add_argument("--out", default="", help="导出 Markdown 实测报告路径（可选）")
    args = ap.parse_args()

    with open(args.cases, encoding="utf-8") as f:
        cases = json.load(f)["cases"]

    targets = _load_models_from_args(args)
    if not targets and not args.dry_run:
        env_model = _load_model_from_env()
        if env_model:
            targets = [env_model]
        else:
            print("未检测到 --model / --config 参数，且 .env 未启用外部 API（LLM_MODE=rule）。")
            print("你可以运行以下任一命令：")
            print("  1) 离线演练对比框架：python scripts/benchmark_models.py --dry-run")
            print("  2) 指定候选模型实测：python scripts/benchmark_models.py --model \"deepseek|https://api.deepseek.com|你的KEY|deepseek-chat\"")
            return 0

    all_results: Dict[str, List[Dict[str, Any]]] = {}

    if args.dry_run:
        rows = []
        for c in cases:
            run_res = run_rule_baseline(c["question"])
            rows.append({"run": run_res, "eval": evaluate_case(c, run_res)})
        all_results["rule-react(离线兜底基线)"] = rows

    for cfg in targets:
        rows = []
        for c in cases:
            run_res = run_openai_compatible_model(cfg, c["question"], timeout=args.timeout)
            rows.append({"run": run_res, "eval": evaluate_case(c, run_res)})
        all_results[cfg["label"]] = rows

    print("\n=== 项目 A 模型 Tool Calling 与推理对比实测 ===")
    print(f"{'模型':26} {'工具选对':10} {'参数填对':10} {'缺参澄清':10} {'综合通过':10} {'平均耗时(ms)':12} {'异常'}")
    print("-" * 92)
    for label, rows in all_results.items():
        s = summarize_model(label, rows)
        print(
            f"{s['label'][:24]:26} {s['tool_rate']:10} {s['arg_rate']:10} "
            f"{s['clarify_rate']:10} {s['pass_count']:10} {str(s['avg_ms']):12} {s['errors']}"
        )

    for label, rows in all_results.items():
        print(f"\n--- 明细：{label} ---")
        for r in rows:
            ev = r["eval"]
            mark = "PASS" if ev["passed"] else "FAIL"
            tools_used = "->".join(c["tool"] for c in r["run"].get("tool_calls") or []) or "无"
            print(f"  [{mark}] {ev['id']} ({ev['category']}) 工具={tools_used} | {ev['reason']}")

    if args.out:
        out_path = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
        write_markdown_report(out_path, all_results)
        print(f"\n实测报告已导出：{out_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
