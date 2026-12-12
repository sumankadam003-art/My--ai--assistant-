"""Deterministic, conservative risk classification for maintenance proposals."""
from pathlib import PurePosixPath

_LEVELS = ("low", "medium", "high", "critical")

_CRITICAL_PARTS = frozenset({
    "auth", "authentication", "authorization", "security", "permission",
    "permissions", "secret", "secrets", "credential", "credentials",
    "owner", "crypto", "cryptography", "encryption", "backup", "recovery",
})
_HIGH_PARTS = frozenset({
    "app_api.py", "control_plane", "execution", "action", "gateway",
    "database", "migration", "installer", "deployment", "startup",
})
_FRONTEND_SUFFIXES = frozenset({".tsx", ".jsx"})


def assess_repair_risk(affected_files, patch):
    """Return (level, reasons); caller-supplied labels are never trusted."""
    paths = tuple(affected_files)
    parts = {
        part.lower()
        for path in paths
        for part in PurePosixPath(path).parts
    }
    names = {PurePosixPath(path).name.lower() for path in paths}
    reasons = []

    if parts & _CRITICAL_PARTS or any(
        any(term in name for term in ("auth", "security", "permission", "secret", "credential", "owner"))
        for name in names
    ):
        reasons.append("Touches identity, authorization, permissions, secrets, or recovery controls.")
        return "critical", tuple(reasons)

    if parts & _HIGH_PARTS or names & _HIGH_PARTS:
        reasons.append("Touches a core API, execution, action, gateway, deployment, or data-migration component.")
        return "high", tuple(reasons)

    if len(paths) >= 3:
        reasons.append("Changes three or more source files.")
        return "high", tuple(reasons)

    if len(paths) >= 2:
        reasons.append("Changes multiple source files, increasing integration risk.")
        return "medium", tuple(reasons)

    if any(PurePosixPath(path).suffix.lower() in _FRONTEND_SUFFIXES for path in paths):
        reasons.append("Changes a user-interface component.")
        return "medium", tuple(reasons)

    removed = sum(1 for line in patch.splitlines() if line.startswith("-") and not line.startswith("---"))
    added = sum(1 for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++"))
    if removed + added > 80:
        reasons.append("Contains a large source change requiring broader review.")
        return "medium", tuple(reasons)

    reasons.append("Single isolated source file; no protected subsystem or broad-change signal detected.")
    return "low", tuple(reasons)


def risk_rank(level):
    try:
        return _LEVELS.index(level)
    except ValueError as exc:
        raise ValueError("Unknown maintenance risk level.") from exc
