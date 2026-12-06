"""End-to-end offline pipeline tests across two distinct products and partial-failure paths."""

import json
from pathlib import Path
import pytest

from growth_gap.cli import run_pipeline
from growth_gap.config import Settings
from growth_gap.llm import BoundedLLMClient


FIXTURE_DIR = Path(__file__).resolve().parents[1] / "inputs"


def _mock_chat(model, messages, format):
    props = format.get("properties", {})
    if "opportunities" in props:
        return json.dumps(
            {
                "opportunities": [
                    {
                        "gap_type": "positioning",
                        "hypothesis": "Target Etsy/Shopify sellers with instant no-signup $9/mo batch preset workflow",
                        "evidence_ids": ["ev-man-001", "ev-man-002", "ev-man-003"],
                        "demand_evidence_ids": ["ev-man-004", "ev-man-005"],
                        "audience": "etsy and shopify merchants",
                        "channel": "SEO",
                        "product_fit": "supported via marketplace preset exports",
                        "action": "Publish dedicated Etsy/Shopify batch photo comparison landing page with instant demo",
                        "deliverable": "1 comparison page + tracked CTA",
                        "product_claim_verification": "Verified in ProductInput features",
                        "primary_metric": "attributed new paying subscribers",
                        "leading_metric": "qualified visits and demo first-opens",
                        "observation_days": 28,
                        "estimated_hours": 5,
                        "impact": 4,
                        "confidence": 4,
                        "ease": 4,
                        "limitations": ["Attribution requires live tracking verification"],
                    },
                    {
                        "gap_type": "content",
                        "hypothesis": "Speculative API guide without demand signal",
                        "evidence_ids": ["ev-man-001"],
                        "demand_evidence_ids": [],
                        "audience": "agencies",
                        "channel": "SEO",
                        "product_fit": "requires verification of API endpoint",
                        "action": "Write API tutorial",
                        "deliverable": "1 blog post",
                        "product_claim_verification": "Unverified",
                        "primary_metric": "attributed new paying subscribers",
                        "leading_metric": "organic visits",
                        "observation_days": 28,
                        "estimated_hours": 4,
                        "impact": 3,
                        "confidence": 3,
                        "ease": 4,
                        "limitations": [],
                    },
                ]
            }
        )

    user_msg = messages[-1]["content"]
    if "comp-01" in user_msg:
        return json.dumps(
            {
                "positioning": "One-click studio cutouts for designers and agencies",
                "audiences": ["designers", "agencies"],
                "features": ["High-res cutout export", "API access"],
                "pricing": {"amount": 15, "currency": "USD", "period": "month", "trial_model": "freemium", "signup_friction": "instant_try"},
                "observed_channels": ["agency guides", "API docs"],
                "content_topics": ["agency portfolios"],
                "claims": [
                    {
                        "text": "Pro plan is $15/month with instant web try before signup",
                        "evidence_ids": ["ev-man-001"],
                        "supporting_quote": "Pro Plan $15/month billed monthly. Instant web try before signup.",
                        "status": "observed",
                    }
                ],
            }
        )
    if "comp-02" in user_msg:
        return json.dumps(
            {
                "positioning": "Clean selfies and creator thumbnails in seconds",
                "audiences": ["content creators"],
                "features": ["Portrait cutout", "YouTube thumbnail templates"],
                "pricing": {"amount": 12, "currency": "USD", "period": "month", "trial_model": "7-day free trial", "signup_friction": "email_required"},
                "observed_channels": ["YouTube", "TikTok"],
                "content_topics": ["creator thumbnails"],
                "claims": [
                    {
                        "text": "Requires email signup for 7-day trial",
                        "evidence_ids": ["ev-man-002"],
                        "supporting_quote": "7-day free trial requiring email signup",
                        "status": "observed",
                    }
                ],
            }
        )
    return json.dumps(
        {
            "positioning": "Automated catalog compliance for large retail teams",
            "audiences": ["enterprise retail teams"],
            "features": ["Batch background removal", "Amazon white background check"],
            "pricing": {"amount": 199, "currency": "USD", "period": "month", "trial_model": "sales_demo", "signup_friction": "demo_required"},
            "observed_channels": ["LinkedIn"],
            "content_topics": ["enterprise retail"],
            "claims": [
                {
                    "text": "Enterprise pricing starts at $199/month",
                    "evidence_ids": ["ev-man-003"],
                    "supporting_quote": "starting at $199/month",
                    "status": "observed",
                }
            ],
        }
    )


def test_end_to_end_offline_pipeline_writes_all_artifacts(tmp_path: Path) -> None:
    settings = Settings(search_provider="manual", paid_services_enabled=False, max_llm_calls=10)
    llm = BoundedLLMClient(settings, chat_fn=_mock_chat)

    run_dir, paths = run_pipeline(
        product_path=FIXTURE_DIR / "product.example.json",
        sources_path=FIXTURE_DIR / "sources.example.json",
        funnel_path=FIXTURE_DIR / "funnel.example.json",
        eval_path=FIXTURE_DIR / "eval_claims.example.json",
        out_root=tmp_path,
        settings=settings,
        auto_confirm=True,
        llm_client=llm,
    )

    for key in ("manifest", "evidence", "competitors", "comparison", "opportunities", "report", "evaluation"):
        assert paths[key].exists()

    opps = json.loads(paths["opportunities"].read_text(encoding="utf-8"))
    assert len(opps["active"]) == 1
    assert opps["active"][0]["opportunity_id"] == "opp-001"
    assert opps["active"][0]["priority_score"] == 64
    assert len(opps["research_queue"]) == 1  # Missing demand -> research queue
    assert opps["research_queue"][0]["opportunity_id"] == "opp-002"

    eval_data = json.loads(paths["evaluation"].read_text(encoding="utf-8"))
    assert eval_data["passed_gates"] is True
    assert "Etsy/Shopify" in paths["report"].read_text(encoding="utf-8")
    assert run_dir.parent == tmp_path


def test_second_product_partial_failure_and_paid_guard(tmp_path: Path) -> None:
    prod_file = tmp_path / "invoice_product.json"
    prod_file.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "product_id": "ledger-lite",
                "name": "LedgerLite",
                "url": "https://ledgerlite.example.com",
                "category": "freelance invoicing",
                "market": "IN",
                "features": ["GST invoice export"],
                "audience_hypotheses": ["freelance designers"],
                "goal": "increase organic paying subscribers",
                "cash_budget": 0,
                "available_hours": 6,
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="PAID_SERVICES_ENABLED"):
        run_pipeline(product_path=prod_file, out_root=tmp_path, settings=Settings(paid_services_enabled=True))

    # LLM failure preserves partial run safely without crashing
    failing_llm = BoundedLLMClient(Settings(max_llm_calls=2), chat_fn=lambda *a, **k: "{bad")
    _, paths = run_pipeline(
        product_path=prod_file,
        out_root=tmp_path,
        settings=Settings(max_llm_calls=2),
        auto_confirm=True,
        llm_client=failing_llm,
    )
    manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
    assert manifest["llm_calls_used"] == 2
    assert len(manifest["llm_errors"]) >= 1
    assert any("Only 0 confirmed competitor(s)" in item for item in manifest["limitations"])


def test_dynamic_own_product_enrichment_and_discovery_filters_unsafe_urls(tmp_path: Path) -> None:
    import socket
    import httpx
    import respx
    from growth_gap.cli import discover_only

    def fake_dns(host: str, port: int) -> list[tuple]:
        if host in {"localhost", "127.0.0.1"}:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    prod_file = tmp_path / "real_prod.json"
    prod_file.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "product_id": "mytool",
                "name": "MyTool",
                "url": "https://mytool.example.org",
                "category": "",
                "market": "US",
                "features": [],
                "audience_hypotheses": [],
                "goal": "increase organic paying subscribers",
                "cash_budget": 0,
                "available_hours": 6,
            }
        ),
        encoding="utf-8",
    )

    home_html = "<html><body><h1>MyTool</h1><p>" + ("Automated invoice reminders for freelancers. " * 10) + "</p></body></html>"

    def mock_disc_chat(model, messages, format):
        return json.dumps(
            {
                "candidates": [
                    {"name": "MyTool Dup", "url": "https://mytool.example.org", "competitor_type": "direct", "relevance_reason": "self"},
                    {"name": "Local Bad", "url": "http://localhost:8080", "competitor_type": "direct", "relevance_reason": "ssrf"},
                    {"name": "Best Tools Blog", "url": "https://blog.example.org/best-invoice-tools", "competitor_type": "direct", "relevance_reason": "listicle"},
                    {"name": "BlockedBrand", "url": "https://blocked.example.org", "competitor_type": "direct", "relevance_reason": "Cloudflare 403", "relevance_score": 8},
                    {"name": "UnrelatedCRM", "url": "https://crm.example.org", "competitor_type": "irrelevant", "relevance_reason": "Off-topic"},
                    {"name": "FreshBooks", "url": "https://freshbooks.example.org", "competitor_type": "direct", "relevance_reason": "Invoicing SaaS", "relevance_score": 9},
                ]
            }
        )

    settings = Settings(search_provider="manual", max_llm_calls=4)
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://mytool.example.org").mock(
            return_value=httpx.Response(200, text=home_html, headers={"content-type": "text/html"})
        )
        mock.get("https://blocked.example.org").mock(return_value=httpx.Response(403))
        mock.get("https://freshbooks.example.org").mock(
            return_value=httpx.Response(200, text="<html><body><h1>FreshBooks</h1><p>" + ("Invoicing for freelancers. " * 10) + "</p></body></html>", headers={"content-type": "text/html"})
        )
        with httpx.Client() as http_client:
            out = discover_only(
                prod_file,
                settings=settings,
                http_client=http_client,
                llm_client=BoundedLLMClient(settings, chat_fn=mock_disc_chat),
                dns_resolver=fake_dns,
            )

    cands = out["candidates"]
    assert len(cands) == 2
    assert cands[0]["name"] == "FreshBooks"  # Reachable site sorted ahead of blocked site
    assert cands[0]["fetch_status"] == "ok"
    assert cands[1]["name"] == "BlockedBrand"
    assert cands[1]["fetch_status"] == "blocked_403"
