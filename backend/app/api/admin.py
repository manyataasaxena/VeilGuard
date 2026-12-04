from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.db_models import User, Organization, AuditLog

router = APIRouter(prefix="/admin", tags=["FinOps & Security Analytics"])


class BudgetUpdateRequest(BaseModel):
    monthly_token_limit: int


@router.get("/analytics")
def get_analytics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    org = db.query(Organization).filter(Organization.id == current_user.org_id).first()
    monthly_limit = org.monthly_token_limit if org else 500000

    logs = db.query(AuditLog).filter(AuditLog.org_id == current_user.org_id).all()
    total = len(logs)
    cache_hits = sum(1 for l in logs if l.cache_hit)
    injections_blocked = sum(1 for l in logs if l.injection_blocked)
    pii_events = sum(1 for l in logs if l.pii_entities_found)
    output_scrubbed_count = sum(1 for l in logs if l.output_scrubbed)
    total_tokens = sum(l.tokens_used or 0 for l in logs)
    total_cost = round(sum(l.cost_usd or 0.0 for l in logs), 6)

    grounded_scores = [
        l.groundedness_pct for l in logs
        if not l.injection_blocked and l.groundedness_pct is not None
    ]
    avg_groundedness = round(sum(grounded_scores) / len(grounded_scores), 1) if grounded_scores else 100.0

    non_cached_latencies = [l.latency_ms for l in logs if not l.cache_hit and not l.injection_blocked and l.latency_ms]
    cached_latencies = [l.latency_ms for l in logs if l.cache_hit and l.latency_ms]

    avg_llm_ms = round(sum(non_cached_latencies) / len(non_cached_latencies), 2) if non_cached_latencies else 0.0
    avg_cache_ms = round(sum(cached_latencies) / len(cached_latencies), 2) if cached_latencies else 0.0
    avg_cost_per_call = (total_cost / len(non_cached_latencies)) if non_cached_latencies else 0.00045
    estimated_saved_usd = round(cache_hits * avg_cost_per_call, 6)
    budget_used_pct = round((total_tokens / monthly_limit) * 100, 1) if monthly_limit > 0 else 100.0

    providers: dict[str, int] = {}
    for l in logs:
        providers[l.llm_provider] = providers.get(l.llm_provider, 0) + 1

    return {
        "total_queries": total,
        "cache_hits": cache_hits,
        "cache_hit_rate_pct": round((cache_hits / total) * 100, 1) if total else 0.0,
        "injections_blocked": injections_blocked,
        "pii_redactions": pii_events,
        "output_scrubbed_count": output_scrubbed_count,
        "avg_groundedness_pct": avg_groundedness,
        "total_tokens": total_tokens,
        "monthly_token_limit": monthly_limit,
        "budget_used_pct": budget_used_pct,
        "total_cost_usd": total_cost,
        "estimated_cost_saved_usd": estimated_saved_usd,
        "avg_llm_latency_ms": avg_llm_ms,
        "avg_cache_latency_ms": avg_cache_ms,
        "provider_breakdown": providers,
    }


@router.patch("/budget")
def update_budget(
    req: BudgetUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Only ADMIN can update token budget")
    if req.monthly_token_limit < 0:
        raise HTTPException(status_code=400, detail="Token limit cannot be negative")

    org = db.query(Organization).filter(Organization.id == current_user.org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    org.monthly_token_limit = req.monthly_token_limit
    db.commit()
    return {"org": org.name, "monthly_token_limit": org.monthly_token_limit}


@router.get("/audit-logs")
def get_audit_logs(
    limit: int = 30,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Only ADMIN can view full audit logs")

    rows = (
        db.query(AuditLog)
        .filter(AuditLog.org_id == current_user.org_id)
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "user_role": r.user_role,
            "query_masked": r.query_masked,
            "pii_entities_found": r.pii_entities_found,
            "output_scrubbed": bool(r.output_scrubbed),
            "groundedness_pct": r.groundedness_pct if r.groundedness_pct is not None else 100.0,
            "injection_blocked": r.injection_blocked,
            "cache_hit": r.cache_hit,
            "llm_provider": r.llm_provider,
            "latency_ms": r.latency_ms,
            "tokens_used": r.tokens_used,
            "cost_usd": r.cost_usd,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]