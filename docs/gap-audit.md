# OrgMind v2 Gap Audit & Baseline (`docs/gap-audit.md`)

**Audit Date:** 2026-12-21  
**Authoritative Spec:** [orgmind_spec_updated.md](file:///c:/Users/EXPERT/Desktop/OMR%20engine/docs/orgmind_spec_updated.md) (`spec.md` v2, including §18)  
**Mode:** Stage 1 (Phase 7 Audit & Baseline; plus minimal Ruff `I001` import-sort fix in [acl.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/security/acl.py))

> **Historical Baseline Note:** This audit captures the **Stage 1 pre-Phase 14 baseline** (`102` backend tests, Alembic `0001`–`0011`). All §18 AI provider/registry/UI items, real local Ollama evaluation (`docs/eval-report.md`), live-connector runbook (`docs/connector-setup-runbook.md`), Phase 14 security re-review (`docs/security-review.md`), and real-backend E2E verification (`110` backend tests, `0012`) were subsequently completed in Stages 2–5 — see [orgmind_progress_updated.md](file:///c:/Users/EXPERT/Desktop/OMR%20engine/docs/orgmind_progress_updated.md) and [code-map.md](file:///c:/Users/EXPERT/Desktop/OMR%20engine/docs/code-map.md).

> **Note on `docs/` filenames:** Repository `docs/` stores the authoritative specs under `orgmind_spec_updated.md`, `orgmind_design_updated.md`, and `orgmind_progress_updated.md` (alongside prior `gap-report.md` and `security-review.md`).

---

## 1. Baseline Test & Lint Verification

| Suite | Command | Result | Scope / Execution Mode |
|---|---|---|---|
| **Backend Lint (`ruff`)** | `ruff check app tests scripts ..\agents ..\connectors ..\data` | **Passed** (`All checks passed!`, 0 errors) | Fixed 1 pre-existing `I001` blank-line import-order issue in [acl.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/security/acl.py#L28-L31) |
| **Backend Tests (`pytest`)** | `pytest -q` (from `backend/`) | **Passed** (`102 passed`, 0 failed) | Unit + SQLite/Alembic integration + 6×5 ACL matrix + offboarding + security + eval + demo seed |
| **Frontend Typecheck (`tsc`)** | `npx tsc --noEmit` | **Passed** (0 errors) | `frontend/src` |
| **Frontend Build (`vite`)** | `npm run build` (`tsc -b && vite build`) | **Passed** | Built production bundle in `frontend/dist` (`2272 modules transformed`) |
| **Frontend Unit (`vitest`)** | `npx vitest run` | **Passed** (`3` files, `12 passed`, 0 failed) | `apiClientAndAuth.test.ts`, `sseAndScreens.test.tsx`, `v2RbacAndPages.test.tsx` |
| **Frontend E2E (`playwright`)** | `npx playwright test` (Chromium, outside sandbox) | **Passed** (`3 passed`) | Mocked FastAPI route intercepts against local Vite preview (`127.0.0.1:4173`) |

---

## 2. Section-by-Section Audit vs `spec.md` v2 (`orgmind_spec_updated.md`)

| Spec Section | Topic | Status | Code Evidence & Exact Findings / Gaps |
|---|---|---|---|
| **§3–§4** | Core Principle & Two Roles (`ADMIN` / `EMPLOYEE`), no Admin super-reader | **PARTIAL** | `Membership` (`ADMIN` / `EMPLOYEE`) + legacy `roles` compatibility implemented in [rbac.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/rbac.py) and [acl.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/security/acl.py) (`ADMIN` has zero ACL bypass). **Gaps:** (1) §4 allows `EMPLOYEE` to *"Mark answer/decision incorrect"*, `Feedback` table exists in [governance.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/models/governance.py#L53-L67), but there is no `/feedback` endpoint — `DecisionDetailPage` and `SourceInspectorPage` call `PATCH /decisions/{id}` (`require_admin` -> `403` for Employees). (2) `GET /review-queue`, `GET /agents/status`, `GET /pipeline/runs` still use `get_current_user` rather than `require_admin` (frontend hides these routes via `ProtectedRoute`, backend GETs do not enforce `require_admin`). |
| **§5** | End-to-End Organization Flow (Signup → Connectors → Invite → Accept/SSO → Background Ingestion → Cited Q&A → Offboarding) | **PARTIAL** | `POST /auth/signup-org`, `PUT /sources/{id}/scope`, `POST /members/invite` (single/CSV), `POST /invitations/{token}/accept`, Celery pipeline, ACL-filtered `/ask` & `/ask/stream`, and immediate offboarding (`token_version++` + `status="deactivated"`) are implemented in [auth.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/auth.py), [members.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/members.py), [org_service.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/org_service.py), [sources.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/sources.py). **Gap:** Real Google/Slack OAuth SSO login callback for employees (`LoginPage`) and live external Slack/Google OAuth credentials are awaiting live credentials; Slack/Google login buttons are UI placeholders without live IdP token exchange. |
| **§6.1–§6.4** | Access Control (`acl_scope` capture, in-retrieval filtering, strict decision visibility, dedupe union) | **DONE** | Structured `acl_scope` (`{visibility, person_ids, group_ids}`) captured on Slack public/private channels, Gmail sender/To/Cc, Drive permissions, Meet attendees ([collector.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/collector.py), [slack_connector.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/connectors/slack_connector.py), [google_workspace.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/connectors/google_workspace.py)); dedupe unions ACLs; central enforcement in [backend/app/security/acl.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/security/acl.py) & [agents/acl.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/acl.py) applies pre-LLM filters in ChromaDB, Neo4j Cypher, SQL, and `/impact`, with `{"restricted": true, "label": "Restricted source"}` redaction and `"No accessible information found."` empty response. Verified by 6×5 matrix & static AST check in [test_acl_retrieval_matrix.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/tests/test_acl_retrieval_matrix.py). |
| **§7** | Identity Resolution (`person_identities`) | **DONE** | `PersonIdentity` table, lowercase email correlation across Slack/Google/Meet, unmatched `status="external"`, `GET /identities`, and `POST /identities/link` in [identities.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/identities.py) and [identity_service.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/identity_service.py). |
| **§8** | Tech Stack | **PARTIAL** | Spec §8 still states `LLM: Claude` verbatim while §18 specifies provider-neutral Ollama default + optional hosted adapters. Backend uses Python 3.11, FastAPI, Celery+Redis, Neo4j 5, ChromaDB 1.5.x, PostgreSQL+Alembic, LangGraph, React+TS+Tailwind+Zustand+React Query+SSE. |
| **§9–§10** | Pipeline Architecture & Multi-Agent Responsibilities | **DONE** | All 10 agents implemented cleanly under [agents/](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents) and wired via LangGraph `StateGraph` + `PostgresCheckpointSaver` in [orchestrator/](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/orchestrator). |
| **§11.1–§11.4** | Data Model (PostgreSQL, Neo4j, ChromaDB, Decision JSON) | **DONE** | All 19 Postgres tables exist across migrations `0001`–`0011` (note: connector table is named `connections` rather than `source_connections`; invitations sit in `invitations` rather than `memberships.status='invited'`). All 10 Neo4j labels + ACL metadata + Chroma metadata keys + Decision JSON schema implemented. |
| **§13** | Non-Functional Requirements | **PARTIAL** | Zero cross-workspace & zero ACL leakage verified (`102 passed`, eval `ACL Leakage Count = 0` on deterministic fakes in [eval-report.md](file:///c:/Users/EXPERT/Desktop/OMR%20engine/docs/eval-report.md)). **Gaps:** Real Ollama (`qwen2.5:1.5b`) and hosted model F1 (>=0.80), citation precision (>=90%), first-token (<3s), full-answer (<12s), and 50 msg/s worker throughput have **not** been measured yet. |
| **§14** | REST & SSE API List | **DONE** *(minor RBAC note)* | All core and v2 routes exist ([code-map.md](file:///c:/Users/EXPERT/Desktop/OMR%20engine/docs/code-map.md)). Missing only §18 `/ai/*` routes (below) and employee-accessible `/feedback`. |
| **§15–§16** | Security, Privacy & Evaluation | **DONE** *(pending Stage 6 re-review)* | Fernet token encryption, hashed single-use expiring invites, HMAC Slack webhooks, SSRF guard (`validate_external_url`), sliding-window rate limits, `<untrusted_source_data>` prompt fencing, ACL matrix tests, and 50-thread golden set (`docs/security-review.md`, `docs/eval-report.md`). Pending: Stage 4 real-model eval & Stage 6 dependency audit / E2E vs real backend. |
| **§18** | AI Provider and Model Configuration (Registry, Ollama defaults, Adapters, Settings UI, Collection Versioning) | **PARTIAL** | **Done:** Ollama HTTP chat/stream/JSON helpers (`agents/ollama.py`), Ollama adapters for 4 LLM agents + `OllamaEmbeddingProvider` (768d) + `OpenAIEmbeddingProvider` / `VoyageEmbeddingProvider` + `resolve_chroma_collection_name()` in [chroma_client.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/db/chroma_client.py). **Missing:** Unified `backend/app/ai/` provider registry & error hierarchy, OpenAI Chat & Google Gemini adapters, Ollama as `.env.example`/`config.py` default (currently still defaults to `anthropic`/`openai`), per-workspace encrypted AI settings & secrets Alembic table, batch re-index switching flow, `/ai/providers`, `/ai/models`, `/ai/settings`, `/ai/providers/{p}/test`, `/ai/usage` APIs, Admin `Settings -> AI Models` UI, and optional Employee model selector. |

---

## 3. Functional Requirements Checklist (`FR1`–`FR17`)

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| **FR1** | Admin creates org (`POST /auth/signup-org`), becomes `ADMIN` | **DONE** | [auth.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/auth.py#L89), [org_service.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/org_service.py) |
| **FR2** | Admin connects Slack/Gmail/Drive/Meet at org level & selects scope | **DONE** *(awaiting live creds)* | [sources.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/sources.py), [google_workspace.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/connectors/google_workspace.py) |
| **FR3** | Admin invites employees (single/CSV); accept link; SSO | **PARTIAL** | Invites/CSV/accept work ([members.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/members.py)); live OAuth SSO login exchange absent |
| **FR4** | Identity resolution by company email across tools | **DONE** | [identity_service.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/identity_service.py), [identities.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/identities.py) |
| **FR5** | Capture `access_scope` per item; union on dedupe | **DONE** | [collector.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/collector.py), [acl.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/acl.py) |
| **FR6** | Incremental sync + backfill (Slack Events, Gmail/Drive) | **DONE** *(fakes verified)* | [slack_connector.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/connectors/slack_connector.py), [sources.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/sources.py) |
| **FR7** | Extract decisions with rationale, alternatives, owners, dates | **DONE** | [decision_extractor.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/extractor/decision_extractor.py) |
| **FR8** | Link evidence; detect supersession and conflicts | **DONE** | [reasoning_linker.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/linker/reasoning_linker.py), [graph_builder.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/graph_builder/graph_builder.py) |
| **FR9** | Cited Q&A with streaming, reasoning chain, confidence | **DONE** | [ask_service.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/ask_service.py), [AskPage.tsx](file:///c:/Users/EXPERT/Desktop/OMR%20engine/frontend/src/pages/AskPage.tsx) |
| **FR10** | Every claim traces to source span; unsupported removed | **DONE** | [citation_verifier.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/citation_verifier/citation_verifier.py) |
| **FR11** | ACL-enforced retrieval inside all stores & endpoints | **DONE** | [acl.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/security/acl.py), [test_acl_retrieval_matrix.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/tests/test_acl_retrieval_matrix.py) |
| **FR12** | Strict decision visibility & `"Restricted source"` | **DONE** | [decisions.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/decisions.py), [RestrictedChip.tsx](file:///c:/Users/EXPERT/Desktop/OMR%20engine/frontend/src/components/shared/RestrictedChip.tsx) |
| **FR13** | Impact analysis with ACL-filtered risk scoring | **DONE** | [impact_analyzer.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/impact_analysis/impact_analyzer.py), [impact_service.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/impact_service.py) |
| **FR14** | Review queue (`ADMIN`) | **PARTIAL** | `PATCH /decisions/{id}` is `require_admin`, `GET /review-queue` allows any workspace user at API level |
| **FR15** | Deactivate/remove employee with immediate revocation | **DONE** | [org_service.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/services/org_service.py), [test_offboarding_and_retention.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/tests/test_offboarding_and_retention.py) |
| **FR16** | PII redaction, retention, audit log, delete on disconnect | **DONE** | [text_cleaner.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/cleaner/text_cleaner.py), [workspaces.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/workspaces.py), [sources.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/routers/sources.py) |
| **FR17** | Meeting transcript upload (`.txt`/`.vtt`) + Meet via Drive | **DONE** *(Meet via DWD fakes only)* | [transcript_parser.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/connectors/transcript_parser.py), [google_workspace.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/connectors/google_workspace.py) |

---

## 4. Real vs Mocked Verification Matrix

| Feature Area | Verification Level Today | Evidence |
|---|---|---|
| **Auth, Org Signup, Invites, RBAC, Offboarding, Rate Limits** | **Fully working** | Verified against SQLite/Postgres Alembic `0001`–`0011` (`test_auth_and_rbac.py`, `test_org_roles_invites.py`, `test_offboarding_and_retention.py`, `test_security_hardening.py`) |
| **Collector, Cleaner/PII, Classifier, Reasoning Linker, Impact Scoring, Centralized ACL Matrix** | **Fully working** | Pure Python + DB/Neo4j/Chroma logic (`102` backend tests + AST check + `6×5` ACL matrix) |
| **Slack / Gmail / Drive / Meet Connectors & OAuth Webhooks** | **Works only with fake or synthetic data** | Verified with deterministic fake Slack/Google clients (`test_org_connectors.py`, `seed_demo.py`); no live Slack bot/OAuth or Google Workspace DWD credentials in `.env` |
| **Employee Google / Slack SSO Login (`LoginPage`)** | **Not implemented** *(UI placeholders only)* | No live OAuth SSO login endpoint for workspace employees; email+password `/auth/login` works |
| **Anthropic Claude LLM Calls (`Extractor`, `Router`, `Synthesis`, `Verifier`)** | **Works only with fake or synthetic data** | Adapters & HTTP mocking verified (`test_extractor_agent.py`, `test_query_router.py`, `test_graphrag_ask.py`, `test_citation_verifier.py`); `ANTHROPIC_API_KEY` empty |
| **Ollama LLM & Embedding Adapters (`qwen2.5:1.5b`, `nomic-embed-text:latest`)** | **Works with HTTP mocks; live eval pending** | Verified with mocked `httpx` responses (`test_ollama_providers.py`, `test_ollama_embeddings.py`); live benchmark pending Stage 4 (`run_eval.py` ran deterministic fakes only) |
| **OpenAI & Google Gemini Chat Adapters + §18 `/ai/*` Registry & UI** | **Not implemented** | Scheduled for Stage 2 & Stage 3 (Phase 14) |
| **Employee "Mark Decision Incorrect" UI (`Feedback`)** | **Partial / Blocked for Employees** | `Feedback` table has no router; UI calls `PATCH /decisions/{id}` (`require_admin`) |
| **Frontend UI Routes, SSE Streaming, Role Navigation** | **Works with Vitest + mocked Playwright E2E** | `12` Vitest tests + `3` Playwright specs using intercepted API responses; real-backend E2E pending Stage 6 |

---

## 5. Current LLM & Embedding Providers, Env Vars, and Keyless Startup

### Env Vars Currently Read (`backend/app/core/config.py`, `.env.example`)
- **Ollama (local):** `OLLAMA_BASE_URL` (default `http://host.docker.internal:11434`), `OLLAMA_MODEL` (`qwen2.5:1.5b`), `OLLAMA_EMBEDDING_MODEL` (`nomic-embed-text:latest`), `OLLAMA_EMBEDDING_DIMENSIONS` (`768`), `OLLAMA_TIMEOUT_SECONDS` (`60.0`)
- **Anthropic Claude (hosted):** `ANTHROPIC_API_KEY`, `EXTRACTOR_PROVIDER` (**currently defaults to `anthropic`**), `EXTRACTOR_MODEL` (`claude-sonnet-4-20250514`), `QUERY_ROUTER_PROVIDER` (`anthropic`), `QUERY_ROUTER_MODEL`, `ANSWER_PROVIDER` (`anthropic`), `ANSWER_MODEL`, `CITATION_VERIFIER_PROVIDER` (`anthropic`), `CITATION_VERIFIER_MODEL`
- **Embeddings (hosted/local):** `EMBEDDING_PROVIDER` (**currently defaults to `openai`**), `EMBEDDING_MODEL` (`text-embedding-3-small`), `EMBEDDING_DIMENSIONS` (`1536`), `OPENAI_API_KEY`, `VOYAGE_API_KEY`, `CHROMA_COLLECTION` (`org_chunks`), `CHROMA_COLLECTION_VERSION` (`v1`)

### Does the App Start Without API Keys?
- **Verified (`APP_START_OK`):** Running `create_app()` with `ANTHROPIC_API_KEY=''`, `OPENAI_API_KEY=''`, and `VOYAGE_API_KEY=''` (with repo root on `PYTHONPATH`) **succeeds cleanly** because FastAPI lifespan initializes DB/Neo4j/Chroma clients inside non-fatal handlers and never instantiates LLM/embedding providers at boot.
- **Note:** Calling AI endpoints (`/ask`, `/extraction/run`, `/embedding/run`, `/query/route`) while defaults remain `anthropic`/`openai` and keys are blank fails explicitly with HTTP `503` (`*CredentialsError` / `EmbeddingCredentialsError`) — never silently falling back. Stage 2 will switch defaults cleanly to Ollama.
