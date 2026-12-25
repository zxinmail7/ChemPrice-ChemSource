# -*- coding: utf-8 -*-
"""化工采购术语规范化：常见错别字纠偏 + 俗称/别名映射 + 口语问法对齐。"""
from typing import Dict, List, Tuple

TYPO_MAP: Dict[str, str] = {
    "易至毒": "易制毒",
    "谢漏": "泄漏",
    "泄路": "泄漏",
    "许可正": "许可证",
    "保正金": "保证金",
    "甲纯": "甲醇",
    "乙纯": "乙醇",
    "流酸": "硫酸",
    "丙稀": "丙烯",
    "乙稀": "乙烯",
    "具乙烯": "聚乙烯",
    "烧硷": "烧碱",
    "纯硷": "纯碱",
}

MATERIAL_ALIAS_MAP: Dict[str, str] = {
    "工业酒精": "乙醇",
    "酒精": "乙醇",
    "火碱": "烧碱",
    "苛性钠": "烧碱",
    "片碱": "烧碱",
    "氢氧化钠": "烧碱",
    "苏打粉": "纯碱",
    "碳酸钠": "纯碱",
    "过氧化氢": "双氧水",
    "冰乙酸": "冰醋酸",
    "木精": "甲醇",
    "氨水": "液氨",
    "浓硫酸": "硫酸",
    "白醋酸": "冰醋酸",
}

RAG_SYNONYM_MAP: Dict[str, str] = {
    "最高控制价": "最高投标限价",
    "控制价": "限价",
    "怎么买": "购买手续",
    "用来干嘛": "用途区别",
    "干嘛的": "用途区别",
    "怎么定": "如何确定",
    "指的是啥": "是什么",
}


def _apply_map(text: str, mapping: Dict[str, str]) -> Tuple[str, List[str]]:
    out = str(text or "")
    notes: List[str] = []
    for src in sorted(mapping.keys(), key=len, reverse=True):
        dst = mapping[src]
        if src in out and src != dst:
            out = out.replace(src, dst)
            notes.append(f"{src}→{dst}")
    return out, notes


def fix_typos(text: str) -> str:
    out, _ = _apply_map(text, TYPO_MAP)
    return out


def normalize_for_material(text: str) -> Tuple[str, List[str]]:
    """先纠偏错别字，再做化工原料别名映射，返回 (规范后文本, 映射说明列表)。"""
    out, n1 = _apply_map(text, TYPO_MAP)
    out, n2 = _apply_map(out, MATERIAL_ALIAS_MAP)
    return out, n1 + n2


def normalize_for_rag(text: str) -> str:
    """RAG 检索查询规范化：错别字 + 化工俗称 + 采购口语对齐。"""
    out, _ = _apply_map(text, TYPO_MAP)
    out, _ = _apply_map(out, MATERIAL_ALIAS_MAP)
    out, _ = _apply_map(out, RAG_SYNONYM_MAP)
    return out
