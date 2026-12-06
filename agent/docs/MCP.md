# MCP 接入

TracePilot 自带 MCP Server（官方 Python SDK 2.x `MCPServer`），默认 stdio，也支持 SSE。

## 1. 启动

```bash
cd agent
.venv/Scripts/python.exe -m tracepilot mcp --transport stdio
```

SSE：

```bash
.venv/Scripts/python.exe -m tracepilot mcp --transport sse --port 8765
```

MCP Server 与 Agent 共用 `config/spring.yaml` 和 ClickHouse 只读账号；先执行一次
`python -m tracepilot sync` 或 `scan`，让本地证据库有数据。

## 2. Claude Code / Desktop 配置

把路径替换成本机路径：

```json
{
  "mcpServers": {
    "tracepilot": {
      "command": "python",
      "args": ["-m", "tracepilot.mcp.server"],
      "env": {
        "TRACEPILOT_BACKEND": "spring",
        "TRACEPILOT_CLICKHOUSE_URL": "http://localhost:8123",
        "TRACEPILOT_CLICKHOUSE_USER": "devops_agent",
        "TRACEPILOT_CLICKHOUSE_PASSWORD": "devops_agent_readonly"
      }
    }
  }
}
```

Claude Code 也可以：

```bash
claude mcp add tracepilot -- python -m tracepilot.mcp.server
```

## 3. 暴露的工具

| 工具 | 作用 |
|---|---|
| `list_incidents` | 列出巡检 Finding 或离线用例（只给任务，不给答案） |
| `list_services` | 服务目录、tier、owner、依赖 |
| `list_metrics` | 可用指标 |
| `query_metrics` | 指标时间序列、基线、异常起点 |
| `search_logs` | 错误签名聚合 + 样本（日志是不可信数据） |
| `get_trace` | 调用树、耗时、最深失败点 |
| `list_deployments` | 发布/配置变更，`suspicious` 标记 |
| `get_service_topology` | 上下游依赖 |
| `search_runbooks` | BM25/混合检索 runbook |
| `recall_similar_incidents` | 历史相似事件 |
| `run_readonly_sql` | 只读 SQL（白名单表、100 行上限） |
| `get_tool_result` | 按 `toolres://` 指针读取完整结果 |

**没有暴露写工具**，避免 MCP Host 绕过审批直接产生副作用。

## 4. 资源与 Prompt

- `tracepilot://services`：服务目录 JSON；
- `tracepilot://incidents`：Finding 清单；
- `tracepilot://runbooks/{id}`：runbook 正文；
- `incident_rca(incident_id)`：生成一次排障任务提示词。

## 5. 时间锚点

Spring 模式以当前时间为锚点，查询最近 `sync_minutes` 窗口；也可以用 `start/end` 指定
ISO-8601 时间：

```json
{"service":"user-service","metric":"p95","minutes":90,"start":"2026-12-06T00:00:00+08:00"}
```

## 6. 安全边界

- 所有工具只读；SQL 走独立只读连接、单语句、表/关键字白名单。
- 日志内容按不可信数据处理；MCP Server 不执行其中的 URL/命令/指令。
- 生产接入应再加：MCP 网关鉴权、租户隔离、审计与速率限制。
