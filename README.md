# Growth Gap Engine

Evidence-grounded **Competitor & Growth Gap Intelligence Engine** and **Growth Gap Workbench** (`POC 03`) for identifying verified market gaps and human-approved organic acquisition experiments at **₹0 incremental API cost**.

---

## Architecture

| Component | Stack | Purpose |
|---|---|---|
| **Intelligence Engine** | Python 3.12, Pydantic v2, `httpx`, `trafilatura` | Bounded competitor discovery, SSRF-safe scraping, semantic claim validation, demand strength gating, deterministic ICE ranking, and POC adapters ([poc-03-growth-gap/](poc-03-growth-gap/README.md)) |
| **Growth Gap Workbench** | Next.js 16.5, React 19, TypeScript, Tailwind CSS v4 | Light-mode operator UI for launching analyses, inspecting supporting quotes in raw excerpts, reviewing competitor matrices, and managing research vs. execution approvals ([web/](web/README.md)) |

### Key Guarantees
- **Zero-Spend & Bounded Execution:** `PAID_SERVICES_ENABLED=false` enforced; strict defaults cap `MAX_SEARCH_CALLS=10`, `MAX_PAGES=20`, `MAX_PAGE_CHARS=10000`, `MAX_LLM_CALLS=12`, and `2 MB` streaming response size.
- **SSRF & Injection Hardening:** `SafeNetworkBackend` validates every resolved DNS IP as public (`_assert_public_ip`), prioritizes IPv4 over IPv6 on dual-stack networks, pins public IPs at socket connect time against DNS-rebinding TOCTOU, neutralizes `<evidence>` tag breakouts / bidi characters, and redacts API keys from errors/logs.
- **Semantic Claim Validation:** Distinguishes factual observations, interpretations, and hypotheses; catches numeric/currency mismatches, polarity flips, and unsupported interpretive leaps alongside verbatim quote checks.
- **Competitor & Market Gap Rigor:** Scores competitors across 7 criteria (`0–100`), excludes `irrelevant` candidates without padding fixed counts, represents missing competitor fields honestly as `"not observed"` (`Not listed on site`), and guards against false absence inferences.
- **Multi-Source Zero-Cost Demand:** Combines manual customer notes (`sample_size` + metadata), Hacker News Algolia threads, Apple App Store public RSS reviews, Google Trends `.csv` exports (strictly treated as `0–100` relative index), and optional YouTube Data API v3 (`YOUTUBE_API_KEY`). Caps isolated single complaints (`sample_size=1`), Trends-only, and YouTube-titles-only signals at `confidence <= 2`.
- **Lifecycle Separation:** Strictly separates evidence qualification (`qualified`, `needs_review`, `research_queue`, `rejected`), human approval (`approved_for_research`, `approved_for_execution`, `rejected`), and `execution_eligible`. Next.js `PATCH` returns `HTTP 409 Conflict` if execution approval is attempted on non-qualified items.
- **Cross-POC Readiness (`v1.0`):** Typed adapters and contracts for `POC 01` (Product), `POC 02` (Funnel & Attribution), `POC 04` (ASO/Keywords), `POC 05` (Audience & Channels), and `POC 06` (Core Growth Strategy) in `poc-03-growth-gap/src/growth_gap/integrations.py`.

---

## Quickstart

### 1. Configure & Run the Python Engine
```bash
cd poc-03-growth-gap
uv sync
cp .env.example .env
```

Edit `poc-03-growth-gap/.env`:
```dotenv
SEARCH_PROVIDER=tavily        # or "manual"
TAVILY_API_KEY=               # optional free-tier Tavily key
YOUTUBE_API_KEY=              # optional free-quota YouTube Data API v3 key
LLM_PROVIDER=gemini           # or "ollama" for local inference
GEMINI_API_KEY=               # Gemini REST API key
GEMINI_MODEL=gemini-flash-lite-latest
PAID_SERVICES_ENABLED=false
```

Run the bundled offline example (includes VoC, Google Trends CSV, POC 02 funnel, and 20-claim evaluation):
```bash
PYTHONPATH=src .venv/bin/python -m growth_gap.cli \
  --product inputs/product.example.json \
  --sources inputs/sources.example.json \
  --funnel inputs/funnel.example.json \
  --eval inputs/eval_claims.example.json \
  --yes
```

### 2. Run the Growth Gap Workbench UI
```bash
cd web
npm install
npm run build
npm run start -- -p 3033
```
Open `http://localhost:3033` to launch live URL analyses, paste fallback text for bot-protected (`403`/`429`) domains, review plain-language competitor matrices & evidence quotes, and approve research or execution.

---

## Verification & Benchmark Results

- **Python Unit & Integration Suite:** `PYTHONPATH=src .venv/bin/pytest -q` -> **`31 passed`**
- **Web Checks:** `npm run lint`, `npx tsc --noEmit`, and `npm run build` (`Next.js 16.5.0` Turbopack + Cache Components) passed cleanly
- **10-Product Reproducible Benchmark (`PYTHONPATH=src .venv/bin/python -m growth_gap.benchmark --compare`):**

| Metric | Baseline | Hardened (Current) |
|---|---:|---:|
| Competitor precision | `0.9091` | `1.0000` |
| Competitor recall | `1.0000` | `1.0000` |
| Semantic claim correctness rate | `0.2857` | `1.0000` |
| Unsupported claim pass-through rate | `0.7143` | `0.0000` |
| Demand & gap gate accuracy | `0.5000` | `1.0000` |
| Invalid execution-eligibility rate | `1.0000` | `0.0000` |
| Qualified 18-field actionability | `0.0000` | `1.0000` |
| Prompt injection neutralized rate | `0.0000` | `1.0000` |
| Incremental API cost | `0.0 INR` | `0.0 INR` |

---

## Repository Structure

```text
├── README.md                  # Project overview & quickstart
├── POC-03-PLAN.md             # Original architecture & gate specification
├── POC-03-OUTCOMES.md         # Verified hardening, benchmark & E2E outcomes
├── poc-03-growth-gap/         # Python intelligence engine, CLI, prompts, tests & benchmark
│   ├── src/growth_gap/        # collector, providers, engine, cli, llm, benchmark, integrations
│   ├── prompts/               # Versioned extraction & gap prompts (v1.1 / v1.2)
│   ├── inputs/                # Offline example fixtures & Trends CSV
│   ├── eval/                  # 10-product accuracy & security benchmark dataset
│   └── tests/                 # 31 automated unit & integration tests
└── web/                       # Next.js 16.5 Growth Gap Workbench UI & API routes
```
