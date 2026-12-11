import json
import unittest
from unittest.mock import patch

import source_discovery as discovery
from webpage_reader import WebpageReadError


def candidate(url, title=None, snippet=None, method="fixture"):
    return discovery.SourceCandidate(
        url=url,
        canonical_url=url,
        title=title,
        snippet=snippet,
        source_type="webpage",
        discovery_method=method,
        discovered_at="2026-12-10T00:00:00+00:00",
    )


class CanonicalizationTests(unittest.TestCase):
    def test_canonicalization_removes_fragment_tracking_and_default_port(self):
        value = discovery.canonicalize_url(
            "HTTPS://Example.COM:443/a//b/?utm_source=news&z=2&fbclid=abc#section"
        )
        self.assertEqual(value, "https://example.com/a/b?z=2")

    def test_canonicalization_preserves_query_parameter_order(self):
        value = discovery.canonicalize_url("https://example.org/path?b=2&a=1")
        self.assertEqual(value, "https://example.org/path?b=2&a=1")

    def test_canonicalization_rejects_unsafe_schemes_and_credentials(self):
        for url in ("file:///etc/passwd", "javascript:alert(1)", "https://user:pass@example.com/"):
            with self.subTest(url=url):
                with self.assertRaises(discovery.DiscoveryError):
                    discovery.canonicalize_url(url)

    def test_normalization_deduplicates_and_ranks_by_title_overlap(self):
        values = [
            candidate("https://example.com/a?utm_source=x", "General news"),
            candidate("https://example.com/a", "Artificial intelligence research"),
            candidate("https://example.org/b", "Artificial intelligence systems"),
        ]
        ranked = discovery.normalize_candidates(values, "artificial intelligence", 10)
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0].canonical_url, "https://example.com/a")
        self.assertGreater(ranked[0].relevance_score, 0)
        self.assertLessEqual(ranked[0].relevance_score, 1)

    def test_query_tokenization_supports_unicode_text(self):
        self.assertIn("भारत", discovery._tokens("भारत AI"))
        self.assertIn("ai", discovery._tokens("भारत AI"))

    def test_normalization_discards_unsafe_candidate_urls(self):
        ranked = discovery.normalize_candidates(
            [candidate("javascript:alert(1)", "bad"), candidate("https://good.example/path", "good")]
        )
        self.assertEqual([item.title for item in ranked], ["good"])


class PublicSearchAdapterTests(unittest.TestCase):
    @patch("source_discovery._robots_allows", return_value=True)
    @patch("webpage_reader.read_webpage")
    def test_public_html_search_unwraps_results_and_uses_link_titles(self, read_page, _robots):
        read_page.return_value = {
            "links": [
                {
                    "url": "https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fresearch",
                    "text": "Research result",
                },
                {"url": "https://duckduckgo.com/about", "text": "About DuckDuckGo"},
                {"url": "javascript:alert(1)", "text": "Unsafe"},
            ]
        }
        results = discovery.SourceDiscoveryEngine().search_public_web("research", 5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].url, "https://example.org/research")
        self.assertEqual(results[0].title, "Research result")
        self.assertEqual(results[0].discovery_method, "public_html_search")
        read_page.assert_called_once()

    @patch("source_discovery._robots_allows", side_effect=discovery.DiscoveryError("blocked", "blocked_by_robots"))
    def test_public_html_search_respects_robots(self, _robots):
        with self.assertRaises(discovery.DiscoveryError) as caught:
            discovery.SourceDiscoveryEngine().search_public_web("test")
        self.assertEqual(caught.exception.code, "blocked_by_robots")

    @patch("source_discovery._robots_allows", return_value=True)
    @patch("webpage_reader.read_webpage")
    def test_repository_search_keeps_only_github_owner_repository_paths(self, read_page, _robots):
        read_page.return_value = {
            "links": [
                {"url": "https://github.com/openai/example", "text": "Example repository"},
                {"url": "https://github.com/topics/python", "text": "Python topic"},
                {"url": "https://github.com/login", "text": "Sign in"},
                {"url": "https://example.com/openai/example", "text": "Not GitHub"},
            ]
        }
        results = discovery.SourceDiscoveryEngine().search_open_repositories("example", 5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].source_type, "open_repository")
        self.assertEqual(results[0].canonical_url, "https://github.com/openai/example")

    @patch("source_discovery._robots_allows", return_value=True)
    @patch("webpage_reader.read_webpage", side_effect=WebpageReadError("blocked", "http_error"))
    def test_search_page_failures_are_reported_without_fabricating_results(self, _read_page, _robots):
        with self.assertRaises(discovery.DiscoveryError) as caught:
            discovery.SourceDiscoveryEngine().search_public_web("query")
        self.assertEqual(caught.exception.code, "search_page_unavailable")


class FeedAndSitemapParsingTests(unittest.TestCase):
    def test_rss_feed_extracts_title_link_description_and_date(self):
        xml = b"""<?xml version="1.0"?>
        <rss version="2.0"><channel><title>Example feed</title>
          <item><title>Research item</title><link>https://example.org/item</link>
            <description><![CDATA[<p>Useful evidence</p>]]></description>
            <pubDate>Wed, 10 Dec 2026 10:00:00 GMT</pubDate>
          </item></channel></rss>"""
        results = discovery._parse_feed(xml, "https://example.org/feed.xml", "now", 5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Research item")
        self.assertEqual(results[0].snippet, "Useful evidence")
        self.assertTrue(results[0].published_at.startswith("2026-12-10"))
        self.assertEqual(results[0].source_type, "rss")

    def test_atom_feed_handles_namespaces_and_relative_links(self):
        xml = b"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><title>Atom item</title><link href="/entry/1" rel="alternate"/>
          <summary>Summary text</summary><updated>2026-12-10T09:00:00Z</updated></entry>
        </feed>"""
        results = discovery._parse_feed(xml, "https://example.org/feeds/news.xml", "now", 5)
        self.assertEqual(results[0].url, "https://example.org/entry/1")
        self.assertEqual(results[0].title, "Atom item")
        self.assertEqual(results[0].source_type, "atom")

    def test_feed_rejects_dtd_and_entity_declarations(self):
        xml = b'<!DOCTYPE rss [<!ENTITY x "boom">]><rss><channel/></rss>'
        with self.assertRaises(discovery.DiscoveryError) as caught:
            discovery._parse_feed(xml, "https://example.org/feed", "now", 5)
        self.assertEqual(caught.exception.code, "unsafe_xml")

    def test_sitemap_extracts_urls_and_last_modified_dates(self):
        xml = b"""<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <url><loc>https://example.org/a</loc><lastmod>2026-12-09</lastmod></url>
          <url><loc>https://example.org/b</loc></url>
        </urlset>"""
        entries, nested = discovery._parse_sitemap(xml, "https://example.org/sitemap.xml", "now", 10)
        self.assertEqual(entries[0], ("https://example.org/a", "2026-12-09"))
        self.assertEqual(len(entries), 2)
        self.assertEqual(nested, [])

    def test_sitemap_index_extracts_nested_sitemaps(self):
        xml = b"""<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
          <sitemap><loc>https://example.org/sitemap-1.xml</loc></sitemap>
        </sitemapindex>"""
        entries, nested = discovery._parse_sitemap(xml, "https://example.org/sitemap.xml", "now", 10)
        self.assertEqual(entries, [])
        self.assertEqual(nested, ["https://example.org/sitemap-1.xml"])

    def test_sitemap_rejects_entity_declarations(self):
        xml = b'<!DOCTYPE urlset [<!ENTITY x "boom">]><urlset/>'
        with self.assertRaises(discovery.DiscoveryError) as caught:
            discovery._parse_sitemap(xml, "https://example.org/sitemap.xml", "now", 10)
        self.assertEqual(caught.exception.code, "unsafe_xml")


class PublicScholarlyAdapterTests(unittest.TestCase):
    def test_crossref_parser_extracts_bounded_scholarly_metadata(self):
        body = json.dumps({
            "message": {
                "items": [{
                    "DOI": "10.1234/example.2026",
                    "URL": "https://doi.org/10.1234/example.2026",
                    "title": ["Renewable energy transitions in India"],
                    "abstract": "<jats:p>This study examines renewable energy employment in India.</jats:p>",
                    "published": {"date-parts": [[2026, 5, 9]]},
                }]
            }
        }).encode("utf-8")
        results = discovery._parse_crossref_json(body, "now", 5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Renewable energy transitions in India")
        self.assertIn("employment in India", results[0].snippet)
        self.assertEqual(results[0].published_at, "2026-05-09")
        self.assertEqual(results[0].source_type, "scholarly_metadata")
        self.assertEqual(results[0].discovery_method, "crossref_public_api")

    def test_crossref_parser_rejects_invalid_response(self):
        with self.assertRaises(discovery.DiscoveryError) as caught:
            discovery._parse_crossref_json(b'{"unexpected": true}', "now", 5)
        self.assertEqual(caught.exception.code, "invalid_crossref_response")

    @patch("source_discovery._wait_for_domain")
    @patch("source_discovery._robots_allows", return_value=True)
    @patch("source_discovery._fetch_public_resource")
    def test_crossref_search_uses_public_json_endpoint(self, fetch_resource, _robots, _spacing):
        fetch_resource.return_value = {
            "url": "https://api.crossref.org/works",
            "status": 200,
            "headers": {"content-type": "application/json"},
            "body": json.dumps({"message": {"items": [{
                "DOI": "10.1234/solar",
                "URL": "https://doi.org/10.1234/solar",
                "title": ["Solar energy policy"],
                "abstract": "<p>Solar energy policy supports employment growth.</p>",
            }]}}).encode("utf-8"),
        }
        results = discovery.SourceDiscoveryEngine().search_crossref("solar energy policy", 5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].discovery_method, "crossref_public_api")
        self.assertEqual(fetch_resource.call_args.kwargs["accepted_types"], {"application/json"})

    @patch("source_discovery._wait_for_domain")
    @patch("source_discovery._robots_allows", return_value=True)
    @patch("source_discovery._fetch_public_resource")
    def test_arxiv_search_parses_atom_abstracts(self, fetch_resource, _robots, _spacing):
        feed = b"""<?xml version="1.0"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>https://arxiv.org/abs/2601.12345</id>
            <title>Renewable energy forecasting</title>
            <summary>We study renewable energy forecasting methods.</summary>
            <published>2026-01-02T00:00:00Z</published>
            <link href="https://arxiv.org/abs/2601.12345"/>
          </entry>
        </feed>"""
        fetch_resource.return_value = {
            "url": "https://export.arxiv.org/api/query",
            "status": 200,
            "headers": {"content-type": "application/atom+xml"},
            "body": feed,
        }
        results = discovery.SourceDiscoveryEngine().search_arxiv("renewable energy forecasting", 5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].source_type, "arxiv_preprint")
        self.assertEqual(results[0].discovery_method, "arxiv_public_api")
        self.assertIn("forecasting methods", results[0].snippet)
        self.assertGreaterEqual(_spacing.call_args.args[1], 3.0)


class SafeFetchAndOrchestrationTests(unittest.TestCase):
    def test_private_dns_answers_are_blocked(self):
        fake_record = (None, None, None, None, ("127.0.0.1", 0))
        with patch("source_discovery.socket.getaddrinfo", return_value=[fake_record]):
            with self.assertRaises(discovery.DiscoveryError) as caught:
                discovery._resolve_public_addresses("internal.example", 443)
        self.assertEqual(caught.exception.code, "blocked_address")

    def test_public_url_validation_rejects_nonstandard_ports(self):
        with self.assertRaises(discovery.DiscoveryError) as caught:
            discovery._validate_public_url("https://example.org:8443/feed")
        self.assertEqual(caught.exception.code, "blocked_port")

    @patch.object(discovery.SourceDiscoveryEngine, "search_crossref", side_effect=discovery.DiscoveryError("temporarily unavailable", "crossref_unavailable"))
    @patch.object(discovery.SourceDiscoveryEngine, "search_arxiv", return_value=[])
    @patch.object(discovery.SourceDiscoveryEngine, "search_open_repositories", return_value=[candidate("https://github.com/org/repo", "repo")])
    def test_discover_preserves_partial_results_and_method_errors(self, _repos, _arxiv, _crossref):
        report = discovery.SourceDiscoveryEngine().discover("repo", limit=5)
        self.assertEqual(report.status, "partial")
        self.assertEqual(len(report.candidates), 1)
        self.assertEqual(report.errors[0]["code"], "crossref_unavailable")
        self.assertIn("crossref_public_api", report.methods_attempted)
        self.assertIn("arxiv_public_api", report.methods_attempted)

    @patch.object(discovery.SourceDiscoveryEngine, "search_crossref", side_effect=discovery.DiscoveryError("blocked", "crossref_unavailable"))
    @patch.object(discovery.SourceDiscoveryEngine, "search_arxiv", side_effect=discovery.DiscoveryError("blocked", "arxiv_unavailable"))
    @patch.object(discovery.SourceDiscoveryEngine, "search_open_repositories", side_effect=discovery.DiscoveryError("blocked", "repository_search_unavailable"))
    def test_discover_reports_total_failure_honestly(self, _repos, _arxiv, _crossref):
        report = discovery.SourceDiscoveryEngine().discover("nothing", limit=5)
        self.assertEqual(report.status, "failed")
        self.assertEqual(report.candidates, [])
        self.assertEqual(len(report.errors), 3)

    def test_default_adapters_prefer_keyless_scholarly_sources(self):
        engine = discovery.SourceDiscoveryEngine()
        names = [adapter.name for adapter in engine.search_adapters]
        self.assertEqual(names, ["crossref_public_api", "arxiv_public_api", "github_public_html"])
        self.assertNotIn("public_html_search", names)

    def test_search_adapter_interface_is_injectable(self):
        class FixtureAdapter:
            name = "fixture_public_search"

            def search(self, query, limit):
                return [candidate("https://example.org/result", "Fixture result", method="fixture")]

        engine = discovery.SourceDiscoveryEngine(search_adapters=[FixtureAdapter()])
        report = engine.discover("fixture", include_open_repositories=False, limit=5)
        self.assertEqual(report.methods_attempted, ["fixture_public_search"])
        self.assertEqual(report.candidates[0].title, "Fixture result")

    def test_invalid_search_adapter_is_rejected(self):
        with self.assertRaises(TypeError):
            discovery.SourceDiscoveryEngine(search_adapters=[object()])

    def test_config_rejects_unbounded_limits(self):
        with self.assertRaises(ValueError):
            discovery.DiscoveryConfig(max_results=1000)

    def test_search_query_and_result_limits_are_bounded(self):
        engine = discovery.SourceDiscoveryEngine()
        with self.assertRaises(discovery.DiscoveryError) as caught:
            engine.search_public_web("x" * 513)
        self.assertEqual(caught.exception.code, "query_too_long")
        with self.assertRaises(ValueError):
            engine.search_public_web("valid", 1000)



    @patch("source_discovery._robots_allows", return_value=True)
    @patch("source_discovery._fetch_public_resource")
    def test_discover_feed_fetches_and_normalizes_public_feed(self, fetch_resource, _robots):
        xml = b"<rss><channel><item><title>Climate research</title><link>https://example.org/climate</link></item></channel></rss>"
        fetch_resource.return_value = {
            "url": "https://example.org/feed.xml",
            "status": 200,
            "headers": {"content-type": "application/rss+xml"},
            "body": xml,
        }
        results = discovery.SourceDiscoveryEngine().discover_feed("https://example.org/feed.xml", 5)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Climate research")
        self.assertEqual(results[0].discovery_method, "feed")
        fetch_resource.assert_called_once()

    @patch("source_discovery._robots_allows", return_value=True)
    @patch("source_discovery._fetch_public_resource")
    def test_discover_sitemap_fetches_pages_and_keeps_lastmod_separate(self, fetch_resource, _robots):
        xml = b'<urlset><url><loc>https://example.org/page</loc><lastmod>2026-12-09</lastmod></url></urlset>'
        fetch_resource.return_value = {
            "url": "https://example.org/sitemap.xml",
            "status": 200,
            "headers": {"content-type": "application/xml"},
            "body": xml,
        }
        results = discovery.SourceDiscoveryEngine().discover_sitemap("https://example.org/sitemap.xml", 5)
        self.assertEqual(len(results), 1)
        self.assertIsNone(results[0].published_at)
        self.assertEqual(results[0].last_modified_at, "2026-12-09")
        self.assertEqual(results[0].discovery_method, "sitemap")

    @patch("source_discovery._robots_allows", return_value=True)
    @patch("source_discovery._fetch_public_resource")
    def test_sitemap_index_is_followed_within_depth_limit(self, fetch_resource, _robots):
        index = b'<sitemapindex><sitemap><loc>https://example.org/child.xml</loc></sitemap></sitemapindex>'
        child = b'<urlset><url><loc>https://example.org/page</loc></url></urlset>'
        fetch_resource.side_effect = [
            {"url": "https://example.org/index.xml", "status": 200, "headers": {}, "body": index},
            {"url": "https://example.org/child.xml", "status": 200, "headers": {}, "body": child},
        ]
        results = discovery.SourceDiscoveryEngine().discover_sitemap("https://example.org/index.xml", 5)
        self.assertEqual([item.url for item in results], ["https://example.org/page"])
        self.assertEqual(fetch_resource.call_count, 2)


class DiscoveryHardeningTests(unittest.TestCase):
    def test_config_rejects_boolean_and_non_finite_numeric_limits(self):
        for kwargs in (
            {"timeout": True},
            {"timeout": float("nan")},
            {"min_domain_interval": float("inf")},
            {"max_resource_bytes": True},
            {"max_redirects": False},
            {"max_results": True},
            {"max_sitemap_depth": True},
            {"max_sitemap_files": True},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    discovery.DiscoveryConfig(**kwargs)

    def test_discover_bounds_feed_and_sitemap_input_lists(self):
        engine = discovery.SourceDiscoveryEngine()
        with self.assertRaises(discovery.DiscoveryError) as feeds:
            engine.discover("query", feed_urls=["https://example.org/feed"] * 9)
        self.assertEqual(feeds.exception.code, "source_limit_exceeded")
        with self.assertRaises(discovery.DiscoveryError) as sitemaps:
            engine.discover("query", sitemap_urls=["https://example.org/map"] * 9)
        self.assertEqual(sitemaps.exception.code, "source_limit_exceeded")
        with self.assertRaises(discovery.DiscoveryError):
            engine.discover("query", feed_urls="https://example.org/feed")

    def test_adapter_runtime_error_does_not_abort_other_discovery_methods(self):
        class BrokenAdapter:
            name = "broken_adapter"

            def search(self, query, limit):
                raise RuntimeError("private implementation detail")

        class WorkingAdapter:
            name = "working_adapter"

            def search(self, query, limit):
                return [candidate("https://example.org/valid", "Valid result")]

        report = discovery.SourceDiscoveryEngine(
            search_adapters=[BrokenAdapter(), WorkingAdapter()]
        ).discover("valid", limit=5)
        self.assertEqual(report.status, "partial")
        self.assertEqual([item.title for item in report.candidates], ["Valid result"])
        self.assertEqual(report.errors[0]["code"], "adapter_error")
        self.assertNotIn("private implementation detail", report.errors[0]["message"])

    @patch("source_discovery._robots_allows", return_value=True)
    @patch("source_discovery._fetch_public_resource")
    def test_sitemap_index_traversal_has_a_hard_file_limit(self, fetch_resource, _robots):
        index = b'<sitemapindex><sitemap><loc>https://example.org/child.xml</loc></sitemap></sitemapindex>'
        fetch_resource.return_value = {
            "url": "https://example.org/index.xml",
            "status": 200,
            "headers": {"content-type": "application/xml"},
            "body": index,
        }
        engine = discovery.SourceDiscoveryEngine(
            config=discovery.DiscoveryConfig(max_sitemap_files=1)
        )
        with self.assertRaises(discovery.DiscoveryError) as caught:
            engine.discover_sitemap("https://example.org/index.xml", 5)
        self.assertEqual(caught.exception.code, "sitemap_limit_reached")
        self.assertEqual(fetch_resource.call_count, 1)

    def test_domain_spacing_respects_remaining_request_budget(self):
        with patch("source_discovery._LAST_REQUEST_AT", {"example.org": 100.0}), patch(
            "source_discovery.time.monotonic", return_value=100.1
        ), patch("source_discovery.time.sleep") as sleep:
            with self.assertRaises(discovery.DiscoveryError) as caught:
                discovery._wait_for_domain("example.org", 1.0, deadline=100.5)
        self.assertEqual(caught.exception.code, "timeout")
        sleep.assert_not_called()


class DiscoveryInputValidationTests(unittest.TestCase):
    def test_config_requires_boolean_robots_policy(self):
        with self.assertRaises(ValueError):
            discovery.DiscoveryConfig(respect_robots_txt="false")

    def test_source_urls_have_a_length_limit(self):
        with self.assertRaises(discovery.DiscoveryError) as caught:
            discovery.canonicalize_url("https://example.org/" + "a" * 8200)
        self.assertEqual(caught.exception.code, "url_too_long")

    def test_feed_parser_continues_after_unsafe_entry_links(self):
        xml = b"""<rss><channel>
          <item><title>Unsafe</title><link>javascript:alert(1)</link></item>
          <item><title>Valid</title><link>https://example.org/valid</link></item>
        </channel></rss>"""
        results = discovery._parse_feed(xml, "https://example.org/feed", "now", 1)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].title, "Valid")

    def test_sitemap_parser_skips_unsafe_locations_before_applying_limit(self):
        xml = b"""<urlset>
          <url><loc>javascript:alert(1)</loc></url>
          <url><loc>https://example.org/valid</loc></url>
        </urlset>"""
        entries, nested = discovery._parse_sitemap(xml, "https://example.org/map", "now", 1)
        self.assertEqual(entries, [("https://example.org/valid", None)])
        self.assertEqual(nested, [])

    def test_invalid_adapter_result_isolated_from_later_adapter(self):
        class InvalidAdapter:
            name = "invalid_adapter"

            def search(self, query, limit):
                return [object()]

        class ValidAdapter:
            name = "valid_adapter"

            def search(self, query, limit):
                return [candidate("https://example.org/valid", "Valid")]

        report = discovery.SourceDiscoveryEngine(
            search_adapters=[InvalidAdapter(), ValidAdapter()]
        ).discover("valid", limit=5)
        self.assertEqual(report.status, "partial")
        self.assertEqual(report.errors[0]["code"], "invalid_adapter_result")
        self.assertEqual([item.title for item in report.candidates], ["Valid"])


class DiscoveryStateBoundTests(unittest.TestCase):
    def test_stale_domain_spacing_entries_are_pruned(self):
        state = {"old.example": 0.0}
        with patch("source_discovery._LAST_REQUEST_AT", state), patch(
            "source_discovery.time.monotonic", return_value=100.0
        ):
            discovery._wait_for_domain("new.example", 1.0, deadline=200.0)
        self.assertNotIn("old.example", state)
        self.assertIn("new.example", state)

    @patch("source_discovery._robots_allows", return_value=True)
    @patch("source_discovery._fetch_public_resource")
    def test_duplicate_nested_sitemaps_are_fetched_only_once(self, fetch_resource, _robots):
        index = b"""<sitemapindex>
          <sitemap><loc>https://example.org/child.xml</loc></sitemap>
          <sitemap><loc>https://example.org/child.xml#duplicate</loc></sitemap>
        </sitemapindex>"""
        child = b'<urlset><url><loc>https://example.org/page</loc></url></urlset>'
        fetch_resource.side_effect = [
            {"url": "https://example.org/index.xml", "status": 200, "headers": {}, "body": index},
            {"url": "https://example.org/child.xml", "status": 200, "headers": {}, "body": child},
        ]
        results = discovery.SourceDiscoveryEngine().discover_sitemap(
            "https://example.org/index.xml", 5
        )
        self.assertEqual([item.url for item in results], ["https://example.org/page"])
        self.assertEqual(fetch_resource.call_count, 2)

if __name__ == "__main__":
    unittest.main()
