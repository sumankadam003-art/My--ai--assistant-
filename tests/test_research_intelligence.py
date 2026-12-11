import unittest
from datetime import date

from research_intelligence import (
    EvidencePassage,
    ExtractedClaim,
    ResearchIntelligenceError,
    ResearchLimits,
    analyse_research,
    assess_claims,
    assess_source_relevance,
    assess_freshness,
    build_research_reasoning_request,
    extract_candidate_claims,
    plan_subquestions,
    prepare_evidence,
    source_quality_indicators,
    validate_citations,
    validate_claim_evidence,
    validate_model_claims,
)


def source(url, text, **extra):
    item = {
        "url": url,
        "canonical_url": url,
        "title": "Research source",
        "publisher": "Example publisher",
        "published_at": "2026-01-10",
        "text": text,
    }
    item.update(extra)
    return item


class PlanningTests(unittest.TestCase):
    def test_requires_question(self):
        with self.assertRaises(ResearchIntelligenceError) as caught:
            plan_subquestions(" ")
        self.assertEqual(caught.exception.code, "empty_question")

    def test_default_plan_is_one_question(self):
        self.assertEqual(plan_subquestions("What changed?"), ["What changed?"])

    def test_proposed_plan_is_deduplicated_and_bounded(self):
        limits = ResearchLimits(max_subquestions=2)
        result = plan_subquestions(
            "Main question",
            [" First question ", "first question", "Second question", "Third question"],
            limits=limits,
        )
        self.assertEqual(result, ["First question", "Second question"])

    def test_rejects_string_instead_of_list(self):
        with self.assertRaises(ResearchIntelligenceError):
            plan_subquestions("Question", "not a list")


class EvidencePreparationTests(unittest.TestCase):
    def test_creates_stable_source_and_passage_ids(self):
        record = source("https://example.org/report", "A factual statement contains enough words to become a candidate.")
        first = prepare_evidence([record])
        second = prepare_evidence([record])
        self.assertEqual(first[0][0].source_id, second[0][0].source_id)
        self.assertEqual(first[1][0].passage_id, second[1][0].passage_id)
        self.assertIn("character offsets", first[1][0].locator)

    def test_rejects_non_http_source(self):
        sources, passages, limits = prepare_evidence([
            source("file:///private/report", "A factual statement contains enough words to become a candidate.")
        ])
        self.assertEqual(sources, [])
        self.assertEqual(passages, [])
        self.assertTrue(limits)

    def test_deduplicates_canonical_urls(self):
        records = [
            source("https://example.org/report?utm_source=x", "First source has a meaningful factual statement."),
            source("https://example.org/report?utm_source=y", "Second source has different factual information."),
        ]
        # Canonical URL is used as supplied by the safe reader; this layer does not rewrite it.
        records[0]["canonical_url"] = "https://example.org/report"
        records[1]["canonical_url"] = "https://example.org/report"
        sources, passages, _ = prepare_evidence(records)
        self.assertEqual(len(sources), 1)
        self.assertIn("First source", passages[0].text)

    def test_pdf_page_text_keeps_page_locator(self):
        record = source("https://example.org/report.pdf", "")
        record["page_texts"] = [
            {"page": 3, "text": "The report states a meaningful fact on this particular page."}
        ]
        sources, passages, _ = prepare_evidence([record])
        self.assertEqual(sources[0].source_kind, "pdf")
        self.assertEqual(passages[0].locator, "PDF page 3")

    def test_source_and_passage_limits_are_enforced(self):
        limits = ResearchLimits(max_sources=1, max_passages_per_source=1, max_passage_chars=100)
        records = [
            source("https://example.org/a", "First paragraph with enough words to create a useful evidence passage.\n\nSecond paragraph also has enough words to create another passage."),
            source("https://example.net/b", "Another source has enough words to create a useful evidence passage."),
        ]
        sources, passages, warnings = prepare_evidence(records, limits=limits)
        self.assertEqual(len(sources), 1)
        self.assertEqual(len(passages), 1)
        self.assertTrue(warnings)

    def test_invalid_limits_are_rejected(self):
        with self.assertRaises(ResearchIntelligenceError):
            ResearchLimits(max_sources=100)


class ClaimExtractionTests(unittest.TestCase):
    def setUp(self):
        self.sources, self.passages, _ = prepare_evidence([
            source("https://example.org/facts", "The city recorded 120 new housing permits during the month of April.")
        ])

    def test_extracts_sentence_candidate_with_provenance(self):
        claims = extract_candidate_claims(self.passages)
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].evidence_passage_ids, (self.passages[0].passage_id,))
        self.assertEqual(claims[0].extraction_method, "sentence_candidate")

    def test_qualified_claims_are_not_silently_labelled_as_plain_source_statements(self):
        _, passages, _ = prepare_evidence([
            source("https://example.org/opinion", "The proposed policy may improve outcomes for smaller regional businesses.")
        ])
        claims = extract_candidate_claims(passages)
        self.assertEqual(claims[0].statement_type, "opinion_or_qualified_statement")

    def test_provider_claim_requires_exact_evidence_quote(self):
        accepted, rejected = validate_model_claims(
            [{
                "claim": "The city recorded 120 permits.",
                "quote": "The city recorded 120 new housing permits during the month of April.",
                "passage_id": self.passages[0].passage_id,
            }],
            self.passages,
        )
        self.assertEqual(len(accepted), 1)
        self.assertEqual(rejected, [])
        self.assertEqual(accepted[0].extraction_method, "provider_proposal_verified")

    def test_rejects_claim_that_does_not_match_a_real_quote(self):
        accepted, rejected = validate_model_claims(
            [{
                "claim": "The city recorded 900 permits.",
                "quote": "The city recorded 120 new housing permits during the month of April.",
                "passage_id": self.passages[0].passage_id,
            }],
            self.passages,
        )
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "claim_not_lexically_anchored_to_quote")

    def test_rejects_fabricated_quote(self):
        accepted, rejected = validate_model_claims(
            [{
                "claim": "The city recorded 900 permits.",
                "quote": "The city recorded 900 permits.",
                "passage_id": self.passages[0].passage_id,
            }],
            self.passages,
        )
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "quote_not_found_in_evidence")

    def test_rejects_unknown_passage(self):
        accepted, rejected = validate_model_claims(
            [{"claim": "Claim text is long enough", "quote": "Exact quote", "passage_id": "ev_missing"}],
            self.passages,
        )
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "missing_claim_quote_or_passage")


class ClaimEvidenceValidationTests(unittest.TestCase):
    def test_validates_claim_identity_and_exact_source_passage_link(self):
        sources, passages, _ = prepare_evidence([
            source("https://example.org/claim", "The city recorded 120 new housing permits during the month of April.")
        ])
        claims = extract_candidate_claims(passages)
        accepted, rejected = validate_claim_evidence(claims, passages, sources)
        self.assertEqual(accepted, claims)
        self.assertEqual(rejected, [])

    def test_rejects_claim_that_points_to_unrelated_passage(self):
        sources, passages, _ = prepare_evidence([
            source("https://example.org/claim", "The city recorded 120 new housing permits during the month of April.")
        ])
        forged = ExtractedClaim(
            claim_id="cl_" + __import__("hashlib").sha256(
                "The national team won the championship in 2025.".casefold().encode()
            ).hexdigest()[:20],
            text="The national team won the championship in 2025.",
            evidence_passage_ids=(passages[0].passage_id,),
        )
        accepted, rejected = validate_claim_evidence([forged], passages, sources)
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "claim_not_supported_by_linked_passage")

    def test_rejects_passage_linked_to_unknown_source(self):
        passage = EvidencePassage(
            passage_id="ev_orphan", source_id="src_missing",
            text="The city recorded 120 new housing permits during April.",
            locator="paragraph 1", start_offset=0, end_offset=60,
        )
        text_value = "The city recorded 120 new housing permits during April."
        claim = ExtractedClaim(
            claim_id="cl_" + __import__("hashlib").sha256(text_value.casefold().encode()).hexdigest()[:20],
            text=text_value, evidence_passage_ids=("ev_orphan",),
        )
        accepted, rejected = validate_claim_evidence([claim], [passage], [])
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "unknown_or_ambiguous_source_passage")

    def test_rejects_duplicate_ambiguous_passage_ids(self):
        sources, passages, _ = prepare_evidence([
            source("https://example.org/claim", "The city recorded 120 new housing permits during the month of April.")
        ])
        duplicate = EvidencePassage(
            passage_id=passages[0].passage_id, source_id=passages[0].source_id,
            text="Different unrelated evidence is substituted for this passage identifier.",
            locator="paragraph 2", start_offset=0, end_offset=72,
        )
        accepted, rejected = validate_claim_evidence(
            extract_candidate_claims(passages), [passages[0], duplicate], sources
        )
        self.assertEqual(accepted, [])
        self.assertEqual(rejected[0]["reason"], "unknown_or_ambiguous_source_passage")

    def test_pipeline_populates_rejected_claims_and_validates_all_links(self):
        analysis = analyse_research(
            "What did the report find?",
            [source("https://example.org/report", "The report identifies 45 new cases during the first quarter of the year.")],
        )
        self.assertEqual(analysis.rejected_claims, [])
        passage_ids = {item.passage_id for item in analysis.passages}
        source_ids = {item.source_id for item in analysis.sources}
        for claim in analysis.claims:
            self.assertTrue(claim.evidence_passage_ids)
            self.assertTrue(set(claim.evidence_passage_ids).issubset(passage_ids))
        for assessment in analysis.assessments:
            self.assertTrue(set(assessment.supporting_source_ids).issubset(source_ids))

    def test_candidate_extraction_bounds_passage_scan(self):
        def endless_passages():
            while True:
                yield EvidencePassage(
                    passage_id="ev_repeat", source_id="src_repeat",
                    text="A sufficiently long sentence contains several useful words.",
                    locator="paragraph 1", start_offset=0, end_offset=60,
                )
        claims = extract_candidate_claims(endless_passages(), max_claims=1)
        self.assertEqual(len(claims), 1)


class ComparisonTests(unittest.TestCase):
    def test_multiple_domains_are_labelled_without_claiming_independence(self):
        records = [
            source("https://alpha.example/report", "The city recorded 120 new housing permits during the month of April."),
            source("https://beta.example/report", "The city recorded 120 new housing permits during the month of April."),
        ]
        sources, passages, _ = prepare_evidence(records)
        claims = extract_candidate_claims(passages)
        assessments = assess_claims(claims, passages, sources)
        self.assertEqual(assessments[0].status, "multiple_source_support")
        self.assertIn("independence is not guaranteed", assessments[0].explanation)

    def test_same_domain_does_not_count_as_multiple_sources(self):
        records = [
            source("https://example.org/a", "The city recorded 120 new housing permits during the month of April."),
            source("https://example.org/b", "The city recorded 120 new housing permits during the month of April."),
        ]
        sources, passages, _ = prepare_evidence(records)
        claims = extract_candidate_claims(passages)
        assessments = assess_claims(claims, passages, sources)
        self.assertEqual(assessments[0].status, "single_source_support")

    def test_conflicting_numbers_are_flagged_as_possible_conflict(self):
        records = [
            source("https://alpha.example/report", "The city recorded 120 new housing permits during the month of April."),
            source("https://beta.example/report", "The city recorded 220 new housing permits during the month of April."),
        ]
        sources, passages, _ = prepare_evidence(records)
        claims = extract_candidate_claims(passages)
        assessments = assess_claims(claims, passages, sources)
        self.assertTrue(all(item.status == "conflicting_evidence" for item in assessments))
        self.assertTrue(all(item.conflicting_claim_ids for item in assessments))

    def test_conflicting_negation_is_flagged(self):
        records = [
            source("https://alpha.example/report", "The new policy applies to all registered local businesses."),
            source("https://beta.example/report", "The new policy does not apply to all registered local businesses."),
        ]
        sources, passages, _ = prepare_evidence(records)
        claims = extract_candidate_claims(passages)
        assessments = assess_claims(claims, passages, sources)
        self.assertTrue(any(item.status == "conflicting_evidence" for item in assessments))


class FreshnessAndMetadataTests(unittest.TestCase):
    def test_freshness_uses_update_date_when_available(self):
        result = assess_freshness(
            "2018-01-01", "2026-01-01", as_of=date(2026, 1, 10)
        )
        self.assertEqual(result["status"], "recent")
        self.assertEqual(result["basis"], "updated_at")

    def test_unknown_date_is_not_invented(self):
        result = assess_freshness(None, None, as_of=date(2026, 1, 10))
        self.assertEqual(result["status"], "unknown")
        self.assertIsNone(result["age_days"])

    def test_old_and_future_dates_are_distinguished(self):
        self.assertEqual(assess_freshness("2010-01-01", as_of=date(2026, 1, 1))["status"], "old")
        self.assertEqual(assess_freshness("2027-01-01", as_of=date(2026, 1, 1))["status"], "future_or_invalid")

    def test_quality_indicators_are_observable_not_a_score(self):
        sources, _, _ = prepare_evidence([source(
            "https://example.org/a", "The source contains a meaningful factual sentence for testing."
        )])
        indicators = source_quality_indicators(sources[0])
        self.assertTrue(indicators["has_publisher"])
        self.assertNotIn("score", indicators)


class PrivacyAndCitationTests(unittest.TestCase):
    def setUp(self):
        self.sources, self.passages, _ = prepare_evidence([
            source("https://example.org/facts", "A factual statement contains enough words to become a candidate.")
        ])
        self.claims = extract_candidate_claims(self.passages)

    def test_reasoning_payload_contains_only_question_and_bounded_evidence(self):
        payload = build_research_reasoning_request(
            "What does the source say?", self.claims, self.passages, self.sources
        )
        self.assertEqual(payload["question"], "What does the source say?")
        self.assertFalse(payload["privacy_context"]["conversation_history_included"])
        self.assertFalse(payload["privacy_context"]["personal_memories_included"])
        self.assertFalse(payload["privacy_context"]["credentials_included"])
        self.assertNotIn("history", payload)
        self.assertNotIn("memories", payload)
        self.assertIn("untrusted source data", payload["instructions"])

    def test_evidence_payload_is_bounded(self):
        payload = build_research_reasoning_request(
            "Question", self.claims, self.passages, self.sources, max_chars=1000
        )
        self.assertLessEqual(sum(len(str(item)) for item in payload["evidence"]), 1000)

    def test_citation_validation_rejects_fabricated_ids(self):
        result = validate_citations(
            [self.passages[0].passage_id, "ev_not_real"], self.passages
        )
        self.assertFalse(result["valid"])
        self.assertEqual(result["accepted"], [self.passages[0].passage_id])
        self.assertEqual(result["rejected"], ["ev_not_real"])

    def test_valid_citations_are_deduplicated(self):
        passage_id = self.passages[0].passage_id
        result = validate_citations([passage_id, passage_id], self.passages)
        self.assertTrue(result["valid"])
        self.assertEqual(result["accepted"], [passage_id])


    def test_strict_citation_validation_requires_source_and_supported_claim(self):
        result = validate_citations(
            [self.passages[0].passage_id, "ev_fabricated"],
            self.passages,
            sources=self.sources,
            claims=self.claims,
        )
        self.assertFalse(result["valid"])
        self.assertEqual(result["accepted"], [self.passages[0].passage_id])
        self.assertEqual(result["rejected"], ["ev_fabricated"])
        self.assertEqual(result["validation_mode"], "source_and_claim_provenance")

    def test_source_only_strict_validation_rejects_failed_source(self):
        from dataclasses import replace
        failed_source = replace(self.sources[0], retrieval_status="failed")
        result = validate_citations(
            [self.passages[0].passage_id], self.passages, sources=[failed_source],
        )
        self.assertFalse(result["valid"])
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["validation_mode"], "source_provenance")

    def test_strict_citation_validation_rejects_orphaned_source_links(self):
        orphan = EvidencePassage(
            passage_id="ev_orphan", source_id="src_not_in_source_ledger",
            text="A factual statement contains enough words to become a candidate.",
            locator="character offsets 0-64", start_offset=0, end_offset=64,
        )
        result = validate_citations(
            ["ev_orphan"], [orphan], sources=self.sources, claims=[],
        )
        self.assertFalse(result["valid"])
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["rejected"], ["ev_orphan"])


class PipelineTests(unittest.TestCase):
    def test_end_to_end_pipeline_is_provider_independent(self):
        analysis = analyse_research(
            "What did the report find?",
            [source("https://example.org/report", "The report identifies 45 new cases during the first quarter of the year.")],
            proposed_subquestions=["How many cases?", "What period?"],
            retrieved_at="2026-01-15T12:00:00Z",
        )
        self.assertEqual(analysis.subquestions, ["How many cases?", "What period?"])
        self.assertEqual(len(analysis.sources), 1)
        self.assertGreaterEqual(len(analysis.passages), 1)
        self.assertGreaterEqual(len(analysis.claims), 1)
        self.assertEqual(len(analysis.claims), len(analysis.assessments))
        self.assertEqual(analysis.sources[0].retrieved_at, "2026-01-15T12:00:00Z")
        self.assertIn("sources", analysis.to_dict())

    def test_pipeline_exposes_transparent_lexical_relevance(self):
        analysis = analyse_research(
            "housing permits in April",
            [source("https://example.org/report", "The city recorded housing permits during April and the monthly total increased.")],
        )
        self.assertEqual(len(analysis.relevance), 1)
        self.assertIn("housing", analysis.relevance[0].matched_terms)
        self.assertIn("coverage_ratio", analysis.to_dict()["relevance"][0])

    def test_relevance_is_not_presented_as_source_credibility(self):
        sources, passages, _ = prepare_evidence([
            source("https://example.org/report", "Climate emissions increased during the latest annual reporting period.")
        ])
        result = assess_source_relevance("climate emissions", sources, passages)
        self.assertIn(result[0].label, {"high_lexical_overlap", "some_lexical_overlap"})
        self.assertNotIn("credibility_score", result[0].__dict__)

    def test_empty_source_set_reports_limitation(self):
        analysis = analyse_research("Question?", [])
        self.assertEqual(analysis.sources, [])
        self.assertTrue(any("No readable source text" in item for item in analysis.limitations))


class ResearchHardeningRegressionTests(unittest.TestCase):
    def test_boolean_values_are_not_accepted_as_integer_limits(self):
        for kwargs in (
            {"max_subquestions": True},
            {"max_sources": False},
            {"max_claims": True},
            {"max_evidence_chars": False},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ResearchIntelligenceError):
                    ResearchLimits(**kwargs)

    def test_claim_extraction_rejects_boolean_and_invalid_min_words(self):
        passage = EvidencePassage(
            passage_id="ev_test", source_id="src_test",
            text="A sufficiently long sentence contains several useful words.",
            locator="paragraph 1", start_offset=0, end_offset=60,
        )
        for kwargs in ({"max_claims": True}, {"min_words": False}, {"min_words": 0}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ResearchIntelligenceError):
                    extract_candidate_claims([passage], **kwargs)

    def test_model_claim_validation_rejects_boolean_limit(self):
        with self.assertRaises(ResearchIntelligenceError):
            validate_model_claims([], [], max_claims=True)

    def test_reasoning_payload_rejects_boolean_character_limit(self):
        with self.assertRaises(ResearchIntelligenceError):
            build_research_reasoning_request("Question", [], [], [], max_chars=True)

    def test_citation_validator_rejects_scalar_and_non_iterable_inputs(self):
        for value in ("ev_test", None):
            with self.subTest(value=value):
                with self.assertRaises(ResearchIntelligenceError):
                    validate_citations(value, [])

    def test_citation_validator_bounds_untrusted_iterables(self):
        result = validate_citations((f"fake-{index}" for index in range(6000)), [])
        self.assertFalse(result["valid"])
        self.assertEqual(result["rejected"][-1], "citation_scan_limit_reached")
        self.assertLessEqual(len(result["rejected"]), 5001)

    def test_negative_contractions_are_detected_for_conflict_checks(self):
        from research_intelligence import _polarity, _possible_conflict
        self.assertTrue(_polarity("The policy doesn't apply to local businesses."))
        self.assertTrue(_polarity("The policy isn't available to all users."))
        self.assertTrue(_possible_conflict(
            "The policy applies to all registered local businesses.",
            "The policy doesn't apply to all registered local businesses.",
        ))

    def test_pdf_page_text_has_an_aggregate_character_budget(self):
        from research_intelligence import _source_text_records
        records = _source_text_records({
            "page_texts": [
                {"page": index + 1, "text": "x" * 10000}
                for index in range(40)
            ]
        })
        self.assertLessEqual(sum(len(text) for _, text in records), 200000)
        self.assertLessEqual(len(records), 40)

    def test_invalid_pdf_page_numbers_fall_back_to_safe_sequence(self):
        from research_intelligence import _source_text_records
        records = _source_text_records({
            "page_texts": [
                {"page": True, "text": "Page text has enough content to remain available."},
                {"page": -4, "text": "Second page text has enough content to remain available."},
                {"page": 10**100, "text": "Third page text has enough content to remain available."},
            ]
        })
        self.assertEqual([locator for locator, _ in records], ["PDF page 1", "PDF page 2", "PDF page 3"])


    def test_invalid_port_and_whitespace_urls_are_rejected(self):
        for url in ("https://example.org:bad/path", "https://example.org/a b"):
            with self.subTest(url=url):
                sources, passages, warnings = prepare_evidence([
                    source(url, "A factual statement contains enough words to become a candidate.")
                ])
                self.assertEqual(sources, [])
                self.assertEqual(passages, [])
                self.assertTrue(warnings)

    def test_relevance_rejects_missing_question(self):
        with self.assertRaises(ResearchIntelligenceError):
            assess_source_relevance("", [], [])

    def test_freshness_rejects_datetime_reference(self):
        from datetime import datetime, timezone
        with self.assertRaises(ResearchIntelligenceError):
            assess_freshness("2026-01-01", as_of=datetime(2026, 1, 10, tzinfo=timezone.utc))


class EvidenceSourceLedgerRegressionTests(unittest.TestCase):
    def test_preserves_requested_final_and_canonical_urls(self):
        record = source(
            "https://example.org/redirected",
            "The source contains enough factual text to create a traceable evidence passage.",
            requested_url="https://example.org/original",
            final_url="https://example.org/redirected",
            canonical_url="https://example.org/canonical",
            status_code=200,
            content_type="text/html; charset=utf-8",
            bytes_read=1234,
            redirect_count=1,
            rendering_status="static_html",
            source_type="html",
            discovery_method="public_html_search",
            discovered_at="2026-12-10T10:00:00Z",
            snippet="A short search result description.",
            author="Example Author",
            relevance_score=0.75,
        )
        sources, passages, _ = prepare_evidence([record])
        item = sources[0]
        self.assertEqual(item.url, "https://example.org/redirected")
        self.assertEqual(item.requested_url, "https://example.org/original")
        self.assertEqual(item.final_url, "https://example.org/redirected")
        self.assertEqual(item.canonical_url, "https://example.org/canonical")
        self.assertEqual(item.http_status, 200)
        self.assertEqual(item.content_type, "text/html; charset=utf-8")
        self.assertEqual(item.bytes_read, 1234)
        self.assertEqual(item.redirect_count, 1)
        self.assertEqual(item.rendering_status, "static_html")
        self.assertEqual(item.discovery_method, "public_html_search")
        self.assertEqual(item.source_type, "html")
        self.assertEqual(item.author, "Example Author")
        self.assertEqual(item.relevance_score, 0.75)
        self.assertTrue(passages)

    def test_failed_retrieval_remains_in_source_ledger_without_passages(self):
        record = source(
            "https://example.org/unavailable",
            "",
            requested_url="https://example.org/unavailable",
            retrieval_status="failed",
            error_code="timeout",
            status_code=503,
            content_type="text/html",
        )
        sources, passages, limitations = prepare_evidence([record])
        self.assertEqual(len(sources), 1)
        self.assertEqual(passages, [])
        self.assertEqual(sources[0].retrieval_status, "failed")
        self.assertEqual(sources[0].retrieval_error, "timeout")
        self.assertEqual(sources[0].http_status, 503)
        self.assertTrue(any("timeout" in item for item in limitations))

    def test_duplicate_prefers_successful_retrieval_and_keeps_discovery_metadata(self):
        failed = source(
            "https://example.org/report",
            "",
            retrieval_status="failed",
            error_code="network_error",
            discovery_method="rss",
            discovered_at="2026-12-10T09:00:00Z",
            snippet="Feed summary for the report.",
        )
        successful = source(
            "https://example.org/report",
            "The retrieved report contains enough factual text for a useful evidence passage.",
            retrieval_status="retrieved",
            status_code=200,
        )
        sources, passages, _ = prepare_evidence([failed, successful])
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0].retrieval_status, "retrieved")
        self.assertEqual(sources[0].discovery_method, "rss")
        self.assertEqual(sources[0].snippet, "Feed summary for the report.")
        self.assertTrue(passages)

    def test_untrusted_or_invalid_metadata_is_dropped_or_bounded(self):
        record = source(
            "https://example.org/metadata",
            "The source contains enough factual text to create a traceable evidence passage.",
            status_code=True,
            bytes_read=-1,
            redirect_count=999,
            relevance_score=True,
            error_code="timeout\\nraw-secret",
            description="D" * 2000,
        )
        sources, _, _ = prepare_evidence([record])
        item = sources[0]
        self.assertIsNone(item.http_status)
        self.assertIsNone(item.bytes_read)
        self.assertIsNone(item.redirect_count)
        self.assertIsNone(item.relevance_score)
        self.assertIsNone(item.retrieval_error)
        self.assertLessEqual(len(item.description), 1200)

    def test_existing_constructor_fields_remain_compatible(self):
        from research_intelligence import ResearchSource
        item = ResearchSource(
            source_id="src_legacy", url="https://example.org",
            canonical_url="https://example.org", title=None, publisher=None,
            domain="example.org", published_at=None, updated_at=None,
            retrieved_at=None, content_hash="abc", source_kind="html",
        )
        self.assertEqual(item.retrieval_status, "retrieved")
        self.assertIsNone(item.requested_url)


if __name__ == "__main__":
    unittest.main()
