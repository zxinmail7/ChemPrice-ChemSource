# -*- coding: utf-8 -*-
"""轻量 Agent 运行时（二期升级）：Tool Calling + ReAct（Thought → Action → Observation）。

模块化拆分说明：
  - runtime_prompts.py    ：常量与 ReAct 系统提示词
  - runtime_extractors.py ：历史归一化、原料/规格/地区/吨数抽取
  - runtime_review.py     ：ToolRegistry / Planner / Executor / ReviewAgent 数值防幻觉自检
  - agent_runtime.py      ：薄编排主循环（Orchestrator）并对外保留全部既有符号导出
"""
import json
import time
from typing import Any, Dict, Generator, List, Optional

import agents
import chem_normalize
from llm import llm
import observability
import tools

from runtime_prompts import MAX_REACT_STEPS, MOVED_HINT, REACT_SYSTEM_PROMPT
from runtime_extractors import (
    _FORECAST_WORDS,
    _PRICE_WORDS,
    _all_materials,
    _extract_all_materials_in_text,
    _extract_days,
    _extract_material,
    _extract_material_in_text,
    _extract_quantities,
    _extract_region,
    _extract_spec,
    _extract_unknown_material_candidate,
    _is_moved_intent,
    _normalize_history,
    _region_matches,
    _spec_matches,
    _user_history_texts,
)
from runtime_review import (
    Executor,
    Plan,
    Planner,
    ReviewAgent,
    Step,
    ToolRegistry,
    _build_evidence_numbers,
    _extract_claim_numbers,
    _summarize_tool_result,
)

__all__ = [
    "MAX_REACT_STEPS",
    "MOVED_HINT",
    "REACT_SYSTEM_PROMPT",
    "ToolRegistry",
    "Step",
    "Plan",
    "Planner",
    "Executor",
    "ReviewAgent",
    "Orchestrator",
    "orchestrator",
]


class Orchestrator:
    def __init__(self):
        self.registry = ToolRegistry()
        self.planner = Planner()
        self.executor = Executor(self.registry)
        self.reviewer = ReviewAgent()

    def _thought_event(self, step_no: int, question: str, text: str) -> Dict[str, Any]:
        observability.record_span(
            f"react_thought_step_{step_no}",
            input_data={"question": question},
            output_data={"thought": text},
        )
        return {"type": "thought", "step": step_no, "text": text}

    def _invoke_observed(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        t0 = time.time()
        res = self.registry.invoke(name, args)
        t1 = time.time()
        observability.record_span(
            f"tool:{name}",
            input_data=args,
            output_data=res,
            start_time=t0,
            end_time=t1,
            level="DEFAULT" if res.get("ok") else "ERROR",
            status_message=(res.get("error") or {}).get("message") if not res.get("ok") else None,
        )
        return res

    def _emit_final(
        self,
        answer: str,
        sources: List[Dict[str, Any]],
        mode: str,
        steps: List[Dict[str, Any]],
        plan_reason: str,
        needs_clarification: bool = False,
        missing: Optional[List[str]] = None,
        options: Optional[List[str]] = None,
        structured: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload = {
            "answer": answer,
            "sources": sources,
            "mode": mode,
            "needs_clarification": needs_clarification,
            "structured": structured,
        }
        review = self.reviewer.review(payload)
        observability.record_span(
            "reflection_review",
            input_data={"mode": mode, "needs_clarification": needs_clarification},
            output_data=review,
            level="WARNING" if (not review.get("numeric_ok", True) or not review.get("grounded", True)) else "DEFAULT",
            status_message="；".join(review.get("notes") or []) or None,
        )
        return {
            "type": "answer",
            "answer": answer,
            "sources": sources,
            "mode": mode,
            "steps": steps,
            "review": review,
            "plan_reason": plan_reason,
            "needs_clarification": needs_clarification,
            "missing": missing or [],
            "options": options or [],
            "structured": structured,
        }

    def _run_rule_react(
        self,
        question: str,
        history: Optional[List[Any]],
        step_offset: int = 0,
    ) -> Generator[Dict[str, Any], None, None]:
        q = (question or "").strip()
        turns = _normalize_history(history)
        user_hist = _user_history_texts(turns)
        steps_summary: List[Dict[str, Any]] = []
        step_no = step_offset

        if not q:
            yield self._emit_final(
                "请输入您想咨询的化工原料价格、行情或采购法规问题。",
                [], "rule", steps_summary, "输入为空",
                needs_clarification=True, missing=["question"],
            )
            return

        if _is_moved_intent(q):
            step_no += 1
            yield self._thought_event(step_no, q, "识别到寻源/招标/评标意图，该能力已归属项目 B，返回引导提示。")
            yield self._emit_final(
                MOVED_HINT, [], "rule", steps_summary, "寻源 / 招标 / 评标能力已归属项目 B",
            )
            return

        last_user = user_hist[-1] if user_hist else ""
        last_bot = next((t["text"] for t in reversed(turns) if t["role"] == "assistant"), "")
        _, alias_notes = chem_normalize.normalize_for_material(q)
        direct_material = _extract_material_in_text(q)
        req_spec = _extract_spec(q)
        req_region = _extract_region(q)
        has_price_word = any(w in q for w in _PRICE_WORDS) or ("预算" in q)
        has_forecast_word = any(w in q for w in _FORECAST_WORDS)
        bot_asked_clarify = any(
            k in last_bot for k in ("请问您想查询哪种化工原料", "请问您是否需要按", "请问您需要查询哪一种规格", "暂未收录")
        )
        hist_had_price = any(w in last_user for w in (_PRICE_WORDS + _FORECAST_WORDS)) or bot_asked_clarify

        is_price_turn = (
            has_price_word
            or has_forecast_word
            or (req_spec is not None and hist_had_price)
            or (req_region is not None and hist_had_price)
            or (direct_material is not None and hist_had_price and len(q) <= 12)
        )

        is_followup_clarify = (not has_price_word and not has_forecast_word) and (
            req_spec is not None or req_region is not None or (direct_material is not None and bot_asked_clarify)
        )
        is_forecast = has_forecast_word or (
            is_followup_clarify
            and (any(w in last_user for w in _FORECAST_WORDS) or "趋势预测" in last_bot or "价格预测" in last_bot)
        )
        fallback_days = _extract_days(last_user, default=30) if is_followup_clarify else 30
        days = _extract_days(q, default=fallback_days)
        material = direct_material or (_extract_material(q, user_hist) if is_price_turn else None)

        # 情形 1：有问价/预测意图但未命中库内原料
        if is_price_turn and not material:
            sample_mats = sorted(agents.DATA["prices"]["material"].unique().tolist())[:6]
            unknown_candidate = _extract_unknown_material_candidate(q)
            if unknown_candidate:
                step_no += 1
                yield self._thought_event(
                    step_no, q, f"识别到原料「{unknown_candidate}」，但本地行情库未收录该品种，返回提示并给出已收录样例。"
                )
                yield self._emit_final(
                    f"当前行情库暂未收录「{unknown_candidate}」的报价数据（目前支持 54 种常见化工原料，如甲醇、乙醇、乙烯、丙烯、硫酸、聚乙烯等）。您可以换一种已收录原料查询，或确认原料标准名称。",
                    [], "rule", steps_summary, "库内未收录该原料报价",
                    needs_clarification=True, missing=["material"], options=sample_mats,
                )
                return

            step_no += 1
            yield self._thought_event(step_no, q, "识别到问价/行情意图，但问题中缺少具体化工原料名称，需先追问确认原料。")
            yield self._emit_final(
                "请问您想查询哪种化工原料的价格或行情？您可以直接输入原料名称（例如：甲醇、乙醇、乙烯、丙烯、硫酸、聚乙烯），如果已有明确纯度/规格也可以一并告诉我。",
                [], "rule", steps_summary, "缺少原料名称，发起追问",
                needs_clarification=True, missing=["material"], options=sample_mats,
            )
            return

        # 情形 1b：多原料对比询价 / 采购预算计算
        multi_mats = _extract_all_materials_in_text(q)
        if len(multi_mats) >= 2 and (has_price_word or has_forecast_word or "预算" in q):
            qty_map = _extract_quantities(q, multi_mats[:4])
            step_no += 1
            yield self._thought_event(
                step_no, q,
                f"识别到多原料对比/预算计算需求（{'、'.join(multi_mats[:4])}），依次查询参数与最新报价。"
            )
            rows_info: List[Dict[str, Any]] = []
            sources_multi: List[Dict[str, Any]] = []
            for mat in multi_mats[:4]:
                for tname, targs in (
                    ("get_material_profile", {"material": mat}),
                    ("query_price", {"material": mat, "days": days}),
                ):
                    yield {"type": "tool_call", "step": step_no, "tool": tname, "args": targs}
                    tres = self._invoke_observed(tname, targs)
                    steps_summary.append({
                        "tool": tname,
                        "ok": tres["ok"],
                        "error": (tres.get("error") or {}).get("message"),
                    })
                    yield {
                        "type": "tool_result",
                        "step": step_no,
                        "tool": tname,
                        "ok": tres["ok"],
                        "summary": _summarize_tool_result(tname, tres),
                        "data": tres.get("data"),
                    }
                    if tname == "query_price" and tres["ok"]:
                        qd = tres["data"]
                        rows_info.append(qd)
                        sources_multi.append({
                            "type": "price",
                            "title": f"{mat}价格行情",
                            "text": _summarize_tool_result("query_price", tres),
                        })

            if rows_info:
                if qty_map:
                    lines = [
                        "| 原料 | 规格 | 市场 | 最新报价（元/吨） | 采购量（吨） | 分项预算（元） |",
                        "|---|---|---|---|---|---|",
                    ]
                    total_budget = 0.0
                    for qd in rows_info:
                        mat = qd["material"]
                        tons = qty_map.get(mat, 0.0)
                        sub_cost = round(float(qd["price"]) * tons, 2)
                        total_budget += sub_cost
                        lines.append(
                            f"| {mat} | {qd['spec']} | {qd['region']} | {qd['price']} | "
                            f"{tons:g} | {sub_cost:,.2f} |"
                        )
                    ans = (
                        "已为您核对各原料最新报价并测算采购预算：\n\n"
                        + "\n".join(lines)
                        + f"\n\n合计预估总预算：**{total_budget:,.2f} 元**（按库内最新市场参考价测算，不含税费及运费差异）。"
                    )
                else:
                    lines = [
                        "| 原料 | 规格 | 市场 | 最新报价（元/吨） | 区间趋势 | 涨跌幅 |",
                        "|---|---|---|---|---|---|",
                    ]
                    for qd in rows_info:
                        lines.append(
                            f"| {qd['material']} | {qd['spec']} | {qd['region']} | "
                            f"{qd['price']} | {qd['trend']} | {qd['change_pct']}% |"
                        )
                    ans = "已为您对比各原料最新行情：\n\n" + "\n".join(lines)

                yield self._emit_final(
                    ans, sources_multi, "data", steps_summary,
                    "多原料对比查价与预算计算",
                    needs_clarification=False,
                    structured={"kind": "qa", "sources": sources_multi},
                )
                return

        # 情形 2：命中具体原料且属于问价 / 规格 / 预测
        if is_price_turn and material:
            step_no += 1
            alias_tip = f"（已规范映射：{'、'.join(alias_notes)}）" if alias_notes else ""
            yield self._thought_event(
                step_no, q,
                f"识别原料「{material}」{alias_tip}，先调用 get_material_profile 查询可用规格、纯度与市场参数。"
            )
            args_profile = {"material": material}
            yield {"type": "tool_call", "step": step_no, "tool": "get_material_profile", "args": args_profile}
            prof_res = self._invoke_observed("get_material_profile", args_profile)
            steps_summary.append({
                "tool": "get_material_profile",
                "ok": prof_res["ok"],
                "error": (prof_res.get("error") or {}).get("message"),
            })
            yield {
                "type": "tool_result",
                "step": step_no,
                "tool": "get_material_profile",
                "ok": prof_res["ok"],
                "summary": _summarize_tool_result("get_material_profile", prof_res),
                "data": prof_res.get("data"),
            }
            if not prof_res["ok"]:
                yield self._emit_final(
                    f"暂未查到「{material}」的行情参数，请确认原料名称是否正确。",
                    [], "rule", steps_summary, "未找到原料参数",
                    needs_clarification=True, missing=["material"],
                )
                return

            profile = prof_res["data"]
            specs = profile.get("specs") or []
            regions = profile.get("regions") or ["默认市场"]

            if req_spec and specs and not _spec_matches(req_spec, specs):
                step_no += 1
                yield self._thought_event(step_no, q, f"用户需求规格为「{req_spec}」，但数据库仅收录 {', '.join(specs)}，停止猜测并追问确认。")
                msg = (
                    f"已核对「{material}」基础参数：当前行情库仅收录规格 **{'、'.join(specs)}**"
                    f"（市场：{regions[0]}，最新参考价 {profile['latest_price']} {profile['unit']}），"
                    f"暂未收录「{req_spec}」规格的报价。\n\n"
                    f"请问您是否需要按 **{specs[0]}** 规格继续查看{'趋势预测' if is_forecast else '详细行情'}？"
                )
                yield self._emit_final(
                    msg, [{"type": "profile", "title": f"{material}参数核对", "text": msg}],
                    "data", steps_summary, "规格与数据库不匹配，发起追问",
                    needs_clarification=True, missing=["spec"], options=specs,
                    structured={"kind": "profile", "profile": profile},
                )
                return

            if not req_spec and len(specs) > 1:
                step_no += 1
                yield self._thought_event(step_no, q, f"「{material}」存在多种规格（{'、'.join(specs)}），用户未指明纯度，追问确认具体规格。")
                msg = (
                    f"已查询到「{material}」在库内包含多种规格：**{'、'.join(specs)}**。\n"
                    f"请问您需要查询哪一种规格/纯度的{'价格预测' if is_forecast else '报价行情'}？"
                )
                yield self._emit_final(
                    msg, [{"type": "profile", "title": f"{material}规格列表", "text": msg}],
                    "data", steps_summary, "存在多规格且未指定，发起追问",
                    needs_clarification=True, missing=["spec"], options=specs,
                    structured={"kind": "profile", "profile": profile},
                )
                return

            if req_region and regions and not _region_matches(req_region, regions):
                step_no += 1
                yield self._thought_event(step_no, q, f"用户询问「{req_region}」地区行情，但数据库仅收录 {'、'.join(regions)}，停止猜测并追问确认。")
                msg = (
                    f"已核对「{material}」基础参数：当前行情库仅收录 **{'、'.join(regions)}**"
                    f"（规格：{'、'.join(specs)}，最新参考价 {profile['latest_price']} {profile['unit']}），"
                    f"暂未收录「{req_region}」地区的报价。\n\n"
                    f"请问您是否需要按 **{regions[0]}** 报价继续查看{'趋势预测' if is_forecast else '详细行情'}？"
                )
                yield self._emit_final(
                    msg, [{"type": "profile", "title": f"{material}地区核对", "text": msg}],
                    "data", steps_summary, "地区市场与数据库不匹配，发起追问",
                    needs_clarification=True, missing=["region"], options=regions,
                    structured={"kind": "profile", "profile": profile},
                )
                return

            chosen_spec = req_spec or (specs[0] if specs else "")
            spec_note = ""
            if not req_spec and specs:
                spec_note = (
                    f"\n\n> 规格提示：您未指明纯度/规格，以上基于库内唯一规格 **{specs[0]}**（{regions[0]}）测算；"
                    f"若您实际采购其他纯度，请补充具体规格以便进一步核对。"
                )

            if is_forecast:
                step_no += 1
                yield self._thought_event(step_no, q, f"已核对「{material}」规格（{chosen_spec or '默认'}），调用 predict_price 进行近 {days} 天价格预测。")
                args_pred = {"material": material, "days": days}
                if chosen_spec:
                    args_pred["spec"] = chosen_spec
                yield {"type": "tool_call", "step": step_no, "tool": "predict_price", "args": args_pred}
                pred_res = self._invoke_observed("predict_price", args_pred)
                steps_summary.append({
                    "tool": "predict_price",
                    "ok": pred_res["ok"],
                    "error": (pred_res.get("error") or {}).get("message"),
                })
                yield {
                    "type": "tool_result",
                    "step": step_no,
                    "tool": "predict_price",
                    "ok": pred_res["ok"],
                    "summary": _summarize_tool_result("predict_price", pred_res),
                    "data": pred_res.get("data"),
                }
                if pred_res["ok"]:
                    pdata = pred_res["data"]
                    ans = (
                        f"**{material}**（规格 {chosen_spec or '默认'}）近 {days} 天呈 **{pdata['trend']}** 趋势："
                        f"最新价 **{pdata['latest']} 元/吨**，区间均价 **{pdata['avg']} 元/吨**，"
                        f"累计涨跌幅 **{pdata['change_pct']}%**，下期线性预测价 **{pdata['predict_next']} 元/吨**。\n\n"
                        f"采购建议：{pdata['advice']}{spec_note}"
                    )
                    yield self._emit_final(
                        ans, [{"type": "price", "title": f"{material}价格预测", "text": pdata["advice"]}],
                        "data", steps_summary, "先核对原料规格，再执行价格预测",
                        needs_clarification=False,
                        missing=[] if req_spec else ["spec_optional"],
                        options=[] if req_spec else specs,
                        structured={"kind": "forecast", "profile": profile, "forecast": pdata},
                    )
                    return
            else:
                step_no += 1
                yield self._thought_event(step_no, q, f"已核对「{material}」规格（{chosen_spec or '默认'}），调用 query_price 获取最新报价与走势。")
                args_q = {"material": material, "days": days}
                if chosen_spec:
                    args_q["spec"] = chosen_spec
                yield {"type": "tool_call", "step": step_no, "tool": "query_price", "args": args_q}
                q_res = self._invoke_observed("query_price", args_q)
                steps_summary.append({
                    "tool": "query_price",
                    "ok": q_res["ok"],
                    "error": (q_res.get("error") or {}).get("message"),
                })
                yield {
                    "type": "tool_result",
                    "step": step_no,
                    "tool": "query_price",
                    "ok": q_res["ok"],
                    "summary": _summarize_tool_result("query_price", q_res),
                    "data": q_res.get("data"),
                }
                if q_res["ok"]:
                    qdata = q_res["data"]
                    ans = (
                        f"**{material}**（规格 {qdata['spec']} · {qdata['region']}）最新报价（{qdata['date']}）为 "
                        f"**{qdata['price']} {qdata['unit']}**，近 {days} 天呈 **{qdata['trend']}** 趋势，"
                        f"累计变动 **{qdata['change_pct']}%**。{spec_note}"
                    )
                    yield self._emit_final(
                        ans, [{"type": "price", "title": f"{material}价格行情", "text": ans}],
                        "data", steps_summary, "先核对原料规格，再查询最新报价",
                        needs_clarification=False,
                        missing=[] if req_spec else ["spec_optional"],
                        options=[] if req_spec else specs,
                        structured={"kind": "price", "profile": profile, "price": qdata},
                    )
                    return

        # 情形 3：法规 / 采购知识问答
        step_no += 1
        yield self._thought_event(step_no, q, "识别为采购法规或业务知识问答，调用 ask_question 检索知识库并整理回答。")
        args_ask = {"question": q, "history": user_hist}
        yield {"type": "tool_call", "step": step_no, "tool": "ask_question", "args": args_ask}
        ask_res = self._invoke_observed("ask_question", args_ask)
        steps_summary.append({
            "tool": "ask_question",
            "ok": ask_res["ok"],
            "error": (ask_res.get("error") or {}).get("message"),
        })
        yield {
            "type": "tool_result",
            "step": step_no,
            "tool": "ask_question",
            "ok": ask_res["ok"],
            "summary": _summarize_tool_result("ask_question", ask_res),
            "data": ask_res.get("data"),
        }
        if ask_res["ok"]:
            adata = ask_res["data"]
            yield self._emit_final(
                adata.get("answer") or "未找到相关内容。",
                adata.get("sources") or [],
                adata.get("mode") or "rule",
                steps_summary,
                "调用知识库问答工具作答",
                structured={"kind": "qa", "sources": adata.get("sources") or []},
            )
            return

        yield self._emit_final("抱歉，未能完成本次查询，请换个问法重试。", [], "rule", steps_summary, "兜底响应")

    def _run_llm_react(
        self,
        question: str,
        history: Optional[List[Any]],
    ) -> Generator[Dict[str, Any], None, None]:
        q = (question or "").strip()
        turns = _normalize_history(history)
        if not q or _is_moved_intent(q):
            yield from self._run_rule_react(question, turns)
            return

        messages: List[Dict[str, Any]] = [{"role": "system", "content": REACT_SYSTEM_PROMPT}]
        for t in turns[-6:]:
            messages.append({"role": t["role"], "content": t["text"]})
        messages.append({"role": "user", "content": q})

        tool_schemas = tools.openai_tools_schema()
        steps_summary: List[Dict[str, Any]] = []
        captured: Dict[str, Any] = {}
        collected_sources: List[Dict[str, Any]] = []

        for step_no in range(1, MAX_REACT_STEPS + 1):
            yield self._thought_event(step_no, q, f"ReAct 第 {step_no} 步：大模型评估当前信息是否完整并决定下一步动作。")
            resp = llm.chat_with_tools(messages, tools=tool_schemas)
            if resp is None:
                yield self._thought_event(step_no, q, "外部大模型未响应或鉴权失败，自动切换为本地规则 ReAct 兜底。")
                yield from self._run_rule_react(question, turns, step_offset=step_no)
                return

            tool_calls = resp.get("tool_calls") or []
            if not tool_calls:
                final_text = (resp.get("content") or "").strip()
                needs_clarify = any(w in final_text for w in ("请问您", "哪种原料", "哪种规格", "什么纯度", "请确认"))
                kind = "qa"
                if "forecast" in captured:
                    kind = "forecast"
                elif "price" in captured:
                    kind = "price"
                elif "profile" in captured:
                    kind = "profile"
                structured = {"kind": kind, **captured} if captured else ({"kind": "qa", "sources": collected_sources} if collected_sources else None)
                yield self._emit_final(
                    final_text or "已完成查询。",
                    collected_sources, "llm", steps_summary,
                    "LLM Tool Calling + ReAct 完成推理",
                    needs_clarification=needs_clarify,
                    structured=structured,
                )
                return

            messages.append({
                "role": "assistant",
                "content": resp.get("content") or "",
                "tool_calls": tool_calls,
            })

            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = fn.get("name") or ""
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except Exception:
                    parsed_args = {}

                yield {"type": "tool_call", "step": step_no, "tool": name, "args": parsed_args}
                res = self._invoke_observed(name, parsed_args)
                steps_summary.append({
                    "tool": name,
                    "ok": res["ok"],
                    "error": (res.get("error") or {}).get("message"),
                })
                yield {
                    "type": "tool_result",
                    "step": step_no,
                    "tool": name,
                    "ok": res["ok"],
                    "summary": _summarize_tool_result(name, res),
                    "data": res.get("data"),
                }

                if res["ok"] and isinstance(res.get("data"), dict):
                    d = res["data"]
                    if name == "get_material_profile":
                        captured["profile"] = d
                    elif name == "query_price":
                        captured["price"] = d
                        collected_sources.append({"type": "price", "title": f"{d.get('material')}价格行情", "text": _summarize_tool_result(name, res)})
                    elif name == "predict_price":
                        captured["forecast"] = d
                        collected_sources.append({"type": "price", "title": f"{d.get('material')}价格预测", "text": d.get("advice") or ""})
                    elif name == "ask_question":
                        collected_sources.extend(d.get("sources") or [])

                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{step_no}_{name}",
                    "content": json.dumps(res, ensure_ascii=False),
                })

        yield self._thought_event(MAX_REACT_STEPS + 1, q, "达到最大推理步数限制，切换本地规则整理兜底结果。")
        yield from self._run_rule_react(question, turns, step_offset=MAX_REACT_STEPS + 1)

    def stream_run(self, question: str, history: Optional[List[Any]] = None) -> Generator[Dict[str, Any], None, None]:
        turns = _normalize_history(history)
        if llm.available():
            yield from self._run_llm_react(question, turns)
        else:
            yield from self._run_rule_react(question, turns)

    def run(self, question: str, history: Optional[List[Any]] = None) -> Dict[str, Any]:
        """兼容原 POST /api/agent/run 返回结构（固定 6 键）。"""
        final_event = None
        for ev in self.stream_run(question, history=history):
            if ev.get("type") == "answer":
                final_event = ev
        final_event = final_event or {
            "answer": "未能完成该任务。",
            "sources": [],
            "mode": "rule",
            "steps": [],
            "review": {"grounded": False, "complete": False, "notes": ["空响应"]},
            "plan_reason": "",
        }
        return {
            "answer": final_event.get("answer") or "",
            "sources": final_event.get("sources") or [],
            "mode": final_event.get("mode") or "rule",
            "steps": final_event.get("steps") or [],
            "review": final_event.get("review") or {},
            "plan_reason": final_event.get("plan_reason") or "",
        }


orchestrator = Orchestrator()
