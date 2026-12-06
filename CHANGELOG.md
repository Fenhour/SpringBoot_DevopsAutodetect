# Changelog

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.0.0/)。

## [1.0.0] - 2026-12-06

### Added

- **TracePilot Agent**：ReAct 循环、13 个工具、预算控制、Stop 校验与结构化诊断输出。
- **自动巡检**：从 ClickHouse 拉取访问日志指标，检测 error_rate / p95 / qps 异常并生成 Finding。
- **证据窗口同步**：服务拓扑、指标、日志、按 trace_id 重建的调用链、runbook、历史事件与发布记录。
- **Agent Web 控制台**：SSE 事件流、Trace 树、Finding 列表、诊断与行为指标。
- **MCP Server**：只读工具、资源与 prompt，可接入 MCP Host。
- **Harness**：事件契约、Span/OTel、上下文压缩、Checkpoint 恢复、PDP/PEP 安全链路。
- **只读 ClickHouse 账号**：`devops_agent`，`readonly=1`，仅授予 `SELECT`。
- **Docker Compose**：四服务、MySQL、Redis、ClickHouse、Vector 与 Agent 一键启动。

### Changed

- Docker 全栈初始化补齐用户、权限、消息库脚本。
- Agent 文档与配置改为 Spring 数据源，离线 fixture 仅用于回归测试。

### Security

- 内部调用统一 `X-Internal-Token`；生产环境必须替换默认值。
- 访问日志脱敏、注入检测、会话污点、HITL 审批与 fail-closed 策略。

## [0.2.0] - 2026-07-05

### Added

- ClickHouse + Vector 本地开发链路。
- log-service 指标聚合与访问日志查询。
- Spring Session Redis 会话。

### Fixed

- 审计日志操作白名单与 OAuth 审计字段。
