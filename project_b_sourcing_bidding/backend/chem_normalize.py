# -*- coding: utf-8 -*-
"""项目 B 化工原料名称、俗称别名、常见错别字与规格标准化模块（独立存在于项目 B 内）。"""
from typing import Dict, List, Tuple

TYPO_MAP: Dict[str, str] = {
    "甲纯": "甲醇",
    "乙纯": "乙醇",
    "流酸": "硫酸",
    "盐算": "盐酸",
    "硝算": "硝酸",
    "丙稀": "丙烯",
    "乙稀": "乙烯",
    "具乙烯": "聚乙烯",
    "烧硷": "烧碱",
    "纯硷": "纯碱",
    "苯分": "苯酚",
    "危化正": "危化证",
    "许可正": "许可证",
}

MATERIAL_ALIAS_MAP: Dict[str, str] = {
    "工业酒精": "乙醇",
    "无水乙醇": "乙醇",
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
    "福尔马林": "甲醛",
    "苯胺油": "苯胺",
    "石炭酸": "苯酚",
}

SPEC_ALIAS_MAP: Dict[str, str] = {
    "％": "%",
    "工业纯": "工业级",
    "分析纯AR": "试剂级",
    "AR级": "试剂级",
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
    """纠正化工采购输入中的常见错别字。"""
    out, _ = _apply_map(text, TYPO_MAP)
    return out


def normalize_for_material(text: str) -> Tuple[str, List[str]]:
    """先纠偏错别字，再做化工俗称/别名标准化，返回 (标准化文本, 映射说明列表)。"""
    out, n1 = _apply_map(text, TYPO_MAP)
    out, n2 = _apply_map(out, MATERIAL_ALIAS_MAP)
    return out, n1 + n2


def normalize_spec(spec: str) -> str:
    """规范化规格/纯度写法（全角百分号、常见纯度俗称）。"""
    out, _ = _apply_map((spec or "").strip(), SPEC_ALIAS_MAP)
    return out.strip()
