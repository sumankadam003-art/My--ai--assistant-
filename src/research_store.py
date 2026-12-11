"""Owner-scoped Supabase persistence for research investigations.

Research records are deliberately separate from personal memories. This module
uses the backend service-role credential only and never exposes it to clients.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import uuid
from urllib.parse import urlsplit
from typing import Any

import httpx

try:
    from . import cloud_memory
except ImportError:
    import cloud_memory


TABLE = "neha_research_records"
MAX_RECORD_BYTES = 512_000
MAX_REPORT_CHARS = 100_000
MAX_PAGE_SIZE = 100
MAX_OFFSET = 10_000
ALLOWED_MODES = frozenset({"quick", "deep", "current", "official_sources", "user_url"})
ALLOWED_STATUSES = frozenset({"completed", "partial", "failed"})
PAYLOAD_KEYS = frozenset({
    "sources", "passages", "claims", "assessments", "relevance",
    "rejected_claims", "subquestions", "limitations", "conclusions",
})


class ResearchStoreError(RuntimeError):
    """Stable, caller-safe storage error."""

    def __init__(self, message: str, code: str):
        super().__init__(message)
        self.code = code


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _is_uuid(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    try:
        uuid.UUID(value)
        return True
    except (ValueError, TypeError, AttributeError):
        return False


def _bounded_json(value: Any, *, maximum: int, label: str) -> Any:
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > maximum:
            raise ResearchStoreError(f"{label} exceeds the allowed size.", "record_too_large")
        return json.loads(encoded)
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ResearchStoreError):
            raise
        raise ResearchStoreError(f"{label} must contain JSON-compatible data.", "invalid_record") from None


class ResearchStore:
    """A narrow REST client for the dedicated research table.

    The configured cloud owner ID must be a UUID and must match every operation.
    The authenticated API layer is expected to verify the local owner session
    before passing this configured ID to the store.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        service_role_key: str | None = None,
        configured_owner_id: str | None = None,
        timeout: float = 10.0,
    ):
        self.base_url = (
            cloud_memory.SUPABASE_URL if base_url is None else base_url
        ).rstrip("/")
        self.service_role_key = (
            cloud_memory.SUPABASE_SERVICE_ROLE_KEY
            if service_role_key is None else service_role_key
        )
        self.configured_owner_id = (
            cloud_memory.NEHA_CLOUD_OWNER_ID
            if configured_owner_id is None else configured_owner_id
        )
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or not 1 <= timeout <= 30:
            raise ResearchStoreError("Timeout must be between 1 and 30 seconds.", "invalid_configuration")
        self.timeout = float(timeout)

    def is_configured(self) -> bool:
        return bool(
            self.base_url
            and self.service_role_key
            and _is_uuid(self.configured_owner_id)
        )

    def _authorize_owner(self, owner_id: Any) -> str:
        if not self.is_configured():
            raise ResearchStoreError("Research cloud storage is not configured.", "not_configured")
        if (
            not _is_uuid(owner_id)
            or owner_id != self.configured_owner_id
        ):
            raise ResearchStoreError("Research storage access is not authorized.", "owner_mismatch")
        return owner_id

    def _headers(self, *, prefer: str | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.service_role_key,
            "Authorization": f"Bearer {self.service_role_key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        return headers

    def _request(
        self,
        method: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        prefer: str | None = None,
    ) -> Any:
        try:
            response = httpx.request(
                method,
                f"{self.base_url}/rest/v1/{TABLE}",
                headers=self._headers(prefer=prefer),
                params=params,
                json=body,
                timeout=self.timeout,
            )
        except httpx.HTTPError:
            raise ResearchStoreError("Research storage could not be reached.", "network_error") from None
        if response.status_code not in (200, 201, 204):
            # Do not return raw server bodies; they can contain schema or service details.
            raise ResearchStoreError(
                f"Research storage rejected the request (HTTP {response.status_code}).",
                "storage_rejected",
            )
        if response.status_code == 204:
            return []
        try:
            data = response.json()
        except (ValueError, TypeError):
            raise ResearchStoreError("Research storage returned an invalid response.", "invalid_response") from None
        if not isinstance(data, list):
            raise ResearchStoreError("Research storage returned an invalid response.", "invalid_response")
        return data

    @staticmethod
    def _validate_payload(payload: Any) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ResearchStoreError("Research payload must be an object.", "invalid_record")
        unknown = set(payload) - PAYLOAD_KEYS
        if unknown:
            raise ResearchStoreError("Research payload contains unsupported fields.", "invalid_record")
        clean = _bounded_json(payload, maximum=MAX_RECORD_BYTES, label="Research payload")
        schemas = {
            "sources": (8, {
                "source_id", "url", "canonical_url", "title", "publisher", "domain",
                "published_at", "updated_at", "retrieved_at", "content_hash",
                "source_kind", "retrieval_status", "is_primary_source",
                "requested_url", "final_url", "source_type", "discovery_method",
                "discovered_at", "snippet", "description", "author", "http_status",
                "content_type", "bytes_read", "redirect_count", "rendering_status",
                "retrieval_error", "relevance_score",
            }),
            "passages": (640, {
                "passage_id", "source_id", "text", "locator", "start_offset", "end_offset",
            }),
            "claims": (500, {
                "claim_id", "text", "evidence_passage_ids", "extraction_method", "statement_type",
            }),
            "assessments": (500, {
                "claim_id", "status", "supporting_source_ids", "supporting_domains",
                "conflicting_claim_ids", "explanation",
            }),
            "relevance": (8, {
                "source_id", "matched_terms", "query_terms", "coverage_ratio", "label",
            }),
            "rejected_claims": (500, {"claim", "reason"}),
        }
        for key, (maximum, allowed_fields) in schemas.items():
            if key not in clean:
                continue
            items = clean[key]
            if not isinstance(items, list) or len(items) > maximum:
                raise ResearchStoreError(f"Research {key} exceeds its allowed count.", "invalid_record")
            for item in items:
                if not isinstance(item, dict) or set(item) - allowed_fields:
                    raise ResearchStoreError(f"Research {key} contains unsupported fields.", "invalid_record")
        for source in clean.get("sources", []):
            if not isinstance(source.get("source_id"), str) or not source["source_id"] or len(source["source_id"]) > 64:
                raise ResearchStoreError("Research source identity is invalid.", "invalid_record")
            for field_name in ("url", "canonical_url", "requested_url", "final_url"):
                value = source.get(field_name)
                if value is None and field_name in {"requested_url", "final_url"}:
                    continue
                if not isinstance(value, str) or len(value) > 4096:
                    raise ResearchStoreError("Research source URL metadata is invalid.", "invalid_record")
                try:
                    parts = urlsplit(value)
                    port = parts.port
                    valid_url = (
                        parts.scheme.lower() in {"http", "https"}
                        and bool(parts.hostname)
                        and parts.username is None and parts.password is None
                        and (port is None or 1 <= port <= 65535)
                        and not any(char.isspace() or ord(char) < 32 for char in value)
                    )
                except ValueError:
                    valid_url = False
                if not valid_url:
                    raise ResearchStoreError("Research source URL metadata is invalid.", "invalid_record")
            string_limits = {
                "title": 500, "publisher": 300, "domain": 253,
                "published_at": 100, "updated_at": 100, "retrieved_at": 100,
                "content_hash": 64, "source_kind": 64, "source_type": 64,
                "discovery_method": 80, "discovered_at": 100, "snippet": 1200,
                "description": 1200, "author": 300, "content_type": 200,
                "rendering_status": 64, "retrieval_error": 64,
            }
            for field_name, maximum in string_limits.items():
                value = source.get(field_name)
                if value is not None and (
                    not isinstance(value, str) or len(value) > maximum
                ):
                    raise ResearchStoreError("Research source metadata exceeds its allowed type or length.", "invalid_record")
            retrieval_status = source.get("retrieval_status", "retrieved")
            if not isinstance(retrieval_status, str) or retrieval_status not in {
                "retrieved", "partial", "failed", "blocked", "unsupported"
            }:
                raise ResearchStoreError("Research source retrieval status is invalid.", "invalid_record")
            if "is_primary_source" in source and source["is_primary_source"] is not None and not isinstance(source["is_primary_source"], bool):
                raise ResearchStoreError("Research primary-source flag is invalid.", "invalid_record")
            for field_name, maximum in (("http_status", 599), ("bytes_read", 5 * 1024 * 1024), ("redirect_count", 10)):
                value = source.get(field_name)
                if value is not None and (
                    isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum
                ):
                    raise ResearchStoreError("Research source retrieval counts are invalid.", "invalid_record")
            score = source.get("relevance_score")
            if score is not None and (
                isinstance(score, bool) or not isinstance(score, (int, float))
                or not math.isfinite(score) or not -1_000_000 <= score <= 1_000_000
            ):
                raise ResearchStoreError("Research source relevance metadata is invalid.", "invalid_record")

        for key, maximum in (("subquestions", 8), ("limitations", 100), ("conclusions", 100)):
            if key not in clean:
                continue
            items = clean[key]
            if (
                not isinstance(items, list) or len(items) > maximum
                or any(not isinstance(item, str) or len(item) > 2000 for item in items)
            ):
                raise ResearchStoreError(f"Research {key} exceeds its allowed count or text length.", "invalid_record")
        return clean

    def save_investigation(
        self,
        owner_id: str,
        *,
        question: str,
        payload: dict[str, Any],
        mode: str = "quick",
        status: str = "completed",
        report_json: dict[str, Any] | None = None,
        report_markdown: str | None = None,
        record_id: str | None = None,
        created_at: str | None = None,
    ) -> dict[str, Any]:
        owner_id = self._authorize_owner(owner_id)
        if not isinstance(question, str) or not question.strip() or len(question.strip()) > 4000:
            raise ResearchStoreError("Question must contain 1–4000 characters.", "invalid_record")
        if (
            not isinstance(mode, str) or mode not in ALLOWED_MODES
            or not isinstance(status, str) or status not in ALLOWED_STATUSES
        ):
            raise ResearchStoreError("Research mode or status is invalid.", "invalid_record")
        if record_id is None:
            record_id = str(uuid.uuid4())
        if not _is_uuid(record_id):
            raise ResearchStoreError("Research record ID must be a UUID.", "invalid_record")
        clean_payload = self._validate_payload(payload)
        clean_report = None
        if report_json is not None:
            clean_report = _bounded_json(report_json, maximum=MAX_REPORT_CHARS * 4, label="Report JSON")
            if not isinstance(clean_report, dict):
                raise ResearchStoreError("Report JSON must be an object.", "invalid_record")
        if report_markdown is not None and (
            not isinstance(report_markdown, str) or len(report_markdown) > MAX_REPORT_CHARS
        ):
            raise ResearchStoreError("Report Markdown exceeds the allowed size.", "invalid_record")
        timestamp = created_at or _utc_now()
        if not isinstance(timestamp, str) or len(timestamp) > 64:
            raise ResearchStoreError("Created timestamp is invalid.", "invalid_record")
        body = {
            "id": record_id,
            "user_id": owner_id,
            "question": question.strip(),
            "mode": mode,
            "status": status,
            "created_at": timestamp,
            "updated_at": _utc_now(),
            "payload": clean_payload,
            "report_json": clean_report,
            "report_markdown": report_markdown,
        }
        _bounded_json(body, maximum=MAX_RECORD_BYTES, label="Research record")
        rows = self._request(
            "POST",
            params={"select": "id,user_id,question,mode,status,created_at,updated_at"},
            body=body,
            prefer="return=representation",
        )
        if len(rows) != 1 or not isinstance(rows[0], dict) or rows[0].get("id") != record_id:
            raise ResearchStoreError("Research record was not confirmed as saved.", "save_unconfirmed")
        return dict(rows[0])

    def list_investigations(
        self, owner_id: str, *, limit: int = 20, offset: int = 0
    ) -> list[dict[str, Any]]:
        owner_id = self._authorize_owner(owner_id)
        if type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
            raise ResearchStoreError("Limit must be between 1 and 100.", "invalid_pagination")
        if type(offset) is not int or not 0 <= offset <= MAX_OFFSET:
            raise ResearchStoreError("Offset must be between 0 and 10000.", "invalid_pagination")
        rows = self._request(
            "GET",
            params={
                "select": "id,question,mode,status,created_at,updated_at",
                "user_id": f"eq.{owner_id}",
                "order": "created_at.desc",
                "limit": limit,
                "offset": offset,
            },
        )
        if any(not isinstance(item, dict) for item in rows):
            raise ResearchStoreError("Research storage returned malformed records.", "invalid_response")
        return [dict(item) for item in rows]

    def get_investigation(self, owner_id: str, record_id: str) -> dict[str, Any] | None:
        owner_id = self._authorize_owner(owner_id)
        if not _is_uuid(record_id):
            raise ResearchStoreError("Research record ID must be a UUID.", "invalid_record")
        rows = self._request(
            "GET",
            params={
                "select": "id,user_id,question,mode,status,created_at,updated_at,payload,report_json,report_markdown",
                "user_id": f"eq.{owner_id}",
                "id": f"eq.{record_id}",
                "limit": 1,
            },
        )
        if not rows:
            return None
        if len(rows) != 1 or not isinstance(rows[0], dict) or rows[0].get("user_id") != owner_id:
            raise ResearchStoreError("Research storage returned an invalid record.", "invalid_response")
        return dict(rows[0])

    def delete_investigation(self, owner_id: str, record_id: str) -> bool:
        owner_id = self._authorize_owner(owner_id)
        if not _is_uuid(record_id):
            raise ResearchStoreError("Research record ID must be a UUID.", "invalid_record")
        rows = self._request(
            "DELETE",
            params={"user_id": f"eq.{owner_id}", "id": f"eq.{record_id}", "select": "id"},
            prefer="return=representation",
        )
        return any(isinstance(item, dict) and item.get("id") == record_id for item in rows)

    def delete_all_investigations(self, owner_id: str) -> int:
        owner_id = self._authorize_owner(owner_id)
        rows = self._request(
            "DELETE",
            params={"user_id": f"eq.{owner_id}", "select": "id"},
            prefer="return=representation",
        )
        return sum(1 for item in rows if isinstance(item, dict) and _is_uuid(item.get("id")))


_default_store = ResearchStore()


def save_investigation(owner_id: str, **kwargs: Any) -> dict[str, Any]:
    return _default_store.save_investigation(owner_id, **kwargs)


def list_investigations(owner_id: str, **kwargs: Any) -> list[dict[str, Any]]:
    return _default_store.list_investigations(owner_id, **kwargs)


def get_investigation(owner_id: str, record_id: str) -> dict[str, Any] | None:
    return _default_store.get_investigation(owner_id, record_id)


def delete_investigation(owner_id: str, record_id: str) -> bool:
    return _default_store.delete_investigation(owner_id, record_id)


def delete_all_investigations(owner_id: str) -> int:
    return _default_store.delete_all_investigations(owner_id)
