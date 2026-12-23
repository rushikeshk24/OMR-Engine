# spec.md --- OrgMind Technical Specification (v2: Organization-first, Admin/Employee)

## 1. Problem Statement

Build a multi-agent AI system that passively collects information from
company tools (emails, chats, documents, meetings), understands and
stores the **reasoning behind decisions** (not just what was decided),
and lets anyone in the organization ask plain-English questions such as
*"Why did we choose this vendor?"* or *"What breaks if we change this
feature?"* with answers that show **exactly where the information came
from**.

## 2. Goals / Non-goals

**Goals:** organization-level product; admin-managed connectors; passive
ingestion; decision + rationale extraction; knowledge graph + semantic
memory; cited Q&A; impact analysis; permission-aware answers; privacy
controls. **Non-goals (v1):** editing source tools, real-time voice
transcription, replacing a wiki, autonomous actions, more than two
roles, per-user source connections.

## 3. Core Principle (read this first)

> **Data belongs to the organization (workspace), not to the person who
> connected it.** **Ingestion** (whose accounts are read) is owned by
> the workspace and controlled by the Admin. **Access** (who may see an
> answer) is decided per user at query time using the ACL captured from
> the source tool.

## 4. Roles (v1: exactly two)

  -----------------------------------------------------------------------
  Capability              ADMIN                   EMPLOYEE
  ----------------------- ----------------------- -----------------------
  Create organization,    Yes                     No
  edit settings                                   

  Connect/disconnect      Yes                     No
  Slack, Gmail, Drive,                            
  Meet; choose scope                              

  Invite, deactivate,     Yes                     No
  remove employees;                               
  Members page                                    

  Privacy rules,          Yes                     No
  retention, PII toggles,                         
  audit log                                       

  Agents monitor, review  Yes                     No
  queue                                           
  (approve/edit/reject)                           

  Ask, browse decisions,  Yes (within ACL)        Yes (within ACL)
  graph, impact analysis                          

  Open citation / source  Yes (if ACL allows)     Yes (if ACL allows)
  inspector                                       

  Mark answer/decision    Yes                     Yes
  incorrect                                       
  -----------------------------------------------------------------------

**Admin is not a super-reader.** Admin follows the same ACL as everyone
for content. Admin only manages the system. Private email is visible to
admin only if admin is a participant. Mapping to existing code: existing
Admin/Editor/Viewer roles map to ADMIN, and EMPLOYEE (Viewer). Editor
remains reserved for future use.

## 5. End-to-End Flow

1.  **Admin signs up** and creates an Organization (name, domain such as
    `acme.com`) → `workspace_id` created, creator = ADMIN.
2.  **Admin connects sources** (org-level, tokens owned by workspace,
    encrypted):
    -   Slack: one app install, bot token for the whole workspace.
    -   Google (Gmail, Drive, Meet transcripts): Google Workspace admin
        consent via domain-wide delegation (service account).
    -   Fallback when no Google Workspace (demo / personal Gmail): admin
        performs standard OAuth for own account; synthetic data used for
        the rest.
    -   Admin selects scope: Slack channels, Gmail users/groups/labels,
        Drive folders; sets retention and PII rules.
3.  **Admin invites employees** (Members page: single email or CSV).
    Invite email with one-time link.
4.  **Employee accepts invite**, logs in with Google or Slack SSO (or
    email + password). Identity is matched by company email. Employee
    connects nothing.
5.  **Ingestion runs in background** (Collector → Cleaner/PII →
    Classifier → Extractor → Linker → Neo4j + ChromaDB). Every item
    stored with `workspace_id` and `access_scope`.
6.  **Employee asks a question.** Query Agent searches only own
    workspace, filtered by the caller's ACL, and returns an answer with
    verified citations. Restricted evidence is never shown.
7.  **Offboarding:** admin deactivates employee → access revoked
    immediately; already-ingested organizational knowledge is retained
    per retention policy.

## 6. Access Control (ACL)

### 6.1 Captured at ingestion

  -----------------------------------------------------------------------
  Source item                         `access_scope`
  ----------------------------------- -----------------------------------
  Public Slack channel message        `org` (everyone in workspace)

  Private Slack channel               member person ids of that channel

  Email thread                        sender + recipients (to/cc) person
                                      ids

  Drive file                          sharing list: people, groups, or
                                      `org` if shared domain-wide

  Meet transcript                     attendees (and organizer)
  -----------------------------------------------------------------------

`access_scope` =
`{visibility: "org"|"restricted", person_ids: [...], group_ids: [...]}`

### 6.2 Enforced at query time

Retrieval filter:
`workspace_id = caller.workspace AND (visibility = org OR caller.person_id IN person_ids OR caller.groups ∩ group_ids)`.
Applied to ChromaDB metadata filters, Neo4j traversals, Postgres listing
and impact analysis. Never post-filter after the LLM has seen data.

### 6.3 Decision visibility (strict mode, v1 default)

A decision is visible to a user only if the user can see **at least
one** of its evidence items. Evidence the user cannot see is hidden or
shown as "Restricted source". If no accessible evidence exists the
system answers: "No accessible information found."

### 6.4 Deduplication

Same item seen via multiple mailboxes is stored once
(`(workspace_id, source, source_id)` and `content_hash` unique).
`access_scope` becomes the **union** of all who can see it.

## 7. Identity Resolution

Table `person_identities`:
`(workspace_id, person_id, provider, external_id, email)`. One `Person`
per human per workspace, matched by lowercase company email across Slack
user id, Google subject id, and Meet participant email. Unmatched
external identities become `Person` with `status = external`.

## 8. Tech Stack

  -----------------------------------------------------------------------
  Layer                               Choice
  ----------------------------------- -----------------------------------
  Orchestration                       LangChain + LangGraph

  LLM                                 Ollama (default per §18); optional
                                      Anthropic Claude, OpenAI GPT,
                                      Google Gemini

  Graph DB                            Neo4j

  Vector DB                           ChromaDB (pinned 1.5.x)

  Connectors                          Slack API (Events + Web), Gmail
                                      API, Drive API, Meet/Calendar API

  Backend                             Python 3.11, FastAPI, Celery +
                                      Redis

  Relational                          PostgreSQL (+ Alembic)

  Frontend                            React + TypeScript + Tailwind,
                                      Zustand, React Query, SSE

  Infra                               Docker Compose; deploy
                                      Render/Railway/AWS
  -----------------------------------------------------------------------

## 9. Architecture

    Admin-connected sources (Slack bot, Google DWD, Meet transcripts, uploads)
            │ webhooks / polling (workspace-owned tokens)
            ▼
     Ingestion Queue (Redis/Celery)
            ▼
     [1] Collector ─► raw_items (+ access_scope, workspace_id)
     [2] Cleaner & PII ─► clean_items
     [3] Classifier ─► decision-relevant?
     [4] Extractor ─► DecisionCandidate
     [5] Reasoning Linker ─► Decision (supersession, conflicts)
     [6] Graph Builder ─► Neo4j   +  Embedder ─► ChromaDB
            ▼
     [7] Query Agent (ACL-filtered GraphRAG)
     [8] Citation Verifier
            ▼
     FastAPI (RBAC + ACL) ─► React frontend

## 10. Agents

Collector, Cleaner/PII, Classifier, Extractor, Reasoning Linker, Graph
Builder, Embedder, Query Agent, Citation Verifier, Impact Agent
(unchanged responsibilities; all now receive and propagate
`workspace_id` and `access_scope`).

## 11. Data Model

### 11.1 PostgreSQL (new / changed in v2)

  ------------------------------------------------------------------------------------------------------------------------
  Table                               Notes
  ----------------------------------- ------------------------------------------------------------------------------------
  `workspaces`                        add `domain`, `created_by`, `settings` JSON

  `memberships`                       `(workspace_id, user_id, role ADMIN|EMPLOYEE, status active|invited|deactivated)`

  `invitations`                       `(id, workspace_id, email, role, token_hash, expires_at, accepted_at, invited_by)`

  `person_identities`                 see section 7

  `source_connections`                `owner = workspace`, `auth_mode = org_delegated|admin_oauth|bot_token`, encrypted
                                      creds, `scope` JSON, status

  `raw_items`                         add `access_scope` JSONB

  `audit_log`                         who, action, target, time, ip (connects, invites, queries, role changes)
  ------------------------------------------------------------------------------------------------------------------------

Existing: `users`, `roles`, `sync_state`, `decisions`, `review_queue`,
`queries_log`, `feedback`.

### 11.2 Neo4j

Nodes: Person, Team, Decision, Feature, Project, Vendor, Document,
Message, Topic, Option. All nodes carry `workspace_id`; evidence nodes
(Message, Document) carry `access_scope`. Relations unchanged: MADE,
MEMBER_OF, ABOUT, SUPPORTED_BY, REJECTED, DEPENDS_ON, SUPERSEDES.

### 11.3 ChromaDB

Collection `org_chunks` (legacy 1536d) / versioned
`org_chunks_v1_<provider>_<model>_<dim>d` per §18.6 (default
`org_chunks_v1_ollama_nomic_embed_text_768d`), metadata:
`workspace_id, source, source_id, url, author, timestamp, visibility, person_ids, group_ids, decision_ids`.

### 11.4 Decision JSON

``` json
{"id":"dec_001","title":"...","summary":"...","rationale":["..."],
 "options_considered":[{"name":"Vendor Y","rejected_because":"..."}],
 "decided_by":["person_12"],"decided_at":"2026-03-12",
 "status":"active|superseded|disputed","confidence":0.86,
 "evidence":[{"source":"slack","source_id":"C123/169..","span":[120,260],"url":"...","access_scope":{}}]}
```

## 12. Functional Requirements

-   **FR1** Admin creates organization; creator becomes ADMIN.
-   **FR2** Admin connects Slack/Gmail/Drive/Meet at org level and
    selects scope.
-   **FR3** Admin invites employees (single/CSV); employees join via
    invite link and SSO.
-   **FR4** Identity resolution by company email across tools.
-   **FR5** Capture `access_scope` for every ingested item; union on
    dedupe.
-   **FR6** Incremental sync + backfill.
-   **FR7** Extract decisions with rationale, alternatives, owners,
    dates.
-   **FR8** Link evidence across tools; detect supersession and
    conflicts.
-   **FR9** Cited Q&A with streaming, reasoning chain, confidence.
-   **FR10** Every claim traces to a source span; unsupported claims
    removed.
-   **FR11** ACL-enforced retrieval for all endpoints (ask, decisions,
    graph, impact).
-   **FR12** Strict decision visibility.
-   **FR13** Impact analysis with risk scoring.
-   **FR14** Review queue (admin).
-   **FR15** Deactivate/remove employee with immediate access
    revocation.
-   **FR16** PII redaction, retention, audit log, deletion on
    disconnect.
-   **FR17** Meeting transcript upload (txt/vtt) and Meet transcripts
    via Drive.

## 13. Non-Functional Requirements

First token \< 3 s; full answer \< 12 s; ingestion ≥ 50 msg/s/worker;
citation precision ≥ 90%; extraction F1 ≥ 0.80; encryption in transit
and at rest; zero cross-workspace leakage (tested); zero ACL leakage
(tested); structured logs, tracing, per-agent metrics.

## 14. API

Existing (keep): `/auth/login`, `/auth/me`, `/sources`,
`/sources/{type}/connect`, `/sources/{id}/sync`,
`/sources/meetings/upload`, `/decisions`, `/decisions/{id}`,
`/review-queue`, `/graph/*`, `/impact`, `/ask`, `/ask/stream`,
`/agents/status`, `/pipeline/*`, `/ingestion/*`, `/cleaning/*`,
`/workspaces/*`, `/roles`.

New in v2: \| Method \| Path \| Role \| Purpose \|
\|---\|---\|---\|---\| \| POST \| `/auth/signup-org` \| public \| create
user + organization \| \| GET \| `/members` \| ADMIN \| list members and
invites \| \| POST \| `/members/invite` \| ADMIN \| invite one or many
(CSV) \| \| POST \| `/invitations/{token}/accept` \| public \| accept
invite, set up login \| \| PATCH \| `/members/{id}` \| ADMIN \| change
role / deactivate / reactivate \| \| DELETE \| `/members/{id}` \| ADMIN
\| remove member \| \| PUT \| `/sources/{id}/scope` \| ADMIN \|
channels, users/groups, labels, folders \| \| POST \|
`/sources/google/connect-org` \| ADMIN \| domain-wide delegation setup
\| \| GET \| `/identities` \| ADMIN \| identity mapping + unmatched \|
\| GET \| `/audit-log` \| ADMIN \| audit trail \| All source-management
and member endpoints require ADMIN; all read endpoints apply ACL.

## 15. Security & Privacy

Workspace-owned encrypted tokens (Fernet/KMS); read-only scopes; PII
redaction before LLM; strict workspace isolation; ACL enforced inside
retrieval; admin not a super-reader; audit log; retention and deletion;
invite tokens hashed, single-use, expiring; prompt-injection defence
(ingested text is data, never instructions); no training on customer
data.

## 16. Testing & Evaluation

pytest per agent; golden set of 50 labelled threads; **ACL test matrix**
(public/private/email/Drive/Meet ×
ADMIN/EMPLOYEE/non-member/other-workspace); invite and offboarding
tests; Playwright E2E for admin and employee journeys; metrics:
extraction F1, citation precision, faithfulness, latency.

## 17. Risks

  -----------------------------------------------------------------------
  Risk                                Mitigation
  ----------------------------------- -----------------------------------
  ACL leakage                         filter inside retrieval, test
                                      matrix, strict visibility

  No Google Workspace for demo        admin-OAuth fallback + synthetic
                                      data

  Hallucinated reasoning              Citation Verifier

  Noisy data                          classifier, thresholds, review
                                      queue

  Admin departure                     tokens owned by workspace; allow
                                      admin transfer

  API rate limits                     queues, backoff, incremental sync
  -----------------------------------------------------------------------

## 18. AI Provider and Model Configuration (Local-first, Provider-neutral)

### 18.1 Requirements

OrgMind supports local-first development and optional hosted
providers: - **Ollama** for local development and self-hosted
inference. - **Anthropic Claude**, **OpenAI GPT**, and **Google Gemini**
as optional hosted providers. - Additional providers can be added
through adapters without changing agent business logic.

This is a supported-provider registry, not a guarantee that every model
name or future version works automatically. The backend advertises only
models supported by installed adapters and configured/available in the
environment.

### 18.2 Development defaults

Use Ollama by default so development does not depend on paid API
credits: - Chat/reasoning: `qwen2.5:1.5b`. - Embeddings:
`nomic-embed-text:latest` (768 dimensions). - Dockerized backend
reaching Ollama on the Windows host:
`http://host.docker.internal:11434`.

Do not silently fall back to a paid provider if Ollama is unavailable.
Return a clear provider-unavailable error.

### 18.3 Capability-specific configuration

Configure these independently: 1. Decision extraction 2. Query intent
routing 3. Answer synthesis 4. Citation verification 5. Embeddings

The first four are chat/reasoning capabilities. Embeddings require an
embedding-compatible model. Do not use `qwen2.5:1.5b` as an embedding
model.

### 18.4 Organization policy and UI

Add an Admin-only `Settings → AI Models` screen: - List configured
providers, capabilities, supported models, and connection status. -
Configure provider/model independently for each capability. - Configure
and test the Ollama endpoint and model availability. - Configure
hosted-provider credentials securely on the server; never return keys to
browser clients. - Mark hosted providers as potentially billable and
require explicit Admin opt-in. - Set organization defaults and an
allow-list of models employees may select. - Optional employee-level
selection is limited to the allow-list; otherwise use organization
defaults. - Show the effective provider/model for each Ask/agent
operation without exposing secrets.

### 18.5 Backend design

Create a provider registry with metadata such as: `provider_id`,
`display_name`, `capabilities`, `supported_models`, `supports_json`,
`supports_streaming`, `requires_secret`, and `availability_status`.

Suggested API: \| Method \| Path \| Role \| Purpose \|
\|---\|---\|---\|---\| \| GET \| `/ai/providers` \| authenticated \|
List provider adapters and capabilities; redact secrets \| \| GET \|
`/ai/models` \| authenticated \| List supported models filtered by
capability and availability \| \| GET \| `/ai/settings` \| ADMIN \| Read
organization AI configuration (never return secret values) \| \| PUT \|
`/ai/settings` \| ADMIN \| Update defaults, per-capability selections,
and employee allow-list \| \| POST \| `/ai/providers/{provider}/test` \|
ADMIN \| Test configured provider connection \| \| POST \|
`/ai/embeddings/reindex` \| ADMIN \| Re-index clean items into a new
versioned Chroma collection \| \| GET \| `/ai/usage` \| ADMIN \|
Usage/latency/error metrics; cost only where reliable data exists \| \|
GET / PUT \| `/ai/preferences` \| authenticated \| Read/update caller
chat model within allow-list \|

Store API keys and provider secrets server-side using encrypted secret
storage or a deployment secret manager. Never put provider keys in Vite
`VITE_*` variables, frontend bundles, local storage, logs, or API
responses.

### 18.6 Embedding migration and data safety

Each embedding configuration must resolve to a distinct, versioned
Chroma collection, for example:
`org_chunks_v1_ollama_nomic_embed_text_768d`.

On model change: 1. Create a new versioned collection. 2. Re-embed
durable PostgreSQL clean items in batches. 3. Verify counts and
retrieval quality. 4. Switch the active collection only after
validation. 5. Retain the old collection until rollback is no longer
needed.

Never mix vectors from different models/dimensions. Never delete
raw/clean source records during embedding migration.

### 18.7 Security and failure behavior

-   Admin approves hosted providers that may receive organizational
    content.
-   Disclose when content will be sent to a hosted provider; Ollama may
    remain local/on-premises.
-   Enforce workspace isolation and source ACL before content reaches
    any model.
-   Preserve PII redaction, evidence anchoring, citation verification,
    and response validation.
-   No silent provider fallback or implicit paid usage.
-   Handle missing credentials, unsupported models, timeouts, rate
    limits, malformed output, and outages with typed errors and
    actionable UI messages.
-   Log provider/model identifiers and operational metrics, never
    credentials.

### 18.8 Acceptance criteria

-   Fresh developer setup runs all AI capabilities with Ollama and no
    paid API key.
-   Hosted providers remain optional until explicitly configured by an
    Admin.
-   Admin can select supported models independently for each capability.
-   Employee model selection, if enabled, is restricted to the
    Admin-approved allow-list.
-   UI shows actual configured/available models, not an unverified
    static list.
-   Provider outage never causes unannounced paid fallback.
-   Embedding changes use isolated collections and safe re-indexing.
-   Existing citation, ACL, RBAC, workspace isolation, and audit
    requirements remain intact.
