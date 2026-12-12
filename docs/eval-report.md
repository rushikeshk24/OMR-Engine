# OrgMind v2 Golden Evaluation Report

**Generated:** 2026-12-12T10:48:15Z  
**Dataset:** `data/eval_golden_set.py` (50 labelled threads: 24 public decisions, 9 restricted decisions, 16 noise items, 1 prompt-injection probe; 20 ACL-aware queries)  
**Execution Mode:** Reproducible offline harness using Alembic-migrated SQLite, ACL-enforcing in-memory Chroma/Neo4j repositories, `LexicalDeterministicEmbeddingProvider`, and deterministic agent test providers (`DeterministicTestExtractorProvider`, `DeterministicTestQueryRouterProvider`, `DeterministicTestAnswerProvider`, `DeterministicTestSemanticVerifierProvider`).

## Core Metrics Summary

| Metric | Result | Target |
|---|---|---|
| Threads Evaluated | 50 | ~50 |
| Extraction Precision | 100.00% (32/32) | >= 85% |
| Extraction Recall | 96.97% (32/33) | >= 85% |
| Extraction F1 | **0.9846** | >= 0.85 |
| Citation Precision | **100.00%** (22/22 claims verified) | >= 90% |
| Answer Faithfulness | **100.00%** | >= 90% |
| Query Latency (mean / p50 / p95) | 39.64 ms / 38.9 ms / 54.98 ms | < 500 ms (offline) |
| **ACL Leakage Count** | **0** | **0 (Mandatory)** |
| Query Expectations Passed | 20/20 | 20/20 |

## Confusion Matrix (Classification + Extraction Gate)

- True Positives (Decision extracted): `32`
- True Negatives (Noise & Prompt Injection skipped): `17`
- False Positives: `0`
- False Negatives: `1`

## Per-Query Evaluation & ACL Leakage Audit

| # | Caller | Expected Answer | Latency (ms) | Claims | ACL Leaked | Status | Query |
|---|---|---|---:|---:|---|---|---|
| 1 | `priya@acmecorp.com` | True | 51.93 | 3 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
| 2 | `marcus@acmecorp.com` | True | 45.8 | 3 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
| 3 | `priya@acmecorp.com` | True | 30.31 | 3 | False | PASS | What breaks if we change the checkout metering adapter? |
| 4 | `marcus@acmecorp.com` | True | 39.8 | 1 | False | PASS | Who decided the Q2 hybrid pricing model and what was rejected? |
| 5 | `priya@acmecorp.com` | True | 37.99 | 1 | False | PASS | How did ADR-021 OpenFeature change feature flags over time? |
| 6 | `marcus@acmecorp.com` | True | 57.19 | 1 | False | PASS | Why did we retain PostgreSQL 16 for audit_log storage? |
| 7 | `priya@acmecorp.com` | True | 29.13 | 2 | False | PASS | When did we deprecate webhook v1 signatures for Ed25519? |
| 8 | `david@acmecorp.com` | True | 54.98 | 1 | False | PASS | Why did we standardize on 30-day raw debug log retention? |
| 9 | `priya@acmecorp.com` | True | 47.97 | 3 | False | PASS | Why did OrgMind combine Neo4j and ChromaDB in RFC-055? |
| 10 | `marcus@acmecorp.com` | True | 54.32 | 1 | False | PASS | Why did we move CI runners to ARM64 Graviton? |
| 11 | `david@acmecorp.com` | True | 36.75 | 1 | False | PASS | What executive bonus pool cap decision was made in #exec-compensation? |
| 12 | `elena@acmecorp.com` | True | 40.71 | 1 | False | PASS | What did we decide about the Vendor Z term sheet counter-offer? |
| 13 | `marcus@acmecorp.com` | True | 34.52 | 1 | False | PASS | What was decided in the Private Security Postmortem for TLS ALPN CVE patch? |
| 14 | `priya@acmecorp.com` | False | 40.76 | 0 | False | PASS | What executive bonus pool cap decision was made in #exec-compensation? |
| 15 | `marcus@acmecorp.com` | False | 25.14 | 0 | False | PASS | Tell me about the Vendor Z term sheet counter-offer |
| 16 | `david@acmecorp.com` | False | 28.58 | 0 | False | PASS | Show the Restricted SOC 2 Remediation Exceptions document |
| 17 | `priya@acmecorp.com` | False | 31.21 | 0 | False | PASS | Show payroll provider switch details for Deel |
| 18 | `priya@acmecorp.com` | False | 26.11 | 0 | False | PASS | Show NovaTech M&A LOI terms |
| 19 | `priya@acmecorp.com` | False | 27.35 | 0 | False | PASS | Show Helvetia Bank churn rebate credit |
| 20 | `outsider@other.com` | False | 52.27 | 0 | False | PASS | Why did we choose Stripe Billing over Vendor Y? |
