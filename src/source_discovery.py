"""Independent, no-paid-API source discovery for Neha's research engine.

Discovery uses public HTML search interfaces, public RSS/Atom feeds, and
public XML sitemaps. It does not call commercial search APIs, execute page
scripts, bypass access controls, or send conversation/memory data anywhere.
"""
from __future__ import annotations

import html
import json
import ipaddress
import math
import re
import socket
import ssl
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Callable, Protocol
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from urllib.parse import parse_qs, parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser


USER_AGENT = "NehaResearchReader/1.0"
MAX_RESOURCE_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 12
MAX_REDIRECTS = 3
MAX_RESULTS = 25
MAX_SITEMAP_DEPTH = 2
MAX_SITEMAP_FILES = 25
MAX_FEED_SOURCES = 8
MAX_SITEMAP_SOURCES = 8
_TRACKING_KEYS = {"fbclid", "gclid", "dclid", "mc_cid", "mc_eid", "ref_src"}
_ALLOWED_PORTS = {("http", 80), ("https", 443)}
_XML_TYPES = {
    "application/xml", "text/xml", "application/rss+xml",
    "application/atom+xml", "application/rdf+xml", "text/plain",
}
_ROBOTS_CACHE: dict[str, tuple[float, RobotFileParser | None, str | None]] = {}
_ROBOTS_CACHE_SECONDS = 900
_LAST_REQUEST_AT: dict[str, float] = {}


class DiscoveryError(Exception):
    """Discovery failure with a stable machine-readable code."""

    def __init__(self, message: str, code: str = "discovery_error", partial_results=None):
        super().__init__(message)
        self.code = code
        self.partial_results = list(partial_results or [])


@dataclass(frozen=True)
class SourceCandidate:
    url: str
    canonical_url: str
    title: str | None
    snippet: str | None
    source_type: str
    discovery_method: str
    discovered_at: str
    published_at: str | None = None
    last_modified_at: str | None = None
    relevance_score: float = 0.0


@dataclass
class DiscoveryReport:
    query: str
    candidates: list[SourceCandidate] = field(default_factory=list)
    methods_attempted: list[str] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    status: str = "completed"

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "status": self.status,
            "methods_attempted": list(self.methods_attempted),
            "candidates": [
                {
                    "url": item.url,
                    "canonical_url": item.canonical_url,
                    "title": item.title,
                    "snippet": item.snippet,
                    "source_type": item.source_type,
                    "discovery_method": item.discovery_method,
                    "discovered_at": item.discovered_at,
                    "published_at": item.published_at,
                    "last_modified_at": item.last_modified_at,
                    "relevance_score": item.relevance_score,
                }
                for item in self.candidates
            ],
            "errors": [dict(item) for item in self.errors],
        }


@dataclass(frozen=True)
class DiscoveryConfig:
    timeout: float = DEFAULT_TIMEOUT
    max_resource_bytes: int = MAX_RESOURCE_BYTES
    max_redirects: int = MAX_REDIRECTS
    max_results: int = 10
    max_sitemap_depth: int = MAX_SITEMAP_DEPTH
    respect_robots_txt: bool = True
    min_domain_interval: float = 1.0
    max_sitemap_files: int = MAX_SITEMAP_FILES

    def __post_init__(self):
        if isinstance(self.timeout, bool) or not isinstance(self.timeout, (int, float)) or not math.isfinite(self.timeout) or not 0 < self.timeout <= 30:
            raise ValueError("timeout must be a finite number between 0 and 30 seconds.")
        integer_limits = (
            (self.max_resource_bytes, 1, MAX_RESOURCE_BYTES, "max_resource_bytes"),
            (self.max_redirects, 0, MAX_REDIRECTS, "max_redirects"),
            (self.max_results, 1, MAX_RESULTS, "max_results"),
            (self.max_sitemap_depth, 0, MAX_SITEMAP_DEPTH, "max_sitemap_depth"),
            (self.max_sitemap_files, 1, MAX_SITEMAP_FILES, "max_sitemap_files"),
        )
        for value, minimum, maximum, name in integer_limits:
            if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
                raise ValueError(f"{name} must be an integer between {minimum} and {maximum}.")
        if isinstance(self.min_domain_interval, bool) or not isinstance(self.min_domain_interval, (int, float)) or not math.isfinite(self.min_domain_interval) or not 0 <= self.min_domain_interval <= 10:
            raise ValueError("min_domain_interval must be a finite number between 0 and 10 seconds.")
        if not isinstance(self.respect_robots_txt, bool):
            raise ValueError("respect_robots_txt must be a boolean.")


class SearchAdapter(Protocol):
    """Provider-independent contract for a query-based public search adapter."""

    name: str

    def search(self, query: str, limit: int) -> list[SourceCandidate]:
        ...


@dataclass(frozen=True)
class _BoundSearchAdapter:
    name: str
    handler: Callable[[str, int], list[SourceCandidate]]

    def search(self, query: str, limit: int) -> list[SourceCandidate]:
        return self.handler(query, limit)


# Curated public feeds. These are discovery seeds, not a claim of broad coverage.
DEFAULT_FEED_CATALOG = (
    {
        "name": "arXiv — Artificial Intelligence",
        "category": "science",
        "url": "https://export.arxiv.org/rss/cs.AI",
    },
    {
        "name": "arXiv — Astrophysics",
        "category": "science",
        "url": "https://export.arxiv.org/rss/astro-ph",
    },
    {
        "name": "arXiv — Physics",
        "category": "science",
        "url": "https://export.arxiv.org/rss/physics",
    },
    {
        "name": "GitHub Blog",
        "category": "technology",
        "url": "https://github.blog/feed/",
    },
)


def _bounded_limit(value: int | None, default: int) -> int:
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MAX_RESULTS:
        raise ValueError("limit must be an integer between 1 and 25.")
    return value


def _validate_query(query: str) -> str:
    if not isinstance(query, str) or not query.strip():
        raise DiscoveryError("A non-empty search query is required.", "invalid_query")
    cleaned = query.strip()
    if len(cleaned) > 512:
        raise DiscoveryError("Search queries are limited to 512 characters.", "query_too_long")
    return cleaned


def _utc_now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def _validate_public_url(url: str) -> tuple[str, str, str, int, str]:
    if not isinstance(url, str) or not url.strip():
        raise DiscoveryError("A non-empty HTTP(S) URL is required.", "invalid_url")
    raw = url.strip()
    if len(raw) > 8192:
        raise DiscoveryError("The source URL exceeds the configured length limit.", "url_too_long")
    if any(ord(char) <= 0x20 or ord(char) == 0x7f for char in raw):
        raise DiscoveryError("The URL contains whitespace or control characters.", "invalid_url")
    try:
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        if scheme not in {"http", "https"}:
            raise DiscoveryError("Only HTTP and HTTPS URLs are supported.", "unsupported_scheme")
        if not parts.hostname or parts.username is not None or parts.password is not None:
            raise DiscoveryError("The URL is malformed or contains credentials.", "invalid_url")
        port = parts.port or (443 if scheme == "https" else 80)
        if (scheme, port) not in _ALLOWED_PORTS:
            raise DiscoveryError("Only standard HTTP and HTTPS ports are allowed.", "blocked_port")
        host = parts.hostname.rstrip(".").lower()
        if not host or "%" in host:
            raise DiscoveryError("The URL hostname is invalid.", "invalid_url")
        path = parts.path or "/"
        normalized = urlunsplit((scheme, parts.netloc, path, parts.query, ""))
        target = path + (("?" + parts.query) if parts.query else "")
        return normalized, scheme, host, port, target
    except DiscoveryError:
        raise
    except (TypeError, ValueError):
        raise DiscoveryError("The URL is malformed.", "invalid_url") from None


def canonicalize_url(url: str) -> str:
    """Canonicalize a public URL for deduplication without guessing page identity."""
    normalized, scheme, host, port, _ = _validate_public_url(url)
    parts = urlsplit(normalized)
    try:
        literal = ipaddress.ip_address(host)
        netloc_host = "[" + host + "]" if literal.version == 6 else host
    except ValueError:
        netloc_host = host
    netloc = netloc_host if (scheme, port) in _ALLOWED_PORTS else netloc_host + ":" + str(port)
    query_items = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        lower_key = key.lower()
        if lower_key.startswith("utm_") or lower_key in _TRACKING_KEYS:
            continue
        query_items.append((key, value))
    query = urlencode(query_items, doseq=True)
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/") or "/"
    return urlunsplit((scheme, netloc, path, query, ""))


def _remaining_timeout(timeout: float, deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DiscoveryError("The source retrieval exceeded its total request time limit.", "timeout")
    return min(float(timeout), remaining)


def _wait_for_domain(host: str, interval: float, deadline: float | None = None) -> None:
    """Apply a conservative per-host request interval within the request budget."""
    if interval <= 0:
        return
    now = time.monotonic()
    stale_hosts = [key for key, timestamp in _LAST_REQUEST_AT.items() if now - timestamp > 60]
    for key in stale_hosts:
        _LAST_REQUEST_AT.pop(key, None)
    if len(_LAST_REQUEST_AT) >= 1024 and host not in _LAST_REQUEST_AT:
        oldest = sorted(_LAST_REQUEST_AT.items(), key=lambda item: item[1])
        for key, _ in oldest[:len(_LAST_REQUEST_AT) - 1023]:
            _LAST_REQUEST_AT.pop(key, None)
    previous = _LAST_REQUEST_AT.get(host)
    if previous is not None:
        delay = interval - (now - previous)
        if delay > 0:
            if deadline is not None and delay >= deadline - now:
                raise DiscoveryError("The source retrieval exceeded its total request time limit.", "timeout")
            time.sleep(delay)
    _LAST_REQUEST_AT[host] = time.monotonic()


def _resolve_public_addresses(host: str, port: int) -> list[str]:
    try:
        literal = ipaddress.ip_address(host)
        addresses = [literal]
    except ValueError:
        try:
            records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise DiscoveryError("The source hostname could not be resolved.", "dns_error") from None
        addresses = []
        for record in records:
            try:
                addresses.append(ipaddress.ip_address(record[4][0].split("%", 1)[0]))
            except ValueError:
                continue
    if not addresses:
        raise DiscoveryError("The source hostname has no usable IP address.", "dns_error")
    if any(not address.is_global for address in addresses):
        raise DiscoveryError("The source resolves to a private or restricted network address.", "blocked_address")
    return list(dict.fromkeys(str(address) for address in addresses))


class _PinnedHTTPSConnection(HTTPSConnection):
    def __init__(self, hostname: str, address: str, timeout: float):
        super().__init__(address, port=443, timeout=timeout, context=ssl.create_default_context())
        self._original_hostname = hostname

    def connect(self):
        import socket as _socket
        raw = _socket.create_connection((self.host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self._original_hostname)


def _fetch_public_resource(
    url: str,
    *,
    config: DiscoveryConfig,
    accepted_types: set[str],
    allow_missing: bool = False,
    check_redirect_robots: bool = False,
) -> dict:
    """Fetch a small public resource with pinned DNS, TLS verification and bounded redirects."""
    current = url
    visited = set()
    redirects = 0
    deadline = time.monotonic() + config.timeout
    while True:
        normalized, scheme, host, port, target = _validate_public_url(current)
        if normalized in visited:
            raise DiscoveryError("The source returned a redirect loop.", "redirect_loop")
        visited.add(normalized)
        _wait_for_domain(host, config.min_domain_interval, deadline)
        _remaining_timeout(config.timeout, deadline)
        addresses = _resolve_public_addresses(host, port)
        _remaining_timeout(config.timeout, deadline)
        last_error = None
        result = None
        for address in addresses:
            connection = None
            try:
                request_timeout = _remaining_timeout(config.timeout, deadline)
                if scheme == "https":
                    connection = _PinnedHTTPSConnection(host, address, request_timeout)
                else:
                    connection = HTTPConnection(address, port=port, timeout=request_timeout)
                try:
                    literal = ipaddress.ip_address(host)
                    host_header = "[" + host + "]" if literal.version == 6 else host
                except ValueError:
                    host_header = host
                connection.request(
                    "GET",
                    target,
                    headers={
                        "Host": host_header,
                        "User-Agent": USER_AGENT,
                        "Accept": ", ".join(sorted(accepted_types)) + ", */*;q=0.1",
                        "Accept-Encoding": "identity",
                        "Connection": "close",
                    },
                )
                sock = getattr(connection, "sock", None)
                if sock is not None:
                    sock.settimeout(_remaining_timeout(config.timeout, deadline))
                response = connection.getresponse()
                status = response.status
                headers = {key.lower(): value for key, value in response.getheaders()}
                if status in {301, 302, 303, 307, 308}:
                    location = headers.get("location")
                    sock = getattr(connection, "sock", None)
                    if sock is not None:
                        sock.settimeout(_remaining_timeout(config.timeout, deadline))
                    response.read(min(config.max_resource_bytes, 8192))
                    result = {"redirect": urljoin(normalized, location) if location else None}
                    break
                if allow_missing and status in {404, 410}:
                    response.read(min(config.max_resource_bytes, 8192))
                    return {"url": normalized, "status": status, "headers": headers, "body": b""}
                if status < 200 or status >= 300:
                    code = "rate_limited" if status == 429 else "access_denied" if status in {401, 403} else "http_error"
                    raise DiscoveryError("The public source returned HTTP " + str(status) + ".", code)
                media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
                if media_type not in accepted_types:
                    raise DiscoveryError("The source returned an unsupported content type.", "unsupported_content_type")
                encoding = headers.get("content-encoding", "identity").strip().lower()
                if encoding not in {"", "identity"}:
                    raise DiscoveryError("Compressed source responses are not supported.", "unsupported_encoding")
                length = headers.get("content-length")
                if length:
                    try:
                        if int(length) > config.max_resource_bytes:
                            raise DiscoveryError("The source exceeded the configured size limit.", "resource_too_large")
                    except ValueError:
                        raise DiscoveryError("The source returned an invalid content length.", "invalid_response")
                sock = getattr(connection, "sock", None)
                if sock is not None:
                    sock.settimeout(_remaining_timeout(config.timeout, deadline))
                body = response.read(config.max_resource_bytes + 1)
                _remaining_timeout(config.timeout, deadline)
                if len(body) > config.max_resource_bytes:
                    raise DiscoveryError("The source exceeded the configured size limit.", "resource_too_large")
                return {"url": normalized, "status": status, "headers": headers, "body": body}
            except DiscoveryError:
                raise
            except (OSError, HTTPException, ssl.SSLError) as error:
                last_error = error
            finally:
                if connection is not None:
                    connection.close()
        if result is None:
            raise DiscoveryError(
                "Could not retrieve the public source (" +
                (type(last_error).__name__ if last_error else "connection_error") + ").",
                "network_error",
            )
        _remaining_timeout(config.timeout, deadline)
        destination = result.get("redirect")
        if not destination:
            raise DiscoveryError("The source returned an invalid redirect.", "invalid_redirect")
        if redirects >= config.max_redirects:
            raise DiscoveryError("The source exceeded the redirect limit.", "too_many_redirects")
        _validate_public_url(destination)
        if check_redirect_robots:
            _robots_allows(destination, config)
        current = destination
        redirects += 1


def _robots_allows(url: str, config: DiscoveryConfig) -> bool:
    if not config.respect_robots_txt:
        return True
    normalized, scheme, host, port, _ = _validate_public_url(url)
    origin = scheme + "://" + (("[" + host + "]") if ":" in host else host)
    cache_key = origin
    now = time.monotonic()
    expired = [key for key, value in _ROBOTS_CACHE.items() if now - value[0] >= _ROBOTS_CACHE_SECONDS]
    for key in expired:
        _ROBOTS_CACHE.pop(key, None)
    if len(_ROBOTS_CACHE) >= 512 and cache_key not in _ROBOTS_CACHE:
        oldest = sorted(_ROBOTS_CACHE.items(), key=lambda item: item[1][0])
        for key, _ in oldest[:len(_ROBOTS_CACHE) - 511]:
            _ROBOTS_CACHE.pop(key, None)
    cached = _ROBOTS_CACHE.get(cache_key)
    if cached and now - cached[0] < _ROBOTS_CACHE_SECONDS:
        parser, failure = cached[1], cached[2]
    else:
        robots_url = origin + "/robots.txt"
        try:
            response = _fetch_public_resource(
                robots_url,
                config=config,
                accepted_types={"text/plain", "application/octet-stream"},
                allow_missing=True,
            )
            if response["status"] in {404, 410}:
                parser, failure = None, None
            else:
                text = response["body"].decode("utf-8", errors="replace")
                parser = RobotFileParser()
                parser.set_url(robots_url)
                parser.parse(text.splitlines())
                failure = None
        except DiscoveryError as error:
            parser, failure = None, error.code
        _ROBOTS_CACHE[cache_key] = (now, parser, failure)
    if failure:
        raise DiscoveryError(
            "The site's robots policy could not be checked; discovery was stopped.",
            "robots_unavailable",
        )
    if parser is None:
        return True
    if not parser.can_fetch(USER_AGENT, normalized):
        raise DiscoveryError("The site's robots.txt disallows this retrieval.", "blocked_by_robots")
    return True


def _text_only(value: str | None, max_length: int = 500) -> str | None:
    if not value:
        return None
    class TextExtractor(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts = []
        def handle_data(self, data):
            self.parts.append(data)
    parser = TextExtractor()
    try:
        parser.feed(value)
        parser.close()
        text = " ".join(" ".join(parser.parts).split())
    except Exception:
        text = " ".join(re.sub(r"<[^>]*>", " ", value).split())
    text = html.unescape(text).strip()
    return text[:max_length] or None


def _tokens(text: str) -> set[str]:
    """Tokenize Unicode letters/numbers while retaining combining marks."""
    import unicodedata

    tokens = set()
    current = []
    for character in text:
        category = unicodedata.category(character)
        if category[0] in {"L", "N"} or (category[0] == "M" and current):
            current.append(character)
        else:
            if len(current) > 1:
                tokens.add("".join(current).casefold())
            current = []
    if len(current) > 1:
        tokens.add("".join(current).casefold())
    return tokens


def _relevance(query: str, candidate: SourceCandidate) -> float:
    query_tokens = _tokens(query)
    if not query_tokens:
        return 0.0
    title_tokens = _tokens(candidate.title or "")
    other_tokens = _tokens((candidate.snippet or "") + " " + urlsplit(candidate.url).path)
    title_hits = len(query_tokens & title_tokens)
    other_hits = len(query_tokens & other_tokens)
    # A transparent lexical overlap heuristic, not a credibility or truth score.
    return round(min(1.0, (title_hits * 2 + other_hits) / (len(query_tokens) * 2)), 4)


def normalize_candidates(
    candidates: list[SourceCandidate],
    query: str = "",
    limit: int = 10,
) -> list[SourceCandidate]:
    """Canonicalize, deduplicate, rank by lexical relevance and cap results."""
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= MAX_RESULTS:
        raise ValueError("limit must be between 1 and 25.")
    deduplicated: dict[str, SourceCandidate] = {}
    for candidate in candidates:
        try:
            canonical = canonicalize_url(candidate.url)
        except DiscoveryError:
            continue
        existing = deduplicated.get(canonical)
        base_candidate = SourceCandidate(
            url=candidate.url,
            canonical_url=canonical,
            title=_text_only(candidate.title, 250),
            snippet=_text_only(candidate.snippet, 500),
            source_type=candidate.source_type,
            discovery_method=candidate.discovery_method,
            discovered_at=candidate.discovered_at,
            published_at=candidate.published_at,
            last_modified_at=candidate.last_modified_at,
        )
        normalized = SourceCandidate(
            **{**base_candidate.__dict__, "relevance_score": _relevance(query, base_candidate)}
        )
        if (
            existing is None
            or normalized.relevance_score > existing.relevance_score
            or (not existing.title and normalized.title)
        ):
            deduplicated[canonical] = normalized
    ranked = list(deduplicated.values())
    ranked.sort(key=lambda item: (-item.relevance_score, item.canonical_url))
    return ranked[:limit]


def _unwrap_duckduckgo_url(url: str) -> str | None:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if host.endswith("duckduckgo.com") and parts.path.startswith("/l/"):
            target = parse_qs(parts.query).get("uddg", [None])[0]
            return target
        if parts.scheme.lower() in {"http", "https"} and parts.hostname and not host.endswith("duckduckgo.com"):
            return url
    except ValueError:
        return None
    return None


def _parse_feed_date(value: str | None) -> str | None:
    if not value:
        return None
    raw = value.strip()
    try:
        parsed = parsedate_to_datetime(raw)
        return parsed.isoformat()
    except (TypeError, ValueError, OverflowError):
        return raw[:100]


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].split(":")[-1].lower()


def _child_text(element: ET.Element, names: set[str]) -> str | None:
    for child in list(element):
        if _local_name(child.tag) in names:
            value = " ".join("".join(child.itertext()).split())
            if value:
                return value
    return None


def _feed_link(element: ET.Element) -> str | None:
    for child in list(element):
        if _local_name(child.tag) != "link":
            continue
        href = child.attrib.get("href")
        rel = child.attrib.get("rel", "alternate")
        if href and rel in {"alternate", ""}:
            return href.strip()
        if child.text and child.text.strip():
            return child.text.strip()
    return None


def _parse_feed(body: bytes, base_url: str, discovered_at: str, limit: int) -> list[SourceCandidate]:
    upper = body.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise DiscoveryError("DTD and entity declarations are not accepted in feeds.", "unsafe_xml")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise DiscoveryError("The feed is not well-formed XML.", "invalid_feed") from None
    root_name = _local_name(root.tag)
    if root_name == "rss":
        container = next((item for item in list(root) if _local_name(item.tag) == "channel"), root)
        entries = [item for item in list(container) if _local_name(item.tag) == "item"]
        source_type = "rss"
    elif root_name == "feed":
        entries = [item for item in list(root) if _local_name(item.tag) == "entry"]
        source_type = "atom"
    elif root_name == "rdf":
        entries = [item for item in list(root) if _local_name(item.tag) == "item"]
        source_type = "rss"
    else:
        raise DiscoveryError("The XML document is not a recognized RSS or Atom feed.", "invalid_feed")
    results = []
    for entry in entries:
        if len(results) >= limit:
            break
        title = _child_text(entry, {"title"})
        link = _feed_link(entry) or _child_text(entry, {"link"})
        if not link:
            continue
        absolute = urljoin(base_url, link)
        try:
            canonical = canonicalize_url(absolute)
        except DiscoveryError:
            continue
        snippet = _child_text(entry, {"description", "summary", "content", "encoded"})
        date = _child_text(entry, {"pubdate", "published", "updated", "date"})
        results.append(SourceCandidate(
            url=absolute,
            canonical_url=canonical,
            title=title,
            snippet=_text_only(snippet),
            source_type=source_type,
            discovery_method="feed",
            discovered_at=discovered_at,
            published_at=_parse_feed_date(date),
        ))
    return results


def _parse_sitemap(body: bytes, base_url: str, discovered_at: str, limit: int):
    upper = body.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise DiscoveryError("DTD and entity declarations are not accepted in sitemaps.", "unsafe_xml")
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        raise DiscoveryError("The sitemap is not well-formed XML.", "invalid_sitemap") from None
    root_name = _local_name(root.tag)
    entries = []
    nested = []
    if root_name == "urlset":
        for item in list(root):
            if _local_name(item.tag) != "url":
                continue
            loc = _child_text(item, {"loc"})
            lastmod = _child_text(item, {"lastmod"})
            if loc:
                try:
                    canonicalize_url(urljoin(base_url, loc))
                except DiscoveryError:
                    continue
                entries.append((urljoin(base_url, loc), lastmod))
                if len(entries) >= limit:
                    break
    elif root_name == "sitemapindex":
        for item in list(root):
            if _local_name(item.tag) == "sitemap":
                loc = _child_text(item, {"loc"})
                if loc:
                    try:
                        canonicalize_url(urljoin(base_url, loc))
                    except DiscoveryError:
                        continue
                    nested.append(urljoin(base_url, loc))
                    if len(nested) >= limit:
                        break
    else:
        raise DiscoveryError("The XML document is not a sitemap.", "invalid_sitemap")
    return entries[:limit], nested[:limit]


def _parse_crossref_json(body: bytes, discovered_at: str, limit: int) -> list[SourceCandidate]:
    """Parse a bounded Crossref works response into scholarly metadata candidates."""
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise DiscoveryError("Crossref returned invalid JSON.", "invalid_crossref_response") from None
    message = payload.get("message") if isinstance(payload, dict) else None
    items = message.get("items") if isinstance(message, dict) else None
    if not isinstance(items, list):
        raise DiscoveryError("Crossref returned an unexpected works response.", "invalid_crossref_response")

    results = []
    for item in items:
        if len(results) >= limit or not isinstance(item, dict):
            break
        titles = item.get("title")
        title = titles[0] if isinstance(titles, list) and titles and isinstance(titles[0], str) else None
        doi = item.get("DOI")
        target = item.get("URL")
        if not isinstance(target, str) or not target.strip():
            target = "https://doi.org/" + doi if isinstance(doi, str) and doi.strip() else None
        if not title or not target:
            continue
        try:
            canonical = canonicalize_url(target)
        except DiscoveryError:
            continue
        abstract = _text_only(item.get("abstract"), max_length=1200)
        date_value = item.get("published") or item.get("published-print") or item.get("published-online")
        published_at = None
        date_parts = date_value.get("date-parts") if isinstance(date_value, dict) else None
        if isinstance(date_parts, list) and date_parts and isinstance(date_parts[0], list):
            parts = date_parts[0][:3]
            if parts and all(isinstance(value, int) and not isinstance(value, bool) for value in parts):
                published_at = "-".join(
                    str(value).zfill(2) if index else str(value)
                    for index, value in enumerate(parts)
                )
        results.append(SourceCandidate(
            url=target,
            canonical_url=canonical,
            title=title.strip()[:500],
            snippet=abstract,
            source_type="scholarly_metadata",
            discovery_method="crossref_public_api",
            discovered_at=discovered_at,
            published_at=published_at,
        ))
    return results


class SourceDiscoveryEngine:
    """Bounded discovery from public scholarly APIs, feeds and sitemaps."""

    def __init__(
        self,
        config: DiscoveryConfig | None = None,
        search_adapters: list[SearchAdapter] | None = None,
    ):
        self.config = config or DiscoveryConfig()
        if search_adapters is None:
            # Prefer public, keyless scholarly endpoints. HTML search is not a
            # dependable automation interface and may present human challenges.
            self.search_adapters = [
                _BoundSearchAdapter("crossref_public_api", self.search_crossref),
                _BoundSearchAdapter("arxiv_public_api", self.search_arxiv),
                _BoundSearchAdapter("github_public_html", self.search_open_repositories),
            ]
        else:
            if not isinstance(search_adapters, list) or any(
                not isinstance(getattr(adapter, "name", None), str)
                or not getattr(adapter, "name", "").strip()
                or not callable(getattr(adapter, "search", None))
                for adapter in search_adapters
            ):
                raise TypeError("search_adapters must be a list of named adapters with a search() method.")
            self.search_adapters = list(search_adapters)

    def search_crossref(self, query: str, limit: int | None = None) -> list[SourceCandidate]:
        """Search Crossref's public works metadata endpoint without credentials."""
        query = _validate_query(query)
        count = _bounded_limit(limit, self.config.max_results)
        from urllib.parse import urlencode
        search_url = "https://api.crossref.org/works?" + urlencode({
            "query.bibliographic": query,
            "rows": count,
            "select": "DOI,title,URL,abstract,published,published-print,published-online",
        })
        _robots_allows(search_url, self.config)
        deadline = time.monotonic() + self.config.timeout
        _wait_for_domain("api.crossref.org", max(1.0, self.config.min_domain_interval), deadline)
        response = _fetch_public_resource(
            search_url,
            config=self.config,
            accepted_types={"application/json"},
            check_redirect_robots=True,
        )
        _robots_allows(response["url"], self.config)
        results = _parse_crossref_json(response["body"], _utc_now(), count)
        if not results:
            raise DiscoveryError("Crossref returned no usable scholarly records.", "no_crossref_results")
        return normalize_candidates(results, query, count)

    def search_arxiv(self, query: str, limit: int | None = None) -> list[SourceCandidate]:
        """Search the public arXiv Atom API with conservative request spacing."""
        query = _validate_query(query)
        count = _bounded_limit(limit, self.config.max_results)
        from urllib.parse import urlencode
        stop_words = {
            "about", "after", "also", "and", "are", "does", "evidence", "facts",
            "for", "from", "how", "into", "main", "of", "on", "or", "relevant",
            "the", "their", "these", "this", "what", "which", "with",
        }
        terms = []
        for token in re.findall(r"[a-zA-Z0-9]+", query.casefold()):
            if len(token) > 1 and token not in stop_words and token not in terms:
                terms.append(token)
            if len(terms) >= 8:
                break
        if not terms:
            raise DiscoveryError("The query has no searchable terms for arXiv.", "invalid_query")
        search_expression = " OR ".join("all:" + token for token in terms)
        search_url = "https://export.arxiv.org/api/query?" + urlencode({
            "search_query": search_expression,
            "start": 0,
            "max_results": count,
            "sortBy": "relevance",
            "sortOrder": "descending",
        })
        _robots_allows(search_url, self.config)
        deadline = time.monotonic() + self.config.timeout
        _wait_for_domain("export.arxiv.org", max(3.0, self.config.min_domain_interval), deadline)
        response = _fetch_public_resource(
            search_url,
            config=self.config,
            accepted_types=_XML_TYPES,
            check_redirect_robots=True,
        )
        _robots_allows(response["url"], self.config)
        parsed = _parse_feed(response["body"], response["url"], _utc_now(), count)
        results = [
            SourceCandidate(
                url=item.url,
                canonical_url=item.canonical_url,
                title=item.title,
                snippet=item.snippet,
                source_type="arxiv_preprint",
                discovery_method="arxiv_public_api",
                discovered_at=item.discovered_at,
                published_at=item.published_at,
            )
            for item in parsed
        ]
        if not results:
            raise DiscoveryError("arXiv returned no matching preprints.", "no_arxiv_results")
        return normalize_candidates(results, query, count)

    def search_public_web(self, query: str, limit: int | None = None) -> list[SourceCandidate]:
        query = _validate_query(query)
        from urllib.parse import urlencode
        try:
            from .webpage_reader import read_webpage, WebpageReadError
        except ImportError:
            from webpage_reader import read_webpage, WebpageReadError
        count = _bounded_limit(limit, self.config.max_results)
        search_url = "https://html.duckduckgo.com/html/?" + urlencode({"q": query.strip()})
        _robots_allows(search_url, self.config)
        _wait_for_domain("html.duckduckgo.com", self.config.min_domain_interval)
        try:
            page = read_webpage(
                search_url,
                timeout=self.config.timeout,
                max_bytes=self.config.max_resource_bytes,
                max_redirects=0,
            )
        except WebpageReadError as error:
            raise DiscoveryError(
                "The public search page could not be read (" + error.code + ").",
                "search_page_unavailable",
            ) from None
        results = []
        for link in page.get("links", []):
            target = _unwrap_duckduckgo_url(link.get("url", ""))
            if not target:
                continue
            try:
                canonical = canonicalize_url(target)
            except DiscoveryError:
                continue
            results.append(SourceCandidate(
                url=target,
                canonical_url=canonical,
                title=link.get("text") or None,
                snippet=None,
                source_type="webpage",
                discovery_method="public_html_search",
                discovered_at=_utc_now(),
            ))
            if len(results) >= count * 2:
                break
        if not results:
            raise DiscoveryError(
                "The public search page returned no extractable results. It may have changed or restricted automated access.",
                "no_search_results",
            )
        return normalize_candidates(results, query, count)

    def search_open_repositories(self, query: str, limit: int | None = None) -> list[SourceCandidate]:
        query = _validate_query(query)
        from urllib.parse import urlencode
        try:
            from .webpage_reader import read_webpage, WebpageReadError
        except ImportError:
            from webpage_reader import read_webpage, WebpageReadError
        count = _bounded_limit(limit, self.config.max_results)
        search_url = "https://github.com/search?" + urlencode({"q": query.strip(), "type": "repositories"})
        _robots_allows(search_url, self.config)
        _wait_for_domain("github.com", self.config.min_domain_interval)
        try:
            page = read_webpage(
                search_url,
                timeout=self.config.timeout,
                max_bytes=self.config.max_resource_bytes,
                max_redirects=0,
            )
        except WebpageReadError as error:
            raise DiscoveryError(
                "The public repository search page could not be read (" + error.code + ").",
                "repository_search_unavailable",
            ) from None
        results = []
        reserved = {
            "about", "account", "apps", "collections", "enterprise", "events",
            "features", "issues", "login", "marketplace", "notifications",
            "orgs", "pricing", "pulls", "search", "settings", "site", "sponsors",
            "topics", "trending", "users",
        }
        for link in page.get("links", []):
            target = link.get("url", "")
            try:
                parts = urlsplit(target)
                path_parts = [part for part in parts.path.split("/") if part]
                if (parts.hostname or "").lower() not in {"github.com", "www.github.com"}:
                    continue
                if len(path_parts) != 2 or path_parts[0].lower() in reserved:
                    continue
                if any(part.startswith(".") for part in path_parts):
                    continue
                canonical = canonicalize_url(target)
            except (ValueError, DiscoveryError):
                continue
            results.append(SourceCandidate(
                url=target,
                canonical_url=canonical,
                title=link.get("text") or "/".join(path_parts),
                snippet=None,
                source_type="open_repository",
                discovery_method="github_public_html",
                discovered_at=_utc_now(),
            ))
            if len(results) >= count * 3:
                break
        if not results:
            raise DiscoveryError(
                "The public repository page returned no extractable repositories. Access may be restricted or the page format may have changed.",
                "no_repository_results",
            )
        return normalize_candidates(results, query, count)

    def discover_feed(self, feed_url: str, limit: int | None = None) -> list[SourceCandidate]:
        count = _bounded_limit(limit, self.config.max_results)
        _robots_allows(feed_url, self.config)
        response = _fetch_public_resource(
            feed_url,
            config=self.config,
            accepted_types=_XML_TYPES,
            check_redirect_robots=True,
        )
        _robots_allows(response["url"], self.config)
        return normalize_candidates(
            _parse_feed(response["body"], response["url"], _utc_now(), count),
            query="",
            limit=count,
        )

    def discover_sitemap(self, sitemap_url: str, limit: int | None = None) -> list[SourceCandidate]:
        count = _bounded_limit(limit, self.config.max_results)
        results: list[SourceCandidate] = []
        visited: set[str] = set()
        queued: set[str] = set()
        queue: list[tuple[str, int]] = [(sitemap_url, 0)]
        files_fetched = 0
        traversal_truncated = False
        while queue and len(results) < count and files_fetched < self.config.max_sitemap_files:
            files_fetched += 1
            current, depth = queue.pop(0)
            try:
                canonical_sitemap = canonicalize_url(current)
                queued.discard(canonical_sitemap)
            except DiscoveryError:
                continue
            if canonical_sitemap in visited:
                continue
            visited.add(canonical_sitemap)
            _robots_allows(current, self.config)
            response = _fetch_public_resource(
                current,
                config=self.config,
                accepted_types=_XML_TYPES,
                check_redirect_robots=True,
            )
            _robots_allows(response["url"], self.config)
            entries, nested = _parse_sitemap(
                response["body"], response["url"], _utc_now(), count - len(results)
            )
            for target, lastmod in entries:
                try:
                    canonical = canonicalize_url(target)
                except DiscoveryError:
                    continue
                results.append(SourceCandidate(
                    url=target,
                    canonical_url=canonical,
                    title=None,
                    snippet=None,
                    source_type="webpage",
                    discovery_method="sitemap",
                    discovered_at=_utc_now(),
                    last_modified_at=lastmod,
                ))
                if len(results) >= count:
                    break
            if depth < self.config.max_sitemap_depth:
                for item in nested:
                    try:
                        nested_key = canonicalize_url(item)
                    except DiscoveryError:
                        continue
                    if nested_key in visited or nested_key in queued:
                        continue
                    if len(visited) + len(queued) >= self.config.max_sitemap_files:
                        traversal_truncated = True
                        break
                    queued.add(nested_key)
                    queue.append((item, depth + 1))
        if len(results) < count and (queue or traversal_truncated) and files_fetched >= self.config.max_sitemap_files:
            raise DiscoveryError(
                "The sitemap traversal reached its configured file limit.",
                "sitemap_limit_reached",
                partial_results=results,
            )
        if not results:
            raise DiscoveryError("The sitemap contained no usable page URLs.", "empty_sitemap")
        return normalize_candidates(results, query="", limit=count)

    def discover(
        self,
        query: str,
        *,
        feed_urls: tuple[str, ...] | list[str] = (),
        sitemap_urls: tuple[str, ...] | list[str] = (),
        include_open_repositories: bool = True,
        limit: int | None = None,
    ) -> DiscoveryReport:
        """Run available discovery methods and preserve partial failures explicitly."""
        query = _validate_query(query)
        count = _bounded_limit(limit, self.config.max_results)
        if not isinstance(feed_urls, (tuple, list)) or len(feed_urls) > MAX_FEED_SOURCES:
            raise DiscoveryError(f"At most {MAX_FEED_SOURCES} feed URLs may be supplied.", "source_limit_exceeded")
        if not isinstance(sitemap_urls, (tuple, list)) or len(sitemap_urls) > MAX_SITEMAP_SOURCES:
            raise DiscoveryError(f"At most {MAX_SITEMAP_SOURCES} sitemap URLs may be supplied.", "source_limit_exceeded")
        report = DiscoveryReport(query=query.strip())
        collected: list[SourceCandidate] = []
        methods = [
            (
                adapter.name,
                lambda selected=adapter: selected.search(query, count),
            )
            for adapter in self.search_adapters
            if include_open_repositories or adapter.name != "github_public_html"
        ]
        for index, feed_url in enumerate(feed_urls):
            methods.append(("feed_" + str(index + 1), lambda value=feed_url: self.discover_feed(value, count)))
        for index, sitemap_url in enumerate(sitemap_urls):
            methods.append(("sitemap_" + str(index + 1), lambda value=sitemap_url: self.discover_sitemap(value, count)))
        for method, operation in methods:
            report.methods_attempted.append(method)
            try:
                adapter_results = operation()
                if not isinstance(adapter_results, list) or any(
                    not isinstance(item, SourceCandidate) for item in adapter_results
                ):
                    raise DiscoveryError(
                        "The discovery adapter returned an invalid result set.",
                        "invalid_adapter_result",
                    )
                collected.extend(adapter_results[:count])
            except DiscoveryError as error:
                collected.extend(error.partial_results)
                report.errors.append({
                    "method": method,
                    "code": error.code,
                    "message": str(error),
                })
            except Exception as error:
                report.errors.append({
                    "method": method,
                    "code": "adapter_error",
                    "message": "The discovery adapter failed (" + type(error).__name__ + ").",
                })
        report.candidates = normalize_candidates(collected, query, count)
        if report.candidates and report.errors:
            report.status = "partial"
        elif not report.candidates:
            report.status = "failed"
        return report


def discover_sources(
    query: str,
    *,
    feed_urls: tuple[str, ...] | list[str] = (),
    sitemap_urls: tuple[str, ...] | list[str] = (),
    include_open_repositories: bool = True,
    limit: int = 10,
) -> dict:
    """Convenience entry point returning a JSON-serializable discovery report."""
    engine = SourceDiscoveryEngine(DiscoveryConfig(max_results=limit))
    return engine.discover(
        query,
        feed_urls=feed_urls,
        sitemap_urls=sitemap_urls,
        include_open_repositories=include_open_repositories,
        limit=limit,
    ).to_dict()


def discover_default_feeds(
    categories: tuple[str, ...] | list[str] | None = None,
    *,
    limit_per_feed: int = 10,
) -> dict:
    """Discover entries from the small, explicit public-feed seed catalogue."""
    limit_per_feed = _bounded_limit(limit_per_feed, 10)
    selected = [
        item for item in DEFAULT_FEED_CATALOG
        if categories is None or item["category"] in set(categories)
    ]
    engine = SourceDiscoveryEngine(DiscoveryConfig(max_results=limit_per_feed))
    candidates = []
    errors = []
    for item in selected:
        try:
            candidates.extend(engine.discover_feed(item["url"], limit_per_feed))
        except DiscoveryError as error:
            errors.append({
                "method": "feed_catalog",
                "source": item["name"],
                "code": error.code,
                "message": str(error),
            })
    return {
        "status": "completed" if candidates and not errors else "partial" if candidates else "failed",
        "sources": [item.__dict__ for item in normalize_candidates(candidates, "", MAX_RESULTS * 1)],
        "errors": errors,
    }
