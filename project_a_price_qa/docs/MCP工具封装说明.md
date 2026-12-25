# 项目 A MCP Server 工具封装说明

项目 A 在 [backend/mcp_server.py](../backend/mcp_server.py) 提供了最小 **Model Context Protocol (MCP)** 封装，直接复用统一工具契约层 `tools.call`，**完全不干扰原有 FastAPI HTTP 服务**。

## 一、暴露的 3 个标准工具

| 工具名 | 作用 | 核心入参 |
| :--- | :--- | :--- |
| `get_material_profile` | 查询化工原料规格、纯度、地区与最新价 | `material` |
| `query_price` | 查询近 N 天行情走势（支持规格校验） | `material`, `days`, `spec?` |
| `predict_price` | 基于历史行情做趋势与下期预测价 | `material`, `days` |

## 二、离线自检命令

```bash
cd project_a_price_qa
python backend/mcp_server.py --self-test
```

## 三、客户端接入配置示例（Claude Desktop / Cursor / Antigravity）

```json
{
  "mcpServers": {
    "chemprocure-price-a": {
      "command": "python",
      "args": ["/abs/path/to/project_a_price_qa/backend/mcp_server.py"]
    }
  }
}
```
