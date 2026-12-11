import json
import unittest
import uuid
from unittest.mock import patch

import httpx

from research_store import ResearchStore, ResearchStoreError
from research_reporting import build_research_report, ResearchReportingError


OWNER = str(uuid.uuid4())
OTHER = str(uuid.uuid4())
RECORD = str(uuid.uuid4())


class FakeResponse:
    def __init__(self, status_code=200, data=None):
        self.status_code = status_code
        self._data = [] if data is None else data

    def json(self):
        return self._data


def sample_payload():
    return {
        "sources": [{
            "source_id": "src-1", "url": "https://example.org/a",
            "canonical_url": "https://example.org/a", "title": "Example",
            "domain": "example.org",
            "requested_url": "https://example.org/start",
            "final_url": "https://example.org/a",
            "canonical_url": "https://example.org/a",
            "retrieval_status": "retrieved",
            "source_type": "html",
            "discovery_method": "public_html_search",
            "http_status": 200,
            "content_type": "text/html",
            "bytes_read": 2048,
            "redirect_count": 1,
            "rendering_status": "static_html",
        }],
        "passages": [{
            "passage_id": "pass-1", "source_id": "src-1",
            "text": "The sample result is 42.", "locator": "paragraph 1",
            "start_offset": 0, "end_offset": 24,
        }],
        "claims": [{
            "claim_id": "claim-1", "text": "The sample result is 42.",
            "evidence_passage_ids": ["pass-1"],
        }],
        "assessments": [{
            "claim_id": "claim-1", "status": "single_source_support",
            "supporting_source_ids": ["src-1"], "supporting_domains": ["example.org"],
            "explanation": "One retrieved source contains this statement.",
        }],
        "limitations": ["Only one source was retrieved."],
    }


class ResearchStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = ResearchStore(
            base_url="https://project.supabase.co",
            service_role_key="test-service-role-secret",
            configured_owner_id=OWNER,
        )

    def test_owner_must_match_configured_uuid(self):
        with self.assertRaises(ResearchStoreError) as caught:
            self.store.list_investigations(OTHER)
        self.assertEqual(caught.exception.code, "owner_mismatch")

    def test_non_uuid_owner_rejected(self):
        with self.assertRaises(ResearchStoreError):
            self.store.list_investigations("owner")

    def test_unconfigured_store_rejected(self):
        store = ResearchStore(base_url="", service_role_key="", configured_owner_id=OWNER)
        with self.assertRaises(ResearchStoreError) as caught:
            store.list_investigations(OWNER)
        self.assertEqual(caught.exception.code, "not_configured")

    @patch("research_store.httpx.request")
    def test_save_posts_to_separate_table_with_owner_scope(self, request):
        request.return_value = FakeResponse(201, [{
            "id": RECORD, "user_id": OWNER, "question": "What is the sample?",
            "mode": "quick", "status": "completed",
        }])
        result = self.store.save_investigation(
            OWNER, question="What is the sample?", payload=sample_payload(),
            record_id=RECORD,
        )
        self.assertEqual(result["id"], RECORD)
        args, kwargs = request.call_args
        self.assertEqual(args[0], "POST")
        self.assertTrue(args[1].endswith("/rest/v1/neha_research_records"))
        self.assertEqual(kwargs["json"]["user_id"], OWNER)
        self.assertNotIn("history", kwargs["json"])
        self.assertNotIn("memories", kwargs["json"])
        stored_source = kwargs["json"]["payload"]["sources"][0]
        self.assertEqual(stored_source["requested_url"], "https://example.org/start")
        self.assertEqual(stored_source["discovery_method"], "public_html_search")
        self.assertEqual(stored_source["http_status"], 200)
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-service-role-secret")

    @patch("research_store.httpx.request")
    def test_list_is_owner_filtered_and_bounded(self, request):
        request.return_value = FakeResponse(200, [{"id": RECORD, "question": "Q"}])
        self.assertEqual(len(self.store.list_investigations(OWNER, limit=10, offset=20)), 1)
        params = request.call_args.kwargs["params"]
        self.assertEqual(params["user_id"], f"eq.{OWNER}")
        self.assertEqual(params["limit"], 10)
        self.assertEqual(params["offset"], 20)

    @patch("research_store.httpx.request")
    def test_get_requires_owner_and_record_id(self, request):
        request.return_value = FakeResponse(200, [{
            "id": RECORD, "user_id": OWNER, "payload": sample_payload(),
        }])
        result = self.store.get_investigation(OWNER, RECORD)
        self.assertEqual(result["id"], RECORD)
        self.assertEqual(request.call_args.kwargs["params"]["user_id"], f"eq.{OWNER}")

    @patch("research_store.httpx.request")
    def test_delete_only_targets_owner_and_record(self, request):
        request.return_value = FakeResponse(200, [{"id": RECORD}])
        self.assertTrue(self.store.delete_investigation(OWNER, RECORD))
        params = request.call_args.kwargs["params"]
        self.assertEqual(params["user_id"], f"eq.{OWNER}")
        self.assertEqual(params["id"], f"eq.{RECORD}")

    @patch("research_store.httpx.request")
    def test_delete_all_is_scoped_to_configured_owner(self, request):
        request.return_value = FakeResponse(200, [{"id": RECORD}])
        self.assertEqual(self.store.delete_all_investigations(OWNER), 1)
        self.assertEqual(request.call_args.kwargs["params"]["user_id"], f"eq.{OWNER}")

    def test_payload_rejects_unknown_fields_and_unbounded_collections(self):
        with self.assertRaises(ResearchStoreError):
            self.store.save_investigation(OWNER, question="Q", payload={"chat_history": []})
        payload = {"sources": [{}] * 9}
        with self.assertRaises(ResearchStoreError):
            self.store.save_investigation(OWNER, question="Q", payload=payload)

    def test_source_metadata_rejects_boolean_counts_and_invalid_status(self):
        payload = sample_payload()
        payload["sources"][0]["redirect_count"] = True
        with self.assertRaises(ResearchStoreError):
            self.store.save_investigation(OWNER, question="Q", payload=payload)
        payload = sample_payload()
        payload["sources"][0]["retrieval_status"] = ["failed"]
        with self.assertRaises(ResearchStoreError):
            self.store.save_investigation(OWNER, question="Q", payload=payload)

    def test_question_and_report_size_limits(self):
        with self.assertRaises(ResearchStoreError):
            self.store.save_investigation(OWNER, question="x" * 4001, payload={})
        with self.assertRaises(ResearchStoreError):
            self.store.save_investigation(
                OWNER, question="Q", payload={}, report_markdown="x" * 100001,
            )

    def test_invalid_pagination_rejected_before_network(self):
        with self.assertRaises(ResearchStoreError):
            self.store.list_investigations(OWNER, limit=101)
        with self.assertRaises(ResearchStoreError):
            self.store.list_investigations(OWNER, offset=-1)

    @patch("research_store.httpx.request")
    def test_network_errors_are_sanitized(self, request):
        request.side_effect = httpx.ConnectError("secret details")
        with self.assertRaises(ResearchStoreError) as caught:
            self.store.list_investigations(OWNER)
        self.assertEqual(caught.exception.code, "network_error")
        self.assertNotIn("secret details", str(caught.exception))


class ResearchReportingTests(unittest.TestCase):
    def test_report_citations_are_derived_from_existing_passages(self):
        analysis = sample_payload()
        analysis["claims"][0]["evidence_passage_ids"] = ["pass-1", "fabricated"]
        built = build_research_report("What is the sample?", analysis)
        finding = built["report"]["findings"][0]
        self.assertEqual(len(finding["citations"]), 1)
        self.assertIn("https://example.org/a", built["markdown"])
        self.assertIn("paragraph 1", built["markdown"])

    def test_report_marks_unlinked_claim_as_uncited(self):
        analysis = sample_payload()
        analysis["claims"][0]["evidence_passage_ids"] = ["unknown"]
        built = build_research_report("Q", analysis)
        finding = built["report"]["findings"][0]
        self.assertEqual(finding["citation_status"], "no_validated_citation")
        self.assertIn("No validated source passage", built["markdown"])

    def test_report_includes_limitations_and_unresolved_questions(self):
        built = build_research_report(
            "Q", sample_payload(), unresolved_questions=["Need a second source."],
        )
        self.assertIn("Need a second source", built["markdown"])
        self.assertIn("Only one source was retrieved", built["markdown"])

    def test_invalid_report_question_rejected(self):
        with self.assertRaises(ResearchReportingError):
            build_research_report("", sample_payload())

    def test_report_does_not_create_links_for_unsafe_source_urls(self):
        analysis = sample_payload()
        analysis["sources"][0]["url"] = "javascript:alert(1)"
        analysis["claims"][0]["text"] = "Finding ](javascript:alert(2))"
        built = build_research_report("Q", analysis)
        self.assertNotIn("](javascript:", built["markdown"])
        self.assertNotIn("](<javascript:", built["markdown"])
        self.assertIn(r"Finding \]\(javascript:", built["markdown"])
        self.assertIn("No validated source passage", built["markdown"])

    def test_report_rejects_non_text_summary(self):
        with self.assertRaises(ResearchReportingError):
            build_research_report("Q", sample_payload(), summary={"private": "object"})


    def test_report_rejects_claim_link_to_unrelated_passage(self):
        analysis = sample_payload()
        analysis["claims"][0]["text"] = "The national team won the championship in 2025."
        built = build_research_report("Q", analysis)
        finding = built["report"]["findings"][0]
        self.assertEqual(finding["citations"], [])
        self.assertEqual(finding["citation_status"], "no_validated_citation")
        self.assertEqual(finding["assessment"], "unsupported")

    def test_report_rejects_source_domain_mismatch(self):
        analysis = sample_payload()
        analysis["sources"][0]["domain"] = "not-example.org"
        built = build_research_report("Q", analysis)
        finding = built["report"]["findings"][0]
        self.assertEqual(finding["citations"], [])
        self.assertEqual(finding["citation_status"], "no_validated_citation")

    def test_report_rejects_ambiguous_duplicate_passage_ids(self):
        analysis = sample_payload()
        analysis["passages"].append({
            "passage_id": "pass-1", "source_id": "src-1",
            "text": "Completely different and unrelated passage content.",
            "locator": "paragraph 2", "start_offset": 0, "end_offset": 51,
        })
        built = build_research_report("Q", analysis)
        self.assertEqual(built["report"]["findings"][0]["citations"], [])

    def test_report_preserves_source_retrieval_and_discovery_metadata(self):
        built = build_research_report("Q", sample_payload())
        source = built["report"]["sources"][0]
        self.assertEqual(source["requested_url"], "https://example.org/start")
        self.assertEqual(source["final_url"], "https://example.org/a")
        self.assertEqual(source["canonical_url"], "https://example.org/a")
        self.assertEqual(source["discovery_method"], "public_html_search")
        self.assertEqual(source["http_status"], 200)
        self.assertEqual(source["redirect_count"], 1)

    def test_report_retains_failed_source_but_never_cites_it(self):
        analysis = sample_payload()
        analysis["sources"][0]["retrieval_status"] = "failed"
        built = build_research_report("Q", analysis)
        self.assertEqual(len(built["report"]["sources"]), 1)
        self.assertEqual(built["report"]["sources"][0]["retrieval_status"], "failed")
        self.assertEqual(built["report"]["findings"][0]["citations"], [])
        self.assertEqual(built["report"]["findings"][0]["assessment"], "unsupported")

    def test_report_marks_partially_invalid_citation_list(self):
        analysis = sample_payload()
        analysis["claims"][0]["evidence_passage_ids"] = ["pass-1", "fabricated"]
        built = build_research_report("Q", analysis)
        finding = built["report"]["findings"][0]
        self.assertEqual(len(finding["citations"]), 1)
        self.assertEqual(finding["rejected_citation_count"], 1)
        self.assertEqual(finding["citation_status"], "partially_cited")

    def test_report_rejects_malformed_port_and_whitespace_source_urls(self):
        for url in ("https://example.org:bad/path", "https://example.org/a b"):
            with self.subTest(url=url):
                analysis = sample_payload()
                analysis["sources"][0]["url"] = url
                built = build_research_report("Q", analysis)
                self.assertEqual(built["report"]["findings"][0]["citations"], [])

    def test_report_rejects_oversized_evidence_collections(self):
        analysis = sample_payload()
        analysis["passages"] = analysis["passages"] * 641
        with self.assertRaises(ResearchReportingError):
            build_research_report("Q", analysis)


if __name__ == "__main__":
    unittest.main()
