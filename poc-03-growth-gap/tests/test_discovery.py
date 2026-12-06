"""Tests for discovery query generation, canonicalization, deduplication, Tavily, and Trends CSV."""

from pathlib import Path
import httpx
import respx

from growth_gap.config import Settings
from growth_gap.providers import (
    build_discovery_queries,
    canonicalize_url,
    confirm_candidates,
    hits_to_candidates,
    load_product_input,
    parse_trends_csv,
    search_tavily,
)
from growth_gap.schemas import SearchHit


FIXTURE_DIR = Path(__file__).resolve().parents[1] / "inputs"


def test_query_generation_and_canonicalization() -> None:
    product = load_product_input(FIXTURE_DIR / "product.example.json")
    queries = build_discovery_queries(product, max_queries=4)
    assert len(queries) == 4
    assert "photo editing alternatives" in queries

    url1, dom1 = canonicalize_url("HTTPS://WWW.SnapCut.com/pricing/?utm_source=x&ref=1#top")
    url2, dom2 = canonicalize_url("https://snapcut.com/pricing")
    assert url1 == url2 == "https://snapcut.com/pricing"
    assert dom1 == dom2 == "snapcut.com"


def test_hits_dedup_and_listicle_filtering() -> None:
    hits = [
        SearchHit(title="Demo Photo Editor", url="https://example.com", snippet="own site", query="q"),
        SearchHit(title="Top 10 Best Photo Tools", url="https://blog.site/best-photo-tools", snippet="list", query="q"),
        SearchHit(title="SnapCut | Studio", url="https://www.snapcut.io/?utm_medium=cpc", snippet="bg tool", query="q"),
        SearchHit(title="SnapCut Pricing", url="https://snapcut.io/pricing", snippet="dup domain", query="q"),
        SearchHit(title="FTP mirror", url="ftp://files.snapcut.io", snippet="non-http", query="q"),
    ]
    cands = hits_to_candidates(hits, "https://www.example.com")
    assert len(cands) == 1
    assert cands[0].domain == "snapcut.io"
    assert cands[0].name == "SnapCut"


def test_tavily_bounded_calls_with_respx() -> None:
    settings = Settings(search_provider="tavily", tavily_api_key="test-key", max_search_calls=2)
    with respx.mock(assert_all_called=True) as mock:
        route = mock.post("https://api.tavily.com/search").mock(
            return_value=httpx.Response(
                200,
                json={"results": [{"title": "CompA", "url": "https://compa.com", "content": "Cutouts"}]},
            )
        )
        hits, calls, errs = search_tavily(["q1", "q2", "q3"], settings)
    assert route.call_count == 2
    assert calls == 2
    assert len(hits) == 2
    assert errs == []


def test_trends_csv_parser_and_confirmation() -> None:
    summary, limits = parse_trends_csv(FIXTURE_DIR / "trends.example.csv", market="US")
    assert "0-100 index, NOT search volume" in summary
    assert "background remover for ecommerce" in summary
    assert limits

    cands = hits_to_candidates(
        [
            SearchHit(title="Alpha", url="https://alpha.com", query="q"),
            SearchHit(title="Beta", url="https://beta.com", query="q"),
        ],
        "https://example.com",
    )
    answers = iter(["direct", "n"])
    confirmed = confirm_candidates(cands, auto_confirm=False, input_fn=lambda _: next(answers))
    assert len(confirmed) == 1
    assert confirmed[0].competitor_type == "direct"


def test_modular_demand_collectors_dedup_and_youtube_probe(tmp_path: Path, monkeypatch) -> None:
    import json
    from growth_gap.providers import fetch_public_youtube_demand, load_manual_sources

    product = load_product_input(FIXTURE_DIR / "product.example.json")
    src = {
        "candidates": [],
        "app_store_reviews": [
            {"excerpt": "12 users requested offline batch presets", "sample_size": 12, "market": "US"},
            {"excerpt": "12 users requested offline batch presets", "sample_size": 12, "market": "US"},  # dup
        ],
        "community_discussions": [
            {"excerpt": "1 user complained icon color is light", "sample_size": 1, "market": "US"},
        ],
    }
    src_path = tmp_path / "sources.json"
    src_path.write_text(json.dumps(src), encoding="utf-8")
    _, _, pre = load_manual_sources(src_path, product)
    assert len(pre) == 2  # deduped duplicate review
    assert pre[0].source_type == "app_store_review"
    assert pre[0].demand_meta and pre[0].demand_meta.reliability == "high"
    assert pre[1].source_type == "community_thread"
    assert pre[1].demand_meta and pre[1].demand_meta.is_isolated_complaint is True

    # Without YOUTUBE_API_KEY, cleanly no-ops
    monkeypatch.delenv("YOUTUBE_API_KEY", raising=False)
    yt_empty, yt_notes = fetch_public_youtube_demand(["batch photo editor"], product)
    assert yt_empty == []
    assert yt_notes == []

    # With YOUTUBE_API_KEY and mocked public YouTube Data API response
    monkeypatch.setenv("YOUTUBE_API_KEY", "test-yt-key")
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://www.googleapis.com/youtube/v3/search").mock(
            return_value=httpx.Response(
                200,
                json={"items": [{"snippet": {"title": "Batch edit Etsy photos fast"}}, {"snippet": {"title": "Shopify bulk cutouts"}}]},
            )
        )
        yt_items, _ = fetch_public_youtube_demand(["batch photo editor"], product)
        assert len(yt_items) == 1
        assert yt_items[0].source_type == "youtube_public"
        assert yt_items[0].demand_meta and yt_items[0].demand_meta.sample_size == 2


def test_hn_app_store_demand_and_aggregator_filtering() -> None:
    from growth_gap.providers import fetch_app_store_reviews, fetch_hn_demand

    product = load_product_input(FIXTURE_DIR / "product.example.json")
    clean = hits_to_candidates(
        [
            SearchHit(title="G2 Reviews", url="https://www.g2.com/products/demo/reviews", query="q"),
            SearchHit(title="Verse Competitors", url="https://rocketreach.co/verse-competitors_b768e1aec53c8522", query="q"),
            SearchHit(title="SnapCut Blog Post", url="https://snapcut.io/blog/how-to-crop", query="q"),
        ],
        "https://example.com",
    )
    assert len(clean) == 1
    assert clean[0].url == "https://snapcut.io/"

    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://hn.algolia.com/api/v1/search").mock(
            return_value=httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "objectID": "12345",
                            "title": "Why photo editing tools charge too much for batch export",
                            "points": 45,
                            "num_comments": 14,
                            "created_at": "2026-12-01T10:00:00Z",
                        }
                    ]
                },
            )
        )
        hn_ev, hn_notes = fetch_hn_demand(product)
        assert hn_notes == []
        assert len(hn_ev) == 1
        assert hn_ev[0].source_type == "community_thread"
        assert hn_ev[0].demand_meta and hn_ev[0].demand_meta.sample_size == 15
        assert hn_ev[0].demand_meta.reliability == "high"

    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://itunes.apple.com/search").mock(
            return_value=httpx.Response(
                200,
                json={"results": [{"trackId": 999111, "trackName": "Demo Photo Editor Studio", "trackViewUrl": "https://apps.apple.com/us/app/id999111"}]},
            )
        )
        mock.get("https://itunes.apple.com/us/rss/customerreviews/id=999111/sortby=mostrecent/json").mock(
            return_value=httpx.Response(
                200,
                json={
                    "feed": {
                        "entry": [
                            {"author": {"name": {"label": "feed"}}},
                            {"title": {"label": "Fast"}, "content": {"label": "Love batch resize"}, "im:rating": {"label": "5"}, "updated": {"label": "2026-12-02T00:00:00Z"}},
                            {"title": {"label": "Price"}, "content": {"label": "Wish trial was free"}, "im:rating": {"label": "4"}, "updated": {"label": "2026-12-01T00:00:00Z"}},
                            {"title": {"label": "Good"}, "content": {"label": "Nice exports"}, "im:rating": {"label": "5"}, "updated": {"label": "2026-11-30T00:00:00Z"}},
                        ]
                    }
                },
            )
        )
        asr_ev, asr_notes = fetch_app_store_reviews(product)
        assert asr_notes == []
        assert len(asr_ev) == 1
        assert asr_ev[0].source_type == "app_store_review"
        assert asr_ev[0].demand_meta and asr_ev[0].demand_meta.sample_size == 3
        assert asr_ev[0].demand_meta.reliability == "medium"
