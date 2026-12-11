"""Structured Markdown/JSON reports with evidence-grounded citations."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
import re
from urllib.parse import quote, urlsplit

from research_intelligence import claim_is_supported_by_passage


def _safe_url(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 4096:
        return None
    try:
        parts = urlsplit(value)
        port = parts.port
        if (
            parts.scheme.lower() not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or (port is not None and not 1 <= port <= 65535)
            or any(char.isspace() or ord(char) < 32 for char in value)
        ):
            return None
        return quote(value, safe=":/?&=%#@;,+!$*-")
    except ValueError:
        return None


def _md_escape(value: Any) -> str:
    text = str(value)
    for char in ("\\", chr(96), "*", "_", "{", "}", "[", "]", "<", ">", "(", ")", "#", "+", ".", "!", "|"):
        text = text.replace(char, "\\" + char)
    return text


class ResearchReportingError(ValueError):
    """Invalid report input."""


def _as_dict(value: Any) -> dict[str, Any]:
    if hasattr(value, "to_dict"):
        value = value.to_dict()
    if not isinstance(value, dict):
        raise ResearchReportingError("Research analysis must be an object.")
    return value


def build_research_report(
    question: str,
    analysis: Any,
    *,
    summary: str | None = None,
    unresolved_questions: list[str] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build a report; every citation is derived from validated passage IDs.

    A caller-supplied summary is labelled as a draft interpretation. It is not
    treated as independently verified evidence.
    """
    if not isinstance(question, str) or not question.strip() or len(question.strip()) > 4000:
        raise ResearchReportingError("Question must contain 1–4000 characters.")
    if summary is not None and not isinstance(summary, str):
        raise ResearchReportingError("Summary must be text.")
    if generated_at is not None and (
        not isinstance(generated_at, str) or not generated_at.strip() or len(generated_at) > 64
    ):
        raise ResearchReportingError("Generated timestamp is invalid.")
    data = _as_dict(analysis)
    sources = data.get("sources", [])
    passages = data.get("passages", [])
    claims = data.get("claims", [])
    assessments = data.get("assessments", [])
    limitations = data.get("limitations", [])
    if not all(isinstance(value, list) for value in (sources, passages, claims, assessments, limitations)):
        raise ResearchReportingError("Research analysis contains invalid collections.")
    if any(len(value) > limit for value, limit in (
        (sources, 8), (passages, 640), (claims, 500), (assessments, 500), (limitations, 1000)
    )):
        raise ResearchReportingError("Research analysis exceeds report collection limits.")

    def safe_source(item: Any) -> dict[str, Any] | None:
        if not isinstance(item, dict):
            return None
        source_id = item.get("source_id")
        url = item.get("url") or item.get("final_url") or item.get("canonical_url")
        safe_url = _safe_url(url)
        if not isinstance(source_id, str) or not source_id or not safe_url:
            return None
        try:
            host = (urlsplit(url).hostname or "").lower().rstrip(".")
        except ValueError:
            return None
        declared_domain = item.get("domain")
        if declared_domain and (
            not isinstance(declared_domain, str)
            or declared_domain.lower().rstrip(".") != host
        ):
            return None
        clean = dict(item)
        clean["url"] = safe_url
        clean["domain"] = host
        return clean

    source_by_id: dict[str, dict[str, Any]] = {}
    ambiguous_sources: set[str] = set()
    for item in sources:
        clean = safe_source(item)
        if clean is None:
            continue
        source_id = clean["source_id"]
        if source_id in source_by_id:
            ambiguous_sources.add(source_id)
        else:
            source_by_id[source_id] = clean
    for source_id in ambiguous_sources:
        source_by_id.pop(source_id, None)

    passage_by_id: dict[str, dict[str, Any]] = {}
    ambiguous_passages: set[str] = set()
    for item in passages:
        if not isinstance(item, dict):
            continue
        passage_id = item.get("passage_id")
        source_id = item.get("source_id")
        text = item.get("text")
        locator = item.get("locator")
        if (
            not isinstance(passage_id, str) or not passage_id
            or not isinstance(source_id, str) or source_id not in source_by_id
            or (
                isinstance(source_by_id.get(source_id, {}).get("retrieval_status"), str)
                and source_by_id[source_id]["retrieval_status"] in {"failed", "blocked", "unsupported"}
            )
            or not isinstance(text, str) or not text.strip() or len(text) > 4000
            or not isinstance(locator, str) or not locator.strip() or len(locator) > 300
            or isinstance(item.get("start_offset"), bool)
            or not isinstance(item.get("start_offset"), int)
            or isinstance(item.get("end_offset"), bool)
            or not isinstance(item.get("end_offset"), int)
            or item["start_offset"] < 0
            or item["end_offset"] < item["start_offset"]
            or item["end_offset"] - item["start_offset"] != len(text)
        ):
            continue
        if passage_id in passage_by_id:
            ambiguous_passages.add(passage_id)
        else:
            passage_by_id[passage_id] = item
    for passage_id in ambiguous_passages:
        passage_by_id.pop(passage_id, None)

    claim_ids = {
        item.get("claim_id") for item in claims
        if isinstance(item, dict) and isinstance(item.get("claim_id"), str)
    }
    assessment_by_claim: dict[str, dict[str, Any]] = {}
    ambiguous_assessments: set[str] = set()
    for item in assessments:
        if not isinstance(item, dict) or not isinstance(item.get("claim_id"), str):
            continue
        claim_id = item["claim_id"]
        if claim_id in assessment_by_claim:
            ambiguous_assessments.add(claim_id)
        else:
            assessment_by_claim[claim_id] = item
    for claim_id in ambiguous_assessments:
        assessment_by_claim.pop(claim_id, None)

    findings = []
    seen_claim_ids: set[str] = set()
    for claim in claims[:500]:
        if (
            not isinstance(claim, dict)
            or not isinstance(claim.get("claim_id"), str)
            or not isinstance(claim.get("text"), str)
            or not claim["text"].strip()
            or len(claim["text"]) > 700
        ):
            continue
        claim_id = claim["claim_id"]
        if claim_id in seen_claim_ids:
            continue
        seen_claim_ids.add(claim_id)
        passage_ids = claim.get("evidence_passage_ids", [])
        if not isinstance(passage_ids, (list, tuple)):
            passage_ids = []
        citations = []
        seen_passages = set()
        rejected_count = 0
        for passage_id in passage_ids[:80]:
            passage = passage_by_id.get(passage_id) if isinstance(passage_id, str) else None
            if passage is None:
                rejected_count += 1
                continue
            source = source_by_id.get(passage.get("source_id"))
            if source is None or not claim_is_supported_by_passage(claim["text"], passage["text"]):
                rejected_count += 1
                continue
            if passage_id in seen_passages:
                continue
            seen_passages.add(passage_id)
            citations.append({
                "passage_id": passage_id,
                "source_id": source["source_id"],
                "title": source.get("title") or source.get("domain") or "Untitled source",
                "domain": source.get("domain"),
                "url": source.get("url"),
                "locator": passage.get("locator"),
                "quote": passage.get("text"),
            })
        assessment = assessment_by_claim.get(claim_id, {})
        citation_domains = {item["domain"] for item in citations if item.get("domain")}
        if citations:
            conflicting_ids = assessment.get("conflicting_claim_ids", [])
            if (
                assessment.get("status") == "conflicting_evidence"
                and isinstance(conflicting_ids, (list, tuple))
                and 0 < len(conflicting_ids) <= 500
                and all(isinstance(item, str) and item in claim_ids for item in conflicting_ids)
            ):
                assessment_status = "conflicting_evidence"
            elif len(citation_domains) >= 2:
                assessment_status = "multiple_source_support"
            else:
                assessment_status = "single_source_support"
        else:
            assessment_status = "unsupported"
        findings.append({
            "claim_id": claim_id,
            "text": claim["text"],
            "statement_type": claim.get("statement_type", "source_statement"),
            "assessment": assessment_status,
            "assessment_explanation": (
                assessment.get("explanation", "")[:1000]
                if isinstance(assessment.get("explanation"), str) else ""
            ),
            "citations": citations,
            "rejected_citation_count": rejected_count,
            "citation_status": (
                "no_validated_citation" if not citations
                else "partially_cited" if rejected_count
                else "cited"
            ),
        })
    clean_limitations = [
        item.strip()[:1000] for item in limitations[:100]
        if isinstance(item, str) and item.strip()
    ]
    clean_unresolved = []
    if unresolved_questions is not None:
        if not isinstance(unresolved_questions, list):
            raise ResearchReportingError("Unresolved questions must be a list.")
        clean_unresolved = [
            item.strip()[:1000] for item in unresolved_questions[:50]
            if isinstance(item, str) and item.strip()
        ]
    if not findings:
        clean_limitations.append("No validated claim findings were available for this report.")
    report_summary = summary.strip()[:5000] if isinstance(summary, str) and summary.strip() else (
        f"Research produced {len(findings)} candidate findings from {len(source_by_id)} retrieved sources. "
        "Review each finding's support label and cited source before relying on it."
    )
    timestamp = generated_at or datetime.now(timezone.utc).isoformat()
    report = {
        "schema_version": 1,
        "question": question.strip(),
        "generated_at": timestamp,
        "summary": report_summary,
        "summary_type": "caller_supplied_draft" if summary else "deterministic_status_summary",
        "findings": findings,
        "sources": [
            {
                "source_id": item.get("source_id"),
                "title": item.get("title"),
                "publisher": item.get("publisher"),
                "domain": item.get("domain"),
                "url": item.get("url"),
                "requested_url": _safe_url(item.get("requested_url")),
                "final_url": _safe_url(item.get("final_url")),
                "canonical_url": _safe_url(item.get("canonical_url")),
                "published_at": item.get("published_at"),
                "updated_at": item.get("updated_at"),
                "retrieved_at": item.get("retrieved_at"),
                "retrieval_status": item.get("retrieval_status"),
                "source_kind": item.get("source_kind"),
                "source_type": item.get("source_type"),
                "discovery_method": item.get("discovery_method"),
                "http_status": item.get("http_status"),
                "content_type": item.get("content_type"),
                "bytes_read": item.get("bytes_read"),
                "redirect_count": item.get("redirect_count"),
                "rendering_status": item.get("rendering_status"),
                "retrieval_error": item.get("retrieval_error"),
            }
            for item in source_by_id.values()
        ],
        "unresolved_questions": clean_unresolved,
        "limitations": clean_limitations,
    }
    lines = [
        "# Research report",
        "",
        f"**Question:** {_md_escape(question.strip())}",
        f"**Generated:** {timestamp}",
        "",
        "## Summary",
        "",
        _md_escape(report_summary),
        "",
        "## Findings",
        "",
    ]
    for index, finding in enumerate(findings, start=1):
        lines.append(f"{index}. **{_md_escape(finding['text'])}**")
        lines.append(f"   - Evidence assessment: {finding['assessment']}")
        if finding["assessment_explanation"]:
            lines.append(f"   - Assessment note: {_md_escape(finding['assessment_explanation'])}")
        if finding["citations"]:
            for citation in finding["citations"]:
                title = citation["title"]
                url = citation.get("url")
                locator = _md_escape(citation.get("locator") or "location not specified")
                domain = _md_escape(citation.get("domain") or "domain unknown")
                safe_title = _md_escape(title)
                if url:
                    lines.append(f"   - Citation: [{safe_title}](<{url}>) — {domain}; {locator}.")
                else:
                    lines.append(f"   - Citation: {safe_title} — {domain}; {locator} (URL unavailable).")
        else:
            lines.append("   - Citation: No validated source passage is linked to this finding.")
    lines.extend(["", "## Sources", ""])
    for source in report["sources"]:
        title = _md_escape(source.get("title") or source.get("domain") or "Untitled source")
        url = source.get("url")
        domain = _md_escape(source.get("domain") or "domain unknown")
        published = _md_escape(source.get("published_at") or "unknown")
        updated = _md_escape(source.get("updated_at") or "unknown")
        if url:
            lines.append(f"- [{title}](<{url}>) — {domain}; published: {published}; updated: {updated}.")
        else:
            lines.append(f"- {title} — {domain}; published: {published}; updated: {updated}.")
    lines.extend(["", "## Unresolved questions", ""])
    lines.extend([f"- {_md_escape(item)}" for item in clean_unresolved] or ["- None recorded."])
    lines.extend(["", "## Limitations", ""])
    lines.extend([f"- {_md_escape(item)}" for item in clean_limitations] or ["- No additional limitations recorded."])
    lines.extend([
        "",
        "## Interpretation warning",
        "",
        "Candidate statements and support labels are not guarantees of truth. "
        "Check the linked source passages and consider source independence, date, and context.",
    ])
    return {"report": report, "markdown": "\n".join(lines) + "\n"}
