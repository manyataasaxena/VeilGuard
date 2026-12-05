from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.core.database import get_db, redis_client, engine, Base, run_safe_migrations
from app.models import db_models  # noqa: F401
from app.api import auth, documents, chat, admin

# 1. Enable pgvector extension & run migrations safely
with engine.begin() as _conn:
    _conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))

Base.metadata.create_all(bind=engine)
run_safe_migrations()

# 2. FastAPI app definition
app = FastAPI(title="VeilGuard AI Gateway", version="1.0.0")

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