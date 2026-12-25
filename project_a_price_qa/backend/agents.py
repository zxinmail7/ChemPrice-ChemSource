# -*- coding: utf-8 -*-
"""项目 A 的两项 Agent 能力：智能问答 / 价格预测

（拆分自原单体项目 agents.py；寻源 / 招标文件生成 / 评标已归属项目 B）
"""
import os
import time
import numpy as np
import pandas as pd

from data_loader import load_all, reload_prices
from rag import RAGRetriever
from llm import llm
import chem_normalize
import observability

DATA = load_all()

# RAG 相关性闸门：低于阈值视为“无据可答”，明确拒答而不硬答。
# 阈值可经环境变量调整，设为 0 可关闭对应闸门。
_RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.30"))
_RAG_MIN_OVERLAP = float(os.getenv("RAG_MIN_OVERLAP", "0.35"))

# ---- 构建 RAG 索引：QA + 政策法规 ----
_qa_docs = [{"text": f"{r['question']} {r['answer']}",
             "meta": {"type": "qa", "question": r["question"], "answer": r["answer"],
                      "category": r["category"]}} for _, r in DATA["qa"].iterrows()]
_policy_docs = [{"text": f"{r['title']} {r['summary']}",
                 "meta": {"type": "policy", "title": r["title"], "summary": r["summary"],
                          "category": r["category"],
                          "publisher": r["publisher"], "effective_date": r["effective_date"]}}
                for _, r in DATA["policies"].iterrows()]
_retriever = RAGRetriever(_qa_docs + _policy_docs)


# ---------------------------------------------------------------
# 1. 智能问答
# ---------------------------------------------------------------
_PRICE_WORDS = ["价格", "多少钱", "行情", "报价", "价位", "现价", "单价"]


_SORTED_MATERIALS = None


def _sorted_materials():
    """按名称长度降序的原料列表（缓存一次，避免每次请求重复排序）"""
    global _SORTED_MATERIALS
    if _SORTED_MATERIALS is None:
        _SORTED_MATERIALS = sorted(DATA["prices"]["material"].unique(),
                                   key=len, reverse=True)
    return _SORTED_MATERIALS


def _detect_price_material(question, history=None):
    """识别用户是否在问某原料的价格，返回原料名或 None

    判定规则（修复两处上下文污染）：
    1) 当前问题本身含价格词 → 优先在**当前问题**里找原料；找不到才回退到历史；
    2) 当前问题不含价格词时，只有「省略式追问」（问题里出现了原料名 +
       历史在聊价格）才算价格意图。

    原实现把 history 和 question 拼成一个串再按名称长度降序匹配，会导致：
      - 问「那甲醇呢」，历史里的「聚乙烯」把它压掉；
      - 问「危化品要什么资质」，只因历史聊过行情就被答成价格。
    返回值类型与所有调用方不变。
    """
    materials = _sorted_materials()
    hist = " ".join(history) if history else ""
    has_price_word = any(w in question for w in _PRICE_WORDS)

    if has_price_word:
        for m in materials:
            if m in question:
                return m
        for m in materials:
            if m in hist:          # 只说「多少钱一吨」时靠历史补全原料
                return m
        return None

    if hist and any(w in hist for w in _PRICE_WORDS):
        for m in materials:
            if m in question:      # 省略式追问：「那甲醇呢」
                return m
    return None


def _query_price(material, days=30):
    """查某原料最新价格与近期趋势"""
    df = DATA["prices"]
    sub = df[df["material"] == material].sort_values("date").tail(days)
    if sub.empty:
        return None
    latest = sub.iloc[-1]
    prices = sub["price"].tolist()
    first = prices[0]
    change = round((prices[-1] - first) / first * 100, 2) if first else 0
    trend = "上涨" if change > 0 else ("下跌" if change < 0 else "平稳")
    return {"material": material, "price": round(float(latest["price"]), 2),
            "date": str(latest["date"]), "trend": trend, "change_pct": change}


def _infer_rag_filters(question):
    """根据问题领域推断分类元数据过滤条件，提升精准度（未命中时自动回退全库检索）。"""
    q = str(question or "")
    if any(w in q for w in ("危化品", "危险化学品", "易制毒", "MSDS", "msds", "重大危险源", "重大危", "泄漏", "罐区", "仓库")):
        return {"category": ["危化品管理", "化工法规", "化工规章", "安全法律", "法规"]}
    if any(w in q for w in ("评标", "综合评分", "最低投标价", "废标", "否决投标", "中标候选人")):
        return {"category": ["评标", "招投标法律", "招投标法规", "招投标规章"]}
    if any(w in q for w in ("质疑", "投诉", "异议", "行政复议", "行政诉讼")):
        return {"category": ["质疑投诉", "采购规章"]}
    return None


def _rag_search_observed(query, search_top_k, filters=None):
    t0 = time.time()
    hits = _retriever.search(query, top_k=search_top_k,
                             min_score=_RAG_MIN_SCORE,
                             min_overlap=_RAG_MIN_OVERLAP,
                             filters=filters)
    fallback_unfiltered = False
    if filters and not hits:
        hits = _retriever.search(query, top_k=search_top_k,
                                 min_score=_RAG_MIN_SCORE,
                                 min_overlap=_RAG_MIN_OVERLAP)
        fallback_unfiltered = True
    t1 = time.time()
    observability.record_span(
        "rag_retrieve",
        input_data={"query": query, "top_k": search_top_k,
                    "filters": filters,
                    "retrieval_mode": "hybrid_word_char_rrf",
                    "fallback_unfiltered": fallback_unfiltered,
                    "min_score": _RAG_MIN_SCORE, "min_overlap": _RAG_MIN_OVERLAP},
        output_data={
            "hit_count": len(hits),
            "hits": [{"type": d["meta"]["type"],
                      "category": d["meta"].get("category"),
                      "title": d["meta"].get("question") or d["meta"].get("title"),
                      "score": sc} for d, sc in hits],
        },
        start_time=t0,
        end_time=t1,
    )
    return hits


def _rag_retrieve_with_history(question, history, search_top_k):
    """优先用当前规范化问题检索（带元数据过滤）；未命中且有历史时再带上下文兜底。"""
    q_only = chem_normalize.normalize_for_rag(question)
    filters = _infer_rag_filters(q_only)
    hits = _rag_search_observed(q_only, search_top_k, filters=filters)
    if not hits and history:
        q_ctx = chem_normalize.normalize_for_rag(" ".join(str(h) for h in history[-2:]) + " " + question)
        hits = _rag_search_observed(q_ctx, search_top_k, filters=filters)
    return hits


def answer_question(question, history=None, top_k=3):
    # 1. 价格意图：问某原料价格 → 直接查数据
    material = _detect_price_material(question, history)
    if material:
        info = _query_price(material)
        if info:
            trend_word = "上涨" if info["change_pct"] > 0 else ("下跌" if info["change_pct"] < 0 else "平稳")
            answer = (f"{material}最新价格（{info['date']}）为 {info['price']} 元/吨，"
                      f"近30天呈{trend_word}趋势，累计变动 {info['change_pct']}%。")
            return {"answer": answer,
                    "sources": [{"type": "price", "title": f"{material}价格行情", "text": answer}],
                    "mode": "data"}

    # 2. RAG 检索（优先当前问题，未命中再带历史兜底）
    search_top_k = top_k
    if any(w in question for w in ("申请", "办理", "申领")):
        search_top_k = max(top_k, 6)
    hits = _rag_retrieve_with_history(question, history, search_top_k)
    if not hits:
        return {"answer": "抱歉，暂未在知识库中检索到相关内容，请换个问法试试。",
                "sources": [], "mode": "rule"}

    # 收集检索到的依据
    sources = []
    for doc, score in hits:
        m = doc["meta"]
        sources.append({"type": m["type"], "score": score,
                        "title": m.get("question") or m.get("title"),
                        "text": m.get("answer") or m.get("summary")})

    # 有 LLM 时用检索结果 + 问题生成回答
    ctx = "\n".join(f"【参考{i+1}】{s['text']}" for i, s in enumerate(sources))
    prompt = (f"你是化工原料采购招投标领域的智能助手。请基于以下参考资料回答用户问题，"
              f"回答要专业、简洁、准确。\n\n参考资料：\n{ctx}\n\n用户问题：{question}\n\n回答：")
    gen = llm.chat(prompt, system="你是化工原料采购与招投标领域的专业智能助手。")
    if gen:
        return {"answer": gen, "sources": sources, "mode": "llm"}
    # 兜底：优先返回信息量最大的问答原文（法规 summary 往往过短，不足以单独作答）
    qa_sources = [s for s in sources if s["type"] == "qa"]
    best = max(qa_sources, key=lambda s: (s.get("score") or 0.0, len(s["text"] or ""))) if qa_sources else sources[0]
    return {"answer": best["text"], "sources": sources, "mode": "rule"}


def stream_answer(question, history=None, top_k=3):
    """与 answer_question 同构的流式版本，产出 NDJSON 事件。"""
    material = _detect_price_material(question, history)
    if material:
        info = _query_price(material)
        if info:
            trend_word = "上涨" if info["change_pct"] > 0 else ("下跌" if info["change_pct"] < 0 else "平稳")
            answer = (f"{material}最新价格（{info['date']}）为 {info['price']} 元/吨，"
                      f"近30天呈{trend_word}趋势，累计变动 {info['change_pct']}%。")
            yield {"type": "answer", "answer": answer,
                   "sources": [{"type": "price", "title": f"{material}价格行情", "text": answer}],
                   "mode": "data"}
            return

    search_top_k = top_k
    if any(w in question for w in ("申请", "办理", "申领")):
        search_top_k = max(top_k, 6)
    hits = _rag_retrieve_with_history(question, history, search_top_k)
    if not hits:
        yield {"type": "answer",
               "answer": "抱歉，暂未在知识库中检索到相关内容，请换个问法试试。",
               "sources": [], "mode": "rule"}
        return

    sources = []
    for doc, score in hits:
        m = doc["meta"]
        sources.append({"type": m["type"], "score": score,
                        "title": m.get("question") or m.get("title"),
                        "text": m.get("answer") or m.get("summary")})

    ctx = "\n".join(f"【参考{i+1}】{s['text']}" for i, s in enumerate(sources))
    prompt = (f"你是化工原料采购招投标领域的智能助手。请基于以下参考资料回答用户问题，"
              f"回答要专业、简洁、准确。\n\n参考资料：\n{ctx}\n\n用户问题：{question}\n\n回答：")

    if llm.available():
        collected = []
        for delta in llm.stream_chat(prompt, system="你是化工原料采购与招投标领域的专业智能助手。"):
            if delta:
                collected.append(delta)
                yield {"type": "token", "text": delta}
        if collected:
            yield {"type": "answer", "answer": "".join(collected),
                   "sources": sources, "mode": "llm"}
            return

    qa_sources = [s for s in sources if s["type"] == "qa"]
    best = max(qa_sources, key=lambda s: (s.get("score") or 0.0, len(s["text"] or ""))) if qa_sources else sources[0]
    yield {"type": "answer", "answer": best["text"], "sources": sources, "mode": "rule"}


# ---------------------------------------------------------------
# 2. 价格预测（历史均价 + 线性回归趋势）
# ---------------------------------------------------------------
def _norm_spec(val):
    return str(val or "").strip().lower().replace("％", "%")


def predict_price(material, days=30, spec=None):
    if days is None or int(days) < 2:
        return {"material": material, "error": "预测回看天数至少需要 2 天"}
    safe_days = min(int(days), 365)
    df = DATA["prices"]
    sub = df[df["material"] == material].sort_values("date")
    if spec and str(spec).strip() and not sub.empty:
        req_norm = _norm_spec(spec)
        matched = sub[sub["spec"].astype(str).map(
            lambda s: req_norm == _norm_spec(s) or req_norm.rstrip("%") == _norm_spec(s).rstrip("%")
        )]
        if not matched.empty:
            sub = matched
    sub = sub.tail(safe_days)
    if sub.empty:
        return {"material": material, "error": "未找到该原料的价格数据"}
    prices = sub["price"].tolist()
    if len(prices) < 2:
        return {"material": material, "error": "有效历史报价不足 2 条，无法拟合趋势"}
    x = np.arange(len(prices))
    k, b = np.polyfit(x, prices, 1)  # 线性趋势
    trend = "上涨" if k > 0 else ("下跌" if k < 0 else "平稳")
    latest = prices[-1]
    predict_next = round(b + k * len(prices), 2)
    avg = round(float(np.mean(prices)), 2)
    change = round((latest - prices[0]) / prices[0] * 100, 2) if prices[0] else 0
    history = [{"date": d, "price": p} for d, p in
               zip(sub["date"].tolist(), [round(float(p), 2) for p in prices])]
    return {
        "material": material, "latest": round(latest, 2), "avg": avg,
        "trend": trend, "change_pct": change, "predict_next": predict_next,
        "history": history,
        "advice": f"近{days}天{material}价格呈{trend}趋势（累计{'+' if change >= 0 else ''}{change}%），"
                  f"最新价 {latest} 元，建议{'适时逢低采购' if trend == '下跌' else '关注库存、择机采购'}。"
    }


def refresh_price_cache(csv_path=None):
    """热刷新内存行情缓存，并同步清空 agents 与 router 的原料列表缓存。"""
    global _SORTED_MATERIALS
    summary = reload_prices(csv_path)
    _SORTED_MATERIALS = None
    try:
        import router as router_mod
        router_mod._SORTED_MATERIALS = None
        router_mod._DATA = None
    except Exception:
        pass
    return summary


def material_profile(material):
    """原料参数：规格 / 价格单位 / 市场 / 数据来源 / 最新价。未知原料返回 None。

    供 GET /api/materials/{material} 使用（项目 B 生成招标文件时调用）。
    """
    sub = DATA["prices"]
    sub = sub[sub["material"] == material].sort_values("date")
    if sub.empty:
        return None
    latest = sub.iloc[-1]
    change = latest["change_pct"]
    return {
        "material": material,
        "specs": sorted(sub["spec"].dropna().astype(str).unique().tolist()),
        "unit": str(latest["unit"]),
        "regions": sorted(sub["region"].dropna().astype(str).unique().tolist()),
        "sources": sorted(sub["source"].dropna().astype(str).unique().tolist()),
        "records": int(len(sub)),
        "latest_price": round(float(latest["price"]), 2),
        "latest_date": str(latest["date"]),
        "change_pct": None if pd.isna(change) else round(float(change), 2),
    }
