"""Regression tests for bounded, privacy-preserving research planning."""
import os
import unittest
from unittest.mock import patch

from research_planner import (
    LocalModelProposalProvider,
    ResearchPlanner,
    ResearchPlanningError,
)


class ResearchPlannerTests(unittest.TestCase):
    def test_quick_plan_uses_one_question_without_model(self):
        plan = ResearchPlanner().plan("What changed?", mode="quick")
        self.assertEqual(plan.subquestions, ("What changed?",))
        self.assertEqual(plan.search_queries, ("What changed?",))
        self.assertEqual(plan.strategy, "deterministic")

    def test_deep_fallback_decomposes_into_distinct_facets(self):
        plan = ResearchPlanner().plan("Impact of solar power", mode="deep")
        self.assertEqual(len(plan.subquestions), 3)
        self.assertEqual(len(plan.search_queries), 3)
        self.assertEqual(len(set(plan.subquestions)), 3)
        self.assertTrue(any("limitations" in item.lower() for item in plan.subquestions))

    def test_local_proposal_is_bounded_and_deduplicated(self):
        received = []

        def proposer(question, mode, maximum):
            received.append((question, mode, maximum))
            return {
                "subquestions": [
                    "What is the policy?",
                    "What is the policy?",
                    "Who is eligible?",
                    "How is it funded?",
                    "Extra question",
                ],
                "search_queries": ["policy eligibility", "policy funding", "policy eligibility"],
            }

        plan = ResearchPlanner(
            proposal_provider=proposer,
            max_subquestions=3,
            max_search_queries=2,
        ).plan("Research the policy", mode="deep")

        self.assertEqual(received, [("Research the policy", "deep", 3)])
        self.assertEqual(plan.strategy, "local_model")
        self.assertEqual(plan.subquestions, (
            "What is the policy?", "Who is eligible?", "How is it funded?"
        ))
        self.assertEqual(plan.search_queries, ("policy eligibility", "policy funding"))

    def test_local_model_is_not_called_for_quick_research(self):
        calls = []
        planner = ResearchPlanner(proposal_provider=lambda *args: calls.append(args) or {})
        plan = planner.plan("A short question", mode="quick")
        self.assertEqual(calls, [])
        self.assertEqual(plan.strategy, "deterministic")

    def test_provider_failure_uses_deterministic_fallback(self):
        def unavailable(*args):
            raise RuntimeError("not available")

        plan = ResearchPlanner(proposal_provider=unavailable).plan("A broad topic", mode="deep")
        self.assertEqual(plan.strategy, "deterministic_fallback")
        self.assertEqual(len(plan.subquestions), 3)
        self.assertTrue(plan.limitations)

    def test_invalid_provider_output_falls_back(self):
        plan = ResearchPlanner(proposal_provider=lambda *args: "not-json").plan(
            "A broad topic", mode="deep"
        )
        self.assertEqual(plan.strategy, "deterministic_fallback")
        self.assertEqual(len(plan.subquestions), 3)

    def test_planner_rejects_invalid_limits(self):
        for value in (True, 0, 9, 1.5):
            with self.subTest(value=value):
                with self.assertRaises(ResearchPlanningError):
                    ResearchPlanner(max_subquestions=value)

    def test_planner_rejects_empty_question_and_unknown_mode(self):
        planner = ResearchPlanner()
        with self.assertRaises(ResearchPlanningError):
            planner.plan("   ")
        with self.assertRaises(ResearchPlanningError):
            planner.plan("Question", mode="unbounded")

    def test_local_endpoint_must_be_loopback(self):
        for endpoint in (
            "https://example.com/v1/chat/completions",
            "http://192.168.1.10:8080/v1/chat/completions",
            "http://localhost:8080/v1/chat/completions",
            "http://user:pass@127.0.0.1:8080/v1/chat/completions",
        ):
            with self.subTest(endpoint=endpoint):
                with self.assertRaises(ResearchPlanningError):
                    LocalModelProposalProvider(endpoint)

    def test_environment_defaults_to_loopback_llama_server(self):
        with patch.dict(os.environ, {}, clear=True):
            planner = ResearchPlanner.from_environment()
        self.assertIsInstance(planner.proposal_provider, LocalModelProposalProvider)
        self.assertEqual(
            planner.proposal_provider.endpoint,
            "http://127.0.0.1:8080/v1/chat/completions",
        )

    def test_local_endpoint_accepts_loopback(self):
        provider = LocalModelProposalProvider("http://127.0.0.1:8080/v1/chat/completions")
        self.assertEqual(provider.endpoint, "http://127.0.0.1:8080/v1/chat/completions")


if __name__ == "__main__":
    unittest.main()
