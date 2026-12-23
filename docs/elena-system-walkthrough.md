# OrgMind v2 — Working End-to-End Execution Guide for `elena@acmecorp.com`

This walkthrough is built specifically for **Elena Rostova (`elena@acmecorp.com` / `DemoAdmin!2026`, `ADMIN`)** in the seeded **`Acme Corp`** workspace (`domain: acmecorp.com`). Every screen, query, decision, identity, invitation, graph node, impact target, and pipeline run below uses data created by [seed_demo.py](file:///c:/Users/EXPERT/Desktop/OMR%20engine/backend/scripts/seed_demo.py).

---

## 0. Start Stack & Load Seed Data for Elena

1. Ensure Docker Desktop is running, then boot infrastructure and backend containers:
   ```powershell
   docker compose -f infra/docker-compose.yml up -d
   curl.exe -s http://localhost:8000/health
   ```
2. Run the enriched demo seed script (idempotent; populates SQL + Neo4j + ChromaDB):
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe scripts\seed_demo.py
   ```
   *(If external stores are not up yet during offline DB-only checks, add `--skip-external-stores`.)*
3. Start the React + Vite frontend:
   ```powershell
   cd frontend
   npm run dev
   ```
4. Open `http://localhost:5173/login` and sign in as:
   - **Email:** `elena@acmecorp.com`
   - **Password:** `DemoAdmin!2026`

---

## 1. What `seed_demo.py` Provisions for `elena@acmecorp.com`

| Resource | Seeded Records Visible / Managed by Elena |
|---|---|
| **Organization** | `Acme Corp` (`acmecorp.com`), `retention_days = 365`, `auto_redact_pii = True` |
| **Team Members (4 active)** | `elena@acmecorp.com` (`ADMIN`), `marcus@acmecorp.com` (`EMPLOYEE`), `priya@acmecorp.com` (`EMPLOYEE`), `david@acmecorp.com` (`EMPLOYEE`) |
| **Invitations (2)** | `jordan.lee@acmecorp.com` (`pending`, 7-day TTL) and `former.contractor@acmecorp.com` (`expired`) |
| **Identities (14)** | `12` matched (`slack`, `google`, `meet` across all 4 users) + `2` unmatched `external` identities (`devon.brooks@acmecorp.com` / `U_DEVON_BROOKS`, `advisor@vendorx-eval.io`) |
| **Workspace Connectors (4)** | `Slack` (`bot_token`), `Gmail` (`org_delegated`), `Google Drive` (`org_delegated`), `Google Meet` (`org_delegated`) — each with structured `scope` JSONB and `SyncState(status="completed")` |
| **Knowledge Items (16)** | `12` org-public items across Slack/Gmail/Drive/Meet + `4` restricted items (`#exec-compensation`, Confidential Vendor Z M&A, Restricted Checkout Failover Postmortem, Private Eng Leads Sync) |
| **Decisions & Review Queue** | `16` linked decisions (`active`, `superseded`, `disputed`, `DEPENDS_ON` / `SUPERSEDES` edges) + `>= 1` pending item in `review_queue` |
| **Pipeline & Audit** | `1` completed `PipelineRun` (`demo-seed-pipeline-run-v1`) with 6 stage timings + baseline `audit_log` trail (`source.connect`, `source.scope_update`, `member.invite`, `pipeline.completed`) |
| **Graph & Vectors** | Synced into **Neo4j** (`Person`, `Decision`, `Vendor`, `Option`, `Document`, `Message`, etc.) and **ChromaDB** (`org_chunks` / configured collection with ACL metadata) |

---

## 2. Feature-by-Feature Execution Checklist (`elena@acmecorp.com`)

### Step 1 — Admin Home & Setup Checklist (`/dashboard`, `/onboarding`)
- **Action:**
  1. Inspect `/dashboard` after login.
  2. Click into `/onboarding` (`SetupChecklist` / Onboarding Wizard) via URL if needed.
- **Test with Seed Data:**
  - Verify the **Admin Home** shows `4` connected workspace sources, active members (`4`), pending invitations (`2` total / `1` pending), pipeline status, and recent decisions.
  - Notice `Set up OrgMind` checklist evaluates live backend state (`Connect sources`, `Choose scope`, `Invite team`, `Set privacy rules`).
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 2 — Workspace Sources, Scope Modal & Transcript Upload (`/sources`)
- **Action:** Open **Sources** (`/sources`) from the sidebar.
- **Test with Seed Data:**
  1. Confirm all `4` connectors appear as **`connected`**: **Slack**, **Gmail**, **Google Drive**, **Google Meet**, showing `bot_token` / `org_delegated` modes and `4` items ingested each (and **zero** raw tokens returned in Network `GET /sources`).
  2. Click **Choose scope** (`PUT /sources/{id}/scope`) on **Slack** -> inspect seeded channels (`C04VENDOR`, `C04ARCH`, `C04CHECKOUT`), toggle **Exclude private** or add `#eng-incidents`, and save.
  3. Click **Upload transcript (.txt/.vtt)** -> upload a small `.txt` decision note (e.g. `2026-04-05 Decision: Switch staging Redis TTL to 7 days due to memory cap.`), then click **Run pipeline** to queue processing via Celery.
  4. Verify **Load demo items** does not duplicate existing seeded `16` items (`0` duplicates inserted / idempotent).
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 3 — Ask OrgMind (SSE Streaming + All 5 Intent Types) (`/ask`)
- **Action:** Open **Ask** (`/ask`) and run these exact queries against seeded data:
  1. **`WHY` (Vendor Selection):**
     > `Why did we choose Vendor X over Vendor Y?`
     - **Expected:** SSE stages stream (`routing` -> `retrieval` -> `synthesis` -> `verification`). Answer cites **Stripe Billing (Vendor X)** (`118ms p95` Frankfurt EU residency, idempotent usage webhooks, ~6 engineering weeks saved, `18%` discount) and rejected **Vendor Y** (12% lower base fees, lacked EU data residency until Q4) + in-house Kafka aggregator.
  2. **`IMPACT` (Blast Radius):**
     > `What breaks if we change the checkout feature?`
     - **Expected:** Grounds in **`RFC-042: Usage-Based Metering Architecture`** -> lists affected systems (`Billing Platform`, `Customer Portal`, `Invoice Export jobs`).
  3. **`WHO / WHEN` (Ownership & Timeline):**
     > `Who decided the pricing model and when?`
     - **Expected:** Grounds in `2026-03-10` Pricing Council email by **Marcus Vance** (`$29/seat + metered API events`), rejecting flat-tier pricing.
  4. **`HISTORY` (Reversals / Supersession):**
     > `Which decisions were later reversed?`
     - **Expected:** Surfaces **`ADR-021`** (`2026-03-25`, OpenFeature + LaunchDarkly SDKs) superseding `ADR-008`, and/or `RFC-055` superseding `RFC-042`.
  5. **Restricted Team Decisions (Elena IS permitted as participant):**
     > `What was decided in #exec-compensation regarding the Q3 Executive Bonus Pool and Vendor Z?`
     - **Expected:** Elena is a permitted member of `#exec-compensation` and Vendor Z thread -> receives verified answer citing **`1.25x` bonus pool cap** (rejected `1.5x`) and **`$4.2M` Vendor Z earn-out counter-offer** (rejected `$5.5M` buyout).
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 4 — Citation Traceability & Source Inspector (`/inspector`)
- **Action:** In any `/ask` answer above, click a verified citation chip (e.g. from `#vendor-eval` or `RFC-042`).
- **Test with Seed Data:**
  - Verify `/inspector` opens with both **Cleaned text** (PII redacted, e.g. `<[REDACTED_EMAIL]>`) and **Raw offset alignment**, plus `Author`, `Source`, `Channel/Subject`, and original source timestamp.
  - Test submitting feedback on a citation/decision (`Verify` / `Flag` control).
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 5 — Decision Explorer & Decision Detail (`/decisions`, `/decisions/:id`)
- **Action:** Open **Decisions** (`/decisions`).
- **Test with Seed Data:**
  1. Confirm `16` seeded decisions load across Slack, Gmail, Drive, and Meet.
  2. Filter by **Status**:
     - `active` -> shows Vendor X (Stripe Billing), Hybrid Pricing, ADR-019, ADR-021, RFC-055, `#exec-compensation`, Vendor Z, Checkout 250ms circuit-breaker.
     - `superseded` -> shows `RFC-042 — Usage-Based Metering Architecture`.
     - `disputed` -> shows `Engineering Leads mandated 90-day Fernet key rotation`.
  3. Toggle **Table** vs **Timeline** view, filter by **Source** (`slack`, `gmail`, `drive`, `meetings`/`meet`), and search `Stripe` or `ADR-021`.
  4. Click any decision row to open the drawer -> click **Open full detail** (`/decisions/:id`) to inspect `rationale`, `options_considered`, `dependencies`, `history`, and `evidence`.
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 6 — Knowledge Graph Explorer (`/graph`)
- **Action:** Open **Knowledge Graph** (`/graph`).
- **Test with Seed Data:**
  1. Confirm Neo4j graph stats and interactive canvas render Workspace nodes (`Person`, `Decision`, `Vendor`, `Option`, `Document`, `Feature`).
  2. Adjust **Depth** slider (`1` -> `2` -> `3`), toggle entity-type checkboxes (`Vendors`, `People`, `Decisions`), and click **List** vs **Graph** view.
  3. Click a node (e.g. `RFC-042` or `Vendor X` / `Stripe`) to inspect incoming/outgoing relationships (`MADE`, `ABOUT`, `SUPPORTED_BY`, `REJECTED`, `DEPENDS_ON`, `SUPERSEDES`).
  4. Optionally click **Rebuild Graph** to verify idempotent graph sync (node/edge counts remain stable without duplicates).
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 7 — Impact Analysis (`/impact`)
- **Action:** Open **Impact Analysis** (`/impact`).
- **Test with Seed Data:**
  1. Pick **`RFC-042 — Usage-Based Metering Architecture`** (or **`ADR-021`**) from the seeded decisions dropdown and run analysis at **Depth = 2**.
  2. Inspect risk score breakdown, hop distances, relationship paths, and affected decisions/teams/documents (`ADR-019`, `ADR-021`, `Checkout retry queue`, `RFC-055`).
  3. Click **Export CSV** to confirm downloaded report matches visible impacted items.
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 8 — Agents Monitor & Review Queue (`/agents`, `/review-queue`)
- **Action:**
  1. Open **Agents** (`/agents`).
  2. Open **Review Queue** (`/review-queue`).
- **Test with Seed Data:**
  - On `/agents`: confirm all 7 agent cards (`Cleaner & PII Agent`, `Classifier Agent`, `Decision Extractor`, `Reasoning Linker`, `Graph Builder (Neo4j)`, `Embedder (ChromaDB)`, `LangGraph Orchestrator`) show availability/latency and the seeded completed **`PipelineRun`** (`seed` trigger mode) plus audit activity logs.
  - On `/review-queue`: confirm the sidebar badge reflects pending review item(s) (`>= 1` seeded item) -> review it and test **Approve** (transitions status to `active` and clears/updates queue badge).
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 9 — Members, Invitations & Last-Admin Guard (`/members`)
- **Action:** Open **Members** (`/members`).
- **Test with Seed Data:**
  1. On **All / Active** tabs: confirm `4` active members (`Elena Rostova [ADMIN]`, `Marcus Vance [EMPLOYEE]`, `Priya Nair [EMPLOYEE]`, `David Chen [EMPLOYEE]`).
  2. On **Invited** tab: confirm seeded invitations `jordan.lee@acmecorp.com` (`pending`) and `former.contractor@acmecorp.com` (`expired`).
  3. Click **Invite Members**, add `test.hire@acmecorp.com` (`EMPLOYEE`) -> submit -> check backend container/console logs (`EMAIL_PROVIDER=console`) for the `/invitations/<token>` URL.
  4. Verify **Last-Admin Protection**: confirm Elena cannot demote, deactivate, or delete herself while she is the sole active `ADMIN`.
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 10 — Identity Mapping (`/identities`)
- **Action:** Open **Identity Mapping** (`/identities`).
- **Test with Seed Data:**
  1. Under **Matched** tab: verify `12` correlated identities across `slack`, `google`, and `meet` for Elena, Marcus, Priya, and David.
  2. Switch to **External** tab: verify the `2` seeded unmatched identities:
     - `Devon Brooks` (`devon.brooks@acmecorp.com` / Slack `U_DEVON_BROOKS`)
     - `Vendor X Solutions Architect` (`advisor@vendorx-eval.io` / Meet)
  3. Click **Link** on `Devon Brooks` (link to an existing workspace user or enter email) -> verify status updates from `external` to `matched` and creates an audit entry.
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 11 — Privacy & Retention, Audit Log & Profile Settings (`/privacy`, `/audit-log`, `/settings`)
- **Action:** Visit `/privacy`, `/audit-log`, and `/settings`.
- **Test with Seed Data:**
  1. On `/privacy`: verify `retention_days = 365`, `auto_redact_pii = ON`, and the **"Who can see what"** table showing Slack/Gmail/Drive/Meet ACL rules. Change retention temporarily (e.g. `365` -> `180` -> `365`) and refresh to verify persistence.
  2. On `/audit-log`: verify baseline seeded events (`source.connect`, `source.scope_update`, `member.invite`, `pipeline.completed`) plus new events generated during Steps 2–11 (`auth.login`, `workspace.update`, `identity.link`, etc.). Click **Export CSV** to verify CSV export works cleanly and contains zero secrets.
  3. On `/settings`: verify Elena's profile and workspace governance summary render accurately.
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**

---

### Step 12 — Quick ACL Contrast Check (Same Workspace, Different Employee View)
*(Optional verification showing Elena's org data isolates cleanly per employee)*
1. Log out of `elena@acmecorp.com`.
2. Log in as **Priya Nair (`priya@acmecorp.com` / `DemoPriya!2026`)**.
3. Run the `#exec-compensation` / `Vendor Z` query from Step 3.5 -> verify Priya receives **`"No accessible information found."`** with **`"Request access from admin"`** instead of Elena's/David's private compensation & M&A answers, and confirm Admin sidebar items (`Sources`, `Members`, `Privacy & Retention`, `Audit Log`, `Identity Mapping`) are hidden (`403` if visited directly).
- **Status:** `[ ] PASS`  `[ ] FAIL` — **Observed Result:**
