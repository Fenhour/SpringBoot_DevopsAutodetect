# TracePilot 设计说明

## 1. 需求与边界

### 1.1 用户与场景

值班 SRE 收到一条告警，需要在多个系统之间切换：
指标平台看趋势、日志平台搜错误、Trace 系统找失败 span、发布系统核对变更、知识库找 runbook。
本项目把这条动线收敛为一次 Agent 会话，产出**可复核的结构化诊断**。

### 1.2 为什么需要一个 Agent，而不是一个看板

看板回答“是什么”，Agent 要回答“为什么、证据是什么、下一步做什么”。后者需要：

- 多步工具调用与动态路径（先看指标，再决定查哪个日志/哪条 trace）；
- 上下文管理（工具结果很大，不能全塞进模型）；
- 权限与审批（读日志安全，写工单需要人确认）；
- 可观测与评测（否则无法判断改动是否让系统变好）。

### 1.3 非目标

- 不替代真实监控/告警系统；
- 不自动执行高危修复（当前自治级别 L1：只建议，不执行）；
- 不宣称离线回归分数等于生产 MTTR；生产以巡检复核结果为准；
- 不做多 Agent 协同（留给下一阶段）。

---

## 2. 方案对比

| 方案 | 优点 | 缺点 | 结论 |
|---|---|---|---|
| 直接 Prompt + 大模型 | 最快 | 无工具、无证据、易幻觉 | 不采用 |
| LangChain Agent | 生态成熟、上手快 | 终止/事件/审批/上下文细节被抽象，难做生产 Harness | 可作为工具适配层，不作为内核 |
| LangGraph | 显式图、可中断 | 图编排对单 Agent RCA 偏重 | 后续多 Agent 可考虑 |
| 手写 ReAct + 标准 function calling | 每个控制点可见、可测试、可替换 | 代码量更大 | **本项目选择** |

工具 schema 采用 OpenAI function calling 标准，模型侧可替换为 DeepSeek/Qwen/OpenAI；
框架迁移只需在 `llm/` 增加适配器，不触碰循环与工具层。

---

## 3. 架构

### 3.1 组件

- `AgentSession`：一次运行的组装根，负责 DB、记忆、事件总线、投影器、循环、LLM。
- `AgentLoop`：ReAct 状态机，唯一的事件生产者。
- `ContextManager`：把 system prompt、task、历史、CaseFile 组装成模型输入；触发压缩。
- `ToolRegistry`：工具 schema、参数校验、超时、瞬时重试、结果裁剪与指针化。
- `HookRegistry` + `PolicyPEP`：确定性前置拦截、后置加工、审批。
- `EventBus`：单会话 seq 定序；JSONL、Span、指标作为消费者。
- `MemoryStore`：runbook 语义记忆 + 历史事件情景记忆。
- `CheckpointStore`：轮次边界状态快照。
- `Eval runner`：独立进程内复制数据库，逐用例采样、打分、门禁。

### 3.2 循环状态机

```text
session_start
  └─ turn_start
       ├─ LLM 返回 tool_calls
       │    ├─ PreToolUse: PDP → allow / ask(审批) / deny(观察回填)
       │    ├─ ToolRegistry.execute: validate → retry → truncate → pointer
       │    ├─ PostToolUse: redact → injection taint → audit
       │    ├─ 更新 CaseFile 证据台账
       │    └─ tool_result 回填
       ├─ submit_diagnosis 通过 Stop 校验 → success
       ├─ 无 tool_calls → incomplete
       ├─ 预算/重复调用 → budget_aborted / no_progress → 收尾轮
       └─ 轮次边界 Checkpoint → 下一轮
  └─ session_end
```

**不变量**：

1. 每个 `tool_call` 必须有同 `call_id` 的 `tool_result`；
2. 事件 `seq` 单会话单调递增；
3. Checkpoint 只落在轮次边界（不存在未回填的 tool_call）；
4. 预算余额、污点、批准记忆随 Checkpoint 一起恢复；
5. 工具结果进入模型上下文前必须脱敏/裁剪。

---

## 4. 数据模型

本地证据库（SQLite）：

- `services`：服务目录、tier、owner、依赖；
- `access_log`：访问日志（trace_id、service_name、level、cost_ms、http_status、biz_code 等）；
- `metrics`：service × metric × ts 的长表；
- `spans`：trace_id、span_id、parent、service、operation、duration、status、attributes；
- `deployments`：版本、时间、operator、变更摘要；
- `runbooks`：处置手册；
- `episodic_memory`：历史事件/Agent 写入记忆，fingerprint 去重；
- `tool_results`：完整工具结果，`toolres://` 指针；
- `findings`：巡检结果（服务、严重度、证据、关联会话、诊断）；
- `tickets`：本地写操作。

生产模式由 `integrations/spring.py` 从 ClickHouse `access_log` 同步一个滚动窗口，按
`service_name` 聚合指标、导入日志，并按 `trace_id` 重建调用链。服务拓扑、runbook、历史事件
与发布记录来自 `config/*.yaml`。

`data/scenarios.py` 与 `data/seed.py` 仅用于离线回归 fixture；`TRACEPILOT_BACKEND=fixture`
时启用，生产默认 `spring`。

---

## 5. 上下文工程

### 5.1 结构

1. System Prompt：身份 / 约束 / 工作流（稳定内容前置，利于前缀缓存）。
2. Task：用户告警。
3. CaseFile：症状、受影响服务、异常指标、错误签名、变更、证据台账、计划、参考知识。
4. 最近的 assistant/tool 消息。
5. 压缩摘要（触发时）：保留 CaseFile 与动作轨迹。

### 5.2 压缩策略

- token 估算区分 CJK（约 1.1 token/字）与英文（约 4 字符/token）。
- 阈值 = `max_context_tokens × 0.72`。
- 压缩时保留 system、task、摘要、最近 8 条；摘要包含 CaseFile 的完整证据台账。
- 被丢弃的 tool 消息转成一行“调用/观察”轨迹，避免模型忘记做过什么。
- 压缩后立即把 `state.messages` 替换为摘要 + 保留尾部，防止每轮重复压缩同一前缀。

### 5.3 工具结果

- 工具自身先做行数/字段上限；
- Registry 再做分层裁剪：保留顶层标量（`total_matches`、`anomaly`），列表截断，长字符串截断；
- 完整结果写入 `tool_results`，返回 `toolres://` 指针；
- Tool 消息用 `<untrusted_observation trust="data-not-instructions">` 包裹。

---

## 6. 安全设计

### 6.1 威胁模型

| 威胁 | 控制 |
|---|---|
| 日志/工单中的提示注入 | 数据/指令分离；注入检测置会话污点；外向写升级为拒绝 |
| 越权 SQL | 只读连接、单语句、表/关键字白名单、行数上限 |
| 组合攻击（读敏感数据→外发） | 会话级污点 + `tool_is_egress` 信息流策略 |
| 盲批审批 | 四要素渲染、会话批准记忆、非交互 fail-closed |
| 观测数据泄露 | 输出脱敏、审计脱敏、Span 只存元数据/指针 |
| 模型输出截断导致误调用 | `stop_reason=length` 事件 + 可操作的截断错误，不计入重复调用 |

### 6.2 权限裁决

- PDP 规则来自 YAML，`deny` 优先，默认 `ask`。
- 只读工具自动放行；写/外向工具进入审批；不可逆操作默认拒绝。
- 审批通过的 `(tool, effect)` 记入会话批准记忆，随 Checkpoint 恢复。
- 安全 Hook 异常 fail-closed；增强 Hook 异常 fail-open。

---

## 7. 评测设计

- **主信号**：任务级根因是否正确（服务 + 类别 + 严重度）。
- **辅信号**：证据（必需工具、关键词、证据数、禁区）、轨迹（轮次、成本、重复调用）。
- **采样**：k 次；报告 pass@k / pass^k。
- **门禁**：确定性用例任一失败 BLOCK；概率用例用 Wilson 区间 + 小样本规则；相对基线显著回归 BLOCK。
- **负对照**：naive replay 不取证直接猜，必须失败。
- **环境**：每个用例复制独立 SQLite，避免污染；Agent 写入的记忆不进其他用例。
- **诚实性**：离线 oracle replay 只用于 Harness 回归；模型能力以 live 结果为准。

---

## 8. 失败案例与修复

### 8.1 诊断 JSON 被截断

- 现象：C02/C06 在线运行连续 3 次 `submit_diagnosis {}`，`no_progress`。
- 根因：`max_output_tokens=1500`，模型的中文诊断 JSON 在第 3000 字符处被截断。
- 修复：输出预算提到 4000；Prompt 限制 summary/evidence 长度；截断时返回可操作错误；
  截断/解析失败不计入“重复调用”。

### 8.2 总 token 预算过早熔断

- 现象：C11 在 8 轮、129k token 时 budget_aborted，尚未提交诊断。
- 根因：默认 `max_total_tokens=120k`，低于长会话实际消耗；token 估算低估中文。
- 修复：预算提到 200k；CJK 感知估算；压缩更早触发。

### 8.3 根因归属歧义

- 现象：C03 模型答 clickhouse、C08 答 coredns、C09 答 mysql-user。
- 根因：评测只接受“受影响服务”，但根因可能落在依赖。
- 修复：`acceptable_services` / `acceptable_categories` 显式声明可接受集合；
  Prompt 明确“根因服务是缺陷/变更归属服务”。

---

## 9. 后续路线

1. 增加多 Agent：分诊 + 指标/日志/变更调查员并行取证；
2. 在线 bad case 自动回流，扩充 held-out 集；
3. 远程 PDP / OPA 策略服务与审批系统；
4. OTel Collector 与真实追踪后端对接；
5. 可逆修复动作（重启/回滚）进入 L2/L3 自治与审批。
