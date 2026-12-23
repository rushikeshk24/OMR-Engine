# OrgMind Code Map (`docs/code-map.md`)

Complete architectural inventory verified from repository source files (`backend/`, `agents/`, `connectors/`, `data/`, `frontend/`, `infra/`).

---

## 1. Repository Folder Tree (2 Levels)

```text
OMR engine/
├── agents/
│   ├── citation_verifier/   # Claim-evidence structural + semantic entailment verification
│   ├── classifier/          # Decision-relevance classifier (heuristic + LLM abstraction)
│   ├── cleaner/             # PII redaction, quote/signature stripping, raw offset map
│   ├── embedder/            # Token chunking + ChromaDB upserts + OpenAI/Voyage/Ollama/Test embeddings
│   ├── extractor/           # DecisionCandidate JSON extraction with verbatim evidence spans
│   ├── graph_builder/       # Neo4j Knowledge Graph builder + Neo4jGraphRepository
│   ├── impact_analysis/     # Multi-hop blast-radius traversal + 6-factor risk scoring
│   ├── linker/              # Clustering, duplicate merge, SUPERCEDES/CONFLICTS_WITH, ReviewQueue
│   ├── orchestrator/        # LangGraph StateGraph wiring + retries + Postgres checkpoints
│   ├── query_router/        # Intent classification (why/impact/who/when/history/ambiguous/unsupported)
│   └── retrieval/           # GraphRetriever, VectorRetriever, HybridRetriever, ContextBuilder, Synthesizer
├── backend/
│   ├── alembic/             # Migrations 0001 through 0012
│   ├── app/                 # FastAPI app, ai/, core, db, models, routers, schemas, security, services, tasks
│   ├── scripts/             # seed_demo.py, run_eval.py, verify_connectors.py
│   ├── security/            # Compatibility shim re-exporting app.security.acl
│   └── tests/               # Backend pytest suite
├── connectors/              # Read-only Slack, Gmail, Drive, Google Workspace DWD, .txt/.vtt parser
├── data/                    # synthetic_generator.py, eval_golden_set.py
├── docs/                    # orgmind_spec_updated.md, orgmind_design_updated.md, orgmind_progress_updated.md, audits & reports
├── frontend/
│   ├── src/                 # React 18 + TS pages, components (incl. ai/), api client, Zustand stores, Vitest unit tests
│   └── tests/               # Playwright E2E specs (orgmind.spec.ts, real-backend.spec.ts)
└── infra/                   # docker-compose.yml, docker-compose.prod.yml, nginx.prod.conf
```

---

## 2. Multi-Agent Modules (`agents/`)

Shared core utilities live in `agents/acl.py` (`AclUserContext`, `normalize_acl_scope`, `union_acl_scopes`, `acl_to_chroma_metadata`, `can_view_evidence`, `build_chroma_filter`, `build_cypher_acl_clause`, `can_view_decision_evidence`, `redact_decision_evidence`) and `agents/ollama.py` (`ollama_chat_json`, `ollama_chat_stream`, `check_ollama_health`).

| Agent Package | Core File | Main Class / Entrypoint | Inputs | Outputs | LLM / Embedding Provider |
|---|---|---|---|---|---|
| **Cleaner & PII** | [text_cleaner.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/cleaner/text_cleaner.py) | `CleanerAgent.clean_text(raw_text, author)` & `map_clean_span_to_raw(...)` | Raw message/doc text + author | `CleanerResult` (`cleaned_text`, `offset_map`, `clean_hash`, `redaction_summary`) | None (deterministic regex + signature/quote rules) |
| **Classifier** | [decision_classifier.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/classifier/decision_classifier.py) | `ClassifierAgent.classify(cleaned_text, channel_or_subject, source)` | Cleaned text + source metadata | `ClassificationOutput` (`is_decision_relevant`, `relevance_score`, `classification_label`, `reasoning`, `detected_signals`) | `HeuristicClassifierProvider` default; `BaseClassifierProvider` / `LLMClassifierProvider` abstraction |
| **Extractor** | [decision_extractor.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/extractor/decision_extractor.py) | `ExtractorAgent.extract(cleaned_text, offset_map, ...)` | Decision-relevant cleaned text + offset map + ACL | `ExtractionResult` (`DecisionCandidatePayload` + resolved cleaned/raw evidence spans) | `AnthropicExtractionProvider` (`claude-sonnet-4-20250514`), `OllamaExtractionProvider` (`qwen2.5:1.5b`), `DeterministicTestExtractorProvider` |
| **Reasoning Linker** | [reasoning_linker.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/linker/reasoning_linker.py) | `ReasoningLinkerAgent.link(...)` | `CandidateInput` list (entity/TF-IDF/time similarity) | `LinkingResult` (`CandidateCluster` list -> canonical `Decision`, `DecisionLink`, `ReviewQueueItem`) | None (deterministic TF-IDF + entity + cue similarity) |
| **Graph Builder** | [graph_builder.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/graph_builder/graph_builder.py) | `GraphBuilderAgent.build_plan(...)` + `Neo4jGraphRepository` | `DecisionGraphInput` + `DecisionLinkGraphInput` + `acl_scope` | `GraphPlan` -> idempotent Neo4j `MERGE` nodes/edges | None (parameterized Neo4j Cypher) |
| **Embedder** | [embedder.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/embedder/embedder.py) | `EmbedderAgent.embed_items(...)` + `chunker.chunk_clean_item(...)` | `CleanItemEmbedInput` (300–500t target chunks, 60t overlap) | `EmbedRunResult` upserted to ChromaDB with ACL metadata | `OpenAIEmbeddingProvider` (`1536d`), `VoyageEmbeddingProvider`, `OllamaEmbeddingProvider` (`nomic-embed-text:latest`, `768d`), `DeterministicTestEmbeddingProvider` |
| **Orchestrator** | [graph.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/orchestrator/graph.py) | `OrgMindPipelineOrchestrator.run(initial_state)` | `PipelineState` (`workspace_id`, `raw_item_ids`, `run_id`) | Stage transitions across `cleaner -> classifier -> extractor -> linker -> graph_builder -> embedder -> finalize` | Delegates via `StagePorts` to backend services; PostgreSQL checkpoints (`PostgresCheckpointSaver`) |
| **Query Router** | [query_router.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/query_router/query_router.py) | `QueryRouterAgent.route(query)` | Plain-English user question | `QueryRoutingPlan` (`intent`, `confidence`, `entities`, `required_retrieval_sources`, `reasoning_requirements`) | `AnthropicQueryRouterProvider`, `OllamaQueryRouterProvider`, `RuleBasedQueryRouterProvider` (opt-in), `DeterministicTestQueryRouterProvider` |
| **Retrieval & Synthesis** | [hybrid_retriever.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/retrieval/hybrid_retriever.py), [synthesizer.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/retrieval/synthesizer.py) | `HybridRetriever.retrieve(...)` & `AnswerSynthesizer` | `QueryRoutingPlan` + `workspace_id` + `AclUserContext` | `HybridRetrievalResult` -> `ContextBundle` -> `SynthesizedAnswer` (with `ClaimCitationLink`s) | `AnthropicAnswerProvider` / `AnthropicStreamingAnswerProvider`, `OllamaAnswerProvider` / `OllamaStreamingAnswerProvider`, `DeterministicTestAnswerProvider` |
| **Citation Verifier** | [citation_verifier.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/citation_verifier/citation_verifier.py) | `CitationVerifierAgent.verify_answer(...)` | `SynthesizedAnswer` + `ContextBundle` + DB snapshots | `AnswerVerificationResult` (`verified`, `partially_supported`, `unsupported`, `invalid_reference`, `unverifiable`) | `AnthropicSemanticVerifierProvider`, `OllamaSemanticVerifierProvider`, `DeterministicTestSemanticVerifierProvider` |
| **Impact Analysis** | [impact_analyzer.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/agents/impact_analysis/impact_analyzer.py) | `ImpactAnalyzerAgent.analyze(...)` | `workspace_id`, `entity_id`, `depth`, `user_acl` | `ImpactAnalysisResult` (affected items, hop paths, 6-factor `score`, `risk_level`) | None (ACL-filtered Neo4j Cypher traversal + deterministic scoring) |

---

## 3. FastAPI Endpoints (`backend/app/routers/`)

`create_app()` in [main.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/app/main.py) registers 19 routers (plus CORS from `CORS_ORIGINS`):

| Router File | Method & Path | Auth Guard / Role | Purpose |
|---|---|---|---|
| `health.py` | `GET /health` | Public | Postgres, Redis, Neo4j, ChromaDB readiness |
| `ai.py` | `GET /ai/providers`, `GET /ai/models`, `GET/PUT /ai/preferences` | `get_current_user` | Provider/model discovery & allow-list-scoped employee chat preference |
| `ai.py` | `GET/PUT /ai/settings`, `POST /ai/providers/{provider}/test`, `POST /ai/embeddings/reindex`, `GET /ai/usage` | `require_admin` | Workspace AI config, Fernet secret storage, rate-limited connectivity test, versioned Chroma re-indexing, usage metrics |
| `auth.py` | `POST /auth/login` | Public (rate limited) | Password auth returning JWT (`sub`, `workspace_id`, `role`, `token_version`) |
| `auth.py` | `POST /auth/signup-org` | Public (rate limited) | Create workspace (`domain`) + initial `ADMIN` user + membership |
| `auth.py` | `GET /auth/me` | `get_current_user` | Return authenticated user + `org_role` + `membership_status` |
| `members.py` | `GET /members` | `require_admin` | List active/deactivated memberships + invitations |
| `members.py` | `POST /members/invite` | `require_admin` (rate limited) | Single/multi JSON or CSV invite (hashed 7-day single-use token) |
| `members.py` | `PATCH /members/{member_id}` | `require_admin` | Change `ADMIN`/`EMPLOYEE` role, deactivate (`token_version++`), reactivate (last-admin guard) |
| `members.py` | `DELETE /members/{member_id}` | `require_admin` | Remove membership (last-admin guard) |
| `members.py` | `POST /invitations/{token}/accept` | Public (rate limited) | Verify hashed token, create user/membership, issue JWT |
| `identities.py` | `GET /identities`, `POST /identities/link` | `require_admin` | List matched/external `person_identities`; manually link external identity |
| `workspaces.py` | `GET /roles`, `GET /workspaces/me`, `GET /workspaces/members` | `get_current_user` | Legacy/shared workspace info & members read |
| `workspaces.py` | `PATCH /workspaces/me`, `POST /workspaces/members`, `PATCH /workspaces/members/{user_id}/role`, `GET /audit-log` | `require_admin` | Workspace privacy/retention settings, legacy member add/role, audit trail |
| `sources.py` | `GET /sources`, `GET /sources/slack/channels`, `POST /sources/google/connect-org`, `PUT /sources/{source_id}/scope`, `POST /sources/{source_type}/connect`, `POST /sources/meetings/upload`, `POST /sources/{source_id}/sync`, `DELETE /sources/{source_id}`, `POST /sources/{source_id}/disconnect` | `require_admin` | Workspace connector setup, DWD/bot/OAuth, scopes, transcript `.txt`/`.vtt` upload, Celery sync, disconnect retention/purge |
| `sources.py` | `GET/POST /sources/{source_type}/callback` | OAuth JWT state validation | Complete OAuth code/state CSRF check & Fernet encrypt token |
| `sources.py` | `POST /sources/slack/events` | HMAC-SHA256 `X-Slack-Signature` | Slack Events API webhook ingestion (`webhook_events` idempotency) |
| `ingestion.py` | `POST /ingestion/collect`, `POST /ingestion/collect/async`, `POST /ingestion/synthetic` | `require_admin` | Normalized item ingestion & synthetic data seeding |
| `ingestion.py` | `GET /ingestion/raw-items` | `get_current_user` + `sql_acl_predicate` | List ACL-filtered `raw_items` |
| `cleaning.py` | `POST /cleaning/run`, `POST /cleaning/run/async` | `require_admin` | Run PII redaction & offset cleaning |
| `cleaning.py` | `GET /cleaning/clean-items`, `GET /cleaning/clean-items/{id}`, `GET /cleaning/clean-items/{id}/resolve-span` | `get_current_user` + `sql_acl_predicate` | Inspect cleaned items & map cleaned spans back to raw offsets |
| `classification.py` | `POST /classification/run`, `POST /classification/run/async` | `require_admin` | Classify `clean_items` for decision relevance |
| `classification.py` | `GET /classification/results`, `GET /classification/results/{id}` | `get_current_user` + `sql_acl_predicate` | Read ACL-filtered classification outputs |
| `extraction.py` | `POST /extraction/run`, `POST /extraction/run/async` | `require_admin` | Extract `DecisionCandidate` JSON from relevant clean items |
| `extraction.py` | `GET /extraction/candidates`, `GET /extraction/candidates/{id}` | `get_current_user` + `sql_acl_predicate` | Read ACL-filtered decision candidates |
| `linking.py` | `POST /linking/run`, `POST /linking/run/async` | `require_admin` | Cluster candidates & generate `decisions`, `decision_links`, `review_queue` |
| `linking.py` | `GET /linking/links`, `GET /linking/links/{id}` | `get_current_user` | List workspace decision links |
| `decisions.py` | `GET /decisions`, `GET /decisions/{decision_id}` | `get_current_user` + `resolve_user_acl` | ACL-filtered decisions with strict visibility & `"Restricted source"` redaction |
| `decisions.py` | `PATCH /decisions/{decision_id}` | `require_admin` | Approve, edit, or reject decision & resolve `review_queue` |
| `decisions.py` | `GET /review-queue` | `get_current_user` | List workspace review queue items |
| `graph.py` | `POST /graph/build`, `POST /graph/build/async` | `require_admin` | Build Neo4j knowledge graph |
| `graph.py` | `GET /graph/nodes`, `GET /graph/relationships`, `GET /graph/decisions/{decision_id}`, `GET /graph/stats` | `get_current_user` + `resolve_user_acl` | ACL-filtered Neo4j reads & graph stats |
| `embedding.py` | `POST /embedding/run`, `POST /embedding/run/async`, `DELETE /embedding/sources/{source_id}` | `require_admin` | Embed chunks to ChromaDB or delete source chunks |
| `embedding.py` | `GET /embedding/stats` | `get_current_user` | ChromaDB collection stats |
| `pipeline.py` | `POST /pipeline/run`, `POST /pipeline/run/async`, `POST /pipeline/runs/{run_id}/resume` | `require_admin` | Execute or resume LangGraph orchestration |
| `pipeline.py` | `GET /pipeline/runs`, `GET /pipeline/runs/{run_id}`, `GET /agents/status` | `get_current_user` | View pipeline run history & agent health metrics |
| `query_router.py` | `POST /query/route` | `require_capability("ask_and_inspect")` | Classify query into intent + retrieval plan |
| `ask.py` | `POST /ask`, `POST /ask/stream` | `require_capability("ask_and_inspect")` + ACL | ACL-filtered GraphRAG synthesis + Citation Verifier (`JSON` or `SSE` stream) |
| `impact.py` | `POST /impact` | `require_capability("ask_and_inspect")` + ACL | ACL-filtered Neo4j blast-radius impact report & risk score |

---

## 4. Persistence Stores (`PostgreSQL`, `Neo4j`, `ChromaDB`)

### 4.1 PostgreSQL (`backend/app/models/`, Alembic `0001`–`0012`)
All 25 SQLAlchemy tables carry `workspace_id` FKs (`ON DELETE CASCADE`):
- `workspace.py`: `workspaces`, `roles`, `users`, `memberships`, `invitations`, `person_identities`
- `ingestion.py`: `connections`, `webhook_events`, `sync_state`, `raw_items` (`acl_scope` JSONB + `access_scope` JSONB), `clean_items` (`acl_scope` JSONB), `classification_results`
- `decision.py`: `decisions`, `review_queue`, `decision_candidates` (`acl_scope` JSONB), `decision_links`
- `governance.py`: `queries_log`, `audit_log`, `feedback`
- `pipeline.py`: `pipeline_runs`, `pipeline_checkpoints`
- `ai.py`: `workspace_ai_settings`, `workspace_ai_secrets`, `user_ai_preferences`, `ai_usage_logs`

### 4.2 Neo4j (`backend/app/db/neo4j_client.py`, `agents/graph_builder/`)
- **10 Node Labels** (each with unique `id` constraint and `workspace_id`): `Person`, `Team`, `Decision`, `Feature`, `Project`, `Vendor`, `Document`, `Message`, `Topic`, `Option`.
- **Evidence ACL Properties (`Message`, `Document`):** `visibility`, `person_ids`, `group_ids`.
- **8 Relationships:** `MADE`, `MEMBER_OF`, `ABOUT`, `SUPPORTED_BY`, `REJECTED`, `DEPENDS_ON`, `SUPERSEDES`, `CONFLICTS_WITH`.

### 4.3 ChromaDB (`backend/app/db/chroma_client.py`, `agents/embedder/chunker.py`)
- **Collection naming:** Default local-first collection is `org_chunks_v1_ollama_nomic_embed_text_768d`; any embedding change creates a distinct versioned collection via `resolve_chroma_collection_name()` (`org_chunks_v1_<provider>_<model>_<dim>d`) without mixing vectors or modifying legacy `org_chunks` (1536d).
- **Chunk Metadata Keys:** `workspace_id`, `clean_item_id`, `raw_item_id`, `source`, `source_id`, `url`, `author`, `timestamp`, `channel_or_subject`, `visibility`, `person_ids_json`, `person_id_<id>` (`True`), `group_ids_json`, `group_id_<id>` (`True`), `access_restricted`, `access_scope_json`, `decision_ids_json`, `decision_id_<id>` (`True`), `clean_start`, `clean_end`, `raw_start`, `raw_end`, `clean_hash`, `embedder_version`, `embedding_model`, `chunk_index`, `token_count`.

---

## 5. Frontend Architecture (`frontend/src/`)

- **Routes & Role Guards ([App.tsx](file:///c:/Users/EXPERT/Desktop/OMR%20engine/frontend/src/App.tsx), [navigation.ts](file:///c:/Users/EXPERT/Desktop/OMR%20engine/frontend/src/components/layout/navigation.ts)):**
  - **Public:** `/login` (`LoginPage`), `/signup-org` (`CreateOrganizationPage`), `/invitations/:token` & `/accept-invite` (`AcceptInvitePage`)
  - **Employee + Admin (`ShellRoute` + `ProtectedRoute`):** `/dashboard` (`DashboardPage`), `/ask` (`AskPage`), `/decisions` (`DecisionExplorerPage`), `/decisions/:id` (`DecisionDetailPage`), `/graph` (`KnowledgeGraphPage`), `/impact` (`ImpactAnalysisPage`), `/inspector` (`SourceInspectorPage`), `/settings` (`SettingsPrivacyPage`)
  - **Admin-Only (`requiredRole="ADMIN"`):** `/onboarding` (`OnboardingPage`), `/sources` (`SourcesPage`), `/members` (`MembersPage`), `/agents` (`AgentsMonitorPage`), `/review-queue` (`ReviewQueuePage`), `/privacy` (`PrivacyRetentionPage`), `/audit-log` (`AuditLogPage`), `/identities` (`IdentityMappingPage`), `/settings/ai` (`SettingsPrivacyPage` AI Models tab)
- **State Management:**
  - [authStore.ts](file:///c:/Users/EXPERT/Desktop/OMR%20engine/frontend/src/store/authStore.ts): Persisted JWT, `user`, `role` (`ADMIN` | `EMPLOYEE`), `membershipStatus`, capability helpers (`isAdmin`, `hasRole`, `hasCapability`).
  - [uiStore.ts](file:///c:/Users/EXPERT/Desktop/OMR%20engine/frontend/src/store/uiStore.ts): Persisted `theme`, `sidebarOpen`, `commandPaletteOpen`, `onboardingCompleted`, workspace `governance` cache.
  - React Query (`@tanstack/react-query`) via [client.ts](file:///c:/Users/EXPERT/Desktop/OMR%20engine/frontend/src/api/client.ts) for Axios REST + native `fetch` SSE streaming.

---

## 6. Run Commands, Environment Variables & Ports

| Service / Command | Default Port / Target | Purpose |
|---|---|---|
| `docker compose -f infra/docker-compose.yml up -d` | Postgres `5432`, Redis `6379`, Neo4j `7474`/`7687`, ChromaDB `8001`→`8000`, FastAPI `8000`, Celery worker | Full backend infrastructure stack |
| `cd backend; .\.venv\Scripts\python.exe scripts\seed_demo.py` | DB + Neo4j + ChromaDB | Idempotent `Acme Corp` v2 ACL demo seed |
| `cd frontend; npm run dev` | `http://localhost:5173` | Vite React dev server |
| `docker compose -f infra/docker-compose.prod.yml --env-file .env.prod up -d --build` | Nginx SPA + reverse proxy on `80` (`FRONTEND_PORT`) | Hardened multi-worker production stack |
| Tests: `pytest`, `ruff check`, `npx tsc --noEmit`, `npx vitest run`, `npx playwright test` | `127.0.0.1:4173` (Playwright Vite preview) | Backend + frontend verification |
