# progress.md — OrgMind Build Tracker

Legend: `[ ]` todo · `[~]` in progress · `[x]` done

**Last updated:** 2026-12-10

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
- [ ] Citation Verifier agent
- [ ] Impact Analysis agent + risk scoring
- [ ] `/ask` SSE streaming endpoint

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
- [ ] Unit + E2E tests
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

## Blockers / Notes
- Need Slack app + Google Cloud OAuth credentials.
- Need `ANTHROPIC_API_KEY` in `.env` for live Anthropic Claude extraction verification (unit/integration and live container pipeline tests currently verify schema, offset mapping, RBAC, and DB/Celery integration via `DeterministicTestExtractorProvider` and mocked HTTP retries).
- Need `OPENAI_API_KEY` (or `VOYAGE_API_KEY` with `EMBEDDING_PROVIDER=voyage`) in `.env` for live production vector embeddings (live ChromaDB `org_chunks` upsert/query/isolation/delete verified via `DeterministicTestEmbeddingProvider`).

## Demo Questions (target)
1. "Why did we choose Vendor X over Vendor Y?"
2. "What breaks if we change the checkout feature?"
3. "Who decided the pricing model and when?"
4. "Which decisions were later reversed?"
