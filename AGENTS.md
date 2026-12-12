---
description: OrgMind project upgrade and engineering rules (v2)
---

You are upgrading the existing OrgMind project. Source of truth: `docs/spec.md` (v2), `docs/design.md`, `docs/progress.md`.

Rules:
1. Do NOT rewrite working code. Make the smallest change that satisfies the task. Reuse existing modules, naming and patterns.
2. Core principle: data belongs to the organization (workspace), not to the person who connected it. Ingestion is owned by the workspace and controlled by ADMIN. Access is decided per user at query time via `access_scope` (ACL).
3. Only two roles: `ADMIN` and `EMPLOYEE`. Admin is NOT a super-reader; Admin follows the same ACL for content.
4. Every query/table/endpoint must be scoped by `workspace_id`. ACL must be enforced INSIDE retrieval (Chroma filter, Neo4j Cypher, SQL), never after the LLM has seen data.
5. Every schema change needs an Alembic migration with downgrade. Never edit old migrations.
6. Never log or return tokens, secrets, invite tokens or raw PII. Tokens are encrypted (Fernet). Invite tokens are stored hashed, single-use, expiring.
7. Add tests with every change (`pytest` backend, `Vitest`/`Playwright` frontend). Run `ruff`, `pytest`, `tsc`, `vitest` before saying done. Existing tests (`pytest` 71, `Vitest` 7, `Playwright` 1) must stay green.
8. At the end of each phase: update `docs/progress.md` (tick items, add Decisions Log row if you decided something), and summarize: files changed, tests run, anything left.
9. If something is ambiguous or needs a secret/credential I haven't provided, stop and ask instead of guessing. Use deterministic fakes for external services in tests.
10. Do not touch unrelated files. Do not change public API response shapes of existing endpoints unless the phase says so.
