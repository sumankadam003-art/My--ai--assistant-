"""Read-only repair proposal engine.

This first implementation prepares reviewable repair proposals and records the
content fingerprints of affected files. It deliberately does not write files,
apply patches, invoke a shell, install dependencies, restart services, or run
tests. Execution is a separate, later integration step.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from typing import Mapping, Tuple

try:
    from .risk_assessment import assess_repair_risk, risk_rank
except ImportError:
    from risk_assessment import assess_repair_risk, risk_rank


_VALID_RISKS = frozenset({"low", "medium", "high", "critical"})
_ALLOWED_SUFFIXES = frozenset({".py", ".pyi", ".ts", ".tsx", ".js", ".jsx"})
_DIFF_PATH_RE = re.compile(r"^(?:---|\+\+\+)\s+(.+?)(?:\t.*)?$")


class RepairProposalError(ValueError):
    """Raised when a proposed repair is incomplete or cannot be reviewed."""


@dataclass(frozen=True)
class RepairProposal:
    """Immutable, reviewable repair proposal bound to current file contents."""

    proposal_id: str
    issue_id: str
    title: str
    why: str
    how: str
    critical_outcomes: Tuple[str, ...]
    affected_files: Tuple[str, ...]
    patch: str
    verification_steps: Tuple[str, ...]
    recovery_plan: str
    risk_level: str
    risk_reasons: Tuple[str, ...]
    base_fingerprints: Mapping[str, str]
    proposal_digest: str

    def to_dict(self):
        return {
            "proposal_id": self.proposal_id,
            "issue_id": self.issue_id,
            "title": self.title,
            "why": self.why,
            "how": self.how,
            "critical_outcomes": list(self.critical_outcomes),
            "affected_files": list(self.affected_files),
            "patch": self.patch,
            "verification_steps": list(self.verification_steps),
            "recovery_plan": self.recovery_plan,
            "risk_level": self.risk_level,
            "risk_reasons": list(self.risk_reasons),
            "base_fingerprints": dict(self.base_fingerprints),
            "proposal_digest": self.proposal_digest,
            "execution_enabled": False,
        }


class RepairEngine:
    """Create and revalidate repair proposals without modifying the project."""

    def __init__(self, project_root=None):
        root = Path(project_root) if project_root is not None else Path(__file__).resolve().parents[2]
        try:
            self.project_root = root.resolve(strict=True)
        except OSError as exc:
            raise RepairProposalError("Project root is not accessible.") from exc
        if not self.project_root.is_dir():
            raise RepairProposalError("Project root must be a directory.")

    @staticmethod
    def _required_text(value, field, max_length=12000):
        if not isinstance(value, str) or not value.strip():
            raise RepairProposalError(field + " must be a non-empty string.")
        value = value.strip()
        if len(value) > max_length:
            raise RepairProposalError(field + " exceeds the allowed length.")
        if "\x00" in value:
            raise RepairProposalError(field + " contains invalid characters.")
        return value

    @classmethod
    def _text_list(cls, values, field, *, maximum=20):
        if not isinstance(values, (list, tuple)) or not values or len(values) > maximum:
            raise RepairProposalError(field + " must contain between 1 and " + str(maximum) + " items.")
        return tuple(cls._required_text(item, field + " item", 2000) for item in values)

    def _resolve_project_file(self, relative_path):
        if not isinstance(relative_path, str) or not relative_path.strip():
            raise RepairProposalError("Affected file paths must be non-empty strings.")
        candidate = Path(relative_path)
        if candidate.is_absolute() or any(part in {"", ".", ".."} for part in candidate.parts):
            raise RepairProposalError("Affected file paths must be normalized project-relative paths.")
        if candidate.suffix.lower() not in _ALLOWED_SUFFIXES:
            raise RepairProposalError("This initial repair engine only reviews source-code files.")
        current = self.project_root
        for part in candidate.parts:
            current = current / part
            if current.is_symlink():
                raise RepairProposalError("Symlink targets cannot be included in a repair proposal.")
        try:
            resolved = current.resolve(strict=True)
            resolved.relative_to(self.project_root)
        except (OSError, ValueError) as exc:
            raise RepairProposalError("Affected file is missing or outside the project.") from exc
        if not resolved.is_file():
            raise RepairProposalError("Affected path must identify an existing regular file.")
        return resolved

    @staticmethod
    def _patch_paths(patch):
        paths = set()
        for line in patch.splitlines():
            match = _DIFF_PATH_RE.match(line)
            if not match:
                continue
            path = match.group(1).strip()
            if path == "/dev/null":
                continue
            if path.startswith(("a/", "b/")):
                path = path[2:]
            paths.add(path)
        return paths

    @staticmethod
    def _digest(payload):
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=True, allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def prepare_proposal(
        self, *, issue_id, title, why, how, critical_outcomes,
        affected_files, patch, verification_steps, recovery_plan, risk_level,
    ):
        """Build a proposal and snapshot file hashes; never apply the patch."""
        issue_id = self._required_text(issue_id, "issue_id", 160)
        title = self._required_text(title, "title", 240)
        why = self._required_text(why, "why")
        how = self._required_text(how, "how")
        recovery_plan = self._required_text(recovery_plan, "recovery_plan")
        patch = self._required_text(patch, "patch", 50000)
        if risk_level not in _VALID_RISKS:
            raise RepairProposalError("risk_level must be low, medium, high, or critical.")

        outcomes = self._text_list(critical_outcomes, "critical_outcomes")
        steps = self._text_list(verification_steps, "verification_steps")
        if not isinstance(affected_files, (list, tuple)) or not affected_files or len(affected_files) > 20:
            raise RepairProposalError("affected_files must contain between 1 and 20 paths.")

        normalized_paths = tuple(sorted(set(affected_files)))
        if len(normalized_paths) != len(affected_files):
            raise RepairProposalError("affected_files must not contain duplicates.")
        resolved = {
            relative: self._resolve_project_file(relative)
            for relative in normalized_paths
        }
        patch_paths = self._patch_paths(patch)
        if not patch_paths or patch_paths != set(normalized_paths):
            raise RepairProposalError("Patch file headers must exactly match affected_files.")

        assessed_risk, risk_reasons = assess_repair_risk(normalized_paths, patch)
        try:
            if risk_rank(risk_level) < risk_rank(assessed_risk):
                raise RepairProposalError("The requested risk level understates the automatically assessed risk.")
        except ValueError as exc:
            raise RepairProposalError("risk_level must be low, medium, high, or critical.") from exc
        # Risk may be raised by a trusted reviewer, but never lowered below the automatic assessment.
        effective_risk = risk_level

        fingerprints = {}
        for relative, path in resolved.items():
            try:
                fingerprints[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError as exc:
                raise RepairProposalError("An affected file could not be fingerprinted.") from exc

        payload = {
            "issue_id": issue_id,
            "title": title,
            "why": why,
            "how": how,
            "critical_outcomes": list(outcomes),
            "affected_files": list(normalized_paths),
            "patch": patch,
            "verification_steps": list(steps),
            "recovery_plan": recovery_plan,
            "risk_level": effective_risk,
            "risk_reasons": list(risk_reasons),
            "base_fingerprints": fingerprints,
        }
        digest = self._digest(payload)
        return RepairProposal(
            proposal_id=digest[:24],
            issue_id=issue_id,
            title=title,
            why=why,
            how=how,
            critical_outcomes=outcomes,
            affected_files=normalized_paths,
            patch=patch,
            verification_steps=steps,
            recovery_plan=recovery_plan,
            risk_level=effective_risk,
            risk_reasons=risk_reasons,
            base_fingerprints=fingerprints,
            proposal_digest=digest,
        )

    def revalidate_proposal(self, proposal):
        """Check whether source files still match the proposal's original state."""
        if not isinstance(proposal, RepairProposal):
            raise RepairProposalError("A valid RepairProposal is required.")
        changed = []
        for relative, expected in proposal.base_fingerprints.items():
            path = self._resolve_project_file(relative)
            try:
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
            except OSError:
                changed.append(relative)
                continue
            if actual != expected:
                changed.append(relative)
        return {
            "valid": not changed,
            "status": "CURRENT" if not changed else "STALE",
            "changed_files": changed,
            "proposal_digest": proposal.proposal_digest,
            "execution_enabled": False,
        }
