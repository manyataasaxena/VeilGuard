from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, Query
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.db_models import User, Document
from app.services.ingestion import ingest_pdf_document
from app.services.retrieval import hybrid_rbac_search
from app.services.cache import invalidate_org_cache

router = APIRouter(prefix="/docs", tags=["Documents & Hybrid RBAC Search"])

MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MB limit taaki server OOM na ho


@router.post("/upload")
async def upload_document(
    file: UploadFile = File(...),
    allowed_roles: str = Form("ADMIN,FINANCE"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Only ADMIN can upload documents")

    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")

    file_bytes = await file.read()
    if len(file_bytes) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF file exceeds 10MB size limit")

    roles_list = [r.strip().upper() for r in allowed_roles.split(",") if r.strip()]

    doc = ingest_pdf_document(
        db=db,
        org_id=current_user.org_id,
        user_id=current_user.id,
        filename=file.filename,
        file_bytes=file_bytes,
        allowed_roles=roles_list,
    )
    # Naya doc aate hi purana Redis cache invalidate karo
    invalidate_org_cache(current_user.org_id)

    return {
        "id": doc.id,
        "filename": doc.filename,
        "allowed_roles": doc.allowed_roles,
        "pii_risks": doc.pii_risks or [],
        "total_pages": doc.total_pages,
        "status": doc.status,
    }


@router.get("/list")
def list_documents(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    docs = (
        db.query(Document)
        .filter(
            Document.org_id == current_user.org_id,
            Document.allowed_roles.any(current_user.role),
        )
        .order_by(Document.created_at.desc())
        .all()
    )
    return [
        {
            "id": d.id,
            "filename": d.filename,
            "allowed_roles": d.allowed_roles,
            "pii_risks": d.pii_risks or [],
            "total_pages": d.total_pages,
            "status": d.status,
        }
        for d in docs
    ]


@router.get("/search")
def search_documents(
    q: str = Query(..., min_length=2),
    mode: str = Query("rerank", pattern="^(dense|bm25|hybrid|rerank)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    results = hybrid_rbac_search(
        db=db,
        org_id=current_user.org_id,
        user_role=current_user.role,
        query=q,
        top_k=5,
        mode=mode,
    )
    return {
        "query": q,
        "mode": mode,
        "user_role": current_user.role,
        "results_count": len(results),
        "results": results,
    }


@router.delete("/{doc_id}")
def delete_document(
    doc_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.role != "ADMIN":
        raise HTTPException(status_code=403, detail="Only ADMIN can delete documents")
    doc = (
        db.query(Document)
        .filter(Document.id == doc_id, Document.org_id == current_user.org_id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    db.delete(doc)
    db.commit()
    # Doc delete hote hi stale Redis cache turant invalidate karo
    invalidate_org_cache(current_user.org_id)
    return {"deleted": doc_id, "filename": doc.filename}