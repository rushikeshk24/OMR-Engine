# spec.md — OrgMind Technical Specification

## 1. Problem Statement
Build a multi-agent AI system that passively collects information from company tools (emails, chats, documents, meetings), understands and stores the **reasoning behind decisions** (not just what was decided), and lets anyone ask plain-English questions such as *"Why did we choose this vendor?"* or *"What breaks if we change this feature?"* with answers that show **exactly where the information came from**.

## 2. Goals / Non-goals
**Goals:** passive ingestion; decision + rationale extraction; knowledge graph + semantic memory; cited Q&A; impact analysis; privacy controls.
**Non-goals (v1):** editing source tools, real-time voice transcription, replacing a wiki, autonomous actions on behalf of users.

## 3. Tech Stack
| Layer | Choice |
|---|---|
| Orchestration | LangChain + LangGraph (multi-agent state machine) |
| LLM | Claude (reasoning/extraction), small model for classification |
| Graph DB | Neo4j |
| Vector DB | ChromaDB |
| Connectors | Slack API (Events + Web), Gmail API (OAuth2), Google Drive API |
| Backend | Python 3.11, FastAPI, Celery + Redis (queues) |
| Relational | PostgreSQL (users, workspaces, audit, sync state) |
| Frontend | React + TypeScript + Tailwind |
| Infra | Docker Compose; optional deploy on Render/Railway/AWS |

## 4. Architecture
```
Connectors (Slack, Gmail, Drive, Meetings)
        │  webhooks / polling
        ▼
 Ingestion Queue (Redis/Celery)
        ▼
 [1] Collector Agent ─► raw_items (Postgres + object store)
        ▼
 [2] Cleaner & PII Agent ─► redacted text
        ▼
 [3] Classifier Agent ─► is_decision_relevant?
        ▼
 [4] Extractor Agent ─► Decision{title, rationale, options, owner, date}
        ▼
 [5] Reasoning Linker Agent ─► links threads/emails/docs about same decision
        ▼
 [6] Graph Builder Agent ─► Neo4j (nodes+edges)   +   Embedder ─► ChromaDB
        ▼
 [7] Query Agent (GraphRAG: vector + Cypher) ─► answer draft
        ▼
 [8] Citation Verifier Agent ─► verifies each claim against source spans
        ▼
 API (FastAPI) ─► Frontend
```

## 5. Agents
| Agent | Responsibility | Input → Output |
|---|---|---|
| Collector | Pull/receive messages, mails, docs | API event → RawItem |
| Cleaner/PII | Strip signatures, quotes, redact PII | RawItem → CleanItem |
| Classifier | Detect decision-bearing content | CleanItem → score |
| Extractor | Structured decision extraction (JSON schema) | CleanItem → DecisionCandidate |
| Reasoning Linker | Cluster related items, merge into one decision, detect supersession/conflict | candidates → Decision |
| Graph Builder | Upsert entities and relations | Decision → Neo4j |
| Embedder | Chunk + embed with metadata | CleanItem → Chroma |
| Query Agent | Route question (why / impact / who / when), retrieve, synthesize | question → draft answer |
| Citation Verifier | Check every sentence is supported by a cited span; drop unsupported | draft → final answer |
| Impact Agent | Traverse dependency edges, score risk | entity → impact report |

## 6. Data Model
### 6.1 Neo4j
Nodes: `Person`, `Decision`, `Feature`, `Project`, `Vendor`, `Document`, `Message`, `Topic`, `Team`.
Relations: `(Person)-[:MADE]->(Decision)`, `(Decision)-[:ABOUT]->(Feature|Vendor|Project)`, `(Decision)-[:SUPPORTED_BY]->(Message|Document)`, `(Decision)-[:REJECTED]->(Option)`, `(Decision)-[:DEPENDS_ON]->(Decision|Feature)`, `(Decision)-[:SUPERSEDES]->(Decision)`, `(Person)-[:MEMBER_OF]->(Team)`.

### 6.2 ChromaDB
Collection `org_chunks`: `id`, `text`, `embedding`, metadata `{source, source_id, url, author, timestamp, channel/subject, workspace_id, decision_ids[]}`.

### 6.3 PostgreSQL tables
`workspaces`, `users`, `roles`, `connections`, `sync_state`, `raw_items`, `decisions` (mirror for fast listing), `review_queue`, `queries_log`, `audit_log`, `feedback`.

### 6.4 Decision JSON schema
```json
{
  "id": "dec_001",
  "title": "Choose Vendor X for payments",
  "summary": "...",
  "rationale": ["Lower fees", "Better API", "..."],
  "options_considered": [{"name":"Vendor Y","rejected_because":"..."}],
  "decided_by": ["person_12"],
  "decided_at": "2026-03-12",
  "status": "active|superseded|disputed",
  "confidence": 0.86,
  "evidence": [{"source":"slack","source_id":"C123/169..","span":[120,260],"url":"..."}]
}
```

## 7. Functional Requirements
- **FR1** Connect Slack, Gmail, Drive via OAuth with read-only scopes; select channels/labels.
- **FR2** Incremental sync (webhooks for Slack, history API for Gmail) and backfill.
- **FR3** Extract decisions with rationale, alternatives, owners, dates.
- **FR4** Link evidence across tools into a single decision record.
- **FR5** Natural-language Q&A with streaming answer, reasoning chain, citation chips.
- **FR6** Every claim must trace to a source span; unsupported claims are removed.
- **FR7** Impact analysis: traverse dependencies to list affected decisions/teams/docs with risk score.
- **FR8** Decision explorer with filters, timeline, status, history.
- **FR9** Knowledge graph visualization.
- **FR10** Review queue for low-confidence decisions (approve/edit/reject); feedback improves ranking.
- **FR11** Conflict/supersession detection.
- **FR12** Role-based access; answers respect source permissions (users only see what they could see in source tool).
- **FR13** PII redaction, retention policy, audit log, data deletion on disconnect.

## 8. Non-Functional Requirements
- Answer latency: first token < 3s, full answer < 12s.
- Ingestion throughput: ≥ 50 messages/sec per worker.
- Citation precision target ≥ 90% (verified by eval set).
- Availability 99% (demo/prototype), encryption at rest and in transit.
- Observability: structured logs, per-agent metrics, LangSmith/Langfuse tracing.

## 9. API (FastAPI)
| Method | Path | Purpose |
|---|---|---|
| POST | `/auth/login` | login |
| GET | `/sources` | list connectors |
| POST | `/sources/{type}/connect` | start OAuth |
| POST | `/sources/{id}/sync` | trigger sync |
| GET | `/decisions` | list/filter |
| GET | `/decisions/{id}` | detail with evidence |
| PATCH | `/decisions/{id}` | edit/approve |
| POST | `/ask` | question → SSE stream (answer, chain, citations) |
| GET | `/graph?center=&depth=` | subgraph |
| POST | `/impact` | `{entity_id}` → impact report |
| GET | `/agents/status` | pipeline metrics |
| GET | `/review-queue` | pending items |
| POST | `/feedback` | mark answer/decision incorrect |

## 10. Query Flow (example: "Why did we choose Vendor X?")
1. Router classifies intent = `WHY_DECISION`, entity = Vendor X.
2. Cypher: fetch Decision nodes `ABOUT` Vendor X + `REJECTED` options + `SUPPORTED_BY` evidence.
3. Chroma: top-k chunks filtered by `decision_ids`.
4. LLM synthesizes answer + reasoning chain with numbered citations.
5. Verifier checks each sentence ↔ span; removes/flags unsupported.
6. Stream result with confidence.

## 11. Security & Privacy
OAuth read-only scopes; tokens encrypted (KMS/Fernet); PII redaction before LLM; per-workspace isolation; ACL-aware retrieval; audit log of every query; configurable retention; right-to-delete; no training on customer data.

## 12. Testing & Evaluation
- Unit tests for each agent (pytest) with fixtures.
- Golden dataset: 50 synthetic Slack threads + emails with labeled decisions.
- Metrics: extraction F1, citation precision/recall, answer faithfulness, latency.
- E2E: Playwright for frontend flows.

## 13. Milestones
1. Foundations & data model
2. Slack + Gmail ingestion
3. Extraction + graph/vector storage
4. Query agent + citations
5. Frontend (Stitch → React)
6. Impact analysis + graph UI
7. Privacy, eval, polish, demo

## 14. Risks
| Risk | Mitigation |
|---|---|
| Hallucinated reasoning | Citation Verifier, drop unsupported claims |
| Noisy chat data | Classifier + confidence threshold + review queue |
| Privacy concerns | PII redaction, ACL-aware retrieval, opt-in channels |
| API rate limits | Queue, backoff, incremental sync |
| Demo data scarcity | Synthetic dataset generator |
