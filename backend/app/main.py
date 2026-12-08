from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, PlainTextResponse
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.core.database import get_db, redis_client, engine, Base, run_safe_migrations
from app.models import db_models  # noqa: F401
from app.models.db_models import AuditLog
from app.api import auth, documents, chat, admin


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        with engine.begin() as _conn:
            _conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        Base.metadata.create_all(bind=engine)
        run_safe_migrations()
    except Exception as e:
        print(f"[Lifespan Startup Warning] DB Init: {e}")
    yield


app = FastAPI(title="VeilGuard AI Gateway", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(chat.router)
app.include_router(admin.router)


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs")


@app.get("/health")
def health_check(db: Session = Depends(get_db)):
    db.execute(text("SELECT 1"))
    try:
        redis_ok = bool(redis_client.ping())
    except Exception:
        redis_ok = False
    return {
        "status": "ok" if redis_ok else "degraded",
        "service": "VeilGuard Gateway",
        "postgres_connected": True,
        "redis_connected": redis_ok,
    }


@app.get("/metrics", response_class=PlainTextResponse)
def prometheus_metrics(db: Session = Depends(get_db)):
    """Prometheus-compatible observability exposition endpoint."""
    logs = db.query(AuditLog).all()
    total = len(logs)
    cache_hits = sum(1 for l in logs if l.cache_hit)
    injections = sum(1 for l in logs if l.injection_blocked)
    pii_events = sum(1 for l in logs if l.pii_entities_found)
    output_scrubs = sum(1 for l in logs if l.output_scrubbed)
    tokens = sum(l.tokens_used or 0 for l in logs)
    avg_ms = round(sum(l.latency_ms or 0.0 for l in logs) / total, 2) if total else 0.0

    lines = [
        "# HELP veilguard_requests_total Total requests logged by the security gateway",
        "# TYPE veilguard_requests_total counter",
        f"veilguard_requests_total {total}",
        "# HELP veilguard_cache_hits_total Total Redis cache hits served at zero LLM cost",
        "# TYPE veilguard_cache_hits_total counter",
        f"veilguard_cache_hits_total {cache_hits}",
        "# HELP veilguard_injections_blocked_total Total prompt injection attacks blocked (HTTP 403)",
        "# TYPE veilguard_injections_blocked_total counter",
        f"veilguard_injections_blocked_total {injections}",
        "# HELP veilguard_pii_events_total Total requests with PII entities masked",
        "# TYPE veilguard_pii_events_total counter",
        f"veilguard_pii_events_total {pii_events}",
        "# HELP veilguard_output_scrubs_total Total post-LLM outputs scrubbed for non-ADMIN roles",
        "# TYPE veilguard_output_scrubs_total counter",
        f"veilguard_output_scrubs_total {output_scrubs}",
        "# HELP veilguard_tokens_total Cumulative LLM tokens consumed across orgs",
        "# TYPE veilguard_tokens_total counter",
        f"veilguard_tokens_total {tokens}",
        "# HELP veilguard_latency_avg_ms Mean request pipeline latency in milliseconds",
        "# TYPE veilguard_latency_avg_ms gauge",
        f"veilguard_latency_avg_ms {avg_ms}",
    ]
    return "\n".join(lines) + "\n"