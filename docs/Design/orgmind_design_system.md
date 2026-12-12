---
name: "OrgMind"
description: "Calm, trustworthy enterprise SaaS design system for OrgMind, an AI organizational memory platform."
---

# OrgMind Design System

## Overview

OrgMind is an AI organizational memory platform that captures decisions, preserves the reasoning behind them, and answers plain-English questions with exact, permission-scoped source citations. The interface embodies a **Linear-meets-Notion** modern enterprise SaaS aesthetic: calm, structured, and trustworthy, with generous whitespace, crisp 12px rounded cards, subtle borders, and soft ambient elevation.

The system supports both **light mode** (default, built on cool slate-tinted `#F4F7FB` canvas with pure white cards) and **dark mode** (deep neutral slate `#101417` with elevated `#181C1F` and `#1C2023` surfaces) so teams can work comfortably in any environment.

## Colors

The palette pairs a deep, authoritative **Primary Teal** (`#0E7C86`) with a high-visibility **Accent Coral** (`#FF4D6D`) reserved strictly for key calls-to-action and Admin role indicators. Status hues (`#16A34A` verified, `#F59E0B` needs review, `#DC2626` conflict/restricted) carry semantic meaning only and are never used decoratively. Source chips use distinct platform hues (Slack purple, Gmail red, Google Drive blue, Google Meet orange) paired with clear text labels.

```yaml
colors:
  teal-brand: "#0E7C86"
  coral-cta: "#FF4D6D"
  canvas-bg: "#F4F7FB"
  text-primary: "#1E293B"
  text-muted: "#64748B"
  status-verified: "#16A34A"
  status-review: "#F59E0B"
  status-conflict: "#DC2626"
  source-slack: "#611F69"
  source-gmail: "#EA4335"
  source-drive: "#1A73E8"
  source-meet: "#F97316"
  light:
    primary: "#0E7C86"
    on-primary: "#FFFFFF"
    primary-container: "#DDFBFF"
    on-primary-container: "#00363B"
    secondary: "#B60E3D"
    on-secondary: "#FFFFFF"
    secondary-container: "#FFECED"
    on-secondary-container: "#67001E"
    tertiary: "#85481B"
    on-tertiary: "#FFFFFF"
    tertiary-container: "#FFEDE4"
    on-tertiary-container: "#512400"
    error: "#DC2626"
    on-error: "#FFFFFF"
    error-container: "#FFDAD6"
    on-error-container: "#93000A"
    background: "#F4F7FB"
    on-background: "#1E293B"
    surface: "#F4F7FB"
    surface-dim: "#E2E8F0"
    surface-bright: "#FFFFFF"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F8FAFC"
    surface-container: "#EEF2F7"
    surface-container-high: "#E5E8EC"
    surface-container-highest: "#DCE1E7"
    on-surface: "#1E293B"
    surface-variant: "#E2E8F0"
    on-surface-variant: "#5B697E"
    outline: "#64748B"
    outline-variant: "#CBD5E1"
    inverse-surface: "#1E293B"
    inverse-on-surface: "#F8FAFC"
    inverse-primary: "#7CD4DF"
    shadow: "#0F172A"
    scrim: "#0F172A"
  dark:
    primary: "#7CD4DF"
    on-primary: "#00363B"
    primary-container: "#0E7C86"
    on-primary-container: "#DDFBFF"
    secondary: "#FFB2B8"
    on-secondary: "#67001E"
    secondary-container: "#AC0037"
    on-secondary-container: "#FFB7BC"
    tertiary: "#FFB688"
    on-tertiary: "#512400"
    tertiary-container: "#A26031"
    on-tertiary-container: "#FFF3EE"
    error: "#FFB4AB"
    on-error: "#690005"
    error-container: "#93000A"
    on-error-container: "#FFDAD6"
    background: "#101417"
    on-background: "#E2E8F0"
    surface: "#101417"
    surface-dim: "#0B0F12"
    surface-bright: "#262A2E"
    surface-container-lowest: "#0B0F12"
    surface-container-low: "#181C1F"
    surface-container: "#1C2023"
    surface-container-high: "#262A2E"
    surface-container-highest: "#313538"
    on-surface: "#E2E8F0"
    surface-variant: "#334155"
    on-surface-variant: "#9FACBF"
    outline: "#94A3B8"
    outline-variant: "#334155"
    inverse-surface: "#E2E8F0"
    inverse-on-surface: "#1E293B"
    inverse-primary: "#0E7C86"
    shadow: "#000000"
    scrim: "#000000"
```

## Typography

**Inter** serves as the unified typeface across headlines, UI labels, and body copy, delivering crisp legibility at dense enterprise scales. **Spline Sans Mono** is used for citation chips (such as `[1] Slack #vendor-eval · 12 Mar`), technical identifiers, and audit timestamps.

```yaml
typography:
  display-lg:
    fontFamily: "Inter"
    fontSize: 40px
    fontWeight: 700
    lineHeight: 48px
    letterSpacing: -0.75px
  display-lg-mobile:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 36px
    letterSpacing: -0.5px
  headline-lg:
    fontFamily: "Inter"
    fontSize: 32px
    fontWeight: 700
    lineHeight: 40px
    letterSpacing: -0.5px
  headline-lg-mobile:
    fontFamily: "Inter"
    fontSize: 24px
    fontWeight: 700
    lineHeight: 32px
    letterSpacing: -0.25px
  headline-md:
    fontFamily: "Inter"
    fontSize: 24px
    fontWeight: 600
    lineHeight: 32px
    letterSpacing: -0.25px
  headline-sm:
    fontFamily: "Inter"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 28px
    letterSpacing: -0.15px
  title-lg:
    fontFamily: "Inter"
    fontSize: 18px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: -0.1px
  title-md:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 24px
    letterSpacing: 0px
  title-sm:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0px
  body-lg:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 24px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 22px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Inter"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  label-md:
    fontFamily: "Inter"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.1px
  label-sm:
    fontFamily: "Inter"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 14px
    letterSpacing: 0.2px
  mono-sm:
    fontFamily: "Spline Sans Mono"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
  mono-xs:
    fontFamily: "Spline Sans Mono"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 14px
    letterSpacing: 0px
```

## Layout & Spacing

OrgMind is a **desktop-first responsive web application** built on a 4px/8px grid.
- **App Shell (Authenticated views):** Persistent `256px` left sidebar on desktop (collapsing behind a drawer toggle on mobile/tablet), a `64px` top bar with global search and user avatar with role badge (Admin = coral outline, Employee = teal outline), and a fluid main content area with `24px`–`32px` outer padding.
- **Auth & Onboarding (Unauthenticated views):** Focused layouts without app navigation—either a 50/50 split-screen on desktop (stacking cleanly on mobile) for Login, or a single centered `480px`–`520px` card for Admin Organization Setup.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 48px
  page-margin: 24px
```

## Elevation & Depth

Hierarchy is established primarily through surface tonal contrast (`surface` `#F4F7FB` canvas vs. `surface-container-lowest` `#FFFFFF` cards) and crisp `1px` `outline-variant` borders. Cards and floating popovers add a soft, diffused ambient shadow (`0 1px 3px rgba(15, 23, 42, 0.04), 0 8px 24px rgba(15, 23, 42, 0.05)`) in light mode, and rely on tonal surface steps (`surface-container-low` -> `surface-container`) with subtle `1px` borders in dark mode.

## Shapes

All primary cards, auth containers, and panels use **12px** (`rounded-md`) corners for a calm, approachable enterprise feel. Form inputs, buttons, and sidebar navigation items use **8px** (`rounded`), while source chips, citation chips, and status badges use **6px** or **full pill** (`rounded-full`) radii.

```yaml
rounded:
  sm: 4px
  DEFAULT: 8px
  md: 12px
  lg: 16px
  xl: 24px
  full: 9999px
```

## Motion & Micro-interaction

Motion is crisp, purposeful, and understated. Hover and focus transitions resolve in `120ms` (`ease-out`), while step transitions and drawers decelerate smoothly over `220ms`. Nothing bounces or loops decoratively, and `prefers-reduced-motion` is respected.

```yaml
motion:
  state-change:
    duration: 120ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 220ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 150ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

- **Tone:** Calm, direct, and transparent. OrgMind speaks like a sharp chief of staff—never hype-driven, never vague.
- **Capitalisation:** Sentence case for headings, buttons, navigation items, and form labels (e.g., "Create organization", "Continue with Google").
- **Action Labels:** Clear verb + object labels ("Create organization", "Sign in to OrgMind", "Continue with Slack").
- **Citations & Trust:** Every AI-synthesized claim is grounded with a monospace citation chip or a clear "Restricted source" lock indicator when access is scoped out.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Chip** → `@components/chip.html` — `chip-action`, `chip-input`, `chip-with-icon`
- **Input Field** → `@components/input-field.html` — `input-field-text`, `input-field-icon`
- **Stepper** → `@components/stepper.html` — `stepper-standard`, `stepper-invalid`
