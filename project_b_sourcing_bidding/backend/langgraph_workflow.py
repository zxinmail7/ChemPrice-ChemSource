# -*- coding: utf-8 -*-
"""项目 B 最小 LangGraph StateGraph 对照编排模块（独立可选，不改动既有 agent_engine.py）。

状态流转闭环：
  sourcing_node（寻源）
    → compliance_node（危化品与资质合规预检）
    → tender_node（标书初稿生成）
    → reflection_node（合规自检：未通过且重试次数 < max_retries 时回炉至 tender_node）
    → END

说明：
  - 若环境已安装 langgraph，自动使用 langgraph.graph.StateGraph 编译执行；
  - 若离线环境暂未安装 langgraph，自动降级为同构轻量状态图执行器（backend="fallback_graph"），
    确保 --dry-run 与单元测试可离线跑通。

用法：
  python backend/langgraph_workflow.py --dry-run
"""
import argparse
import os
import sys
from typing import Any, Dict, List, TypedDict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agent_planner  # noqa: E402
import agent_reflector  # noqa: E402
import agent_tools  # noqa: E402
from engine_handlers import _enhance_tender_document  # noqa: E402

try:
    from langgraph.graph import END, StateGraph  # type: ignore
    HAS_LANGGRAPH = True
except ImportError:
    HAS_LANGGRAPH = False
    END = "__end__"
    StateGraph = None


class ProcurementState(TypedDict, total=False):
    query: str
    material: str
    params: Dict[str, Any]
    suppliers: List[Dict[str, Any]]
    market: Dict[str, Any]
    tender_history: Dict[str, Any]
    compliance_notes: List[str]
    document: str
    reflection: Dict[str, Any]
    retries: int
    max_retries: int
    trace_nodes: List[str]


def sourcing_node(state: ProcurementState) -> ProcurementState:
    _, plan, _ = agent_planner.make_plan(state["query"])
    ext = plan["extracted_params"]
    mat = (ext.get("material") or "").strip()
    notes = list(state.get("compliance_notes") or [])
    if not mat:
        notes.append("未识别到具体化工原料名称，跳过寻源与标书生成（避免静默代入默认原料）")
        return {
            **state,
            "material": "",
            "params": ext,
            "suppliers": [],
            "compliance_notes": notes,
            "market": {},
            "tender_history": {},
            "trace_nodes": list(state.get("trace_nodes") or []) + ["sourcing_node"],
        }

    sres = agent_tools.search_suppliers_filtered(
        mat,
        top_k=ext.get("top_k", 5),
        province=ext.get("province"),
        qualification=ext.get("qualification"),
        min_credit=ext.get("min_credit"),
    )
    suppliers = sres.get("suppliers") or []
    qual = ext.get("qualification")
    if not suppliers and sres.get("unfiltered_count", 0) > 0:
        hazmat = agent_reflector._is_hazmat(mat)
        # 资质防绕过：危化品放宽检索时强制使用「危险化学品经营许可证」，禁止被 ISO9001 等非危化资质替代
        relax_qual = "危险化学品经营许可证" if hazmat else qual
        is_statutory = hazmat or bool(
            relax_qual and any(k in relax_qual for k in ("危化", "危险化学品", "安全", "安许"))
        )
        if relax_qual:
            relaxed = agent_tools.search_suppliers_filtered(
                mat, top_k=ext.get("top_k", 5), qualification=relax_qual
            )
            suppliers = relaxed.get("suppliers") or []
            if suppliers:
                notes.append(
                    f"寻源放宽：已保留法定资质「{relax_qual}」仅放宽地区/信用，返回「{mat}」持证供应商 {len(suppliers)} 家"
                )
            elif is_statutory:
                notes.append(f"合规红线：「{mat}」全库无持有「{relax_qual}」供应商，拒绝放宽法定资质")
        elif not is_statutory:
            relaxed = agent_tools.search_suppliers_filtered(mat, top_k=ext.get("top_k", 5))
            suppliers = relaxed.get("suppliers") or []
            notes.append(f"寻源放宽：原地区条件命中 0 家，已放宽返回「{mat}」候补供应商 {len(suppliers)} 家")

    mres = agent_tools.get_market_with_fallback(mat, 30)
    hist = mres.get("local_reference") or agent_tools.lookup_tender_history(mat, limit=5)
    return {
        **state,
        "material": mat,
        "params": ext,
        "suppliers": suppliers,
        "compliance_notes": notes,
        "market": mres,
        "tender_history": hist,
        "trace_nodes": list(state.get("trace_nodes") or []) + ["sourcing_node"],
    }


def compliance_node(state: ProcurementState) -> ProcurementState:
    mat = (state.get("material") or "").strip()
    notes = list(state.get("compliance_notes") or [])
    if not mat:
        notes.append("缺少明确采购原料，无法执行危化品合规核验")
    elif agent_reflector._is_hazmat(mat):
        notes.append(f"危化品预检：「{mat}」须在标书中要求危险化学品经营许可证、MSDS/SDS 与危货道路运输资质")
        if agent_reflector._is_precursor(mat):
            notes.append(f"易制毒预检：「{mat}」须同步办理易制毒化学品购买与运输备案证明")
    else:
        notes.append(f"常规化工品预检：「{mat}」须提供营业执照与近三年供货业绩")
    return {
        **state,
        "compliance_notes": notes,
        "trace_nodes": list(state.get("trace_nodes") or []) + ["compliance_node"],
    }


def tender_node(state: ProcurementState) -> ProcurementState:
    ext = state.get("params") or {}
    mat = (state.get("material") or "").strip()
    if not mat:
        return {
            **state,
            "document": "",
            "trace_nodes": list(state.get("trace_nodes") or []) + ["tender_node"],
        }

    # 若属于 Reflection 回炉修订，基于上一轮修正稿继续补充未解决项，而非丢弃重来
    existing_doc = (state.get("document") or "").strip()
    if int(state.get("retries") or 0) > 0 and existing_doc:
        unfixed = [
            i.get("message")
            for i in ((state.get("reflection") or {}).get("issues") or [])
            if not i.get("auto_fixed") and i.get("message")
        ]
        doc = existing_doc
        if unfixed and "### 复核补充说明" not in doc:
            doc += "\n### 复核补充说明（回炉修订）\n" + "\n".join(f"- {m}" for m in unfixed) + "\n"
    else:
        draft = agent_tools.generate_tender_draft({
            "material": mat,
            "quantity": str(ext.get("quantity") or "100"),
            "unit": str(ext.get("unit") or "吨"),
            "purchaser": str(ext.get("purchaser") or "XX化工有限公司"),
            "budget": str(ext.get("budget") or ""),
            "method": str(ext.get("method") or "公开招标"),
            "deadline": str(ext.get("deadline") or "20"),
        })
        doc = _enhance_tender_document(
            draft.get("document", ""),
            ext,
            state.get("market"),
            state.get("tender_history"),
        )
    return {
        **state,
        "document": doc,
        "trace_nodes": list(state.get("trace_nodes") or []) + ["tender_node"],
    }


def reflection_node(state: ProcurementState) -> ProcurementState:
    plan = {"task_type": "sourcing_and_tender", "extracted_params": state.get("params") or {}}
    result = {
        "suppliers": state.get("suppliers"),
        "market": state.get("market"),
        "tender_history": state.get("tender_history"),
        "document": state.get("document"),
        "evaluation": None,
    }
    refl, updated = agent_reflector.reflect(plan, [], result, [], mode="rule_fallback")
    retries = int(state.get("retries") or 0)
    if not refl.get("passed"):
        retries += 1
    return {
        **state,
        "document": updated.get("document") or state.get("document") or "",
        "reflection": refl,
        "retries": retries,
        "trace_nodes": list(state.get("trace_nodes") or []) + ["reflection_node"],
    }


def _route_after_reflection(state: ProcurementState) -> str:
    refl = state.get("reflection") or {}
    if refl.get("passed", True):
        return END
    if int(state.get("retries") or 0) <= int(state.get("max_retries") or 2):
        return "tender_node"
    return END


def run_workflow(query: str, max_retries: int = 2) -> Dict[str, Any]:
    init_state: ProcurementState = {
        "query": query,
        "retries": 0,
        "max_retries": max_retries,
        "trace_nodes": [],
    }
    if HAS_LANGGRAPH:
        graph = StateGraph(ProcurementState)
        graph.add_node("sourcing_node", sourcing_node)
        graph.add_node("compliance_node", compliance_node)
        graph.add_node("tender_node", tender_node)
        graph.add_node("reflection_node", reflection_node)
        graph.set_entry_point("sourcing_node")
        graph.add_edge("sourcing_node", "compliance_node")
        graph.add_edge("compliance_node", "tender_node")
        graph.add_edge("tender_node", "reflection_node")
        graph.add_conditional_edges("reflection_node", _route_after_reflection, {
            "tender_node": "tender_node",
            END: END,
        })
        app = graph.compile()
        final_state = app.invoke(init_state)
        backend = "langgraph"
    else:
        state = sourcing_node(init_state)
        state = compliance_node(state)
        while True:
            state = tender_node(state)
            state = reflection_node(state)
            nxt = _route_after_reflection(state)
            if nxt == END:
                break
        final_state = state
        backend = "fallback_graph"

    return {
        "backend": backend,
        "langgraph_installed": HAS_LANGGRAPH,
        "material": final_state.get("material"),
        "supplier_count": len(final_state.get("suppliers") or []),
        "compliance_notes": final_state.get("compliance_notes") or [],
        "reflection_passed": (final_state.get("reflection") or {}).get("passed"),
        "retries": final_state.get("retries", 0),
        "trace_nodes": final_state.get("trace_nodes") or [],
        "doc_length": len(final_state.get("document") or ""),
    }


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="项目 B LangGraph 状态图对照编排 Dry-run")
    ap.add_argument("--query", default="找华东有危化证的甲醇供应商并起草200吨公开招标文件")
    ap.add_argument("--dry-run", action="store_true", help="离线演练模式")
    args = ap.parse_args()
    out = run_workflow(args.query)
    print(f"[OK] backend={out['backend']} (langgraph_installed={out['langgraph_installed']})")
    print(f"  material={out['material']} | suppliers={out['supplier_count']} | doc_length={out['doc_length']}")
    print(f"  reflection_passed={out['reflection_passed']} | retries={out['retries']}")
    print(f"  trace_nodes={' -> '.join(out['trace_nodes'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
