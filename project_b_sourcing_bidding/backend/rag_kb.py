# -*- coding: utf-8 -*-
"""项目 B 生产级轻量化工合规知识库检索模块（rag_sample_kb.json）。

由生产标书生成 / Reflection 自检与离线评测脚本（scripts/eval_rag_agent.py）共同调用，
确保知识库加载、元数据过滤与阈值拦截只有单一真实实现。
"""
import json
import os
import re
from typing import Any, Dict, List, Optional

import llm_client

_BASE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_BASE)
DEFAULT_KB_PATH = os.path.join(_ROOT, "data", "rag_sample_kb.json")

_EN_NUM_RE = re.compile(r"[A-Za-z0-9_.\-%]+")
_ZH_BLOCK_RE = re.compile(r"[\u4e00-\u9fff]{2,}")
_ZH_STOP_BIGRAMS = {"多少", "什么", "如何", "怎么", "哪些", "需要", "可以", "请问", "分别", "是否"}
_NUMERIC_ONLY_KW_RE = re.compile(r"^[\d.%℃°万千百十]+$")

_KB_CACHE: Optional[List[Dict[str, Any]]] = None
_KB_CACHE_PATH: Optional[str] = None


def load_kb(path: Optional[str] = None, force_reload: bool = False) -> List[Dict[str, Any]]:
    """加载化工合规知识库分片（带进程内缓存）。"""
    global _KB_CACHE, _KB_CACHE_PATH
    target = path or DEFAULT_KB_PATH
    if not force_reload and _KB_CACHE is not None and _KB_CACHE_PATH == target:
        return _KB_CACHE
    if not os.path.isfile(target):
        return []
    with open(target, encoding="utf-8") as f:
        raw = json.load(f)
    chunks = raw.get("chunks") if isinstance(raw, dict) else raw
    result = [c for c in (chunks or []) if isinstance(c, dict)]
    if target == DEFAULT_KB_PATH:
        _KB_CACHE = result
        _KB_CACHE_PATH = target
    return result


def tokenize(text: str) -> set:
    """提取英文/数字词项与中文 2-gram，用于无重型依赖的轻量检索。"""
    s = (text or "").strip()
    tokens = set()
    for m in _EN_NUM_RE.findall(s):
        t = m.lower()
        if len(t) >= 2 or t.isdigit():
            tokens.add(t)
    for blk in _ZH_BLOCK_RE.findall(s):
        if len(blk) == 2:
            if blk not in _ZH_STOP_BIGRAMS:
                tokens.add(blk)
        else:
            for i in range(len(blk) - 1):
                bg = blk[i:i + 2]
                if bg not in _ZH_STOP_BIGRAMS:
                    tokens.add(bg)
    return tokens


def retrieve(
    query: str,
    filters: Optional[Dict[str, Any]] = None,
    top_k: int = 3,
    kb_chunks: Optional[List[Dict[str, Any]]] = None,
    min_score: float = 0.25,
) -> List[Dict[str, Any]]:
    """带元数据过滤（material / doc_type）与阈值拦截的知识库检索。"""
    chunks = kb_chunks if kb_chunks is not None else load_kb()
    flt = dict(filters or {})
    mat_flt = (flt.get("material") or "").strip()
    type_flt = (flt.get("doc_type") or "").strip()

    candidates = []
    for ch in chunks:
        if type_flt and ch.get("doc_type") != type_flt:
            continue
        if mat_flt and ch.get("material") not in (mat_flt, "通用"):
            continue
        candidates.append(ch)

    q_tokens = tokenize(query)
    if not q_tokens or not candidates:
        return []

    scored = []
    q_lower = (query or "").lower()
    for ch in candidates:
        doc_text = f"{ch.get('title', '')} {' '.join(ch.get('keywords') or [])} {ch.get('content', '')}"
        doc_tokens = tokenize(doc_text)
        overlap = q_tokens & doc_tokens
        if not overlap:
            continue

        score = len(overlap) / max(len(q_tokens), 1)
        kw_bonus = 0.0
        for kw in (ch.get("keywords") or []):
            if kw.lower() in q_lower:
                kw_bonus += 0.08 if _NUMERIC_ONLY_KW_RE.match(kw.strip()) else 0.35
        mat = (ch.get("material") or "").strip()
        if mat and mat != "通用" and mat in (query or ""):
            kw_bonus += 0.5
        total_score = round(score + kw_bonus, 4)
        if total_score >= min_score:
            enriched = dict(ch)
            enriched["score"] = total_score
            scored.append((total_score, enriched))

    scored.sort(key=lambda x: -x[0])
    return [item[1] for item in scored[:top_k]]


def generate_answer(query: str, retrieved: List[Dict[str, Any]], use_llm: bool = False) -> str:
    """基于检索切片生成忠实回答：无资料时严格拒答。"""
    if not retrieved:
        return "未找到相关化工资料依据，无法回答该问题，请核实原料名称或补充知识库文档。"

    if use_llm and llm_client.is_configured():
        ctx_text = "\n\n".join(
            f"[{c['id']}] {c['title']}（{c['material']} / {c['doc_type']}，相关分 {c.get('score')}）：{c['content']}"
            for c in retrieved
        )
        resp = llm_client.chat(
            [
                {
                    "role": "system",
                    "content": (
                        "你是化工采购知识库问答助手。请根据下方【参考资料】完整回答用户问题：\n"
                        "1. 直接摘录并整合参考资料中的核心结论、具体数字（温度、百分比、金额、时限、家数）以及原文专业术语和合规原话，不要省略关键细节；\n"
                        "2. 只能依据参考资料作答，严禁编造资料中没有的价格或制度；\n"
                        "3. 只有当参考资料与用户问题完全无关时，才回复“未找到相关资料，无法回答”。"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"【参考资料】\n{ctx_text}\n\n"
                        f"【用户问题】{query}\n\n"
                        "请依据上述参考资料直接作答，完整保留资料中的数字、专有名词、要求与禁止条款："
                    ),
                },
            ],
            temperature=0.1,
        )
        if resp["ok"] and resp.get("content"):
            return resp["content"].strip()

    return "\n".join(f"【{c['title']}】{c['content']}" for c in retrieved)
