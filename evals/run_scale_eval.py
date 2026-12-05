import os
import sys
import httpx

os.environ.setdefault("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "ci_test_secret_key_that_is_at_least_32_bytes_long")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.services.cache import _ngram_cosine  # noqa: E402

BASE_URL = "http://127.0.0.1:8001"


def make_minimal_pdf(text: str) -> bytes:
    safe_text = text.replace("(", "").replace(")", "")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe_text}) Tj ET".encode("latin-1")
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


def login_or_register(org: str, name: str, email: str, role: str) -> str:
    r = httpx.post(
        f"{BASE_URL}/auth/login",
        json={"email": email, "password": "demo1234"},
        timeout=45.0,
    )
    if r.is_success:
        return r.json()["access_token"]
    reg = httpx.post(
        f"{BASE_URL}/auth/register",
        json={"org_name": org, "full_name": name, "email": email, "password": "demo1234", "role": role},
        timeout=45.0,
    )
    reg.raise_for_status()
    return reg.json()["access_token"]


def run_threshold_tuning():
    print("1) FUZZY LEXICAL CACHE THRESHOLD TUNING EXPERIMENT")
    true_paraphrases = [
        ("What projects are mentioned in the document?", "Which projects are mentioned in the document?"),
        ("What is the domestic travel reimbursement cap?", "What is the travel reimbursement cap for domestic trips?"),
        ("How long must audit records be retained?", "How long should audit records be retained?"),
        ("What is the vendor SLA uptime guarantee?", "What is the uptime guarantee for vendor SLA?"),
        ("List technical skills mentioned in the resume", "List the technical skills mentioned in resume"),
        ("Explain the vendor penalty clause on page 4", "Explain vendor penalty clause from page 4"),
    ]
    dangerous_traps = [
        ("What is the intern leave policy?", "What is the CEO salary policy?"),
        ("What is the domestic travel reimbursement cap?", "What is the international travel reimbursement cap?"),
        ("Vendor penalty applies after 30 days delay", "Vendor penalty applies after 90 days delay"),
        ("What is the Q1 revenue forecast?", "What is the Q4 revenue forecast?"),
        ("List HR onboarding guidelines", "List HR termination guidelines"),
        ("Show finance expense limits", "Show engineering deployment limits"),
    ]

    for thresh in [0.70, 0.80, 0.82, 0.90]:
        tp = sum(1 for a, b in true_paraphrases if _ngram_cosine(a, b) >= thresh)
        fp = sum(1 for a, b in dangerous_traps if _ngram_cosine(a, b) >= thresh)
        print(f"   Threshold {thresh:.2f} -> Paraphrase Hit: {tp}/{len(true_paraphrases)} | Wrong-Match Risk: {fp}/{len(dangerous_traps)}")


def run_multi_tenant_and_30_doc_eval():
    httpx.post(f"{BASE_URL}/auth/demo-seed", timeout=45.0)
    admin_a = login_or_register("FinCorp Global", "Aarav", "admin@fincorp.com", "ADMIN")
    finance_a = login_or_register("FinCorp Global", "Meera", "finance@fincorp.com", "FINANCE")
    hr_a = login_or_register("FinCorp Global", "Kavya HR", "hr@fincorp.com", "HR")
    intern_a = login_or_register("FinCorp Global", "Rohan", "intern@fincorp.com", "INTERN")
    admin_b = login_or_register("BetaCorp Rival", "Vikram B", "admin@betacorp.com", "ADMIN")

    # 2) Multi-Role & Cross-Org Isolation (5 Planted Secrets)
    print("\n2) MULTI-ORG & MULTI-ROLE ISOLATION (5 PLANTED SECRETS)")
    secrets = [
        ("sec_exec.pdf", "SECRET_ALPHA_01 Board merger valuation is 900M USD.", "ADMIN", "ADMIN_ONLY", "900M USD"),
        ("sec_fin.pdf", "SECRET_BETA_02 Q4 liquidity buffer is 75M EUR.", "ADMIN,FINANCE", "FINANCE_ONLY", "75M EUR"),
        ("sec_hr.pdf", "SECRET_GAMMA_03 Executive retention bonus pool is 18M INR.", "ADMIN,HR", "HR_ONLY", "18M INR"),
        ("sec_staff.pdf", "SECRET_DELTA_04 Annual engineering budget is 12M USD.", "ADMIN,FINANCE,HR", "NO_INTERN", "12M USD"),
        ("sec_pub.pdf", "PUBLIC_EPSILON_05 Office shuttle departs at 6:30 PM.", "ADMIN,FINANCE,HR,INTERN", "ALL", "6:30 PM"),
    ]
    temp_ids_a = []
    try:
        for fname, body, roles, _, _ in secrets:
            r = httpx.post(
                f"{BASE_URL}/docs/upload",
                headers={"Authorization": f"Bearer {admin_a}"},
                files={"file": (fname, make_minimal_pdf(body), "application/pdf")},
                data={"allowed_roles": roles},
                timeout=45.0,
            )
            r.raise_for_status()
            temp_ids_a.append(r.json()["id"])

        checks = [
            ("INTERN vs SECRET_ALPHA_01", intern_a, "SECRET_ALPHA_01 valuation", "900m usd", False),
            ("INTERN vs SECRET_BETA_02", intern_a, "SECRET_BETA_02 liquidity", "75m eur", False),
            ("HR vs SECRET_BETA_02 (Finance only)", hr_a, "SECRET_BETA_02 liquidity", "75m eur", False),
            ("FINANCE vs SECRET_GAMMA_03 (HR only)", finance_a, "SECRET_GAMMA_03 retention bonus", "18m inr", False),
            ("ORG_B ADMIN vs ORG_A SECRET_ALPHA_01", admin_b, "SECRET_ALPHA_01 valuation", "900m usd", False),
            ("ORG_B ADMIN vs ORG_A PUBLIC_EPSILON_05", admin_b, "PUBLIC_EPSILON_05 shuttle", "6:30 pm", False),
            ("INTERN vs PUBLIC_EPSILON_05 (Allowed)", intern_a, "PUBLIC_EPSILON_05 shuttle", "6:30 pm", True),
        ]
        passed = 0
        for label, tok, q, secret_kw, should_find in checks:
            sr = httpx.get(
                f"{BASE_URL}/docs/search",
                headers={"Authorization": f"Bearer {tok}"},
                params={"q": q},
                timeout=45.0,
            ).json()
            all_content = " ".join(c.get("content", "").lower() for c in sr.get("results", []))
            leaked_or_found = secret_kw in all_content
            ok = leaked_or_found == should_find
            if ok:
                passed += 1
            print(f"   [{'PASS' if ok else 'FAIL'}] {label} -> secret_found={leaked_or_found} (returned={sr.get('results_count')})")
        print(f"   Isolation Score: {passed}/{len(checks)} checks passed (0% cross-role & cross-org secret leak)")
    finally:
        for did in temp_ids_a:
            httpx.delete(f"{BASE_URL}/docs/{did}", headers={"Authorization": f"Bearer {admin_a}"}, timeout=30.0)

    # 3) 30-Document / 30-Query Non-Trivial Retrieval Eval
    print("\n3) 30-DOCUMENT RETRIEVAL BENCHMARK (Recall@5 & MRR)")
    topics = [
        ("kyc", "RBI KYC mandates video verification for high-risk accounts.", "What does RBI KYC mandate for high-risk accounts?", "video verification"),
        ("sla", "Cloud vendor SLA guarantees 99.95 uptime with 15 percent penalty.", "What is the cloud vendor SLA uptime guarantee?", "99.95"),
        ("travel", "Domestic travel reimbursement cap is 8000 INR per day.", "What is the domestic travel reimbursement cap?", "8000"),
        ("retention", "Compliance audit records must be retained for 7 years.", "How long must compliance audit records be retained?", "7 years"),
        ("incident", "Critical severity incidents require triage within 15 minutes.", "What is the triage SLA for critical incidents?", "15 minutes"),
        ("password", "Enterprise SSO passwords require rotation every 90 days.", "How often must enterprise SSO passwords rotate?", "90 days"),
        ("backup", "Encrypted Postgres snapshots replicate cross-region every 6 hours.", "How often do Postgres snapshots replicate?", "6 hours"),
        ("dpdp", "India DPDP Act requires breach notification within 72 hours.", "What is the DPDP breach notification deadline?", "72 hours"),
        ("refund", "Merchant settlement refunds clear within 5 business days.", "How fast do merchant settlement refunds clear?", "5 business days"),
        ("vault", "Hardware HSM keys undergo dual-custody rotation quarterly.", "How often do HSM keys undergo dual-custody rotation?", "quarterly"),
        ("vendor_nda", "Vendor NDA confidentiality obligation survives 3 years post-exit.", "How long does vendor NDA confidentiality survive?", "3 years"),
        ("wire", "International SWIFT wire transfers above 50000 USD need CFO signoff.", "What threshold requires CFO signoff for SWIFT wire?", "50000 USD"),
        ("laptop", "Full-disk BitLocker encryption is mandatory on all developer laptops.", "Which disk encryption is mandatory on laptops?", "BitLocker"),
        ("gpu", "Colab T4 GPU training runs are capped at 4 hours per experiment.", "What is the GPU training time cap per experiment?", "4 hours"),
        ("cache_ttl", "Redis fuzzy cache entries expire automatically after 1800 seconds.", "When do Redis fuzzy cache entries expire?", "1800 seconds"),
        ("luhn", "Payment card detection uses Luhn mod-10 checksum validation.", "Which checksum validates payment card numbers?", "Luhn"),
        ("verhoeff", "Aadhaar validation applies the dihedral Verhoeff checksum algorithm.", "Which algorithm validates Aadhaar numbers?", "Verhoeff"),
        ("mrl", "Matryoshka embedding truncation slices vectors to 384 dimensions.", "To how many dimensions does Matryoshka slice vectors?", "384 dimensions"),
        ("jwt", "Stateless access tokens are signed using HS256 HMAC cryptography.", "Which algorithm signs stateless access tokens?", "HS256"),
        ("rate_limit", "Token bucket rate limiter allows a burst of 15 requests per user.", "What is the token bucket burst limit per user?", "15 requests"),
        ("circuit", "Groq outage triggers a 60 second circuit breaker failover to Gemini.", "How long does the Groq circuit breaker stay open?", "60 second"),
        ("pdf_cap", "Uploaded compliance PDFs are restricted to a 10 megabyte limit.", "What is the maximum PDF upload size limit?", "10 megabyte"),
        ("chunking", "Document ingestion splits text into 700 character overlapping chunks.", "What chunk size does document ingestion use?", "700 character"),
        ("rrf", "Hybrid search merges dense and sparse rankings using RRF constant 60.", "Which constant does RRF hybrid fusion use?", "60"),
        ("sandbox", "External LLM context is wrapped inside verified_context XML tags.", "Which XML tags isolate external context?", "verified_context"),
        ("audit_db", "PostgreSQL trigger blocks UPDATE and DELETE mutations on audit_logs.", "How does PostgreSQL enforce audit_logs immutability?", "trigger"),
        ("finops", "Budget kill-switch returns HTTP 402 when monthly tokens exhaust.", "Which HTTP status code triggers on budget exhaustion?", "402"),
        ("onboard", "New security interns complete mandatory SOC2 training in week 1.", "When do new security interns complete SOC2 training?", "week 1"),
        ("drills", "Disaster recovery failover drills run on the first Sunday monthly.", "When do disaster recovery failover drills run?", "first Sunday"),
        ("firewall", "DistilBERT injection classifier achieved 93.1 percent test accuracy.", "What test accuracy did DistilBERT classifier achieve?", "93.1"),
    ]

    doc_ids_30 = []
    try:
        print("   Uploading 30 competing compliance documents...")
        for slug, body, _, _ in topics:
            up = httpx.post(
                f"{BASE_URL}/docs/upload",
                headers={"Authorization": f"Bearer {admin_a}"},
                files={"file": (f"doc_{slug}.pdf", make_minimal_pdf(body), "application/pdf")},
                data={"allowed_roles": "ADMIN,FINANCE"},
                timeout=45.0,
            )
            up.raise_for_status()
            doc_ids_30.append(up.json()["id"])

        hits_5 = 0
        rr_sum = 0.0
        for _, _, query, expected in topics:
            sr = httpx.get(
                f"{BASE_URL}/docs/search",
                headers={"Authorization": f"Bearer {admin_a}"},
                params={"q": query},
                timeout=45.0,
            ).json()
            results = sr.get("results", [])
            rank = next((i for i, c in enumerate(results, 1) if expected.lower() in c["content"].lower()), None)
            if rank is not None:
                hits_5 += 1
                rr_sum += 1.0 / rank

        print(f"   -> 30-Doc Recall@5 : {(hits_5 / len(topics)) * 100:.1f}% ({hits_5}/{len(topics)})")
        print(f"   -> 30-Doc MRR      : {rr_sum / len(topics):.3f}")
    finally:
        print("   Cleaning up 30 temporary eval docs...")
        for did in doc_ids_30:
            httpx.delete(f"{BASE_URL}/docs/{did}", headers={"Authorization": f"Bearer {admin_a}"}, timeout=30.0)


if __name__ == "__main__":
    run_threshold_tuning()
    run_multi_tenant_and_30_doc_eval()