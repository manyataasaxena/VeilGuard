import time
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from redis.exceptions import RedisError
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db, redis_client
from app.core.security import (
    ALGORITHM,
    ACCESS_TOKEN_EXPIRE_MINUTES,
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
    revoke_token_jti,
    is_token_revoked,
    get_current_user,
)
from app.models.db_models import Organization, User

router = APIRouter(prefix="/auth", tags=["Authentication & RBAC"])

VALID_ROLES = {"ADMIN", "FINANCE", "HR", "INTERN"}


class RegisterRequest(BaseModel):
    org_name: str
    full_name: str
    email: str
    password: str
    role: str = "INTERN"


class LoginRequest(BaseModel):
    email: str
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class RoleUpdateRequest(BaseModel):
    role: str


@router.post("/register")
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    role = req.role.upper()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=f"Role must be one of {VALID_ROLES}")

    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")

    org = db.query(Organization).filter(Organization.name == req.org_name).first()
    if not org:
        org = Organization(name=req.org_name)
        db.add(org)
        db.flush()

    user = User(
        org_id=org.id,
        full_name=req.full_name,
        email=req.email,
        password_hash=hash_password(req.password),
        role=role,
        token_version=1,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    access_token = create_access_token(user.id, user.org_id, user.role, user.email, user.full_name, user.token_version)
    refresh_token = create_refresh_token(user.id, user.org_id, user.role, user.email, user.full_name, user.token_version)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in_seconds": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "token_type": "bearer",
        "user": {"id": user.id, "email": user.email, "role": user.role, "org_id": user.org_id},
    }


@router.post("/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    tv = int(user.token_version or 1)
    access_token = create_access_token(user.id, user.org_id, user.role, user.email, user.full_name, tv)
    refresh_token = create_refresh_token(user.id, user.org_id, user.role, user.email, user.full_name, tv)
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "expires_in_seconds": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
            "org_id": user.org_id,
        },
    }


@router.post("/refresh")
def refresh_access_token(req: RefreshRequest, db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(req.refresh_token, settings.JWT_SECRET, algorithms=[ALGORITHM])
        if payload.get("type") != "refresh":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token type")
        user_id = payload.get("sub")
        jti = payload.get("jti")
        token_tv = int(payload.get("tv", 1))
    except jwt.PyJWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired refresh token")

    if is_token_revoked(jti):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token revoked")

    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    if int(user.token_version or 1) != token_tv:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Refresh token invalidated due to role change")

    new_access = create_access_token(
        user.id, user.org_id, user.role, user.email, user.full_name, int(user.token_version or 1)
    )
    return {
        "access_token": new_access,
        "expires_in_seconds": ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        "token_type": "bearer",
    }


@router.post("/logout")
def logout(current_user=Depends(get_current_user)):
    ttl = 900
    if current_user.exp:
        ttl = max(60, int(current_user.exp - time.time()))
    revoke_token_jti(current_user.jti, ttl_seconds=ttl)
    return {"status": "logged_out", "token_revoked": True}


@router.patch("/users/{user_id}/role")
def update_user_role(
    user_id: str,
    req: RoleUpdateRequest,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Only ADMIN can update user roles")
    new_role = req.role.upper()
    if new_role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=f"Role must be one of {VALID_ROLES}")

    target = db.query(User).filter(User.id == user_id, User.org_id == current_user.org_id).first()
    if not target:
        raise HTTPException(status_code=404, detail="User not found in your organization")

    target.role = new_role
    target.token_version = int(target.token_version or 1) + 1
    db.commit()

    try:
        redis_client.delete(f"veilguard:auth_state:{user_id}")
    except RedisError:
        pass

    return {"user_id": target.id, "new_role": target.role, "token_version": target.token_version}


@router.get("/me")
def get_me(current_user=Depends(get_current_user)):
    return {
        "id": current_user.id,
        "full_name": current_user.full_name,
        "email": current_user.email,
        "role": current_user.role,
        "org_id": current_user.org_id,
    }


@router.post("/demo-seed")
def seed_demo_users(db: Session = Depends(get_db)):
    org = db.query(Organization).filter(Organization.name == "FinCorp Global").first()
    if not org:
        org = Organization(name="FinCorp Global")
        db.add(org)
        db.flush()

    demo_accounts = [
        ("admin@fincorp.com", "Aarav (Admin)", "ADMIN"),
        ("finance@fincorp.com", "Meera (Finance)", "FINANCE"),
        ("intern@fincorp.com", "Rohan (Intern)", "INTERN"),
    ]

    created = []
    for email, name, role in demo_accounts:
        if not db.query(User).filter(User.email == email).first():
            user = User(
                org_id=org.id,
                email=email,
                full_name=name,
                password_hash=hash_password("demo1234"),
                role=role,
                token_version=1,
            )
            db.add(user)
            created.append(email)
    db.commit()

    return {"org": org.name, "newly_created": created, "default_password": "demo1234"}