---
name: "OrgMind — Organizational Memory Design System"
description: "Calm, trustworthy enterprise SaaS design system for OrgMind, pairing deep teal and coral accents with crisp Inter typography and monospace citation chips across light and dark modes."
---

## Overview

OrgMind is an AI organizational memory and reasoning engine that passively captures company knowledge from Slack, Gmail, documents, and meetings, preserves the rationale behind decisions, and answers plain-English questions with exact source citations.

The visual direction blends the precision and keyboard-first calm of **Linear** with the breathable, document-centric clarity of **Notion**. Generous whitespace, 12px rounded cards, hairline borders, and soft ambient elevation keep dense reasoning chains and multi-source citations effortless to scan. Deep teal (`#0E7C86`) anchors primary actions and structural trust, while vibrant coral (`#FF4D6D`) highlights key CTAs, active reasoning threads, and high-priority signals.

## Colors

OrgMind uses a dual-mode palette centered on **Deep Teal** (`#0E7C86`) and **Coral Accent** (`#FF4D6D`), supported by cool slate neutrals (`#F4F7FB` canvas, `#FFFFFF` surfaces, `#1E293B` primary ink, `#64748B` muted ink).

- **Brand & Accents:** `deep-teal` (`#0E7C86`) and `accent-coral` (`#FF4D6D`) are preserved verbatim. Because coral is vibrant, pair `accent-coral` fills with dark slate ink (`on-accent-coral: #1E293B`) or use coral for borders, icons, and high-visibility highlights; use `primary` (`#0E7C86`) with white ink (`#FFFFFF`) for solid primary buttons.
- **Status Semantics:** `verified` (`#16A34A`), `needs-review` (`#F59E0B`), and `conflict` (`#DC2626`) communicate decision confidence and reasoning health, always paired with an icon and text label—never color alone.
- **Source Chips:** Distinct source hues identify origin channels at a glance: Slack (`#7C3AED` purple), Gmail (`#EA4335` red), Docs (`#2563EB` blue), and Meetings (`#EA580C` orange), paired with soft tinted containers.

```yaml
colors:
  deep-teal: "#0E7C86"
  accent-coral: "#FF4D6D"
  on-accent-coral: "#1E293B"
  accent-coral-tint: "#FFECED"
  verified: "#16A34A"
  verified-tint: "#DCFCE7"
  on-verified-tint: "#003914"
  needs-review: "#F59E0B"
  needs-review-tint: "#FFEEDE"
  on-needs-review-tint: "#472A00"
  conflict: "#DC2626"
  conflict-tint: "#FFEDEA"
  on-conflict-tint: "#690005"
  source-slack: "#7C3AED"
  source-slack-tint: "#F7EDFF"
  on-source-slack-tint: "#3F008E"
  source-gmail: "#EA4335"
  source-gmail-tint: "#FFEDEA"
  on-source-gmail-tint: "#690002"
  source-docs: "#2563EB"
  source-docs-tint: "#EEF0FF"
  on-source-docs-tint: "#002A78"
  source-meetings: "#EA580C"
  source-meetings-tint: "#FFEDE7"
  on-source-meetings-tint: "#5A1C00"
  light:
    primary: "#0E7C86"
    on-primary: "#FFFFFF"
    primary-container: "#CBF9FF"
    on-primary-container: "#00363B"
    background: "#F4F7FB"
    on-background: "#1E293B"
    surface: "#FFFFFF"
    on-surface: "#1E293B"
    surface-subtle: "#F8FAFC"
    surface-elevated: "#FFFFFF"
    muted: "#64748B"
    border: "#E2E8F0"
    border-strong: "#CBD5E1"
  dark:
    primary: "#419DA8"
    on-primary: "#001F23"
    primary-container: "#004F56"
    on-primary-container: "#98F0FB"
    background: "#0B1120"
    on-background: "#F1F5F9"
    surface: "#111827"
    on-surface: "#F1F5F9"
    surface-subtle: "#1E293B"
    surface-elevated: "#1E293B"
    muted: "#94A3B8"
    border: "#1E293B"
    border-strong: "#334155"
```

## Typography

**Inter** serves as the unified sans-serif family for headings, navigation, and 15px body copy, delivering crisp legibility across dense enterprise reasoning trees. Headings use semibold (`600`) weight with tight tracking. **Spline Sans Mono** is reserved for inline citation chips (such as `[1] Slack #vendor-eval · 12 Mar`), confidence scores, timestamps, and structured metadata.

```yaml
typography:
  display-lg:
    fontFamily: "Inter"
    fontSize: 36px
    fontWeight: 600
    lineHeight: 44px
    letterSpacing: -0.75px
  display-lg-mobile:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 36px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "Inter"
    fontSize: 24px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.4px
  headline-md:
    fontFamily: "Inter"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: -0.25px
  title-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: -0.15px
  body-md:
    fontFamily: "Inter"
    fontSize: 15px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  label-sm:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.1px
  mono-chip:
    fontFamily: "Spline Sans Mono"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

OrgMind is a **desktop-first responsive web application** structured around a persistent 248px left sidebar (`Dashboard`, `Ask`, `Decisions`, `Knowledge Graph`, `Impact Analysis`, `Sources`, `Agents`, `Settings`) and a 64px top bar housing global search (`Cmd+K`) and the user avatar. On tablet (`<1024px`) and mobile (`<768px`), the sidebar collapses into a slide-over drawer triggered from the top bar, while multi-column workspaces stack cleanly into single-column cards.

A 4px/8px spacing scale governs all internal component padding (`12px`–`20px`) and page-level gutters (`24px`–`32px`). Content containers cap at `1280px` max-width within the main viewport to preserve comfortable reading line lengths.

```yaml
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 24px
  2xl: 32px
  section: 48px
  sidebar: 248px
  topbar: 64px
```

## Elevation & Depth

Hierarchy relies on **clean surface separation and subtle hairline borders** (`1px solid`) rather than heavy drop shadows. Primary cards sit on `light-surface` (`#FFFFFF`) over the cool `light-background` (`#F4F7FB`) canvas with a soft ambient shadow (`0 1px 3px rgba(15, 23, 42, 0.05), 0 4px 12px rgba(15, 23, 42, 0.03)`). In dark mode, borders (`#1E293B`) and tonal surface steps (`#111827` to `#1E293B`) replace shadows to maintain crisp depth.

## Shapes

Cards, panels, inputs, and primary containers use **12px rounded corners** (`DEFAULT: 12px`) to feel approachable yet structured. Compact elements—such as monospace citation chips, status badges, and source tags—use **6px–8px** radii or full pills (`9999px`) for quick visual parsing.

```yaml
rounded:
  sm: 6px
  md: 8px
  DEFAULT: 12px
  lg: 16px
  xl: 20px
  full: 9999px
```

## Motion & Micro-interaction

Motion is calm, crisp, and purposeful. Hover states and chip selections respond within `120ms` (`ease-out`), while drawers, citation popovers, and reasoning panels enter over `200ms` with smooth deceleration. Nothing loops continuously except subtle progress indicators during active reasoning synthesis. All transitions respect `prefers-reduced-motion`.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 200ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Tone of voice:** Calm, analytical, and transparent. OrgMind states what it knows, why a decision was made, and where the evidence lives—never hedging with vague filler or hype.
- **Capitalisation:** Sentence case for headings, buttons, and labels (`Ask OrgMind`, `Needs review`, `View reasoning chain`); title case only for top-level navigation items (`Knowledge Graph`, `Impact Analysis`).
- **Terminology:** Use *Decisions* (not "conclusions"), *Sources* (not "integrations"), *Citations* (not "links"), and *Confidence* (not "accuracy score").
- **Citations & Dates:** Format inline citations as `[N] Source #channel · DD MMM` (e.g., `[1] Slack #vendor-eval · 12 Mar`). Use concise relative timestamps (`2h ago`, `Yesterday`) in activity feeds and exact dates in decision records.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Searchbar** → `@components/searchbar.html` — `searchbar-standard`, `searchbar-with-suggestions`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
