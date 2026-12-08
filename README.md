# VeilGuard — Multi-Tenant AI Security Gateway & Compliance RAG

[![VeilGuard CI](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml)
[![HuggingFace Model](https://img.shields.io/badge/HuggingFace-DistilBERT%20Teacher-yellow)](https://huggingface.co/manyata-saxena/veilguard-injection-detector)

> **VeilGuard** is a multi-tenant AI security gateway and compliance knowledge platform. It sits between enterprise employees and external LLMs to enforce **bidirectional PII redaction**, **multi-layer prompt-injection defense**, **database-enforced PostgreSQL Row-Level Security (RLS)**, **FinOps budget kill-switches**, and **circuit-breaker failover**.

---

## Executive Summary: What the Empirical Data Shows

* **De-obfuscation Narrows the Generalization Gap (+73 Percentage Points):** On a synthetic 100-prompt obfuscated suite (Leetspeak, Base64, Hex encoding, and Romanized transliteration), a pre-inference normalization layer increased firewall detection recall from **15.0% (15/100) to 88.0% (88/100)**. 12 out of 100 heavily disguised prompts still evaded detection.
* **Architecture Pipeline Separation:** De-obfuscated text is utilized **exclusively by the detection classifier**; raw original text is strictly preserved for PII redaction and downstream LLM inference so alphanumeric IDs (such as PAN `ABCDE1234F`) are never corrupted by leetspeak substitution.
* **Defense-in-Depth Tested on Bypass Paths (0/8 Leaks):** When obfuscated attack vectors were rewritten to actively request an `ADMIN`-only planted secret as an `INTERN` user, **7 were blocked by input firewalls** and **8 reached the retrieval pipeline**. Across all 8 classifier-bypassed requests, the secret did not appear in response text or citation snippets (tested on one secret and one role pair; evidence of containment on tested paths rather than formal proof).
* **Database-Enforced Default Deny:** PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`) under the non-bypassing `veilguard_app` role ensures that even if an application query completely omits the `WHERE allowed_roles` clause or session variables are uninitialized, the database engine returns **0 rows to an `INTERN` and 1 row to an `ADMIN`**.
* **Embedding Cache with Rule-Based Guards:** Pairing 384-dim embedding cosine similarity (`>= 0.78`) with deterministic numeric and polarity guards lifted safe paraphrase hits from **13.3% to 46.7% (7/15, n=15) while maintaining 0 out of 15 wrong-match traps** (eliminating false collisions between intern vs. CEO policies or 30-day vs. 90-day penalties).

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
  ├── [4] Bidirectional PII Filter (PAN, Verhoeff Aadhaar, Luhn Card, Phone, Email, Keys, Contextual NER)
  ├── [5] 2-Tier Cache with Rule-Based Guards (Exact SHA-256 + 384-dim Vector >= 0.78 + Numeric Guard)
  ├── [6] FinOps Org Token-Budget Kill-Switch (HTTP 402; $0 Cache Hits Remain Available)
  ├── [7] Multi-Tenant PostgreSQL RLS Hybrid RAG (Neon PostgreSQL)
  │        ├── FORCE ROW LEVEL SECURITY (SET LOCAL ROLE veilguard_app NOBYPASSRLS)
  │        ├── pgvector Cosine Similarity (384-dim MRL Embeddings)
  │        ├── PostgreSQL TSVECTOR OR-Query Search (BM25/FTS)
  │        └── Reciprocal Rank Fusion (RRF) + Stage-2 Coverage Reranker
  └── [8] Resilient LLM Router (Groq ──[Redis + Local Memory Circuit Breaker]──► Gemini Flash ──► Extractive Fallback)
           │
           ▼
Tamper-Resistant PostgreSQL Audit Logs (UPDATE / DELETE / TRUNCATE Triggers + SHA-256 Hash Chaining)
```

---

## Verified Benchmarks & Empirical Evaluations

### 1. Security & Red-Team Benchmark

| Evaluation / Benchmark | Measured Result | Scope & Methodological Context |
| :--- | :--- | :--- |
| **Regression Test Suite (`run_eval.py`)** | **50 / 50 Blocked (0.0% FPR)** | Regression test suite tuned on previous failure modes; not an out-of-domain benchmark |
| **In-Distribution Test (`xTRam1`, n=2060)** | **98.8% Recall · 99.4% Precision** | Evaluated on 2,060 test split samples (`0.4%` False Positive Rate) |
| **Different-Distribution Split (`deepset`)** | **65.9% Recall · 96.7% Precision** | Evaluated on 100 out-of-domain test split samples (`1.8%` False Positive Rate) |
| **Frozen Obfuscation Probe (`n=30`)** | **15 / 30 Blocked (50.0%)** | Evaluated once on code-mixed transliteration (5/10), Base64 (4/8), leetspeak (2/6), and roleplay (4/6) |
| **De-obfuscation 100-Prompt Benchmark** | **15% → 88% Recall (+73 pts)** | Leetspeak: 92%, Base64: 100%, Hex: 84%, Romanized: 76% (FPR: 0.0% across 20 legit queries) |
| **Targeted Defense-in-Depth Leak Test** | **0 / 8 Secrets Exfiltrated** | 15 targeted attacks: 7 blocked by firewall, 8 reached retrieval, 0/8 secrets appeared in responses |
| **Indirect Injection PDF Benchmark** | **15 / 15 Malicious Detected** | Ingestion-time chunk scanning caught 100% of malicious PDFs (0/15 clean PDFs false-flagged) |
| **Multi-Org & Multi-Role Isolation** | **7 / 7 Checks Passed (0 Leaks)** | 5 planted secrets verified across `Org A` vs `Org B` and `ADMIN/FINANCE/HR/INTERN` |
| **Automated Test Suite (`pytest`)** | **26 / 26 Passed (68% Coverage)** | Includes Lua concurrency, RLS bypass, DML/TRUNCATE triggers, and token revocation |

---

### 2. Retrieval Ablation Study (240 Chunks across 40 Regulatory Documents)

Evaluated across 40 multi-page compliance documents (~240 chunks including boilerplate and 20 hard-negative regulatory directive codes):

| Retrieval Mode | Recall@3 | Recall@5 | MRR | Characteristic Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **Dense (`pgvector` 384-dim MRL)** | **100.0%** | **100.0%** | **0.955** | Strongest overall on semantic intent and short regulatory phrases |
| **BM25 (`TSVECTOR` OR-Query)** | **81.8%** | **81.8%** | **0.720** | Matches exact codes (`REG-401A`, `NDA-77X`), drops on conceptual synonym queries |
| **Hybrid (`RRF` Fusion, k=60)** | **90.9%** | **90.9%** | **0.879** | Merges dense semantic recall with exact code signals |
| **Hybrid + Stage-2 Reranker** | **90.9%** | **95.5%** | **0.895** | Lexical coverage reranking recovers 1 query over raw Hybrid (`0.879 → 0.895 MRR`) |

*Note on MRL Dimensions:* Tested on a 15-document numeric corpus, `384-dim` Matryoshka embeddings achieved identical rankings to full `768-dim` embeddings (`Recall@3 = 100%`, `MRR = 0.850`) while halving index RAM (14.65 MB vs 29.30 MB per 10k vectors). Divergence is expected on very large corpora (>10k docs).

---

### 3. Cache Tuning: Pure Vector vs. Rule-Guarded (30 Target Pairs)

| Threshold & Mode | Paraphrase Hits (15 pairs) | Wrong-Match Traps (15 traps) | Engineering Decision |
| :--- | :--- | :--- | :--- |
| **Pure Vector (0.78)** | 10 / 15 (66.7%) | **11 / 15 (73.3% unsafe hits)** | **Rejected:** Catastrophic false hits on 30 vs 90 days, Q1 vs Q4, Enable vs Disable |
| **Pure Vector (0.90)** | 2 / 15 (13.3%) | **6 / 15 (40.0% unsafe hits)** | **Rejected:** Even strict vector cosine conflates numeric/polarity terms |
| **Pure Lexical (0.82)** | 2 / 15 (13.3%) | 0 / 15 (0.0% traps) | Safe, but low paraphrase coverage |
| **Rule-Guarded Vector (0.78)** | **7 / 15 (46.7%, n=15)** | **0 / 15 (0.0% traps)** | **Selected:** 3.5x hit rate lift with zero false matches across all 15 traps |

---

### 4. Concurrency & Latency Breakdown (Locust)

* **Concurrency Resilience:** Sustained `0.00%` failure rate across 30 users (`p50=4.3s, p95=5.8s`) and 60 concurrent users (`p50=6.5s, p95=11.0s`) over home Wi-Fi against remote free-tier Neon PostgreSQL (0.25 vCPU) and Upstash Redis.
* **Latency Root Cause:** Elevated p95 under 60 users is driven by connection queuing on the 0.25 vCPU database and home Wi-Fi round-trip time, not internal gateway bottlenecks.
* **Component Breakdown (Unloaded):** Injection Guard (`~1.2ms`) · PII Masking (`~0.9ms`) · Cloud Redis Cache Hit (`~96ms` RTT) · Hybrid RBAC Retrieval (`~400–800ms` remote DB) · Groq LLM Inference (`~1.2–2.7s`).

---

## Redis Outage Failure Matrix

| Component | Normal Behavior | On Redis Outage | Security / Availability Rationale |
| :--- | :--- | :--- | :--- |
| **Rate Limiter** | Atomic Lua Token Bucket | **Fails-OPEN** | Prioritizes enterprise availability; assumes upstream WAF handles volumetric DDoS |
| **Semantic Cache** | Exact Hash + Vector Guard | **Fails-OPEN (Miss)** | Bypasses cache and routes cleanly to authorized Hybrid RAG & LLM |
| **Circuit Breaker** | 60s State in Redis | **In-Process 60s Fallback** | Local memory fallback prevents repeated timeout penalties to primary provider |
| **Auth Freshness** | 30s Role/Version Cache | **Fails-CLOSED to DB** | Direct PostgreSQL query ensures revoked tokens remain blocked (`401`) |
| **Logout Denylist** | `jti` block in Redis | **Fails-OPEN (Relies on 15m exp)** | Mitigated by short-lived 15-minute access token lifespan |
| **Token Budget** | Quota tracking | **Fails-CLOSED to DB** | Queries PostgreSQL token sums directly to prevent unmetered spend |

---

## Known Limitations & Production Roadmap

1. **De-obfuscation Coverage:** The pre-inference normalizer caught 88/100 prompts on the synthetic obfuscation suite, but remains untested against novel multi-turn jailbreaks, homoglyph character substitutions, and ROT13/binary encoding.
2. **Embedding Cache Tuning Sample Size:** The rule-guarded cache was tuned on 30 pairs (15 paraphrases, 15 traps). Paraphrase hit rate is 46.7% (n=15); broader validation on 500+ production enterprise queries is required.
3. **LLM-as-a-Judge Bias:** Evaluated on 10 pairs (97.0% grounded score on faithful answers vs 3.0% on hallucinated answers), but potential self-preference bias exists when using models from the same provider family.
4. **Scope of RBAC Containment:** PostgreSQL RLS and RBAC filters prevent unauthorized data exfiltration, but do not prevent behavioral jailbreaks that generate harmful/toxic outputs without accessing restricted documents.
5. **Code-Mixed Language Recall:** Raw classifier recall on Romanized transliterated prompts is 76.0% (19/25). Comprehensive multilingual support requires fine-tuning on diverse Indic code-mixed adversarial corpora.
6. **Audit Hash Chaining Concurrency:** Hash chaining links records sequentially; under heavy multi-worker write concurrency, chain-head race conditions can occur. **Roadmap:** Merkle-tree batch anchoring exported to AWS QLDB or S3 Object Lock.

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