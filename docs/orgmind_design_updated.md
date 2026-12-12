# design.md --- OrgMind Design System & UX (v2: Organization-first, Admin/Employee)

## 1. Product Summary

OrgMind is an organization-level AI memory. An **Admin** creates the
organization, connects company Slack, Gmail, Drive and Meet, and invites
**Employees**. The system extracts decisions and their reasoning; every
employee can ask plain-English questions and gets cited answers limited
to what they are allowed to see.

## 2. Design Principles

1.  **Trust through provenance** --- citations always visible.
2.  **Reasoning over facts** --- context → options → trade-offs →
    decision.
3.  **Admin sets up, employees just ask** --- employees never see a
    connect screen.
4.  **Permission-aware by design** --- restricted evidence is shown as
    "Restricted source", never leaked.
5.  **Calm density** --- enterprise clarity, no clutter.
6.  **Explainable AI** --- confidence badges, agent logs, "mark as
    incorrect".

## 3. Roles and Personas

  -----------------------------------------------------------------------
  Role                    Persona                 Goal
  ----------------------- ----------------------- -----------------------
  ADMIN                   IT/ops lead, founder    Create org, connect
                                                  sources, add people,
                                                  control privacy,
                                                  monitor pipeline

  EMPLOYEE                New hire, PM, engineer  Ask "why", browse
                                                  decisions, check impact
  -----------------------------------------------------------------------

## 4. Visual Language

-   **Colors:** Primary teal `#0E7C86`; Accent coral `#FF4D6D`;
    Background `#F4F7FB`; Surface `#FFFFFF`; Text `#1E293B`; Muted
    `#64748B`.
-   **Status:** Verified `#16A34A`, Needs review `#F59E0B`,
    Conflict/Restricted `#DC2626`.
-   **Source chips:** Slack `#611F69`, Gmail `#D93025`, Docs/Drive
    `#1A73E8`, Meet `#F97316`.
-   **Role badges:** Admin = coral outline, Employee = teal outline.
-   **Typography:** Inter. H1 28 semibold, H2 20 semibold, body 15,
    caption 12, citations monospace 12.
-   **Radius/elevation:** 12px cards, 8px inputs,
    `0 1px 3px rgba(15,23,42,.08)`.
-   **Spacing:** 4px grid.
-   **Dark mode:** bg `#0F172A`, surface `#1E293B`, text `#E2E8F0`.

## 5. Information Architecture (role-based navigation)

    PUBLIC:     Login · Create Organization (admin signup) · Accept Invite

    EMPLOYEE:   Home · Ask · Decisions (+ detail) · Knowledge Graph · Impact Analysis · Profile

    ADMIN:      everything an Employee has, plus
                Sources (connect + scope) · Members (invite/roles) ·
                Agents monitor · Review queue · Privacy & Retention · Audit log · Org settings

Employees must not see Admin menu items at all (hidden, and API enforces
403).

## 6. Screen Inventory

**Public** 1. Login (split layout, SSO buttons) 2. Create Organization
(admin signup: name, domain, admin account) 3. Accept Invite (set name,
SSO or password, joins org)

**Admin only** 4. Admin setup checklist (wizard: Connect sources →
Choose scope → Invite team → Set privacy) 5. Sources (cards: Slack,
Gmail, Drive, Meet; status, last sync, items) + connect flow 6. Source
scope modal (channels, users/groups, labels, folders; "exclude private"
switch) 7. Members (table: name, email, role, status, last active;
Invite button; CSV import; deactivate/remove) 8. Invite modal (emails or
CSV, role fixed to Employee by default) 9. Agents monitor 10. Review
queue 11. Privacy & retention (PII toggles, retention period, deletion
rules) 12. Audit log 13. Identity mapping (matched and unmatched
external identities)

**Everyone** 14. Home dashboard (admin variant has setup/health cards;
employee variant has recent decisions and suggested questions) 15. Ask
(answer, reasoning chain, confidence, citations, sources panel) 16.
Decisions explorer + Decision detail (tabs: Overview, Reasoning,
Evidence, Dependencies, History) 17. Knowledge Graph 18. Impact Analysis
19. Source Inspector (raw item beside extracted structure) 20. Profile /
notifications 21. Mobile variants of Ask, Home, Decision detail

## 7. Key Components

-   **CitationChip** `[n] Source · Channel/Subject · Date`; hover
    snippet; click opens inspector.
-   **RestrictedChip** greyed lock icon "Restricted source" (no
    content).
-   **ConfidenceBadge**, **ReasoningChain**, **DecisionCard**,
    **ImpactBadge**, **AgentNode**, **GraphNode**.
-   **RoleBadge** (Admin / Employee).
-   **MemberRow** avatar, email, role, status (Active / Invited /
    Deactivated), row menu.
-   **ConnectorCard** logo, status dot, last sync, scope summary,
    Connect / Manage / Disconnect (admin only).
-   **SetupChecklist** four steps with progress ring.
-   **ScopePicker** searchable multi-select tree with toggles.
-   **EmptyState** variants: employee with no accessible data ("Nothing
    you can access yet"), admin with no sources ("Connect your first
    source").

## 8. Key Flows (UX)

**Admin onboarding:** Create Organization → checklist → Connect Slack
(one click install) → Connect Google (admin consent) → choose scope →
Invite team → first sync progress → Home. **Employee onboarding:** open
invite email → Accept Invite → SSO → lands on Home with suggested
questions; no connect step. **Ask:** type question → streaming answer,
citations appear as resolved → click citation → inspector; restricted
items shown as lock chips. **Offboarding:** Admin → Members → Deactivate
→ confirm dialog explaining access ends immediately, knowledge stays.

## 9. Interaction Patterns

Streaming answers; hover citation preview; graph click = details,
double-click = expand; review-queue shortcuts (A/E/R); skeleton loading;
toast confirmations; destructive actions require confirm dialogs.

## 10. Accessibility

WCAG 2.1 AA; never rely on colour only (icon + text); keyboard
navigation; 2px teal focus ring; ARIA labels on graph nodes with list
alternative; respect reduced motion.

## 11. Responsive

≥1200px sidebar + content + right panel; 768--1199px collapsible sidebar
and drawers; \<768px bottom tab bar (Home, Ask, Decisions, Graph,
Alerts); admin pages remain usable on tablet, desktop-first.

## 12. Frontend Tech

React + Vite + TypeScript, Tailwind, Zustand, React Query, Axios, React
Flow, Recharts, SSE. Route guards by role; navigation config driven by
`role`.

## 13. AI Model Settings & Provider Selection

### Goal

Support local, no-paid-API development with Ollama while allowing
organizations to opt into supported hosted models in production. The UI
is provider-neutral and must not assume Claude is always configured.

### Admin: Settings → AI Models

Show: - **Local/self-hosted:** Ollama (base URL, health status,
installed model name). - **Hosted providers:** Anthropic Claude, OpenAI
GPT, Google Gemini. - Provider status: Not configured / Connected /
Error. - Capability labels: Chat, Structured output, Streaming,
Embeddings. - Separate selectors for Extraction, Query Router, Answer
Synthesis, Citation Verification, and Embeddings. - Test connection and
Set as organization default actions. - A clear notice that hosted
providers may incur charges and remain disabled until explicitly
configured by an Admin. - Masked credential status only; never display
raw API keys.

### Model selection UX

-   Development defaults: `qwen2.5:1.5b` for chat/reasoning and
    `nomic-embed-text:latest` for embeddings.
-   Production choices come from backend capability/availability data,
    not a hard-coded universal model list.
-   Employees may optionally choose only from the Admin-approved model
    allow-list. If disabled, use the organization default.
-   Show the active provider/model near Ask responses and in agent
    monitoring, without exposing credentials.
-   Never silently fall back to another provider. Show an actionable
    error instead.

### Important distinction

Chat/reasoning models and embedding models are configured separately.
Changing embedding model/provider/dimensions requires a versioned Chroma
collection and controlled re-indexing; never mix vectors from different
models or dimensions.

### Components

-   `ProviderCard`: provider name, status, capabilities, setup action.
-   `ModelCapabilitySelect`: capability-specific provider/model
    selector.
-   `ConnectionHealth`: connected, unavailable, or not configured.
-   `ModelUsageNotice`: local resource note or hosted usage/cost notice.
-   `ActiveModelBadge`: provider/model currently used for a task.
