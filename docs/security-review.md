# OrgMind v2 Security Review & Hardening Report

**Audit Date:** 2026-12-12  
**Scope:** Backend FastAPI services, PostgreSQL/Neo4j/ChromaDB retrieval layer, OAuth/workspace connectors, multi-agent LLM prompts, authentication, invitations, and rate limiting.

---

## Executive Summary

All 7 required security domains were audited against the codebase before production hardening. Four concrete gaps identified during the review were fixed directly in code and verified with automated tests (`backend/tests/test_security_hardening.py` and `backend/tests/test_offboarding_and_retention.py`):

1. **Added sliding-window rate limiting** (`429 Too Many Requests` + `Retry-After`) on `/auth/login`, `/auth/signup-org`, `/members/invite`, and `/invitations/{token}/accept` (`backend/app/core/rate_limit.py`).
2. **Closed SSRF vectors in connector & OAuth URL handling** via `validate_external_url()` (`connectors/base.py`, `connectors/google_workspace.py`) and redirect URI origin allowlisting (`backend/app/services/sources.py`).
3. **Hardened LLM prompt boundaries** against indirect prompt injection inside ingested Slack/Gmail/Drive/Meet data (`agents/extractor/prompts.py`, `agents/retrieval/synthesizer.py`, `agents/citation_verifier/prompts.py`, `agents/query_router/prompts.py`).
4. **Verified immediate token revocation on offboarding** across both standard JSON endpoints and SSE streaming (`POST /ask/stream`, `POST /ask` with `Accept: text/event-stream`).

---

## Security Checklist & Findings

| # | Control Area | Audited Implementation | Findings & Status | Fix Applied / Verification |
|---|---|---|---|---|
| 1 | **Token Storage & Logging** | `backend/app/core/security.py`, `backend/app/services/sources.py`, `backend/app/services/email_sender.py`, `backend/app/schemas/sources.py` | **PASS (Verified):** OAuth tokens and Google service-account JSON payloads are encrypted at rest with Fernet (`encrypt_secret`) using `TOKEN_ENCRYPTION_KEY`. `_serialize_connection` exposes only `has_credentials: bool` — never tokens or private keys. `ConsoleEmailSender` redacts the invite secret (`invite_link_template=f"{base_url}/[redacted]"`). | Verified no raw tokens, `private_key`, or invite tokens appear in HTTP responses or `structlog` logs (`test_security_hardening.py`). |
| 2 | **Invite Token Handling** | `backend/app/services/org_service.py`, `backend/app/core/security.py`, `backend/app/models/workspace.py` | **PASS (Verified):** Invite tokens use 32 bytes of `secrets.token_urlsafe`, stored strictly as SHA-256 hex digests (`hash_invite_token`), expire in 7 days (`INVITE_TTL_DAYS`), validate email binding, and set `accepted_at` for single-use enforcement. | Added rate limiting on `POST /members/invite` and `POST /invitations/{token}/accept` to prevent invite token brute-force or invitation flooding (`test_org_roles_invites.py`, `test_security_hardening.py`). |
| 3 | **Webhook Signature Checks** | `connectors/slack_connector.py` (`verify_slack_signature`), `backend/app/services/sources.py` (`handle_slack_webhook`) | **PASS (Verified):** Enforces `v0=HMAC_SHA256(SLACK_SIGNING_SECRET, f"v0:{timestamp}:{raw_body}")` using constant-time `hmac.compare_digest`, rejects timestamps older than ±300 seconds, requires `SLACK_SIGNING_SECRET`, and deduplicates `event_id` via `webhook_events` unique constraint `(workspace_id, source, event_id)`. | Tested missing/invalid/expired signatures (HTTP `401`/`503`) and idempotent webhook redelivery (`test_org_connectors.py`). |
| 4 | **SSRF / URL Handling in Connectors** | `connectors/google_workspace.py`, `connectors/base.py`, `backend/app/services/sources.py` | **FIXED:** `HttpxGoogleWorkspaceClient` previously trusted `token_uri` from uploaded `service_account_json` without allowlist or IP checks, and `_default_redirect_uri()` previously accepted arbitrary `override` URLs. | **Fixes:** Added `validate_external_url()` in `connectors/base.py` blocking HTTP, userinfo (`@`), private/loopback/link-local IPs (`169.254.169.254`, `10.0.0.0/8`, `127.0.0.1`), and `.internal`/`.local` suffixes; enforced `ALLOWED_GOOGLE_TOKEN_HOSTS` in `google_workspace.py`; enforced origin allowlisting against `oauth_redirect_base_url`, `app_base_url`, and `CORS_ORIGINS` for `redirect_uri` in `sources.py`. |
| 5 | **Prompt-Injection Handling** | `agents/extractor/prompts.py`, `agents/retrieval/synthesizer.py`, `agents/citation_verifier/prompts.py`, `agents/query_router/prompts.py` | **FIXED:** `AnthropicStreamingAnswerProvider.stream_tokens()` lacked a `system` instruction, and ingested source snippets/emails were interpolated directly into prompts without XML untrusted-data boundaries. | **Fixes:** Added explicit instruction-hierarchy rules to all four agent system prompts, wrapped all ingested text/retrieved context/quotes/queries in `<untrusted_source_data>` / `<untrusted_user_query>` tags with closing-tag escaping, and wired `system` prompt into `AnthropicStreamingAnswerProvider`. Verified with adversarial prompt-injection evaluation thread and tests. |
| 6 | **Cross-Workspace Isolation & ACLs** | `backend/app/security/acl.py`, `agents/acl.py`, `backend/app/services/rbac.py`, `backend/app/services/collector.py`, `backend/tests/test_acl_retrieval_matrix.py` | **FIXED / VERIFIED:** During Phase 13 eval hardening, `CollectorService._resolve_acl_for_item()` was found to coerce `source="slack"` payloads with `acl_scope.visibility == "restricted"` to `"org"` if `source_metadata.is_private` was unset. All retrieval queries (Chroma `$and`/`$or`, Neo4j Cypher, SQL) isolate by `workspace_id` and `AclUserContext`; `ADMIN` has zero bypass. | **Fix:** Preserved `acl_scope.visibility == "restricted"` and `source_metadata.acl` in `CollectorService._resolve_acl_for_item()` regardless of `is_private`. Verified full 6×5 ACL matrix + AST check (`test_acl_retrieval_matrix.py`) and `0` ACL leakage across 50 threads / 20 queries (`docs/eval-report.md`). |
| 7 | **Rate Limiting (Auth & Invite Endpoints)** | `backend/app/core/rate_limit.py`, `backend/app/routers/auth.py`, `backend/app/routers/members.py`, `backend/app/core/config.py` | **FIXED:** Authentication and invitation endpoints previously had no request throttling. | **Fix:** Implemented Redis-backed sliding-window rate limiter (with thread-safe in-memory fallback) applied to `POST /auth/login`, `POST /auth/signup-org`, `POST /members/invite`, and `POST /invitations/{token}/accept`. Returns HTTP `429` with `Retry-After` header. Configurable via `RATE_LIMIT_ENABLED`, `AUTH_RATE_LIMIT_*`, and `INVITE_RATE_LIMIT_*`. |

---

## Remaining Operational Recommendations for Live Production

1. **TLS Termination & Secrets:** Run behind a reverse proxy (`https://`) with rotated 32+ byte `JWT_SECRET_KEY` and valid Fernet `TOKEN_ENCRYPTION_KEY`. Keep `DEBUG=false` and `APP_ENV=production`.
2. **Scoped CORS Origins:** Set `CORS_ORIGINS` strictly to deployed frontend domains (`https://app.yourcompany.com`), never `*`.
3. **Trusted Proxy Headers:** If deploying behind a load balancer, restrict `X-Forwarded-For` trust at Nginx/ingress so clients cannot spoof rate-limit IPs.
