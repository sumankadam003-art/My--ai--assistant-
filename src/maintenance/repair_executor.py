"""Transactional, owner-approved repair execution with verified backups.

Only existing, allowlisted source files may be changed. Patches are parsed and
validated here; arbitrary shell commands and model-provided executables are
never accepted. A failed write or verification restores every original file.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
from typing import Callable, Mapping


class RepairExecutionError(RuntimeError):
    """Raised when a repair cannot be applied and verified safely."""


_HEADER = re.compile(r"^--- a/(.+)$")
_NEW_HEADER = re.compile(r"^\+\+\+ b/(.+)$")
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")
_ALLOWED = frozenset({".py", ".pyi", ".ts", ".tsx", ".js", ".jsx"})


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_patch(patch: str, allowed_paths):
    """Parse a strict unified diff; reject creation, deletion, rename and metadata."""
    if not isinstance(patch, str) or not patch or len(patch) > 50000:
        raise RepairExecutionError("Patch is empty or exceeds the size limit.")
    lines = patch.splitlines()
    files = []
    i = 0
    while i < len(lines):
        if not lines[i].startswith("--- "):
            if not lines[i].strip():
                i += 1
                continue
            raise RepairExecutionError("Unexpected patch metadata or unsupported diff format.")
        old_match = _HEADER.match(lines[i])
        if not old_match or i + 1 >= len(lines):
            raise RepairExecutionError("Only existing-file unified diffs are supported.")
        new_match = _NEW_HEADER.match(lines[i + 1])
        if not new_match or old_match.group(1) != new_match.group(1):
            raise RepairExecutionError("File creation, deletion and rename are not supported.")
        path = old_match.group(1)
        if path not in allowed_paths or Path(path).suffix.lower() not in _ALLOWED:
            raise RepairExecutionError("Patch contains a path outside the approved file list.")
        i += 2
        hunks = []
        while i < len(lines) and lines[i].startswith("@@ "):
            match = _HUNK.match(lines[i])
            if not match:
                raise RepairExecutionError("Malformed unified diff hunk.")
            old_start = int(match.group(1))
            old_count = int(match.group(2) or 1)
            new_count = int(match.group(4) or 1)
            i += 1
            body = []
            old_seen = new_seen = 0
            while i < len(lines) and not lines[i].startswith(("@@ ", "--- ")):
                line = lines[i]
                if line.startswith(" "):
                    old_seen += 1
                    new_seen += 1
                elif line.startswith("-"):
                    old_seen += 1
                elif line.startswith("+"):
                    new_seen += 1
                elif line == "\\ No newline at end of file":
                    i += 1
                    continue
                else:
                    raise RepairExecutionError("Malformed patch hunk line.")
                body.append(line)
                i += 1
            if old_seen != old_count or new_seen != new_count:
                raise RepairExecutionError("Patch hunk line counts do not match its header.")
            hunks.append((old_start, body))
        if not hunks:
            raise RepairExecutionError("Each changed file must contain at least one hunk.")
        files.append((path, hunks))
    if not files or {path for path, _ in files} != set(allowed_paths) or len(files) != len(allowed_paths):
        raise RepairExecutionError("Patch file list must exactly match the approved scope.")
    return files


def _apply_hunks(original: str, hunks):
    source = original.splitlines(keepends=True)
    output = []
    cursor = 0
    for old_start, body in hunks:
        target = max(0, old_start - 1)
        if target < cursor or target > len(source):
            raise RepairExecutionError("Patch hunk positions overlap or exceed the source file.")
        output.extend(source[cursor:target])
        cursor = target
        for line in body:
            marker, text = line[0], line[1:]
            if marker in (" ", "-"):
                if cursor >= len(source):
                    raise RepairExecutionError("Patch context extends beyond the source file.")
                actual = source[cursor]
                expected = text + ("\n" if actual.endswith("\n") else "")
                if actual != expected:
                    raise RepairExecutionError("Patch context no longer matches the source file.")
                cursor += 1
            if marker == " ":
                output.append(actual)
            elif marker == "+":
                output.append(text + "\n")
    output.extend(source[cursor:])
    return "".join(output)


class RepairExecutor:
    """Apply one immutable proposal as a rollback-capable transaction."""

    def __init__(self, project_root=None, backup_root=None):
        root = Path(project_root) if project_root is not None else Path(__file__).resolve().parents[2]
        self.root = root.resolve(strict=True)
        if not self.root.is_dir():
            raise RepairExecutionError("Project root is not a directory.")
        backup = Path(backup_root) if backup_root is not None else self.root / ".neha_backups" / "maintenance"
        if not backup.is_absolute():
            backup = self.root / backup
        self.backup_root = backup
        current = self.root
        try:
            for part in self.backup_root.relative_to(self.root).parts:
                current = current / part
                if current.is_symlink():
                    raise RepairExecutionError("Backup directory cannot contain symlinks.")
            self.backup_root.resolve(strict=False).relative_to(self.root)
        except ValueError as exc:
            raise RepairExecutionError("Backup directory must remain inside the project.") from exc

    def _target(self, relative):
        path = Path(relative)
        if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
            raise RepairExecutionError("Invalid project-relative path.")
        if path.suffix.lower() not in _ALLOWED:
            raise RepairExecutionError("File type is not permitted for repair.")
        current = self.root
        for part in path.parts:
            current = current / part
            if current.is_symlink():
                raise RepairExecutionError("Symlink targets cannot be modified.")
        resolved = current.resolve(strict=True)
        try:
            resolved.relative_to(self.root)
        except ValueError as exc:
            raise RepairExecutionError("Target escaped the project directory.") from exc
        if not resolved.is_file():
            raise RepairExecutionError("Repair target is not a regular file.")
        return resolved

    @staticmethod
    def _atomic_write(path: Path, data: bytes, mode=None):
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".neha-repair-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            if mode is not None:
                os.chmod(temp_name, mode)
            os.replace(temp_name, path)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise

    def execute(self, proposal, *, approval_service, approval_token: str,
                owner_id: str, verification_runner: Callable[[tuple], Mapping]):
        """Consume approval, back up, apply, verify, and roll back on failure."""
        from .repair_engine import RepairProposal
        if not isinstance(proposal, RepairProposal):
            raise RepairExecutionError("A valid immutable repair proposal is required.")
        if not callable(verification_runner):
            raise RepairExecutionError("A trusted verification runner is required.")
        if not approval_service.consume_approval(approval_token, proposal.to_dict(), owner_id):
            raise RepairExecutionError("Approval is invalid, expired, already used, or bound to another proposal.")

        paths = tuple(proposal.affected_files)
        parsed = _parse_patch(proposal.patch, set(paths))
        targets = {relative: self._target(relative) for relative in paths}
        originals = {}
        for relative, target in targets.items():
            data = target.read_bytes()
            if _sha(data) != proposal.base_fingerprints.get(relative):
                raise RepairExecutionError("Proposal is stale; source files changed after review.")
            originals[relative] = data

        stamp = str(int(time.time() * 1000))
        backup_dir = self.backup_root / (stamp + "-" + proposal.proposal_id)
        manifest = {
            "proposal_id": proposal.proposal_id,
            "proposal_digest": proposal.proposal_digest,
            "created_at": time.time(),
            "files": {},
            "status": "PREPARING",
        }
        try:
            for relative, data in originals.items():
                backup_file = backup_dir / relative
                self._atomic_write(backup_file, data)
                if _sha(backup_file.read_bytes()) != _sha(data):
                    raise RepairExecutionError("Backup verification failed.")
                manifest["files"][relative] = {
                    "backup_path": str(backup_file.relative_to(self.root)),
                    "original_sha256": _sha(data),
                }
            manifest["status"] = "VERIFIED"
            manifest_path = backup_dir / "manifest.json"
            self._atomic_write(manifest_path, json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"))
            if json.loads(manifest_path.read_text("utf-8")).get("status") != "VERIFIED":
                raise RepairExecutionError("Backup manifest verification failed.")

            replacements = {}
            for relative, hunks in parsed:
                original_text = originals[relative].decode("utf-8")
                replacements[relative] = _apply_hunks(original_text, hunks).encode("utf-8")

            for relative, data in replacements.items():
                self._atomic_write(targets[relative], data, targets[relative].stat().st_mode & 0o777)

            verify_result = verification_runner(paths)
            if not isinstance(verify_result, Mapping) or verify_result.get("success") is not True:
                raise RepairExecutionError("Post-repair verification failed.")

            manifest["status"] = "APPLIED_VERIFIED"
            manifest["result_sha256"] = {name: _sha(data) for name, data in replacements.items()}
            self._atomic_write(manifest_path, json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"))
            return {
                "success": True, "status": "APPLIED_VERIFIED",
                "proposal_id": proposal.proposal_id,
                "backup_id": backup_dir.name,
                "backup_verified": True,
                "verification": dict(verify_result),
            }
        except Exception as exc:
            rollback_errors = []
            for relative, data in originals.items():
                try:
                    self._atomic_write(targets[relative], data)
                    if _sha(targets[relative].read_bytes()) != _sha(data):
                        raise OSError("Restored file hash does not match.")
                except Exception as rollback_exc:
                    rollback_errors.append(relative + ": " + str(rollback_exc))
            try:
                backup_dir.mkdir(parents=True, exist_ok=True)
                manifest["status"] = "ROLLBACK_FAILED" if rollback_errors else "ROLLED_BACK"
                manifest["rollback_errors"] = rollback_errors
                self._atomic_write(backup_dir / "manifest.json", json.dumps(manifest, sort_keys=True, indent=2).encode("utf-8"))
            except Exception:
                rollback_errors.append("Could not persist rollback manifest.")
            if rollback_errors:
                raise RepairExecutionError("Repair failed and automatic rollback was incomplete: " + "; ".join(rollback_errors)) from exc
            if isinstance(exc, RepairExecutionError):
                raise
            raise RepairExecutionError("Repair failed; original files were restored.") from exc
