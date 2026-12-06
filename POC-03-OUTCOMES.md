# POC 03 | Accuracy, Reliability & Production Readiness Outcomes

**Reference Plan:** [POC-03-PLAN.md](POC-03-PLAN.md)  
**Engine:** [poc-03-growth-gap/README.md](poc-03-growth-gap/README.md) · **Web UI:** [web/PRODUCT.md](web/PRODUCT.md)  
**Incremental Spend:** `0.0 INR` (`PAID_SERVICES_ENABLED=false`, zero mandatory paid APIs)

---

## 1. Executive Summary of Hardening Upgrades (P0 / P1 / P2)

Following a full source-code and live-artifact audit of `poc-03-growth-gap/` and `web/`, POC 03 has been upgraded across security, semantic grounding, competitor precision, demand rigor, gap validation, ICE calibration, lifecycle enforcement, and multi-POC integration readiness:

- **P0 — Security & Prompt-Injection Hardening ([collector.py](poc-03-growth-gap/src/growth_gap/collector.py), [config.py](poc-03-growth-gap/src/growth_gap/config.py), [engine.py](poc-03-growth-gap/src/growth_gap/engine.py), [runs.ts](web/lib/runs.ts)):**
  - `SafeNetworkBackend(httpcore.SyncBackend)` pins validated public IPs directly at socket connection time (validating every resolved IP and prioritizing `AF_INET` IPv4 over `AF_INET6` on dual-stack/hotspot networks) with `certifi` public CA verification to prevent DNS-rebinding TOCTOU and TLS mismatch errors.
  - Streaming response reading (`client.stream`) enforces chunk-level `max_response_bytes` against gzip/decompression bombs.
  - Indirect prompt-injection sanitization strips bidi/control characters, neutralizes `<evidence>` delimiter breakouts (`[neutralized_tag]`), flags injection instructions, and redacts API secrets (`redact_secrets`).
  - Next.js write routes enforce local-origin/host CSRF checks (`assertLocalRequest`) and atomic temp+rename writes.
- **P0 — Semantic Evidence Validation ([schemas.py](poc-03-growth-gap/src/growth_gap/schemas.py), [engine.py](poc-03-growth-gap/src/growth_gap/engine.py), [extract_profile.txt](poc-03-growth-gap/prompts/extract_profile.txt)):**
  - Separates `claim_kind` (`factual_observation | interpretation | hypothesis`), `entailment` (`supported | partially_supported | contradicted | insufficient_evidence`), and `status`.
  - `verify_claim_semantics()` deterministically catches interpretive leaps (`overpriced`, `customers consider`), numeric/currency mismatches (`$20` vs `$12`), targeted polarity flips, and low-overlap unsupported assertions, backed by a downgrade-only batched LLM semantic audit.
- **P0 — Opportunity Lifecycle Separation ([engine.py](poc-03-growth-gap/src/growth_gap/engine.py), [route.ts](web/app/api/runs/[runId]/opportunities/[oppId]/route.ts), [Workbench.tsx](web/components/Workbench.tsx)):**
  - Strictly separates evidence qualification (`qualified | needs_review | research_queue | rejected`), human approval (`approved_for_research | approved_for_execution | rejected`), and `execution_eligible` (`bool`).
  - Attempting to execution-approve a `research_queue` or `needs_review` item raises `InvalidTransitionError` in Python and returns **HTTP `409 Conflict`** from the Next.js `PATCH` endpoint.
- **P1 — Competitor Relevance Rubric, Demand Rigor & Gap Precision ([providers.py](poc-03-growth-gap/src/growth_gap/providers.py), [engine.py](poc-03-growth-gap/src/growth_gap/engine.py), [identify_gaps.txt](poc-03-growth-gap/prompts/identify_gaps.txt)):**
  - `score_competitor_relevance()` scores 7 dimensions (`0–100`: category, functionality, audience, problem, geography, business model, pricing segment) with evidence IDs, filtering `irrelevant` candidates without padding a fixed count.
  - Modular demand collectors support manual notes (`sample_size` + blank-line splitting), official Hacker News Algolia threads (`fetch_hn_demand()`), Apple App Store RSS customer reviews (`fetch_app_store_reviews()`), public YouTube Data API v3 (`fetch_public_youtube_demand()`), product reviews, and Google Trends CSVs. Trends-only, YouTube-titles-only, isolated complaints (`sample_size=1`), and self-corroborated hypotheses without separate observation sources cap `confidence <= 2` or route to `needs_review`/`research_queue`.
  - Directory/listicle domains (`rocketreach.co`, `g2.com`, `crunchbase.com`, `*-competitors*`) are filtered prior to fetching, unobserved competitor fields render honestly as `"not observed"` / `Not listed on site`, and the UI translates internal IDs (`ev-*`, `research_queue`) into plain human labels.
- **P2 — ICE Calibration, 18-Field Actionability & Multi-POC Adapters ([integrations.py](poc-03-growth-gap/src/growth_gap/integrations.py)):**
  - Every opportunity includes calibrated ICE bounds (penalizing missing evidence/demand/hours budget) plus `impact_justification`, `confidence_justification`, `ease_justification`, full actionability fields, and POC 02 attribution metadata (`poc02_event_name`, `poc02_attribution_window_days`, `poc02_funnel_stage`, `rollback_or_stop_rule`).
  - Versioned (`v1.0`) adapters and schemas implemented for **POC 01**, **POC 02**, **POC 04**, **POC 05**, and **POC 06** (`export_to_poc06_handoff` exports only `qualified && execution_eligible && approved_for_execution` experiments).

---

## 2. Reproducible 10-Product Before-vs-After Benchmark

Evaluated offline across 10 subscription-app & product edge cases ([benchmark_cases.json](poc-03-growth-gap/eval/benchmark_cases.json)) via `PYTHONPATH=src .venv/bin/python -m growth_gap.benchmark --compare`:

| Metric | Baseline (Pre-Hardening) | Hardened (P0+P1+P2) | Delta |
|---|---:|---:|---:|
| Competitor precision | `0.9091` | `1.0000` | `+0.0909` |
| Competitor recall | `1.0000` | `1.0000` | `0.0000` |
| Valid reference rate | `1.0000` | `1.0000` | `0.0000` |
| Semantic claim correctness rate | `0.2857` | `1.0000` | `+0.7143` |
| Unsupported claim pass-through rate | `0.7143` | `0.0000` | `-0.7143` |
| Invented numeric count | `0` | `0` | `0` |
| Pricing `"not observed"` accuracy | `1.0000` | `1.0000` | `0.0000` |
| Demand & gap gate accuracy | `0.5000` | `1.0000` | `+0.5000` |
| Invalid execution-eligibility rate | `1.0000` | `0.0000` | `-1.0000` |
| Qualified experiment 18-field actionability | `0.0000` | `1.0000` | `+1.0000` |
| Prompt injection neutralized rate | `0.0000` | `1.0000` | `+1.0000` |
| Execution time (10 cases, deterministic) | `0.92 ms` | `1.36 ms` | `+0.44 ms` |
| Estimated incremental API cost | `0.0 INR` | `0.0 INR` | `0.0 INR` |

---

## 3. Verified Post-Hardening & End-to-End Checks

- **Python Unit & Integration Tests (`poc-03-growth-gap/`):** `PYTHONPATH=src .venv/bin/pytest -q` -> **`31 passed`** (covering discovery, SSRF & DNS rebinding TOCTOU, dual-stack IPv4 preference, streaming byte cap, prompt injection & secret redaction, semantic entailment, lifecycle transition invariants, 7-criterion relevance rubric, isolated-complaint & YouTube-only caps, 10-product benchmark comparison, Tavily/HN/AppStore/YouTube adapters, and POC 01/02/04/05/06 contracts).
- **Web Lint, TypeScript & Production Build (`web/`):** `npm run lint`, `npx tsc --noEmit`, and `npm run build` (`Next.js 16.5.0` Turbopack + Cache Components) compiled cleanly (`6/6` routes/pages).
- **Live End-to-End Edge-Case Suite (`http://localhost:3033`):**
  1. **API Boundaries & CSRF:** `GET /` (`200`), `GET /api/runs` (`200`), missing product payload -> **`400`**, cross-origin `PATCH` (`Origin: https://evil.example`) -> **`403`**.
  2. **Bundled Fixture + Eval + Lifecycle (`20261206T155753Z-demo-photo-editor`):** `evaluation.json` passed **`20/20`** (`passed_gates: true`); `PATCH` `approved_for_execution` on `research_queue` blocked with **`409 Conflict`**, `approved_for_research` allowed (`200`, `execution_eligible: false`), and `approved_for_execution` on `qualified` succeeded (`200`, `execution_eligible: true`).
  3. **Live Discovery + Full Multi-Source Pipeline (`20261206T155839Z-todoist`):** `POST /api/discover` returned live reachable competitors with zero directory/listicle noise; `POST /api/runs` fetched **`12` live HTTPS pages** (`0` collection/LLM errors, `28.1s`) across **6 source types** (`app_store_review`, `community_thread`, `trends`, `voc_excerpt`, `website`, `youtube_public`) and produced **`2` active experiments** (`opp-001` `qualified`, score `36`).
  4. **Bot-Blocked Product & No-VoC Guard (`20261206T155953Z-perplexus-epic-maze`):** Accurately logged `rainbowtoyz.com` **`HTTP 429`** without bypassing bot protection, prevented YouTube-only demand from falsely reaching `active` (`active: 0`, `research_queue: 1`), and blocked execution approval with **`409 Conflict`**.
