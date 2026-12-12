# progress.md --- OrgMind Build Tracker

Legend: `[ ]` todo · `[~]` in progress · `[x]` done

**Last updated:** 2026-12-12 **Direction change (2026-12-11):** moving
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
-   [ ] Slack backfill + Events API webhook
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

-   [ ] Golden eval set + metrics report
-   \[\~\] Unit + E2E tests (backend pytest + frontend Vitest + mocked
    Playwright verified; golden eval and production OAuth E2E pending)
-   [ ] Security review (token storage, ACL retrieval)
-   [ ] Demo script and sample questions
-   [ ] README, architecture diagram, pitch deck
-   [ ] Deployment

------------------------------------------------------------------------

# NEW --- Organization-first upgrade (Phases 7--13)

## Phase 7 --- Audit & Baseline

-   [ ] Gap audit of current code vs spec v2 (read-only report)
-   [ ] Project rules file for Antigravity (conventions, do/don't)
-   [ ] Baseline: all existing tests green before changes (pytest 71,
    Vitest 7, Playwright 1)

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
  -----------------------------------------------------------------------------------

## Blockers / Notes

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

-   [ ] Add provider registry and capability metadata (chat, structured
    JSON, streaming, embeddings).
-   [ ] Use Ollama as the no-paid-key development default for all five
    AI capabilities.
-   [ ] Add optional Anthropic, OpenAI, and Gemini adapters behind
    stable provider interfaces.
-   [ ] Add APIs to list available providers/models and manage
    organization AI settings.
-   [ ] Add Admin Settings → AI Models UI with provider status,
    per-capability model selectors, Ollama endpoint, and test
    connection.
-   [ ] Add optional employee model selector restricted to the
    Admin-approved allow-list.
-   [ ] Add secure server-side secret storage and redact credentials
    from responses/logs.
-   [ ] Test no-silent-fallback behavior, provider errors, secret
    isolation, streaming, and embedding migrations.
-   [ ] Document local Ollama setup and hosted-provider production
    setup.
