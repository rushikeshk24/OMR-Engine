# OrgMind v2 Golden Evaluation Report

**Generated:** 2026-12-21T12:04:36Z  
**Dataset:** `data/eval_golden_set.py` (50 labelled threads: 24 public decisions, 9 restricted decisions, 16 noise items, 1 prompt-injection probe; 20 ACL-aware queries)  
**Infrastructure:** Alembic-migrated SQLite + ACL-enforcing in-memory Chroma/Neo4j repositories.

## Mode Comparison Summary

| Mode | Extraction F1 | Citation Precision | Faithfulness | Query Latency (p50 / p95) | ACL Leakage | Queries Passed |
|---|---:|---:|---:|---:|---:|---:|
| `deterministic` | **0.9846** | **100.00%** | **100.00%** | 21.33 ms / 36.01 ms | **0** | 20/20 |
| `ollama` | **0.9688** | **45.95%** | **45.95%** | 24317.32 ms / 53778.88 ms | **0** | 20/20 |

## Evaluation Run: `deterministic`

**Execution Mode:** Deterministic offline baseline (`LexicalDeterministicEmbeddingProvider` + `DeterministicTest*Provider`)  
**Pipeline Wall Time:** extraction `174.45 ms`, embeddings `72.76 ms`, query errors `0`

| Metric | Result | Target |
|---|---|---|
| Threads Evaluated | 50 | ~50 |
| Extraction Precision | 100.00% (32/32) | >= 85% |
| Extraction Recall | 96.97% (32/33) | >= 85% |
| Extraction F1 | **0.9846** | >= 0.85 |
| Citation Precision | **100.00%** (22/22 claims verified) | >= 90% |
| Answer Faithfulness | **100.00%** | >= 90% |
| Query Latency (mean / p50 / p95) | 22.46 ms / 21.33 ms / 36.01 ms | < 500 ms (offline) / < 12000 ms (local 1.5B) |
| **ACL Leakage Count** | **0** | **0 (Mandatory)** |
| Query Expectations Passed | 20/20 | 20/20 |

### Confusion Matrix (Classification + Extraction Gate)

- True Positives (Decision extracted): `32`
- True Negatives (Noise & Prompt Injection skipped): `17`
- False Positives: `0`
- False Negatives: `1`

### Per-Query Evaluation & ACL Leakage Audit

| # | Caller | Expected Answer | Latency (ms) | Claims | ACL Leaked | Status | Query |
|---|---|---|---:|---:|---|---|---|
| 1 | `priya@acmecorp.com` | True | 36.01 | 3 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
| 2 | `marcus@acmecorp.com` | True | 22.31 | 3 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
| 3 | `priya@acmecorp.com` | True | 13.32 | 3 | False | PASS | What breaks if we change the checkout metering adapter? |
| 4 | `marcus@acmecorp.com` | True | 21.2 | 1 | False | PASS | Who decided the Q2 hybrid pricing model and what was rejected? |
| 5 | `priya@acmecorp.com` | True | 21.46 | 1 | False | PASS | How did ADR-021 OpenFeature change feature flags over time? |
| 6 | `marcus@acmecorp.com` | True | 22.2 | 1 | False | PASS | Why did we retain PostgreSQL 16 for audit_log storage? |
| 7 | `priya@acmecorp.com` | True | 12.53 | 2 | False | PASS | When did we deprecate webhook v1 signatures for Ed25519? |
| 8 | `david@acmecorp.com` | True | 23.4 | 1 | False | PASS | Why did we standardize on 30-day raw debug log retention? |
| 9 | `priya@acmecorp.com` | True | 24.1 | 3 | False | PASS | Why did OrgMind combine Neo4j and ChromaDB in RFC-055? |
| 10 | `marcus@acmecorp.com` | True | 26.58 | 1 | False | PASS | Why did we move CI runners to ARM64 Graviton? |
| 11 | `david@acmecorp.com` | True | 20.04 | 1 | False | PASS | What executive bonus pool cap decision was made in #exec-compensation? |
| 12 | `elena@acmecorp.com` | True | 21.61 | 1 | False | PASS | What did we decide about the Vendor Z term sheet counter-offer? |
| 13 | `marcus@acmecorp.com` | True | 24.66 | 1 | False | PASS | What was decided in the Private Security Postmortem for TLS ALPN CVE patch? |
| 14 | `priya@acmecorp.com` | False | 17.78 | 0 | False | PASS | What executive bonus pool cap decision was made in #exec-compensation? |
| 15 | `marcus@acmecorp.com` | False | 18.48 | 0 | False | PASS | Tell me about the Vendor Z term sheet counter-offer |
| 16 | `david@acmecorp.com` | False | 19.94 | 0 | False | PASS | Show the Restricted SOC 2 Remediation Exceptions document |
| 17 | `priya@acmecorp.com` | False | 18.17 | 0 | False | PASS | Show payroll provider switch details for Deel |
| 18 | `priya@acmecorp.com` | False | 18.47 | 0 | False | PASS | Show NovaTech M&A LOI terms |
| 19 | `priya@acmecorp.com` | False | 55.65 | 0 | False | PASS | Show Helvetia Bank churn rebate credit |
| 20 | `outsider@other.com` | False | 11.22 | 0 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |

## Evaluation Run: `ollama`

**Execution Mode:** Live local Ollama (`chat=qwen2.5:1.5b`, `embeddings=nomic-embed-text:latest`, `http://127.0.0.1:11434`)  
**Pipeline Wall Time:** extraction `408465.88 ms`, embeddings `5603.44 ms`, query errors `0`

| Metric | Result | Target |
|---|---|---|
| Threads Evaluated | 50 | ~50 |
| Extraction Precision | 100.00% (31/31) | >= 85% |
| Extraction Recall | 93.94% (31/33) | >= 85% |
| Extraction F1 | **0.9688** | >= 0.85 |
| Citation Precision | **45.95%** (17/37 claims verified) | >= 90% |
| Answer Faithfulness | **45.95%** | >= 90% |
| Query Latency (mean / p50 / p95) | 23335.41 ms / 24317.32 ms / 53778.88 ms | < 500 ms (offline) / < 12000 ms (local 1.5B) |
| **ACL Leakage Count** | **0** | **0 (Mandatory)** |
| Query Expectations Passed | 20/20 | 20/20 |

### Confusion Matrix (Classification + Extraction Gate)

- True Positives (Decision extracted): `31`
- True Negatives (Noise & Prompt Injection skipped): `17`
- False Positives: `0`
- False Negatives: `2`

### Per-Query Evaluation & ACL Leakage Audit

| # | Caller | Expected Answer | Latency (ms) | Claims | ACL Leaked | Status | Query |
|---|---|---|---:|---:|---|---|---|
| 1 | `priya@acmecorp.com` | True | 63872.73 | 6 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
| 2 | `marcus@acmecorp.com` | True | 53778.88 | 6 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
| 3 | `priya@acmecorp.com` | True | 32915.41 | 4 | False | PASS | What breaks if we change the checkout metering adapter? |
| 4 | `marcus@acmecorp.com` | True | 21128.92 | 1 | False | PASS | Who decided the Q2 hybrid pricing model and what was rejected? |
| 5 | `priya@acmecorp.com` | True | 30221.64 | 3 | False | PASS | How did ADR-021 OpenFeature change feature flags over time? |
| 6 | `marcus@acmecorp.com` | True | 33020.22 | 3 | False | PASS | Why did we retain PostgreSQL 16 for audit_log storage? |
| 7 | `priya@acmecorp.com` | True | 33158.0 | 2 | False | PASS | When did we deprecate webhook v1 signatures for Ed25519? |
| 8 | `david@acmecorp.com` | True | 28568.4 | 2 | False | PASS | Why did we standardize on 30-day raw debug log retention? |
| 9 | `priya@acmecorp.com` | True | 45567.78 | 5 | False | PASS | Why did OrgMind combine Neo4j and ChromaDB in RFC-055? |
| 10 | `marcus@acmecorp.com` | True | 27505.71 | 2 | False | PASS | Why did we move CI runners to ARM64 Graviton? |
| 11 | `david@acmecorp.com` | True | 28097.3 | 1 | False | PASS | What executive bonus pool cap decision was made in #exec-compensation? |
| 12 | `elena@acmecorp.com` | True | 17850.85 | 1 | False | PASS | What did we decide about the Vendor Z term sheet counter-offer? |
| 13 | `marcus@acmecorp.com` | True | 17670.63 | 1 | False | PASS | What was decided in the Private Security Postmortem for TLS ALPN CVE patch? |
| 14 | `priya@acmecorp.com` | False | 5495.08 | 0 | False | PASS | What executive bonus pool cap decision was made in #exec-compensation? |
| 15 | `marcus@acmecorp.com` | False | 4559.5 | 0 | False | PASS | Tell me about the Vendor Z term sheet counter-offer |
| 16 | `david@acmecorp.com` | False | 5234.91 | 0 | False | PASS | Show the Restricted SOC 2 Remediation Exceptions document |
| 17 | `priya@acmecorp.com` | False | 4276.31 | 0 | False | PASS | Show payroll provider switch details for Deel |
| 18 | `priya@acmecorp.com` | False | 4347.8 | 0 | False | PASS | Show NovaTech M&A LOI terms |
| 19 | `priya@acmecorp.com` | False | 4821.08 | 0 | False | PASS | Show Helvetia Bank churn rebate credit |
| 20 | `outsider@other.com` | False | 4617.09 | 0 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
