# progress.md --- OrgMind Build Tracker

Legend: `[ ]` todo · `[~]` in progress · `[x]` done

**Last updated:** 2026-12-21 **Direction change (2026-12-11):** moving
from workspace-only prototype to **organization-first** product with two
roles (ADMIN, EMPLOYEE), admin-owned org-level connectors, invites,
identity mapping and ACL-aware retrieval. Phases 7--13 below are new.
Phases 0--6 reflect what is already built.

## Phase 0 --- Planning & Design

-   [x] Problem statement selected (Organizational Memory & Reasoning
    Engine)
-   [x] Stitch prompt written (stitch-prompt.md)
-   [x] design.md, spec.md, project specification document drafted
-   [x] Generate screens in Google Stitch (12 blocks)
-   [ ] Review design with team, finalize palette & components
-   [x] Export Stitch designs to HTML/Figma
-   [x] v2 redesign of design.md, spec.md, stitch-prompt.md for
    organization flow
-   [ ] Generate new v2 screens in Stitch (Create Org, Accept Invite,
    Members, Admin checklist, Scope modal, Audit, Identity)

## Phase 1 --- Foundations

-   [x] Repo and folder structure (`backend/`, `frontend/`, `agents/`,
    `infra/`, `data/`)
-   [x] Docker Compose: Postgres, Redis, Neo4j, ChromaDB
-   [x] FastAPI skeleton, config, env management
-   [x] Postgres schema + migrations (Alembic)
-   [x] Auth (JWT) + workspace/role model

## Phase 2 --- Data Ingestion

-   [x] Collector service (`raw_items` persistence, validation,
    idempotency, Celery/Redis tasks)
-   [x] Source connections & sync foundation (`GET /sources`,
    `POST /sources/{type}/connect`, `POST /sources/{id}/sync`, CSRF
    state, Fernet token storage)
-   \[\~\] Slack OAuth + channel selection (implemented; awaiting live
    Slack OAuth credentials)
-   \[\~\] Slack backfill + Events API webhook (cursor pagination, 429
    retries, HMAC-SHA256 webhook, idempotency & `verify_connectors.py`
    implemented; awaiting live Slack credentials)
-   \[\~\] Gmail OAuth + label selection + incremental sync
    (implemented; awaiting live Google OAuth credentials)
-   \[\~\] Google Drive / docs connector (implemented; awaiting live
    Google OAuth credentials)
-   [x] Meeting transcript upload (txt/vtt)
-   [x] Synthetic dataset generator for demo

## Phase 3 --- Agents & Memory

-   [x] Cleaner / PII redaction agent
-   [x] Classifier agent
-   [x] Extractor agent (JSON schema, few-shot prompts)
-   [x] Reasoning Linker (clustering, supersession, conflicts)
-   [x] Graph Builder → Neo4j
-   [x] Embedder → ChromaDB
-   [x] LangGraph pipeline wiring + retries

## Phase 4 --- Query & Reasoning

-   [x] Intent router (why / impact / who / when)
-   [x] GraphRAG retrieval (Cypher + vector)
-   [x] Answer synthesis with reasoning chain
-   [x] Citation Verifier agent
-   [x] Impact Analysis agent + risk scoring
-   [x] `/ask` SSE streaming endpoint

## Phase 5 --- Frontend (v1, 12 screens)

-   [x] Vite + React + Tailwind setup, design tokens
-   [x] Login & onboarding
-   [x] Sources page
-   [x] Dashboard
-   [x] Ask screen with sources panel
-   [x] Decision explorer + detail
-   [x] Knowledge graph view
-   [x] Impact analysis page
-   [x] Agents monitor
-   [x] Settings & privacy
-   [x] Mobile responsiveness

## Phase 6 --- Quality & Launch (v1)

-   [x] Golden eval set + metrics report (deterministic baseline + live
    local Ollama `qwen2.5:1.5b` / `nomic-embed-text:latest` benchmark
    in `docs/eval-report.md`)
-   \[\~\] Unit + E2E tests (backend `pytest` 110 passed, Vitest 14 passed,
    mocked Playwright 4 passed + real-backend Playwright 1 passed against
    live FastAPI & local Ollama; live external OAuth E2E `BLOCKED` pending
    real Slack/Google credentials)
-   [x] Security review (token storage, ACL retrieval --- `docs/security-review.md` incl. Phase 14 re-review)
-   [x] Demo script and sample questions (`docs/demo-script.md` + `backend/scripts/seed_demo.py`)
-   \[\~\] README, architecture diagram, pitch deck (`README.md` + Mermaid diagram updated; pitch deck non-code deliverable pending)
-   [x] Deployment (`infra/docker-compose*.yml`, `infra/nginx.prod.conf`, `.env.prod.example` validated cleanly)

------------------------------------------------------------------------

# NEW --- Organization-first upgrade (Phases 7--13)

## Phase 7 --- Audit & Baseline

-   [x] Gap audit of current code vs spec v2 (read-only report)
-   [x] Project rules file for Antigravity (conventions, do/don't)
-   [x] Baseline: all existing tests green before changes (pytest 102,
    Vitest 12, Playwright 3, Ruff 0)

## Phase 8 --- Organization, Roles, Invites (backend)

-   [x] Migration: `memberships`, `invitations`, `person_identities`,
    `audit_log`, workspace `domain/created_by/settings`
-   [x] Map existing roles → ADMIN / EMPLOYEE; backfill existing users
-   [x] `POST /auth/signup-org`
-   [x] `GET/POST /members`, `/members/invite` (single + CSV),
    `PATCH/DELETE /members/{id}`
-   [x] `POST /invitations/{token}/accept` (hashed, single-use, expiring
    token)
-   [x] Role guards: every source/member/privacy/agents/review endpoint
    = ADMIN only
-   [x] Deactivate → immediate token/session invalidation
-   [x] Audit log writes for connect, invite, role change, query

## Phase 9 --- Org-level Connectors

-   [x] `source_connections` owned by workspace (`auth_mode`: bot_token
    / org_delegated / admin_oauth)
-   [x] Slack: single app install, bot token, channel scope, backfill +
    Events webhook
-   [x] Google: domain-wide delegation (service account),
    user/group/label/folder scope
-   [x] Google fallback: admin OAuth for non-Workspace demo
-   [x] Meet transcripts via Drive/Meet API
-   [x] `PUT /sources/{id}/scope`, `POST /sources/google/connect-org`
-   [x] Disconnect → delete data per retention rule

## Phase 10 --- Identity & ACL Capture

-   [x] Identity resolution by company email (Slack id, Google id, Meet
    attendee) → `Person`
-   [x] `GET /identities` (matched/unmatched)
-   [x] Capture `access_scope` at ingestion for Slack public/private,
    Gmail, Drive, Meet
-   [x] Dedupe with ACL union
-   [x] Propagate `access_scope` through Cleaner → Extractor → Neo4j →
    Chroma metadata

## Phase 11 --- ACL-aware Retrieval

-   [x] Central ACL filter (single function used everywhere)
-   [x] Apply to Chroma queries, Neo4j traversals, `/decisions`,
    `/graph/*`, `/impact`, `/ask`, `/ask/stream`
-   [x] Strict decision visibility; "Restricted source" in citations
-   [x] "No accessible information found" behaviour
-   [x] Admin follows ACL (not super-reader)
-   [x] ACL test matrix (public/private/email/Drive/Meet ×
    ADMIN/EMPLOYEE/non-member/other-workspace)

## Phase 12 --- Frontend v2

-   [x] Create Organization page
-   [x] Accept Invite page
-   [x] Role-based navigation + route guards
-   [x] Admin setup checklist
-   [x] Sources page: admin-only connect + scope modal
-   [x] Members page (invite, CSV, role, deactivate)
-   [x] Privacy & retention, Audit log, Identity mapping pages
-   [x] Employee Home variant; empty states; Restricted chip
-   [x] Update Vitest + Playwright (admin and employee journeys)

## Phase 13 --- Hardening & Launch

-   [x] Offboarding + retention tests
-   [x] Golden eval set + metrics report
-   [x] Security review (tokens, invites, ACL, cross-workspace)
-   [x] Demo seed: 1 org, 1 admin, 3 employees, mixed public/private
    data
-   [x] Demo script and sample questions
-   [x] README & architecture diagram *(pitch deck optional / omitted)*
-   [x] Deployment

## Decisions Log

  -----------------------------------------------------------------------------------
  Date                    Decision                      Reason
  ----------------------- ----------------------------- -----------------------------
  2026-12-09              Use Neo4j + ChromaDB          Graph for
                          (GraphRAG)                    relationships/impact, vectors
                                                        for semantic recall

  2026-12-09              Read-only connectors          Passive collection, lower
                                                        trust barrier

  2026-12-10              Pin ChromaDB server & client  Avoid v1/v2 collection schema
                          to 1.5.x                      mismatch
                                                        (`KeyError('_type')`) and
                                                        auto-initialize stores on API
                                                        startup

  2026-12-10              Workspace-scoped              Idempotent Collector
                          `(source, source_id)` and     ingestion across concurrent
                          `content_hash` unique         Celery workers without
                          constraints on `raw_items`    breaking multi-workspace
                                                        isolation

  2026-12-11              Multi-factor Impact Analysis  Deterministic 6-factor
                          scoring                       scoring + hop decay (0.65)
                          (`agents/impact_analysis/`) & and ACL filtering over
                          `POST /impact`                workspace-isolated Neo4j
                                                        traversals

  2026-12-11              Non-blocking SSE streaming on Backward-compatible JSON
                          `POST /ask/stream` &          `/ask`, real pipeline stages,
                          `Accept: text/event-stream`   verified citations,
                          negotiation on `POST /ask`    client-disconnect
                                                        cancellation

  2026-12-11              Phase 5 React + TS frontend   Replaced placeholder calls
                          aligned to live FastAPI       with real `/graph/*`,
                          endpoints via Axios +         `/workspaces/*`, `/roles`,
                          Zustand + React Query + SSE   `/cleaning/*`,
                                                        `/ingestion/*`,
                                                        `/pipeline/*`,
                                                        `/sources/meetings/upload`,
                                                        `/impact`, `/ask/stream`

  2026-12-11              **Two roles only: ADMIN and   Simple, professional; Editor
                          EMPLOYEE**                    kept reserved

  2026-12-11              **Org-level connectors owned  Data belongs to the
                          by workspace,                 organization; survives
                          admin-controlled; employees   admin/employee departure
                          connect nothing**             

  2026-12-11              **Strict decision             Prevent ACL leakage; match
                          visibility + admin is not a   source-tool permissions
                          super-reader**                

  2026-12-11              Google fallback: admin OAuth  Demo possible with personal
                          when no Workspace             Gmail

  2026-12-11              Phase 8 dual-layer RBAC (`Membership` ADMIN/EMPLOYEE + legacy `Role`) + `token_version` revocation Keep existing v1 `/auth/login`, `/roles`, and `/workspaces/*` shapes working while enforcing `require_admin`, last-ADMIN protection, and immediate JWT invalidation on deactivation

  2026-12-11              Extend `connections` table in `0010` with `owner_type`, `connected_by`, `auth_mode`, `encrypted_credentials`, `scope`, `last_sync_at` + add `webhook_events` Preserve existing `raw_items`/`clean_items`/`sync_state` FKs while implementing workspace-owned `bot_token`/`org_delegated`/`admin_oauth` connectors and webhook idempotency

  2026-12-11              Store structured `acl_scope` JSONB `{visibility, person_ids, group_ids}` alongside legacy `access_scope` list[str] + upgrade `raw_items.access_scope` to JSONB (`0011`) Preserves v1 frontend/test `list[str]` compatibility while enforcing full v2 identity-resolved ACL capture, dedupe union, Decision evidence propagation, Neo4j node ACLs, and Chroma metadata (`visibility`, `person_ids`, `group_ids`)

  2026-12-12              Centralize Phase 11 ACL enforcement in `backend/app/security/acl.py` (`backend/security/acl.py` shim + `agents/acl.py`) across Chroma `$and`/`$or` filters, Neo4j Cypher `SUPPORTED_BY`/`Document`/`Message` predicates, and PostgreSQL/SQLite SQL predicates with zero Admin bypass Enforces spec §§6.2–6.3 inside retrieval prior to LLM prompt construction, applies strict decision visibility (`>= 1` visible evidence item), redacts hidden evidence as `{"restricted": true, "label": "Restricted source"}`, recomputes ACL-filtered `/impact` counts & risk scores, and short-circuits empty retrievals to `"No accessible information found."`

  2026-12-12              Phase 12 v2 React frontend + additive backend `/auth` (`org_role`, `membership_status`) and `GET /audit-log` alignment Drives role-based routes/sidebar (`ADMIN` vs `EMPLOYEE`) from `authStore`, surfaces real Phase 8–11 endpoints (Create Org, Accept Invite, Admin Checklist, Scope Modal, Members CSV/role/deactivate, Privacy & "Who can see what", Audit Log, Identity Mapping, Review Queue, `Restricted source` chip, `"No accessible information found"` empty state), and keeps v1 `role` fields intact for backward compatibility

  2026-12-12              Phase 13 security hardening (SSRF URL guard, Redis/memory rate limiter, `<untrusted_source_data>` prompt fencing, Slack `acl_scope` fix) & production Docker/Nginx stack Closes connector/OAuth SSRF & open-redirect vectors (`connectors/base.py`, `google_workspace.py`, `sources.py`), enforces 429 rate limits on auth/invite endpoints (`rate_limit.py`), preserves `acl_scope.visibility == "restricted"` on Slack ingestion (`collector.py`), generates 50-thread eval metrics (`docs/eval-report.md`), provides idempotent v2 demo seeding (`backend/scripts/seed_demo.py`), and ships hardened `infra/docker-compose.prod.yml` + Nginx SSE proxy (`infra/nginx.prod.conf`)

  2026-12-21              Phase 14a backend AI provider layer (`backend/app/ai/`, migration `0012`, `/ai/*` APIs) with Ollama dev defaults & zero silent fallback Centralizes `ChatProvider`/`EmbeddingProvider` adapters (Ollama default + opt-in Anthropic/OpenAI/Gemini), separates chat vs embedding capabilities with versioned Chroma collection re-indexing (`EmbedderService.migrate_and_reindex_workspace`), encrypts Admin API keys at rest with Fernet (`WorkspaceAISecret`), enforces `employee_allow_list` + hosted opt-in/disclosure + telemetry (`AIUsageLog` without prompts/secrets), and preserves all existing ACL/RBAC/legacy test compatibility

  2026-12-21              Phase 14b AI Models UI (`AIModelsSettingsPanel`, `/settings/ai` + `/settings?tab=ai-models`, `ProviderCard`, `ModelCapabilitySelect`, `ActiveModelBadge`, Ask allow-list selector) Keeps credentials server-only (masked hints + write-only inputs), separates chat vs embedding selectors cleanly, displays hosted-provider opt-in/disclosure notice, supports safe versioned re-indexing from UI, surfaces active models in Ask & Agents Monitor, and restricts Employee Ask selection strictly to Admin-approved `employee_allow_list`

  2026-12-21              Stage 4 real-model Ollama evaluation (`scripts/run_eval.py --provider both`) + Slack cursor pagination / 429 retry + `verify_connectors.py` Coerces null/scalar lists in `RawAnswerPayload` for small-model JSON resilience without relaxing `CitationVerifier`, tunes dense `nomic-embed-text` eval threshold (`0.62`), and ships connector runbook & non-destructive verification CLI

  2026-12-21              Stage 5 hardening & real-backend E2E fixes (`AIService.get_or_initialize_settings` `IntegrityError` race guard + `/ai` Vite/Nginx proxy rules + Stage 5 doc/compose sync) Prevents HTTP 500 on concurrent first-request `workspace_ai_settings` creation, proxies `/ai/*` cleanly in Vite dev/preview and `nginx.prod.conf`, updates `.env.prod.example` & `README.md` for Ollama defaults + opt-in hosted setup, and re-reviews security invariants in `docs/security-review.md`
  -----------------------------------------------------------------------------------

## Blockers / Notes

-   **Stage 6 final doc-consistency pass (2026-12-21):** Synced cross-references across `docs/orgmind_spec_updated.md` (§8, §11.3, §18.5), `docs/code-map.md` (19 routers, 25 SQLAlchemy tables across `0001–0012`, versioned Chroma defaults, `/settings/ai`), `docs/gap-audit.md` (Stage 1 baseline note), `docs/orgmind_design_updated.md`, `README.md`, and `docs/orgmind_progress_updated.md`. Verification counts after Stage 5 final code edits: `ruff` (`0` errors), `pytest -q` (`110 passed`), `tsc` (`0`), `vite build` (ok), `vitest` (`14 passed`), mocked `playwright` (`4 passed, 1 skipped`), real-backend `playwright` (`1 passed`), `docker compose config -q` (both exit `0`).

-   **Stage 5 hardening, security re-review, real-backend E2E & deployment checks (2026-12-21):** Fixed concurrent initialization race (`IntegrityError` rollback/reload) in `AIService.get_or_initialize_settings` (`backend/app/services/ai_service.py`), added `/ai` proxy rules in `frontend/vite.config.ts` and `infra/nginx.prod.conf`, updated `.env.prod.example` + `README.md` (with Mermaid architecture diagram updated for `0001–0012` & §18 Ollama-first model layer), and added the Phase 14 security re-review (`docs/security-review.md`). Verified all checks green after final code edits: `ruff` (`0` errors), backend `pytest -q` (`110 passed, 0 failed`), `npx tsc --noEmit` (`0` errors), `npm run build` (`tsc -b && vite build` succeeded), `npx vitest run` (`4` files, `14 passed`), frontend bundle secret scan (`FRONTEND_BUNDLE_SECRET_CHECK_OK`), mocked Playwright (`4 passed, 1 skipped` outside sandbox), real-backend Playwright E2E `tests/e2e/real-backend.spec.ts` (`1 passed` against live FastAPI Uvicorn on `127.0.0.1:8000`, ephemeral SQLite migrated through `0012_workspace_ai_settings`, and live local Ollama at `127.0.0.1:11434`), and `docker compose -f infra/docker-compose.yml config -q` + `docker compose -f infra/docker-compose.prod.yml --env-file .env.prod.example config -q` (both exit `0` outside sandbox). Remaining external blocks/non-code items: live third-party OAuth/connector tests (`SLACK_*`, `GOOGLE_SERVICE_ACCOUNT_JSON`) and hosted LLM smoke calls (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `VOYAGE_API_KEY`) remain `BLOCKED` without credentials; non-code Stitch v2 UX screen generation/team review and pitch deck remain unchecked.

-   **Stage 4 live-connector readiness & real-model Ollama eval verification (2026-12-21):** Upgraded `connectors/slack_connector.py` (`HttpxSlackClient` cursor pagination & `429 Retry-After` retries), added `backend/scripts/verify_connectors.py` + `docs/connector-setup-runbook.md`, added `RawAnswerPayload` null-list coercion in `agents/retrieval/schemas.py`, and extended `backend/scripts/run_eval.py` for live Ollama benchmarking. Ran full 50-thread / 20-query eval (`docs/eval-report.md`): `deterministic` (`F1=0.9846`, `Citation Precision=100.00%`, `Faithfulness=100.00%`, `p50=21.33 ms`, `p95=36.01 ms`, `ACL Leakage=0`, `20/20`) and live local `ollama` (`qwen2.5:1.5b` + `nomic-embed-text:latest` on `127.0.0.1:11434`: `F1=0.9688`, `Citation Precision=45.95%` [17/37 verbatim-quote strictness on 1.5B], `Faithfulness=45.95%`, `p50=24317.32 ms`, `p95=53778.88 ms`, `ACL Leakage=0`, `20/20`). `verify_connectors.py` passed HMAC & SSRF invariants and detected Google OAuth fallback client config while reporting `BLOCKED` on missing `SLACK_BOT_TOKEN`/`SLACK_SIGNING_SECRET` (and no `GOOGLE_SERVICE_ACCOUNT_JSON` configured). Full regression gate passed after final code edits: `ruff` (`0` errors), `pytest -q` (`109 passed, 0 failed`), `tsc --noEmit` (`0` errors), `npm run build` (`vite build` ok), `npx vitest run` (`4` files, `14 passed`), `npx playwright test` (`4 passed` outside sandbox).

-   **Stage 3 / Phase 14b AI Models UI verification (2026-12-21):** Added `ConnectionHealth`, `ActiveModelBadge`, `ModelUsageNotice`, `ProviderCard`, `ModelCapabilitySelect`, and `AIModelsSettingsPanel`; wired `/settings/ai` (ADMIN guard) and the `AI Models` tab in `SettingsPrivacyPage` plus Ask active-model badge, Ask Employee allow-list selector, and Agents Monitor effective-model badges. Verified `tsc --noEmit` (`0` errors), `npm run build` (`vite build` succeeded), `npx vitest run` (`4` files, `14 passed`), `npx playwright test` (`4 passed` outside sandbox with mocked routes), bundle secret scan (`FRONTEND_BUNDLE_SECRET_CHECK_OK`), `ruff` (`0` errors), and full backend `pytest -q` (`107 passed, 0 failed`). Same credential/live-daemon blocks remain (`ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` / `SLACK_*` / `GOOGLE_*` unset); Ollama/hosted documentation remains for Stage 6/7.

-   **Stage 2 / Phase 14a AI provider layer verification (2026-12-21):** Implemented `backend/app/ai/` (`errors.py`, `interfaces.py`, `adapters.py`, `registry.py`, `agent_bridges.py`), ORM + Alembic `0012_workspace_ai_settings` (verified `upgrade -> downgrade -> upgrade` on SQLite copy), `AIService`, `/ai/*` router (`providers`, `models`, `settings`, `providers/{provider}/test` rate-limited, `embeddings/reindex`, `usage`, `preferences`), and Ollama default settings (`qwen2.5:1.5b` chat + `nomic-embed-text:latest` 768d embeddings). Verified keyless `create_app()` startup (`ollama`/`ollama`, `768d`), `ruff check app tests scripts ..\agents ..\connectors ..\data` (`0` errors), full backend `pytest -q` (`107 passed, 0 failed`, including `tests/test_ai_provider_layer.py`), frontend `npx tsc --noEmit` (`0` errors), `npm run build` (`vite build` succeeded), `npx vitest run` (`3` files, `12 passed`), and `npx playwright test` (`3 passed` outside sandbox). Hosted provider live calls (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`) and local Ollama daemon integration remain unconfigured/unrun here (`BLOCKED` in tests via mocked transports); Admin/Employee AI UI remains for Stage 3 (`Phase 14b`).

-   **Stage 1 / Phase 7 audit & baseline verification (2026-12-21):** Produced `docs/gap-audit.md` (section-by-section spec v2 + §18 audit, FR1–FR17 matrix, "Real vs Mocked" table, current provider/env inventory + keyless FastAPI startup check), `docs/code-map.md`, and updated `AGENTS.md`. Fixed 1 pre-existing Ruff `I001` import-sorting issue in `backend/app/security/acl.py` (`+0/-1` blank line), then re-verified green baseline across all suites: `ruff check app tests scripts ..\agents ..\connectors ..\data` (`0` errors), backend `pytest -q` (`102 passed, 0 failed`), frontend `npx tsc --noEmit` (`0` errors), `npm run build` (`vite build` succeeded), `npx vitest run` (`3` files, `12 passed`), and `npx playwright test` (`3 passed`, mocked routes against local Vite preview outside sandbox). Remaining blocks: no live `SLACK_*` / `GOOGLE_*` OAuth or DWD credentials configured, and `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `VOYAGE_API_KEY` are blank.

-   **Phase 13 verification (2026-12-12):** `ruff check app tests scripts ..\agents ..\connectors ..\data` passed (0 errors); backend `pytest --tb=short -q` passed (`102 passed, 0 failed`, including `test_security_hardening.py`, `test_offboarding_and_retention.py`, `test_eval_harness.py`, and `test_seed_demo.py`); `backend/scripts/run_eval.py` evaluated 50 threads & 20 queries cleanly (`Extraction F1=0.9846`, `Citation Precision=100.00%`, `Faithfulness=100.00%`, `ACL Leakage Count=0`, `p95=45.96 ms` using deterministic/in-memory providers saved to `docs/eval-report.md`); `docker compose -f infra/docker-compose.prod.yml --env-file .env.prod.example config -q` validated cleanly; frontend `npx tsc --noEmit` (0 errors), `npm run build` (`tsc -b && vite build`), `npx vitest run` (3 files, `12 passed`), and `npx playwright test` (`3 passed`) all passed.

-   **Phase 12 verification (2026-12-12):** `ruff check app tests ..\agents ..\connectors ..\data` passed (0 errors), backend `pytest --tb=short -q` passed (95 passed, 0 failed), frontend `npx tsc --noEmit` passed (0 errors), `npm run build` (`tsc -b && vite build`) passed, `npx vitest run` passed (3 files, 12 passed), and `npx playwright test` passed (3 passed: full 12-screen desktop/mobile regression, Phase 12 Admin signup-org -> source scope -> invite -> employee accept journey, and Phase 12 Employee restricted Ask -> 403 `/members` guard -> mobile `<768px` smoke test; Playwright E2E uses mocked browser route intercepts for deterministic UI journey verification and ran outside sandbox so Chromium could reach Vite preview on `127.0.0.1:4173`).

-   **Phase 11 verification (2026-12-12):** `ruff check app tests ..\agents ..\connectors ..\data` passed (0 errors), `pytest --tb=short -q` passed (94 passed, 0 failed — including the 6×5 ACL matrix across `/ask`, `/ask/stream`, `/decisions`, `/decisions/{id}`, `/graph/*`, `/impact`, and `/cleaning/*` inspector endpoints, LLM prompt non-leakage assertions with spy fake provider, and static AST bypass check), frontend `tsc --noEmit` passed (0 errors), `vitest run` passed (7 passed). External ChromaDB/Neo4j/LLM providers in tests use deterministic fakes/in-memory stores implementing Chroma `$and`/`$or`/`$contains` and Neo4j `acl_*` Cypher parameter evaluation.

-   **Phase 10 verification (2026-12-11):** `ruff check app tests ..\agents ..\connectors ..\data`
    passed (0 errors), `pytest -v` passed (90 passed, including restricted email
    end-to-end propagation to Decision evidence, mock Neo4j Message node, and mock ChromaDB
    chunk metadata with `visibility`, `person_ids`, and `group_ids`), frontend `tsc --noEmit`
    passed, `vitest run` passed (7 passed). Migration `0011_identity_and_acl_capture` verified
    up/down/up on Postgres copy (`orgmind_copy_p10`) with all 55 `raw_items` backfilled to `visibility='org'`.
-   **Phase 9 verification (2026-12-11):** `ruff check app tests ..\agents ..\connectors`
    passed (0 errors), `pytest -v` passed (87 passed with fake Slack/Google
    clients), frontend `tsc --noEmit` passed, `vitest run` passed (7 passed).
    Migration `0010_org_source_connections` verified up/down/up on a live Postgres
    copy (`orgmind_copy_p9`) with 4 existing connections migrated to `workspace`
    + `admin_oauth` and all 55 `raw_items` preserved.
-   **Phase 8 verification (2026-12-11):** `ruff check app tests ..\agents`
    passed (0 errors), `pytest -v` passed (83 passed), frontend `tsc --noEmit`
    passed, `vitest run` passed (7 passed), Playwright E2E passed (1 passed).
    Migration `0009_org_roles_invites` verified up/down/up on a live Postgres
    copy (`orgmind_copy`) of the dev DB with `ADMIN` membership backfill and
    all 55 `raw_items` preserved.
-   **Phase 5 verification (2026-12-11):** `tsc --noEmit`,
    `tsc -b && vite build`, Vitest 7 passed, Playwright 12-screen
    desktop+mobile 1 passed; live Docker verification of auth,
    workspaces + Viewer 403, sources, ingestion, cleaning, agents,
    pipeline, decisions, review-queue, graph, impact, ask/stream (503
    when `ANTHROPIC_API_KEY` unset).
-   **Phase 4 verification (2026-12-11):** Ruff 0 errors, pytest 71
    passed; live Docker verification of `/impact` (ACL filtering,
    cross-workspace 404), `/ask/stream` (16 SSE events), JSON `/ask`,
    503 on missing credential.
-   Need Slack app credentials (bot token + signing secret) and Google
    Cloud credentials (OAuth client; service account for domain-wide
    delegation if Workspace available).
-   Need `ANTHROPIC_API_KEY` in `.env` for live extraction, routing,
    synthesis, streaming, semantic citation verification.
-   Need `OPENAI_API_KEY` (or `VOYAGE_API_KEY` with
    `EMBEDDING_PROVIDER=voyage`) for live embeddings.
-   **Open question:** company Google Workspace available, or demo on
    personal Gmail (fallback path)?

## Demo Questions (target)

1.  "Why did we choose Vendor X over Vendor Y?"
2.  "What breaks if we change the checkout feature?"
3.  "Who decided the pricing model and when?"
4.  "Which decisions were later reversed?"
5.  (ACL demo) Same question as Employee A (full answer) vs Employee B
    (restricted source hidden).

## AI Model Strategy --- Local-first Development, Provider Choice in Product

**Development defaults:** Ollama, using `qwen2.5:1.5b` for
chat/reasoning and `nomic-embed-text:latest` (768 dimensions) for
embeddings. Local development must not require paid Claude/OpenAI/Gemini
credentials.

**Optional hosted providers:** Anthropic Claude, OpenAI GPT, and Google
Gemini. This is an extensible provider registry, not a promise that
every model/version is automatically supported. The backend advertises
only models supported by installed adapters and available in the
configured environment.

**Rules** - Configure extraction, query routing, answer synthesis,
citation verification, and embeddings independently. - Chat/reasoning
and embedding models are different capabilities; never use a chat model
for embeddings. - Ollama is the default in development. Never silently
fall back to a paid provider. - Hosted providers are opt-in and require
Admin configuration of credentials on the backend. - Never expose API
keys in the browser, `VITE_*` variables, local storage, logs, or API
responses. - Admin approves providers/models and sets organization
defaults and an employee allow-list. Employees may choose only from that
allow-list if employee selection is enabled. - Provider failures must be
explicit; no unannounced data transfer to another vendor. - Preserve ACL
filtering, workspace isolation, PII redaction, evidence anchoring, and
citation verification. - Embedding changes require a new versioned
Chroma collection and controlled re-indexing; never mix
dimensions/models in one collection.

## AI Model Configuration Work --- New Tasks

-   [x] Add provider registry and capability metadata (chat, structured
    JSON, streaming, embeddings).
-   [x] Use Ollama as the no-paid-key development default for all five
    AI capabilities.
-   [x] Add optional Anthropic, OpenAI, and Gemini adapters behind
    stable provider interfaces.
-   [x] Add APIs to list available providers/models and manage
    organization AI settings.
-   [x] Add Admin Settings → AI Models UI with provider status,
    per-capability model selectors, Ollama endpoint, and test
    connection.
-   [x] Add optional employee model selector restricted to the
    Admin-approved allow-list.
-   [x] Add secure server-side secret storage and redact credentials
    from responses/logs.
-   [x] Test no-silent-fallback behavior, provider errors, secret
    isolation, streaming, and embedding migrations.
-   [x] Document local Ollama setup and hosted-provider production
    setup. (`README.md`, `.env.prod.example`, `docs/connector-setup-runbook.md`)
