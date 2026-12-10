"""Structured Markdown/JSON reports with evidence-grounded citations."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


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
    data = _as_dict(analysis)
    sources = data.get("sources", [])
    passages = data.get("passages", [])
    claims = data.get("claims", [])
    assessments = data.get("assessments", [])
    limitations = data.get("limitations", [])
    if not all(isinstance(value, list) for value in (sources, passages, claims, assessments, limitations)):
        raise ResearchReportingError("Research analysis contains invalid collections.")
    source_by_id = {
        item.get("source_id"): item for item in sources
        if isinstance(item, dict) and isinstance(item.get("source_id"), str)
    }
    passage_by_id = {
        item.get("passage_id"): item for item in passages
        if isinstance(item, dict) and isinstance(item.get("passage_id"), str)
    }
    assessment_by_claim = {
        item.get("claim_id"): item for item in assessments
        if isinstance(item, dict) and isinstance(item.get("claim_id"), str)
    }
    findings = []
    for claim in claims[:500]:
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str):
            continue
        passage_ids = claim.get("evidence_passage_ids", [])
        if not isinstance(passage_ids, (list, tuple)):
            passage_ids = []
        citations = []
        seen = set()
        for passage_id in passage_ids:
            passage = passage_by_id.get(passage_id)
            if not passage:
                continue
            source = source_by_id.get(passage.get("source_id"))
            if not source:
                continue
            key = (passage_id, source.get("source_id"))
            if key in seen:
                continue
            seen.add(key)
            citations.append({
                "passage_id": passage_id,
                "source_id": source.get("source_id"),
                "title": source.get("title") or source.get("domain") or "Untitled source",
                "domain": source.get("domain"),
                "url": source.get("url"),
                "locator": passage.get("locator"),
                "quote": passage.get("text"),
            })
        assessment = assessment_by_claim.get(claim.get("claim_id"), {})
        findings.append({
            "claim_id": claim.get("claim_id"),
            "text": claim["text"],
            "statement_type": claim.get("statement_type", "source_statement"),
            "assessment": assessment.get("status", "unsupported"),
            "assessment_explanation": assessment.get("explanation", ""),
            "citations": citations,
            "citation_status": "cited" if citations else "no_validated_citation",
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
                "published_at": item.get("published_at"),
                "updated_at": item.get("updated_at"),
                "retrieved_at": item.get("retrieved_at"),
            }
            for item in source_by_id.values()
        ],
        "unresolved_questions": clean_unresolved,
        "limitations": clean_limitations,
    }
    lines = [
        "# Research report",
        "",
        f"**Question:** {question.strip()}",
        f"**Generated:** {timestamp}",
        "",
        "## Summary",
        "",
        report_summary,
        "",
        "## Findings",
        "",
    ]
    for index, finding in enumerate(findings, start=1):
        lines.append(f"{index}. **{finding['text']}**")
        lines.append(f"   - Evidence assessment: {finding['assessment']}")
        if finding["assessment_explanation"]:
            lines.append(f"   - Assessment note: {finding['assessment_explanation']}")
        if finding["citations"]:
            for citation in finding["citations"]:
                title = citation["title"]
                url = citation.get("url") or ""
                locator = citation.get("locator") or "location not specified"
                domain = citation.get("domain") or "domain unknown"
                lines.append(f"   - Citation: [{title}]({url}) — {domain}; {locator}.")
        else:
            lines.append("   - Citation: No validated source passage is linked to this finding.")
    lines.extend(["", "## Sources", ""])
    for source in report["sources"]:
        title = source.get("title") or source.get("domain") or "Untitled source"
        url = source.get("url") or ""
        lines.append(f"- [{title}]({url}) — {source.get('domain') or 'domain unknown'}; "
                     f"published: {source.get('published_at') or 'unknown'}; "
                     f"updated: {source.get('updated_at') or 'unknown'}.")
    lines.extend(["", "## Unresolved questions", ""])
    lines.extend([f"- {item}" for item in clean_unresolved] or ["- None recorded."])
    lines.extend(["", "## Limitations", ""])
    lines.extend([f"- {item}" for item in clean_limitations] or ["- No additional limitations recorded."])
    lines.extend([
        "",
        "## Interpretation warning",
        "",
        "Candidate statements and support labels are not guarantees of truth. "
        "Check the linked source passages and consider source independence, date, and context.",
    ])
    return {"report": report, "markdown": "\n".join(lines) + "\n"}
