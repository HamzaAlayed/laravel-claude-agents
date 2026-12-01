#!/usr/bin/env python3
"""Quality-gate hook for Claude Code Agent Teams (`TaskCompleted` and `TeammateIdle`).

Exit code 2 sends stderr feedback back to the teammate, preventing premature task
completion or silent idle-on-blocker while keeping healthy teammates unblocked.
Fails closed on malformed JSON payloads and never echoes secret-shaped values.
"""

from __future__ import annotations

import json
import re
import sys

SECRET_PATTERNS = (
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

UNRESOLVED_MARKERS = re.compile(
    r"(?:\b(?:BLOCKED|NEEDS-DECISION|UNVERIFIED|WIP)\b|STATUS\s*:\s*(?:BLOCKED|NEEDS-DECISION|FAILED)\b)",
    re.IGNORECASE,
)

INCOMPLETE_SUBJECT_MARKERS = re.compile(r"\b(?:TODO|FIXME)\s*:", re.IGNORECASE)


def _block(reason: str, next_step: str) -> int:
    print(f"blocked: {reason}", file=sys.stderr)
    print(f"action: {next_step}", file=sys.stderr)
    return 2


def _contains_secret(*values: object) -> bool:
    for value in values:
        if not isinstance(value, str) or not value:
            continue
        if any(pattern.search(value) for pattern in SECRET_PATTERNS):
            return True
    return False


def _handle_task_completed(payload: dict) -> int:
    subject = payload.get("task_subject")
    description = payload.get("task_description") or ""
    if not isinstance(subject, str) or not subject.strip():
        return _block(
            "Agent Team task completion requires a non-empty task_subject.",
            "Record a concise completed task subject and verify deliverables before closing.",
        )
    if not isinstance(description, str):
        return _block(
            "Agent Team task_description must be a string when present.",
            "Fix the task payload format before marking the task complete.",
        )
    if _contains_secret(subject, description):
        return _block(
            "secret-shaped credential material detected in team task completion payload.",
            "Remove secret literals from the task summary and keep credentials out of team messages.",
        )
    if INCOMPLETE_SUBJECT_MARKERS.search(subject):
        return _block(
            "task_subject still contains an unfinished TODO/FIXME marker.",
            "Finish the remaining work or split out a separate follow-up task before marking this task complete.",
        )
    combined = f"{subject}\n{description}"
    marker = UNRESOLVED_MARKERS.search(combined)
    if marker:
        return _block(
            f"cannot mark task complete while unresolved status marker ({marker.group(0)}) is present.",
            "Complete verification first, or message the team lead to escalate instead of marking the task completed.",
        )
    return 0


def _handle_teammate_idle(payload: dict) -> int:
    status = payload.get("status")
    reason = payload.get("reason")
    last_message = payload.get("last_message")
    if _contains_secret(status, reason, last_message):
        return _block(
            "secret-shaped credential material detected in teammate idle payload.",
            "Redact credential literals before reporting idle state.",
        )
    if isinstance(status, str) and status.strip().lower() in {"blocked", "error", "failed"}:
        return _block(
            f"teammate attempted to go idle in `{status.strip().lower()}` state.",
            "Message the team lead with the exact blocker and file:line evidence before going idle.",
        )
    if payload.get("incomplete_task") is True:
        return _block(
            "teammate attempted to go idle with an incomplete claimed task.",
            "Finish and verify the claimed task or hand it back to the team lead explicitly.",
        )
    return 0


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, TypeError):
        return _block(
            "team quality hook received malformed JSON.",
            "Inspect hook runner input; fail closed on unparseable payloads.",
        )
    if not isinstance(payload, dict):
        return _block(
            "team quality hook payload must be a JSON object.",
            "Inspect hook runner input; fail closed on non-object payloads.",
        )

    event_name = payload.get("hook_event_name")
    if event_name == "TaskCompleted":
        return _handle_task_completed(payload)
    if event_name == "TeammateIdle":
        return _handle_teammate_idle(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
