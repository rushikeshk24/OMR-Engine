# OrgMind — Organizational Memory & Reasoning Engine (v2)

**OrgMind** transforms scattered organizational communications (**Slack**, **Gmail**, **Google Drive**, **Google Meet / transcripts**) into a **searchable, permission-scoped, evidence-grounded decision memory**.

Every decision is extracted with verbatim citations anchored to original raw offsets, linked into a Neo4j causal/supersession graph, indexed into ChromaDB vectors with source ACLs enforced *before* any LLM prompt is constructed, and delivered through a role-aware React + TypeScript workspace UI.

---

## Key Architecture & Security Guarantees

- **Organization-First Ownership (`ADMIN` & `EMPLOYEE`):** Connectors belong to the **workspace**, not individual employees. Only `ADMIN` users manage sources, scopes, members, privacy retention, identity mapping, and review queues.
- **No Super-Reader Bypass:** `ADMIN` governs sources and members, but **cannot read private Slack channels, personal DMs/emails, or restricted Drive files** they are not permitted to access.
- **Retrieval-Time ACL Enforcement:** `backend/app/security/acl.py` compiles caller identity (`person_ids` + `group_ids` + `workspace_id`) into ChromaDB `$and`/`$or` filters, Neo4j Cypher predicates, and PostgreSQL/SQLite SQL predicates *before* context reaches any LLM.
- **Zero-Trust Citation Verification:** Every answer synthesized via `POST /ask` or SSE `POST /ask/stream` is checked claim-by-claim against cleaned/raw source spans (`CitationVerifierAgent`) before display.
- **Local-First AI or Hosted Models:** Defaults to local **Ollama** (`qwen2.5:1.5b` chat + `nomic-embed-text:latest` 768d embeddings) with zero paid keys required, alongside opt-in **Anthropic Claude**, **OpenAI GPT**, **Google Gemini**, and **Voyage** adapters configured per capability with zero silent fallback.
- **Note on Spec Evolution:** [`docs/orgmind_spec_updated.md`](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/orgmind_spec_updated.md) Section 18 supersedes the earlier Section 8 "Claude-only" assumption with this provider-neutral, Ollama-first architecture.

---

## System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend (React 18 + TypeScript + Vite + Tailwind + shadcn/ui)"]
        UI["Workspace UI (Admin & Employee Views)\nSSE Streaming · React Flow · Recharts"]
    end

    subgraph API["FastAPI Backend (Python 3.11) + Redis/Celery Workers"]
        Auth["Auth & RBAC\nJWT + token_version · Rate Limiter"]
        ACL["Central ACL Engine\nbackend/app/security/acl.py"]
        Sources["Org Connectors & Scopes\nSlack · Google DWD · Meet · Transcripts"]
        Ask["Ask, AI Registry & Impact APIs\nJSON + Non-blocking SSE + /ai/*"]
    end

    subgraph Pipeline["LangGraph Multi-Agent Pipeline (agents/)"]
        P1["Cleaner Agent\nPII Redaction + Offset Map"]
        P2["Classifier Agent\nDecision Relevance Gate"]
        P3["Extractor Agent\nStrict JSON + Verbatim Quotes"]
        P4["Reasoning Linker\nDedup · Supersedes · Conflicts · Review Queue"]
        P5["Graph Builder\nEntity & Causal Graph"]
        P6["Embedder Agent\n300-500t Chunks + ACL Metadata"]
        P1 --> P2 --> P3 --> P4
        P4 --> P5
        P4 --> P6
    end

    subgraph Stores["Hybrid Storage Layer"]
        PG[("PostgreSQL 16\nAlembic Migrations 0001-0012\nWorkspaces · ACL · Decisions · AI Settings · Audit")]
        Neo[("Neo4j 5\nDecision Graph & Impact Paths")]
        Chroma[("ChromaDB 1.5.9\nVersioned org_chunks_v1_* Collections")]
        Redis[("Redis 7\nCelery Broker · Rate Limits")]
    end

    subgraph LLMs["Configurable AI Providers"]
        Ollama["Local Ollama (Default)\nqwen2.5:1.5b · nomic-embed-text:latest (768d)"]
        Cloud["Hosted APIs (Opt-In, Encrypted Keys)\nAnthropic Claude · OpenAI GPT · Google Gemini · Voyage"]
    end

    UI <-->|REST + SSE / Vite Proxy or Nginx| API
    Auth --> PG
    Auth --> Redis
    Sources --> Pipeline
    Pipeline --> PG
    P5 --> Neo
    P6 --> Chroma
    Ask --> ACL
    ACL --> PG
    ACL --> Neo
    ACL --> Chroma
    Ask --> LLMs
    Pipeline --> LLMs
```

---

## Repository Structure

```text
OMR engine/
├── agents/                  # Pure multi-agent modules (Cleaner, Classifier, Extractor,
│                            # Linker, Graph Builder, Embedder, Orchestrator, Query Router,
│                            # Retrieval/Synthesis, Citation Verifier, Impact Analysis, ACL)
├── backend/
│   ├── alembic/             # Database migrations (0001 through 0012)
│   ├── app/
│   │   ├── ai/              # Unified ChatProvider / EmbeddingProvider registry & bridges
│   │   ├── core/            # Config, Fernet/JWT/bcrypt security, rate limiter, structlog
│   │   ├── db/              # PostgreSQL, Redis, Neo4j, ChromaDB clients
│   │   ├── models/          # SQLAlchemy ORM models
│   │   ├── routers/         # FastAPI endpoints (/auth, /members, /sources, /ask, /impact, ...)
│   │   ├── schemas/         # Strict Pydantic request/response contracts
│   │   ├── security/        # Central ACL enforcement (backend/app/security/acl.py)
│   │   ├── services/        # Business logic & orchestration adapters
│   │   └── tasks/           # Celery background tasks
│   ├── scripts/
│   │   ├── run_eval.py      # 50-thread golden eval harness (deterministic & Ollama) -> docs/eval-report.md
│   │   ├── verify_connectors.py # Non-destructive Slack/Google credential & webhook verifier
│   │   └── seed_demo.py     # Idempotent 1-org, 1-admin, 3-employee ACL demo seed
│   └── tests/               # Backend pytest suite (unit + integration + ACL matrix + offboarding)
├── connectors/              # Read-only Slack, Gmail, Drive, Google Workspace DWD, Transcripts
├── data/
│   ├── synthetic_generator.py
│   └── eval_golden_set.py   # 50 labelled threads + 20 ACL-aware queries
├── docs/                    # Spec v2, design v2, progress tracker, security review, eval & demo script
├── frontend/                # React + TypeScript + Vite + Tailwind + shadcn/ui + Vitest + Playwright
└── infra/                   # Dev & production Docker Compose + Nginx reverse proxy config
```

---

## Quick Start (Development)

### 1. Environment Setup

Copy the example environment file and configure secrets (never commit `.env`):

```powershell
Copy-Item .env.example .env
```

Key environment variables (see [.env.example](file:///C:/Users/EXPERT/Desktop/OMR%20engine/.env.example) for the complete list):

| Variable | Purpose | Default / Example |
|---|---|---|
| `DATABASE_URL` | PostgreSQL SQLAlchemy URI | `postgresql+psycopg://orgmind:...@localhost:5432/orgmind` |
| `REDIS_URL` / `CELERY_BROKER_URL` | Redis broker & rate-limit cache | `redis://localhost:6379/0` |
| `NEO4J_URI` / `NEO4J_USER` / `NEO4J_PASSWORD` | Neo4j Bolt connection | `bolt://localhost:7687` |
| `CHROMA_HOST` / `CHROMA_PORT` / `CHROMA_COLLECTION` | ChromaDB vector store | `localhost` / `8001` / `org_chunks` |
| `JWT_SECRET_KEY` | HS256 signing key (`>=32` random bytes in prod) | *(generate strong secret)* |
| `TOKEN_ENCRYPTION_KEY` | Fernet symmetric key for OAuth/SA secrets | *(generate Fernet key)* |
| `EXTRACTOR_PROVIDER` / `QUERY_ROUTER_PROVIDER` / `ANSWER_PROVIDER` / `CITATION_VERIFIER_PROVIDER` | AI reasoning provider (`ollama`, `anthropic`, `openai`, `gemini`) | `ollama` (`qwen2.5:1.5b`) |
| `EMBEDDING_PROVIDER` / `EMBEDDING_DIMENSIONS` | Embedding provider (`ollama` 768d / `openai` 1536d / `gemini` 768d / `voyage`) | `ollama` / `768` (`nomic-embed-text:latest`) |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` / `OLLAMA_EMBEDDING_MODEL` | Local Ollama endpoint & models | `http://host.docker.internal:11434`, `qwen2.5:1.5b`, `nomic-embed-text:latest` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | Optional server-side hosted AI keys (fallback if not saved in Admin UI) | *(empty in local Ollama mode)* |
| `SLACK_BOT_TOKEN` / `SLACK_SIGNING_SECRET` | Optional live Slack Events + Bot sync | *(empty in fake/demo mode)* |
| `GOOGLE_SERVICE_ACCOUNT_JSON` / `GOOGLE_CLIENT_ID` | Optional Google DWD or OAuth credentials | *(empty in fake/demo mode)* |

### 2. Start Infrastructure & Backend (Docker Compose)

```powershell
docker compose -f infra/docker-compose.yml up -d --build
```

Services started: `postgres` (`5432`), `redis` (`6379`), `neo4j` (`7474`/`7687`), `chromadb` (`8001`), `api` (`8000`), and Celery `worker`.

Check readiness:

```powershell
curl http://localhost:8000/health
```

### 3. Seed the Multi-User ACL Demo Workspace

Run from `backend/` (creates `Acme Corp`, 1 `ADMIN`, 3 `EMPLOYEE` users with distinct private channel/email/Drive ACLs, and mixed public/private decisions):

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\seed_demo.py
```

### 4. Start Frontend Dev Server

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. See [docs/demo-script.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/demo-script.md) for demo accounts and the 5-question walkthrough.

---

## Production Deployment

Production manifests live under `infra/`:

1. Copy `.env.prod.example` to `.env` and populate strong random values for `POSTGRES_PASSWORD`, `NEO4J_PASSWORD`, `JWT_SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, and `CORS_ORIGINS`.
2. Start the hardened stack (multi-worker Gunicorn/Uvicorn API, healthchecked Postgres/Redis/Neo4j/Chroma/Celery worker, and Nginx serving the built React SPA on port `80` with SSE buffering disabled):

```powershell
docker compose -f infra/docker-compose.prod.yml --env-file .env up -d --build
```

---

## AI Models Configuration (Local Ollama vs Hosted Providers)

### Local Ollama Development Setup (No Paid API Keys)
1. Install Ollama on your host and pull the two default models:
   ```powershell
   ollama pull qwen2.5:1.5b
   ollama pull nomic-embed-text:latest
   ```
2. Ensure Ollama listens locally (`127.0.0.1:11434` for native Python runs, or accessible via `http://host.docker.internal:11434` for Dockerized API/Celery workers).
3. Keep `EXTRACTOR_PROVIDER=ollama`, `QUERY_ROUTER_PROVIDER=ollama`, `ANSWER_PROVIDER=ollama`, `CITATION_VERIFIER_PROVIDER=ollama`, and `EMBEDDING_PROVIDER=ollama` in `.env`.
4. Vector indices isolate into versioned ChromaDB collections automatically (for example `org_chunks_v1_ollama_nomic_embed_text_768d`) so 768d local embeddings never mix with 1536d collections.

### Production Hosted Provider Setup (Admin Opt-In)
1. Ensure `TOKEN_ENCRYPTION_KEY` is set to a valid Fernet key in `.env`.
2. Sign in as a workspace `ADMIN` and open **Settings → AI Models** (`/settings/ai`).
3. Toggle **Hosted AI provider opt-in policy**, acknowledge the external data-transfer & billing disclosure, enter provider keys (`anthropic`, `openai`, or `gemini`) — encrypted server-side and masked (`****1234`) in all responses — and click **Test connection**.
4. Configure chat capabilities independently (`extraction`, `query_routing`, `answer_synthesis`, `citation_verification`) and choose an optional `employee_allow_list`.
5. When changing embedding models/dimensions, click **Migrate & re-index clean items** (`POST /ai/embeddings/reindex`) to build and verify the new versioned Chroma collection before atomic pointer switch.

### Connector Verification CLI
Run non-destructive connector checks (HMAC webhook check, SSRF guard, and live read-only credential status):
```powershell
cd backend
.\.venv\Scripts\python.exe scripts\verify_connectors.py
```
See [docs/connector-setup-runbook.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/connector-setup-runbook.md) for live Slack & Google Workspace DWD / OAuth configuration.

---

## Testing & Evaluation Commands

### Backend Lint & Full Test Suite
```powershell
cd backend
.\.venv\Scripts\ruff.exe check app tests scripts ..\agents ..\connectors ..\data
.\.venv\Scripts\pytest.exe -v
```

### Golden Evaluation Harness (50 Threads, 20 ACL Queries -> `docs/eval-report.md`)
```powershell
cd backend
.\.venv\Scripts\python.exe scripts\run_eval.py
# Or compare deterministic offline vs live local Ollama models:
.\.venv\Scripts\python.exe scripts\run_eval.py --provider both --ollama-url http://127.0.0.1:11434
```

### Frontend TypeScript, Build, Unit Tests & Playwright E2E
```powershell
cd frontend
npx tsc --noEmit
npm run build
npx vitest run
npx playwright test
```

---

## Documentation Index

- **Product & API Spec v2:** [docs/orgmind_spec_updated.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/orgmind_spec_updated.md)
- **Design System v2:** [docs/orgmind_design_updated.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/orgmind_design_updated.md)
- **Build Progress Tracker:** [docs/orgmind_progress_updated.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/orgmind_progress_updated.md)
- **Security Audit & Hardening:** [docs/security-review.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/security-review.md)
- **Golden Evaluation Report:** [docs/eval-report.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/eval-report.md)
- **Live Connector Setup Runbook:** [docs/connector-setup-runbook.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/connector-setup-runbook.md)
- **Live Demo Walkthrough:** [docs/demo-script.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/demo-script.md)
- **Codebase & Gap Audit:** [docs/code-map.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/code-map.md), [docs/gap-audit.md](file:///C:/Users/EXPERT/Desktop/OMR%20engine/docs/gap-audit.md)
