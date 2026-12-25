# -*- coding: utf-8 -*-
"""项目 B (8020) -> 项目 A (8010) 跨服务真实 HTTP 联调验收脚本。

用法：
  python scripts/verify_b_to_a.py
  python scripts/verify_b_to_a.py --project-a http://127.0.0.1:8010 --project-b http://127.0.0.1:8020 --out docs/b_to_a_integration_report.md
"""
import argparse
import glob
import json
import os
import sys
import time
from datetime import datetime
from urllib.parse import quote

import httpx

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(BASE_DIR)


def _parse_sse(text):
    """解析 SSE 文本流为 (event_name, parsed_data) 列表。"""
    events = []
    cur_event = None
    cur_data = []
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r")
        if not line:
            if cur_event and cur_data:
                raw_json = "\n".join(cur_data)
                try:
                    events.append((cur_event, json.loads(raw_json)))
                except json.JSONDecodeError:
                    events.append((cur_event, raw_json))
            cur_event = None
            cur_data = []
        elif line.startswith("event:"):
            cur_event = line[len("event:"):].strip()
        elif line.startswith("data:"):
            cur_data.append(line[len("data:"):].strip())
    if cur_event and cur_data:
        raw_json = "\n".join(cur_data)
        try:
            events.append((cur_event, json.loads(raw_json)))
        except json.JSONDecodeError:
            events.append((cur_event, raw_json))
    return events


def _run_check(results, name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn()
        ms = round((time.perf_counter() - t0) * 1000, 2)
        results.append({"name": name, "passed": True, "ms": ms, "detail": detail})
        print(f"  [PASS] {name:<28} {ms:>7.2f} ms | {detail}")
    except Exception as exc:  # noqa: BLE001
        ms = round((time.perf_counter() - t0) * 1000, 2)
        results.append({"name": name, "passed": False, "ms": ms, "detail": f"{type(exc).__name__}: {exc}"})
        print(f"  [FAIL] {name:<28} {ms:>7.2f} ms | {type(exc).__name__}: {exc}")


def run_verification(project_a, project_b, material, out_path):
    a_url = project_a.rstrip("/")
    b_url = project_b.rstrip("/")
    started_epoch = time.time() - 0.5
    results = []
    meta = {
        "a_url": a_url,
        "b_url": b_url,
        "material": material,
        "a_materials_count": 0,
        "latest_price": None,
        "predict_next": None,
        "unit": "",
        "trace_hits": [],
    }

    with httpx.Client(timeout=30.0, trust_env=False) as client:
        # 1. 项目 A 健康与 3 个被调核心接口直连探活
        def check_1():
            r_root = client.get(f"{a_url}/")
            assert r_root.status_code == 200, f"A / returned {r_root.status_code}"

            r_mats = client.get(f"{a_url}/api/materials")
            assert r_mats.status_code == 200, f"A /api/materials returned {r_mats.status_code}"
            mats = (r_mats.json() or {}).get("materials")
            assert isinstance(mats, list) and len(mats) > 0, "A /api/materials empty"
            assert material in mats, f"{material} not in A materials"
            meta["a_materials"] = mats
            meta["a_materials_count"] = len(mats)

            r_prof = client.get(f"{a_url}/api/materials/{quote(material)}")
            assert r_prof.status_code == 200, f"A profile returned {r_prof.status_code}"
            prof = r_prof.json()
            assert "latest_price" in prof, "A profile missing latest_price"
            meta["latest_price"] = prof.get("latest_price")
            meta["unit"] = prof.get("unit") or "元/吨"

            r_pred = client.post(
                f"{a_url}/api/tools/predict_price",
                json={"material": material, "days": 30},
            )
            assert r_pred.status_code == 200, f"A predict_price returned {r_pred.status_code}"
            pred_body = r_pred.json()
            assert pred_body.get("ok") is True and isinstance(pred_body.get("data"), dict), "A predict_price bad body"
            meta["predict_next"] = pred_body["data"].get("predict_next")
            return (
                f"A 原料={len(mats)} 种；{material}最新价={meta['latest_price']} "
                f"下期预测={meta['predict_next']} {meta['unit']}"
            )

        _run_check(results, "1.项目A直连探活(3接口)", check_1)

        # 2. 项目 B 服务、状态接口与前端页面
        def check_2():
            r_root = client.get(f"{b_url}/")
            assert r_root.status_code == 200, f"B / returned {r_root.status_code}"

            r_st = client.get(f"{b_url}/api/agent/status")
            assert r_st.status_code == 200, f"B /api/agent/status returned {r_st.status_code}"
            st = r_st.json()
            assert st.get("project_a_configured") is True, f"project_a_configured={st.get('project_a_configured')}"

            r_app = client.get(f"{b_url}/app/")
            assert r_app.status_code == 200, f"B /app/ returned {r_app.status_code}"
            return f"B 在线(HTTP 200)，project_a_configured=True，/app 前端可访问"

        _run_check(results, "2.项目B状态与/app前端", check_2)

        # 3. B -> A 原料清单联动一致性
        def check_3():
            r_b = client.get(f"{b_url}/api/materials")
            assert r_b.status_code == 200, f"B /api/materials returned {r_b.status_code}"
            b_mats = (r_b.json() or {}).get("materials")
            a_mats = meta.get("a_materials") or []
            assert b_mats == a_mats, f"B materials({len(b_mats or [])}) != A materials({len(a_mats)})"
            return f"B 与 A 返回完全一致的 {len(b_mats)} 种原料列表"

        _run_check(results, "3.B→A原料清单联动", check_3)

        # 4. B -> A 行情与预测双接口联动
        def check_4():
            r = client.get(f"{b_url}/api/market/{quote(material)}?days=30")
            assert r.status_code == 200, f"B /api/market returned {r.status_code}"
            body = r.json()
            expected_keys = {"material", "available", "source", "profile", "forecast", "fetched_at", "error"}
            assert set(body.keys()) == expected_keys, f"keys mismatch: {set(body.keys())}"
            assert body["available"] is True and body["source"] == "project_a", f"body={body}"
            assert isinstance(body["profile"], dict) and isinstance(body["forecast"], dict)
            assert body["error"] is None
            return f"source=project_a, predict_next={body['forecast'].get('predict_next')}"

        _run_check(results, "4.B→A实时行情与预测", check_4)

        # 5. B -> A 未知原料 404 优雅降级
        def check_5():
            r = client.get(f"{b_url}/api/market/{quote('不存在的火星原料')}")
            assert r.status_code == 200, f"expected 200 graceful fallback, got {r.status_code}"
            body = r.json()
            assert body["available"] is False and body["source"] == "none"
            assert body["error"] == "unknown_material", f"error={body.get('error')}"
            return "HTTP 200 安全降级，error=unknown_material"

        _run_check(results, "5.未知原料404优雅降级", check_5)

        # 6. 一期标书生成融入项目 A 实时行情
        def check_6():
            r = client.post(
                f"{b_url}/api/tender/generate",
                json={"material": material, "quantity": "100", "unit": "吨"},
            )
            assert r.status_code == 200, f"B /api/tender/generate returned {r.status_code}"
            body = r.json()
            doc = body.get("document") or ""
            assert "## 七、行情参考" in doc and "来自行情分析服务" in doc, "tender doc missing live market section"
            return "一期标书已写入「七、行情参考」及实时预测价"

        _run_check(results, "6.一期标书带实时行情", check_6)

        # 7. 二期 Agent 同步行情任务
        def check_7():
            r = client.post(
                f"{b_url}/api/agent/run",
                json={"query": f"查询{material}近期行情走势和历史采购均价"},
            )
            assert r.status_code == 200
            body = r.json()
            assert body.get("ok") is True and body.get("task_type") == "market"
            res = body.get("result") or {}
            mkt = res.get("market") or {}
            hist = res.get("tender_history") or {}
            assert mkt.get("available") is True and mkt.get("source") == "project_a"
            assert hist.get("found") is True
            return f"task_type=market, source=project_a, history_count={hist.get('record_count')}"

        _run_check(results, "7.二期Agent同步行情任务", check_7)

        # 8. 二期 Agent 同步复合长任务
        def check_8():
            r = client.post(
                f"{b_url}/api/agent/run",
                json={"query": f"帮我找华东地区有危化证的{material}供应商，并起草一份100吨公开招标书"},
            )
            assert r.status_code == 200
            body = r.json()
            assert body.get("ok") is True and body.get("task_type") == "sourcing_and_tender"
            res = body.get("result") or {}
            mkt = res.get("market") or {}
            doc = res.get("document") or ""
            refl = body.get("reflection") or {}
            assert mkt.get("available") is True and mkt.get("source") == "project_a"
            for kw in ("招标公告", "MSDS", "验收"):
                assert kw in doc, f"missing '{kw}' in composite doc"
            assert "passed" in refl and isinstance(refl.get("checked_items"), list)
            return f"task_type=sourcing_and_tender, suppliers={len(res.get('suppliers') or [])}, source=project_a"

        _run_check(results, "8.二期Agent复合长任务", check_8)

        # 9. 二期 Agent SSE 流式联调 + trace_log 落盘核验
        def check_9():
            r = client.post(
                f"{b_url}/api/agent/stream",
                json={"query": f"为江苏恒力石化有限公司起草一份100吨{material}公开招标书"},
            )
            assert r.status_code == 200
            events = _parse_sse(r.text)
            ev_names = [e[0] for e in events]
            assert ev_names[0] == "plan" and ev_names[-1] == "final", f"events={ev_names}"
            for req_ev in ("step_start", "step_end", "reflection"):
                assert req_ev in ev_names, f"missing SSE event {req_ev}"
            final_payload = events[-1][1]
            mkt = (final_payload.get("result") or {}).get("market") or {}
            assert mkt.get("available") is True and mkt.get("source") == "project_a"

            # 等待非阻塞 trace_log 刷盘
            time.sleep(0.8)
            r_stats = client.get(f"{b_url}/api/trace/stats")
            assert r_stats.status_code == 200
            stats = r_stats.json()

            trace_dir = os.path.join(ROOT, "data", "trace")
            files = sorted(glob.glob(os.path.join(trace_dir, "agent_trace-*.jsonl")))
            assert files, f"no agent_trace-*.jsonl in {trace_dir}"
            rows = []
            with open(files[-1], encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    obj = json.loads(line)
                    if float(obj.get("epoch") or 0) >= started_epoch:
                        rows.append(obj)

            pa_rows = [row for row in rows if str(row.get("endpoint") or "").startswith("project_a:") and row.get("status") == 200]
            endpoints_hit = sorted({row["endpoint"] for row in pa_rows})
            assert "project_a:/api/materials" in endpoints_hit, f"missing /api/materials trace in {endpoints_hit}"
            assert any(ep.startswith("project_a:/api/materials/") for ep in endpoints_hit), f"missing /api/materials/{{m}} trace in {endpoints_hit}"
            assert "project_a:/api/tools/predict_price" in endpoints_hit, f"missing /api/tools/predict_price trace in {endpoints_hit}"
            meta["trace_hits"] = endpoints_hit
            return f"SSE 事件 {len(events)} 条；留痕已核验 written={stats.get('written')}，命中 A 接口 3/3"

        _run_check(results, "9.SSE流式+跨服务留痕核验", check_9)

    passed_count = sum(1 for r in results if r["passed"])
    total_count = len(results)

    lines = [
        "# 项目 B (8020) → 项目 A (8010) 跨服务联调验收报告",
        "",
        f"- 验收时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 项目 A 地址：`{a_url}`（在线原料 {meta['a_materials_count']} 种）",
        f"- 项目 B 地址：`{b_url}`（前端入口 `{b_url}/app`）",
        f"- 实测标的：`{material}`（项目 A 最新价 {meta['latest_price']} {meta['unit']}，30 天预测价 {meta['predict_next']} {meta['unit']}）",
        f"- 联调结果：**{passed_count}/{total_count} 全部通过**" if passed_count == total_count else f"- 联调结果：**{passed_count}/{total_count} 通过（存在失败项）**",
        "",
        "## 逐项验收明细",
        "",
        "| 验收项 | 结果 | 耗时(ms) | 实测详情 |",
        "|---|---|---:|---|",
    ]
    for r in results:
        status_txt = "PASS" if r["passed"] else "FAIL"
        lines.append(f"| {r['name']} | {status_txt} | {r['ms']} | {r['detail']} |")

    if meta["trace_hits"]:
        lines.extend([
            "",
            "## 项目 B 本地留痕实测命中的项目 A 接口",
            "",
            *[f"- `{ep}` (HTTP 200)" for ep in meta["trace_hits"]],
        ])

    abs_out = out_path if os.path.isabs(out_path) else os.path.join(ROOT, out_path)
    os.makedirs(os.path.dirname(abs_out), exist_ok=True)
    with open(abs_out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")

    print(f"\n汇总：{passed_count}/{total_count} 通过 | 报告已生成：{abs_out}")
    return 0 if passed_count == total_count else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project-a", default="http://127.0.0.1:8010")
    ap.add_argument("--project-b", default="http://127.0.0.1:8020")
    ap.add_argument("--material", default="甲醇")
    ap.add_argument("--out", default="docs/b_to_a_integration_report.md")
    args = ap.parse_args()
    return run_verification(args.project_a, args.project_b, args.material, args.out)


if __name__ == "__main__":
    sys.exit(main())
