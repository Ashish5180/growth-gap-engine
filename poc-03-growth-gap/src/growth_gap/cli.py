"""CLI entry point and synchronous end-to-end POC 03 pipeline."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Callable
import httpx

from .collector import (
    DnsResolver,
    EvidenceRegistry,
    UnsafeURLError,
    _default_dns_resolver,
    collect_web_evidence,
    create_safe_http_client,
    probe_url_reachability,
    validate_public_url,
)
from .config import Settings
from .engine import (
    build_comparison_matrix,
    discover_candidates_with_llm,
    enrich_product_from_evidence,
    evaluate_claims,
    extract_competitor_profile,
    generate_opportunities,
    load_prompt,
    rank_opportunities,
    score_competitor_relevance,
    validate_opportunity,
)
from .llm import BoundedLLMClient
from .providers import (
    build_discovery_queries,
    canonicalize_url,
    confirm_candidates,
    fetch_app_store_reviews,
    fetch_hn_demand,
    fetch_public_youtube_demand,
    hits_to_candidates,
    load_funnel_summary,
    load_manual_sources,
    load_product_input,
    search_tavily,
)
from .report import write_run_artifacts
from .schemas import CollectionError, CompetitorProfile, LabeledClaimCase, RunManifest, utc_now_iso


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _discover_grounded_candidates(
    product,
    own_ev,
    cfg: Settings,
    llm: BoundedLLMClient,
    client: httpx.Client,
    dns_resolver: DnsResolver,
) -> tuple[list, int, list[str]]:
    """Run bounded Tavily search + SSRF/reachability checks, topping up with LLM discovery if <3 found."""
    notes: list[str] = []
    search_calls_used = 0
    candidates = []
    seen_domains: set[str] = set()

    if cfg.search_provider == "tavily":
        queries = build_discovery_queries(product, max_queries=min(3, cfg.max_search_calls))
        hits, search_calls_used, search_errs = search_tavily(queries, cfg, client=client)
        notes.extend(search_errs)
        for cand in hits_to_candidates(hits, str(product.url)):
            try:
                validate_public_url(cand.url, dns_resolver=dns_resolver)
            except UnsafeURLError as exc:
                notes.append(f"Skipped candidate {cand.domain}: {exc}")
                continue
            status = probe_url_reachability(cand.url, client, cfg, dns_resolver=dns_resolver)
            seen_domains.add(cand.domain)
            candidates.append(cand.model_copy(update={"fetch_status": status}))

    if len(candidates) < 3:
        llm_cands, llm_notes = discover_candidates_with_llm(
            product, own_ev, llm, dns_resolver=dns_resolver, http_client=client, settings=cfg
        )
        notes.extend(llm_notes)
        for cand in llm_cands:
            if cand.domain not in seen_domains:
                seen_domains.add(cand.domain)
                candidates.append(cand)

    candidates.sort(key=lambda c: (0 if c.fetch_status == "ok" else 1 if c.fetch_status == "untested" else 2))
    selected = [
        c.model_copy(update={"competitor_id": f"comp-{idx:02d}"})
        for idx, c in enumerate(candidates[:5], start=1)
    ]
    return selected, search_calls_used, notes


def run_pipeline(
    product_path: str | Path,
    sources_path: str | Path | None = None,
    funnel_path: str | Path | None = None,
    eval_path: str | Path | None = None,
    out_root: str | Path = "runs",
    settings: Settings | None = None,
    auto_confirm: bool = False,
    http_client: httpx.Client | None = None,
    llm_client: BoundedLLMClient | None = None,
    dns_resolver: DnsResolver = _default_dns_resolver,
    input_fn: Callable[[str], str] = input,
) -> tuple[Path, dict[str, Path]]:
    started_at = utc_now_iso()
    t0 = time.monotonic()
    cfg = settings or Settings.from_env()
    if cfg.paid_services_enabled:
        raise ValueError("PAID_SERVICES_ENABLED=true is blocked by POC 03 budget policy.")

    product = load_product_input(product_path)
    funnel = load_funnel_summary(funnel_path)

    root = _repo_root()
    extract_prompt, extract_ver = load_prompt(root / "prompts" / "extract_profile.txt")
    gaps_prompt, gaps_ver = load_prompt(root / "prompts" / "identify_gaps.txt")

    registry = EvidenceRegistry()
    candidates = []
    inspect_urls: dict[str, list[str]] = {}
    run_limitations: list[str] = []
    search_calls_used = 0

    if sources_path is not None:
        candidates, inspect_urls, preloaded = load_manual_sources(sources_path, product)
        for ev in preloaded:
            registry.add_existing(ev)

    own_http = http_client is None
    client = http_client or create_safe_http_client(cfg, dns_resolver=dns_resolver)
    pages_fetched = 0
    collection_errors: list[CollectionError] = []
    llm = llm_client or BoundedLLMClient(cfg)

    try:
        # Auto-fetch company product pages when a real live URL is supplied and not already preloaded.
        _, prod_domain = canonicalize_url(str(product.url))
        has_own_site_ev = any(
            ev.source_type in {"website", "local_snapshot"} for ev in registry.for_entity(product.product_id)
        )
        if prod_domain and not prod_domain.endswith("example.com") and not has_own_site_ev:
            fetched_own, own_errs = collect_web_evidence(
                entity_id=product.product_id,
                urls=[str(product.url)],
                registry=registry,
                settings=cfg,
                client=client,
                market=product.market,
                pages_budget_remaining=min(3, cfg.max_pages),
                dns_resolver=dns_resolver,
                auto_subpages=2,
            )
            pages_fetched += fetched_own
            collection_errors.extend(own_errs)

        if not candidates:
            own_ev = [ev for ev in registry.for_entity(product.product_id) if ev.source_type in {"website", "local_snapshot"}]
            discovered, search_calls_used, disc_notes = _discover_grounded_candidates(
                product, own_ev, cfg, llm, client, dns_resolver
            )
            run_limitations.extend(disc_notes)
            candidates = discovered
            for cand in candidates:
                inspect_urls[cand.competitor_id] = cand.source_urls

        confirmed = confirm_candidates(candidates, auto_confirm=auto_confirm, input_fn=input_fn)
        if len(confirmed) < 3:
            run_limitations.append(f"Only {len(confirmed)} confirmed competitor(s); target is 3-5.")

        for cand in confirmed:
            remaining = cfg.max_pages - pages_fetched
            if remaining <= 0:
                run_limitations.append(f"Reached MAX_PAGES={cfg.max_pages}; skipped remaining web fetches.")
                break
            urls = inspect_urls.get(cand.competitor_id, [cand.url])
            if not urls:
                continue
            fetched, errs = collect_web_evidence(
                entity_id=cand.competitor_id,
                urls=urls,
                registry=registry,
                settings=cfg,
                client=client,
                market=product.market,
                pages_budget_remaining=remaining,
                dns_resolver=dns_resolver,
                auto_subpages=2,
            )
            pages_fetched += fetched
            collection_errors.extend(errs)

        if prod_domain and not prod_domain.endswith(("example.com", "example.org")):
            yt_queries = build_discovery_queries(product, max_queries=1)
            for loader_res in (
                fetch_public_youtube_demand(yt_queries, product, client=client, settings=cfg),
                fetch_hn_demand(product, client=client),
                fetch_app_store_reviews(product, client=client),
            ):
                ev_list, dem_notes = loader_res
                for ev in ev_list:
                    registry.add_existing(ev)
                run_limitations.extend(dem_notes)
    finally:
        if own_http:
            client.close()

    own_site_evidence = [
        ev for ev in registry.for_entity(product.product_id) if ev.source_type in {"website", "local_snapshot"}
    ]
    own_profile = None
    if own_site_evidence and (not product.features or not product.monetization_model or not product.category.strip()):
        product, own_profile = enrich_product_from_evidence(product, own_site_evidence, registry, llm, extract_prompt)

    profiles: list[CompetitorProfile] = []
    for cand in confirmed:
        ev_items = registry.for_entity(cand.competitor_id)
        prof = extract_competitor_profile(cand, ev_items, registry, llm, extract_prompt)
        profiles.append(score_competitor_relevance(product, prof, ev_items))

    irrelevant_count = sum(1 for p in profiles if p.type == "irrelevant")
    if irrelevant_count:
        run_limitations.append(
            f"Excluded {irrelevant_count} irrelevant candidate(s) from comparison matrix via 7-criteria relevance rubric."
        )

    matrix = build_comparison_matrix(product, profiles, registry, own_profile=own_profile)
    drafts = generate_opportunities(product, matrix, registry, llm, gaps_prompt, funnel=funnel)
    validated = [validate_opportunity(opp, registry, product, matrix=matrix)[0] for opp in drafts]
    active, research, rejected = rank_opportunities(validated)

    evaluation = None
    if eval_path is not None:
        raw_cases = json.loads(Path(eval_path).read_text(encoding="utf-8"))
        cases = [LabeledClaimCase.model_validate(item) for item in raw_cases]
        evaluation = evaluate_claims(cases, registry)

    if not active:
        run_limitations.append("No opportunity met all evidence and demand gates; review research_queue.")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"-{product.product_id}"
    manifest = RunManifest(
        run_id=run_id,
        product_id=product.product_id,
        started_at=started_at,
        completed_at=utc_now_iso(),
        elapsed_seconds=round(time.monotonic() - t0, 3),
        search_provider=cfg.search_provider,
        llm_provider=cfg.llm_provider,
        llm_model=cfg.active_llm_model,
        prompt_versions={"extract_profile": extract_ver, "identify_gaps": gaps_ver},
        search_calls_used=search_calls_used,
        pages_fetched=pages_fetched,
        llm_calls_used=llm.calls_used,
        collection_errors=collection_errors,
        llm_errors=llm.errors,
        limitations=run_limitations,
    )

    run_dir = Path(out_root) / run_id
    paths = write_run_artifacts(
        run_dir=run_dir,
        product=product,
        manifest=manifest,
        evidence=registry.all(),
        profiles=profiles,
        matrix=matrix,
        active=active,
        research=research,
        rejected=rejected,
        evaluation=evaluation,
    )
    return run_dir, paths


def discover_only(
    product_path: str | Path,
    settings: Settings | None = None,
    http_client: httpx.Client | None = None,
    llm_client: BoundedLLMClient | None = None,
    dns_resolver: DnsResolver = _default_dns_resolver,
) -> dict[str, object]:
    """Fetch product page for context and return verified candidate competitors without full run."""
    cfg = settings or Settings.from_env()
    if cfg.paid_services_enabled:
        raise ValueError("PAID_SERVICES_ENABLED=true is blocked by POC 03 budget policy.")
    product = load_product_input(product_path)
    registry = EvidenceRegistry()
    notes: list[str] = []

    own_http = http_client is None
    client = http_client or create_safe_http_client(cfg, dns_resolver=dns_resolver)
    llm = llm_client or BoundedLLMClient(cfg)
    try:
        _, prod_domain = canonicalize_url(str(product.url))
        if prod_domain and not prod_domain.endswith("example.com"):
            _, errs = collect_web_evidence(
                entity_id=product.product_id,
                urls=[str(product.url)],
                registry=registry,
                settings=cfg,
                client=client,
                market=product.market,
                pages_budget_remaining=2,
                dns_resolver=dns_resolver,
                auto_subpages=1,
            )
            notes.extend(f"{e.url}: {e.reason}" for e in errs)

        own_ev = registry.for_entity(product.product_id)
        candidates, _, disc_notes = _discover_grounded_candidates(
            product, own_ev, cfg, llm, client, dns_resolver
        )
        notes.extend(disc_notes)
    finally:
        if own_http:
            client.close()
    notes.extend(llm.errors)

    return {
        "candidates": [c.model_dump(mode="json") for c in candidates],
        "notes": notes,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="POC 03: Competitor & Growth Gap Intelligence CLI")
    parser.add_argument("--product", required=True, help="Path to ProductInput JSON")
    parser.add_argument("--sources", default=None, help="Path to manual sources JSON")
    parser.add_argument("--funnel", default=None, help="Optional path to POC 02 FunnelSummary JSON")
    parser.add_argument("--eval", dest="eval_path", default=None, help="Optional labeled claim evaluation JSON")
    parser.add_argument("--out-dir", default="runs", help="Directory for run artifacts")
    parser.add_argument("--yes", action="store_true", help="Auto-confirm discovered candidates")
    parser.add_argument("--discover-only", action="store_true", help="Print discovered competitor candidates JSON and exit")
    args = parser.parse_args(argv)

    if args.discover_only:
        print(json.dumps(discover_only(args.product), indent=2))
        return 0

    run_dir, paths = run_pipeline(
        product_path=args.product,
        sources_path=args.sources,
        funnel_path=args.funnel,
        eval_path=args.eval_path,
        out_root=args.out_dir,
        auto_confirm=args.yes,
    )
    print(f"Run complete: {run_dir}")
    print(f"Report: {paths['report']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
