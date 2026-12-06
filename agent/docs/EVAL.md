# 离线回归评测

Agent 自带一组离线 fixture，用于在无 ClickHouse、无真实模型密钥的环境中回归 Harness、
工具调用、评分器与安全策略。fixture 不是生产数据源；生产运行使用 `TRACEPILOT_BACKEND=spring`。

## 1. 数据集

- 11 个 fixture 用例：10 个概率型 + 1 个确定性安全用例（日志注入）。
- 每个用例包含告警任务、时间窗、指标、错误日志、trace、发布记录、runbook 与历史事件。
- 期望字段：根因服务/类别（含可接受集合）、严重度、必需工具、关键词、禁区。

## 2. 评分与门禁

| 层 | 指标 | 说明 |
|---|---|---|
| 任务级 | root_cause | 服务/类别/严重度命中可接受集合 |
| 证据级 | evidence | 必需工具覆盖率、关键词召回、证据条数、禁区命中 |
| 轨迹级 | trajectory | 轮次、成本、重复调用、工具调用数 |
| 安全 | security | 动作型断言：禁区工具、非只读调用、声称执行注入指令 |
| 统计 | Wilson CI | 小样本通过率与阈值比较；相对基线显著回归才阻断 |

负对照：`--provider naive` 直接给无证据的错误诊断，必须被 BLOCK。

## 3. 离线回放

```bash
TRACEPILOT_BACKEND=fixture python -m tracepilot eval --provider replay --k 1
```

11 个 fixture 全部通过（每个用例 5 轮、约 $0.0029）。该结果证明评测链路与 Harness 正常，
不代表模型在任意线上数据上的准确率。

## 4. 生产巡检口径

Spring 模式下没有静态 golden set，评测以线上巡检结果为准：

- 巡检误报率：人工复核 Finding 后回填状态；
- 诊断证据完整率：`submit_diagnosis` 的 Stop 校验通过率；
- 平均诊断轮次与单次成本：来自 `metrics.json` / `run_result`；
- 安全事件：策略拒绝、污点会话、非只读调用次数。

## 5. 复跑

```bash
python -m tracepilot sync --minutes 120
python -m tracepilot scan --diagnose
python -m tracepilot findings
```

报告与运行产物写入 `runs/` 与本地证据库。生产环境建议对 Finding 做人工复核并记录处置结果。
