# OrgMind v2 Live Demo Script

This script walks through the 5 canonical demonstration questions from `docs/orgmind_progress_updated.md`, showcasing **organization-owned ingestion**, **GraphRAG + Citation Verification**, **Blast-Radius Impact Analysis**, **Supersession History**, and **ACL-enforced multi-user answers**.

---

## 1. Prerequisites & Demo Seed

Seed a clean database with `Acme Corp`, 1 Admin, 3 Employees, and 16 mixed public/private organizational items:

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\seed_demo.py
```

### Seeded Accounts

| Persona | Email | Password | Role | Permitted Private Sources |
|---|---|---|---|---|
| **Elena Rostova** | `elena@acmecorp.com` | `DemoAdmin!2026` | `ADMIN` | `#exec-compensation`, Vendor Z M&A, `eng-checkout`, `eng-leads`, `sec-ops@acmecorp.com` *(Admin is NOT a super-reader on unshared sources)* |
| **Marcus Vance** | `marcus@acmecorp.com` | `DemoMarcus!2026` | `EMPLOYEE` | Public org data + Private Eng Leads Sync (`90-day Fernet rotation`) |
| **Priya Nair** | `priya@acmecorp.com` | `DemoPriya!2026` | `EMPLOYEE` | Public org data + Restricted Checkout Failover Postmortem (`250ms circuit-breaker`) |
| **David Chen** | `david@acmecorp.com` | `DemoDavid!2026` | `EMPLOYEE` | Public org data + `#exec-compensation` (`1.25x bonus cap`) + Confidential Vendor Z M&A (`$4.2M earn-out`) |

---

## 2. Admin Governance Walkthrough (2 Minutes)

1. Sign in as **Elena (`elena@acmecorp.com`)** at `/login`.
2. Show the **Admin Home** setup checklist and navigate to **Sources (`/sources`)**:
   - Point out workspace-owned connectors (`Slack`, `Gmail`, `Google Drive`, `Google Meet`) with read-only OAuth scopes and Fernet-encrypted credentials (tokens never returned in UI or API).
   - Open **Manage scope** to demonstrate explicit channel/folder/user boundaries.
3. Show **Members (`/members`)** and **Privacy & Retention (`/privacy`)**:
   - Highlight the `"Who can see what"` ACL matrix confirming Admins govern sources without bypassing content permissions.
   - Show **Audit Log (`/audit-log`)** and **Identity Mapping (`/identities`)** linking Slack, Google, and Meet emails.

---

## 3. The 5 Demo Questions (Ask, Decisions, Graph, Impact)

Sign in as **Priya (`priya@acmecorp.com`)** or **Marcus (`marcus@acmecorp.com`)** — notice Admin sidebar items (`Sources`, `Members`, `Privacy`, `Audit Log`, `Identity`) are completely hidden from Employees, and navigating directly to `/members` renders an `HTTP 403 Access restricted` guard.

### Question 1 — Decision Rationale & Rejected Alternatives (`WHY`)
> **"Why did we choose Vendor X over Vendor Y?"**

- **Where:** Ask (`/ask`)
- **What happens:**
  1. SSE streams real pipeline stages (`routing` -> `retrieval` -> `synthesis` -> `verification`).
  2. Verified answer highlights **Stripe Billing (Vendor X)**: supports idempotent usage webhooks, `118ms p95` in Frankfurt EU data residency, saves ~6 engineering weeks; contracted at an `18%` volume discount.
  3. Rejected alternative shown cleanly: **Vendor Y** (12% lower base fees, but lacked EU data residency until Q4) and in-house Kafka billing aggregator.
  4. Click any citation chip -> opens **Source Inspector** highlighting exact cleaned & raw character offsets across Slack `#vendor-eval` and Gmail.

### Question 2 — Dependency Blast Radius (`IMPACT`)
> **"What breaks if we change the checkout feature?"**

- **Where:** Ask (`/ask`) or **Impact Analysis (`/impact`)**
- **What happens:**
  - Traces `RFC-042: Usage-Based Metering & Checkout Integration` in Neo4j.
  - Displays affected systems (`Billing Platform`, `Customer Portal`, `Invoice Export jobs`), hop distances, relationship paths, and transparent risk score breakdown.

### Question 3 — Ownership & Timeline (`WHO / WHEN`)
> **"Who decided the pricing model and when?"**

- **Where:** Ask (`/ask`) or **Decision Explorer (`/decisions`)**
- **What happens:**
  - Grounds answer in the `2026-03-10` Pricing Council email from **Marcus Vance** (`Finance and Product approved a hybrid pricing model ($29/seat + metered API events)`), rejecting pure flat-tier pricing.

### Question 4 — Decision Evolution & Reversals (`HISTORY`)
> **"Which decisions were later reversed?"**

- **Where:** Ask (`/ask`) -> **Decision Detail** / **Knowledge Graph (`/graph`)**
- **What happens:**
  - Surfaces **`ADR-021: Reversing In-House Feature Flags in Favor of OpenFeature`** (`2026-03-25`), showing its `SUPERSEDES` edge over **`ADR-008`** after two P1 canary rollout incidents.

### Question 5 — Multi-User ACL Isolation (Same Question, Different Answers)
> **"What was decided in `#exec-compensation` regarding the Q3 Executive Bonus Pool and Vendor Z?"**

1. **Test as Employee A — David (`david@acmecorp.com`):**
   - Ask the question in `/ask` (or inspect **Decisions `/decisions`**).
   - **Result:** Returns the verified answer citing `#exec-compensation` (`1.25x` bonus pool multiplier cap over `1.5x`) and Vendor Z confidential term sheet (`$4.2M` earn-out counter-offer over `$5.5M` buyout).
2. **Test as Employee B — Priya (`priya@acmecorp.com`) or Marcus (`marcus@acmecorp.com`):**
   - Log out and sign in as `priya@acmecorp.com` (`DemoPriya!2026`), then run the **exact same question**.
   - **Result:** ChromaDB `$and`/`$or` + Neo4j Cypher + SQL ACL filters block `#exec-compensation` and Vendor Z **before** any text reaches the LLM prompt.
   - `/ask` displays `"No accessible information found."` with `"Request access from admin"` and zero restricted titles or snippets. On any partially shared decision in `/decisions`, hidden evidence renders strictly as a **`Restricted source`** chip.

---

## 4. Live Offboarding Check (Optional Closing)

1. As **Elena (`ADMIN`)**, go to `/members` and **Deactivate** Priya.
2. Any open browser tab / existing JWT belonging to Priya immediately receives `HTTP 401` on API & SSE `/ask/stream` calls, while organizational decisions authored by Priya remain preserved for the team.
