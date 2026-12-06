# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Growth marketing strategists and engineers testing, auditing, and approving runs of the POC 03 Competitor & Growth Gap Intelligence Engine locally.

## Product Purpose

Turn verified competitor evidence, customer demand signals, and optional funnel metrics into auditable comparison matrices and ranked organic acquisition experiments—and let the operator trigger runs, inspect claim-level evidence quotes, check failure/eval gates, and approve or reject experiments in one light-mode workbench.

## Positioning

Unlike generic AI marketing dashboards that invent scores or hide citations, every metric, competitor cell, and opportunity in this workbench traces back to an immutable evidence ID (`ev-*`) with exact excerpt provenance, explicit uncertainty (`unknown`, `research_queue`, `needs_review`), and hard cost/budget guardrails (`cash_budget`, `MAX_LLM_CALLS`).

## Operating Context

- Reads and writes local run artifacts from `../poc-03-growth-gap/runs/<run_id>/`: `manifest.json`, `evidence.jsonl`, `competitors.json`, `comparison.json`, `opportunities.json`, `report.md`, and `evaluation.json`.
- Triggers local runs of `growth_gap.cli` against `../poc-03-growth-gap/inputs/` or custom product/competitor/VoC inputs configured in the UI.
- Operates on desktop/laptop screens in bright daytime office lighting alongside terminal and code editors.

## Capabilities and Constraints

- Browse all runs sorted by recency; inspect run manifest (model, provider, elapsed time, call counts, `collection_errors`, `llm_errors`, `limitations`) and Section 9 `evaluation.json` gates.
- Launch new runs from the UI (pre-filled from `inputs/product.example.json` and `inputs/sources.example.json` or custom JSON/form inputs) with `PAID_SERVICES_ENABLED=false` enforced on the backend.
- Inspect the Comparison Matrix across confirmed competitors and own product, with clickable `ev-*` citation pills opening the exact source excerpt, URL, hash, and limitations.
- Review Ranked Opportunities (`active`), `research_queue`, and `rejected` hypotheses with ICE breakdowns (`I × C × E`), product-fit verification notes, and Approve / Reject actions persisted to `opportunities.json`.
- Never fabricate competitor pricing, traffic, or evaluation metrics in the UI; display `unknown` or explicit limitation banners whenever data is missing.

## Product Principles

- Evidence before synthesis: every claim and opportunity links directly to verifiable source text.
- Honest uncertainty: `unknown`, `research_queue`, and API/collection errors are surfaced clearly, never smoothed over.
- Operator speed: dense, scannable comparison and approval flows with keyboard-accessible drawers and tabs.
- Restraint over ornament: light, daytime editorial clarity where status signals and provenance carry the visual weight.
