# SpringBoot DevOps Autodetect

面向微服务可观测性的 **DevOps 自动巡检与根因诊断平台**。项目由两部分组成：

- **SpringBoot_DevOps**：用户、消息、日志、网关四个 Spring Boot 服务，配套 MySQL、Redis、ClickHouse、Vector 和 Vite 控制台。
- **TracePilot Agent**：Python 实现的证据驱动排障 Agent，从 ClickHouse 读取访问日志，自动检测异常并输出带证据链的根因诊断。

> Release 1.0.0 · Java 17 · Python 3.11+

## 能力概览

| 模块 | 能力 |
|---|---|
| 用户服务 | 多凭证注册登录、RBAC 权限、用户组、审批流、多端会话与登录风控 |
| 消息服务 | 站内信、短信、邮件通道，模板渲染与发送状态 |
| 日志服务 | 访问日志查询、指标聚合、审计日志、阈值配置 |
| 网关 | 统一鉴权、会话、路由与内部调用 |
| 可观测性 | 拦截器 → JSONL → Vector → ClickHouse；指标按 5 分钟窗口聚合 |
| 自动巡检 | 周期性拉取指标，检测错误率、P95、QPS 异常并生成 Finding |
| 根因诊断 | ReAct 循环 + 指标/日志/Trace/变更/知识工具，输出证据链与处置建议 |
| Agent Harness | 事件契约、Span/OTel、预算、上下文压缩、Checkpoint、PDP/PEP 安全 |
| 接入方式 | Web 控制台、REST API、CLI、MCP Server |

## 架构

```mermaid
flowchart LR
  UI["Vite Console<br/>:5173"] --> GW["topbiz<br/>:8080"]
  GW --> US["user-service :8081"]
  GW --> MS["message-service :8082"]
  GW --> LS["log-service :8083"]
  US --> MYSQL[(MySQL)]
  MS --> MYSQL
  MS --> REDIS[(Redis)]
  LS --> MYSQL
  LS --> CH[(ClickHouse)]
  SVC["四个服务<br/>AccessLogInterceptor"] --> FILE["shared-logs/*.jsonl"]
  FILE --> VECTOR["Vector"]
  VECTOR --> CH
  AGENT["TracePilot Agent<br/>:8090"] -->|只读 SQL| CH
  AGENT -->|Finding / Diagnosis| UI
```

数据流：请求进入服务后由统一拦截器写入 JSONL，Vector 采集并写入 ClickHouse
`devops.access_log`；log-service 提供查询与聚合接口；Agent 使用只读账号读取同一份数据，
不侵入业务链路。

## 快速开始（Docker Compose）

```bash
cp .env.example .env
# 编辑 .env：至少设置 DEVOPS_INTERNAL_TOKEN、TRACEPILOT_API_KEY
docker compose --env-file .env -f infra/docker-compose.yml up -d --build
```

启动后：

| 入口 | 地址 |
|---|---|
| 业务 API | http://localhost:8080 |
| Agent 控制台 | http://localhost:8090 |
| ClickHouse HTTP | http://localhost:8123 |
| 前端开发服务器 | `cd frontend && npm install && npm run dev` → http://localhost:5173 |

生成一些访问日志：

```bash
bash scripts/smoke.sh
# 等待 Vector flush 后，触发一次巡检
docker exec devops-agent python -m tracepilot scan
```

也可以直接打开 Agent 控制台，点击「扫描 ClickHouse」，选中 Finding 后运行诊断。
首次使用需要在 `.env` 中提供 `TRACEPILOT_API_KEY`（或 `DEEPSEEK_API_KEY`）。

## 本地开发

### 后端

环境：JDK 17、Maven 3.8+、Node.js 18+、Docker Desktop。

```bash
# 1. 编译
mvn clean install

# 2. 只启动 ClickHouse + Vector
cd infra && docker compose -f docker-compose.local.yml up -d

# 3. 初始化 MySQL
#    按顺序执行 docs/sql/00 → 01 → 02 → 02b → 02c → 03
# 4. 复制各服务 application-dev-example.yml 为 application-dev.yml，填写 MySQL/Redis
# 5. 在各自模块目录启动
cd user-service && mvn spring-boot:run
cd message-service && mvn spring-boot:run
cd log-service && mvn spring-boot:run
cd topbiz && mvn spring-boot:run
```

### 前端

```bash
cd frontend
npm install
npm run dev
```

### Agent

```bash
cd agent
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"   # Windows
# source .venv/bin/activate && pip install -e ".[dev]"  # macOS/Linux
cp .env.example .env
```

常用命令：

```bash
python -m tracepilot sync --minutes 120          # 从 ClickHouse 同步证据窗口
python -m tracepilot scan                        # 检测异常
python -m tracepilot scan --diagnose             # 检测并自动诊断
python -m tracepilot findings                    # 查看巡检结果
python -m tracepilot run --case <finding-id>     # 手动诊断某条 Finding
python -m tracepilot serve --port 8090           # Agent Web 控制台
python -m tracepilot mcp                         # stdio MCP Server
```

## Agent 工作流

1. `sync`：读取 `config/spring.yaml` 中的服务拓扑，按时间窗把 ClickHouse
   `access_log` 聚合为 `metrics`，并导入日志与按 trace_id 重建的调用链。
2. `detect`：对每个服务的 `error_rate`、`p95`、`qps` 对比历史窗口，生成 Finding。
3. `diagnose`：Agent 在预算内调用 `query_metrics`、`search_logs`、`get_trace`、
   `list_deployments`、`search_runbooks` 等工具，提交结构化诊断。
4. `verify`：Stop 校验要求至少 2 条证据、根因描述与 summary 达到最小长度，并标注工具来源。

诊断输出包含根因服务、类别、严重度、置信度、证据列表和按优先级排列的处置建议。

模块细节、配置与工具清单见 [agent/README.md](agent/README.md)。

## 关键接口

### 业务 API（经网关）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/register` | 注册 |
| POST | `/api/v1/login` | 登录 |
| GET | `/api/v1/profile` | 当前用户 |
| GET | `/api/v1/log/ops/query` | 访问日志查询 |
| POST | `/api/v1/log/ops/query` | 复杂条件查询 |
| GET | `/api/v1/log/metrics` | 指标查询 |
| GET | `/api/v1/log/metrics/config` | 阈值配置 |

完整规格见 [docs/API.md](docs/API.md)。

### Agent API

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/spring/health` | ClickHouse 与服务拓扑状态 |
| POST | `/api/sync` | 同步 ClickHouse 证据窗口 |
| POST | `/api/autodetect/scan` | 巡检并生成 Finding |
| GET | `/api/findings` | Finding 列表 |
| POST | `/api/sessions` | 运行一次 Agent 诊断 |
| GET | `/api/sessions/{id}/events` | SSE 事件流 |
| GET | `/api/sessions/{id}/trace?format=otel` | OTel Span 导出 |

## 数据与安全

- **只读数据面**：Agent 使用 ClickHouse `devops_agent` 账号，`readonly=1` 且只有
  `SELECT ON devops.*` 权限；SQL 工具另有单语句、表白名单与行数限制。
- **内部鉴权**：服务间调用使用 `X-Internal-Token`；生产环境必须替换默认值。
- **不可信观测**：日志与工具返回统一包裹为 `<untrusted_observation>`，注入文本不会被执行；
  检测到注入会标记会话污点，禁止外向写操作。
- **人工审批**：写操作经 PDP/PEP 裁决，非交互环境默认拒绝；审计事件全量落盘。
- **敏感信息**：访问日志写入前对密码、Token、手机号、邮箱、URL 凭证做脱敏。

## 测试

```bash
# Java
mvn test

# Agent
cd agent && pytest
```

Agent 测试覆盖事件契约、预算、上下文压缩、工具校验、SQL 沙箱、PDP/PEP、记忆检索、
Checkpoint 恢复、自动巡检与安全评分。离线评测数据位于 `agent/evals/`，仅用于回归测试。

## 目录

```
common/                 公共拦截器、内部鉴权、访问日志模型
user-service/           用户与权限
message-service/        消息通道
log-service/            日志查询与指标聚合
topbiz/                 网关与 BFF
frontend/               Vite 控制台
infra/                  Docker Compose、K8s、Vector
docs/                   API、数据模型、开发与 Agent 文档
agent/                  TracePilot Agent
scripts/                smoke 与运维脚本
```

## 版本

- **1.0.0**：四服务基线、ClickHouse 日志链路、TracePilot 自动巡检与诊断、Web/CLI/MCP 入口。
