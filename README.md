# VeilGuard — Multi-Tenant AI Security Gateway & Compliance RAG

[![VeilGuard CI](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml/badge.svg)](https://github.com/manyataasaxena/VeilGuard/actions/workflows/ci.yml)
[![Pytest Suite](https://img.shields.io/badge/pytest-26%20passed-brightgreen)](https://github.com/manyataasaxena/VeilGuard)
[![Test Coverage](https://img.shields.io/badge/coverage-82.17%25%20(80%25%20CI%20Gate)-blue)](https://github.com/manyataasaxena/VeilGuard)
[![HuggingFace Model](https://img.shields.io/badge/HuggingFace-DistilBERT%20Teacher-yellow)](https://huggingface.co/manyata-saxena/veilguard-injection-detector)

> **VeilGuard** is a multi-tenant, full-stack AI security gateway and compliance knowledge platform. It sits between enterprise employees and external LLMs to enforce **bidirectional PII redaction**, **multi-layer prompt-injection defense**, **database-level PostgreSQL RLS**, **FinOps budget kill-switches**, and **circuit-breaker failover**.

---

## Executive Summary: What the Empirical Data Shows

* **De-obfuscation Normalization Closes the Generalization Gap:** On a 100-prompt obfuscated adversarial suite (Leetspeak, Base64, Hex payloads, and Romanized transliterations), pre-inference de-obfuscation lifted detection recall from **15.0% (15/100) to 88.0% (88/100)** (+73.0% net recall gain).
* **Defense-in-Depth Tested on Bypass Paths (0/8 Leaks):** When obfuscated attack vectors were rewritten to actively target an `ADMIN`-only planted secret as an `INTERN` user, **7 were blocked by input firewalls** and **8 reached the retrieval pipeline**. Across all 8 classifier-bypassed requests, the secret did not appear in response text or citation snippets (tested on one secret and one role pair; evidence of containment on tested paths rather than formal proof).
* **PostgreSQL RLS Drops Unguarded Queries at Engine Layer:** When application queries deliberately omitted the `WHERE allowed_roles` clause, database-enforced Row-Level Security under the non-bypassing `veilguard_app` role returned **0 rows to an `INTERN` and 1 row to an `ADMIN`**.
* **Neuro-Symbolic Cache Eliminates False-Match Traps:** Pairing 384-dim embedding cosine similarity (`>= 0.78`) with deterministic numeric/polarity guards lifted safe paraphrase hits **3.5x (from 13.3% to 46.7%) while maintaining 0 out of 15 wrong-match traps** (preventing dangerous collisions like intern vs. CEO policies or 30-day vs. 90-day penalties).

---

## System Architecture

```text
Next.js 16 (TypeScript) Studio UI — [Workspace | Documents | FinOps & Audit Ledger]
       │  (15m Stateless HS256 JWT + 7d Refresh Tokens + Redis Logout Denylist)
       ▼
FastAPI Gateway (Python 3.13)
  ├── [1] Atomic Redis Lua Token-Bucket Rate Limiter (Fail-Open for Availability)
  ├── [2] De-obfuscation Pipeline (Unicode NFKD + Leetspeak Map + Base64/Hex Decode + Translit)
  ├── [3] 3-Layer Prompt-Injection Firewall (Regex + Intent-Pair + Production ML Classifier <0.5ms)
  ├── [4] Bidirectional PII Filter (PAN, Verhoeff Aadhaar, Luhn Card, Phone, Email, Keys, NER Names/Addresses)
  ├── [5] Neuro-Symbolic Semantic Cache (SHA-256 + 384-dim Cosine >= 0.78 + Numeric/Polarity Guard)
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

## Key Benchmark Highlights

| Metric | Result | Source / Scope |
| :--- | :--- | :--- |
| **Automated Test Coverage** | **82.17% (26 / 26 Passing)** | Includes Lua concurrency, RLS bypass, DML/TRUNCATE triggers, and token revocation (`--cov-fail-under=80`) |
| **De-obfuscation Gain** | **15.0% → 88.0% Recall (+73%)** | 100 obfuscated prompts (Leetspeak 92%, Base64 100%, Hex 84%, Code-Mixed 76%) |
| **In-House Security Suite** | **50 / 50 Blocked · 0.0% FPR** | 50 adversarial attacks & 20 legitimate compliance queries (`evals/run_eval.py`) |
| **Large Regulatory Retrieval** | **Recall@5: 95.5% · MRR: 0.895** | 40 multi-page PDFs (240 competing chunks) across 22 hard queries (`evals/run_scale_rag_and_faithfulness.py`) |
| **LLM Faithfulness vs. Lexical** | **97.0% Grounded / 3.0% Hallucinated** | Evaluated via LLM-as-a-Judge vs. fast lexical heuristic |
| **MRL Storage Optimization** | **50% RAM Reduction (14.65 MB)** | 384-dim Matryoshka embeddings match 768-dim recall (`Recall@3 = 100%`, `MRR = 0.850`) |
| **Concurrency Stability** | **0.00% Failure Rate (60 Users)** | Tested via headless Locust over home Wi-Fi against remote Neon DB (0.25 vCPU) |

> Detailed empirical research tables, ablation curves, and failure analyses are documented in [**`docs/EVALS.md`**](docs/EVALS.md).  
> STRIDE Threat Model is documented in [**`docs/THREAT_MODEL.md`**](docs/THREAT_MODEL.md).  
> Architecture Decision Records (ADRs) are documented in [**`docs/ADRS.md`**](docs/ADRS.md).

---

## Redis Outage Failure Matrix

| Component | Normal Behavior | On Redis Outage | Rationale |
| :--- | :--- | :--- | :--- |
| **Rate Limiter** | Atomic Lua Token Bucket | **Fails-OPEN** | Preserves availability for legitimate enterprise users; relies on upstream WAF for DDoS |
| **Semantic Cache** | 2-Tier Hash + 384-dim Vector | **Fails-OPEN (Miss)** | Routes cleanly to authorized Hybrid RAG & LLM |
| **Circuit Breaker** | 60s State in Redis | **In-Process 60s Memory Fallback** | Local memory fallback avoids repeated timeouts to primary provider |
| **Auth Freshness** | 30s Role/Version Cache | **Fails-CLOSED to DB** | Direct PostgreSQL query ensures revoked tokens remain blocked (`401`) |
| **Token Budget** | Quota tracking | **Fails-CLOSED to DB** | Queries PostgreSQL token sums directly to prevent unmetered spend |

---

## Quickstart

### 1. Docker Compose (One-Command Launch)
```bash
cp backend/.env.example backend/.env   # Fill Neon, Upstash, Groq, Gemini keys
docker compose up --build
```

### 2. Manual Local Setup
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

# Run Empirical Benchmark Suite
python evals/run_eval.py                        # 50-Attack & False Positive Benchmark
python evals/run_deobfuscation_eval.py          # 100-Prompt De-obfuscation & Live Neon RLS Proof
python evals/run_phase2_cache_and_indirect.py   # Neuro-Symbolic Cache & 30-PDF Indirect Injection
python evals/run_scale_rag_and_faithfulness.py  # 240-Chunk Regulatory Corpus & LLM Judge
```

Open `http://localhost:3000` to access the interactive workspace, document access matrix, and FinOps audit ledger.