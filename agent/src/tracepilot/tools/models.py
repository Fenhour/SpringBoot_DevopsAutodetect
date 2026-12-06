from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class QueryMetricsArgs(BaseModel):
    service: str = Field(description="服务名，例如 user-service、bff-service、log-service")
    metric: str = Field(description="指标名，例如 error_rate、p95_latency_ms、db_pool_used")
    minutes: int = Field(default=60, ge=5, le=720,
                         description="未显式给 start/end 时，向前回溯的分钟数")
    start: str | None = Field(default=None, description="可选，ISO 时间或 epoch 秒")
    end: str | None = Field(default=None, description="可选，ISO 时间或 epoch 秒")


class SearchLogsArgs(BaseModel):
    service: str | None = Field(default=None, description="服务名；留空则跨服务检索")
    keyword: str | None = Field(default=None, description="关键词，匹配 message/uri/参数/响应")
    level: str | None = Field(default=None, description="日志级别，例如 ERROR、WARN")
    trace_id: str | None = Field(default=None, description="按 trace_id 精确检索")
    minutes: int = Field(default=30, ge=1, le=720, description="向前回溯的分钟数")
    limit: int = Field(default=30, ge=1, le=100, description="最多返回多少条样本")


class GetTraceArgs(BaseModel):
    trace_id: str = Field(description="16/32 位十六进制 trace_id")


class ListDeploymentsArgs(BaseModel):
    service: str | None = Field(default=None, description="服务名；留空则查全部服务")
    minutes: int = Field(default=180, ge=5, le=1440, description="向前回溯的分钟数")


class TopologyArgs(BaseModel):
    service: str = Field(description="服务名")


class ListMetricsArgs(BaseModel):
    service: str | None = Field(default=None, description="服务名；留空则列出所有服务")


class QuerySqlArgs(BaseModel):
    sql: str = Field(description="只读 SELECT 语句，仅允许访问白名单表，最多返回 100 行")
    max_rows: int = Field(default=50, ge=1, le=100, description="返回行数上限")


class SearchRunbooksArgs(BaseModel):
    query: str = Field(description="用症状/技术栈/错误关键词描述要查的处置知识")
    top_k: int = Field(default=3, ge=1, le=5, description="返回条数")


class RecallSimilarArgs(BaseModel):
    symptom: str = Field(description="当前故障症状摘要，用于召回历史相似事件")
    top_k: int = Field(default=3, ge=1, le=5, description="返回条数")


class UpdatePlanArgs(BaseModel):
    steps: list[str] = Field(description="当前排查计划的有序步骤")
    current: int = Field(default=0, ge=0, description="当前进行到第几步，从 0 开始")
    notes: str = Field(default="", description="阶段性结论或下一步意图")


class EvidenceItem(BaseModel):
    source: str = Field(max_length=200,
                        description="证据来源，例如 query_metrics(user-service, db_pool_used)")
    detail: str = Field(max_length=800,
                        description="可核验的观测事实，不要只写推断")


class SubmitDiagnosisArgs(BaseModel):
    service: str = Field(description="根因所属服务")
    category: str = Field(description="根因类别，例如 resource_exhaustion / bad_deployment / slow_dependency")
    severity: str = Field(description="P0/P1/P2/P3")
    confidence: float = Field(ge=0.0, le=1.0, description="0-1 的置信度")
    root_cause: str = Field(max_length=500, description="一句话根因结论")
    summary: str = Field(max_length=2000,
                         description="面向工程师的诊断摘要：现象、证据、结论、影响")
    evidence: list[EvidenceItem] = Field(max_length=8,
                                         description="支撑结论的证据列表，必须引用实际工具观测")
    remediation: list[str] = Field(default_factory=list, max_length=8,
                                   description="按优先级排列的处置建议")


class CreateTicketArgs(BaseModel):
    title: str = Field(description="工单标题")
    description: str = Field(description="工单正文，包含诊断摘要与证据")
    severity: str = Field(default="P2", description="P0/P1/P2/P3")


class ServiceArg(BaseModel):
    service: str


class NoArgs(BaseModel):
    pass
