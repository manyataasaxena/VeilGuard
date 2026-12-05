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
    """Safely evolves schema AND enforces tamper-resistant append-only triggers on audit_logs."""
    stmts = [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS token_version INTEGER DEFAULT 1;",
        "ALTER TABLE documents ADD COLUMN IF NOT EXISTS pii_risks JSONB DEFAULT '[]'::jsonb;",
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS output_scrubbed BOOLEAN DEFAULT FALSE;",
        "ALTER TABLE audit_logs ADD COLUMN IF NOT EXISTS groundedness_pct DOUBLE PRECISION DEFAULT 100.0;",
        """
        CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is strictly append-only: UPDATE, DELETE, and TRUNCATE are forbidden';
        END;
        $$ LANGUAGE plpgsql;
        """,
        "DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;",
        """
        CREATE TRIGGER trg_audit_logs_immutable
        BEFORE UPDATE OR DELETE ON audit_logs
        FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
        """,
        "DROP TRIGGER IF EXISTS trg_audit_logs_no_truncate ON audit_logs;",
        """
        CREATE TRIGGER trg_audit_logs_no_truncate
        BEFORE TRUNCATE ON audit_logs
        FOR EACH STATEMENT EXECUTE FUNCTION prevent_audit_log_mutation();
        """,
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