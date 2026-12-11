# progress.md — OrgMind Build Tracker

Legend: `[ ]` todo · `[~]` in progress · `[x]` done

**Last updated:** 2026-12-11

## Phase 0 — Planning & Design
- [x] Problem statement selected (Organizational Memory & Reasoning Engine)
- [x] Stitch prompt written (stitch-prompt.md)
- [x] design.md, spec.md, project specification document drafted
- [x] Generate screens in Google Stitch (12 blocks)
- [ ] Review design with team, finalize palette & components
- [x] Export Stitch designs to HTML/Figma

## Phase 1 — Foundations
- [x] Create repo and folder structure (`backend/`, `frontend/`, `agents/`, `infra/`, `data/`)
- [x] Docker Compose: Postgres, Redis, Neo4j, ChromaDB
- [x] FastAPI skeleton, config, env management
- [x] Postgres schema + migrations (Alembic)
- [x] Auth (JWT) + workspace/role model

## Phase 2 — Data Ingestion
- [x] Collector service (`raw_items` persistence, validation, idempotency, Celery/Redis tasks)
- [x] Source connections & sync foundation (`GET /sources`, `POST /sources/{type}/connect`, `POST /sources/{id}/sync`, CSRF state, Fernet token storage)
- [~] Slack OAuth + channel selection (implemented; awaiting live Slack OAuth credentials)
- [ ] Slack backfill + Events API webhook
- [~] Gmail OAuth + label selection + incremental sync (implemented; awaiting live Google OAuth credentials)
- [~] Google Drive / docs connector (implemented; awaiting live Google OAuth credentials)
- [x] Meeting transcript upload (txt/vtt)
- [x] Synthetic dataset generator for demo

## Phase 3 — Agents & Memory
- [x] Cleaner / PII redaction agent
- [x] Classifier agent
- [x] Extractor agent (JSON schema, few-shot prompts)
- [x] Reasoning Linker (clustering, supersession, conflicts)
- [x] Graph Builder → Neo4j
- [x] Embedder → ChromaDB
- [x] LangGraph pipeline wiring + retries

## Phase 4 — Query & Reasoning
- [x] Intent router (why / impact / who / when)
- [x] GraphRAG retrieval (Cypher + vector)
- [x] Answer synthesis with reasoning chain
- [x] Citation Verifier agent
- [x] Impact Analysis agent + risk scoring
- [x] `/ask` SSE streaming endpoint

## Phase 5 — Frontend
- [x] Vite + React + Tailwind setup, design tokens from design.md
- [x] Login & onboarding
- [x] Sources page
- [x] Dashboard
- [x] Ask screen with sources panel
- [x] Decision explorer + detail
- [x] Knowledge graph view
- [x] Impact analysis page
- [x] Agents monitor
- [x] Settings & privacy
- [x] Mobile responsiveness

## Phase 6 — Quality & Launch
- [ ] Golden eval set + metrics report
- [~] Unit + E2E tests (Backend pytest + Frontend Vitest & mocked Playwright E2E verified; full golden eval & production OAuth E2E pending)
- [ ] Security review (token storage, ACL retrieval)
- [ ] Demo script and sample questions
- [ ] README, architecture diagram, pitch deck
- [ ] Deployment

## Decisions Log
| Date | Decision | Reason |
|---|---|---|
| 2026-12-09 | Use Neo4j + ChromaDB (GraphRAG) | Graph for relationships/impact, vectors for semantic recall |
| 2026-12-09 | Read-only connectors | Passive collection, lower trust barrier |
| 2026-12-10 | Pin ChromaDB server & client to 1.5.x | Avoid v1/v2 collection schema mismatch (`KeyError('_type')`) and auto-initialize stores on API startup |
| 2026-12-10 | Workspace-scoped `(source, source_id)` and `content_hash` unique constraints on `raw_items` | Guarantee idempotent Collector ingestion across concurrent Celery workers without breaking multi-workspace isolation |
| 2026-12-11 | Multi-factor Impact Analysis scoring (`agents/impact_analysis/`) & `POST /impact` | Deterministic 6-factor scoring (`direct_dependency_pressure`, `cascading_depth_reach`, `conflict_and_supersession_exposure`, `team_and_project_radius`, `evidence_footprint`, `status_severity`) + hop decay (`0.65`) and ACL filtering over workspace-isolated Neo4j traversals |
| 2026-12-11 | Non-blocking SSE streaming on `POST /ask/stream` & `Accept: text/event-stream` negotiation on `POST /ask` | Preserves backward-compatible JSON `POST /ask` while streaming real pipeline stages, verified citations, verification results, incremental tokens (only when provider supports it), and client-disconnect cancellation cleanly |
| 2026-12-11 | Phase 5 React + TypeScript Frontend aligned to live FastAPI endpoints via Axios + Zustand + React Query + SSE | Replaced placeholder `/graph?center=` and `/feedback` calls with real `/graph/*`, `/workspaces/*`, `/roles`, `/cleaning/*`, `/ingestion/*`, `/pipeline/*`, `/sources/meetings/upload`, `/impact`, and `/ask/stream` contracts |

## Blockers / Notes
- **Phase 5 verification summary (2026-12-11):** Frontend TypeScript (`tsc --noEmit`), production bundle (`tsc -b && vite build`), Vitest unit/component suite (`7 passed, 0 failed`), and Chromium Playwright 12-screen desktop + mobile E2E test (`1 passed`) verified against aligned API contracts. Live Docker FastAPI endpoint verification (`orgmind-api` on `:8000` with Postgres, Redis, Neo4j, ChromaDB) passed for JWT login, `/auth/me`, `/workspaces/*` + Viewer `403` RBAC enforcement, `/sources`, `/ingestion/synthetic`, `/ingestion/raw-items`, `/cleaning/run`, `/cleaning/clean-items/{id}/resolve-span`, `/agents/status`, `/pipeline/runs`, `/decisions`, `/review-queue`, `/graph/*`, `/impact`, and `/ask/stream` (returning expected HTTP `503` when `ANTHROPIC_API_KEY` is unset).
- **Phase 4 verification summary (2026-12-11):** Ruff (`0` errors) and full pytest suite (`71 passed, 0 failed`) verified. Live Docker verification passed across `postgres`, `redis`, `neo4j`, `chromadb`, and `orgmind-api` for `POST /impact` (admin depth traversal, ACL filtering for non-admin Viewers, cross-workspace `404` isolation), `POST /ask/stream` (`16` SSE events including `stage`, `chain`, `citation`, `verification`, `confidence`, `token`, `answer`, `done`), JSON `POST /ask` backward compatibility, and HTTP `503` missing-credential enforcement.
- Need Slack app + Google Cloud OAuth credentials.
- Need `ANTHROPIC_API_KEY` in `.env` for live Anthropic Claude extraction, query routing, answer synthesis, token streaming (`AnthropicStreamingAnswerProvider`), and semantic citation verification calls (unit/integration tests and live container checks verify schema, offset mapping, RBAC, ACLs, and PostgreSQL/Neo4j/ChromaDB/FastAPI integration via deterministic test providers and mocked HTTP retries).
- Need `OPENAI_API_KEY` (or `VOYAGE_API_KEY` with `EMBEDDING_PROVIDER=voyage`) in `.env` for live production vector embeddings (live ChromaDB `org_chunks` upsert/query/isolation/delete verified via `DeterministicTestEmbeddingProvider`).

## Demo Questions (target)
1. "Why did we choose Vendor X over Vendor Y?"
2. "What breaks if we change the checkout feature?"
3. "Who decided the pricing model and when?"
4. "Which decisions were later reversed?"
