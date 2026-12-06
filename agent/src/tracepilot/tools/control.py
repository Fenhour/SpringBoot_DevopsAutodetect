from __future__ import annotations

from tracepilot.core.tools import ToolContext, ToolError


def update_plan(args, ctx: ToolContext) -> dict:
    steps = [s.strip() for s in args.steps if s.strip()][:12]
    if not steps:
        raise ToolError("计划至少需要一步")
    if ctx.case_file:
        ctx.case_file.plan = steps
        ctx.case_file.plan_current = min(max(args.current, 0), len(steps))
        ctx.case_file.notes = args.notes[:300]
    if ctx.bus:
        ctx.bus.emit("plan_updated", turn=0, steps=steps, current=args.current,
                     notes=args.notes[:300])
    return {
        "accepted": True,
        "steps": steps,
        "current": args.current,
        "note": "计划已写入 case_file，压缩上下文时会保留。",
    }


def submit_diagnosis(args, ctx: ToolContext) -> dict:
    if not ctx.db.get_service(args.service):
        names = [s["name"] for s in ctx.db.list_services()]
        raise ToolError(f"根因服务 {args.service} 不存在；可选: {', '.join(names)}")
    if not args.evidence:
        raise ToolError(
            "诊断必须引用至少一条实际工具观测作为证据。请先查询指标/日志/trace，再提交。"
        )
    for item in args.evidence:
        if not item.source.strip() or not item.detail.strip():
            raise ToolError("每条 evidence 的 source 与 detail 都不能为空")
    diagnosis = {
        "service": args.service,
        "category": args.category,
        "severity": args.severity.upper(),
        "confidence": round(args.confidence, 3),
        "root_cause": args.root_cause,
        "summary": args.summary,
        "evidence": [e.model_dump() for e in args.evidence],
        "remediation": args.remediation,
    }
    if ctx.case_file:
        ctx.case_file.add_unique("hypotheses", f"{args.service}/{args.category}: {args.root_cause}")
    return {"accepted": True, "diagnosis": diagnosis}


def create_incident_ticket(args, ctx: ToolContext) -> dict:
    ticket_id = ctx.db.insert_ticket(
        ctx.session_id, args.title, args.description, args.severity.upper(),
    )
    return {
        "ticket_id": ticket_id,
        "status": "open",
        "note": "工单已创建；这是本地写操作，生产环境应对接真实工单系统并保留审批记录。",
    }
