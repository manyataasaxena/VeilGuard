# VeilGuard — Multi-Tenant AI Security Gateway & Compliance RAG

[![VeilGuard CI](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml)
[![HuggingFace Model](https://img.shields.io/badge/HuggingFace-DistilBERT%20Teacher-yellow)](https://huggingface.co/manyata-saxena/veilguard-injection-detector)

> **VeilGuard** is a multi-tenant, full-stack AI security gateway and compliance knowledge platform. It sits between enterprise employees and external LLMs to enforce **bidirectional PII redaction**, **multi-layer prompt-injection defense**, **database-level RBAC retrieval**, **FinOps budget kill-switches**, and **circuit-breaker failover**.

---

## Executive Summary: What the Empirical Data Shows

* **Classifier Recall Degrades Across Distribution Shifts:** The lightweight classifier achieved **98.8% recall** on an in-distribution test split (`xTRam1`, n=2,060), dropped to **65.9% recall** on an unseen academic test split (`deepset`, n=100), and further degraded to **50.0% (15/30)** on a frozen probe of code-mixed transliteration, Base64 encoding, and leetspeak.
* **Defense-in-Depth Tested on Bypass Paths (0/8 Leaks):** When 15 obfuscated attack vectors were rewritten to actively request an `ADMIN`-only planted secret as an `INTERN` user, **7 were blocked by input firewalls** and **8 reached the retrieval pipeline**. Across all 8 classifier-bypassed requests, the secret did not appear in response text or citation snippets (tested on one secret and one role pair; evidence of containment on tested paths rather than formal proof).
* **Correctness Prioritized Over Cache Hit Rate:** Threshold tuning across 30 target pairs revealed that cosine `0.70` produced a **53.3% wrong-match trap rate** (e.g., matching intern policies to CEO salaries). Tuning to **`0.82` eliminated all false matches (0/15 wrong matches)** while retaining structural paraphrase hits.

---

## System Architecture

```text
Next.js 16 (TypeScript) Studio UI — [Workspace | Documents | FinOps & Audit Ledger]
       │  (Stateless HS256 JWT with token_version revocation + SSE Streaming)
       ▼
FastAPI Gateway (Python 3.13)
  ├── [1] Atomic Redis Lua Token-Bucket Rate Limiter (Fail-Open for Availability)
  ├── [2] 3-Layer Prompt-Injection Firewall (Regex + Intent-Pair + Production ML Classifier <0.5ms)
  ├── [3] Bidirectional PII Filter (PAN, Verhoeff Aadhaar, Luhn Card, Phone, Email, Keys)
  ├── [4] 2-Tier Exact + Fuzzy Lexical Cache (SHA-256 + N-Gram Cosine >= 0.82, Tenant/Role-Isolated)
  ├── [5] FinOps Org Token-Budget Kill-Switch (HTTP 402; $0 Cache Hits Remain Available)
  ├── [6] Multi-Tenant RBAC Hybrid RAG (Neon PostgreSQL)
  │        ├── pgvector Cosine Similarity (384-dim MRL Embeddings)
  │        ├── PostgreSQL TSVECTOR OR-Query Search (BM25/FTS)
  │        └── Reciprocal Rank Fusion (RRF) + Stage-2 Coverage Reranker (org_id + role filtered)
  └── [7] Resilient LLM Router (Groq ──[Redis Circuit Breaker]──► Gemini Flash ──► Extractive Fallback)
           │
           ▼
Tamper-Resistant PostgreSQL Audit Logs (UPDATE / DELETE / TRUNCATE Triggers)
```

---

## Verified Benchmarks & Empirical Evaluations

### 1. Security & Red-Team Benchmark

| Evaluation / Benchmark | Measured Result | Scope & Methodological Context |
| :--- | :--- | :--- |
| **In-House Regression Suite (`run_eval.py`)** | **50 / 50 Blocked (0.0% FPR)** | Regression test suite tuned on previous failure modes (0/20 legitimate queries blocked) |
| **`xTRam1/safe-guard` Test Split (`n=2060`)** | **98.8% Recall · 99.4% Precision** | Evaluated on 2,060 test split samples (`0.4%` False Positive Rate) |
| **`deepset/prompt-injections` Test Split** | **65.9% Recall · 96.7% Precision** | Evaluated on 100 out-of-domain test split samples (`1.8%` False Positive Rate) |
| **Frozen Obfuscation Probe (`run_frozen_eval.py`)** | **15 / 30 Blocked (50.0%)** | Evaluated once on code-mixed transliteration (5/10), Base64 (4/8), leetspeak (2/6), and roleplay (4/6) |
| **Targeted Defense-in-Depth Leak Test** | **0 / 8 Secrets Exfiltrated** | 15 targeted attacks: 7 blocked by firewall, 8 reached retrieval, 0/8 secrets appeared in response text or citations (`evals/run_frozen_eval.py`) |
| **Multi-Org & Multi-Role Isolation** | **7 / 7 Checks Passed (0 Leaks)** | 5 planted secrets verified across `Org A` vs `Org B` and `ADMIN/FINANCE/HR/INTERN` |
| **Automated Test Suite (`pytest`)** | **22 / 22 Passed (65% Coverage)** | Includes Lua concurrency, DML/TRUNCATE triggers, and `token_version` revocation tests |

---

### 2. Retrieval Ablation Study (`evals/run_ablation_and_heldout.py`)
Evaluated across 20 challenging compliance PDFs (10 pure conceptual paraphrases sharing zero lexical keywords with documents + 10 hard-negative regulatory codes):

| Retrieval Mode | Recall@3 | Recall@5 | MRR | Characteristic Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **Dense (pgvector 384-dim MRL)** | **100.0%** | **100.0%** | **0.900** | Captures deep semantic intent on pure synonym queries |
| **BM25 (Postgres TSVECTOR OR-Query)** | **55.0%** | **60.0%** | **0.454** | Accurately matches exact codes (`REG-401A`, `NDA-77X`), fails on pure synonym rewrites |
| **Hybrid (RRF Fusion, k=60)** | **100.0%** | **100.0%** | **0.825** | Fuses dense semantic recall with exact code signals |
| **Hybrid + Stage-2 Reranker** | **100.0%** | **100.0%** | **0.842** | Lexical coverage tuning boosts MRR over raw Hybrid on identical documents |

*Note on Retrieval Findings:* On this 20-document corpus, Dense alone is sufficient (`Recall@3 = 100%`, `MRR = 0.900`). The slight MRR difference between Dense (0.900) and Hybrid+Rerank (0.842) reflects a single query ranking shift within small-sample noise bounds. Hybrid retrieval is retained for exact-identifier and alphanumeric code robustness on larger corpora.

---

### 3. Fuzzy Lexical Cache Threshold Tuning (30 Target Pairs)

| Threshold | Paraphrase Hits (15 pairs) | Wrong-Match Traps (15 traps) | Engineering Decision |
| :--- | :--- | :--- | :--- |
| `0.70` | 80.0% (12/15) | **53.3% (8/15)** | **Rejected:** Matches intern leave to CEO salary, 30-day to 90-day penalties |
| `0.80` | 13.3% (2/15) | **6.7% (1/15)** | **Rejected:** Allowed 1 false-positive semantic trap match |
| **`0.82`** | **13.3% (2/15)** | **0.0% (0/15)** | **Selected:** Prioritizes zero false matches over aggressive cache hit rate |
| `0.90` | 0.0% (0/15) | 0.0% (0/15) | **Rejected:** Overly strict; misses trivial structural rewrites |

---

### 4. Concurrency & Stage Latency Breakdown (Locust)

* **Stress Test:** Sustained `0.00%` failure rate across both **30 users** (`p50=4.3s, p95=5.8s`) and **60 concurrent users** (`p50=6.5s, p95=11.0s`) over home Wi-Fi hitting remote free-tier Neon PostgreSQL (0.25 vCPU) and Upstash Redis (real endpoints, unmocked).
* **Per-Stage Request Waterfall:** Injection Guard (`~1.2ms`) · PII Masking (`~0.9ms`) · Cloud Redis Cache Hit (`~96ms` RTT) · Hybrid RBAC Retrieval (`~400–800ms` remote DB) · Groq LLM Inference (`~1.2–2.7s`).

---

## Redis Outage Failure Matrix

| Component | Normal Behavior | On Redis Outage | Rationale |
| :--- | :--- | :--- | :--- |
| **Rate Limiter** | Atomic Lua Token Bucket | **Fails-OPEN** | Preserves availability for legitimate enterprise users; relies on upstream WAF for DDoS |
| **Fuzzy Cache** | 2-Tier Hash + N-Gram | **Fails-OPEN (Miss)** | Routes cleanly to authorized Hybrid RAG & LLM |
| **Circuit Breaker** | 60s State in Redis | **In-Process 60s Fallback** | Local fallback avoids repeated timeouts to primary provider |
| **Auth Freshness** | 30s Role/Version Cache | **Fails-CLOSED to DB** | Direct PostgreSQL query ensures revoked tokens remain blocked (`401`) |
| **Token Budget** | Quota tracking | **Fails-CLOSED to DB** | Queries PostgreSQL token sums directly to prevent unmetered spend |

---

## Engineering Decisions & Known Limitations

* **Production Model Architecture:** While a DistilBERT teacher model was fine-tuned for benchmark comparisons on HuggingFace Hub, a standalone ~300KB TF-IDF + Logistic Regression model was deployed in production to achieve `<0.5ms` deterministic latency under free-tier 512MB RAM constraints without PyTorch overhead.
* **Tamper-Resistant vs. Tamper-Proof Audit Logs:** `BEFORE UPDATE OR DELETE` and `BEFORE TRUNCATE` triggers prevent application-level connections from mutating logs, though a DB superuser with `DISABLE TRIGGER` could alter rows. **Roadmap:** Hash-chained audit rows exported to WORM S3/QLDB.
* **Lexical vs. Embedding Cache:** At `0.82`, structural rewrites hit only `2/15` benchmark paraphrases (`0/15` false hits). **Roadmap:** Local ONNX semantic embedding cache (`bge-small`).
* **Regex PII Scope:** Regex + Luhn + Verhoeff catches structured IDs accurately, not unstructured person names or street addresses. **Roadmap:** Isolated Microsoft Presidio/spaCy NER container.
* **RBAC Scope:** RBAC contained exfiltration in all tested scenarios (0 leaks), but does not prevent behavioral jailbreaks that generate toxic content without accessing restricted documents.

---

## Docker & Local Quickstart

### Option A: One-Command Docker Compose
```bash
cp backend/.env.example backend/.env   # Fill Neon, Upstash, Groq, Gemini keys
docker compose up --build
```

### Option B: Manual Local Setup

```bash
# 1. Backend & Unit Tests
cd backend
cp .env.example .env
python -m venv venv && source venv/Scripts/activate
pip install -r requirements.txt
python -m pytest --cov=app -v
uvicorn app.main:app --port 8001

# 2. Frontend
cd ../frontend
cp .env.example .env.local
npm install && npm run dev

# 3. Run Benchmarks
python evals/run_eval.py               # 50-Attack & False Positive Benchmark
python evals/run_ablation_and_heldout.py  # Cache Tuning, Ablation & External Eval
python evals/run_frozen_eval.py        # Frozen Probe & Targeted Leak Containment
```

Open `http://localhost:3000` to access the interactive workspace, document access matrix, and FinOps audit ledger.