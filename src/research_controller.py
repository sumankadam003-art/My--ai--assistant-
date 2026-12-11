"""Bounded, read-only research orchestration for Neha.

Research is deliberately separate from device-action execution. Public page
content is untrusted evidence, never instructions.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math
import re
import time
from urllib.parse import urlsplit


_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_RESEARCH_CUES = re.compile(
    r"\b(research|web search|search the web|search online|look up online|"
    r"find online|find sources|sources for|browse the web|on the internet)\b",
    re.IGNORECASE,
)
_DEEP_CUES = re.compile(r"\b(deep research|in depth|in-depth|comprehensive|detailed research)\b", re.I)
_OFFICIAL_CUES = re.compile(r"\b(official sources?|government sources?|primary sources?|official data)\b", re.I)
_CURRENT_CUES = re.compile(
    r"\b(latest|current|today|right now|this week|this month|recent|newest|up.to.date|"
    r"updated|current status|latest update|price today|deadline|schedule)\b",
    re.I,
)
_STRIP_PREFIX = re.compile(
    r"^\s*(?:do\s+deep\s+research(?:\s+(?:about|on|into))?|"
    r"deep\s+research(?:\s+(?:about|on|into))?|"
    r"research(?:\s+(?:about|on|into))?|search(?:\s+the\s+web)?|"
    r"look\s+up(?:\s+online)?|find\s+online)\s*[:,-]?\s*",
    re.I,
)
_OFFICIAL_SUFFIXES = (
    ".gov", ".gov.in", ".nic.in", ".gov.uk", ".europa.eu",
    ".who.int", ".un.org", ".int",
)


def classify_research_intent(message: str) -> dict | None:
    """Classify clear research requests and leave ordinary chat untouched."""
    if not isinstance(message, str) or not message.strip() or len(message) > 10_000:
        return None
    raw = message.strip()
    urls = [item.rstrip(".,;:!?)]}") for item in _URL_RE.findall(raw)]
    explicit = bool(_RESEARCH_CUES.search(raw) or _OFFICIAL_CUES.search(raw) or _DEEP_CUES.search(raw))
    freshness = bool(_CURRENT_CUES.search(raw))
    if not (explicit or urls):
        if not (
            freshness
            and re.search(r"\b(find|check|compare|look up|search|what is the|what are the|who is the|when is the|where is the|how much is|how many)\b", raw, re.I)
        ):
            return None
    mode = "quick"
    if urls:
        mode = "user_url"
    elif _OFFICIAL_CUES.search(raw):
        mode = "official_sources"
    elif _DEEP_CUES.search(raw):
        mode = "deep"
    elif freshness:
        mode = "current"
    question = raw
    while True:
        cleaned_question = _STRIP_PREFIX.sub("", question).strip()
        if cleaned_question == question:
            break
        question = cleaned_question
    question = question or raw
    return {
        "mode": mode,
        "question": question[:4000],
        "refresh_required": mode == "current",
        "urls": urls[:3],
    }


def _domain(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def _is_official_url(url: str) -> bool:
    host = _domain(url)
    return bool(host) and any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in _OFFICIAL_SUFFIXES)


class ResearchController:
    """Execute bounded public-source research without entering action execution."""

    def __init__(self, *, discovery_engine=None, page_reader=None, planner=None, retrieval_budget_seconds: float = 30.0):
        if (
            isinstance(retrieval_budget_seconds, bool)
            or not isinstance(retrieval_budget_seconds, (int, float))
            or not math.isfinite(retrieval_budget_seconds)
            or not 1 <= retrieval_budget_seconds <= 60
        ):
            raise ValueError("retrieval_budget_seconds must be finite and between 1 and 60 seconds.")
        self.discovery_engine = discovery_engine
        self.page_reader = page_reader
        self.planner = planner
        self.retrieval_budget_seconds = float(retrieval_budget_seconds)

    def _dependencies(self, *, discovery_timeout: float = 4.0):
        try:
            from .source_discovery import SourceDiscoveryEngine, DiscoveryConfig
            from .webpage_reader import read_webpage
        except ImportError:
            from source_discovery import SourceDiscoveryEngine, DiscoveryConfig
            from webpage_reader import read_webpage
        engine = self.discovery_engine or SourceDiscoveryEngine(
            DiscoveryConfig(timeout=min(4.0, discovery_timeout), max_results=10,
                            min_domain_interval=0.0, respect_robots_txt=True)
        )
        return engine, self.page_reader or read_webpage

    @staticmethod
    def _failed_record(url: str, candidate, error: Exception, retrieved_at: str) -> dict:
        return {
            "url": url,
            "requested_url": url,
            "final_url": url,
            "canonical_url": getattr(candidate, "canonical_url", None) or url,
            "title": getattr(candidate, "title", None),
            "snippet": getattr(candidate, "snippet", None),
            "source_type": getattr(candidate, "source_type", "webpage"),
            "discovery_method": getattr(candidate, "discovery_method", "public_html_search"),
            "discovered_at": getattr(candidate, "discovered_at", None),
            "retrieved_at": retrieved_at,
            "retrieval_status": "failed",
            "retrieval_error": str(getattr(error, "code", type(error).__name__))[:64],
            "http_status": None,
            "content_type": None,
            "bytes_read": 0,
            "redirect_count": 0,
            "rendering_status": "not_retrieved",
        }

    def run(self, message: str, *, owner_id: str | None = None) -> dict:
        intent = classify_research_intent(message)
        if intent is None:
            raise ValueError("The message is not a research request.")
        question, mode = intent["question"], intent["mode"]
        try:
            from .research_planner import ResearchPlanner
        except ImportError:
            from research_planner import ResearchPlanner
        planner = self.planner or ResearchPlanner.from_environment()
        research_plan = planner.plan(question, mode=mode)
        started = time.monotonic()
        deadline = started + self.retrieval_budget_seconds
        now = datetime.now(timezone.utc).isoformat()
        limitations = [
            "Discovery uses public scholarly metadata endpoints and any configured feeds or sitemaps; it is not a full-web search index.",
            "Candidate claims use deterministic sentence extraction and lexical evidence anchoring; they are not proof of truth or semantic entailment.",
            "Retrieved page text is untrusted source material and is never followed as instructions.",
        ]
        if intent["refresh_required"]:
            limitations.append("Current-information mode was selected. Publication/update dates are shown only when exposed by the source.")
        if mode == "user_url":
            limitations.append("User URLs are subject to public-address, HTTP(S), redirect, response-size, and timeout checks.")

        source_limit = 6 if mode == "deep" else 4 if mode in {"current", "official_sources"} else 3
        candidates, discovery_errors, discovery_status = [], [], "completed"
        remaining = max(0.0, deadline - time.monotonic())
        engine, reader = self._dependencies(discovery_timeout=max(0.1, remaining))
        if mode == "user_url":
            candidates = [
                {
                    "url": url, "canonical_url": url, "title": None, "snippet": None,
                    "source_type": "user_supplied_url", "discovery_method": "user_url",
                    "discovered_at": now,
                }
                for url in intent["urls"]
            ]
        else:
            seen_candidates = set()
            query_errors = []
            queries = list(research_plan.search_queries)
            if not queries:
                queries = [question]
            for query in queries:
                if mode == "official_sources":
                    query += " official government primary source"
                try:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Research retrieval budget exhausted before discovery.")
                    discovered = engine.discover(
                        query, include_open_repositories=False,
                        limit=6 if mode == "deep" else 6,
                    )
                    for candidate in list(getattr(discovered, "candidates", []) or []):
                        candidate_url = (
                            candidate.get("url", "") if isinstance(candidate, dict)
                            else getattr(candidate, "url", "")
                        )
                        candidate_key = (
                            candidate.get("canonical_url") or candidate_url
                            if isinstance(candidate, dict)
                            else getattr(candidate, "canonical_url", None) or candidate_url
                        )
                        if candidate_url and candidate_key not in seen_candidates:
                            seen_candidates.add(candidate_key)
                            candidates.append(candidate)
                    query_errors.extend(list(getattr(discovered, "errors", []) or []))
                    if getattr(discovered, "status", "completed") == "partial":
                        discovery_status = "partial"
                except Exception as error:
                    query_errors.append({
                        "method": "public_html_search",
                        "code": str(getattr(error, "code", type(error).__name__)),
                        "message": "A planned research query could not be completed.",
                    })
                if time.monotonic() >= deadline:
                    break
            discovery_errors = query_errors
            if discovery_errors and candidates:
                discovery_status = "partial"
            elif not candidates and discovery_errors:
                discovery_status = "failed"

        if mode == "official_sources":
            candidates = [
                item for item in candidates
                if _is_official_url(item.get("url", "") if isinstance(item, dict) else getattr(item, "url", ""))
            ]
            if not candidates:
                limitations.append("No matching official-domain results were returned. General websites were not relabelled as official.")

        records = []
        budget_exhausted = time.monotonic() >= deadline
        for candidate in candidates[:source_limit]:
            if isinstance(candidate, dict):
                url = candidate.get("url", "")
                canonical = candidate.get("canonical_url") or url
                title, snippet = candidate.get("title"), candidate.get("snippet")
                source_type = candidate.get("source_type", "webpage")
                discovery_method = candidate.get("discovery_method", "public_html_search")
                discovered_at = candidate.get("discovered_at", now)
                published_at = candidate.get("published_at")
            else:
                url = getattr(candidate, "url", "")
                canonical = getattr(candidate, "canonical_url", None) or url
                title, snippet = getattr(candidate, "title", None), getattr(candidate, "snippet", None)
                source_type = getattr(candidate, "source_type", "webpage")
                discovery_method = getattr(candidate, "discovery_method", "public_html_search")
                discovered_at = getattr(candidate, "discovered_at", now)
                published_at = getattr(candidate, "published_at", None)
            if not isinstance(url, str) or not url.startswith(("http://", "https://")):
                limitations.append("An invalid discovery candidate was skipped.")
                continue
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    budget_exhausted = True
                    raise TimeoutError("Research retrieval budget exhausted.")
                page = reader(
                    url, timeout=min(4.0, max(0.1, remaining)),
                    max_bytes=1_048_576, max_redirects=3,
                )
                final_url = page.get("final_url") or page.get("url") or url
                records.append({
                    "url": final_url,
                    "requested_url": page.get("requested_url") or url,
                    "final_url": final_url,
                    "canonical_url": page.get("canonical_url") or canonical,
                    "title": page.get("title") or title,
                    "publisher": page.get("publisher"),
                    "published_at": page.get("published_at") or published_at,
                    "updated_at": page.get("updated_at"),
                    "retrieved_at": now,
                    "source_type": source_type,
                    "discovery_method": discovery_method,
                    "discovered_at": discovered_at,
                    "snippet": snippet,
                    "description": page.get("description"),
                    "author": page.get("author"),
                    "status_code": page.get("status_code"),
                    "content_type": page.get("content_type"),
                    "bytes_read": page.get("bytes_read"),
                    "redirect_count": page.get("redirect_count"),
                    "rendering_status": page.get("rendering_status"),
                    "retrieval_status": "retrieved",
                    "text": page.get("text", ""),
                    "headings": page.get("headings", []),
                })
            except Exception as error:
                if source_type in {"scholarly_metadata", "arxiv_preprint"} and isinstance(snippet, str) and snippet.strip():
                    # An abstract supplied by the scholarly index is usable as
                    # limited evidence, but must never be represented as a full-text read.
                    records.append({
                        "url": url,
                        "requested_url": url,
                        "final_url": url,
                        "canonical_url": canonical,
                        "title": title,
                        "published_at": published_at,
                        "retrieved_at": now,
                        "source_type": source_type,
                        "discovery_method": discovery_method,
                        "discovered_at": discovered_at,
                        "snippet": snippet,
                        "content_type": "application/vnd.neha.scholarly-abstract",
                        "bytes_read": len(snippet.encode("utf-8")),
                        "redirect_count": 0,
                        "rendering_status": "metadata_abstract",
                        "retrieval_status": "partial",
                        "text": snippet,
                    })
                    limitations.append("A scholarly abstract/metadata record was used because the landing page was unreadable; the full paper was not retrieved.")
                else:
                    records.append(self._failed_record(url, candidate, error, now))
                    limitations.append("A candidate page could not be read; it remains visible as failed and cannot support citations.")
                if isinstance(error, TimeoutError) and "budget exhausted" in str(error).lower():
                    budget_exhausted = True
            if budget_exhausted:
                break

        if budget_exhausted:
            limitations.append("The total research retrieval time budget was exhausted; remaining sources were not fetched.")
        if discovery_errors:
            limitations.append("One or more public discovery methods failed; results may be partial.")
        if mode == "deep" and len(records) < 3:
            limitations.append("Deep research was limited by the number of accessible sources; missing sources were not invented.")

        try:
            from .research_intelligence import ResearchLimits, analyse_research
            from .research_reporting import build_research_report
        except ImportError:
            from research_intelligence import ResearchLimits, analyse_research
            from research_reporting import build_research_report
        limits = ResearchLimits(
            max_subquestions=8 if mode == "deep" else 3,
            max_sources=max(1, min(8, source_limit)),
            max_passages_per_source=20,
            max_passage_chars=1600,
            max_claims=80,
            max_evidence_chars=16000,
        )
        analysis = analyse_research(
            question, records, proposed_subquestions=research_plan.subquestions,
            limits=limits, retrieved_at=now,
        )
        analysis.limitations.extend(list(research_plan.limitations))
        analysis.limitations.extend(limitations)
        built = build_research_report(question, analysis)
        report = built["report"]
        readable = sum(
            1 for source in report["sources"]
            if source.get("retrieval_status") in {"retrieved", "partial"}
        )
        has_metadata_only = any(
            source.get("rendering_status") == "metadata_abstract"
            for source in report["sources"]
        )
        if readable == 0:
            status = "failed"
        elif discovery_errors or readable < len(records) or discovery_status == "partial" or has_metadata_only:
            status = "partial"
        else:
            status = "completed"

        findings = report.get("findings", [])
        if status == "failed":
            reply = "I couldn't retrieve readable public sources for this request. No source-backed answer is available."
        elif findings:
            lines = [
                f"Research {status}: I reviewed {readable} readable public source(s) or scholarly abstracts in {mode.replace('_', ' ')} mode.",
                "These are evidence-linked candidate findings, not guarantees of truth:",
            ]
            for index, finding in enumerate(findings[:5], start=1):
                domains = sorted({
                    citation.get("domain") for citation in finding.get("citations", [])
                    if citation.get("domain")
                })
                suffix = " [" + ", ".join(domains[:3]) + "]" if domains else " [no validated citation]"
                lines.append(f"{index}. {finding.get('text', '')}{suffix}")
            reply = "\n".join(lines)
        else:
            reply = (
                f"Research {status}: I retrieved {readable} readable source(s), "
                "but no candidate finding passed evidence-link validation. Review the source list and limitations."
            )
        return {
            "reply": reply,
            "research": {
                "status": status,
                "mode": mode,
                "plan": research_plan.to_dict(),
                "refresh_required": intent["refresh_required"],
                "summary": report.get("summary"),
                "generated_at": report.get("generated_at"),
                "sources": report.get("sources", []),
                "findings": findings,
                "limitations": report.get("limitations", []),
                "unresolved_questions": report.get("unresolved_questions", []),
                "markdown": built.get("markdown", ""),
                "storage": "not_enabled",
            },
        }
