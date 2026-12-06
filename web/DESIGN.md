---
name: Growth Gap Workbench
description: Daylight mineral proof-ledger interface for auditing competitor evidence and approving organic growth experiments.
colors:
  primary: "#0f4c4c"
  primary-hover: "#0b3a3a"
  primary-soft: "#e3efef"
  canvas-bg: "#f6f8f7"
  rail-bg: "#edf2f0"
  surface-white: "#ffffff"
  surface-subtle: "#f9fbfa"
  border-hairline: "#dce3e0"
  border-strong: "#c2cdc8"
  ink-primary: "#132120"
  ink-muted: "#465956"
  ink-subtle: "#5c706c"
  verified: "#0f6f5c"
  verified-bg: "#eaf7f3"
  review: "#92400e"
  review-bg: "#fef7e6"
  danger: "#9f1d1d"
  danger-bg: "#fdf1f1"
typography:
  headline:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "-0.015em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.5
  mono:
    fontFamily: "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Monaco, monospace"
    fontSize: "0.75rem"
    fontWeight: 400
    lineHeight: 1.4
rounded:
  sm: "6px"
  md: "8px"
  lg: "12px"
  pill: "9999px"
spacing:
  sm: "8px"
  md: "16px"
  lg: "24px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.surface-white}"
    rounded: "{rounded.md}"
    padding: "8px 14px"
  button-primary-hover:
    backgroundColor: "{colors.primary-hover}"
  chip-evidence:
    backgroundColor: "{colors.surface-subtle}"
    textColor: "{colors.primary}"
    rounded: "{rounded.sm}"
    padding: "2px 6px"
---

# Design System: Growth Gap Workbench

## Overview

**Creative North Star: "Daylight Mineral Proof Ledger"**

A light-mode, bright daytime analytical workspace designed for growth strategists and engineers auditing AI-extracted competitor claims. The interface strips away decorative KPI hero cards and dark-mode neon chrome so verified observations, missing-data gaps, and source citations read clearly in one scan.

**Key Characteristics:**
- Bright mineral-vellum ground with pure white working sheets and a tinted sea-glass run-history rail.
- Deep tidal teal committed strictly to primary actions, active tabs, and interactive provenance chips.
- Single-layer hairline borders for structural clarity without heavy shadows.

## Colors

A restrained daylight palette built on mineral neutrals, one deep teal accent, and explicit semantic colors reserved strictly for verification and error states.

### Primary
- **Deep Tidal Teal** (`#0f4c4c`): Primary buttons (`Run Analysis`, `Approve Experiment`), active tab underline, focus rings, and interactive `ev-*` citation chips.

### Neutral
- **Mineral Vellum** (`#f6f8f7`): Main workspace canvas behind content sheets.
- **Sea-Glass Rail** (`#edf2f0`): Secondary navigation shell for the run-history rail, dialog headers, and sticky matrix column headers.
- **Paper White** (`#ffffff`): Primary content surfaces (opportunity cards, matrix cells, verification health strip).
- **Deep Slate Ink** (`#132120`): Primary headings, hypotheses, and table values.

### Named Rules
**The Provenance Signal Rule.** Semantic greens, ambers, and crimsons appear strictly on verification states (`qualified`, `needs_review`, `research_queue`, `errors`), never as decorative accents.

## Typography

**Body Font:** System UI Sans (`-apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif`)
**Label/Mono Font:** System Monospace (`ui-monospace, SFMono-Regular, "SF Mono", Menlo, Monaco, monospace`)

**Character:** Compact, crisp technical readability optimized for side-by-side matrix cells, tabular ICE scores, and verbatim source quotes.

### Hierarchy
- **Headline** (600, `1rem`, `1.4`): Workspace header, opportunity hypotheses, dialog titles.
- **Body** (400, `0.875rem`, `1.5`): Descriptions, matrix values, stored excerpts (`tabular-nums` applied to scores and counts).
- **Mono** (400, `0.75rem`, `1.4`): Strict data identifiers (`ev-*`, `opp-*`, `run_id`), SHA-256 hashes, and URLs.

## Layout

Sticky slim header (`max-width: 1000px`) over a centered single-column Operate flow: run-selector dropdown and `Run Analysis` button in the header, compact run context line, two underline tabs (`Experiments`, `Competitor Matrix`), generously padded `rounded-2xl` experiment cards, and a container-query responsive comparison table.

## Elevation & Depth

Surfaces rely on crisp `1px` hairline borders (`#dce3e0`) and tonal contrast between `#edf2f0`, `#f6f8f7`, and `#ffffff`. Only top-layer native `<dialog>` overlays carry elevated shadows over a subtle translucent backdrop.

**The Single-Elevation Rule.** Flat cards never pair a `1px` border with a wide ambient drop shadow.

## Shapes

Consistent `12px` radius on major content sheets and opportunity cards, `8px` on buttons and form inputs, `6px` on compact `ev-*` citation chips, and `9999px` pills reserved exclusively for compact status tags.

## Components

### Buttons
- **Primary:** Deep tidal teal fill with white label (`8px 14px` padding, `8px` radius), darkening to `#0b3a3a` on hover.
- **Secondary:** White fill with `1px` hairline border; destructive reject state tints `#fdf1f1` on hover.

### Chips
- **Evidence Citations (`ev-*`):** Monospace `11px` pill-box chips with `1px` border that highlight in `#e3efef` on hover and open the slide-over Evidence Inspector `<dialog>`.

### Overlays
- **Evidence Inspector & Run Launcher:** Native `<dialog>` elements opened via `showModal()` with `overscroll-behavior: contain` and light-dismiss (`closedby="any"` plus pointer-bounds fallback).

## Do's and Don'ts

### Do:
- **Do** keep `unknown` and limitation notes explicit whenever competitor or eval data is absent.
- **Do** use native `<dialog>` and `aria-selected` tab semantics with visible `border-block-end` indicators.

### Don't:
- **Don't** add eyebrow kickers above headings, section numbers (`01 / 02`), or KPI summary card grids.
- **Don't** apply monospace styling to prose headings or narrative copy.
