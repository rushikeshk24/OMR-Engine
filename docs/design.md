# design.md — OrgMind Design System & UX

## 1. Product Summary
OrgMind passively ingests company communication (Slack, Gmail, docs, meeting transcripts), extracts **decisions and the reasoning behind them**, stores them as a knowledge graph plus vector memory, and answers natural-language questions with verifiable citations.

## 2. Design Principles
1. **Trust through provenance** — every answer shows where it came from; citations are never hidden.
2. **Reasoning over facts** — UI emphasizes "why" (context → options → trade-offs → decision).
3. **Passive, not intrusive** — no extra work for employees; review queue only for low-confidence items.
4. **Calm density** — enterprise-grade information density without clutter.
5. **Explainable AI** — confidence badges, agent logs, "mark as incorrect" always available.

## 3. Personas
| Persona | Goal | Key screens |
|---|---|---|
| New hire | Understand past decisions quickly | Ask, Decision detail |
| Engineering manager | Know impact of changing a feature | Impact Analysis, Graph |
| Product lead | Audit why a vendor/feature was chosen | Decisions, Ask |
| Workspace admin | Connect sources, control privacy | Sources, Settings, Agents |

## 4. Visual Language
- **Colors:** Primary teal `#0E7C86`; Accent coral `#FF4D6D`; Background `#F4F7FB`; Surface `#FFFFFF`; Text `#1E293B`; Muted `#64748B`.
- **Status:** Verified `#16A34A`, Needs review `#F59E0B`, Conflict `#DC2626`.
- **Source chips:** Slack `#611F69`, Gmail `#D93025`, Docs `#1A73E8`, Meetings `#F97316`, Jira `#0052CC`.
- **Typography:** Inter. H1 28/semibold, H2 20/semibold, body 15/regular, caption 12, citation chips monospace 12.
- **Radius / elevation:** 12px cards, 8px inputs, shadow `0 1px 3px rgba(15,23,42,.08)`.
- **Spacing:** 4px base grid (4, 8, 12, 16, 24, 32).
- **Dark mode:** background `#0F172A`, surface `#1E293B`, text `#E2E8F0`; keep primary and accent.

## 5. Information Architecture
```
Dashboard
Ask (chat)
Decisions
  └─ Decision detail (Overview | Reasoning | Evidence | Dependencies | History)
Knowledge Graph
Impact Analysis
Sources (connectors)
Agents (pipeline monitor)
Settings (Workspace | Members | Privacy | Audit | API)
```

## 6. Key Components
- **CitationChip** — `[n] Source · Channel/Subject · Date`; hover shows snippet; click opens Source Inspector.
- **ConfidenceBadge** — High / Medium / Low with percentage tooltip.
- **ReasoningChain** — stepper with 4 stages: Context → Options → Trade-offs → Decision.
- **DecisionCard** — title, owner avatar, date, tags, source icons, status.
- **AgentNode** — status dot, throughput, latency, last error.
- **GraphNode** — shape by entity type (person ●, decision ◆, feature ■, doc 📄, vendor ⬢).
- **ImpactBadge** — High / Medium / Low risk.
- **ReviewQueueItem** — extracted decision with Approve / Edit / Reject.

## 7. Screen Inventory
1. Login + onboarding wizard
2. Sources / connect
3. Dashboard
4. Ask (Q&A with sources panel)
5. Decision Explorer (table/timeline)
6. Decision detail
7. Knowledge Graph
8. Impact Analysis
9. Agents monitor
10. Source Inspector (provenance)
11. Settings & privacy
12. Mobile variants

## 8. Interaction Patterns
- Streaming answers with citations appearing as they resolve.
- Hover a citation → snippet preview; click → Source Inspector.
- Graph: click node = details; double-click = expand neighbors; drag to pin.
- Review queue: keyboard shortcuts (A approve, E edit, R reject).
- Empty states: illustrated prompt to connect first source.
- Loading: skeleton cards; agent progress shown in a live feed.

## 9. Accessibility
- WCAG 2.1 AA contrast; never rely on color alone (icons + text on badges).
- Full keyboard navigation; visible focus ring (2px teal).
- ARIA labels on graph nodes; text alternative (list view) for the graph.
- Respect `prefers-reduced-motion`.

## 10. Responsive Behavior
- ≥1200px: sidebar + content + right panel.
- 768–1199px: collapsible sidebar, right panel becomes drawer.
- <768px: bottom tab bar (Home, Ask, Decisions, Graph, Alerts); sources panel as bottom sheet.

## 11. Frontend Tech Recommendation
React + Vite + TypeScript, Tailwind CSS, shadcn/ui, React Query, React Flow or Cytoscape.js (graph), Recharts, Zustand. Streaming via Server-Sent Events.
