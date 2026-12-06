from __future__ import annotations

from tracepilot.core.tools import ToolRegistry, ToolSpec
from tracepilot.tools import control, knowledge, observability
from tracepilot.tools.models import (
    CreateTicketArgs,
    GetTraceArgs,
    ListDeploymentsArgs,
    ListMetricsArgs,
    NoArgs,
    QueryMetricsArgs,
    QuerySqlArgs,
    RecallSimilarArgs,
    SearchLogsArgs,
    SearchRunbooksArgs,
    SubmitDiagnosisArgs,
    TopologyArgs,
    UpdatePlanArgs,
)


def build_registry() -> ToolRegistry:
    r = ToolRegistry()

    r.register(ToolSpec(
        "list_services",
        "列出所有服务及其 tier、owner、直接依赖。开始排查时若不确定服务名，先调用本工具。",
        NoArgs,
        observability.enumerate_services,
        max_result_chars=5000,
        tags=("observability", "discovery"),
    ))
    r.register(ToolSpec(
        "list_metrics",
        "列出某个服务（或全部服务）可查询的指标名。query_metrics 报未知指标时用它确认可用指标。",
        ListMetricsArgs,
        observability.list_metrics,
        max_result_chars=4000,
        tags=("observability", "discovery"),
    ))
    r.register(ToolSpec(
        "query_metrics",
        "查询服务指标时间序列，返回基线、min/max/p95、异常起点和降采样点。"
        "先查 error_rate / p95 / qps 定位现象，再下钻 http_5xx、http_4xx、slow_count、"
        "success_rate、p99、avg。数据来自 ClickHouse access_log 的聚合结果。"
        "默认回溯 60 分钟，可用 minutes/start/end 调整。",
        QueryMetricsArgs,
        observability.query_metrics,
        max_result_chars=7000,
        tags=("observability", "metrics"),
    ))
    r.register(ToolSpec(
        "search_logs",
        "检索访问日志，返回按次数聚合的错误签名和样本。支持 service/keyword/level/trace_id + "
        "minutes。ERROR/WARN 优先；拿到 sample_trace 后用 get_trace 下钻。",
        SearchLogsArgs,
        observability.search_logs,
        max_result_chars=9000,
        tags=("observability", "logs"),
    ))
    r.register(ToolSpec(
        "get_trace",
        "按 trace_id 返回调用树（topbiz→service）、每层耗时、状态、错误信息。"
        "调用链由同一 trace_id 的访问日志重建，用于定位最深失败点。",
        GetTraceArgs,
        observability.get_trace,
        max_result_chars=9000,
        tags=("observability", "trace"),
    ))
    r.register(ToolSpec(
        "list_deployments",
        "查询 deployments.yaml 中的最近发布/配置变更，标注是否发生在锚点前 60 分钟内"
        "（suspicious=true）。5xx、401、429、OOM、锁等待等场景必须核对变更。",
        ListDeploymentsArgs,
        observability.list_deployments,
        max_result_chars=6000,
        tags=("observability", "change"),
    ))
    r.register(ToolSpec(
        "get_service_topology",
        "返回服务的上下游依赖、tier、owner、可用指标。用于判断故障是服务自身还是依赖/网络问题。",
        TopologyArgs,
        observability.get_service_topology,
        max_result_chars=5000,
        tags=("observability", "topology"),
    ))
    r.register(ToolSpec(
        "run_readonly_sql",
        "对可观测性数据仓库执行只读 SELECT，适合自定义聚合。仅允许白名单表；禁止分号、注释、"
        "写操作；最多返回 100 行。优先使用专用工具，只有它们无法表达聚合时再用本工具。",
        QuerySqlArgs,
        lambda args, ctx: observability.execute_readonly(ctx.db_path, args.sql, args.max_rows),
        max_result_chars=7000,
        tags=("observability", "sql"),
    ))
    r.register(ToolSpec(
        "search_runbooks",
        "检索处置手册（runbook），返回相关片段。用在已定位候选方向后验证处置步骤，"
        "不要用 runbook 代替现场证据。",
        SearchRunbooksArgs,
        knowledge.search_runbooks,
        max_result_chars=6000,
        tags=("knowledge", "rag"),
    ))
    r.register(ToolSpec(
        "recall_similar_incidents",
        "从情景记忆中召回历史相似故障（症状、根因、处置、置信度、被复用次数）。"
        "用于形成候选假设，结论仍需当前窗口取证。",
        RecallSimilarArgs,
        knowledge.recall_similar_incidents,
        max_result_chars=6000,
        tags=("memory", "rag"),
    ))
    r.register(ToolSpec(
        "update_plan",
        "维护显式排查计划（步骤、当前进度、阶段结论）。计划写入 case_file，"
        "上下文压缩时不会丢失。建议在开始和每次方向变化时调用。",
        UpdatePlanArgs,
        control.update_plan,
        tags=("control", "planning"),
    ))
    r.register(ToolSpec(
        "submit_diagnosis",
        "提交最终诊断并结束任务。必须给出根因服务/类别/严重度/置信度/证据列表/处置建议。"
        "evidence 必须来自实际工具观测；没有证据会被拒绝。",
        SubmitDiagnosisArgs,
        control.submit_diagnosis,
        max_result_chars=4000,
        tags=("control", "terminal"),
    ))
    r.register(ToolSpec(
        "create_incident_ticket",
        "在本地工单系统创建故障工单。仅在用户明确要求创建工单时调用；"
        "这是对外可见的写操作，会触发人工审批；会话被标记污点时会拒绝。",
        CreateTicketArgs,
        control.create_incident_ticket,
        effect="reversible_write",
        is_egress=True,
        max_result_chars=2000,
        tags=("control", "write"),
    ))
    return r
