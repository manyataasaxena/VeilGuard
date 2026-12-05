import httpx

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


def run_retrieval_eval():
    r = httpx.post(f"{BASE_URL}/auth/login", json={"email": "admin@fincorp.com", "password": "demo1234"}, timeout=45.0)
    r.raise_for_status()
    token = r.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    dataset = [
        ("eval_kyc.pdf", "RBI KYC guideline mandates video verification for high-risk accounts.", "What does RBI KYC require for high-risk accounts?", "video verification"),
        ("eval_sla.pdf", "Cloud vendor SLA guarantees 99.95 uptime with 15 percent penalty on breach.", "What is the vendor SLA uptime guarantee?", "99.95"),
        ("eval_travel.pdf", "Domestic travel reimbursement cap is 8000 INR per day for employees.", "What is the domestic travel reimbursement cap?", "8000"),
        ("eval_retention.pdf", "Compliance audit records must be retained for 7 years under banking norms.", "How long must compliance audit records be retained?", "7 years"),
        ("eval_incident.pdf", "Critical severity incidents require initial security triage within 15 minutes.", "What is the triage SLA for critical severity incidents?", "15 minutes"),
    ]

    doc_ids = []
    for fname, body, _, _ in dataset:
        up = httpx.post(
            f"{BASE_URL}/docs/upload",
            headers=headers,
            files={"file": (fname, make_minimal_pdf(body), "application/pdf")},
            data={"allowed_roles": "ADMIN,FINANCE"},
            timeout=45.0,
        )
        up.raise_for_status()
        doc_ids.append(up.json()["id"])

    hits_at_5 = 0
    rr_sum = 0.0
    try:
        for _, _, query, expected in dataset:
            res = httpx.get(f"{BASE_URL}/docs/search", headers=headers, params={"q": query}, timeout=45.0).json()
            results = res.get("results", [])
            rank_found = next((i for i, c in enumerate(results, 1) if expected.lower() in c["content"].lower()), None)
            if rank_found is not None:
                hits_at_5 += 1
                rr_sum += 1.0 / rank_found
            print(f"Query: {query[:45]}... -> Rank: {rank_found}")

        recall_5 = (hits_at_5 / len(dataset)) * 100
        mrr = rr_sum / len(dataset)
        print(f"\n=== RETRIEVAL QUALITY: Recall@5 = {recall_5:.1f}% | MRR = {mrr:.3f} ===")
    finally:
        for did in doc_ids:
            httpx.delete(f"{BASE_URL}/docs/{did}", headers=headers, timeout=30.0)


if __name__ == "__main__":
    run_retrieval_eval()