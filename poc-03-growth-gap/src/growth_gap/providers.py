"""Input loading, competitor discovery, and manual/Trends/Tavily providers."""

from datetime import datetime, timezone
import csv
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Callable
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
import httpx

from .config import Settings, redact_secrets
from .schemas import Candidate, DemandMetadata, Evidence, FunnelSummary, ProductInput, SearchHit, SourceType


_LISTICLE_RE = re.compile(r"\b(best|top-\d+|alternatives|competitors?|vs-|reviews|compare)\b", re.IGNORECASE)
_AGGREGATOR_DOMAINS = {
    "reddit.com",
    "quora.com",
    "youtube.com",
    "medium.com",
    "g2.com",
    "capterra.com",
    "getapp.com",
    "trustpilot.com",
    "trustradius.com",
    "softwareadvice.com",
    "producthunt.com",
    "alternativeto.net",
    "sourceforge.net",
    "slashdot.org",
    "rocketreach.co",
    "zoominfo.com",
    "crunchbase.com",
    "owler.com",
    "tracxn.com",
    "cbinsights.com",
    "pitchbook.com",
    "apollo.io",
    "craft.co",
    "similarweb.com",
    "semrush.com",
    "wikipedia.org",
    "en.wikipedia.org",
    "apps.apple.com",
    "play.google.com",
    "linkedin.com",
    "x.com",
    "twitter.com",
    "github.com",
    "forbes.com",
    "techradar.com",
    "pcmag.com",
    "zapier.com",
}
_BLOG_PATH_RE = re.compile(r"^/(?:blog|articles|news|resources|guides|compare|alternatives)(?:/|$)", re.IGNORECASE)
_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "fbclid", "gclid"}


def load_product_input(path: str | Path) -> ProductInput:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return ProductInput.model_validate(data)


def load_funnel_summary(path: str | Path | None) -> FunnelSummary | None:
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return FunnelSummary.model_validate(data)


def canonicalize_url(raw_url: str) -> tuple[str, str]:
    parsed = urlparse(raw_url.strip())
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    clean_query = urlencode([(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in _TRACKING_PARAMS])
    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    canonical = urlunparse((scheme, netloc, path, "", clean_query, ""))
    return canonical, netloc


def is_editorial_listicle(url: str, title: str) -> bool:
    return bool(_LISTICLE_RE.search(url) or _LISTICLE_RE.search(title))


def build_discovery_queries(product: ProductInput, max_queries: int = 10) -> list[str]:
    topic = product.category.strip() or product.name.strip()
    queries: list[str] = [
        f"{topic} alternatives",
        f"{product.name} competitors",
    ]
    for aud in product.audience_hypotheses[:3]:
        queries.append(f"{topic} tool for {aud}")
    for feat in product.features[:3]:
        if product.audience_hypotheses:
            queries.append(f"{feat} app for {product.audience_hypotheses[0]}")
        else:
            queries.append(f"{feat} {topic} tool")
    deduped = list(dict.fromkeys(q.strip() for q in queries if q.strip()))
    return deduped[:max_queries]


def search_tavily(
    queries: list[str],
    settings: Settings,
    client: httpx.Client | None = None,
) -> tuple[list[SearchHit], int, list[str]]:
    """Bounded Tavily search adapter; returns hits, calls_used, and errors."""
    if not settings.tavily_api_key:
        return [], 0, ["TAVILY_API_KEY missing; skipped live search"]

    hits: list[SearchHit] = []
    errors: list[str] = []
    calls = 0
    own_client = client is None
    http = client or httpx.Client(timeout=settings.http_timeout_seconds)
    try:
        for query in queries[: settings.max_search_calls]:
            calls += 1
            try:
                resp = http.post(
                    "https://api.tavily.com/search",
                    json={"api_key": settings.tavily_api_key, "query": query, "max_results": 5},
                )
                resp.raise_for_status()
                for item in resp.json().get("results", []):
                    hits.append(
                        SearchHit(
                            title=item.get("title", ""),
                            url=item.get("url", ""),
                            snippet=item.get("content", ""),
                            query=query,
                            source="tavily",
                        )
                    )
            except Exception as exc:
                errors.append(redact_secrets(f"tavily query failed ({query}): {exc}", settings))
                break
    finally:
        if own_client:
            http.close()
    return hits, calls, errors


def hits_to_candidates(hits: list[SearchHit], product_url: str) -> list[Candidate]:
    _, own_domain = canonicalize_url(product_url)
    seen_domains: set[str] = {own_domain}
    candidates: list[Candidate] = []
    for hit in hits:
        if not hit.url.startswith(("http://", "https://")):
            continue
        canon_url, domain = canonicalize_url(hit.url)
        if not domain or domain in seen_domains:
            continue
        if domain in _AGGREGATOR_DOMAINS or any(domain.endswith(f".{agg}") for agg in _AGGREGATOR_DOMAINS):
            continue
        if is_editorial_listicle(canon_url, hit.title):
            continue
        parsed_path = urlparse(canon_url).path
        if _BLOG_PATH_RE.search(parsed_path):
            canon_url = f"https://{domain}/"
        seen_domains.add(domain)
        idx = len(candidates) + 1
        name = hit.title.split("|")[0].split("-")[0].strip() or domain
        candidates.append(
            Candidate(
                competitor_id=f"comp-{idx:02d}",
                name=name[:80],
                url=canon_url,
                domain=domain,
                competitor_type="unknown",
                relevance_reason=f"Discovery query '{hit.query}': {hit.snippet[:140]}",
                source_urls=[canon_url],
                confirmed=False,
            )
        )
    return candidates


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def parse_trends_csv_text(raw_csv: str, label: str = "trends.csv", market: str | None = None) -> tuple[str, list[str]]:
    """Parse Google Trends CSV text into an attributed relative-interest summary."""
    lines = raw_csv.splitlines()
    non_empty = [line for line in lines if line.strip()]
    if len(non_empty) < 2:
        raise ValueError(f"Trends CSV has insufficient rows: {label}")

    header_idx = next(
        (i for i, row in enumerate(non_empty) if row.lower().startswith(("week,", "month,", "day,", "category:"))),
        1 if len(non_empty) > 2 else 0,
    )
    if non_empty[header_idx].lower().startswith("category:") and header_idx + 1 < len(non_empty):
        header_idx += 1

    reader = csv.DictReader(non_empty[header_idx:])
    rows = list(reader)
    if not rows or not reader.fieldnames or len(reader.fieldnames) < 2:
        raise ValueError(f"Could not parse columns in Trends CSV: {label}")

    date_col = reader.fieldnames[0]
    terms = reader.fieldnames[1:]
    stats: list[str] = []
    for term in terms:
        vals = []
        for row in rows:
            raw = (row.get(term) or "").strip()
            if raw == "<1":
                vals.append(0.5)
            elif raw.isdigit():
                vals.append(float(raw))
        if vals:
            stats.append(f"{term}: mean={sum(vals)/len(vals):.1f}, latest={vals[-1]:.1f}, max={max(vals):.1f}")

    window = f"{rows[0].get(date_col, '?')} to {rows[-1].get(date_col, '?')}"
    summary = (
        f"Google Trends relative interest (0-100 index, NOT search volume) for market={market or 'unspecified'}, "
        f"window={window}, rows={len(rows)}: " + "; ".join(stats)
    )
    limitations = ["Google Trends reports relative interest (0-100), not absolute search volume or purchase intent."]
    return summary, limitations


def parse_trends_csv(csv_path: Path, market: str | None = None) -> tuple[str, list[str]]:
    return parse_trends_csv_text(csv_path.read_text(encoding="utf-8"), label=str(csv_path), market=market)


def _freshness_days(published_at: str | None) -> int | None:
    if not published_at:
        return None
    try:
        dt = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0, (datetime.now(timezone.utc) - dt).days)
    except ValueError:
        return None


def fetch_public_youtube_demand(
    queries: list[str],
    product: ProductInput,
    client: httpx.Client | None = None,
    settings: Settings | None = None,
    max_results: int = 5,
) -> tuple[list[Evidence], list[str]]:
    """Optional free-quota YouTube Data API v3 demand probe; returns empty cleanly if key absent."""
    api_key = ((settings.youtube_api_key if settings else "") or os.getenv("YOUTUBE_API_KEY", "")).strip()
    if not api_key or not queries:
        return [], []
    own_client = client is None
    http = client or httpx.Client(timeout=15.0)
    items: list[Evidence] = []
    notes: list[str] = []
    try:
        q = queries[0]
        resp = http.get(
            "https://www.googleapis.com/youtube/v3/search",
            params={"part": "snippet", "q": q, "type": "video", "maxResults": max_results, "key": api_key},
        )
        resp.raise_for_status()
        raw_items = resp.json().get("items", [])
        if raw_items:
            titles = [it.get("snippet", {}).get("title", "") for it in raw_items if it.get("snippet")]
            pub_dates = [it.get("snippet", {}).get("publishedAt") for it in raw_items if it.get("snippet")]
            freshness = min((d for p in pub_dates if (d := _freshness_days(p)) is not None), default=None)
            excerpt = f"Public YouTube search results for '{q}' (sample={len(titles)}, engagement signal only): " + " | ".join(titles)
            items.append(
                Evidence(
                    evidence_id="ev-yt-001",
                    entity_id=product.product_id,
                    source_url=f"https://www.youtube.com/results?search_query={q.replace(' ', '+')}",
                    source_type="youtube_public",
                    published_at=next((p for p in pub_dates if p), None),
                    excerpt=excerpt,
                    content_hash=_sha256(excerpt),
                    collection_method="youtube_data_api_v3",
                    market=product.market,
                    demand_meta=DemandMetadata(
                        sample_size=len(titles),
                        reliability="medium" if len(titles) >= 3 else "low",
                        geo_relevance=product.market,
                        freshness_days=freshness,
                        is_isolated_complaint=False,
                    ),
                    limitations=["YouTube video titles reflect content supply/interest, not verified subscription conversion."],
                )
            )
    except Exception as exc:
        notes.append(redact_secrets(f"YouTube public demand probe skipped: {exc}", settings))
    finally:
        if own_client:
            http.close()
    return items, notes


def fetch_hn_demand(
    product: ProductInput,
    client: httpx.Client | None = None,
    max_hits: int = 5,
) -> tuple[list[Evidence], list[str]]:
    """Zero-auth Hacker News Algolia discussion search for community demand/feedback."""
    q = f"{product.name} {product.category}".strip()[:80]
    if not q:
        return [], []
    own_client = client is None
    http = client or httpx.Client(timeout=15.0)
    items: list[Evidence] = []
    notes: list[str] = []
    try:
        resp = http.get(
            "https://hn.algolia.com/api/v1/search",
            params={"query": q, "tags": "story", "hitsPerPage": max_hits},
        )
        resp.raise_for_status()
        hits = resp.json().get("hits", [])
        name_tok = product.name.strip().lower()
        cat_toks = [w for w in re.findall(r"[a-z]{4,}", product.category.lower())]
        matched = []
        for h in hits:
            title = (h.get("title") or "").strip()
            body = (h.get("story_text") or "").strip()
            combined = f"{title} {body}".lower()
            if name_tok in combined or any(tok in combined for tok in cat_toks[:3]):
                matched.append(h)
        if matched:
            total_comments = sum(int(h.get("num_comments") or 0) for h in matched) + len(matched)
            pub_dates = [h.get("created_at") for h in matched if h.get("created_at")]
            freshness = min((d for p in pub_dates if (d := _freshness_days(p)) is not None), default=None)
            snippets = [
                f"{(h.get('title') or '').strip()} ({h.get('points') or 0} pts, {h.get('num_comments') or 0} comments)"
                for h in matched[:5]
            ]
            excerpt = f"Public Hacker News threads for '{q}' (threads={len(matched)}, total_engagement={total_comments}): " + " | ".join(snippets)
            first_id = matched[0].get("objectID") or ""
            items.append(
                Evidence(
                    evidence_id="ev-hn-001",
                    entity_id=product.product_id,
                    source_url=f"https://news.ycombinator.com/item?id={first_id}" if first_id else "https://hn.algolia.com/",
                    source_type="community_thread",
                    published_at=pub_dates[0] if pub_dates else None,
                    excerpt=excerpt,
                    content_hash=_sha256(excerpt),
                    collection_method="hn_algolia_api",
                    market=product.market,
                    demand_meta=DemandMetadata(
                        sample_size=total_comments,
                        reliability="high" if total_comments >= 10 else "medium" if total_comments >= 3 else "low",
                        geo_relevance=product.market,
                        freshness_days=freshness,
                        is_isolated_complaint=(len(matched) == 1 and total_comments <= 1),
                    ),
                    limitations=["HN discussions over-index on technical users; validate against non-technical ICPs."],
                )
            )
    except Exception as exc:
        notes.append(f"HN community demand probe skipped: {exc}")
    finally:
        if own_client:
            http.close()
    return items, notes


def fetch_app_store_reviews(
    product: ProductInput,
    client: httpx.Client | None = None,
    max_reviews: int = 8,
) -> tuple[list[Evidence], list[str]]:
    """Zero-auth official Apple App Store lookup + RSS review collector when an exact app match exists."""
    name = product.name.strip()
    if len(name) < 3:
        return [], []
    mkt = product.market.strip().lower()
    country = "gb" if mkt == "uk" else (mkt if len(mkt) == 2 and mkt.isalpha() else "us")
    own_client = client is None
    http = client or httpx.Client(timeout=15.0)
    items: list[Evidence] = []
    notes: list[str] = []
    try:
        search_resp = http.get(
            "https://itunes.apple.com/search",
            params={"term": name, "entity": "software", "country": country, "limit": 3},
        )
        search_resp.raise_for_status()
        results = search_resp.json().get("results", [])
        name_lower = name.lower()
        match = next(
            (r for r in results if name_lower in str(r.get("trackName", "")).lower()),
            None,
        )
        if match and match.get("trackId"):
            track_id = match["trackId"]
            rss_url = f"https://itunes.apple.com/{country}/rss/customerreviews/id={track_id}/sortby=mostrecent/json"
            rss_resp = http.get(rss_url)
            rss_resp.raise_for_status()
            entries = rss_resp.json().get("feed", {}).get("entry", [])
            if isinstance(entries, dict):
                entries = [entries]
            reviews = []
            pub_dates: list[str] = []
            for entry in entries:
                content = (entry.get("content", {}) or {}).get("label", "").strip()
                rating = (entry.get("im:rating", {}) or {}).get("label", "").strip()
                title = (entry.get("title", {}) or {}).get("label", "").strip()
                updated = (entry.get("updated", {}) or {}).get("label")
                if content and rating:
                    reviews.append(f"[{rating}★] {title}: {content[:220]}")
                    if updated:
                        pub_dates.append(str(updated))
                if len(reviews) >= max_reviews:
                    break
            if reviews:
                freshness = min((d for p in pub_dates if (d := _freshness_days(p)) is not None), default=None)
                excerpt = (
                    f"Public App Store reviews for '{match.get('trackName')}' ({country.upper()}, sample={len(reviews)}): "
                    + " | ".join(reviews)
                )
                items.append(
                    Evidence(
                        evidence_id="ev-asr-001",
                        entity_id=product.product_id,
                        source_url=str(match.get("trackViewUrl") or rss_url),
                        source_type="app_store_review",
                        published_at=pub_dates[0] if pub_dates else None,
                        excerpt=excerpt,
                        content_hash=_sha256(excerpt),
                        collection_method="itunes_rss_reviews",
                        market=country.upper(),
                        demand_meta=DemandMetadata(
                            sample_size=len(reviews),
                            reliability="high" if len(reviews) >= 5 else "medium" if len(reviews) >= 3 else "low",
                            geo_relevance=country.upper(),
                            freshness_days=freshness,
                            is_isolated_complaint=(len(reviews) == 1),
                        ),
                        limitations=["Public App Store RSS reflects most recent regional iOS reviews, not all platforms."],
                    )
                )
    except Exception as exc:
        notes.append(f"App Store review probe skipped: {exc}")
    finally:
        if own_client:
            http.close()
    return items, notes


def load_manual_sources(
    sources_path: str | Path,
    product: ProductInput,
) -> tuple[list[Candidate], dict[str, list[str]], list[Evidence]]:
    """Load pre-approved candidates, target URLs, local HTML/text snapshots, VoC/reviews/community, and Trends CSV."""
    path = Path(sources_path)
    base_dir = path.parent
    raw = json.loads(path.read_text(encoding="utf-8"))

    candidates: list[Candidate] = []
    inspect_urls: dict[str, list[str]] = {}
    preloaded_evidence: list[Evidence] = []
    seen_domains: set[str] = set()
    seen_demand_hashes: set[str] = set()

    for idx, item in enumerate(raw.get("candidates", []), start=1):
        canon_url, domain = canonicalize_url(item["url"])
        if domain in seen_domains:
            continue
        seen_domains.add(domain)
        cid = item.get("competitor_id") or f"comp-{idx:02d}"
        urls = [canonicalize_url(u)[0] for u in item.get("urls", [canon_url])]
        candidates.append(
            Candidate(
                competitor_id=cid,
                name=item["name"],
                url=canon_url,
                domain=domain,
                competitor_type=item.get("competitor_type", "direct"),
                relevance_reason=item.get("relevance_reason", "Manually supplied competitor"),
                source_urls=urls,
                confirmed=bool(item.get("confirmed", True)),
            )
        )
        inspect_urls[cid] = urls

    ev_counter = 1
    for snap in raw.get("local_snapshots", []):
        if "text" in snap and str(snap["text"]).strip():
            text = str(snap["text"]).strip()
            src_url = snap.get("source_url", "manual://snapshot")
        else:
            snap_path = (base_dir / snap["path"]).resolve()
            text = snap_path.read_text(encoding="utf-8")
            src_url = snap.get("source_url", snap_path.as_uri())
        preloaded_evidence.append(
            Evidence(
                evidence_id=f"ev-man-{ev_counter:03d}",
                entity_id=snap["entity_id"],
                source_url=src_url,
                source_type=snap.get("source_type", "local_snapshot"),
                excerpt=text,
                content_hash=_sha256(text),
                collection_method="local_snapshot",
                market=snap.get("market", product.market),
                limitations=snap.get("limitations", ["Local manual snapshot; verify freshness before publishing."]),
            )
        )
        ev_counter += 1

    # Modular demand entries: manual_notes, app_store_reviews, product_reviews, community_discussions
    demand_lists: list[tuple[list[dict], SourceType, str]] = [
        (raw.get("manual_notes", []), "manual_note", "manual_note"),
        (raw.get("app_store_reviews", []), "app_store_review", "app_store_review_export"),
        (raw.get("product_reviews", []), "authorized_review", "product_review_export"),
        (raw.get("community_discussions", []), "community_thread", "community_thread_export"),
    ]
    for entries, default_type, default_method in demand_lists:
        for note in entries:
            excerpt = str(note.get("excerpt", "")).strip()
            if not excerpt:
                continue
            chash = _sha256(excerpt)
            if chash in seen_demand_hashes:
                continue
            seen_demand_hashes.add(chash)
            sample_size = note.get("sample_size")
            if sample_size is not None:
                sample_size = int(sample_size)
            pub_at = note.get("published_at")
            geo = note.get("market", product.market)
            isolated = bool(sample_size == 1)
            rel = note.get("reliability") or ("high" if (sample_size or 0) >= 10 else "medium" if (sample_size or 0) >= 3 else "low")
            limits = list(note.get("limitations", []))
            if isolated:
                limits.append("Isolated complaint (sample_size=1); requires corroboration before qualifying a market gap.")
            preloaded_evidence.append(
                Evidence(
                    evidence_id=f"ev-man-{ev_counter:03d}",
                    entity_id=note.get("entity_id", product.product_id),
                    source_url=note.get("source_url", f"manual://{default_method}"),
                    source_type=note.get("source_type", default_type),
                    published_at=pub_at,
                    excerpt=excerpt,
                    content_hash=chash,
                    collection_method=default_method,
                    market=geo,
                    demand_meta=DemandMetadata(
                        sample_size=sample_size,
                        reliability=rel,
                        geo_relevance=geo,
                        freshness_days=_freshness_days(pub_at),
                        is_isolated_complaint=isolated,
                    ),
                    limitations=limits,
                )
            )
            ev_counter += 1

    for trend in raw.get("trends_csvs", []):
        market = trend.get("market", product.market)
        if "csv_text" in trend and str(trend["csv_text"]).strip():
            summary, limitations = parse_trends_csv_text(str(trend["csv_text"]), label="inline_trends.csv", market=market)
            src_url = trend.get("source_url", "manual://trends/inline")
        else:
            csv_path = (base_dir / trend["path"]).resolve()
            summary, limitations = parse_trends_csv(csv_path, market=market)
            src_url = trend.get("source_url", csv_path.as_uri())
        preloaded_evidence.append(
            Evidence(
                evidence_id=f"ev-man-{ev_counter:03d}",
                entity_id=trend.get("entity_id", product.product_id),
                source_url=src_url,
                source_type="trends",
                excerpt=summary,
                content_hash=_sha256(summary),
                collection_method="google_trends_csv",
                market=market,
                demand_meta=DemandMetadata(
                    sample_size=None,
                    reliability="medium",
                    geo_relevance=market,
                    freshness_days=None,
                    is_isolated_complaint=False,
                ),
                limitations=limitations,
            )
        )
        ev_counter += 1

    return candidates, inspect_urls, preloaded_evidence


def confirm_candidates(
    candidates: list[Candidate],
    auto_confirm: bool = False,
    input_fn: Callable[[str], str] = input,
) -> list[Candidate]:
    confirmed: list[Candidate] = []
    for cand in candidates:
        if cand.confirmed or auto_confirm:
            confirmed.append(cand.model_copy(update={"confirmed": True}))
            continue
        ans = input_fn(f"Confirm competitor '{cand.name}' ({cand.url})? [y/N/direct/indirect]: ").strip().lower()
        if ans in {"y", "yes", "direct", "indirect"}:
            ctype = ans if ans in {"direct", "indirect"} else cand.competitor_type
            confirmed.append(cand.model_copy(update={"confirmed": True, "competitor_type": ctype}))
    return confirmed
