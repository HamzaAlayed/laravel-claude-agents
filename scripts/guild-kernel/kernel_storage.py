"""Path containment, atomic persistence, locking, and timestamp helpers for guild-kernel."""

from __future__ import annotations

import fcntl
import hashlib
import json
import pathlib
import re
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone

_RESOURCE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class ReportError(Exception):
    pass


class PlanError(Exception):
    pass


def _safe_identifier(value, label):
    if not isinstance(value, str) or not _RESOURCE_ID.fullmatch(value):
        raise PlanError(
            f"{label} must start with a letter or number and contain only "
            "letters, numbers, dot, underscore, or hyphen"
        )
    return value


def _project_path(root, *parts, label="kernel path"):
    """Return a project path only when its current symlink chain stays inside root."""
    root = pathlib.Path(root).resolve()
    candidate = root.joinpath(*parts)
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PlanError(f"{label} escapes the project") from exc
    return candidate


def _delivery_dir(root, name):
    name = _safe_identifier(name, "delivery name")
    return _project_path(
        root, "docs", "delivery", name, label="delivery path"
    )


def _state_path(root, name):
    return _project_path(
        root,
        "docs",
        "delivery",
        _safe_identifier(name, "delivery name"),
        "kernel.json",
        label="delivery path",
    )


def _state_lock_path(root, name):
    return _project_path(
        root,
        "docs",
        "delivery",
        _safe_identifier(name, "delivery name"),
        "kernel.lock",
        label="delivery lock path",
    )


def _observability_path(root, name):
    return _project_path(
        root,
        "docs",
        "delivery",
        _safe_identifier(name, "delivery name"),
        "events.jsonl",
        label="observability event path",
    )


def _observability_view_path(root, name):
    return _project_path(
        root,
        "docs",
        "delivery",
        _safe_identifier(name, "delivery name"),
        "observability.md",
        label="observability view path",
    )


def _sprint_dir(root, sprint_id):
    sprint_id = _safe_identifier(sprint_id, "sprint id")
    return _project_path(
        root, "docs", "sprints", sprint_id, label="sprint path"
    )


def _sprint_state_path(root, sprint_id):
    return _project_path(
        root,
        "docs",
        "sprints",
        _safe_identifier(sprint_id, "sprint id"),
        "sprint.json",
        label="sprint state path",
    )


def _sprint_view_path(root, sprint_id):
    return _project_path(
        root,
        "docs",
        "sprints",
        _safe_identifier(sprint_id, "sprint id"),
        "sprint.md",
        label="sprint view path",
    )


@contextmanager
def _file_lock(path):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield


def _write_text_atomic(path, text):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            delete=False,
        ) as handle:
            handle.write(text)
            temporary = pathlib.Path(handle.name)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _canonical_hash(value):
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _now_utc():
    return datetime.now(timezone.utc)


def _parse_utc_timestamp(raw, *, label):
    if not isinstance(raw, str) or not raw:
        raise PlanError(f"{label} is missing")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise PlanError(f"{label} is invalid") from exc
    if parsed.tzinfo is None:
        raise PlanError(f"{label} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _paths_overlap(left, right):
    left_parts = pathlib.PurePosixPath(left).parts
    right_parts = pathlib.PurePosixPath(right).parts
    shortest = min(len(left_parts), len(right_parts))
    return left_parts[:shortest] == right_parts[:shortest]


def _path_is_within(candidate, owned):
    candidate_parts = pathlib.PurePosixPath(candidate).parts
    owned_parts = pathlib.PurePosixPath(owned).parts
    return candidate_parts[:len(owned_parts)] == owned_parts
