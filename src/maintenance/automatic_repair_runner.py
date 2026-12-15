"""Owner-triggered automatic maintenance runner.

Only registered, deterministic, reversible-or-recreatable low-risk actions may
run without per-file approval. Source-code patches remain on the separate
proposal/approval/backup/verification pipeline.
"""
from __future__ import annotations

import os
from pathlib import Path
import time
from typing import Callable


class AutomaticRepairRunError(ValueError):
    """Raised when a safe automatic maintenance run cannot be completed."""


_EXCLUDED_DIRS = frozenset({
    ".git", ".expo", ".venv", "venv", "env", "node_modules",
    ".neha_backups", "backups", "models", "data",
})
_MAX_CACHE_FILES = 5000


class AutomaticRepairRunner:
    """Execute only narrowly allowlisted, deterministic maintenance actions."""

    def __init__(self, project_root=None, *, clock: Callable[[], float] | None = None):
        root = Path(project_root) if project_root is not None else Path(__file__).resolve().parents[2]
        try:
            self.project_root = root.resolve(strict=True)
        except OSError as exc:
            raise AutomaticRepairRunError("Project root is not accessible.") from exc
        if not self.project_root.is_dir():
            raise AutomaticRepairRunError("Project root must be a directory.")
        self._clock = clock or time.time

    def _python_cache_files(self):
        found = []
        for current, dirs, files in os.walk(self.project_root, topdown=True, followlinks=False):
            current_path = Path(current)
            dirs[:] = [
                name for name in dirs
                if name not in _EXCLUDED_DIRS
                and not (current_path / name).is_symlink()
            ]
            if current_path.name != "__pycache__":
                continue
            for name in files:
                candidate = current_path / name
                if candidate.suffix == ".pyc" and not candidate.is_symlink() and candidate.is_file():
                    try:
                        candidate.resolve(strict=True).relative_to(self.project_root)
                    except (OSError, ValueError):
                        continue
                    found.append(candidate)
                    if len(found) > _MAX_CACHE_FILES:
                        raise AutomaticRepairRunError("Python cache count exceeds the automatic cleanup limit.")
        return found

    def run(self) -> dict:
        """Remove only generated Python bytecode caches and report exact results."""
        started = self._clock()
        candidates = self._python_cache_files()
        if len(candidates) > _MAX_CACHE_FILES:
            raise AutomaticRepairRunError("Python cache count exceeds the automatic cleanup limit.")
        removed = []
        failures = []
        for path in candidates:
            try:
                relative = path.relative_to(self.project_root).as_posix()
                path.unlink()
                removed.append(relative)
            except OSError:
                failures.append(path.relative_to(self.project_root).as_posix())

        # Remove empty __pycache__ directories only; never remove non-empty dirs.
        removed_dirs = []
        for parent in sorted({path.parent for path in candidates}, key=lambda item: len(item.parts), reverse=True):
            try:
                parent.rmdir()
                removed_dirs.append(parent.relative_to(self.project_root).as_posix())
            except OSError:
                pass

        finished = self._clock()
        success = not failures
        return {
            "success": success,
            "runner": "automatic_safe_maintenance",
            "started_at": started,
            "completed_at": finished,
            "duration_ms": max(0, round((finished - started) * 1000)),
            "actions": [{
                "id": "python.bytecode_cache.cleanup",
                "status": "COMPLETED" if success else "PARTIALLY_COMPLETED",
                "files_removed": len(removed),
                "directories_removed": len(removed_dirs),
                "failed_files": failures,
                "removed_paths": removed[:100],
                "automatic": True,
                "risk": "low",
                "reason": "Only generated .pyc files inside __pycache__ directories were removed; Python recreates them when needed.",
            }],
            "summary": {
                "actions_run": 1,
                "files_removed": len(removed),
                "directories_removed": len(removed_dirs),
                "failures": len(failures),
            },
            "source_files_modified": False,
            "external_provider_contacted": False,
            "shell_commands_executed": False,
        }
