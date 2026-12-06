"""SSRF-safe HTTP fetching, HTML text extraction, and central EvidenceRegistry."""

import hashlib
import ipaddress
import socket
import ssl
import time
from typing import Callable, Iterable
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup
import certifi
import httpcore
import httpx
import trafilatura

from .config import Settings, redact_secrets
from .schemas import CollectionError, DemandMetadata, Evidence, SourceType


DnsResolver = Callable[[str, int], list[tuple]]
_NO_RETRY_STATUSES = {400, 401, 403, 404, 410, 429}
_TRANSIENT_STATUSES = {500, 502, 503, 504}


class UnsafeURLError(ValueError):
    """Raised when a URL fails scheme or public-IP SSRF checks."""


def _default_dns_resolver(host: str, port: int) -> list[tuple]:
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


def _assert_public_ip(ip_str: str) -> None:
    addr = ipaddress.ip_address(ip_str)
    # Unwrap IPv4-mapped IPv6 addresses such as ::ffff:127.0.0.1 before global check.
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    # Block non-global, multicast, unspecified, private, loopback, and link-local addresses.
    if not addr.is_global or addr.is_multicast or addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_unspecified:
        raise UnsafeURLError(f"Blocked non-public IP destination: {ip_str}")


class SafeNetworkBackend(httpcore.SyncBackend):
    """Connects directly to the validated public IP to eliminate DNS-rebinding TOCTOU."""

    def __init__(self, dns_resolver: DnsResolver = _default_dns_resolver) -> None:
        super().__init__()
        self._dns_resolver = dns_resolver

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[object] | None = None,
    ) -> httpcore.NetworkStream:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            infos = self._dns_resolver(host, port)
            if not infos:
                raise UnsafeURLError(f"No DNS records for {host}")
            ipv4_ips: list[str] = []
            ipv6_ips: list[str] = []
            for info in infos:
                ip_str = info[4][0].split("%")[0]
                _assert_public_ip(ip_str)
                if ":" in ip_str:
                    ipv6_ips.append(ip_str)
                else:
                    ipv4_ips.append(ip_str)
            ordered_ips = list(dict.fromkeys([*ipv4_ips, *ipv6_ips]))
        else:
            _assert_public_ip(host)
            ordered_ips = [host]

        last_exc: Exception | None = None
        for idx, target_host in enumerate(ordered_ips):
            try:
                return super().connect_tcp(
                    target_host,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,  # type: ignore[arg-type]
                )
            except Exception as exc:
                last_exc = exc
                if idx == len(ordered_ips) - 1:
                    raise
        assert last_exc is not None
        raise last_exc


def create_safe_http_client(
    settings: Settings,
    dns_resolver: DnsResolver = _default_dns_resolver,
) -> httpx.Client:
    """Create an httpx.Client whose underlying TCP connections pin validated public IPs."""
    # Direct pinned-IP dialing must verify public websites against certifi public roots
    # and ignore proxy env vars that redirect traffic away from SafeNetworkBackend.
    ssl_ctx = ssl.create_default_context(cafile=certifi.where())
    transport = httpx.HTTPTransport(verify=ssl_ctx, trust_env=False)
    # Replace httpcore's default network backend so TCP connects use the already-validated IP.
    if hasattr(transport, "_pool") and hasattr(transport._pool, "_network_backend"):
        transport._pool._network_backend = SafeNetworkBackend(dns_resolver=dns_resolver)
    return httpx.Client(
        transport=transport,
        trust_env=False,
        timeout=settings.http_timeout_seconds,
        headers={"User-Agent": "GrowthGapPOC03/0.1 (+local-research)"},
    )


def validate_public_url(url: str, dns_resolver: DnsResolver = _default_dns_resolver) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise UnsafeURLError(f"Unsupported URL scheme: {parsed.scheme or 'none'}")
    if not parsed.hostname:
        raise UnsafeURLError("URL missing hostname")
    if parsed.username or parsed.password:
        raise UnsafeURLError("Credentials in URL are not allowed")

    try:
        ipaddress.ip_address(parsed.hostname)
    except ValueError:
        pass
    else:
        _assert_public_ip(parsed.hostname)
        return url

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = dns_resolver(parsed.hostname, port)
    except OSError as exc:
        raise UnsafeURLError(f"DNS resolution failed for {parsed.hostname}: {exc}") from exc
    if not infos:
        raise UnsafeURLError(f"No DNS records for {parsed.hostname}")

    for info in infos:
        sockaddr = info[4]
        ip_str = sockaddr[0].split("%")[0]
        _assert_public_ip(ip_str)
    return url


def extract_clean_text(html: str, max_chars: int = 10000) -> tuple[str, list[str]]:
    """Extract readable main text via Trafilatura with BeautifulSoup fallback."""
    limitations: list[str] = []
    text = trafilatura.extract(html, include_comments=False, include_tables=True) or ""

    if len(text.strip()) < 150:
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "nav", "footer", "header", "noscript", "svg"]):
            tag.decompose()
        parts: list[str] = []
        if soup.title and soup.title.string:
            parts.append(soup.title.string.strip())
        for el in soup.find_all(["h1", "h2", "h3", "p", "li", "td", "th"]):
            chunk = " ".join(el.get_text(" ", strip=True).split())
            if chunk:
                parts.append(chunk)
        bs_text = "\n".join(dict.fromkeys(parts))
        if len(bs_text) > len(text):
            text = bs_text

    text = text.strip()
    if len(text) > max_chars:
        text = text[:max_chars]
        limitations.append(f"Truncated page text to {max_chars} chars.")
    return text, limitations


def safe_fetch_html(
    url: str,
    client: httpx.Client,
    settings: Settings,
    dns_resolver: DnsResolver = _default_dns_resolver,
    max_redirects: int = 5,
) -> tuple[str | None, str, int | None, str | None]:
    """Fetch HTML safely with manual redirect IP checks, streaming decompression cap, and bounded retries."""
    current_url = url
    for _ in range(max_redirects + 1):
        try:
            validate_public_url(current_url, dns_resolver=dns_resolver)
        except UnsafeURLError as exc:
            return None, current_url, None, str(exc)

        redirect_target: str | None = None
        for attempt in range(3):
            try:
                with client.stream(
                    "GET",
                    current_url,
                    follow_redirects=False,
                    timeout=settings.http_timeout_seconds,
                ) as resp:
                    if resp.status_code in _NO_RETRY_STATUSES:
                        return None, current_url, resp.status_code, f"access_or_client_error: HTTP {resp.status_code}"
                    if resp.status_code in _TRANSIENT_STATUSES and attempt < 2:
                        time.sleep(0.2 * (attempt + 1))
                        continue

                    if 300 <= resp.status_code < 400:
                        location = resp.headers.get("location")
                        if not location:
                            return None, current_url, resp.status_code, "redirect_missing_location"
                        redirect_target = urljoin(current_url, location)
                        break

                    if resp.status_code >= 400:
                        return None, current_url, resp.status_code, f"http_error: HTTP {resp.status_code}"

                    ctype = (resp.headers.get("content-type") or "").lower().split(";")[0].strip()
                    if ctype and ctype not in {"text/html", "application/xhtml+xml", "text/xml", "application/xml"}:
                        return None, current_url, resp.status_code, f"unsupported_content_type: {ctype}"

                    content_len = resp.headers.get("content-length")
                    if content_len and content_len.isdigit() and int(content_len) > settings.max_response_bytes:
                        return (
                            None,
                            current_url,
                            resp.status_code,
                            f"response_too_large: >{settings.max_response_bytes} bytes",
                        )

                    chunks: list[bytes] = []
                    total_bytes = 0
                    for chunk in resp.iter_bytes(chunk_size=16384):
                        total_bytes += len(chunk)
                        if total_bytes > settings.max_response_bytes or resp.num_bytes_downloaded > settings.max_response_bytes:
                            return (
                                None,
                                current_url,
                                resp.status_code,
                                f"response_too_large: >{settings.max_response_bytes} bytes",
                            )
                        chunks.append(chunk)

                    encoding = resp.encoding or "utf-8"
                    return b"".join(chunks).decode(encoding, errors="replace"), current_url, resp.status_code, None
            except httpx.HTTPError as exc:
                if attempt < 2:
                    time.sleep(0.2 * (attempt + 1))
                    continue
                return None, current_url, None, redact_secrets(f"network_error: {exc}", settings)

        if redirect_target is not None:
            current_url = redirect_target
            continue

    return None, current_url, None, "too_many_redirects"


class EvidenceRegistry:
    """Append-only, hash-deduplicated store of verifiable evidence items."""

    def __init__(self) -> None:
        self._items: dict[str, Evidence] = {}
        self._seen_hashes: set[tuple[str, str]] = set()
        self._counter = 1

    def add(
        self,
        entity_id: str,
        source_url: str,
        source_type: SourceType,
        excerpt: str,
        collection_method: str,
        market: str | None = None,
        published_at: str | None = None,
        demand_meta: DemandMetadata | None = None,
        limitations: list[str] | None = None,
        evidence_id: str | None = None,
    ) -> Evidence:
        clean = excerpt.strip()
        content_hash = hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]
        key = (entity_id, content_hash)
        if key in self._seen_hashes:
            for existing in self._items.values():
                if existing.entity_id == entity_id and existing.content_hash == content_hash:
                    return existing

        eid = evidence_id or f"ev-{self._counter:03d}"
        while eid in self._items:
            self._counter += 1
            eid = f"ev-{self._counter:03d}"
        self._counter += 1

        ev = Evidence(
            evidence_id=eid,
            entity_id=entity_id,
            source_url=source_url,
            source_type=source_type,
            published_at=published_at,
            excerpt=clean,
            content_hash=content_hash,
            collection_method=collection_method,
            market=market,
            demand_meta=demand_meta,
            limitations=list(limitations or []),
        )
        self._items[eid] = ev
        self._seen_hashes.add(key)
        return ev

    def add_existing(self, ev: Evidence) -> Evidence:
        return self.add(
            entity_id=ev.entity_id,
            source_url=ev.source_url,
            source_type=ev.source_type,
            excerpt=ev.excerpt,
            collection_method=ev.collection_method,
            market=ev.market,
            published_at=ev.published_at,
            demand_meta=ev.demand_meta,
            limitations=ev.limitations,
            evidence_id=ev.evidence_id,
        )

    def get(self, evidence_id: str) -> Evidence | None:
        return self._items.get(evidence_id)

    def all(self) -> list[Evidence]:
        return list(self._items.values())

    def for_entity(self, entity_id: str) -> list[Evidence]:
        return [ev for ev in self._items.values() if ev.entity_id == entity_id]


_SUBPAGE_HINTS = (
    ("pricing", 10),
    ("plans", 9),
    ("features", 8),
    ("use-cases", 7),
    ("use_cases", 7),
    ("solutions", 6),
    ("collections", 6),
    ("shop", 5),
    ("catalog", 5),
    ("how-it-works", 5),
    ("compare", 4),
    ("integrations", 4),
    ("about", 2),
)

_SUBPAGE_DENY = (
    "privacy",
    "terms",
    "cookie",
    "login",
    "signin",
    "signup",
    "cart",
    "checkout",
    "account",
    "register",
    "recall",
    "careers",
    "press",
    "legal",
    "product-ideas",
    "product-registration",
    "unsubscribe",
)


def _norm_host(netloc: str) -> str:
    host = netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def discover_subpages(homepage_html: str, base_url: str, max_extra: int = 2) -> list[str]:
    """Extract high-signal same-domain subpages (e.g. /pricing, /features) from homepage HTML."""
    base_parsed = urlparse(base_url)
    base_host = _norm_host(base_parsed.netloc)
    if not base_host:
        return []

    soup = BeautifulSoup(homepage_html, "html.parser")
    scored: dict[str, int] = {}
    base_path = (base_parsed.path or "/").rstrip("/")
    base_clean = f"{base_parsed.scheme}://{base_parsed.netloc}{base_path or '/'}"
    # If redirected to a brand subpath (e.g. basicfun.com/knex), stay scoped or allow root pricing/features.
    brand_prefix = base_path if base_path and base_path != "/" else ""

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        abs_url = urljoin(base_url, href)
        parsed = urlparse(abs_url)
        if parsed.scheme not in {"http", "https"}:
            continue
        if _norm_host(parsed.netloc) != base_host:
            continue
        clean_path = (parsed.path or "/").rstrip("/")
        clean = f"{parsed.scheme}://{parsed.netloc}{clean_path or '/'}"
        if not clean or clean == base_clean:
            continue
        path_lower = clean_path.lower()
        if any(bad in path_lower for bad in _SUBPAGE_DENY):
            continue
        if brand_prefix and not path_lower.startswith(brand_prefix.lower()):
            if not any(path_lower.startswith(p) for p in ("/pricing", "/plans", "/features", "/about")):
                continue
        score = max((weight for kw, weight in _SUBPAGE_HINTS if kw in path_lower), default=0)
        if score > 0 and clean not in scored:
            scored[clean] = score

    ranked = sorted(scored.items(), key=lambda item: (-item[1], len(item[0]), item[0]))
    return [url for url, _ in ranked[:max_extra]]


def probe_url_reachability(
    url: str,
    client: httpx.Client,
    settings: Settings,
    dns_resolver: DnsResolver = _default_dns_resolver,
) -> str:
    """Fast check returning ok, blocked_403, blocked_429, thin_js, or unreachable."""
    probe_settings = Settings(
        http_timeout_seconds=min(settings.http_timeout_seconds, 6.0),
        max_response_bytes=settings.max_response_bytes,
    )
    html, _, status, err = safe_fetch_html(url, client, probe_settings, dns_resolver=dns_resolver)
    if err or html is None:
        if status == 403:
            return "blocked_403"
        if status == 429:
            return "blocked_429"
        return "unreachable"
    text, _ = extract_clean_text(html, max_chars=2000)
    if len(text) < 150:
        return "thin_js"
    return "ok"


def collect_web_evidence(
    entity_id: str,
    urls: list[str],
    registry: EvidenceRegistry,
    settings: Settings,
    client: httpx.Client,
    market: str | None = None,
    pages_budget_remaining: int | None = None,
    dns_resolver: DnsResolver = _default_dns_resolver,
    auto_subpages: int = 2,
) -> tuple[int, list[CollectionError]]:
    """Fetch up to budget permitted pages for an entity and register extracted evidence."""
    fetched = 0
    errors: list[CollectionError] = []
    cap = settings.max_pages if pages_budget_remaining is None else min(settings.max_pages, pages_budget_remaining)
    queue = list(urls)
    seen_urls: set[str] = set()
    discover_from_seed = len(urls) == 1 and auto_subpages > 0

    while queue and fetched < cap:
        url = queue.pop(0)
        if url in seen_urls:
            continue
        seen_urls.add(url)

        html, final_url, status, err = safe_fetch_html(url, client, settings, dns_resolver=dns_resolver)
        fetched += 1
        if err or html is None:
            errors.append(CollectionError(entity_id=entity_id, url=final_url, reason=err or "fetch_failed", status_code=status))
            continue

        if discover_from_seed:
            discover_from_seed = False
            for sub in discover_subpages(html, final_url, max_extra=auto_subpages):
                if sub not in seen_urls and sub not in queue:
                    queue.append(sub)

        text, limits = extract_clean_text(html, max_chars=settings.max_page_chars)
        if len(text) < 150:
            errors.append(
                CollectionError(
                    entity_id=entity_id,
                    url=final_url,
                    reason=f"thin_or_js_shell ({len(text)} chars extracted)",
                    status_code=status,
                )
            )
            continue

        source_type: SourceType = "sitemap" if final_url.endswith(".xml") else "website"
        registry.add(
            entity_id=entity_id,
            source_url=final_url,
            source_type=source_type,
            excerpt=text,
            collection_method="httpx_trafilatura",
            market=market,
            limitations=limits,
        )

    return fetched, errors
