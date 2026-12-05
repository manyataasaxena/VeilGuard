import io
import httpx
from pypdf import PdfReader
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models.db_models import Document, DocumentChunk
from app.services.guardrails import redact_pii, detect_prompt_injection


def chunk_text(text: str, chunk_size: int = 700, overlap: int = 120) -> list[str]:
    clean = " ".join(text.split())
    if not clean:
        return []
    chunks = []
    start = 0
    while start < len(clean):
        end = start + chunk_size
        chunks.append(clean[start:end])
        if end >= len(clean):
            break
        start = end - overlap
    return chunks


def get_embeddings_batch(texts: list[str]) -> list[list[float]]:
    """
    Uses Gemini embedding-001 with Matryoshka Representation Learning (MRL)
    sliced down to 384 dimensions via outputDimensionality to optimize pgvector index size.
    """
    if not texts:
        return []
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-001:batchEmbedContents"
    headers = {
        "x-goog-api-key": settings.GEMINI_API_KEY,
        "Content-Type": "application/json",
    }
    all_embeddings: list[list[float]] = []

    for i in range(0, len(texts), 20):
        batch = texts[i : i + 20]
        payload = {
            "requests": [
                {
                    "model": "models/gemini-embedding-001",
                    "content": {"parts": [{"text": t}]},
                    "outputDimensionality": 384,
                }
                for t in batch
            ]
        }
        resp = None
        for attempt in range(2):
            try:
                resp = httpx.post(url, headers=headers, json=payload, timeout=30.0)
                resp.raise_for_status()
                break
            except (httpx.RemoteProtocolError, httpx.TimeoutException):
                if attempt == 1:
                    raise
        resp.raise_for_status()
        data = resp.json()
        for item in data["embeddings"]:
            all_embeddings.append(item["values"])

    return all_embeddings


def ingest_pdf_document(
    db: Session,
    org_id: str,
    user_id: str,
    filename: str,
    file_bytes: bytes,
    allowed_roles: list[str],
) -> Document:
    reader = PdfReader(io.BytesIO(file_bytes))
    doc = Document(
        org_id=org_id,
        uploaded_by=user_id,
        filename=filename,
        allowed_roles=allowed_roles,
        pii_risks=[],
        status="PROCESSING",
        total_pages=len(reader.pages),
    )
    db.add(doc)
    db.flush()

    page_chunks: list[tuple[int, str]] = []
    detected_pii_risks: set[str] = set()

    for page_idx, page in enumerate(reader.pages, start=1):
        raw_text = page.extract_text() or ""
        for ch in chunk_text(raw_text):
            # Check for Indirect Prompt Injection embedded inside PDF text
            is_indirect_injection, _ = detect_prompt_injection(ch)
            if is_indirect_injection:
                detected_pii_risks.add("INDIRECT_INJECTION_RISK")

            page_chunks.append((page_idx, ch))
            _, found = redact_pii(ch)
            detected_pii_risks.update(found)

    if not page_chunks:
        doc.status = "FAILED"
        db.commit()
        return doc

    texts = [c[1] for c in page_chunks]
    vectors = get_embeddings_batch(texts)

    for (page_num, content), vec in zip(page_chunks, vectors):
        chunk_row = DocumentChunk(
            doc_id=doc.id,
            org_id=org_id,
            allowed_roles=allowed_roles,
            page_number=page_num,
            content=content,
            search_vector=func.to_tsvector("english", content),
            embedding=vec,
        )
        db.add(chunk_row)

    doc.pii_risks = sorted(detected_pii_risks)
    doc.status = "READY"
    db.commit()
    db.refresh(doc)
    return doc