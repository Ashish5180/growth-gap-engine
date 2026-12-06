# POC 03 | Competitor & Growth Gap Intelligence

Local-first, evidence-grounded pipeline that maps verified competitor positioning, monetization, and demand signals into ranked organic acquisition experiments.

## Setup

```bash
cd poc-03-growth-gap
uv sync
cp .env.example .env
```

Add your API keys in `.env`:

```dotenv
SEARCH_PROVIDER=tavily        # or "manual"
TAVILY_API_KEY=               # optional free-tier Tavily key
YOUTUBE_API_KEY=              # optional free-quota YouTube Data API v3 key
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_api_key_here
GEMINI_MODEL=gemini-flash-lite-latest
```

(Or set `LLM_PROVIDER=ollama` with `ollama pull qwen2.5:7b` for local inference.)

## Run

Run with the bundled offline example fixtures (product, manual snapshots, VoC note, Google Trends CSV, optional POC 02 funnel, and 20-claim evaluation set):

```bash
PYTHONPATH=src .venv/bin/python -m growth_gap.cli \
  --product inputs/product.example.json \
  --sources inputs/sources.example.json \
  --funnel inputs/funnel.example.json \
  --eval inputs/eval_claims.example.json \
  --yes
```

Outputs are written to `runs/<run_id>/`:
- `manifest.json`
- `evidence.jsonl`
- `competitors.json`
- `comparison.json`
- `opportunities.json`
- `report.md`
- `evaluation.json`

## Test & Benchmark

```bash
PYTHONPATH=src .venv/bin/pytest -v
PYTHONPATH=src .venv/bin/python -m growth_gap.benchmark --compare
```

## Integrations

Versioned (`v1.0`) adapters and contracts for `POC 01` (Product Intelligence), `POC 02` (Funnel & Attribution), `POC 04` (ASO & Keywords), `POC 05` (Audience & Channels), and `POC 06` (Core Growth Strategy) live in `src/growth_gap/integrations.py`.

## Cost, limits & scope

- `PAID_SERVICES_ENABLED=false` is enforced by default; setting it `true` aborts execution.
- Hard run caps (`MAX_SEARCH_CALLS=10`, `MAX_PAGES=20`, `MAX_PAGE_CHARS=10000`, `MAX_LLM_CALLS=12`) prevent runaway calls.
- SSRF guard pins resolved public IPs on the transport (`SafeNetworkBackend`) to block DNS rebinding TOCTOU, blocks private/loopback/link-local IPs across redirect hops, enforces streaming 2 MB decompression caps, neutralizes indirect prompt injection tags in `<evidence>`, and redacts API keys from errors/logs.
- Semantic claim verification (`verify_claim_semantics` + bounded LLM audit) checks claim kind (`factual_observation` / `interpretation` / `hypothesis`), numeric/currency fidelity, polarity, and entailment; unsupported or contradictory claims are downgraded or dropped.
- Competitor relevance uses a 7-criterion rubric (`score_competitor_relevance`); `irrelevant` results are excluded, and unobserved fields stay `"not observed"` (`status="unknown"`).
- Execution eligibility is strictly separated from qualification and research approval: only `qualified` opportunities with `approved_for_execution` become `execution_eligible=true`.
