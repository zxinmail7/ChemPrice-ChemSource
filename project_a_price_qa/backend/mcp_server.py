# -*- coding: utf-8 -*-
"""项目 A 最小 MCP (Model Context Protocol) Server 封装（独立模块，不干扰 FastAPI 主服务）。

暴露工具（直接复用 tools.call 统一契约层）：
  1. get_material_profile ：查询化工原料规格、单位、市场与最新参考价
  2. query_price          ：查询指定化工原料近 N 天价格与涨跌幅（支持规格核对）
  3. predict_price        ：基于历史价格做近期趋势与下期参考价预测

运行模式：
  - --self-test ：离线执行 JSON-RPC 2.0 握手 + tools/list + tools/call 自检（无需安装 mcp 包）
  - 默认 stdio  ：作为标准 MCP stdio Server 运行（供 Claude Desktop / Cursor / Antigravity 等 MCP 客户端接入）
"""
import argparse
import json
import os
import sys
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tools  # noqa: E402

EXPOSED_TOOLS = ("get_material_profile", "query_price", "predict_price")
SERVER_INFO = {"name": "chemprocure-project-a-mcp", "version": "1.0.0"}


def list_mcp_tools() -> List[Dict[str, Any]]:
    """按 MCP tools/list 协议格式导出工具清单与 JSON Schema。"""
    out = []
    for name in EXPOSED_TOOLS:
        spec = tools.TOOLS[name]
        schema = spec["input"].model_json_schema()
        out.append({
            "name": name,
            "description": f"{spec['title']}：{spec['notes']}",
            "inputSchema": {
                "type": "object",
                "properties": schema.get("properties", {}),
                "required": schema.get("required", []),
            },
        })
    return out


def handle_jsonrpc(req: Dict[str, Any]) -> Dict[str, Any]:
    """处理单条 MCP JSON-RPC 2.0 请求（支持 initialize / tools/list / tools/call）。"""
    req_id = req.get("id")
    method = req.get("method") or ""
    params = req.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": SERVER_INFO,
                "capabilities": {"tools": {}},
            },
        }

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": list_mcp_tools()},
        }

    if method == "tools/call":
        name = params.get("name") or ""
        arguments = params.get("arguments") or {}
        if name not in EXPOSED_TOOLS:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": f"未暴露的 MCP 工具：{name}"},
            }
        res = tools.call(name, arguments)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}],
                "isError": not res.get("ok", False),
            },
        }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def run_self_test() -> int:
    init_resp = handle_jsonrpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    list_resp = handle_jsonrpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    call_resp = handle_jsonrpc({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "query_price", "arguments": {"material": "甲醇", "days": 30}},
    })
    tool_names = [t["name"] for t in list_resp["result"]["tools"]]
    assert init_resp["result"]["serverInfo"]["name"] == SERVER_INFO["name"]
    assert set(tool_names) == set(EXPOSED_TOOLS)
    assert call_resp["result"]["isError"] is False
    payload = json.loads(call_resp["result"]["content"][0]["text"])
    assert payload["ok"] is True and payload["data"]["material"] == "甲醇"
    print(f"[OK] MCP Server 自检通过：{SERVER_INFO['name']} | tools={tool_names} | 甲醇最新价={payload['data']['price']}")
    return 0


def serve_stdio() -> int:
    """标准 MCP stdio 循环：逐行读取 JSON-RPC 2.0 请求并写出响应。"""
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "id" not in req:
            continue  # 通知类消息无需回包
        resp = handle_jsonrpc(req)
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="项目 A 最小 MCP Server（stdio / self-test）")
    ap.add_argument("--self-test", action="store_true", help="离线自检 initialize / tools/list / tools/call")
    args = ap.parse_args()
    if args.self_test:
        return run_self_test()
    return serve_stdio()


if __name__ == "__main__":
    sys.exit(main())
