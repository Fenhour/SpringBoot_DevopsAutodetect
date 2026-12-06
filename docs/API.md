# API 参考

统一入口为 **TopBiz `:8080`**，内部服务 `user/message/log` 只暴露 `/internal/*`，通过
`X-Internal-Token` 鉴权。所有业务响应使用：

```json
{"code": 0, "message": "ok", "data": {}}
```

`code != 0` 表示业务错误；HTTP 5xx 表示服务不可用。受保护接口使用 Shiro 会话 Cookie。

## 1. 认证与账号

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/register` | 注册；支持用户名、邮箱、手机号凭证 |
| POST | `/api/v1/register/email_code` | 发送邮箱验证码 |
| POST | `/api/v1/register/phone_code` | 发送手机验证码 |
| POST | `/api/v1/login` | 登录 |
| POST | `/api/v1/logout` | 登出 |
| POST | `/api/v1/deregister` | 注销账号 |
| GET | `/api/v1/users/me` | 当前用户档案 |
| PATCH | `/api/v1/users/me` | 更新昵称、扩展属性 |
| POST | `/api/v1/password/change` | 修改密码 |
| GET | `/api/v1/permissions` | 当前用户有效权限码 |
| GET | `/api/v1/groups` | 当前用户所属分组 |

登录请求示例：

```json
{
  "credentialType": "PHONE",
  "credential": "13800000001",
  "password": "Passw0rd!123"
}
```

## 2. 会话与设备

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/sessions` | 在线设备列表 |
| DELETE | `/api/v1/sessions/{sessionId}` | 下线指定会话 |
| DELETE | `/api/v1/sessions/others` | 下线其他设备 |

## 3. 权限与审批

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/v1/permission-applications` | 提交权限申请 |
| GET | `/api/v1/permission-applications` | 查看申请 |
| POST | `/api/v1/permission-applications/{id}/approve` | 审批通过 |
| POST | `/api/v1/permission-applications/{id}/reject` | 驳回 |

管理员接口位于 `/api/v1/admin/**`，覆盖用户、分组、权限与分组权限的增删改查；均要求 admin 角色。

## 4. 消息

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/api/v1/templates` | 模板列表 / 创建 |
| GET/PUT/DELETE | `/api/v1/templates/{id}` | 模板详情 / 更新 / 删除 |
| GET/POST | `/api/v1/msg/carriers` | 通道载体列表 / 创建 |
| PUT/DELETE | `/api/v1/msg/carriers/{id}` | 更新 / 删除载体 |
| POST | `/api/v1/send/instant` | 即时发送 |
| GET | `/api/v1/messages` | 发送记录 |

通道类型：`IN_APP`、`EMAIL`、`TENCENT_SMS`。短信/邮件需要对应服务商配置。

## 5. 日志与指标

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/log` | 当前用户审计日志（MySQL） |
| GET | `/api/v1/log/ops/query` | 访问日志查询（ClickHouse） |
| POST | `/api/v1/log/ops/query` | 复杂条件查询 |
| POST | `/api/v1/log/ops/export` | 导出 CSV / JSON / TXT |
| GET | `/api/v1/log/metrics` | 指标查询 |
| GET | `/api/v1/log/metrics/config` | 读取阈值配置 |
| PUT | `/api/v1/log/metrics/config` | 更新阈值配置 |

运维日志查询参数：

| 参数 | 说明 |
|---|---|
| `service_names` / `service_name` | 服务名（`topbiz`、`user`、`message`、`log`） |
| `trace_id` | 按链路过滤 |
| `level` | `INFO` / `WARN` / `ERROR` |
| `http_status_min` / `http_status_max` | 状态码范围 |
| `cost_ms_min` | 慢请求阈值 |
| `start_time` / `end_time` | 毫秒时间戳或 ISO-8601 |
| `time_range` | `1h` / `24h` / `7d` / `30d` |
| `keyword` | URI、请求参数、响应体模糊匹配 |
| `page` / `size` | 分页 |

指标名：`pv`、`qps`、`error_rate`、`error_count`、`http_5xx`、`http_4xx`、
`slow_count`、`p95`、`p99`、`avg`、`success_rate`、`api_calls`，以及 TopN 类指标
`slowest_api`、`ip_request_topn`、`ip_error_topn`。

## 6. Agent API

Agent 默认监听 `:8000`（Compose 映射 `:8090`）。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | 健康检查 |
| GET | `/api/spring/health` | ClickHouse 与服务拓扑状态 |
| POST | `/api/sync` | 同步 ClickHouse 证据窗口 |
| POST | `/api/autodetect/scan` | 巡检并生成 Finding |
| GET | `/api/findings` | Finding 列表 |
| POST | `/api/sessions` | 启动一次诊断 |
| GET | `/api/sessions/{id}` | 会话快照 |
| GET | `/api/sessions/{id}/events` | SSE 事件流 |
| GET | `/api/sessions/{id}/trace` | Span 树；`?format=otel` 导出 OTLP |
| GET | `/api/sessions/{id}/metrics` | 行为指标 |

启动诊断：

```json
{"finding_id": "F-user-service-1a2b3c4d5e", "provider": "live"}
```

## 7. 内部接口

内部服务仅接受带 `X-Internal-Token` 的请求：

- `POST /internal/log/record`、`GET /internal/log/{userId}/query`
- `GET|POST /internal/log/ops/query`、`GET /internal/log/metrics`
- `POST /internal/log/ops/export`、`GET|PUT /internal/log/metrics/config`

生产环境必须通过环境变量替换默认 Token，并在网络层限制访问来源。
