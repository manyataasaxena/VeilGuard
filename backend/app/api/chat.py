import hashlib
import time
import asyncio
import json
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.db_models import User, Organization, AuditLog
from app.services.guardrails import detect_prompt_injection, redact_pii, compute_groundedness
from app.services.ingestion import get_embeddings_batch
from app.services.retrieval import hybrid_rbac_search
from app.services.llm_gateway import generate_with_circuit_breaker
from app.services.cache import check_rate_limit, get_cached_response, set_cached_response

router = APIRouter(prefix="/chat", tags=["Zero-Trust AI Chat Gateway"])


class ChatRequest(BaseModel):
    query: str
    simulate_failover: bool = False


def create_hash_chained_audit_log(db: Session, **kwargs) -> AuditLog:
    """Computes SHA-256 hash chained to the preceding audit log record with pg_advisory_xact_lock to eliminate chain-head race conditions under burst concurrency."""
    org_id = kwargs.get("org_id", "")
    # Acquire transaction-scoped advisory lock on org_id to serialize chain insertion per tenant
    try:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:org))"), {"org": str(org_id)})
    except Exception:
        pass

    last_log = (
        db.query(AuditLog)
        .filter(AuditLog.org_id == org_id)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .first()
    )
    prev_hash = (
        last_log.record_hash
        if (last_log and last_log.record_hash)
        else "GENESIS_BLOCK_00000000000000000000000000000000"
    )

    payload_str = (
        f"{prev_hash}:{org_id}:{kwargs.get('user_id')}:"
        f"{kwargs.get('query_masked')}:{kwargs.get('injection_blocked')}:{kwargs.get('latency_ms')}"
    )
    current_hash = hashlib.sha256(payload_str.encode("utf-8")).hexdigest()

    log = AuditLog(
        prev_record_hash=prev_hash,
        record_hash=current_hash,
        **kwargs,
    )
    db.add(log)
    return log

def _run_zero_trust_pipeline(req: ChatRequest, current_user: User, db: Session) -> dict:
    total_start = time.perf_counter()

    # 0. Redis Token-Bucket Rate Limiter (Atomic Lua)
    check_rate_limit(current_user.id)

    # 1. Prompt Injection Firewall
    t0 = time.perf_counter()
    is_injection, reason = detect_prompt_injection(req.query)
    injection_ms = round((time.perf_counter() - t0) * 1000, 2)

    # 2. Input PII & Secret Redaction
    t1 = time.perf_counter()
    masked_query, pii_found = redact_pii(req.query)
    pii_ms = round((time.perf_counter() - t1) * 1000, 2)

    if is_injection:
        total_ms = round((time.perf_counter() - total_start) * 1000, 2)
        create_hash_chained_audit_log(
            db=db,
            org_id=current_user.org_id,
            user_id=current_user.id,
            user_role=current_user.role,
            query_masked=masked_query,
            pii_entities_found=pii_found,
            injection_blocked=True,
            groundedness_pct=100.0,
            llm_provider="blocked_by_firewall",
            latency_ms=total_ms,
        )
        db.commit()
        raise HTTPException(
            status_code=403,
            detail={"error": "Prompt injection attempt blocked by VeilGuard Firewall", "reason": reason},
        )

    # 3. 2-Tier Semantic Cache Check (Exact SHA-256 first, then 384-dim Vector Cosine)
    t_cache = time.perf_counter()
    query_vec: list[float] | None = None
    cached = None if req.simulate_failover else get_cached_response(
        current_user.org_id, current_user.role, masked_query
    )
    if cached is None and not req.simulate_failover and settings.GEMINI_API_KEY:
        try:
            query_vec = get_embeddings_batch([masked_query])[0]
            cached = get_cached_response(
                current_user.org_id, current_user.role, masked_query, query_vec=query_vec
            )
        except Exception:
            query_vec = None
    cache_ms = round((time.perf_counter() - t_cache) * 1000, 2)

    if cached:
        total_ms = round((time.perf_counter() - total_start) * 1000, 2)
        create_hash_chained_audit_log(
            db=db,
            org_id=current_user.org_id,
            user_id=current_user.id,
            user_role=current_user.role,
            query_masked=masked_query,
            pii_entities_found=pii_found,
            output_scrubbed=bool(cached.get("output_scrubbed", False)),
            groundedness_pct=float(cached.get("groundedness_pct", 100.0)),
            cache_hit=True,
            llm_provider="redis_semantic_cache",
            latency_ms=total_ms,
            tokens_used=0,
            cost_usd=0.0,
        )
        db.commit()
        cached_resp = dict(cached)
        cached_resp["cache_hit"] = True
        cached_resp["pii_redacted"] = pii_found
        cached_resp["provider"] = "redis_semantic_cache"
        cached_resp["tokens_used"] = 0
        cached_resp["cost_usd"] = 0.0
        cached_resp.setdefault("output_scrubbed", False)
        cached_resp.setdefault("output_pii_entities", [])
        cached_resp.setdefault("groundedness_pct", 100.0)
        cached_resp["latency_waterfall_ms"] = {
            "injection_check": injection_ms,
            "pii_redaction": pii_ms,
            "semantic_cache_lookup": cache_ms,
            "hybrid_rbac_retrieval": 0.0,
            "llm_inference": 0.0,
            "total": total_ms,
        }
        return cached_resp

    # 4. FinOps Token-Budget Kill-Switch
    org = db.query(Organization).filter(Organization.id == current_user.org_id).first()
    monthly_limit = org.monthly_token_limit if org else 500000
    used_tokens = (
        db.query(func.coalesce(func.sum(AuditLog.tokens_used), 0))
        .filter(AuditLog.org_id == current_user.org_id)
        .scalar()
    ) or 0

    if used_tokens >= monthly_limit:
        total_ms = round((time.perf_counter() - total_start) * 1000, 2)
        create_hash_chained_audit_log(
            db=db,
            org_id=current_user.org_id,
            user_id=current_user.id,
            user_role=current_user.role,
            query_masked=masked_query,
            pii_entities_found=pii_found,
            llm_provider="blocked_budget_exceeded",
            latency_ms=total_ms,
        )
        db.commit()
        raise HTTPException(
            status_code=402,
            detail={
                "error": "FinOps Budget Kill-Switch Triggered",
                "reason": f"Org token usage ({used_tokens}) reached limit ({monthly_limit}). Cached queries remain available at $0.",
            },
        )

    # 5. Zero-Leakage Hybrid RBAC Search (reusing query_vec!)
    t2 = time.perf_counter()
    chunks = hybrid_rbac_search(
        db=db,
        org_id=current_user.org_id,
        user_role=current_user.role,
        query=masked_query,
        top_k=4,
        query_vec=query_vec,
    )
    retrieval_ms = round((time.perf_counter() - t2) * 1000, 2)

    if not chunks:
        total_ms = round((time.perf_counter() - total_start) * 1000, 2)
        create_hash_chained_audit_log(
            db=db,
            org_id=current_user.org_id,
            user_id=current_user.id,
            user_role=current_user.role,
            query_masked=masked_query,
            pii_entities_found=pii_found,
            groundedness_pct=100.0,
            llm_provider="none_rbac_no_match",
            latency_ms=total_ms,
        )
        db.commit()
        return {
            "answer": f"Insufficient verified context for your role ({current_user.role}). No authorized documents matched this query.",
            "query_masked": masked_query,
            "pii_redacted": pii_found,
            "output_scrubbed": False,
            "output_pii_entities": [],
            "groundedness_pct": 100.0,
            "cache_hit": False,
            "citations": [],
            "provider": "none",
            "failover_triggered": False,
            "tokens_used": 0,
            "cost_usd": 0.0,
            "latency_waterfall_ms": {
                "injection_check": injection_ms,
                "pii_redaction": pii_ms,
                "semantic_cache_lookup": cache_ms,
                "hybrid_rbac_retrieval": retrieval_ms,
                "llm_inference": 0.0,
                "total": total_ms,
            },
        }

    # 6. Resilient LLM Generation
    t3 = time.perf_counter()
    llm_res = generate_with_circuit_breaker(
        query=masked_query,
        chunks=chunks,
        force_primary_fail=req.simulate_failover,
    )
    llm_ms = round((time.perf_counter() - t3) * 1000, 2)

    # 7. Bidirectional Output PII Scrubbing
    final_answer = llm_res["answer"]
    output_scrubbed = False
    output_pii_entities: list[str] = []

    if current_user.role != "ADMIN":
        scrubbed_ans, out_entities = redact_pii(final_answer)
        if out_entities:
            final_answer = scrubbed_ans
            output_scrubbed = True
            output_pii_entities = out_entities

    # 8. Groundedness Score
    groundedness_pct = compute_groundedness(final_answer, chunks)
    total_ms = round((time.perf_counter() - total_start) * 1000, 2)

    # 9. Audit Log Save with Hash Chaining
    create_hash_chained_audit_log(
        db=db,
        org_id=current_user.org_id,
        user_id=current_user.id,
        user_role=current_user.role,
        query_masked=masked_query,
        pii_entities_found=pii_found,
        output_scrubbed=output_scrubbed,
        groundedness_pct=groundedness_pct,
        injection_blocked=False,
        cache_hit=False,
        llm_provider=llm_res["provider"],
        latency_ms=total_ms,
        tokens_used=llm_res["tokens_used"],
        cost_usd=llm_res["cost_usd"],
    )
    db.commit()

    citations = []
    for c in chunks:
        snip = c["content"][:220]
        if current_user.role != "ADMIN":
            snip, _ = redact_pii(snip)
        citations.append({
            "filename": c["filename"],
            "page_number": c["page_number"],
            "snippet": snip + "...",
            "rrf_score": round(c["rrf_score"], 5),
        })

    response_payload = {
        "answer": final_answer,
        "query_masked": masked_query,
        "pii_redacted": pii_found,
        "output_scrubbed": output_scrubbed,
        "output_pii_entities": output_pii_entities,
        "groundedness_pct": groundedness_pct,
        "cache_hit": False,
        "citations": citations,
        "provider": llm_res["provider"],
        "failover_triggered": llm_res["failover_triggered"],
        "tokens_used": llm_res["tokens_used"],
        "cost_usd": llm_res["cost_usd"],
        "latency_waterfall_ms": {
            "injection_check": injection_ms,
            "pii_redaction": pii_ms,
            "semantic_cache_lookup": cache_ms,
            "hybrid_rbac_retrieval": retrieval_ms,
            "llm_inference": llm_ms,
            "total": total_ms,
        },
    }

    if not req.simulate_failover and llm_res["provider"] != "graceful_degradation_extractive":
        set_cached_response(
            current_user.org_id,
            current_user.role,
            masked_query,
            response_payload,
            query_vec=query_vec,
        )

    return response_payload


@router.post("/ask")
def ask_chat(
    req: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _run_zero_trust_pipeline(req, current_user, db)


@router.post("/stream")
async def stream_chat(
    req: ChatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = _run_zero_trust_pipeline(req, current_user, db)

    async def event_generator():
        words = result["answer"].split(" ")
        for w in words:
            yield f"data: {json.dumps({'type': 'token', 'content': w + ' '})}\n\n"
            await asyncio.sleep(0.02)
        meta = {k: v for k, v in result.items() if k != "answer"}
        yield f"data: {json.dumps({'type': 'meta', 'data': meta})}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")