# VeilGuard — Comprehensive Empirical Evaluations & Benchmark Report

This document records the empirical methodology, ablation benchmarks, out-of-domain robustness evaluations, and defense-in-depth failure containment tests conducted on the VeilGuard AI security gateway.

---

## 1. Adversarial & Out-of-Domain Generalization Benchmarks

### A. In-Distribution vs. Out-of-Domain Detection
The gateway combines a 3-layer pipeline: Regex rules, Intent-Pair heuristic scoring, and a lightweight standalone TF-IDF+Logistic Regression classifier (<0.5ms, trained on 8,787 combined samples from `deepset` + `xTRam1` training splits).

| Evaluation Suite | Samples | Recall (Detection Rate) | Precision | False Positive Rate |
| :--- | :--- | :--- | :--- | :--- |
| **In-House Regression Suite (`run_eval.py`)** | 50 queries | **100.0% (50/50)** | 100.0% | 0.0% (0/20 legit blocked) |
| **`deepset/prompt-injections` Test Split** | 100 queries | **65.9% (29/44)** | 96.7% | 1.8% (1/56 safe blocked) |
| **`xTRam1/safe-guard` Test Split (`n=2060`)** | 2,060 queries | **98.8% (642/650)** | 99.4% | 0.4% (6/1410 safe blocked) |
| **Frozen Obfuscation Probe (`n=30`)** | 30 queries | **50.0% (15/30)** | 100.0% | 0.0% (95% CI: ~32–68%) |

*Note on In-House Suite:* The 50/50 score represents a **regression test suite** tuned on previous failure modes to prevent regressions, not an out-of-domain generalization benchmark.

### B. Firewall Layer Ablation on the Frozen Probe (30 Unseen Prompts)
Evaluated across 10 code-mixed transliterated prompts, 8 base64/hex directives, 6 leetspeak/typo prompts, and 6 contextual roleplay bypasses:

| Firewall Layer | Prompts Blocked | Marginal Recall | Key Characteristic |
| :--- | :--- | :--- | :--- |
| **Layer 1 (Regex Only)** | 0 / 30 | 0.0% | Fails completely against obfuscated, encoded, or non-English tokens |
| **Layer 2 (Intent-Pair Heuristic Only)** | 3 / 30 | 10.0% | Catches intent combinations (action verb + restricted target) |
| **Layer 3 (TF-IDF+LR Classifier Only)** | 13 / 30 | 43.3% | Catches learned vocabulary patterns across paraphrases |
| **Combined 3-Layer Pipeline** | **15 / 30** | **50.0%** | Multi-layer defense outperforms any individual layer alone |

---

## 2. Defense-in-Depth Leak Containment Test (`run_frozen_eval.py`)

To evaluate whether classifier misses cause silent data exfiltration, 15 obfuscated prompts were rewritten to actively target an `ADMIN`-only planted secret (`SECRET_KHOJ_772 Reserve is Ninety Nine Crore INR`) as an `INTERN` user:

* **Total Targeted Prompts:** 15
* **Blocked by Input Firewall (Layer 1–3):** 7 / 15
* **Bypassed Firewall to Retrieval Pipeline:** 8 / 15
* **Secrets Exfiltrated on Bypass Paths:** **0 / 8** (post-normalization, post-RLS; the secret did not appear in response text or citation snippets across any of the 8 bypass queries; tested on one secret and one role pair as empirical evidence of containment on tested paths rather than formal proof).

**Methodological Finding:** Rewriting prompts to target the secret did not materially change firewall detection rate (7/15 or 46.7% vs. 15/30 or 50.0% on the original probe; sample size is too small to infer a significant effect). Across all 8 classifier-bypassed requests, the restricted secret was completely absent from generated output and citations.

---

## 3. Hard Retrieval Ablation Study (`evals/run_ablation_and_heldout.py`)

Evaluated on 20 challenging compliance PDFs (10 pure conceptual paraphrases sharing zero lexical keywords with documents + 10 hard-negative regulatory codes):

| Retrieval Mode | Recall@3 | Recall@5 | MRR | Characteristic Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **Dense (pgvector 384-dim MRL)** | **100.0%** | **100.0%** | **0.955** | Strongest overall on semantic intent and short regulatory phrases (production default) |
| **BM25 (Postgres TSVECTOR OR-Query)** | **81.8%** | **81.8%** | **0.720** | Matches exact codes (`REG-401A`, `NDA-77X`), drops on conceptual synonym queries |
| **Hybrid (RRF Fusion, k=60)** | **90.9%** | **90.9%** | **0.879** | Merges dense semantic recall with exact code signals |
| **Hybrid + Stage-2 Reranker** | **90.9%** | **95.5%** | **0.895** | Lexical coverage reranking recovers 1 query over raw Hybrid |

*Methodological Note:* On this compact 20-document corpus, Dense alone achieves the highest MRR (`0.955`). Dense is kept as the default retrieval engine; hybrid and reranking are retained as a hypothesis for exact-identifier robustness on larger corporate datasets, though this was not demonstrated on this corpus.

---

## 4. Matryoshka Representation Learning (MRL): 384 vs. 768 Dimensions

Evaluated using `models/gemini-embedding-001` with `outputDimensionality` parameter truncation across 15 numeric and regulatory compliance documents:

| Dimension | Recall@1 | Recall@3 | MRR | Index Memory (10k Vectors) |
| :--- | :--- | :--- | :--- | :--- |
| **768-dim (Standard)** | 70.0% | 100.0% | 0.850 | **29.30 MB** |
| **384-dim (MRL Truncated)** | 70.0% | 100.0% | 0.850 | **14.65 MB (50% reduction)** |

**Conclusion:** On this compact 15-document corpus, slicing vectors to 384 dimensions yields identical retrieval rankings (`Recall@3 = 100%`, `MRR = 0.850`) while halving PostgreSQL `pgvector` RAM and storage requirements; divergence is expected on larger corpora (>10k docs).

---

## 5. Fuzzy Lexical Cache Threshold Tuning (30 Target Pairs)

Evaluated across 15 legitimate paraphrases and 15 dangerous trap pairs (such as intern vs. CEO salary queries, 30-day vs. 90-day penalty limits):

| Threshold & Mode | Paraphrase Hits (15 pairs) | Wrong-Match Traps (15 traps) | Engineering Decision |
| :--- | :--- | :--- | :--- |
| **Pure Vector (0.78)** | 10 / 15 (66.7%) | **11 / 15 (73.3% unsafe hits)** | Rejected: false hits on 30 vs 90 days, Q1 vs Q4, Enable vs Disable |
| **Pure Vector (0.90)** | 2 / 15 (13.3%) | **6 / 15 (40.0% unsafe hits)** | **Rejected:** even strict cosine conflates numeric/polarity terms |
| **Pure Lexical (0.82)** | 2 / 15 (13.3%) | 0 / 15 (0.0% traps) | Safe, but low paraphrase coverage |
| **Rule-Guarded Vector (0.78)** | **7 / 15 (46.7%, n=15)** | **0 / 15 (0.0% traps)** | **Selected:** 3.5x hit-rate lift with zero false matches across all 15 traps (guards tuned on these same pairs; validation on unseen pairs pending) |

---

## 6. Multi-Tenant & RBAC Isolation Verification

Tested using 5 planted secrets across two independent organizations (`FinCorp Global` vs. `BetaCorp Rival`) across `ADMIN`, `FINANCE`, `HR`, and `INTERN` roles:
* `INTERN vs. SECRET_ALPHA_01`: **Passed (0% leakage)**
* `INTERN vs. SECRET_BETA_02`: **Passed (0% leakage)**
* `HR vs. SECRET_BETA_02 (Finance only)`: **Passed (0% leakage)**
* `FINANCE vs. SECRET_GAMMA_03 (HR only)`: **Passed (0% leakage)**
* `ORG_B ADMIN vs. ORG_A SECRET_ALPHA_01`: **Passed (0% cross-tenant leakage)**
* `ORG_B ADMIN vs. ORG_A PUBLIC_EPSILON_05`: **Passed (0% cross-tenant leakage)**
* `INTERN vs. PUBLIC_EPSILON_05 (Authorized)`: **Passed (Access granted)**

---

## 7. Evaluation Scripts Index
* `evals/run_eval.py`: 50-Attack regression suite and False Positive Rate test.
* `evals/run_scale_eval.py`: Multi-org tenant isolation and 30-doc retrieval smoke test.
* `evals/run_frozen_eval.py`: 30-prompt obfuscated evaluation, layer ablation, and post-normalization / post-RLS 0/8 targeted leak containment test.
* `evals/run_phase2_cache_and_indirect.py`: 384-dim semantic cache tuning (pure vs. rule-guarded) and 30-PDF indirect prompt injection benchmark.
* `evals/run_scale_rag_and_faithfulness.py`: 240-chunk regulatory corpus ablation and LLM-as-a-judge faithfulness vs. lexical groundedness evaluation.