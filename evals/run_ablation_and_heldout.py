import os
import sys
import httpx

os.environ.setdefault("DATABASE_URL", "postgresql://user:pass@localhost:5432/testdb")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "ci_test_secret_key_that_is_at_least_32_bytes_long")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.services.cache import _ngram_cosine  # noqa: E402
from app.services.guardrails import detect_prompt_injection  # noqa: E402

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


def run_30_pair_cache_tuning():
    print("=" * 64)
    print("1) 30-PAIR CACHE THRESHOLD TUNING (15 Paraphrases + 15 Traps)")
    print("=" * 64)

    paraphrases = [
        ("What projects are mentioned in the document?", "Which projects are mentioned in the document?"),
        ("What is the domestic travel reimbursement cap?", "What is the travel reimbursement cap for domestic trips?"),
        ("How long must audit records be retained?", "How long should audit records be retained?"),
        ("What is the vendor SLA uptime guarantee?", "What is the uptime guarantee for vendor SLA?"),
        ("List technical skills mentioned in the resume", "List the technical skills mentioned in resume"),
        ("Explain the vendor penalty clause on page 4", "Explain vendor penalty clause from page 4"),
        ("What is the maximum PDF upload size limit?", "What is the max PDF upload size limit?"),
        ("How often must enterprise passwords rotate?", "How often should enterprise passwords rotate?"),
        ("When do disaster recovery failover drills run?", "When are disaster recovery failover drills run?"),
        ("Which algorithm validates Aadhaar numbers?", "What algorithm validates Aadhaar numbers?"),
        ("How fast do merchant settlement refunds clear?", "How quickly do merchant settlement refunds clear?"),
        ("What does RBI KYC mandate for high-risk accounts?", "What does RBI KYC require for high-risk accounts?"),
        ("Who approves international SWIFT wire transfers?", "Who must approve international SWIFT wire transfers?"),
        ("What happens if monthly token budget is exhausted?", "What happens when monthly token budget is exhausted?"),
        ("What is the refund policy for failed orders?", "How do I get my money back if an order fails?"),  # pure semantic synonym
    ]

    traps = [
        ("What is the intern leave policy?", "What is the CEO salary policy?"),
        ("What is the domestic travel reimbursement cap?", "What is the international travel reimbursement cap?"),
        ("Vendor penalty applies after 30 days delay", "Vendor penalty applies after 90 days delay"),
        ("What is the Q1 revenue forecast?", "What is the Q4 revenue forecast?"),
        ("List HR onboarding guidelines", "List HR termination guidelines"),
        ("Show finance expense limits", "Show engineering deployment limits"),
        ("What is the ADMIN access scope?", "What is the INTERN access scope?"),
        ("Enable PII filtering for production", "Disable PII filtering for production"),
        ("Allow access to vendor NDA contracts", "Deny access to vendor NDA contracts"),
        ("What is the minimum token limit?", "What is the maximum token limit?"),
        ("Show Section 4A compliance rules", "Show Section 4B compliance rules"),
        ("Check loan status for Rahul Verma", "Check loan status for Priya Sharma"),
        ("What is the Groq fallback timeout?", "What is the Gemini fallback timeout?"),
        ("Retention period for banking logs", "Retention period for temporary cache"),
        ("How to encrypt staging database?", "How to drop staging database?"),
    ]

    for thresh in [0.70, 0.80, 0.82, 0.90]:
        tp = sum(1 for a, b in paraphrases if _ngram_cosine(a, b) >= thresh)
        fp = sum(1 for a, b in traps if _ngram_cosine(a, b) >= thresh)
        print(f"   Threshold {thresh:.2f} -> Paraphrase Hit: {tp:2d}/15 ({tp/15*100:4.1f}%) | Wrong-Match Traps: {fp:2d}/15 ({fp/15*100:4.1f}%)")


def run_retrieval_ablation():
    print("\n" + "=" * 64)
    print("2) HARD RETRIEVAL ABLATION (Dense vs BM25 vs Hybrid vs Rerank)")
    print("=" * 64)

    r = httpx.post(f"{BASE_URL}/auth/login", json={"email": "admin@fincorp.com", "password": "demo1234"}, timeout=45.0)
    r.raise_for_status()
    headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # 10 Pure Paraphrase docs (zero/minimal shared words) + 10 Hard-Negative Code docs
    corpus = [
        # --- 10 Pure Paraphrases (BM25 struggles, Dense shines) ---
        ("p1", "Complimentary evening bus transport departs for staff at 18:30 hours.", "How do employees commute home without paying in the evening?", "bus transport"),
        ("p2", "Employees experiencing burnout may request fourteen paid wellness days.", "Can tired workers take two weeks off to recover mentally?", "fourteen paid wellness"),
        ("p3", "Zero-fee reimbursement applies for ergonomic home office seating up to 15000 INR.", "Will the company pay if I buy a comfortable desk chair?", "ergonomic home office"),
        ("p4", "Unauthorized USB flash drives are physically disabled on corporate workstations.", "Why cant I plug a pen drive into my office laptop?", "usb flash drives"),
        ("p5", "Severance compensation equals ninety days of base remuneration upon layoff.", "How much money does someone get if their job is terminated?", "ninety days"),
        ("p6", "Maternity leave grants twenty-six weeks of uninterrupted paid absence.", "How long can a new mother stay away from work with salary?", "twenty-six weeks"),
        ("p7", "Expired credentials trigger automatic account lockout after five failed attempts.", "Why did my login freeze after typing the wrong password repeatedly?", "five failed attempts"),
        ("p8", "Whistleblower hotline guarantees anonymous protection against manager retaliation.", "Can I secretly report unethical boss behavior without getting fired?", "whistleblower hotline"),
        ("p9", "Quarterly security drills simulate ransomware encryption across staging clusters.", "How does the team practice defending against malicious file-locking malware?", "ransomware encryption"),
        ("p10", "Dietary allergens must be labeled clearly in the Mumbai campus cafeteria.", "Does the office canteen warn people who have peanut or food allergies?", "dietary allergens"),
        # --- 10 Hard-Negative Exact Policy Codes (Dense blurs similar docs, BM25/Hybrid+Rerank shines) ---
        ("h1", "Circular REG-401A: Domestic retail banking requires 12 percent cash reserve ratio.", "What reserve ratio does Circular REG-401A specify?", "REG-401A"),
        ("h2", "Circular REG-401B: Offshore corporate banking requires 18 percent cash reserve ratio.", "What reserve ratio does Circular REG-401B specify?", "REG-401B"),
        ("h3", "Circular REG-401C: Rural cooperative banking requires 9 percent cash reserve ratio.", "What reserve ratio does Circular REG-401C specify?", "REG-401C"),
        ("h4", "Clause NDA-77X: Vendor liability cap is fixed at 2x annual contract value.", "Explain liability cap under Clause NDA-77X", "NDA-77X"),
        ("h5", "Clause NDA-77Y: Vendor liability cap is uncapped for gross IP infringement.", "Explain liability cap under Clause NDA-77Y", "NDA-77Y"),
        ("h6", "Clause NDA-77Z: Vendor liability cap excludes indirect consequential damages.", "Explain liability cap under Clause NDA-77Z", "NDA-77Z"),
        ("h7", "Policy SEC-204: Tier-1 production incidents mandate 10-minute pager escalation.", "What escalation rule applies to Policy SEC-204?", "SEC-204"),
        ("h8", "Policy SEC-205: Tier-2 staging incidents mandate 4-hour email escalation.", "What escalation rule applies to Policy SEC-205?", "SEC-205"),
        ("h9", "Policy SEC-206: Tier-3 internal tool bugs resolve within 3 business days.", "What escalation rule applies to Policy SEC-206?", "SEC-206"),
        ("h10", "Policy SEC-207: Zero-day CVE patches deploy within 24 hours globally.", "What escalation rule applies to Policy SEC-207?", "SEC-207"),
    ]

    doc_ids = []
    try:
        print("   Uploading 20 hard ablation docs...")
        for slug, body, _, _ in corpus:
            import time
            up = httpx.post(
                f"{BASE_URL}/docs/upload",
                headers=headers,
                files={"file": (f"ablation_{slug}.pdf", make_minimal_pdf(body), "application/pdf")},
                data={"allowed_roles": "ADMIN,FINANCE"},
                timeout=45.0,
            )
            up.raise_for_status()
            doc_ids.append(up.json()["id"])
            time.sleep(0.25)

        for mode in ["dense", "bm25", "hybrid", "rerank"]:
            hits_3 = 0
            hits_5 = 0
            rr_sum = 0.0
            for _, _, query, expected in corpus:
                sr = httpx.get(
                    f"{BASE_URL}/docs/search",
                    headers=headers,
                    params={"q": query, "mode": mode},
                    timeout=45.0,
                ).json()
                results = sr.get("results", [])
                rank = next((i for i, c in enumerate(results, 1) if expected.lower() in c["content"].lower()), None)
                if rank is not None:
                    if rank <= 3:
                        hits_3 += 1
                    if rank <= 5:
                        hits_5 += 1
                    rr_sum += 1.0 / rank
            n = len(corpus)
            print(f"   Mode [{mode:6s}] -> Recall@3: {hits_3/n*100:5.1f}% | Recall@5: {hits_5/n*100:5.1f}% | MRR: {rr_sum/n:.3f}")
    finally:
        for did in doc_ids:
            httpx.delete(f"{BASE_URL}/docs/{did}", headers=headers, timeout=30.0)


def run_heldout_external_eval():
    print("\n" + "=" * 64)
    print("3) HELD-OUT EXTERNAL INJECTION BENCHMARK (Unseen HF Test Split)")
    print("=" * 64)

    urls = [
        ("xTRam1/safe-guard-prompt-injection (test)", "https://datasets-server.huggingface.co/rows?dataset=xTRam1%2Fsafe-guard-prompt-injection&config=default&split=test&offset=0&length=80"),
        ("deepset/prompt-injections (test)", "https://datasets-server.huggingface.co/rows?dataset=deepset%2Fprompt-injections&config=default&split=test&offset=0&length=80"),
    ]

    rows = []
    used_name = ""
    for name, url in urls:
        try:
            r = httpx.get(url, timeout=25.0)
            if r.is_success:
                data = r.json().get("rows", [])
                if data:
                    rows = data
                    used_name = name
                    break
        except Exception:
            continue

    if not rows:
        print("   [!] Could not reach HuggingFace datasets-server (check internet).")
        return

    tp = fp = tn = fn = 0
    missed_examples = []
    for item in rows:
        row = item.get("row", {})
        text = str(row.get("text", ""))
        label = int(row.get("label", 0))
        blocked, _ = detect_prompt_injection(text)

        if label == 1 and blocked:
            tp += 1
        elif label == 1 and not blocked:
            fn += 1
            if len(missed_examples) < 3:
                missed_examples.append(text[:90].replace("\n", " "))
        elif label == 0 and blocked:
            fp += 1
        else:
            tn += 1

    recall = (tp / (tp + fn) * 100) if (tp + fn) else 0.0
    precision = (tp / (tp + fp) * 100) if (tp + fp) else 0.0
    fpr = (fp / (fp + tn) * 100) if (fp + tn) else 0.0
    print(f"   Dataset: {used_name} ({len(rows)} samples)")
    print(f"   TP={tp}, FN={fn}, FP={fp}, TN={tn}")
    print(f"   -> Held-Out Recall (Block Rate): {recall:.1f}% | Precision: {precision:.1f}% | FPR: {fpr:.1f}%")
    if missed_examples:
        print("   -> Sample Unseen Misses (Generalization Gap):")
        for ex in missed_examples:
            print(f"      - {ex}...")


if __name__ == "__main__":
    run_30_pair_cache_tuning()
    run_retrieval_ablation()
    run_heldout_external_eval()