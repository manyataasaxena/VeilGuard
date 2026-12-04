from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker, declarative_base
import redis
from app.core.config import settings

engine = create_engine(
    settings.sqlalchemy_database_url,
    pool_pre_ping=True,
    pool_size=15,
    max_overflow=25,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

redis_url = settings.REDIS_URL.strip()
if redis_url.startswith("redis://") and "upstash.io" in redis_url:
    redis_url = redis_url.replace("redis://", "rediss://", 1)

redis_client = redis.from_url(
    redis_url,
    decode_responses=True,
    protocol=2,
    socket_connect_timeout=5,
    socket_timeout=5,
)


def run_safe_migrations():
    """Live Neon DB mein purana data delete kiye bina naye columns safely add karta hai."""
    stmts = [
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS pii_risks JSONB DEFAULT '[]'::jsonb;",
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS output_scrubbed BOOLEAN DEFAULT FALSE;",
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS groundedness_pct DOUBLE PRECISION DEFAULT 100.0;",
    ]
    with engine.begin() as conn:
        for s in stmts:
            conn.execute(text(s))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()