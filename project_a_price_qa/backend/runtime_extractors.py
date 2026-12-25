# -*- coding: utf-8 -*-
"""项目 A Agent 参数抽取与历史归一化模块（拆分自 agent_runtime.py）。"""
import re
from typing import Any, Dict, List, Optional

import agents
import chem_normalize

_PRICE_WORDS = (
    "价格", "多少钱", "行情", "报价", "价位", "现价", "单价",
    "规格", "纯度", "参数", "贵不贵", "贵吗", "便宜", "涨没涨", "跌没跌", "什么价",
)
_FORECAST_WORDS = ("预测", "走势", "趋势", "未来", "下期", "均价")
_MOVED_WORDS = (
    "找供应商", "寻源", "哪家供应商", "谁家", "货源",
    "招标公告", "生成招标", "写招标", "招标文件",
    "评标", "评分", "打分", "投标人",
)
_GRADE_WORDS = ("工业级", "试剂级", "分析纯", "化学纯", "优等品", "一等品", "电子级", "食品级", "医药级")
_REGION_WORDS = ("华东", "华南", "华北", "华中", "西南", "西北", "东北")
_SPEC_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[%％]")
_DAYS_RE = re.compile(r"近?\s*(\d{1,3})\s*[天日]")
_UNKNOWN_MAT_RE = re.compile(
    r"([\u4e00-\u9fff]{2,6}?)(?:最近|当前|现在|目前|近\d+天|未来\d*天?|的)?(?:价格|多少钱|行情|报价|价位|现价|单价|趋势|走势|预测|规格|纯度)"
)
_FILLER_RE = re.compile(
    r"(?:帮我查下|帮我查|帮我看下|帮我看|查一下|查一查|查下|看下|问下|了解下|报个|查询|查看|问一下|打听|帮我|给我|请问|我想|我要|想要|一下|最近|近期|今天|当前|现在|目前|未来|下个月|什么|多少|如何|怎么样|工业级|分析纯|试剂级|优等品)"
)
_GENERIC_WORDS = {
    "查下", "看下", "问下", "了解下", "报个", "查一查", "近期", "今天",
    "价格", "行情", "报价", "原料", "化工", "产品", "品种", "这个", "那个",
    "它", "它们", "最近", "现在", "当前", "一下", "帮我", "请问", "未来", "下期",
    "地区", "市场",
}


def _normalize_history(history: Optional[List[Any]]) -> List[Dict[str, str]]:
    """统一将历史列表归一化为 [{"role": "user"|"assistant", "text": str}]。"""
    turns: List[Dict[str, str]] = []
    for item in (history or []):
        if isinstance(item, dict):
            role = "assistant" if item.get("role") in ("assistant", "bot") else "user"
            text = str(item.get("text") if "text" in item else item.get("content") or "")
            if text:
                turns.append({"role": role, "text": text})
        elif item is not None:
            text = str(item)
            if text:
                turns.append({"role": "user", "text": text})
    return turns


def _user_history_texts(turns: List[Dict[str, str]]) -> List[str]:
    return [t["text"] for t in turns if t.get("role") == "user" and t.get("text")]


def _extract_unknown_material_candidate(text: str) -> Optional[str]:
    q = (text or "").strip()
    for m in _UNKNOWN_MAT_RE.finditer(q):
        cand = _FILLER_RE.sub("", m.group(1)).strip("的了呢吗？? ")
        if 2 <= len(cand) <= 6 and cand not in _GENERIC_WORDS:
            return cand
    return None


def _all_materials() -> List[str]:
    return sorted(agents.DATA["prices"]["material"].unique().tolist(), key=len, reverse=True)


def _match_material_exact_guard(material: str, text: str) -> bool:
    """防止子串误命中异构体/衍生物（如把“对二甲苯/邻二甲苯/间二甲苯”误当“二甲苯”或“甲苯”）。"""
    if material not in text:
        return False
    if material in ("二甲苯", "甲苯"):
        cleaned = (
            text.replace("对二甲苯", " ")
            .replace("邻二甲苯", " ")
            .replace("间二甲苯", " ")
        )
        if material == "甲苯":
            cleaned = cleaned.replace("二甲苯", " ")
        return material in cleaned
    return True


def _extract_material(text: str, history: Optional[List[str]] = None) -> Optional[str]:
    mats = _all_materials()
    norm_text, _ = chem_normalize.normalize_for_material(text or "")
    for m in mats:
        if _match_material_exact_guard(m, norm_text):
            return m
    if history:
        for h in reversed(history[-4:]):
            norm_h, _ = chem_normalize.normalize_for_material(str(h))
            for m in mats:
                if _match_material_exact_guard(m, norm_h):
                    return m
    return None


def _extract_material_in_text(text: str) -> Optional[str]:
    norm_text, _ = chem_normalize.normalize_for_material(text or "")
    for m in _all_materials():
        if _match_material_exact_guard(m, norm_text):
            return m
    return None


def _extract_all_materials_in_text(text: str) -> List[str]:
    """按出现顺序提取文本中的所有化工原料名（最长匹配优先，避免子串重复命中）。"""
    norm_text, _ = chem_normalize.normalize_for_material(text or "")
    work = norm_text
    found: List[tuple] = []
    for m in _all_materials():
        idx = work.find(m)
        if idx != -1:
            found.append((idx, m))
            work = work.replace(m, " " * len(m))
    found.sort(key=lambda item: item[0])
    return [m for _, m in found]


def _extract_quantities(text: str, materials: List[str]) -> Dict[str, float]:
    """提取采购吨数（支持“各买50吨”及“甲醇30吨、乙醇50吨”）。"""
    norm_text, _ = chem_normalize.normalize_for_material(text or "")
    qty_map: Dict[str, float] = {}
    m_each = re.search(r"各(?:买|采购|订购|要)?\s*(\d+(?:\.\d+)?)\s*吨", norm_text)
    if m_each:
        q_val = float(m_each.group(1))
        for mat in materials:
            qty_map[mat] = q_val
    for mat in materials:
        m_one = re.search(rf"{re.escape(mat)}[^0-9]{{0,4}}(\d+(?:\.\d+)?)\s*吨", norm_text)
        if m_one:
            qty_map[mat] = float(m_one.group(1))
    return qty_map


def _extract_spec(text: str) -> Optional[str]:
    q = text or ""
    m = _SPEC_PCT_RE.search(q)
    if m:
        return f"{m.group(1)}%"
    for g in _GRADE_WORDS:
        if g in q:
            return g
    return None


def _extract_days(text: str, default: int = 30) -> int:
    m = _DAYS_RE.search(text or "")
    if not m:
        return default
    val = int(m.group(1))
    return max(5, min(365, val))


def _spec_matches(req_spec: str, available_specs: List[str]) -> bool:
    req = (req_spec or "").strip().lower().replace("％", "%")
    for s in available_specs:
        sn = (s or "").strip().lower().replace("％", "%")
        if req == sn or req.rstrip("%") == sn.rstrip("%"):
            return True
    return False


def _extract_region(text: str) -> Optional[str]:
    q = text or ""
    for reg in _REGION_WORDS:
        if reg in q:
            return reg
    return None


def _region_matches(req_region: str, available_regions: List[str]) -> bool:
    return any(req_region in str(r) for r in available_regions)


def _is_moved_intent(q: str) -> bool:
    return any(w in q for w in _MOVED_WORDS) or ("找" in q and "供应商" in q)
