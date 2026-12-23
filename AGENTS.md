---
description: OrgMind project rules, non-negotiable security invariants, and repository conventions (v2)
---

You are upgrading and finishing the **OrgMind** project (organization-first, `ADMIN`/`EMPLOYEE`, ACL-aware GraphRAG).
Authoritative docs in `docs/`: `orgmind_spec_updated.md` (`spec.md` v2 incl. section 18), `orgmind_design_updated.md` (`design.md` v2), `orgmind_progress_updated.md` (`progress.md`).

## Non-Negotiable Rules
1. **Preserve Security & Governance Invariants:** Do not change behavior of existing ACL filtering, RBAC, workspace isolation, citation verification, PII redaction, or audit logging. Any change touching them requires a new or extended test *first*.
2. **Centralized ACL Enforcement:** All ACL filtering stays centralized in `backend/app/security/acl.py` (backed by `agents/acl.py`). No bypass; `ADMIN` is **not** a super-reader for private/restricted content.
3. **Ollama Default, Zero Silent Fallback:** Ollama is the local-first default (`qwen2.5:1.5b` chat, `nomic-embed-text:latest` 768d embeddings). **Never** silently fall back to a paid/hosted provider. Provider failures raise explicit typed errors mapped to clear HTTP errors (`503`/`400`/`429`).
4. **Server-Side Secrets Only:** API keys and connector credentials live strictly server-side, encrypted at rest with Fernet (`TOKEN_ENCRYPTION_KEY`). Never expose secrets in `VITE_*` env vars, frontend bundles, `localStorage`, structured logs, or API responses.
5. **Strict Capability Separation & Chroma Versioning:** Chat/reasoning models and embedding models are separate capabilities. Never use `qwen2.5:1.5b` (or any chat model) for embeddings. Never mix embedding models or vector dimensions in the same Chroma collection; isolate into versioned collections (`org_chunks_v1_<provider>_<model>_<dim>d`).
6. **Prompt-Injection Fencing:** Treat all ingested organizational text and retrieved source snippets as untrusted data wrapped in `<untrusted_source_data>` fencing inside LLM prompts.
7. **Reversible Alembic Migrations:** Every PostgreSQL schema change requires a new Alembic migration with a working `downgrade()`, verified `upgrade -> downgrade -> upgrade` on a database copy. Never edit past migrations.
8. **Small Changes & Immutability:** Keep changes scoped and incremental. Never rewrite working code unnecessarily and never delete `raw_items` or `clean_items`.
9. **Honesty Under Blocks:** If credentials or external services are absent, report `BLOCKED: <reason>` and continue with deterministic fakes for automated tests. Never fake a pass or claim a check passed unless executed after your final edit and observed passing.
10. **Env Hygiene:** Never print or commit secrets. Do not edit `.env`; document new configuration variables only in `.env.example`.

## Repository Coding Conventions
- **Architecture Boundaries:** Pure AI/graph/retrieval logic lives in `agents/` and must remain independent of FastAPI and SQLAlchemy. Backend HTTP routers (`backend/app/routers/`), Pydantic schemas (`backend/app/schemas/`), ORM models (`backend/app/models/`), services (`backend/app/services/`), and Celery tasks (`backend/app/tasks/`) stay cleanly layered.
- **Python Style & Typing (`backend/pyproject.toml`):** Python 3.11, `ruff` (`select = ["E", "F", "I", "UP", "B"]`, `ignore = ["B008", "E501"]`, `line-length = 100`), SQLAlchemy 2.0 `Mapped`/`mapped_column`, Pydantic v2 `BaseModel`, structured logging via `structlog` (never log PII or tokens).
- **Roles & Workspace Isolation:** Only two v2 roles (`ADMIN`, `EMPLOYEE`), stored on `memberships` while preserving legacy `roles` compatibility. Every DB query, Neo4j Cypher query, Chroma filter, and endpoint scopes strictly by authenticated `current_user.workspace_id`.
- **Frontend (`frontend/src/`):** React 18 + TypeScript + Vite (`tsc --noEmit`), Tailwind CSS + shadcn/ui tokens from `design.md`, `@tanstack/react-query`, Zustand (`authStore` + `uiStore`), Axios (`api/client.ts`), SSE via `fetch` streaming, Vitest (`src/test/`) + Playwright (`tests/e2e/`).
- **Verification Gate:** Run `ruff`, `pytest`, `npx tsc --noEmit`, `npm run build`, `npx vitest run`, and `npx playwright test` after every stage, update `docs/orgmind_progress_updated.md`, and report exact counts.
