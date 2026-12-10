"""Safe, bounded HTML webpage reader for Neha's research engine.

The reader performs direct HTTP(S) requests without environment proxies, cookies,
browser execution, or application credentials. Each connection is pinned to a
validated public DNS address to reduce DNS-rebinding/SSRF exposure.
"""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import ssl
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit


MAX_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 15
MAX_REDIRECTS = 5
_ALLOWED_SCHEMES = {"http", "https"}
_ALLOWED_PORTS = {80, 443}
_SKIP_TEXT_TAGS = {"script", "style", "noscript", "svg", "canvas", "template"}
_BLOCKED_IP_TEXT = "The destination resolves to a non-public IP address."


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


def _request_once(url: str, timeout: int, max_bytes: int):
    normalized, scheme, host, port, target = _validate_url(url)
    addresses = _resolve_public_addresses(host, port)
    last_error = None
    for address in addresses:
        connection = None
        try:
            if scheme == "https":
                connection = _PinnedHTTPSConnection(host, address, timeout, ssl.create_default_context())
            else:
                connection = http.client.HTTPConnection(address, port=port, timeout=timeout)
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
                    "Accept": "text/html,application/xhtml+xml;q=0.9",
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            response = connection.getresponse()
            status = response.status
            headers = {key.lower(): value for key, value in response.getheaders()}
            if status in {301, 302, 303, 307, 308}:
                location = headers.get("location")
                response.read(min(max_bytes, 8192))
                return {"redirect": urljoin(normalized, location) if location else None}
            if status < 200 or status >= 300:
                raise WebpageReadError(f"The webpage returned HTTP {status}.", "http_error")
            content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                raise WebpageReadError("The URL did not return an HTML page.", "unsupported_content_type")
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
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise WebpageReadError("The webpage exceeded the configured size limit.", "page_too_large")
            return {"url": normalized, "status": status, "headers": headers, "body": body}
        except WebpageReadError:
            raise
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
    if not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 60:
        raise WebpageReadError("Timeout must be between 0 and 60 seconds.", "invalid_limit")
    if not isinstance(max_bytes, int) or max_bytes < 1 or max_bytes > MAX_BYTES:
        raise WebpageReadError("max_bytes must be between 1 byte and 1 MiB.", "invalid_limit")
    if not isinstance(max_redirects, int) or max_redirects < 0 or max_redirects > MAX_REDIRECTS:
        raise WebpageReadError("max_redirects must be between 0 and 5.", "invalid_limit")

    current_url, *_ = _validate_url(url)
    visited = set()
    redirects = 0
    while True:
        if current_url in visited:
            raise WebpageReadError("The webpage returned a redirect loop.", "redirect_loop")
        visited.add(current_url)
        result = _request_once(current_url, timeout, max_bytes)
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
    if not text:
        raise EmptyPageError()

    metadata = parser.metadata
    title = _PageParser._clean("".join(parser.title_parts)) or metadata.get("og:title") or metadata.get("twitter:title")
    description = metadata.get("description") or metadata.get("og:description") or metadata.get("twitter:description")
    canonical = metadata.get("canonical") or result["url"]
    if not _safe_link_url(canonical):
        canonical = result["url"]

    return {
        "url": result["url"],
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
    }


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
