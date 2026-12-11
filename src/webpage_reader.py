"""Safe, bounded HTML webpage reader for Neha's research engine.

The reader performs direct HTTP(S) requests without environment proxies, cookies,
browser execution, or application credentials. Each connection is pinned to a
validated public DNS address to reduce DNS-rebinding/SSRF exposure.
"""
from __future__ import annotations

import http.client
import ipaddress
import math
import re
import socket
import ssl
import time
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit


MAX_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 15
MAX_REDIRECTS = 5
_ALLOWED_SCHEMES = {"http", "https"}
_ALLOWED_PORTS = {80, 443}
_SKIP_TEXT_TAGS = {"script", "style", "noscript", "svg", "canvas", "template"}
_BLOCKED_IP_TEXT = "The destination resolves to a non-public IP address."


def _validate_timeout(value: float) -> float:
    """Reject booleans, non-numbers and non-finite timeout values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WebpageReadError("Timeout must be a finite number between 0 and 60 seconds.", "invalid_limit")
    try:
        numeric = float(value)
    except (OverflowError, TypeError, ValueError):
        raise WebpageReadError("Timeout must be a finite number between 0 and 60 seconds.", "invalid_limit") from None
    if not math.isfinite(numeric) or not 0 < numeric <= 60:
        raise WebpageReadError("Timeout must be a finite number between 0 and 60 seconds.", "invalid_limit")
    return numeric


def _validate_integer_limit(value, minimum: int, maximum: int, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        raise WebpageReadError(f"{label} must be an integer between {minimum} and {maximum}.", "invalid_limit")
    return value


def _remaining_timeout(timeout: float, deadline: float | None) -> float:
    """Return the remaining request budget or raise a stable timeout error."""
    if deadline is None:
        return float(timeout)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise WebpageReadError("The webpage retrieval exceeded its total time limit.", "timeout")
    return min(float(timeout), remaining)


class WebpageReadError(Exception):
    """Base error with a stable machine-readable code."""

    def __init__(self, message: str, code: str = "read_error"):
        super().__init__(message)
        self.code = code


class EmptyPageError(WebpageReadError):
    def __init__(self):
        super().__init__("The page did not contain readable text.", "empty_page")


class _PageParser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title_parts = []
        self.text_parts = []
        self.headings = []
        self.links = []
        self.metadata = {}
        self._skip_depth = 0
        self._title_depth = 0
        self._head_depth = 0
        self._heading_tag = None
        self._heading_parts = None
        self._anchor = None
        self._link_text = []

    @staticmethod
    def _clean(value):
        return re.sub(r"\s+", " ", str(value or "")).strip()

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = {str(k).lower(): v for k, v in attrs}
        if tag in _SKIP_TEXT_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        if tag == "head":
            self._head_depth += 1
            return

        if tag == "title":
            self._title_depth += 1
        if tag == "meta":
            key = (attrs.get("property") or attrs.get("name") or attrs.get("itemprop") or "").strip().lower()
            value = self._clean(attrs.get("content"))
            if key and value:
                self.metadata.setdefault(key, value)
        if tag == "link":
            rel = (attrs.get("rel") or "").lower().split()
            href = attrs.get("href")
            if "canonical" in rel and href:
                self.metadata.setdefault("canonical", urljoin(self.base_url, href.strip()))
        if re.fullmatch(r"h[1-6]", tag):
            self._heading_tag = tag
            self._heading_parts = []
        if tag == "a":
            href = attrs.get("href")
            self._anchor = urljoin(self.base_url, href.strip()) if isinstance(href, str) and href.strip() else None
            self._link_text = []
        if tag in {"p", "div", "br", "li", "tr", "section", "article", "main", "header", "footer"}:
            self.text_parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP_TEXT_TAGS:
            if self._skip_depth:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "head":
            if self._head_depth:
                self._head_depth -= 1
            return
        if tag == "title" and self._title_depth:
            self._title_depth -= 1
        if self._heading_tag == tag and self._heading_parts is not None:
            heading_text = self._clean("".join(self._heading_parts))
            if heading_text:
                self.headings.append({"level": int(tag[1]), "text": heading_text})
            self._heading_tag = None
            self._heading_parts = None
        if tag == "a" and self._anchor:
            label = self._clean("".join(self._link_text))
            self.links.append({"text": label, "url": self._anchor})
            self._anchor = None
            self._link_text = []
        if tag in {"p", "div", "br", "li", "tr", "section", "article", "main", "header", "footer"}:
            self.text_parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth:
            return
        if not data:
            return
        if self._title_depth:
            self.title_parts.append(data)
            return
        if self._head_depth:
            return
        self.text_parts.append(data)
        if self._heading_parts is not None:
            self._heading_parts.append(data)
        if self._anchor is not None:
            self._link_text.append(data)


def _validate_url(url: str):
    if not isinstance(url, str) or not url.strip():
        raise WebpageReadError("A non-empty URL is required.", "invalid_url")
    raw_url = url.strip()
    if any(ord(char) <= 0x20 or ord(char) == 0x7f for char in raw_url):
        raise WebpageReadError("The URL contains whitespace or control characters.", "invalid_url")
    try:
        parts = urlsplit(raw_url)
        scheme = parts.scheme.lower()
        if scheme not in _ALLOWED_SCHEMES:
            raise WebpageReadError("Only HTTP and HTTPS URLs are supported.", "unsupported_scheme")
        if not parts.hostname or parts.username is not None or parts.password is not None:
            raise WebpageReadError("The URL is malformed or contains credentials.", "invalid_url")
        try:
            port = parts.port or (443 if scheme == "https" else 80)
        except ValueError:
            raise WebpageReadError("The URL contains an invalid port.", "invalid_url")
        if port not in _ALLOWED_PORTS or (scheme == "https" and port != 443) or (scheme == "http" and port != 80):
            raise WebpageReadError("Only the standard HTTP and HTTPS ports are allowed.", "blocked_port")
        host = parts.hostname.rstrip(".")
        if not host or "%" in host:
            raise WebpageReadError("The URL hostname is invalid.", "invalid_url")
        path = parts.path or "/"
        normalized = urlunsplit((scheme, parts.netloc, path, parts.query, ""))
        return normalized, scheme, host, port, path + (("?" + parts.query) if parts.query else "")
    except WebpageReadError:
        raise
    except (TypeError, ValueError):
        raise WebpageReadError("The URL is malformed.", "invalid_url")


def _resolve_public_addresses(host: str, port: int):
    try:
        literal = ipaddress.ip_address(host)
        addresses = [literal]
    except ValueError:
        try:
            records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            raise WebpageReadError("The webpage hostname could not be resolved.", "dns_error")
        addresses = []
        for record in records:
            try:
                addresses.append(ipaddress.ip_address(record[4][0].split("%", 1)[0]))
            except ValueError:
                continue
    if not addresses:
        raise WebpageReadError("The webpage hostname has no usable IP address.", "dns_error")
    # Fail closed if any answer is non-public; do not select a public answer
    # while silently ignoring a private answer in the same DNS response.
    if any(not address.is_global for address in addresses):
        raise WebpageReadError(_BLOCKED_IP_TEXT, "blocked_address")
    return list(dict.fromkeys(str(address) for address in addresses))


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname, address, timeout, context):
        super().__init__(address, port=443, timeout=timeout, context=context)
        self._original_hostname = hostname

    def connect(self):
        raw = socket.create_connection((self.host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self._original_hostname)


def _request_once(url: str, timeout: float, max_bytes: int, *, deadline: float | None = None):
    normalized, scheme, host, port, target = _validate_url(url)
    _remaining_timeout(timeout, deadline)
    addresses = _resolve_public_addresses(host, port)
    _remaining_timeout(timeout, deadline)
    last_error = None
    for address in addresses:
        connection = None
        try:
            request_timeout = _remaining_timeout(timeout, deadline)
            if scheme == "https":
                connection = _PinnedHTTPSConnection(host, address, request_timeout, ssl.create_default_context())
            else:
                connection = http.client.HTTPConnection(address, port=port, timeout=request_timeout)
            try:
                host_ip = ipaddress.ip_address(host)
                host_header = f"[{host}]" if host_ip.version == 6 else host
            except ValueError:
                host_header = host
            connection.request(
                "GET", target,
                headers={
                    "Host": host_header,
                    "User-Agent": "NehaResearchReader/1.0",
                    "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.8",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            sock = getattr(connection, "sock", None)
            if sock is not None:
                sock.settimeout(_remaining_timeout(timeout, deadline))
            response = connection.getresponse()
            status = response.status
            headers = {key.lower(): value for key, value in response.getheaders()}
            if status in {301, 302, 303, 307, 308}:
                location = headers.get("location")
                sock = getattr(connection, "sock", None)
                if sock is not None:
                    sock.settimeout(_remaining_timeout(timeout, deadline))
                response.read(min(max_bytes, 8192))
                return {"redirect": urljoin(normalized, location) if location else None}
            if status < 200 or status >= 300:
                raise WebpageReadError(f"The webpage returned HTTP {status}.", "http_error")
            content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type not in {"text/html", "application/xhtml+xml", "application/pdf"}:
                raise WebpageReadError("The URL did not return a supported HTML or PDF resource.", "unsupported_content_type")
            content_encoding = headers.get("content-encoding", "identity").lower().strip()
            if content_encoding not in {"", "identity"}:
                raise WebpageReadError("Compressed webpage responses are not supported.", "unsupported_encoding")
            length = headers.get("content-length")
            if length:
                try:
                    if int(length) > max_bytes:
                        raise WebpageReadError("The webpage exceeded the configured size limit.", "page_too_large")
                except ValueError:
                    raise WebpageReadError("The webpage returned an invalid content length.", "invalid_response")
            sock = getattr(connection, "sock", None)
            if sock is not None:
                sock.settimeout(_remaining_timeout(timeout, deadline))
            body = response.read(max_bytes + 1)
            _remaining_timeout(timeout, deadline)
            if len(body) > max_bytes:
                raise WebpageReadError("The webpage exceeded the configured size limit.", "page_too_large")
            return {"url": normalized, "status": status, "headers": headers, "body": body}
        except WebpageReadError:
            raise
        except (socket.timeout, TimeoutError) as error:
            raise WebpageReadError("The webpage retrieval timed out.", "timeout") from error
        except (OSError, http.client.HTTPException, ssl.SSLError) as error:
            last_error = error
        finally:
            if connection is not None:
                connection.close()
    raise WebpageReadError(
        f"Could not retrieve the webpage ({type(last_error).__name__ if last_error else 'connection_error'}).",
        "network_error",
    )


def _decode_html(body: bytes, content_type: str):
    charset = None
    match = re.search(r"charset\s*=\s*['\"]?([a-zA-Z0-9._-]+)", content_type, re.I)
    if match:
        charset = match.group(1)
    if not charset:
        head = body[:8192].decode("ascii", errors="ignore")
        match = re.search(r"<meta[^>]+charset\s*=\s*['\"]?([a-zA-Z0-9._-]+)", head, re.I)
        if not match:
            match = re.search(r"<meta[^>]+content=['\"][^'\"]*charset=([a-zA-Z0-9._-]+)", head, re.I)
        if match:
            charset = match.group(1)
    try:
        return body.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def _safe_link_url(value: str):
    try:
        parts = urlsplit(value)
        if parts.scheme.lower() not in _ALLOWED_SCHEMES or not parts.hostname:
            return False
        if parts.username is not None or parts.password is not None:
            return False
        return True
    except ValueError:
        return False


def read_webpage(url: str, *, timeout: int = DEFAULT_TIMEOUT, max_bytes: int = MAX_BYTES,
                 max_redirects: int = MAX_REDIRECTS):
    """Fetch and extract one public HTML page into a normalized dictionary."""
    timeout = _validate_timeout(timeout)
    _validate_integer_limit(max_bytes, 1, MAX_BYTES, "max_bytes")
    _validate_integer_limit(max_redirects, 0, MAX_REDIRECTS, "max_redirects")

    deadline = time.monotonic() + timeout
    current_url, *_ = _validate_url(url)
    requested_url = current_url
    visited = set()
    redirects = 0
    while True:
        if current_url in visited:
            raise WebpageReadError("The webpage returned a redirect loop.", "redirect_loop")
        visited.add(current_url)
        result = _request_once(current_url, timeout, max_bytes, deadline=deadline)
        if "redirect" not in result:
            break
        destination = result["redirect"]
        if not destination:
            raise WebpageReadError("The webpage returned an invalid redirect.", "invalid_redirect")
        if redirects >= max_redirects:
            raise WebpageReadError("The webpage exceeded the redirect limit.", "too_many_redirects")
        current_url, *_ = _validate_url(destination)
        redirects += 1

    content_type = result["headers"].get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type not in {"text/html", "application/xhtml+xml"}:
        raise WebpageReadError("The URL did not return an HTML page.", "unsupported_content_type")
    html = _decode_html(result["body"], content_type)
    parser = _PageParser(result["url"])
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        # HTMLParser is intentionally tolerant; retain content parsed so far.
        pass

    text = "".join(parser.text_parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    js_signals = _javascript_signals(html)
    likely_js = bool(js_signals) and len(text) < 300
    if not text:
        if js_signals:
            raise WebpageReadError(
                "This page appears to require JavaScript rendering; the HTTP reader does not execute JavaScript.",
                "javascript_required",
            )
        raise EmptyPageError()

    metadata = parser.metadata
    title = _PageParser._clean("".join(parser.title_parts)) or metadata.get("og:title") or metadata.get("twitter:title")
    description = metadata.get("description") or metadata.get("og:description") or metadata.get("twitter:description")
    canonical = metadata.get("canonical") or result["url"]
    if not _safe_link_url(canonical):
        canonical = result["url"]

    return {
        "url": result["url"],
        "requested_url": requested_url,
        "final_url": result["url"],
        "canonical_url": canonical,
        "status_code": result["status"],
        "content_type": content_type,
        "title": title or None,
        "description": description or None,
        "author": metadata.get("author") or metadata.get("article:author"),
        "publisher": metadata.get("publisher") or metadata.get("og:site_name"),
        "published_at": metadata.get("article:published_time") or metadata.get("datepublished") or metadata.get("date"),
        "updated_at": metadata.get("article:modified_time") or metadata.get("datemodified") or metadata.get("last-modified"),
        "headings": parser.headings,
        "links": [
            link for link in parser.links
            if link["url"] and _safe_link_url(link["url"])
        ],
        "text": text,
        "bytes_read": len(result["body"]),
        "redirect_count": redirects,
        "rendering_status": "likely_javascript_required" if likely_js else "static_html",
        "javascript_signals": js_signals,
    }


def _javascript_signals(html: str):
    """Return conservative indicators that a page may need a JS renderer.

    This inspects source text only; it never executes scripts.
    """
    checks = (
        ("app_root", r"""(?:id|data-app)=["'](?:root|app|__next|__nuxt)["']"""),
        ("react_root", r"""data-reactroot|data-reactid"""),
        ("angular_app", r"""ng-version=["']"""),
        ("next_data", r"""__NEXT_DATA__"""),
        ("nuxt_payload", r"""__NUXT__"""),
        ("module_script", r"""<script[^>]+type=["']module["']"""),
        ("noscript_notice", r"""<noscript[^>]*>[^<]*(?:javascript|enable|required)"""),
    )
    lowered = html.lower()
    return [name for name, pattern in checks if re.search(pattern, lowered, re.I)]


def read_linked_pages(page: dict, selected_urls=None, *, max_pages: int = 3,
                      same_origin_only: bool = True, timeout: int = DEFAULT_TIMEOUT,
                      max_bytes: int = MAX_BYTES):
    """Read a bounded set of links extracted from a previously read page.

    Only URLs actually present in the page's links may be selected. Every
    destination is revalidated by read_webpage, including DNS and redirects.
    Cross-origin navigation is blocked by default.
    """
    if not isinstance(page, dict) or not isinstance(page.get("url"), str):
        raise WebpageReadError("A previously read page is required.", "invalid_navigation_source")
    timeout = _validate_timeout(timeout)
    _validate_integer_limit(max_bytes, 1, MAX_BYTES, "max_bytes")
    _validate_integer_limit(max_pages, 1, 5, "max_pages")
    deadline = time.monotonic() + timeout
    source_url, source_scheme, source_host, source_port, _ = _validate_url(page["url"])
    source_origin = (source_scheme, source_host.lower(), source_port)
    links = page.get("links")
    if not isinstance(links, list):
        raise WebpageReadError("The source page has no valid link list.", "invalid_navigation_source")

    available = {}
    for link in links:
        if not isinstance(link, dict) or not isinstance(link.get("url"), str):
            continue
        try:
            normalized, scheme, host, port, _ = _validate_url(link["url"])
        except WebpageReadError:
            continue
        available.setdefault(normalized, {"text": str(link.get("text") or "")[:300], "url": normalized})
    if selected_urls is None:
        requested = list(available)
    else:
        if not isinstance(selected_urls, (list, tuple)):
            raise WebpageReadError("selected_urls must be a list.", "invalid_navigation_selection")
        requested = []
        for raw in selected_urls:
            normalized, *_ = _validate_url(raw)
            if normalized not in available:
                raise WebpageReadError("Navigation is limited to links extracted from the source page.", "unlisted_link")
            if normalized not in requested:
                requested.append(normalized)

    results, errors, visited = [], [], set()
    for destination in requested:
        if len(results) + len(errors) >= max_pages:
            break
        if destination in visited:
            continue
        visited.add(destination)
        _, scheme, host, port, _ = _validate_url(destination)
        if same_origin_only and (scheme, host.lower(), port) != source_origin:
            errors.append({"url": destination, "code": "cross_origin_blocked",
                           "error": "Cross-origin navigation is disabled for this request."})
            continue
        try:
            page_timeout = _remaining_timeout(timeout, deadline)
            result = read_webpage(destination, timeout=page_timeout, max_bytes=max_bytes)
            _remaining_timeout(timeout, deadline)
            results.append({"link": available[destination], "page": result})
        except WebpageReadError as error:
            errors.append({"url": destination, "code": error.code, "error": str(error)})
    return {
        "source_url": source_url,
        "pages": results,
        "errors": errors,
        "status": "completed" if not errors else ("partial" if results else "failed"),
    }


def read_pdf(url: str, *, timeout: int = DEFAULT_TIMEOUT, max_bytes: int = 5 * 1024 * 1024,
             max_pages: int = 40, max_chars: int = 200_000,
             max_redirects: int = MAX_REDIRECTS):
    """Download and extract text from one public PDF within strict resource limits.

    Requires the lightweight, pure-Python pypdf package. Password-protected
    PDFs are not opened, and image-only PDFs are reported without pretending
    OCR was performed.
    """
    timeout = _validate_timeout(timeout)
    _validate_integer_limit(max_bytes, 1, 5 * 1024 * 1024, "PDF max_bytes")
    _validate_integer_limit(max_pages, 1, 40, "PDF max_pages")
    _validate_integer_limit(max_chars, 1, 200_000, "PDF max_chars")
    _validate_integer_limit(max_redirects, 0, MAX_REDIRECTS, "max_redirects")

    deadline = time.monotonic() + timeout
    current_url, *_ = _validate_url(url)
    requested_url = current_url
    visited, redirects = set(), 0
    while True:
        if current_url in visited:
            raise WebpageReadError("The PDF URL returned a redirect loop.", "redirect_loop")
        visited.add(current_url)
        result = _request_once(current_url, timeout, max_bytes, deadline=deadline)
        if "redirect" not in result:
            break
        destination = result["redirect"]
        if not destination:
            raise WebpageReadError("The PDF URL returned an invalid redirect.", "invalid_redirect")
        if redirects >= max_redirects:
            raise WebpageReadError("The PDF URL exceeded the redirect limit.", "too_many_redirects")
        current_url, *_ = _validate_url(destination)
        redirects += 1

    content_type = result["headers"].get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/pdf" or not result["body"].startswith(b"%PDF-"):
        raise WebpageReadError("The URL did not return a valid PDF resource.", "invalid_pdf")
    try:
        from pypdf import PdfReader
    except ImportError as error:
        raise WebpageReadError("PDF extraction requires the pypdf package.", "pdf_dependency_missing") from error

    try:
        from io import BytesIO
        reader = PdfReader(BytesIO(result["body"]), strict=False)
        if reader.is_encrypted:
            raise WebpageReadError("Password-protected PDFs are not supported.", "encrypted_pdf")
        page_count = len(reader.pages)
        if page_count > max_pages:
            raise WebpageReadError("The PDF exceeded the configured page limit.", "pdf_too_many_pages")
        chunks, page_texts, truncated = [], [], False
        remaining = max_chars
        for page_number, pdf_page in enumerate(reader.pages, start=1):
            if remaining <= 0:
                truncated = True
                break
            extracted = (pdf_page.extract_text() or "").strip()
            if extracted:
                piece = extracted[:remaining]
                chunks.append(piece)
                page_texts.append({"page": page_number, "text": piece})
                remaining -= len(piece)
                if len(piece) < len(extracted):
                    truncated = True
                    break
        text = "\n\n".join(chunks).strip()
        if not text:
            raise WebpageReadError(
                "The PDF contains no extractable text. It may be image-only; OCR is not performed.",
                "pdf_no_extractable_text",
            )
        metadata = reader.metadata
        return {
            "url": result["url"],
            "requested_url": requested_url,
            "final_url": result["url"],
            "content_type": content_type,
            "bytes_read": len(result["body"]),
            "page_count": page_count,
            "text": text,
            "page_texts": page_texts,
            "truncated": truncated,
            "metadata": {
                "title": str(metadata.title) if metadata and metadata.title else None,
                "author": str(metadata.author) if metadata and metadata.author else None,
                "subject": str(metadata.subject) if metadata and metadata.subject else None,
                "creator": str(metadata.creator) if metadata and metadata.creator else None,
                "creation_date": str(metadata.creation_date) if metadata and metadata.creation_date else None,
            },
            "redirect_count": redirects,
        }
    except WebpageReadError:
        raise
    except Exception as error:
        raise WebpageReadError("The PDF could not be parsed safely.", "pdf_parse_error") from error


if __name__ == "__main__":
    import argparse
    import json

    cli = argparse.ArgumentParser(description="Read a public HTML webpage.")
    cli.add_argument("url")
    args = cli.parse_args()
    try:
        print(json.dumps(read_webpage(args.url), ensure_ascii=False, indent=2))
    except WebpageReadError as error:
        raise SystemExit(f"{error.code}: {error}")
