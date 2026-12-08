import json
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from redis.exceptions import RedisError
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db, redis_client
from app.models.db_models import User

bearer_scheme = HTTPBearer()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 15
REFRESH_TOKEN_EXPIRE_DAYS = 7


def hash_password(password: str) -> str:
    pw_bytes = password.encode("utf-8")[:72]
    return bcrypt.hashpw(pw_bytes, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    pw_bytes = password.encode("utf-8")[:72]
    return bcrypt.checkpw(pw_bytes, hashed.encode("utf-8"))


def create_access_token(
    user_id: str,
    org_id: str,
    role: str,
    email: str = "",
    full_name: str = "",
    token_version: int = 1,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": user_id,
        "org_id": org_id,
        "role": role,
        "email": email,
        "full_name": full_name,
        "tv": token_version,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "exp": expire,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def create_refresh_token(
    user_id: str,
    org_id: str,
    role: str,
    email: str = "",
    full_name: str = "",
    token_version: int = 1,
) -> str:
    now = datetime.now(timezone.utc)
    expire = now + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": user_id,
        "org_id": org_id,
        "role": role,
        "email": email,
        "full_name": full_name,
        "tv": token_version,
        "type": "refresh",
        "jti": str(uuid.uuid4()),
        "exp": expire,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def revoke_token_jti(jti: str, ttl_seconds: int = 900) -> None:
    if not jti:
        return
    try:
        redis_client.setex(f"veilguard:denylist:{jti}", max(60, ttl_seconds), "1")
    except RedisError:
        pass


def is_token_revoked(jti: str | None) -> bool:
    if not jti:
        return False
    try:
        return redis_client.get(f"veilguard:denylist:{jti}") == "1"
    except RedisError:
        return False


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, settings.JWT_SECRET, algorithms=[ALGORITHM])
        if payload.get("type", "access") != "access":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type")
        user_id = payload.get("sub")
        org_id = payload.get("org_id")
        token_tv = int(payload.get("tv", 1))
        jti = payload.get("jti")
        if not user_id or not org_id:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    if is_token_revoked(jti):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has been logged out / revoked")

    cache_key = f"veilguard:auth_state:{user_id}"
    live_role = None
    live_tv = None

    try:
        cached = redis_client.get(cache_key)
        if cached:
            state = json.loads(cached)
            live_role = state["role"]
            live_tv = int(state["tv"])
    except (RedisError, ValueError, KeyError):
        pass

    if live_role is None or live_tv is None:
        row = db.query(User).filter(User.id == user_id).first()
        if not row:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User no longer exists")
        live_role = row.role
        live_tv = int(row.token_version or 1)
        try:
            redis_client.setex(cache_key, 30, json.dumps({"role": live_role, "tv": live_tv}))
        except RedisError:
            pass

    if live_tv != token_tv:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated due to role or permission update",
        )

    return SimpleNamespace(
        id=user_id,
        org_id=org_id,
        role=live_role,
        email=payload.get("email", ""),
        full_name=payload.get("full_name", live_role),
        jti=jti,
        exp=payload.get("exp"),
    )