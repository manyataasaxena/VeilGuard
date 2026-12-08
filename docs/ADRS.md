# VeilGuard — Architecture Decision Records (ADRs)

## ADR-001: Single PostgreSQL (`pgvector` + `TSVECTOR`) vs. External Vector Database
* **Status:** Accepted
* **Context:** Storing document permissions in PostgreSQL while storing embeddings in an external vector DB (Pinecone/Qdrant) creates permission-sync drift when documents are deleted or roles updated.
* **Decision:** Store relational RBAC tables, 384-dim Matryoshka (`MRL`) embeddings, and `TSVECTOR` full-text search inside a single PostgreSQL instance.
* **Consequences:** Enables atomic `org_id` + `allowed_roles` filtering AND PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`) in one ACID transaction. Trade-off: Very large scale (>10M chunks) would require dedicated read replicas or sharded vector indexing (`HNSW`).

---

## ADR-002: Neuro-Symbolic Hybrid Cache vs. Pure Vector or Pure Lexical Cache
* **Status:** Accepted
* **Context:** Pure lexical N-gram caching at `0.82` had `0/15` traps but only `13.3%` paraphrase hits. Conversely, pure 384-dim embedding caching at `0.78` achieved `66.7%` hits but caused `11/15 (73.3%)` dangerous false matches (`30 days` vs `90 days`, `Q1` vs `Q4`, `Enable` vs `Disable`).
* **Decision:** Pair `384-dim` embedding cosine similarity (`>= 0.78`) with a deterministic symbolic guard requiring exact numeric/code equality, matching polarity keywords, and matching proper nouns—reusing the query vector computed for RAG so cache misses incur zero extra embedding API calls.
* **Consequences:** Lifts safe paraphrase hit rate **3.5x (`13.3% -> 46.7%`) while maintaining `0/15` wrong-match traps**. Trade-off: Synonyms introducing mismatched numbers (e.g., `"page 4"` vs `"breach"`) conservatively fall back to RAG.

---

## ADR-003: Standalone TF-IDF+LR Classifier (`<0.5ms`, 300KB) vs. Hosted DistilBERT
* **Status:** Accepted
* **Context:** A fine-tuned `DistilBERT` teacher model achieved `99.51%` accuracy (`n=2,060`), but HuggingFace serverless `hf-inference` rejects custom models, HF Docker Spaces require paid tiers, and PyTorch exceeds 512MB free-tier cloud RAM.
* **Decision:** Train a standalone word+bigram TF-IDF + Logistic Regression classifier on the same `8,787` labeled samples and export its weights into a ~300KB pure-Python JSON artifact, preceded by a de-obfuscation layer (Unicode NFKD, leetspeak, Base64/Hex decode, Romanized keyword mapping).
* **Consequences:** Runs in `<0.5ms` with zero ML runtime dependencies (`99.42%` Acc / `98.77%` Recall on `xTRam1` `n=2,060`; de-obfuscation lifted 100-prompt obfuscated recall from `15% -> 88%`). Trade-off: Weak on unseen phrasing/novel languages outside the vocabulary (`65.9%` on `deepset` test split), mitigated via defense-in-depth.

---

## ADR-004: Groq Primary + Dual-Layer Circuit Breaker to Gemini + Extractive Fallback
* **Status:** Accepted
* **Context:** Relying on a single LLM API exposes the gateway to rate limits (`429`) and regional outages. Furthermore, buffering the full response for post-LLM output PII scrubbing trades off raw pass-through TTFT.
* **Decision:** Route primary inference to Groq (`llama-3.1-8b-instant`), trip a 60s circuit breaker (persisted in Redis with an in-process memory fallback if Redis is down) to Google Gemini Flash on failure, and serve verified retrieved excerpts (`graceful_degradation_extractive`) if both providers fail.
* **Consequences:** Zero unhandled `500` errors on LLM provider outages. Trade-off: Output PII scrubbing requires buffering full responses before SSE release, increasing TTFT to full-inference latency (`~1.2–2.7s`).

---

## ADR-005: Dedicated `veilguard_app` (`NOBYPASSRLS`) Role + Asymmetric Failure Modes
* **Status:** Accepted
* **Context:** Neon's default owner role (`neondb_owner`) carries `BYPASSRLS`, silently bypassing `FORCE ROW LEVEL SECURITY`. Additionally, Redis outages affect rate limiting, caching, and auth differently.
* **Decision:** Provision a non-owner `veilguard_app` (`NOBYPASSRLS`) role activated via `SET LOCAL ROLE` inside retrieval queries, and revoke DML/TRUNCATE permissions on `audit_logs`. Configure Rate Limiter/Cache to **fail-OPEN** (availability), while Auth/Budget **fail-CLOSED** to PostgreSQL (security/cost safety).
* **Consequences:** Proven via live Neon bypass tests (`0` rows returned for `INTERN` even on unfiltered `SELECT *`).