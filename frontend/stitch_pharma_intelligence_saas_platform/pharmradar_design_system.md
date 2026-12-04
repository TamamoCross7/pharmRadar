---
name: "PharmRadar — Precision Scientific Minimalism"
description: "High-precision light-mode design system for PharmRadar oncology R&D intelligence, combining Swiss editorial authority on the landing page with Bloomberg/Linear-grade tabular clarity in the SaaS workbench."
---

## Overview

PharmRadar（药研雷达）is a global oncology drug R&D intelligence platform built for pharma BD analysts, clinical researchers, and biotech investors. The design system balances two complementary registers:

- **Swiss Editorial & Bento Grid (Landing Page):** Authoritative serif/sans-serif typographic contrast paired with crisp 1px-bordered Bento Grid product previews that showcase clinical pipeline panoramas, AI evidence provenance, and target knowledge graphs.
- **Precision Scientific Minimalism (Core Workbench):** A calm, high-readability light-mode instrument (`#F8FAFC` lab canvas, `#FFFFFF` data panels, `1px solid #E2E8F0` hairline dividers) engineered for multi-hour tabular reading, screenshot-ready PPT exports, and side-by-side paper/patent verification.

## Colors

The palette avoids saturated consumer-tech blues in favor of **Deep Medical Teal (`#0F766E`)** as the primary brand anchor, paired with cool laboratory neutrals and restrained **Soft Tint Clinical Phase Badges** that step progressively in depth from Preclinical through Approved without visual noise.

- **Primary (`#0F766E`):** Deep Medical Teal for primary actions, active navigation states, and key data highlights.
- **Lab Canvas (`#F8FAFC`) & Panel White (`#FFFFFF`):** Glare-free cool neutral ground with crisp white data surfaces separated by `1px solid #E2E8F0` borders.
- **Clinical Phase Scale:** Low-saturation tinted pills (`Preclinical`, `Phase I`, `Phase II`, `Phase III`, `NDA / Approved`, `Terminated`) using pale tinted fills, dark legible text, and subtle 1px borders.

```yaml
colors:
  deep-teal: "#0F766E"
  on-deep-teal: "#FFFFFF"
  lab-canvas: "#F8FAFC"
  panel-white: "#FFFFFF"
  slate-ink: "#0F172A"
  slate-muted: "#475569"
  hairline-border: "#E2E8F0"
  primary-99: "#F2FFFC"
  primary-95: "#B2FFF5"
  primary-90: "#9CF2E8"
  primary-40: "#006A63"
  primary-30: "#00504A"
  primary-20: "#003733"
  info-95: "#EFEFFF"
  info-90: "#DCE1FF"
  info-30: "#0039B5"
  warning-95: "#FFEDE5"
  warning-90: "#FFDBCE"
  warning-30: "#763300"
  error-95: "#FFEDEC"
  error-90: "#FFDADB"
  error-30: "#920029"
  neutral-95: "#F1F5F9"
  neutral-90: "#E2E8F0"
  neutral-40: "#475569"
  neutral-30: "#334155"
  light:
    primary: "#0F766E"
    on-primary: "#FFFFFF"
    primary-container: "#F0FDFA"
    on-primary-container: "#115E59"
    surface: "#F8FAFC"
    on-surface: "#0F172A"
    surface-container: "#FFFFFF"
    on-surface-container: "#0F172A"
    surface-variant: "#F1F5F9"
    on-surface-variant: "#475569"
    outline: "#CBD5E1"
    outline-variant: "#E2E8F0"
```

## Typography

Swiss editorial hierarchy meets financial-terminal data precision. **Playfair Display** brings authoritative medical-journal gravitas to landing page display headlines, **Inter** (paired with Noto Sans SC for Chinese UI copy) drives all structural headings and body text, and **JetBrains Mono** with `tabular-nums` enforces strict vertical column alignment across NCT identifiers, CAS numbers, IC50 values, and survival endpoints (`OS`, `PFS`, `ORR`, `HR`).

Icons: Lucide

```yaml
typography:
  display-lg:
    fontFamily: "Playfair Display"
    fontSize: 52px
    fontWeight: 600
    lineHeight: 60px
    letterSpacing: -1px
  display-lg-mobile:
    fontFamily: "Playfair Display"
    fontSize: 32px
    fontWeight: 600
    lineHeight: 38px
    letterSpacing: -0.5px
  display-md:
    fontFamily: "Playfair Display"
    fontSize: 38px
    fontWeight: 600
    lineHeight: 46px
    letterSpacing: -0.5px
  display-md-mobile:
    fontFamily: "Playfair Display"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 34px
    letterSpacing: -0.25px
  headline-lg:
    fontFamily: "Inter"
    fontSize: 28px
    fontWeight: 600
    lineHeight: 36px
    letterSpacing: -0.5px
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
    letterSpacing: 0px
  body-lg:
    fontFamily: "Inter"
    fontSize: 16px
    fontWeight: 400
    lineHeight: 26px
    letterSpacing: 0px
  body-md:
    fontFamily: "Inter"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 22px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Inter"
    fontSize: 12px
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
    letterSpacing: 0.25px
  label-sm:
    fontFamily: "Inter"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 14px
    letterSpacing: 0.5px
  mono-md:
    fontFamily: "JetBrains Mono"
    fontSize: 13px
    fontWeight: 500
    lineHeight: 18px
    letterSpacing: 0px
    fontFeature: '"tnum" 1'
  mono-sm:
    fontFamily: "JetBrains Mono"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.25px
    fontFeature: '"tnum" 1'
```

## Layout & Spacing

The layout uses a **12-column Swiss Grid** (max-width `1280px` on desktop) with a strict `4px`/`8px` spacing scale. Landing sections breathe with generous vertical rhythm (`64px`–`80px` section padding), while embedded Bento Grid product previews and SaaS data tables maintain disciplined, high-density row heights (`36px`–`44px`) so analysts can scan multiple oncology pipelines at a glance.

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 16px
  gutter-lg: 24px
  gutter-xl: 32px
  section: 64px
  page-margin: 24px
```

## Elevation & Depth

Hierarchy is established through **1px structural hairlines (`1px solid #E2E8F0`)** and subtle surface contrast between the `#F8FAFC` canvas and `#FFFFFF` data panels. Heavy drop shadows, blurred glassmorphism, and saturated gradients are strictly prohibited—every container reads like a calibrated scientific instrument.

## Shapes

Corners are crisp and restrained to reinforce analytical precision. Cards and Bento Grid tiles use `8px` (`DEFAULT`) or `12px` (`lg`), buttons and inputs use `6px` (`sm`/`DEFAULT`), and clinical stage pills use `9999px` (`full`) with `1px` borders.

```yaml
rounded:
  sm: 4px
  DEFAULT: 6px
  md: 8px
  lg: 12px
  full: 9999px
```

## Motion & Micro-interaction

Interactions are immediate, mechanical, and restrained. Hover states and filter switches settle within `120ms`, while slide-over drawers decelerate smoothly over `220ms`. Nothing bounces, pulses decoratively, or animates layout properties.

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

- **Tone:** Authoritative, objective, and domain-native. Write in crisp Chinese for primary UI copy paired with standard English biomedical identifiers (`NCT04829103`, `HER2`, `ADC`, `OS`, `PFS`, `ORR`, `HR`, `FDA Breakthrough`).
- **Action Labels:** Use concrete, outcome-oriented verbs (`进入工作台`, `预约产品演示`, `查看临床溯源`, `导出管线报告`).
- **Data Formatting:** Always format NCT IDs, trial enrollment counts, percentages, and dates with `tabular-nums` monospace or aligned numeric styles. Never use emojis as status or feature icons; use `1.5px` stroke Lucide icons exclusively.

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Table** → `@components/table.html` — `table-standard`, `table-interactive`, `table-selectable`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
