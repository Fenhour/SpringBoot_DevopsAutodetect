# 开发指南

## 1. 环境

| 工具 | 版本 | 用途 |
|---|---|---|
| JDK | 17+ | Spring Boot 3 |
| Maven | 3.8+ | 多模块构建 |
| Docker Desktop | 最新稳定版 | MySQL / Redis / ClickHouse / Vector |
| Node.js | 18+ | 前端控制台 |
| Python | 3.11+ | TracePilot Agent |

## 2. 本地基础设施

```bash
cd infra
docker compose -f docker-compose.local.yml up -d
```

该 compose 启动 ClickHouse、Vector 和 Agent；MySQL/Redis 可由云实例或本地实例提供。

初始化 MySQL：

```bash
mysql -uroot -p < docs/sql/01_devops_log.sql
mysql -uroot -p < docs/sql/02_devops_user.sql
mysql -uroot -p < docs/sql/02b_user_rbac_seed.sql
mysql -uroot -p < docs/sql/02c_user_group_ext_attributes.sql
mysql -uroot -p < docs/sql/03_devops_message.sql
```

`00_docker_mysql_init.sql` 仅负责创建三个库，供 Docker 全栈首次启动使用。

ClickHouse 表由 `04_clickhouse_access_log.sql`、`05_clickhouse_metrics_aggregate.sql`
初始化；`06_clickhouse_agent_reader.sql` 创建 Agent 只读账号。

## 3. 服务配置

各服务 `src/main/resources/` 下：

```bash
cp application-dev-example.yml application-dev.yml
```

填写 MySQL、Redis、ClickHouse 与内部 Token。`application-dev.yml` 已在 `.gitignore`，
不要提交真实密码。

## 4. 启动顺序

| 顺序 | 模块 | 端口 |
|---|---|---|
| 1 | `user-service` | 8081 |
| 2 | `message-service` | 8082 |
| 3 | `log-service` | 8083 |
| 4 | `topbiz` | 8080 |

必须在**模块目录**执行，访问日志才会写入仓库根 `shared-logs/access/`：

```bash
cd user-service && mvn spring-boot:run
```

前端：

```bash
cd frontend
npm install
npm run dev
```

## 5. Agent

```bash
cd agent
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"
cp .env.example .env
```

配置 `TRACEPILOT_CLICKHOUSE_*` 与 `TRACEPILOT_API_KEY` 后：

```bash
python -m tracepilot sync --minutes 120
python -m tracepilot scan --diagnose
python -m tracepilot serve --port 8000
```

## 6. 测试

```bash
mvn test
cd agent && pytest
```

Java 测试使用 H2/单元测试，不依赖外部服务；Agent 测试默认使用 fixture 后端，不访问 ClickHouse。

## 7. 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| 注册 500 | Redis 未配置或不可达 | 检查 `topbiz` 的 Redis 配置 |
| user-service 启动失败 | MyBatis-Plus 版本不匹配 | 使用 `mybatis-plus-spring-boot3-starter` 3.5.7 |
| 日志文件未生成 | 启动目录错误 | 在模块目录执行 `mvn spring-boot:run` |
| Vector 无数据 | `shared-logs` 未挂载 | 确认 compose 已启动且 JSONL 位于 `shared-logs/access/` |
| 非 admin 调用日志接口 403 | 权限不足 | 使用 admin 账号或授予权限 |
| Agent 同步 0 条 | ClickHouse 无窗口内数据 | 先运行 `scripts/smoke.sh` 生成流量，等待 Vector flush |
| Agent 诊断失败 | 未配置模型密钥 | 设置 `TRACEPILOT_API_KEY` 或 `DEEPSEEK_API_KEY` |

## 8. 发布

1. 更新 `CHANGELOG.md` 与 `agent/config/deployments.yaml`；
2. 执行 `mvn clean verify` 与 `cd agent && pytest`；
3. 构建镜像并打 tag；
4. 通过 CI/CD 部署，保留发布记录供 Agent 做变更关联。
