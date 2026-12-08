import json
import os
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import httpx
from fastapi.testclient import TestClient

os.environ.setdefault("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "ci_test_secret_key_that_is_at_least_32_bytes_long")

from app.main import app
from app.core.database import get_db
from app.core.security import hash_password
from app.models.db_models import User, Organization, Document, AuditLog
from app.services import llm_gateway
from app.services.cache import _symbolic_safe_to_cache, get_cached_response, set_cached_response
from app.services.ingestion import chunk_text, get_embeddings_batch, ingest_pdf_document

client = TestClient(app)


class FakeFullRedis:
    def __init__(self):
        self.kv = {}
        self.lists = {}

    def get(self, k):
        return self.kv.get(k)

    def setex(self, k, _ttl, v):
        self.kv[k] = v

    def delete(self, k):
        self.kv.pop(k, None)

    def incr(self, k):
        val = int(self.kv.get(k, "1")) + 1
        self.kv[k] = str(val)
        return val

    def lpush(self, k, v):
        self.lists.setdefault(k, []).insert(0, v)

    def lrange(self, k, start, end):
        return self.lists.get(k, [])[start : end + 1]

    def ltrim(self, k, start, end):
        if k in self.lists:
            self.lists[k] = self.lists[k][start : end + 1]

    def expire(self, k, _ttl):
        pass


def _make_minimal_pdf(text_str: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text_str}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1"))
    return bytes(pdf)


def _model_db(user_first=None, org_first=None, doc_first=None, docs_list=None, logs=None):
    db = MagicMock()

    def _add(obj):
        if getattr(obj, "id", None) is None:
            obj.id = "mock-id-1"
        if hasattr(obj, "token_version") and obj.token_version is None:
            obj.token_version = 1

    db.add.side_effect = _add

    def query_side_effect(model):
        q = MagicMock()
        if model is User:
            q.filter.return_value.first.return_value = user_first
        elif model is Organization:
            q.filter.return_value.first.return_value = org_first
        elif model is Document:
            q.filter.return_value.first.return_value = doc_first
            q.filter.return_value.order_by.return_value.all.return_value = docs_list or []
        elif model is AuditLog:
            q.all.return_value = logs or []
        return q

    db.query.side_effect = query_side_effect
    return db


def test_auth_register_login_refresh_and_logout_denylist():
    fake_redis = FakeFullRedis()
    org = SimpleNamespace(id="org1", name="Acme Corp")
    db_reg = _model_db(user_first=None, org_first=org)
    app.dependency_overrides[get_db] = lambda: db_reg
    try:
        with patch("app.core.security.redis_client", fake_redis), patch("app.api.auth.redis_client", fake_redis):
            # 1. Register
            r_reg = client.post(
                "/auth/register",
                json={"org_name": "Acme Corp", "full_name": "Priya", "email": "priya@acme.com", "password": "secret123", "role": "ADMIN"},
            )
            assert r_reg.status_code == 200
            assert "refresh_token" in r_reg.json()

            # 2. Login with stored user
            saved_user = SimpleNamespace(
                id="mock-id-1", org_id="org1", email="priya@acme.com",
                full_name="Priya", role="ADMIN", token_version=1,
                password_hash=hash_password("secret123"),
            )
            db_login = _model_db(user_first=saved_user, org_first=org)
            app.dependency_overrides[get_db] = lambda: db_login

            r_login = client.post("/auth/login", json={"email": "priya@acme.com", "password": "secret123"})
            assert r_login.status_code == 200
            acc_tok = r_login.json()["access_token"]
            ref_tok = r_login.json()["refresh_token"]

            # 3. Refresh token generates new 15m access token
            r_ref = client.post("/auth/refresh", json={"refresh_token": ref_tok})
            assert r_ref.status_code == 200
            assert r_ref.json()["expires_in_seconds"] == 900

            # 4. Logout revokes access token in Redis denylist -> next /auth/me fails 401
            r_out = client.post("/auth/logout", headers={"Authorization": f"Bearer {acc_tok}"})
            assert r_out.status_code == 200
            r_me = client.get("/auth/me", headers={"Authorization": f"Bearer {acc_tok}"})
            assert r_me.status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_prometheus_metrics_and_documents_endpoints():
    fake_redis = FakeFullRedis()
    fake_redis.setex("veilguard:auth_state:u1", 30, json.dumps({"role": "ADMIN", "tv": 1}))
    sample_doc = SimpleNamespace(id="d1", filename="policy.pdf", allowed_roles=["ADMIN"], pii_risks=["EMAIL"], total_pages=2, status="READY")
    sample_log = SimpleNamespace(cache_hit=True, injection_blocked=False, pii_entities_found=["EMAIL"], output_scrubbed=True, tokens_used=200, latency_ms=42.0)

    db = _model_db(doc_first=sample_doc, docs_list=[sample_doc], logs=[sample_log])
    app.dependency_overrides[get_db] = lambda: db
    try:
        from app.core.security import create_access_token
        admin_tok = create_access_token("u1", "org1", "ADMIN", token_version=1)

        r_metrics = client.get("/metrics")
        assert r_metrics.status_code == 200
        assert "veilguard_requests_total 1" in r_metrics.text
        assert "veilguard_cache_hits_total 1" in r_metrics.text

        with patch("app.core.security.redis_client", fake_redis), patch("app.api.documents.invalidate_org_cache"):
            r_list = client.get("/docs/list", headers={"Authorization": f"Bearer {admin_tok}"})
            assert r_list.status_code == 200
            assert r_list.json()[0]["filename"] == "policy.pdf"

            with patch("app.api.documents.hybrid_rbac_search", return_value=[{"filename": "policy.pdf", "page_number": 1, "content": "test"}]):
                r_search = client.get("/docs/search?q=policy&mode=rerank", headers={"Authorization": f"Bearer {admin_tok}"})
                assert r_search.status_code == 200
                assert r_search.json()["mode"] == "rerank"

            r_del = client.delete("/docs/d1", headers={"Authorization": f"Bearer {admin_tok}"})
            assert r_del.status_code == 200
            assert r_del.json()["deleted"] == "d1"
    finally:
        app.dependency_overrides.clear()


def test_ingestion_pdf_chunking_embeddings_and_retry():
    assert chunk_text("") == []
    pdf_bytes = _make_minimal_pdf("Contact rahul@bank.com for RBI KYC guidelines.")
    db = _model_db()
    mock_resp = MagicMock()
    mock_resp.json.return_value = {"embeddings": [{"values": [0.1] * 384}]}
    mock_resp.raise_for_status.return_value = None

    with patch("app.services.ingestion.httpx.post", side_effect=[httpx.TimeoutException("blip"), mock_resp]):
        doc = ingest_pdf_document(db, "org1", "u1", "kyc.pdf", pdf_bytes, ["ADMIN"])
        assert doc.status == "READY"
        assert "EMAIL" in doc.pii_risks
        assert doc.total_pages == 1


def test_llm_gateway_groq_circuit_breaker_gemini_and_extractive_fallback():
    llm_gateway._local_circuit_until = 0.0
    fake_redis = FakeFullRedis()
    fake_redis.setex(llm_gateway.GROQ_MODEL_CACHE_KEY, 3600, "llama-3.1-8b-instant")
    chunks = [{"filename": "c.pdf", "page_number": 1, "content": "Travel limit is 8000 INR."}]

    groq_resp = MagicMock()
    groq_resp.json.return_value = {"choices": [{"message": {"content": "8000 INR [Source 1: c.pdf, Page 1]."}}], "usage": {"total_tokens": 80}}
    groq_resp.raise_for_status.return_value = None

    with (
        patch("app.services.llm_gateway.redis_client", fake_redis),
        patch("app.services.llm_gateway.settings.GROQ_API_KEY", "gsk_test"),
        patch("app.services.llm_gateway.settings.GEMINI_API_KEY", "gem_test"),
        patch("app.services.llm_gateway.httpx.post", return_value=groq_resp),
    ):
        res_groq = generate_or_call(chunks)
        assert res_groq["provider"] == "groq/llama-3.1-8b-instant"
        assert res_groq["failover_triggered"] is False

    # Now simulate Groq failure -> opens circuit -> falls back to Gemini -> then both fail -> Extractive Fallback
    gem_resp = MagicMock()
    gem_resp.status_code = 200
    gem_resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "Gemini 8000 INR."}]}}], "usageMetadata": {"totalTokenCount": 50}}
    gem_resp.raise_for_status.return_value = None

    with (
        patch("app.services.llm_gateway.redis_client", fake_redis),
        patch("app.services.llm_gateway.settings.GROQ_API_KEY", "gsk_test"),
        patch("app.services.llm_gateway.settings.GEMINI_API_KEY", "gem_test"),
        patch("app.services.llm_gateway.httpx.post", side_effect=[RuntimeError("Groq 503"), gem_resp]),
    ):
        res_gem = generate_or_call(chunks)
        assert res_gem["failover_triggered"] is True
        assert "gemini/" in res_gem["provider"]

    with (
        patch("app.services.llm_gateway.redis_client", fake_redis),
        patch("app.services.llm_gateway.settings.GEMINI_API_KEY", "gem_test"),
        patch("app.services.llm_gateway.httpx.post", side_effect=RuntimeError("All down")),
    ):
        res_ext = generate_or_call(chunks)
        assert res_ext["provider"] == "graceful_degradation_extractive"
        assert res_ext["tokens_used"] == 0
        assert "Travel limit is 8000 INR" in res_ext["answer"]


def generate_or_call(chunks):
    return llm_gateway.generate_with_circuit_breaker("What is travel limit?", chunks)


def test_neuro_symbolic_cache_blocks_traps_and_hits_vectors():
    assert _symbolic_safe_to_cache("Penalty after 30 days", "Penalty after 90 days") is False
    assert _symbolic_safe_to_cache("Enable PII filter", "Disable PII filter") is False
    assert _symbolic_safe_to_cache("Status for Rahul", "Status for Priya") is False
    assert _symbolic_safe_to_cache("What is refund policy?", "How do I get money back?") is True

    fake_redis = FakeFullRedis()
    v1 = [1.0, 0.0, 0.0]
    v2 = [0.95, 0.31, 0.0]  # cosine ~0.95
    with patch("app.services.cache.redis_client", fake_redis):
        set_cached_response("org1", "ADMIN", "What is refund policy?", {"answer": "5 days"}, query_vec=v1)
        hit = get_cached_response("org1", "ADMIN", "How do I get money back?", query_vec=v2)
        assert hit is not None and hit["answer"] == "5 days"
        # Trap with numbers fails symbolic guard even with identical vector
        trap = get_cached_response("org1", "ADMIN", "What is refund policy 2026?", query_vec=v1)
        assert trap is None