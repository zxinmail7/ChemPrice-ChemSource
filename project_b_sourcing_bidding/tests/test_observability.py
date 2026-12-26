# -*- coding: utf-8 -*-
"""全链路可观测性（Langfuse + 本地 JSONL 自动降级）离线单元测试。"""
import glob
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import agent_engine   # noqa: E402
import llm_client     # noqa: E402
import observability  # noqa: E402
import price_client   # noqa: E402


@pytest.fixture(autouse=True)
def isolate_obs(monkeypatch, tmp_path):
    monkeypatch.setenv("OBSERVABILITY_DIR", str(tmp_path))
    monkeypatch.setenv("LANGFUSE_ENABLED", "1")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setattr(price_client, "BASE_URL", "")
    return tmp_path


def _read_obs_records(tmp_path):
    files = sorted(glob.glob(os.path.join(str(tmp_path), "observability-*.jsonl")))
    assert len(files) >= 1
    rows = []
    for p in files:
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rows.append(json.loads(line))
    return rows


def test_observability_status_hides_secret(monkeypatch):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-demo")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-top-secret")
    st = observability.status()
    assert st["enabled"] is True
    assert st["langfuse_configured"] is True
    assert "sk-lf-top-secret" not in json.dumps(st)
    assert "secret_key" not in st


def test_local_fallback_trace_records_agent_nodes_and_io(tmp_path):
    res = agent_engine.run("帮我找华东地区有危化证的甲醇供应商，并起草一份100吨公开招标书")
    assert res["ok"] is True

    rows = _read_obs_records(tmp_path)
    rec = rows[-1]
    assert rec["backend"] == "local_fallback"
    assert rec["duration_ms"] >= 0
    node_names = [n["name"] for n in rec["nodes"]]
    assert "plan" in node_names
    assert "reflection" in node_names
    assert any(n.startswith("solve:") for n in node_names)

    # 工具入参、出参和耗时均完整记录
    solve_nodes = [n for n in rec["nodes"] if n["name"].startswith("solve:")]
    assert all("input" in n and "output" in n and n["duration_ms"] is not None for n in solve_nodes)


def test_llm_generation_tracks_prompt_and_tokens(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_API_KEY", "test-key")

    def fake_post(url, headers, payload, timeout):
        sys_msg = payload["messages"][0]["content"]
        if "Plan-and-Solve" in sys_msg:
            content = json.dumps({
                "goal": "生成甲醇招标文件",
                "task_type": "tender",
                "extracted_params": {"material": "甲醇", "quantity": "100"},
                "outline": ["一、项目概况", "二、资格要求"],
            }, ensure_ascii=False)
        elif "个性化或非标要求" in sys_msg:
            content = "NONE"
        elif "资深化工采购与供应链合规顾问" in sys_msg:
            content = "- **标书建议**：已完成 100 吨甲醇公开招标初稿，请核定预算与危化资质条款。"
        else:
            content = json.dumps({"extra_issues": [], "review_note": "ok"}, ensure_ascii=False)
        return 200, {
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 35, "total_tokens": 155},
        }

    monkeypatch.setattr(llm_client, "_post_chat", fake_post)
    res = agent_engine.run("起草一份100吨甲醇公开招标书")
    assert res["ok"] is True

    rows = _read_obs_records(tmp_path)
    rec = rows[-1]
    # 完整 4 阶段 LLM 链路：Plan + 定制标书条款检查 + Reflection 语义复核 + 综合采购分析
    assert rec["tokens"]["prompt_tokens"] == 480
    assert rec["tokens"]["completion_tokens"] == 140
    assert rec["tokens"]["total_tokens"] == 620

    gen_nodes = [n for n in rec["nodes"] if n["type"] == "generation"]
    assert len(gen_nodes) == 4
    assert isinstance(gen_nodes[0]["input"], list) and len(gen_nodes[0]["input"]) == 2
    assert gen_nodes[0]["output"] is not None


def test_rag_retrieve_span_recording(tmp_path):
    sess = observability.start_trace("rag_test", input_data={"query": "甲醇闪点"})
    observability.record_rag_span(
        query="甲醇闪点与储运要求",
        filters={"material": "甲醇", "doc_type": "MSDS"},
        docs=[{"id": "kb_1", "title": "甲醇MSDS", "material": "甲醇", "doc_type": "MSDS"}],
        duration_ms=8.5,
    )
    sess.finish(output={"answer": "闭杯闪点约11℃"})

    rows = _read_obs_records(tmp_path)
    rec = rows[-1]
    rag_nodes = [n for n in rec["nodes"] if n["type"] == "rag_retrieve"]
    assert len(rag_nodes) == 1
    assert rag_nodes[0]["input"]["filters"] == {"material": "甲醇", "doc_type": "MSDS"}
    assert rag_nodes[0]["output"]["doc_count"] == 1
    assert rag_nodes[0]["duration_ms"] == 8.5


def test_langfuse_sdk_success_reports_remote(monkeypatch, tmp_path):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")

    calls = {"trace": 0, "span": 0, "update": 0, "flush": 0}

    class FakeTrace:
        def span(self, **kwargs):
            calls["span"] += 1

        def generation(self, **kwargs):
            pass

        def update(self, **kwargs):
            calls["update"] += 1

    class FakeLangfuse:
        def trace(self, **kwargs):
            calls["trace"] += 1
            return FakeTrace()

        def flush(self):
            calls["flush"] += 1

    monkeypatch.setattr(observability, "_create_langfuse_client", lambda cfg: FakeLangfuse())
    res = agent_engine.run("推荐甲醇供应商")
    assert res["ok"] is True
    assert calls["trace"] == 1
    assert calls["span"] >= 3
    assert calls["update"] == 1
    assert calls["flush"] == 1

    rows = _read_obs_records(tmp_path)
    assert rows[-1]["backend"] == "langfuse"


def test_langfuse_sdk_failure_never_breaks_agent(monkeypatch, tmp_path):
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")

    def boom_client(cfg):
        raise RuntimeError("langfuse unreachable")

    monkeypatch.setattr(observability, "_create_langfuse_client", boom_client)
    res = agent_engine.run("推荐甲醇供应商")
    assert res["ok"] is True
    rows = _read_obs_records(tmp_path)
    assert rows[-1]["backend"] == "local_fallback"


def test_rag_retriever_filters_numeric_only_false_positive():
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    scripts_dir = os.path.join(root, "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import eval_rag_agent  # noqa: E402

    with open(os.path.join(root, "data", "rag_sample_kb.json"), encoding="utf-8") as f:
        kb_chunks = json.load(f)["chunks"]

    # RAG16 仅撞中 "30%" 数值关键词时应被过滤为 []
    docs_unans = eval_rag_agent._retrieve_chunks(
        "公司制度是不是规定单笔采购超过 500 万元必须董事会全票签字并先付 30% 预付款？",
        kb_chunks,
        filters={},
    )
    assert docs_unans == []

    # RAG04 具备“综合评分法 / 价格分 / 商务分”等强业务关键词时仍应稳定召回 kb_09
    docs_ans = eval_rag_agent._retrieve_chunks(
        "综合评分法里价格分和商务分各占多少权重？报价价差超过多少要核查？",
        kb_chunks,
        filters={"doc_type": "policy"},
    )
    assert docs_ans and docs_ans[0]["id"] == "kb_09"

