# 技术决策记录

业务接口见 [API.md](API.md)，数据模型见 [DATA_MODEL.md](DATA_MODEL.md)。

## 1. 服务拆分

| 服务 | 职责 | 数据 |
|---|---|---|
| `topbiz` | 对外 BFF、Shiro 鉴权、会话、路由、审计编排 | Redis / 无业务库 |
| `user-service` | 账号、凭证、RBAC、用户组、设备会话 | MySQL `devops_user` |
| `message-service` | 模板、载体、站内信/短信/邮件 | MySQL `devops_message` + Redis |
| `log-service` | 访问日志查询、指标聚合、审计日志 | MySQL `devops_log` + ClickHouse |

内部服务只暴露 `/internal/*`，由 `X-Internal-Token` 保护；生产环境必须替换默认 Token，
并通过网络策略限制来源。

## 2. 鉴权与会话

- 会话使用 Apache Shiro + Spring Session Redis，Cookie 为 `JSESSIONID`；
- 会话 key 命名空间为 `shiro:session:*`，支持 TopBiz 多实例；
- 密码使用 BCrypt，禁止新数据使用 MD5；
- 首个注册用户自动成为 admin，便于本地初始化；生产环境应通过运营流程分配角色。

## 3. 数据归属

- 用户数据只写 `user-service`，消息数据只写 `message-service`，日志数据只写 `log-service`；
- TopBiz 不落业务库，只做编排与审计事件上报；
- 跨服务调用失败按 `code` 透传，避免 BFF 吞掉下游错误。

## 4. 日志与指标

```text
AccessLogInterceptor
  → shared-logs/access/{service}/*.jsonl
  → Vector
  → ClickHouse devops.access_log
  → log-service 查询/聚合
  → TracePilot Agent（只读）
```

- 访问日志字段统一 snake_case；
- ClickHouse 明细表按月分区，排序键 `(service_name, timestamp, trace_id)`；
- `metrics_aggregate` 由 `MetricsAggregateScheduler` 每 5 分钟预聚合，分位数使用
  `AggregateFunction(quantile)` 中间状态；
- 日志写入前脱敏密码、Token、手机号、邮箱与 URL 凭证。

## 5. 可观测性与 Agent

- Agent 使用独立的 ClickHouse 只读账号 `devops_agent`，`readonly=1`；
- Agent 只读取滚动窗口，写入本地证据库，不修改生产数据；
- 服务拓扑、runbook、历史事件与发布记录由 `agent/config/*.yaml` 维护；
- 事件契约使用 `seq` 定序、`schema_version` 版本化、`call_id` 配对；
- 写操作经 PDP/PEP 审批，非交互环境 fail-closed。

## 6. 时间与 ID

- 所有时间以 `Asia/Shanghai` 存储；API 时间参数支持毫秒时间戳与 ISO-8601；
- `trace_id` 由 `TraceIdFilter` 解析或生成，贯穿访问日志与审计日志；
- 业务主键使用数据库自增 ID，跨系统引用时同时保留 `external_id`。
