# TracePilot Agent

TracePilot 是 `SpringBoot_DevOps` 的自动巡检与根因诊断模块。它从 ClickHouse 读取访问日志，
检测异常窗口，再在预算与安全策略约束下调用指标、日志、Trace、变更和知识工具，输出带证据链的
结构化诊断。

## 数据来源

```text
Spring 服务 AccessLogInterceptor
        → shared-logs/*.jsonl
        → Vector
        → ClickHouse devops.access_log
        → TracePilot sync（只读账号）
        → 本地证据库（SQLite）
        → detect / diagnose
```

Agent 不直接连接业务数据库，也不写入 ClickHouse。`sync` 只拉取一个滚动窗口：

- `metrics`：按 `bucket_seconds` 聚合 `pv`、`qps`、`error_rate`、`p95`、`p99`、`avg`、
  `http_5xx`、`http_4xx`、`slow_count`、`success_rate`。
- `access_log`：最近 `max_logs` 条访问日志。
- `spans`：按 `trace_id` 重建的调用链，根节点优先选择 `topbiz`。
- 服务拓扑、runbook、历史事件与发布记录来自 `config/*.yaml`。

## 快速开始

```bash
cd agent
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"   # Windows
# source .venv/bin/activate && pip install -e ".[dev]"  # macOS/Linux
cp .env.example .env
```

在 `.env` 中配置：

```dotenv
TRACEPILOT_BACKEND=spring
TRACEPILOT_CLICKHOUSE_URL=http://localhost:8123
TRACEPILOT_CLICKHOUSE_USER=devops_agent
TRACEPILOT_CLICKHOUSE_PASSWORD=devops_agent_readonly
TRACEPILOT_API_KEY=...
```

常用命令：

```bash
python -m tracepilot sync --minutes 120
python -m tracepilot scan
python -m tracepilot scan --diagnose
python -m tracepilot findings
python -m tracepilot run --case <finding-id>
python -m tracepilot serve --port 8000
python -m tracepilot mcp
```

Web 控制台：http://localhost:8000（Docker 中映射为 http://localhost:8090）。

## 工具

| 工具 | 用途 |
|---|---|
| `list_services` | 服务拓扑与依赖 |
| `list_metrics` | 可用指标 |
| `query_metrics` | 指标序列、基线、异常起点 |
| `search_logs` | 错误签名聚合与样本 |
| `get_trace` | 按 trace_id 查看调用树与最深失败点 |
| `list_deployments` | 最近发布/配置变更 |
| `get_service_topology` | 上下游与 owner |
| `search_runbooks` | 处置手册检索 |
| `recall_similar_incidents` | 历史相似事件 |
| `run_readonly_sql` | 对本地证据库做只读聚合 |
| `update_plan` | 显式排查计划 |
| `submit_diagnosis` | 提交结构化诊断并结束 |
| `create_incident_ticket` | 本地工单写操作（默认需审批） |

## 自动巡检

`detect` 对每个服务的指标序列做前后半窗对比：

- `error_rate` 峰值 ≥ 5% 且显著高于基线；
- `p95` 峰值 ≥ 1s 且达到基线 2 倍；
- `qps` 相对基线下降超过 60%。

命中后生成 Finding，写入本地证据库，并在 Web 控制台展示。`--diagnose` 会对每条 Finding
启动一次 Agent 会话。

## Harness

- **事件契约**：`session/turn/tool/policy/compaction/checkpoint` 事件，`seq` 单调定序，
  `call_id` 配对，事件写入 JSONL。
- **Trace**：事件投影为 `task.run → agent.turn → tool.call` Span 树，可导出 OTel GenAI 属性。
- **预算**：轮次、Token、成本、墙钟、工具调用数熔断；超限时允许一次只提交诊断的收尾轮。
- **上下文**：CJK 感知 Token 估算，阈值触发压缩，保留系统提示、任务、摘要与最近轮次。
- **恢复**：轮次边界 Checkpoint，恢复时续接事件 `seq` 与 JSONL。
- **记忆**：工作记忆 CaseFile、情景记忆、runbook 语义检索；情景记忆按 fingerprint 去重。

## 安全

- **PDP/PEP**：按工具、参数与上下文裁决 `allow/ask/deny`；deny 优先、默认 ask；
  非交互环境 fail-closed。
- **只读数据面**：ClickHouse 只读账号 + SQL 单语句/表白名单/行数限制。
- **注入防护**：工具结果包裹为不可信观测；检测到注入后标记会话污点，禁止外向写操作。
- **脱敏**：密码、Token、手机号、邮箱、URL 凭证在进入模型前脱敏。
- **HITL**：写操作审批记忆随 Checkpoint 恢复。

## API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/spring/health` | ClickHouse 与拓扑状态 |
| POST | `/api/sync` | 同步证据窗口 |
| POST | `/api/autodetect/scan` | 巡检 |
| GET | `/api/findings` | Finding 列表 |
| POST | `/api/sessions` | 启动诊断 |
| GET | `/api/sessions/{id}/events` | SSE 事件流 |
| GET | `/api/sessions/{id}/trace` | Span 树 / OTel |
| GET | `/api/sessions/{id}/metrics` | 行为指标 |

## 配置

- `config/spring.yaml`：ClickHouse 连接、同步窗口、服务拓扑。
- `config/runbooks.yaml`：处置手册。
- `config/incidents.yaml`：历史事件。
- `config/deployments.yaml`：发布记录（由 CI/CD 维护）。
- `config/policy.yaml`：PDP 规则。
- `config/prompts/system.md`：系统提示词。

## 测试

```bash
pytest
```

`evals/` 与 `data/seed.py` 提供离线回归数据，设置 `TRACEPILOT_BACKEND=fixture` 后使用；
生产运行默认使用 `spring` 后端，不依赖这些数据。
