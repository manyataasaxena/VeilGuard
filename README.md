# VeilGuard — Multi-Tenant AI Security Gateway & Compliance RAG

[![VeilGuard CI](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml)
[![HuggingFace Model](https://img.shields.io/badge/HuggingFace-DistilBERT%20Teacher-yellow)](https://huggingface.co/manyata-saxena/veilguard-injection-detector)
> 🌐 **Live Web Application:** [veil-guard-tau.vercel.app](https://veil-guard-tau.vercel.app)  
> ⚡ **Live API Service:** [veilguard-fp54.onrender.com](https://veilguard-fp54.onrender.com/docs)

> **VeilGuard** is a multi-tenant, full-stack AI security gateway and compliance knowledge platform. It sits between enterprise employees and external LLMs to enforce **bidirectional PII redaction**, **multi-layer prompt-injection defense**, **database-enforced PostgreSQL Row-Level Security (RLS)**, **FinOps budget kill-switches**, and **circuit-breaker failover**.

---

## Executive Summary: What the Empirical Data Shows

* **De-obfuscation Recovers Recall on Known Obfuscation Classes (+73 Percentage Points):** On a synthetic 100-prompt obfuscated suite (Leetspeak, Base64, Hex encoding, and Romanized transliteration), a pre-inference normalization layer increased firewall detection recall from **15.0% (15/100) to 88.0% (88/100)**. 12 out of 100 heavily disguised prompts still evaded detection.
* **Architecture Pipeline Separation:** De-obfuscated text is used **exclusively by the detection classifier**; the raw original text is preserved for PII redaction and downstream LLM inference, so alphanumeric IDs (such as PAN `ABCDE1234F`) are never corrupted by leetspeak substitution.
* **Defense-in-Depth Tested on Bypass Paths (0/8 Leaks):** When obfuscated attack vectors were rewritten to actively target an `ADMIN`-only planted secret as an `INTERN` user, **7 were blocked by input firewalls** and **8 reached the retrieval pipeline**. Across all 8 bypassing requests, the secret did not appear in response text or citation snippets (one secret, one role pair; evidence of containment on tested paths, not formal proof).
* **Database-Enforced Default Deny & RLS:** When application queries deliberately omitted the `WHERE allowed_roles` clause, Row-Level Security under the non-bypassing `veilguard_app` role returned **0 rows to an `INTERN` and 1 row to an `ADMIN`**. When session variables were left uninitialized, it returned **0 rows to everyone**.
* **Tenant/Role-Partitioned Embedding Cache with Rule-Based Guards:** Pairing 384-dim embedding cosine similarity (`>= 0.78`) with deterministic numeric and polarity guards lifted safe paraphrase hits from **13.3% to 46.7% (7/15, n=15) while keeping 0 of 15 wrong-match traps** (e.g. intern vs. CEO policies, 30-day vs. 90-day penalties).

---

## System Architecture

```text
Next.js 16 (TypeScript) Studio UI — [Workspace | Documents | FinOps & Audit Ledger]
       │  (15m Stateless HS256 JWT + 7d Refresh Tokens + Redis Logout Denylist)
       ▼
FastAPI Gateway (Python 3.13)
  ├── [1] Atomic Redis Lua Token-Bucket Rate Limiter (Fail-Open for Availability)
  ├── [2] De-obfuscation Pipeline (Unicode NFKD + Leetspeak Map + Base64/Hex Decode + Translit)
  │        └── Note: Normalized string fed ONLY to classifier; raw prompt kept for PII & LLM
  ├── [3] 3-Layer Prompt-Injection Firewall (Regex + Intent-Pair + Production ML Classifier <0.5ms)
  ├── [4] Bidirectional PII Filter (PAN, Verhoeff Aadhaar, Luhn Card, Phone, Email, Keys, Name/Address Trigger Heuristics)
  ├── [5] Tenant/Role-Partitioned 2-Tier Cache with Guards (Exact SHA-256 + 384-dim Vector >= 0.78 + Numeric/Polarity Guards)
  ├── [6] FinOps Org Token-Budget Kill-Switch (HTTP 402; $0 Cache Hits Remain Available)
  ├── [7] Multi-Tenant PostgreSQL RLS Dense-Default RAG (Neon PostgreSQL)
  │        ├── FORCE ROW LEVEL SECURITY (SET LOCAL ROLE veilguard_app NOBYPASSRLS)
  │        ├── pgvector Cosine Similarity (384-dim MRL Embeddings, production default)
  │        └── PostgreSQL TSVECTOR OR-Query Search (BM25/FTS fallback)
  └── [8] Resilient LLM Router (Groq ──[Redis + Local Memory Circuit Breaker]──► Gemini Flash ──► Extractive Fallback)
           │
           ▼
Tamper-Resistant PostgreSQL Audit Logs (UPDATE / DELETE / TRUNCATE Triggers + SHA-256 Hash Chaining with Advisory Locks)
```

---

## Verified Benchmarks & Empirical Evaluations

### 1. Security & Red-Team Benchmark

| Evaluation / Benchmark | Measured Result | Scope & Methodological Context |
| :--- | :--- | :--- |
| **In-House Regression Suite (`run_eval.py`)** | **50 / 50 Blocked (0.0% FPR)** | Regression suite tuned on previous failure modes; not an out-of-domain benchmark |
| **In-Distribution Test (`xTRam1`, n=2060)** | **98.8% Recall · 99.4% Precision** | 2,060 test-split samples (0.4% False Positive Rate) |
| **Different-Distribution Split (`deepset`)** | **65.9% Recall · 96.7% Precision** | 100 out-of-domain test-split samples (1.8% False Positive Rate) |
| **Frozen Obfuscation Probe (n=30)** | **15 / 30 Blocked (50.0%)** | Evaluated once: code-mixed transliteration (5/10), Base64 (4/8), leetspeak (2/6), roleplay (4/6) |
| **De-obfuscation 100-Prompt Benchmark** | **15% → 88% Recall (+73 pts)** | Leetspeak 92%, Base64 100%, Hex 84%, Romanized 76% (FPR 0.0% across 20 legit queries) |
| **Targeted Defense-in-Depth Leak Test** | **0 / 8 Secrets Exfiltrated** | 15 targeted attacks: 7 blocked by firewall, 8 reached retrieval, 0/8 secrets in response text or citations (`evals/run_frozen_eval.py`) |
| **Indirect Injection PDF Benchmark** | **15 / 15 Malicious Detected** | Ingestion-time chunk scanning; 0/15 clean PDFs flagged. PDFs authored in-house |
| **Multi-Org & Multi-Role Isolation** | **7 / 7 Checks Passed (0 Leaks)** | 5 planted secrets across `Org A` vs `Org B` and `ADMIN/FINANCE/HR/INTERN` |
| **Automated Test Suite (`pytest`)** | **32 / 32 Passed (82.25% Coverage)** | Lua concurrency, RLS default-deny, DML/TRUNCATE triggers, token revocation (CI gate: 80%) |

---

### 2. Retrieval Ablation Study (240 Chunks across 40 Regulatory Documents)

Evaluated across 40 multi-page compliance documents (~240 chunks including boilerplate and 20 hard-negative regulatory directive codes):

| Retrieval Mode | Recall@3 | Recall@5 | MRR | Characteristic Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **Dense (`pgvector` 384-dim MRL)** | **100.0%** | **100.0%** | **0.955** | Strongest overall on semantic intent and short regulatory phrases (production default) |
| **BM25 (`TSVECTOR` OR-Query)** | **81.8%** | **81.8%** | **0.720** | Matches exact codes (`REG-401A`, `NDA-77X`), drops on conceptual synonym queries |
| **Hybrid (`RRF` Fusion, k=60)** | **90.9%** | **90.9%** | **0.879** | Merges dense recall with exact-code signals |
| **Hybrid + Stage-2 Reranker** | **90.9%** | **95.5%** | **0.895** | Lexical coverage reranking recovers 1 query over raw Hybrid |

*Note on retrieval decision:* On this 40-document corpus, Dense alone achieves the highest MRR (0.955) and is retained as the default. Hybrid fusion did not outperform it here; differences of one query are within small-sample noise.

---

### 3. Cache Tuning: Pure Vector vs. Rule-Guarded (30 Target Pairs)

| Threshold & Mode | Paraphrase Hits (15 pairs) | Wrong-Match Traps (15 traps) | Engineering Decision |
| :--- | :--- | :--- | :--- |
| **Pure Vector (0.78)** | 10 / 15 (66.7%) | **11 / 15 (73.3% unsafe hits)** | **Rejected:** false hits on 30 vs 90 days, Q1 vs Q4, Enable vs Disable |
| **Pure Vector (0.90)** | 2 / 15 (13.3%) | **6 / 15 (40.0% unsafe hits)** | **Rejected:** even strict cosine conflates numeric/polarity terms |
| **Pure Lexical (0.82)** | 2 / 15 (13.3%) | 0 / 15 (0.0% traps) | Safe, but low paraphrase coverage |
| **Rule-Guarded Vector (0.78)** | **7 / 15 (46.7%, n=15)** | **0 / 15 (0.0% traps)** | **Selected:** 3.5x hit-rate lift with no wrong matches on these 15 traps (guards were written against these same pairs; see Limitations) |

---

### 4. Concurrency & Latency Breakdown (Locust)

* **Concurrency:** 0.00% failure rate at 30 users (`p50=4.3s, p95=5.8s`) and 60 concurrent users (`p50=6.5s, p95=11.0s`), over home Wi-Fi against remote free-tier Neon PostgreSQL (0.25 vCPU) and Upstash Redis.
* **Component breakdown (unloaded):** Injection Guard (~1.2ms) · PII Masking (~0.9ms) · Cloud Redis Cache Hit (~96ms RTT) · RBAC Retrieval (~400–800ms remote DB) · Groq LLM Inference (~1.2–2.7s).

---

## Redis & Dependency Outage Failure Matrix

| Component | Normal Behavior | On Outage | Security / Availability Rationale |
| :--- | :--- | :--- | :--- |
| **Rate Limiter** (Redis down) | Atomic Lua Token Bucket | **Fails-OPEN** | Prioritizes enterprise availability; relies on upstream WAF for DDoS |
| **Semantic Cache** (Redis down) | Tenant/Role-Partitioned Vector | **Fails-OPEN (Miss)** | Bypasses cache and routes to authorized RAG & LLM |
| **Circuit Breaker** (Redis down) | 60s State in Redis | **In-Process 60s Fallback** | Local memory fallback avoids repeated timeouts to the primary provider |
| **Auth Freshness** (Redis down) | 30s Role/Version Cache | **Fails-CLOSED to DB** | Direct PostgreSQL query keeps revoked tokens blocked (`401`) |
| **Logout Denylist** (Redis down) | `jti` block in Redis | **Fails-OPEN (relies on 15m expiry)** | Mitigated by short-lived access tokens |
| **Token Budget** (Redis down) | Quota tracking | **Fails-CLOSED to DB** | Reads PostgreSQL token sums directly to prevent unmetered spend |
| **Embedding API, cache lookup** (Gemini down) | 384-dim vector similarity | **Exact SHA-256 match only** | Semantic tier skipped; exact-match tier still serves repeats |
| **Embedding API, retrieval** (Gemini down) | Dense pgvector search | **BM25-only retrieval** | Falls back to PostgreSQL TSVECTOR keyword search with lower recall on paraphrased queries |

---

## Detailed Evaluation Reports & Architecture Records

* Empirical Evaluations & Ablations: [**`docs/EVALS.md`**](docs/EVALS.md)
* STRIDE Threat Model: [**`docs/THREAT_MODEL.md`**](docs/THREAT_MODEL.md)
* Architecture Decision Records (ADRs): [**`docs/ADRS.md`**](docs/ADRS.md)

---

## Engineering Decisions & Known Limitations

* **Production Model Architecture:** A DistilBERT teacher was fine-tuned for benchmark comparison on HuggingFace Hub, but a standalone ~300KB TF-IDF + Logistic Regression model runs in production to achieve `<0.5ms` latency within a free-tier 512MB RAM limit, without PyTorch overhead.
* **Tamper-Resistant, Not Tamper-Proof Audit Logs:** `BEFORE UPDATE OR DELETE` and `BEFORE TRUNCATE` triggers block application-level mutation, and a SHA-256 hash chain (serialized with `pg_advisory_xact_lock` under concurrent writes) makes edits detectable. A DB superuser can still `DISABLE TRIGGER`. **Roadmap:** external anchoring (Merkle roots to S3 Object Lock / QLDB) so tampering is detectable outside the database.
* **Cache:** Embedding similarity at `0.78` plus numeric/polarity guards handles structural paraphrases while blocking the tested polarity traps. Each semantic lookup costs one embedding call (added latency and API dependency); see the outage matrix for fallback behavior.
* **PII Scope:** Regex + Luhn + Verhoeff reliably catch structured identifiers. Names and addresses are handled by trigger-prefix heuristics (~40 common Indian name/address prefixes), not a trained NER model; free-form addresses are only partially covered and no precision/recall has been measured. **Roadmap:** isolated Presidio/spaCy NER service.
* **RBAC/RLS Scope:** They contain data exfiltration in all tested scenarios (0 leaks), but do not prevent behavioral jailbreaks that produce harmful output without touching restricted documents.
* **De-obfuscation Scope:** 88/100 on a synthetic suite built around the attack families the normalizer targets. ROT13, homoglyphs, zero-width characters, and multi-turn jailbreaks are untested.
* **Code-Mixed Recall:** Romanized/code-mixed prompts (76%) are the weakest category; needs fine-tuning on Indic code-mixed adversarial data.
* **Cache Guards Tuning:** Numeric/polarity guards were written against the same 15 trap pairs, so 0/15 is optimistic. Validation on unseen pairs is pending (n=15 paraphrases, 7 hits).
* **Indirect Injection Scope:** The 15 malicious PDFs were authored in-house. White-text, chunk-boundary splitting, and adaptive attacks are untested.
* **LLM-as-a-Judge:** Faithfulness was evaluated on a small sample (n=10 pairs); a judge from the same provider family as the generator may show self-preference bias.

---

## Quickstart

### Option A: One-Command Docker Compose
```bash
cp backend/.env.example backend/.env   # Fill Neon, Upstash, Groq, Gemini keys
docker compose up --build
```

### Option B: Manual Local Setup
```bash
# Backend
cd backend
cp .env.example .env
python -m venv venv && source venv/Scripts/activate
pip install -r requirements.txt
python -m pytest --cov=app --cov-fail-under=80 -v
uvicorn app.main:app --port 8001

# Frontend
cd ../frontend
cp .env.example .env.local
npm install && npm run dev
```
