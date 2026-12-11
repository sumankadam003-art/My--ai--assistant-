import unittest
from unittest.mock import patch

import webpage_reader
from webpage_reader import EmptyPageError, WebpageReadError


def fake_page(body, content_type="text/html; charset=utf-8", url="https://example.com/article"):
    return {
        "url": url,
        "status": 200,
        "headers": {"content-type": content_type},
        "body": body.encode("utf-8") if isinstance(body, str) else body,
    }


class WebpageExtractionTests(unittest.TestCase):
    def test_extracts_title_metadata_headings_links_and_readable_text(self):
        html = """
        <!doctype html><html><head>
          <title>Example Article</title>
          <meta name="description" content="A useful description">
          <meta name="author" content="A. Writer">
          <meta property="og:site_name" content="Example News">
          <meta property="article:published_time" content="2026-12-01">
          <link rel="canonical" href="/canonical-story">
          <style>.hidden { display:none }</style>
          <script>stealSecrets()</script>
        </head><body>
          <main><h1>Main heading</h1><p>Hello <b>world</b>.</p>
          <h2>Second heading</h2><a href="/related">Related story</a></main>
        </body></html>
        """
        with patch.object(webpage_reader, "_request_once", return_value=fake_page(html)):
            page = webpage_reader.read_webpage("https://example.com/article")

        self.assertEqual(page["title"], "Example Article")
        self.assertEqual(page["description"], "A useful description")
        self.assertEqual(page["author"], "A. Writer")
        self.assertEqual(page["publisher"], "Example News")
        self.assertEqual(page["published_at"], "2026-12-01")
        self.assertEqual(page["canonical_url"], "https://example.com/canonical-story")
        self.assertEqual(page["headings"], [
            {"level": 1, "text": "Main heading"},
            {"level": 2, "text": "Second heading"},
        ])
        self.assertEqual(page["links"], [
            {"text": "Related story", "url": "https://example.com/related"}
        ])
        self.assertIn("Hello world.", page["text"])
        self.assertNotIn("stealSecrets", page["text"])
        self.assertNotIn("hidden", page["text"])

    def test_metadata_fallbacks_and_missing_optional_fields(self):
        html = '<html><head><meta property="og:title" content="Social title"><meta property="og:description" content="Social description"></head><body><p>Readable content</p></body></html>'
        with patch.object(webpage_reader, "_request_once", return_value=fake_page(html)):
            page = webpage_reader.read_webpage("https://example.com")
        self.assertEqual(page["title"], "Social title")
        self.assertEqual(page["description"], "Social description")
        self.assertIsNone(page["author"])
        self.assertEqual(page["canonical_url"], "https://example.com/article")

    def test_extracts_nested_heading_text_and_html_entities(self):
        html = "<html><body><h1>Fish &amp; <em>Chips</em></h1><p>A &lt; B</p></body></html>"
        with patch.object(webpage_reader, "_request_once", return_value=fake_page(html)):
            page = webpage_reader.read_webpage("https://example.com")
        self.assertEqual(page["headings"], [{"level": 1, "text": "Fish & Chips"}])
        self.assertIn("A < B", page["text"])

    def test_malformed_html_is_recovered(self):
        html = "<html><body><h1>Unclosed heading<p>Still readable &amp; useful"
        with patch.object(webpage_reader, "_request_once", return_value=fake_page(html)):
            page = webpage_reader.read_webpage("https://example.com")
        self.assertIn("Still readable & useful", page["text"])

    def test_empty_page_raises_clear_error(self):
        html = "<html><head><title>Empty</title></head><body><script>not readable</script></body></html>"
        with patch.object(webpage_reader, "_request_once", return_value=fake_page(html)):
            with self.assertRaises(EmptyPageError) as caught:
                webpage_reader.read_webpage("https://example.com")
        self.assertEqual(caught.exception.code, "empty_page")

    def test_unsupported_content_type_is_rejected(self):
        result = fake_page("plain text", content_type="text/plain")
        with patch.object(webpage_reader, "_request_once", return_value=result):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_webpage("https://example.com")
        self.assertEqual(caught.exception.code, "unsupported_content_type")

    def test_invalid_canonical_url_falls_back_to_fetched_url(self):
        html = '<html><head><link rel="canonical" href="javascript:alert(1)"></head><body>Safe text</body></html>'
        with patch.object(webpage_reader, "_request_once", return_value=fake_page(html)):
            page = webpage_reader.read_webpage("https://example.com")
        self.assertEqual(page["canonical_url"], "https://example.com/article")


class WebpageSafetyTests(unittest.TestCase):
    def test_rejects_non_http_schemes_and_embedded_credentials(self):
        for url, code in [
            ("file:///etc/passwd", "unsupported_scheme"),
            ("javascript:alert(1)", "unsupported_scheme"),
            ("https://user:pass@example.com/", "invalid_url"),
        ]:
            with self.subTest(url=url):
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader.read_webpage(url)
                self.assertEqual(caught.exception.code, code)

    def test_rejects_non_standard_ports(self):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader.read_webpage("http://example.com:8080/")
        self.assertEqual(caught.exception.code, "blocked_port")
 
    def test_rejects_url_control_characters(self):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader.read_webpage("https://example.com/\r\nHost:internal")
        self.assertEqual(caught.exception.code, "invalid_url")

    def test_rejects_oversized_response_using_content_length(self):
        class FakeResponse:
            status = 200
            def getheaders(self):
                return [("Content-Type", "text/html"), ("Content-Length", "11")]
            def read(self, amount=None):
                raise AssertionError("Body should not be read when Content-Length exceeds limit")

        class FakeConnection:
            def __init__(self, *args, **kwargs):
                pass
            def request(self, *args, **kwargs):
                pass
            def getresponse(self):
                return FakeResponse()
            def close(self):
                pass

        with patch.object(webpage_reader, "_resolve_public_addresses", return_value=["93.184.216.34"]):
            with patch.object(webpage_reader.http.client, "HTTPConnection", FakeConnection):
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader._request_once("http://example.com/", 1, 10)
        self.assertEqual(caught.exception.code, "page_too_large")

    def test_request_handles_connections_without_exposed_socket(self):
        class FakeResponse:
            status = 200
            def getheaders(self):
                return [("Content-Type", "text/html")]
            def read(self, amount=None):
                return b"<p>Readable</p>"

        class FakeConnection:
            def __init__(self, *args, **kwargs):
                pass
            def request(self, *args, **kwargs):
                pass
            def getresponse(self):
                return FakeResponse()
            def close(self):
                pass

        with patch.object(webpage_reader, "_resolve_public_addresses", return_value=["93.184.216.34"]):
            with patch.object(webpage_reader.http.client, "HTTPConnection", FakeConnection):
                result = webpage_reader._request_once("http://example.com/", 1, 1024)
        self.assertEqual(result["body"], b"<p>Readable</p>")



    def test_rejects_private_dns_answers(self):
        records = [
            (None, None, None, None, ("127.0.0.1", 80)),
            (None, None, None, None, ("93.184.216.34", 80)),
        ]
        with patch.object(webpage_reader.socket, "getaddrinfo", return_value=records):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader._resolve_public_addresses("example.com", 80)
        self.assertEqual(caught.exception.code, "blocked_address")

    def test_rejects_private_literal_ip(self):
        with self.assertRaises(WebpageReadError) as caught:
            webpage_reader._resolve_public_addresses("10.0.0.1", 80)
        self.assertEqual(caught.exception.code, "blocked_address")

    def test_redirects_are_revalidated_and_bounded(self):
        redirects = [
            {"redirect": "https://example.com/one"},
            {"redirect": "https://example.com/two"},
            {"redirect": "https://example.com/three"},
        ]
        with patch.object(webpage_reader, "_request_once", side_effect=redirects) as request:
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_webpage("https://example.com/start", max_redirects=2)
        self.assertEqual(caught.exception.code, "too_many_redirects")
        self.assertEqual(request.call_count, 3)

    def test_redirect_loop_is_detected(self):
        with patch.object(
            webpage_reader, "_request_once",
            side_effect=[{"redirect": "https://example.com/next"}, {"redirect": "https://example.com/start"}],
        ):
            with self.assertRaises(WebpageReadError) as caught:
                webpage_reader.read_webpage("https://example.com/start")
        self.assertEqual(caught.exception.code, "redirect_loop")

    def test_invalid_resource_limits_are_rejected(self):
        for kwargs in ({"timeout": 0}, {"timeout": 61}, {"max_bytes": 0}, {"max_bytes": 1024 * 1024 + 1}, {"max_redirects": 6}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(WebpageReadError) as caught:
                    webpage_reader.read_webpage("https://example.com", **kwargs)
                self.assertEqual(caught.exception.code, "invalid_limit")

    def test_link_extraction_drops_non_web_schemes_and_credentials(self):
        html = '<html><body><p>Content</p><a href="mailto:a@example.com">Email</a><a href="javascript:bad()">Bad</a><a href="https://user:pass@example.com/">Creds</a><a href="https://example.org/good">Good</a></body></html>'
        with patch.object(webpage_reader, "_request_once", return_value=fake_page(html)):
            page = webpage_reader.read_webpage("https://example.com")
        self.assertEqual(page["links"], [{"text": "Good", "url": "https://example.org/good"}])


class RetrievalProvenanceTests(unittest.TestCase):
    def test_original_requested_url_is_retained_after_redirect(self):
        html = "<html><body><p>The final page has readable text.</p></body></html>"
        final = fake_page(html, url="https://example.com/final")
        with patch.object(
            webpage_reader, "_request_once",
            side_effect=[{"redirect": "https://example.com/final"}, final],
        ):
            page = webpage_reader.read_webpage("https://example.com/original")
        self.assertEqual(page["requested_url"], "https://example.com/original")
        self.assertEqual(page["final_url"], "https://example.com/final")
        self.assertEqual(page["url"], "https://example.com/final")
        self.assertEqual(page["redirect_count"], 1)


if __name__ == "__main__":
    unittest.main()
