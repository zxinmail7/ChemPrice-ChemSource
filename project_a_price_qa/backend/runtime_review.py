# -*- coding: utf-8 -*-
"""项目 A 工具注册、兼容规划器与 Reflection 数值防幻觉自检模块（拆分自 agent_runtime.py）。"""
from dataclasses import dataclass
import json
import re
from typing import Any, Dict, List, Optional

import router
import tools
from runtime_extractors import (
    _FORECAST_WORDS,
    _PRICE_WORDS,
    _extract_days,
    _extract_material_in_text,
    _is_moved_intent,
)

_NUM_TOKEN_RE = re.compile(r"\d[\d,]*(?:\.\d+)?%?")


class ToolRegistry:
    """工具注册表：封装 tools.TOOLS，统一经 tools.call 做契约校验。"""

    def __init__(self):
        self._specs = {name: spec for name, spec in tools.TOOLS.items()}

    def names(self) -> List[str]:
        return sorted(self._specs)

    def invoke(self, name: str, payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return tools.call(name, payload)

    def describe(self) -> Dict[str, Any]:
        return tools.describe()


@dataclass
class Step:
    tool: str
    payload: Dict[str, Any]
    ok: bool = False
    result: Any = None
    error: Optional[str] = None


@dataclass
class Plan:
    steps: List[Step]
    reason: str = ""


class Planner:
    """兼容旧版 Planner 接口：给出单步或多步初始计划。"""

    def plan(self, question: str, history: Optional[List[str]] = None) -> Plan:
        history = history or []
        q = question or ""
        if _is_moved_intent(q):
            return Plan([], reason="寻源 / 招标 / 评标能力已归属项目 B")

        material = _extract_material_in_text(q)
        if material and any(w in q for w in _FORECAST_WORDS):
            return Plan([
                Step("get_material_profile", {"material": material}),
                Step("predict_price", {"material": material, "days": _extract_days(q)}),
            ], reason="先查原料规格再做价格预测")

        if material and any(w in q for w in _PRICE_WORDS):
            return Plan([
                Step("get_material_profile", {"material": material}),
                Step("query_price", {"material": material, "days": _extract_days(q)}),
            ], reason="先查原料规格再查询行情")

        decision = router.route(q, history=history)
        return Plan([Step("ask_question", {"question": q, "history": history})],
                    reason=decision["reason"])


class Executor:
    """顺序执行计划步骤；统一经 ToolRegistry 做入参/出参校验。"""

    def __init__(self, registry: ToolRegistry):
        self.registry = registry

    def execute(self, plan: Plan) -> Plan:
        for step in plan.steps:
            r = self.registry.invoke(step.tool, step.payload)
            step.ok = r["ok"]
            if r["ok"]:
                step.result = r["data"]
            else:
                step.error = (r.get("error") or {}).get("message")
        return plan


def _extract_claim_numbers(text: str) -> List[str]:
    """提取回答中需要核对的关键数值（价格/小数/百分比/大额数字），跳过小序号与常见天数。"""
    nums: List[str] = []
    for raw in _NUM_TOKEN_RE.findall(str(text or "")):
        cleaned = raw.replace(",", "").rstrip("%")
        if not cleaned:
            continue
        try:
            val = float(cleaned)
        except ValueError:
            continue
        is_pct = raw.endswith("%")
        is_float = "." in cleaned
        if is_pct or is_float or val >= 100:
            nums.append(raw)
    return nums


def _build_evidence_numbers(evidence_text: str) -> List[float]:
    vals: List[float] = []
    for raw in _NUM_TOKEN_RE.findall(str(evidence_text or "")):
        cleaned = raw.replace(",", "").rstrip("%")
        try:
            vals.append(float(cleaned))
        except ValueError:
            continue
    return vals


class ReviewAgent:
    """最终回答的 Reflection 自检：接地性 + 完整性 + 数值忠实度（防幻觉）。"""

    def review(self, result: Dict[str, Any]) -> Dict[str, Any]:
        notes = []
        sources = result.get("sources") or []
        structured = result.get("structured")
        mode = result.get("mode") or "rule"
        answer = result.get("answer") or ""
        needs_clarify = bool(result.get("needs_clarification"))

        grounded = bool(sources) or mode == "data" or needs_clarify
        complete = len(answer) >= 8
        if not grounded:
            notes.append("无来源依据")
        if not complete:
            notes.append("回答过短")

        numeric_ok = True
        unverified_numbers: List[str] = []
        if (
            not needs_clarify
            and "项目 B" not in answer
            and "合计预估总预算" not in answer
            and mode in ("llm", "data")
            and (sources or structured)
        ):
            evidence_parts = [str(s.get("text") or "") for s in sources]
            if structured:
                evidence_parts.append(json.dumps(structured, ensure_ascii=False, default=str))
            ev_nums = _build_evidence_numbers(" ".join(evidence_parts))
            if ev_nums:
                seen = set()
                for raw in _extract_claim_numbers(answer):
                    norm_key = raw.replace(",", "")
                    if norm_key in seen:
                        continue
                    seen.add(norm_key)
                    target = float(norm_key.rstrip("%"))
                    if target in (2024.0, 2025.0, 2026.0, 2027.0):
                        continue
                    matched = any(
                        abs(ev - target) <= 0.01 or (target > 0 and abs(ev - target) / target <= 0.005)
                        for ev in ev_nums
                    )
                    if not matched:
                        unverified_numbers.append(raw)
                if unverified_numbers:
                    numeric_ok = False
                    notes.append(f"检测到未在工具结果中核实的数字：{', '.join(unverified_numbers[:5])}")

        return {
            "grounded": grounded,
            "complete": complete,
            "numeric_ok": numeric_ok,
            "unverified_numbers": unverified_numbers,
            "notes": notes,
        }


def _summarize_tool_result(tool_name: str, res: Dict[str, Any]) -> str:
    if not res.get("ok"):
        err = res.get("error") or {}
        return f"调用失败：{err.get('message') or err.get('code') or '未知错误'}"
    data = res.get("data") or {}
    if tool_name == "get_material_profile":
        specs = "、".join(data.get("specs") or []) or "未标注"
        regions = "、".join(data.get("regions") or []) or "默认市场"
        return f"{data.get('material')}｜规格：{specs}｜市场：{regions}｜最新价：{data.get('latest_price')} {data.get('unit')}"
    if tool_name == "query_price":
        return f"{data.get('material')}（{data.get('spec')}）最新价 {data.get('price')} {data.get('unit')}，趋势{data.get('trend')}（{data.get('change_pct')}%）"
    if tool_name == "predict_price":
        return f"{data.get('material')} 近期{data.get('trend')}，均价 {data.get('avg')}，下期预测 {data.get('predict_next')} 元/吨"
    if tool_name == "ask_question":
        srcs = data.get("sources") or []
        return f"知识库命中 {len(srcs)} 条依据（模式：{data.get('mode')}）"
    return "执行成功"
