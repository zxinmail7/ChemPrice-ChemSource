# -*- coding: utf-8 -*-
"""RAG 检索模块：词级 TF-IDF + 字符 Bigram/Skipgram 混合检索（RRF 融合）+ 元数据过滤"""
import math
from collections import Counter

try:
    import jieba
    _HAS_JIEBA = True
except ImportError:
    _HAS_JIEBA = False

_STOPWORDS = {
    "？", "?", "！", "!", "。", "，", ",", "、", "：", ":", "；", ";",
    "（", "）", "(", ")", '"', "'", "“", "”", "‘", "’", "-",
    "的", "了", "吗", "呢", "啊", "吧", "呀", "么", "什么", "啥", "哪些", "哪",
    "一般", "通常", "怎么", "如何", "怎样", "有", "是", "在", "可以", "能",
    "买", "卖", "里", "中", "和", "与", "或", "及", "对", "把", "被", "给",
    "让", "请", "请问", "一下", "下", "分别", "到底", "大概", "指", "需要",
    "意思", "多少", "人", "还", "吗",
}


def tokenize(text):
    """词级分词：优先 jieba，无则中文 bigram 兜底；过滤口语虚词与标点"""
    text = str(text)
    if _HAS_JIEBA:
        raw = [t.strip() for t in jieba.cut(text) if t.strip()]
    else:
        raw = []
        chars = [c for c in text if not c.isspace()]
        for i in range(len(chars)):
            if i + 1 < len(chars):
                raw.append(chars[i] + chars[i + 1])
            else:
                raw.append(chars[i])
    filtered = [t for t in raw if t not in _STOPWORDS]
    return filtered or raw


def _char_ngrams(text):
    """字符级 2-gram + 跳字 1-gram（容忍词典外生僻错别字，如 保政金↔保证金 / 危显源↔危险源）"""
    word_tokens = tokenize(text)
    joined = "".join(t for t in word_tokens if t not in _STOPWORDS)
    chars = [c for c in joined if not c.isspace()]
    if not chars:
        chars = [c for c in str(text) if not c.isspace() and c not in _STOPWORDS]
    if len(chars) <= 1:
        return chars
    grams = []
    for i in range(len(chars) - 1):
        grams.append(chars[i] + chars[i + 1])
    for i in range(len(chars) - 2):
        grams.append(chars[i] + "|" + chars[i + 2])
    return grams


def _meta_matches(meta, filters):
    if not filters:
        return True
    for k, want in filters.items():
        val = meta.get(k)
        if isinstance(want, (list, tuple, set)):
            if val not in want:
                return False
        elif val != want:
            return False
    return True


class RAGRetriever:
    """混合检索器：词级 TF-IDF + 字符级 Bigram/Skipgram + RRF 融合 + 元数据过滤"""

    def __init__(self, docs):
        # docs: list of {"text": str, "meta": dict}
        self.docs = docs
        self.idf = {}
        self.doc_vectors = []
        self.doc_tokens = []
        self.char_idf = {}
        self.doc_char_vectors = []
        self.doc_char_tokens = []
        self._build_index()

    def _build_index(self):
        n = max(len(self.docs), 1)

        # 1. 词级 TF-IDF 索引
        self.doc_tokens = [tokenize(d["text"]) for d in self.docs]
        df = Counter()
        for tokens in self.doc_tokens:
            df.update(set(tokens))
        self.idf = {w: math.log((n + 1) / (df[w] + 1)) + 1 for w in df}
        self.doc_vectors = [
            {w: (c / max(len(tokens), 1)) * self.idf[w] for w, c in Counter(tokens).items()}
            for tokens in self.doc_tokens
        ]

        # 2. 字符级 2-gram + 跳字 2-gram 索引
        self.doc_char_tokens = [_char_ngrams(d["text"]) for d in self.docs]
        cdf = Counter()
        for ctokens in self.doc_char_tokens:
            cdf.update(set(ctokens))
        self.char_idf = {w: math.log((n + 1) / (cdf[w] + 1)) + 1 for w in cdf}
        self.doc_char_vectors = [
            {w: (c / max(len(ctokens), 1)) * self.char_idf[w] for w, c in Counter(ctokens).items()}
            for ctokens in self.doc_char_tokens
        ]

    @staticmethod
    def _cosine(a, b):
        common = set(a) & set(b)
        if not common:
            return 0.0
        num = sum(a[w] * b[w] for w in common)
        na = math.sqrt(sum(v * v for v in a.values()))
        nb = math.sqrt(sum(v * v for v in b.values()))
        if not na or not nb:
            return 0.0
        return num / (na * nb)

    def search(self, query, top_k=3, min_score=0.0, min_overlap=0.0, filters=None):
        q_tokens = tokenize(query)
        q_set = set(q_tokens)
        qvec = {
            w: (c / max(len(q_tokens), 1)) * self.idf.get(w, 0.0)
            for w, c in Counter(q_tokens).items()
        }

        q_ctokens = _char_ngrams(query)
        q_cset = set(q_ctokens)
        q_cvec = {
            w: (c / max(len(q_ctokens), 1)) * self.char_idf.get(w, 0.0)
            for w, c in Counter(q_ctokens).items()
        }

        candidates = []
        for i, doc in enumerate(self.docs):
            if not _meta_matches(doc.get("meta") or {}, filters):
                continue
            s_word = self._cosine(qvec, self.doc_vectors[i])
            s_char = self._cosine(q_cvec, self.doc_char_vectors[i])
            if s_word <= 0 and s_char <= 0:
                continue
            if min_overlap:
                ov_word = len(q_set & set(self.doc_tokens[i])) / max(len(q_set), 1)
                # 仅相邻 2-gram 参与 overlap 统计（不含跳字），防止随机单字误触发
                adj_q = {g for g in q_cset if "|" not in g}
                adj_d = {g for g in self.doc_char_tokens[i] if "|" not in g}
                ov_char = len(adj_q & adj_d) / max(len(adj_q), 1) if adj_q else 0.0
                if max(ov_word, ov_char) < min_overlap:
                    continue
            candidates.append((i, s_word, s_char))

        if not candidates:
            return []

        word_rank = {
            i: rank for rank, (i, sw, _) in enumerate(
                sorted([c for c in candidates if c[1] > 0], key=lambda x: x[1], reverse=True), start=1
            )
        }
        char_rank = {
            i: rank for rank, (i, _, sc) in enumerate(
                sorted([c for c in candidates if c[2] > 0], key=lambda x: x[2], reverse=True), start=1
            )
        }
        max_rrf = 2.0 / 21.0

        scored = []
        for i, s_word, s_char in candidates:
            rrf = (1.0 / (20 + word_rank[i]) if i in word_rank else 0.0) + (
                1.0 / (20 + char_rank[i]) if i in char_rank else 0.0
            )
            rrf_norm = rrf / max_rrf
            hybrid = min(1.0, 0.55 * s_word + 0.35 * s_char + 0.10 * rrf_norm)
            if min_score and hybrid < min_score:
                continue
            scored.append((hybrid, i))

        scored.sort(reverse=True, key=lambda x: x[0])
        return [(self.docs[i], round(s, 4)) for s, i in scored[:top_k]]
