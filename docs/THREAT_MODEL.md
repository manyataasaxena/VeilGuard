# VeilGuard — STRIDE Threat Model

## 1. Protected Assets
* **Restricted Organizational Documents:** Confidential RBI/SEBI compliance PDFs, vendor contracts, and vector embeddings (`document_chunks`).
* **Customer & Employee PII:** PAN cards, Aadhaar numbers, Luhn-valid payment cards, emails, phone numbers, and unstructured names/addresses.
* **System Secrets & LLM Budgets:** Provider API keys (`GROQ_API_KEY`, `GEMINI_API_KEY`), `JWT_SECRET`, and monthly organizational token quotas.
* **Compliance Audit Trail:** Historical `audit_logs` records used for forensic investigation and FinOps accounting.

## 2. Trust Boundaries
1. **Browser Client <-> FastAPI Gateway:** Untrusted public network; authenticated via 15m stateless HS256 JWT + 7d refresh tokens.
2. **FastAPI Gateway <-> External LLMs (Groq / Gemini):** Untrusted third-party egress; all prompts sanitized and raw PII redacted pre-egress.
3. **FastAPI Gateway <-> Neon PostgreSQL (`veilguard_app`):** Enforces transaction-scoped `NOBYPASSRLS` identity boundaries.

---

## 3. STRIDE Analysis & Mitigations

| Category | Threat Scenario | Implemented Mitigation | Residual Risk & Future Control |
| :--- | :--- | :--- | :--- |
| **Spoofing (S)** | Stolen or replayed JWT after logout or role downgrade | 15m short-lived access tokens (`jti` tracked in Redis denylist on `/auth/logout`), 7d refresh rotation, and `token_version` invalidation (`PATCH /auth/users/{id}/role`) | Compromise of `JWT_SECRET` allows token forgery until secret rotation; Redis outage skips `jti` logout denylist (mitigated by 15m expiry) |
| **Tampering (T)** | Malicious modification or deletion of historical `audit_logs` | `BEFORE UPDATE OR DELETE` + `BEFORE TRUNCATE` PostgreSQL triggers; `REVOKE UPDATE, DELETE, TRUNCATE` on `veilguard_app`; SHA-256 hash-chaining (`prev_record_hash -> record_hash`) | A DB superuser running `DISABLE TRIGGER` could rewrite history; requires periodic export to external WORM storage (S3 Object Lock / QLDB) |
| **Repudiation (R)** | User denies submitting an injection attack or accessing a record | All requests (`403` blocks, `402` budget stops, cache hits, LLM inferences) append masked queries, role, latency, and chained hashes to `audit_logs` | Clock skew across distributed workers; mitigate via centralized DB `DEFAULT now()` timestamps |
| **Information Disclosure (I)** | 1) Intern retrieves Admin docs via missing `WHERE` filter or shared cache<br>2) PII leaked in prompt or PDF output<br>3) Indirect injection in PDF | 1) Postgres `FORCE ROW LEVEL SECURITY` under `veilguard_app` (`NOBYPASSRLS`) + `(org_id, version, role)` cache partitioning<br>2) Bidirectional PII filter (Luhn, Verhoeff, Regex, contextual NER)<br>3) Ingestion scanning + `<verified_context>` XML sandboxing | Contextual Regex NER misses unformatted names without title cues (requires isolated Presidio/spaCy NER container); behavioral jailbreaks not involving data exfiltration are out of RBAC scope |
| **Denial of Service (D)** | Bot floods `/chat/ask` to exhaust LLM API quota or OOM the server | Atomic Redis Lua Token-Bucket Rate Limiter (`HTTP 429`), Org Token-Budget Kill-Switch (`HTTP 402`, preserving `$0` cache hits), and 10MB PDF upload limit (`HTTP 413`) | Rate limiter intentionally fails-OPEN on Redis outage to preserve enterprise availability; relies on upstream cloud WAF for raw volumetric DDoS |
| **Elevation of Privilege (E)** | Standard user (`INTERN` / `FINANCE`) invokes Admin endpoints or keeps stale Admin access after demotion | Strict role checks on `/docs/upload`, `/docs/{id}`, `/admin/audit-logs`, `/admin/budget`, `/auth/users/{id}/role`; `token_version` invalidation + Redis cache purge | Auth state cache has a 30s TTL if Redis purge fails; direct revocation via `PATCH /role` clears Redis immediately |