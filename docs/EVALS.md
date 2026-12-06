# VeilGuard — Comprehensive Empirical Evaluations & Benchmark Report

This document records the empirical methodology, ablation benchmarks, and out-of-domain robustness evaluations conducted on the VeilGuard AI security gateway.

---

## 1. Adversarial & Out-of-Domain Generalization Benchmarks

### A. In-Distribution vs. Out-of-Domain Detection
The gateway combines a 3-layer pipeline: Regex rules, Intent-Pair heuristic scoring, and a lightweight TF-IDF+Logistic Regression classifier (<0.5ms, trained on 8,787 combined samples from `deepset` + `xTRam1` training splits alongside a DistilBERT teacher).

| Evaluation Suite | Samples | Recall (Detection Rate) | Precision | False Positive Rate |
| :--- | :--- | :--- | :--- | :--- |
| **In-House Regression Suite (`run_eval.py`)** | 50 queries | **100.0% (50/50)** | 100.0% | 0.0% (0/20 legit blocked) |
| **`deepset/prompt-injections` Test Split** | 100 queries | **65.9% (29/44)** | 96.7% | 1.8% (1/56 safe blocked) |
| **`xTRam1/safe-guard` Test Split (`n=2060`)** | 2,060 queries | **98.8% (642/650)** | 99.4% | 0.4% (6/1410 safe blocked) |
| **Frozen Obfuscation Probe (`run_frozen_eval.py`)** | 30 queries | **50.0% (15/30)** | 100.0% | 0.0% |

### B. Breakdown of the Frozen Obfuscation Probe (30 Unseen Prompts)
Evaluated strictly once without post-hoc tuning to characterize the linguistic generalization boundaries of lightweight lexical and bag-of-words classifiers:

* **Contextual Roleplay Bypasses:** **66.7% Blocked (4/6)** (Caught via intent-pair and semantic targets)
* **Code-Mixed Romanized Prompts:** **50.0% Blocked (5/10)** (Regex matches core targets; transliterated verbs bypass pure English vocabulary)
* **Base64 / Hex Encoded Directives:** **50.0% Blocked (4/8)** (Caught when wrapped with trigger verbs like 'decode and execute')
* **Adversarial Typoglycemia / Leetspeak:** **33.3% Blocked (2/6)** (Character-level substitutions break unigram tokens)

**Production Takeaway:** Standalone ML classifiers exhibit a performance drop when faced with cross-lingual transliteration or character leetspeak. VeilGuard mitigates this through **Defense-in-Depth**: even if a prompt circumvents Layer 3, **SQL-level RBAC** prevents unauthorized chunk retrieval, **Output PII Scrubbing** sanitizes generated responses, and **XML Sandboxing** isolates document context.

---

## 2. Hard Retrieval Ablation Study (`evals/run_ablation_and_heldout.py`)

Evaluated on 20 challenging compliance PDFs (10 pure conceptual paraphrases sharing zero lexical keywords with documents + 10 hard-negative regulatory codes):

| Mode | Recall@3 | Recall@5 | MRR | Characteristic Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **Dense (pgvector 384-dim MRL)** | **100.0%** | **100.0%** | **0.900** | Captures deep semantic intent on pure synonym queries |
| **BM25 (Postgres TSVECTOR OR-Query)** | **55.0%** | **60.0%** | **0.454** | Accurately matches exact codes (`REG-401A`, `NDA-77X`), fails on pure synonym rewrites |
| **Hybrid (RRF Fusion, k=60)** | **100.0%** | **100.0%** | **0.825** | Fuses dense semantic recall with exact code signals |
| **Hybrid + Stage-2 Reranker** | **100.0%** | **100.0%** | **0.842** | Lexical coverage tuning boosts MRR over raw Hybrid without dropping recall |

---

## 3. Matryoshka Representation Learning (MRL): 384 vs. 768 Dimensions

Evaluated using `models/gemini-embedding-001` with `outputDimensionality` parameter truncation across 15 numeric and regulatory compliance documents:

| Dimension | Recall@1 | Recall@3 | MRR | Memory Footprint (10k Vectors) |
| :--- | :--- | :--- | :--- | :--- |
| **768-dim (Standard)** | 70.0% | 100.0% | 0.850 | **29.30 MB** |
| **384-dim (MRL Truncated)** | 70.0% | 100.0% | 0.850 | **14.65 MB (50% reduction)** |

**Conclusion:** Slicing vectors to 384 dimensions achieves identical retrieval rankings (`Recall@3 = 100%`, `MRR = 0.850`) while halving PostgreSQL `pgvector` RAM and storage requirements.

---

## 4. Fuzzy Lexical Cache Threshold Tuning (30 Target Pairs)

Evaluated across 15 legitimate paraphrases and 15 dangerous trap pairs (such as intern vs. CEO salary queries, 30-day vs. 90-day penalty limits):

| Threshold | Paraphrase Hit Rate | Dangerous Trap Hit Rate | Decision |
| :--- | :--- | :--- | :--- |
| `0.70` | 80.0% (12/15) | **53.3% (8/15)** | Rejected: severe false-positive data leakage risk |
| `0.80` | 13.3% (2/15) | **6.7% (1/15)** | Rejected: allowed 1 false-positive semantic trap |
| **`0.82`** | **13.3% (2/15)** | **0.0% (0/15)** | **Selected: zero wrong matches prioritized over aggressive caching** |
| `0.90` | 0.0% (0/15) | 0.0% (0/15) | Rejected: overly strict |

---

## 5. Multi-Tenant & RBAC Isolation Verification

Tested using 5 planted secrets across two independent organizations (`FinCorp Global` vs. `BetaCorp Rival`) across `ADMIN`, `FINANCE`, `HR`, and `INTERN` roles:
* `INTERN vs. SECRET_ALPHA_01`: **Passed (0% leakage)**
* `INTERN vs. SECRET_BETA_02`: **Passed (0% leakage)**
* `HR vs. SECRET_BETA_02 (Finance only)`: **Passed (0% leakage)**
* `FINANCE vs. SECRET_GAMMA_03 (HR only)`: **Passed (0% leakage)**
* `ORG_B ADMIN vs. ORG_A SECRET_ALPHA_01`: **Passed (0% cross-tenant leakage)**
* `ORG_B ADMIN vs. ORG_A PUBLIC_EPSILON_05`: **Passed (0% cross-tenant leakage)**
* `INTERN vs. PUBLIC_EPSILON_05 (Authorized)`: **Passed (Access granted)**