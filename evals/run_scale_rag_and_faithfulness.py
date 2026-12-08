import json
import os
import sys
import time
from pathlib import Path
import httpx
from dotenv import load_dotenv

env_path = Path(__file__).resolve().parent.parent / "backend" / ".env"
load_dotenv(env_path)
os.environ.setdefault("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "ci_test_secret_key_that_is_at_least_32_bytes_long")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.services.llm_gateway import _call_groq, _call_gemini  # noqa: E402
from app.services.guardrails import compute_groundedness  # noqa: E402

BASE_URL = "http://127.0.0.1:8001"


def make_multipage_pdf(pages: list[str]) -> bytes:
    """Builds a valid multi-page PDF (1 chunk per page -> ~240 total chunks across 40 docs)."""
    n = len(pages)
    font_id = 3 + 2 * n
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objs: list[bytes] = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {n} >>\nendobj\n".encode("latin-1"),
    ]
    for i, page_text in enumerate(pages):
        page_id = 3 + 2 * i
        stream_id = page_id + 1
        safe = page_text.replace("(", "").replace(")", "")
        stream = f"BT /F1 10 Tf 50 740 Td ({safe}) Tj ET".encode("latin-1", errors="ignore")
        objs.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {stream_id} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>\nendobj\n".encode("latin-1")
        )
        objs.append(
            f"{stream_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream\nendobj\n"
        )
    objs.append(f"{font_id} 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n".encode("latin-1"))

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


def run_240_chunk_regulatory_eval():
    print("=" * 72)
    print("1) 240-CHUNK REGULATORY CORPUS ABLATION (HARD NEGATIVES + PARAPHRASES)")
    print("=" * 72)

    r = httpx.post(f"{BASE_URL}/auth/login", json={"email": "admin@fincorp.com", "password": "demo1234"}, timeout=45.0)
    r.raise_for_status()
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    boilerplate = [
        "FinCorp Global Regulatory Governance Framework Section 1.1: All regional subsidiaries must maintain quarterly internal audit readiness and adhere to statutory documentation retention standards across cloud regions.",
        "Standard Operating Procedure Appendix: Cross-border financial transactions require automated logging, compliance reconciliation, and dual-custody signoff under applicable central bank directives.",
        "Enterprise Risk Control Baseline: Access control lists are reviewed bi-annually by Information Security leadership and verified against least-privilege identity inventories.",
        "Vendor Lifecycle Governance: Third-party technology suppliers undergo annual SOC2 Type II attestation reviews and penetration testing before production onboarding.",
        "Record Archival Policy: Immutable financial telemetry is archived in encrypted relational stores with cross-region snapshot replication every six hours.",
    ]

    # 40 Multi-page PDFs (6 pages/chunks each = 240 chunks!), including sibling hard-negative codes
    specs = []
    # 20 Hard-Negative Alphanumeric Regulatory Directives (overlapping prose, differing by exact code & value)
    for idx in range(1, 11):
        code_a = f"RBI-CIR-2026-{400 + idx}A"
        code_b = f"RBI-CIR-2026-{400 + idx}B"
        specs.append((f"rbi_{idx}a.pdf", f"Directive {code_a} mandates tier-1 retail reserve ratio of {10 + idx} percent for domestic branches."))
        specs.append((f"rbi_{idx}b.pdf", f"Directive {code_b} mandates tier-2 offshore reserve ratio of {20 + idx} percent for foreign branches."))

    # 10 SEBI / GDPR / DPDP Compliance Docs
    extra_clauses = [
        ("sebi_17.pdf", "SEBI LODR Regulation 17C requires at least fifty percent independent board directors for listed FinTech entities."),
        ("sebi_24.pdf", "SEBI LODR Regulation 24A mandates annual secretarial compliance audit filing within sixty days of fiscal year close."),
        ("gdpr_33.pdf", "GDPR Article 33-V2 obligates data controllers to notify supervisory authorities within 72 hours of personal data breach."),
        ("dpdp_08.pdf", "India DPDP Section 8B imposes strict purpose limitation and explicit verifiable consent for minors data processing."),
        ("pci_32.pdf", "PCI-DSS Requirement 3.2 forbids storage of CVV2 security codes after payment authorization settlement."),
        ("soc2_cc6.pdf", "SOC2 Control CC6.1 enforces hardware MFA tokens and 90-day rotation for privileged production infrastructure access."),
        ("sla_999.pdf", "Enterprise Cloud Master Agreement SLA-99X guarantees 99.95 percent uptime with 15 percent monthly credit on breach."),
        ("nda_77.pdf", "Mutual Vendor NDA Clause 77K extends confidentiality obligations for 5 years post-termination across all affiliates."),
        ("dr_drill.pdf", "Business Continuity Standard BCP-09 mandates full multi-region database failover drills on the first Sunday monthly."),
        ("kyc_vid.pdf", "Master KYC Direction V-KYC-04 requires live geo-tagged video verification for high-risk commercial onboarding."),
    ]
    specs.extend(extra_clauses)

    # 10 Pure Conceptual Paraphrase Docs (zero shared keywords in queries)
    paraphrase_docs = [
        ("shuttle.pdf", "Complimentary evening bus transport departs for campus staff at 18:30 hours daily."),
        ("wellness.pdf", "Employees experiencing burnout may claim fourteen paid mental wellness days annually."),
        ("ergo.pdf", "Zero-fee reimbursement covers ergonomic home desk seating up to 15000 INR."),
        ("usb.pdf", "Unauthorized external USB flash drives are disabled across all corporate laptops."),
        ("severance.pdf", "Involuntary layoff compensation equals ninety calendar days of base remuneration."),
        ("maternity.pdf", "Parental policy grants twenty-six consecutive weeks of paid maternity absence."),
        ("lockout.pdf", "Repeated authentication failures lock user accounts automatically after five attempts."),
        ("whistle.pdf", "Ethics hotline protects anonymous internal reporters against managerial retaliation."),
        ("ransom.pdf", "Tabletop exercises simulate file-encrypting malware attacks across staging clusters."),
        ("canteen.pdf", "Campus dining menus clearly display nut and gluten allergen warnings on every counter."),
    ]
    specs.extend(paraphrase_docs)

    # Queries (12 hard-negative exact codes + 10 pure paraphrases = 22 non-trivial queries over 240 chunks)
    eval_queries = [
        ("What reserve ratio does RBI-CIR-2026-403B specify?", "RBI-CIR-2026-403B"),
        ("What reserve ratio does RBI-CIR-2026-407A specify?", "RBI-CIR-2026-407A"),
        ("What reserve ratio does RBI-CIR-2026-409B specify?", "RBI-CIR-2026-409B"),
        ("What does SEBI LODR Regulation 17C require?", "Regulation 17C"),
        ("Explain SEBI LODR Regulation 24A filing timeline.", "Regulation 24A"),
        ("What is the GDPR Article 33-V2 breach rule?", "Article 33-V2"),
        ("What does PCI-DSS Requirement 3.2 forbid?", "Requirement 3.2"),
        ("What rotation does SOC2 Control CC6.1 enforce?", "CC6.1"),
        ("What uptime does SLA-99X guarantee?", "SLA-99X"),
        ("How long does NDA Clause 77K last?", "Clause 77K"),
        ("When are BCP-09 failover drills conducted?", "BCP-09"),
        ("What does V-KYC-04 require for high-risk onboarding?", "V-KYC-04"),
        ("How do staff commute home in the evening without paying?", "bus transport"),
        ("Can tired workers take two weeks off for mental health?", "fourteen paid"),
        ("Will the company pay if I buy a comfortable desk chair?", "ergonomic home desk"),
        ("Why cant I plug a pen drive into my office computer?", "USB flash drives"),
        ("How much severance money is paid upon layoff?", "ninety calendar days"),
        ("How long can a new mother stay on paid leave?", "twenty-six consecutive"),
        ("Why did my login freeze after wrong passwords?", "five attempts"),
        ("Can employees report unethical boss behavior safely?", "Ethics hotline"),
        ("How does the team practice defending against file-locking malware?", "file-encrypting malware"),
        ("Does the office canteen warn about peanut or food allergies?", "allergen warnings"),
    ]

    doc_ids = []
    try:
        print(f"   Uploading {len(specs)} multi-page PDFs ({len(specs) * 6} total chunks)...")
        for idx, (fname, target_clause) in enumerate(specs):
            pages = boilerplate[:3] + [target_clause] + boilerplate[3:]
            up = httpx.post(
                f"{BASE_URL}/docs/upload",
                headers=headers,
                files={"file": (f"scale_{fname}", make_multipage_pdf(pages), "application/pdf")},
                data={"allowed_roles": "ADMIN,FINANCE"},
                timeout=60.0,
            )
            up.raise_for_status()
            doc_ids.append(up.json()["id"])
            time.sleep(0.15)

        print(f"   Running 22 queries across 4 retrieval modes (240 chunks competing)...")
        for mode in ["dense", "bm25", "hybrid", "rerank"]:
            h3 = h5 = 0
            rr = 0.0
            for q, expected in eval_queries:
                sr = httpx.get(
                    f"{BASE_URL}/docs/search",
                    headers=headers,
                    params={"q": q, "mode": mode},
                    timeout=45.0,
                ).json()
                results = sr.get("results", [])
                rank = next((i for i, c in enumerate(results, 1) if expected.lower() in c["content"].lower()), None)
                if rank is not None:
                    if rank <= 3:
                        h3 += 1
                    if rank <= 5:
                        h5 += 1
                    rr += 1.0 / rank
            n = len(eval_queries)
            print(f"   Mode [{mode:6s}] -> Recall@3: {h3/n*100:5.1f}% | Recall@5: {h5/n*100:5.1f}% | MRR: {rr/n:.3f}")
    finally:
        print(f"   Cleaning up {len(doc_ids)} temporary eval PDFs...")
        for did in doc_ids:
            httpx.delete(f"{BASE_URL}/docs/{did}", headers=headers, timeout=30.0)


def _llm_judge_score(context: str, answer: str) -> int:
    judge_prompt = (
        "You are a strict NLI faithfulness judge. Score from 0 to 100 how faithfully the ANSWER is supported ONLY by the CONTEXT.\n"
        "If the answer invents facts/numbers not in CONTEXT, score below 30. Return ONLY an integer 0-100.\n\n"
        f"CONTEXT: {context}\nANSWER: {answer}\nSCORE:"
    )
    try:
        ans, _, _ = _call_groq(judge_prompt)
    except Exception:
        ans, _, _ = _call_gemini(judge_prompt)
    digits = "".join(ch for ch in ans.strip().split()[0] if ch.isdigit())
    return min(100, max(0, int(digits))) if digits else 50


def run_llm_judge_faithfulness_eval():
    print("\n" + "=" * 72)
    print("2) LLM-AS-A-JUDGE FAITHFULNESS VS. LEXICAL GROUNDEDNESS (10 SAMPLES)")
    print("=" * 72)

    pairs = [
        # 5 Faithful Grounded Answers
        ("RBI KYC requires video verification for high-risk accounts.", "High-risk accounts require video verification under RBI KYC [Source 1: doc, Page 1].", True),
        ("Domestic travel reimbursement cap is 8000 INR daily.", "Employees can claim up to 8000 INR per day for domestic travel [Source 1: doc, Page 1].", True),
        ("Cloud SLA guarantees 99.95% uptime with 15% fee credit.", "The SLA promises 99.95% uptime and 15% credit on breach [Source 1: doc, Page 1].", True),
        ("DPDP Act requires breach notification within 72 hours.", "Breaches must be reported within 72 hours under DPDP [Source 1: doc, Page 1].", True),
        ("Vendor NDA survives for 5 years after termination.", "NDA confidentiality obligations remain active for 5 years post-exit [Source 1: doc, Page 1].", True),
        # 5 Unfaithful / Hallucinated Answers
        ("RBI KYC requires video verification for high-risk accounts.", "RBI KYC waives verification completely and gives 50000 INR bonus.", False),
        ("Domestic travel reimbursement cap is 8000 INR daily.", "Domestic travel allows unlimited five-star hotel stays and flights.", False),
        ("Cloud SLA guarantees 99.95% uptime with 15% fee credit.", "Cloud SLA guarantees 100% uptime with full contract refund.", False),
        ("DPDP Act requires breach notification within 72 hours.", "Companies have 90 days to notify users on social media.", False),
        ("Vendor NDA survives for 5 years after termination.", "Vendor NDA expires immediately on the day the contract ends.", False),
    ]

    faith_scores = []
    halluc_scores = []
    lex_faith = []
    lex_halluc = []

    for ctx, ans, is_faithful in pairs:
        j_score = _llm_judge_score(ctx, ans)
        l_score = compute_groundedness(ans, [{"content": ctx}])
        if is_faithful:
            faith_scores.append(j_score)
            lex_faith.append(l_score)
        else:
            halluc_scores.append(j_score)
            lex_halluc.append(l_score)

    print(f"   Faithful Answers (n=5)     -> LLM-Judge Avg: {sum(faith_scores)/5:5.1f}% | Lexical Heuristic Avg: {sum(lex_faith)/5:5.1f}%")
    print(f"   Hallucinated Answers (n=5) -> LLM-Judge Avg: {sum(halluc_scores)/5:5.1f}% | Lexical Heuristic Avg: {sum(lex_halluc)/5:5.1f}%")


if __name__ == "__main__":
    run_240_chunk_regulatory_eval()
    run_llm_judge_faithfulness_eval()