"""Tests for SSRF protection, bounded HTTP collection, HTML extraction, and EvidenceRegistry."""

import socket
import httpx
import pytest
import respx

from growth_gap.collector import (
    EvidenceRegistry,
    UnsafeURLError,
    collect_web_evidence,
    extract_clean_text,
    safe_fetch_html,
    validate_public_url,
)
from growth_gap.config import Settings


def _public_dns(host: str, port: int) -> list[tuple]:
    if host in {"localhost", "internal.local"}:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]
    if host == "mapped.local":
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::ffff:127.0.0.1", port, 0, 0))]
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "http://localhost/admin",
        "http://internal.local/secret",
        "http://mapped.local/secret",
        "http://169.254.169.254/latest/meta-data",
        "http://user:pass@public.example.com",
    ],
)
def test_ssrf_blocks_unsafe_urls(bad_url: str) -> None:
    with pytest.raises(UnsafeURLError):
        validate_public_url(bad_url, dns_resolver=_public_dns)


def test_redirect_to_private_ip_is_blocked() -> None:
    settings = Settings()
    with respx.mock() as mock:
        mock.get("https://public.example.com/start").mock(
            return_value=httpx.Response(302, headers={"Location": "http://localhost/admin"})
        )
        with httpx.Client() as client:
            html, final_url, _, err = safe_fetch_html(
                "https://public.example.com/start", client, settings, dns_resolver=_public_dns
            )
    assert html is None
    assert "localhost" in final_url
    assert err and "non-public IP" in err


def test_no_retry_on_429_and_bounded_retry_on_503() -> None:
    settings = Settings()
    with respx.mock() as mock:
        r429 = mock.get("https://public.example.com/limited").mock(return_value=httpx.Response(429))
        r503 = mock.get("https://public.example.com/flaky").mock(
            side_effect=[
                httpx.Response(503),
                httpx.Response(200, content=b"<html><body><h1>Tool</h1><p>" + b"Valid pricing content. " * 15 + b"</p></body></html>", headers={"content-type": "text/html"}),
            ]
        )
        with httpx.Client() as client:
            _, _, status429, err429 = safe_fetch_html("https://public.example.com/limited", client, settings, dns_resolver=_public_dns)
            html503, _, status503, err503 = safe_fetch_html("https://public.example.com/flaky", client, settings, dns_resolver=_public_dns)
    assert r429.call_count == 1
    assert status429 == 429 and err429 is not None
    assert r503.call_count == 2
    assert status503 == 200 and err503 is None and html503 is not None


def test_thin_js_shell_and_registry_dedup() -> None:
    settings = Settings(max_pages=3)
    registry = EvidenceRegistry()
    long_body = "<html><head><title>Acme</title></head><body><h1>Acme</h1><p>" + ("Batch photo tool for sellers. " * 12) + "</p></body></html>"
    thin_body = "<html><body><div id='root'></div></body></html>"

    with respx.mock() as mock:
        mock.get("https://acme.example.com/").mock(return_value=httpx.Response(200, text=long_body, headers={"content-type": "text/html"}))
        mock.get("https://acme.example.com/dup").mock(return_value=httpx.Response(200, text=long_body, headers={"content-type": "text/html"}))
        mock.get("https://acme.example.com/spa").mock(return_value=httpx.Response(200, text=thin_body, headers={"content-type": "text/html"}))

        with httpx.Client() as client:
            fetched, errs = collect_web_evidence(
                "comp-01",
                [
                    "https://acme.example.com/",
                    "https://acme.example.com/dup",
                    "https://acme.example.com/spa",
                ],
                registry,
                settings,
                client,
                pages_budget_remaining=3,
                dns_resolver=_public_dns,
            )
    assert fetched == 3
    assert len(errs) == 1
    assert "thin_or_js_shell" in errs[0].reason
    assert len(registry.all()) == 1  # Deduped identical extracted text

    # Also verify budget cap stops cleanly before remaining URLs
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://acme.example.com/1").mock(return_value=httpx.Response(200, text=long_body, headers={"content-type": "text/html"}))
        mock.get("https://acme.example.com/2").mock(return_value=httpx.Response(200, text=long_body, headers={"content-type": "text/html"}))
        with httpx.Client() as client:
            fetched_cap, _ = collect_web_evidence(
                "comp-02",
                ["https://acme.example.com/1", "https://acme.example.com/2"],
                EvidenceRegistry(),
                Settings(max_pages=1),
                client,
                dns_resolver=_public_dns,
            )
    assert fetched_cap == 1

    text, limits = extract_clean_text(long_body, max_chars=80)
    assert len(text) == 80
    assert limits


def test_auto_subpages_fetches_pricing_and_features_only_same_domain() -> None:
    home_html = (
        "<html><body><h1>Product</h1><p>" + ("Main overview text for sellers. " * 10) + "</p>"
        "<a href='/pricing'>Pricing</a>"
        "<a href='https://acme.example.org/features'>Features</a>"
        "<a href='https://external.blog.org/pricing'>External</a>"
        "<a href='mailto:hi@acme.example.org'>Email</a>"
        "</body></html>"
    )
    pricing_html = "<html><body><h1>Pricing</h1><p>" + ("Pro tier $19/month billed yearly. " * 10) + "</p></body></html>"
    features_html = "<html><body><h1>Features</h1><p>" + ("Batch export and presets. " * 10) + "</p></body></html>"

    registry = EvidenceRegistry()
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://acme.example.org/").mock(return_value=httpx.Response(200, text=home_html, headers={"content-type": "text/html"}))
        mock.get("https://acme.example.org/pricing").mock(return_value=httpx.Response(200, text=pricing_html, headers={"content-type": "text/html"}))
        mock.get("https://acme.example.org/features").mock(return_value=httpx.Response(200, text=features_html, headers={"content-type": "text/html"}))

        with httpx.Client() as client:
            fetched, errs = collect_web_evidence(
                "comp-sub",
                ["https://acme.example.org/"],
                registry,
                Settings(max_pages=5),
                client,
                dns_resolver=_public_dns,
                auto_subpages=2,
            )

    assert fetched == 3
    assert errs == []
    urls = {ev.source_url for ev in registry.all()}
    assert urls == {
        "https://acme.example.org/",
        "https://acme.example.org/pricing",
        "https://acme.example.org/features",
    }


def test_subpage_filter_scopes_redirected_brand_and_ignores_noise() -> None:
    from growth_gap.collector import discover_subpages

    html = """
    <html><body>
      <a href="/product_categories/plush/">Plush</a>
      <a href="/pages/product-registration">Registration</a>
      <a href="/privacy-policy">Privacy</a>
      <a href="/knex/shop">K'NEX Shop</a>
      <a href="/pricing">Pricing</a>
    </body></html>
    """
    subs = discover_subpages(html, "https://www.basicfun.com/knex/", max_extra=3)
    assert "https://www.basicfun.com/pricing" in subs
    assert "https://www.basicfun.com/knex/shop" in subs
    assert all("plush" not in u and "registration" not in u and "privacy" not in u for u in subs)


def test_dns_rebinding_toctou_and_oversized_stream_blocked() -> None:
    from growth_gap.collector import SafeNetworkBackend

    # Simulate DNS rebinding: resolve returns private IP right at TCP connect time
    def rebind_dns(host: str, port: int) -> list[tuple]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port))]

    backend = SafeNetworkBackend(dns_resolver=rebind_dns)
    with pytest.raises(UnsafeURLError, match="non-public IP"):
        backend.connect_tcp("evil.example.com", 80)

    # Simulate oversized streaming payload (> max_response_bytes)
    small_cap = Settings(max_response_bytes=120)
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://public.example.com/huge").mock(
            return_value=httpx.Response(
                200,
                content=b"<html><body>" + b"A" * 500 + b"</body></html>",
                headers={"content-type": "text/html"},
            )
        )
        with httpx.Client() as client:
            html, _, _, err = safe_fetch_html("https://public.example.com/huge", client, small_cap, dns_resolver=_public_dns)
    assert html is None
    assert err and "response_too_large" in err

    # Safe HTTP client ignores proxy env / SSL_CERT_FILE overrides and keeps SafeNetworkBackend
    from growth_gap.collector import create_safe_http_client

    safe_c = create_safe_http_client(small_cap)
    try:
        assert safe_c.trust_env is False
        assert isinstance(safe_c._transport._pool._network_backend, SafeNetworkBackend)
    finally:
        safe_c.close()

    # IPv4 prioritized over IPv6 in SafeNetworkBackend, and mixed private IPs are still rejected
    def mixed_private_dns(host: str, port: int) -> list[tuple]:
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2001:4860:4841:400::", port, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
        ]

    with pytest.raises(UnsafeURLError, match="non-public IP"):
        SafeNetworkBackend(dns_resolver=mixed_private_dns).connect_tcp("dualstack.example.com", 443)
