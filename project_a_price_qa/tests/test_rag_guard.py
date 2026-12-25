import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from rag import RAGRetriever


DOCS = [
    {"text": "甲醇最新价格行情元每吨", "meta": {"type": "price"}},
    {"text": "招标投标法对投标人数量要求", "meta": {"type": "policy"}},
    {"text": "聚合反应聚乙烯生产", "meta": {"type": "qa"}},
]


def test_low_overlap_rejected():
    retriever = RAGRetriever(DOCS)
    hits = retriever.search("稀土出口配额年度调整机制", top_k=3,
                            min_score=0.0, min_overlap=0.5)
    assert hits == []


def test_relevant_hit_kept():
    retriever = RAGRetriever(DOCS)
    hits = retriever.search("甲醇价格", top_k=3, min_overlap=0.3)
    assert hits and hits[0][0]["meta"]["type"] == "price"


def test_min_score_filters():
    retriever = RAGRetriever(DOCS)
    hits = retriever.search("甲醇价格", top_k=3, min_score=0.99)
    assert hits == []


def test_colloquial_stopwords_do_not_break_recall():
    import agents
    res = agents.answer_question("买化工原料一般有哪些招标采购方式？")
    assert res["sources"]
    assert "公开招标" in res["answer"]


def test_highest_score_qa_preferred_over_longest():
    import agents
    res = agents.answer_question("竞争性磋商和竞争性谈判有什么区别？")
    assert res["sources"]
    assert "综合评分法" in res["answer"] or "综合评审" in res["answer"]


def test_out_of_scope_queries_still_rejected():
    import agents
    for q in (
        "稀土出口配额的年度调整机制是什么？",
        "2026年欧盟碳边境调节机制CBAM对化肥的碳税怎么算？",
        "光刻胶核心单体进口关税税率是多少？",
    ):
        res = agents.answer_question(q)
        assert res["sources"] == []


def test_hybrid_char_bigram_recalls_unseen_typos():
    import agents
    r1 = agents.answer_question("履约保政金一般交多少？")
    assert r1["sources"]
    assert "10%" in r1["answer"] or "履约保证金" in r1["answer"]

    r2 = agents.answer_question("重大危显源是什么意思？")
    assert r2["sources"]
    assert "临界量" in r2["answer"]


def test_metadata_filter_restricts_category():
    retriever = RAGRetriever(DOCS)
    hits = retriever.search("招标投标法对投标人数量要求", top_k=3, filters={"type": "policy"})
    assert hits and all(d["meta"]["type"] == "policy" for d, _ in hits)

    hits_empty = retriever.search("招标投标法对投标人数量要求", top_k=3, filters={"type": "qa"})
    assert all(d["meta"]["type"] == "qa" for d, _ in hits_empty)
