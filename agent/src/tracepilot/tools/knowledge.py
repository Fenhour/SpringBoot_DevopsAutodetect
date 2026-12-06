from __future__ import annotations

from tracepilot.core.tools import ToolContext


def search_runbooks(args, ctx: ToolContext) -> dict:
    hits = ctx.memory.search_runbooks(args.query, top_k=args.top_k)
    if ctx.bus:
        ctx.bus.emit("retrieval", tool="search_runbooks", query=args.query, hits=len(hits))
    if ctx.case_file:
        for h in hits:
            ctx.case_file.add_unique("references", f"runbook {h.id} {h.title}")
    return {
        "query": args.query,
        "results": [
            {
                "id": h.id,
                "title": h.title,
                "score": round(h.score, 3),
                "snippet": h.snippet,
                "tags": h.payload.get("tags", ""),
            }
            for h in hits
        ],
        "note": "runbook 是处置建议来源，不是现场证据；结论仍需现场指标/日志/trace 支撑。",
    }


def recall_similar_incidents(args, ctx: ToolContext) -> dict:
    hits = ctx.memory.recall_incidents(args.symptom, top_k=args.top_k)
    if ctx.bus:
        ctx.bus.emit("memory_read", kind="episodic", count=len(hits))
    if ctx.case_file:
        for h in hits:
            ctx.case_file.add_unique(
                "references",
                f"历史事件 {h.payload['id']} {h.payload['service']} {h.payload['root_cause'][:120]}",
            )
    return {
        "symptom": args.symptom,
        "results": [
            {
                "id": h.payload.get("external_id") or h.payload["id"],
                "service": h.payload["service"],
                "category": h.payload["category"],
                "symptom": h.payload["symptom"],
                "root_cause": h.payload["root_cause"],
                "fix": h.payload["fix"],
                "confidence": h.payload["confidence"],
                "verified": bool(h.payload["verified"]),
                "seen_count": h.payload["seen_count"],
                "score": round(h.score, 3),
            }
            for h in hits
        ],
        "note": "历史事件是类比参考，不能替代对当前窗口的取证。",
    }
