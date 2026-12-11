"""Mocked tests for research intent, modes, and evidence integration."""
import unittest
from types import SimpleNamespace

from research_controller import ResearchController, classify_research_intent
from research_planner import ResearchPlanner


class FakeDiscovery:
    def __init__(self, candidates=None, errors=None, status="completed"):
        self.candidates = candidates or []
        self.errors = errors or []
        self.status = status
        self.calls = []

    def discover(self, query, **kwargs):
        self.calls.append((query, kwargs))
        return SimpleNamespace(candidates=self.candidates, errors=self.errors, status=self.status)


class ResearchIntentTests(unittest.TestCase):
    def test_ordinary_chat_is_not_research(self):
        self.assertIsNone(classify_research_intent("Tell me a joke"))
        self.assertIsNone(classify_research_intent("How are you today?"))

    def test_quick_research(self):
        result = classify_research_intent("Research: India's population")
        self.assertEqual(result["mode"], "quick")
        self.assertEqual(result["question"], "India's population")

    def test_deep_research(self):
        self.assertEqual(classify_research_intent("Do deep research on solar energy")["mode"], "deep")

    def test_repeated_deep_research_prefixes_are_removed(self):
        result = classify_research_intent(
            "Do deep research on Do deep research on solar energy"
        )
        self.assertEqual(result["question"], "solar energy")

    def test_official_sources(self):
        self.assertEqual(classify_research_intent("Find official government sources about PMAY")["mode"], "official_sources")

    def test_current_information(self):
        result = classify_research_intent("Find the latest RBI repo rate")
        self.assertEqual(result["mode"], "current")
        self.assertTrue(result["refresh_required"])

    def test_user_url(self):
        result = classify_research_intent("Research https://example.org/report")
        self.assertEqual(result["mode"], "user_url")
        self.assertEqual(result["urls"], ["https://example.org/report"])


class ResearchControllerTests(unittest.TestCase):
    def _candidate(self, url="https://example.org/page"):
        return SimpleNamespace(
            url=url, canonical_url=url, title="Example report",
            snippet="Example source", source_type="webpage",
            discovery_method="fixture", discovered_at="2026-12-11T00:00:00+00:00",
        )

    def _reader(self, url, **kwargs):
        return {
            "url": url, "requested_url": url, "final_url": url,
            "canonical_url": url, "status_code": 200,
            "content_type": "text/html", "title": "Example report",
            "publisher": "Example", "published_at": "2026-12-01",
            "updated_at": None, "description": "Fixture page",
            "author": None, "bytes_read": 512, "redirect_count": 0,
            "rendering_status": "static_html",
            "text": "The example policy started in 2024. The program supports rural households.",
            "headings": [],
        }

    def test_research_returns_structured_validated_sources(self):
        discovery = FakeDiscovery([self._candidate()])
        result = ResearchController(discovery_engine=discovery, page_reader=self._reader).run(
            "Research: example policy", owner_id="owner-fixture"
        )
        self.assertEqual(result["research"]["mode"], "quick")
        self.assertEqual(result["research"]["status"], "completed")
        self.assertEqual(len(result["research"]["sources"]), 1)
        self.assertTrue(result["research"]["findings"])
        self.assertFalse(discovery.calls[0][1]["include_open_repositories"])

    def test_official_mode_does_not_relabel_general_websites(self):
        discovery = FakeDiscovery([self._candidate("https://example.com/policy")])
        def unexpected_reader(*args, **kwargs):
            self.fail("General domain must be filtered before page retrieval")
        result = ResearchController(discovery_engine=discovery, page_reader=unexpected_reader).run(
            "Find official government sources about a policy"
        )
        self.assertEqual(result["research"]["mode"], "official_sources")
        self.assertEqual(result["research"]["status"], "failed")
        self.assertTrue(any("No matching official-domain" in item for item in result["research"]["limitations"]))

    def test_deep_research_executes_each_planned_query_and_deduplicates_sources(self):
        discovery = FakeDiscovery([self._candidate()])
        result = ResearchController(
            discovery_engine=discovery, page_reader=self._reader, planner=ResearchPlanner(),
        ).run("Do deep research on an example policy")

        self.assertEqual(len(discovery.calls), 3)
        self.assertEqual(len(result["research"]["plan"]["subquestions"]), 3)
        self.assertEqual(len(result["research"]["plan"]["search_queries"]), 3)
        self.assertEqual(len(result["research"]["sources"]), 1)
        self.assertIn("deterministic topic-facet plan", " ".join(result["research"]["limitations"]))

    def test_failed_page_is_not_cited(self):
        discovery = FakeDiscovery([self._candidate("https://example.org/fail")])
        def fail_reader(*args, **kwargs):
            raise RuntimeError("fixture failure")
        result = ResearchController(discovery_engine=discovery, page_reader=fail_reader).run(
            "Research: unavailable source"
        )
        self.assertEqual(result["research"]["status"], "failed")
        self.assertFalse(result["research"]["findings"])

    def test_scholarly_abstract_remains_limited_partial_evidence(self):
        candidate = SimpleNamespace(
            url="https://doi.org/10.1234/renewables",
            canonical_url="https://doi.org/10.1234/renewables",
            title="Renewable energy employment in India",
            snippet=(
                "This study examines renewable energy employment in India. "
                "The analysis discusses job creation in solar and wind sectors."
            ),
            source_type="scholarly_metadata",
            discovery_method="crossref_public_api",
            discovered_at="2026-12-11T00:00:00+00:00",
            published_at="2026-05-01",
        )
        discovery = FakeDiscovery([candidate])

        def fail_reader(*args, **kwargs):
            raise RuntimeError("publisher page unavailable")

        result = ResearchController(
            discovery_engine=discovery,
            page_reader=fail_reader,
            planner=ResearchPlanner(),
        ).run("Research: renewable energy employment in India")

        self.assertEqual(result["research"]["status"], "partial")
        self.assertEqual(len(result["research"]["sources"]), 1)
        source = result["research"]["sources"][0]
        self.assertEqual(source["retrieval_status"], "partial")
        self.assertEqual(source["source_kind"], "metadata")
        self.assertEqual(source["rendering_status"], "metadata_abstract")
        self.assertTrue(any("full paper was not retrieved" in item for item in result["research"]["limitations"]))


if __name__ == "__main__":
    unittest.main()
