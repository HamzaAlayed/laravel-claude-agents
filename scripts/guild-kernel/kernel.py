from __future__ import annotations

import hashlib
import json
import pathlib
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

_KERNEL_DIR = str(pathlib.Path(__file__).resolve().parent)
if _KERNEL_DIR not in sys.path:
    sys.path.insert(0, _KERNEL_DIR)

from kernel_observability import (  # noqa: E402
    _aggregate_usage,
    _append_observability_event,
    _duration_ms,
    _event_chain_errors,
    _event_digest,
    _observable_state,
    _observable_state_hash,
    _render_observability_events,
    _stage_timings,
    _write_observability_views,
    record_eligibility_changes as _record_eligibility_changes_impl,
    render_observability,
)
from kernel_sprints import (  # noqa: E402
    Sprint,
    _running_sprint,
    attach_sprint as _attach_sprint_impl,
    close_sprint as _close_sprint_impl,
    load_sprint,
    read_sprint_text as _read_sprint_text_impl,
    remember_story as _remember_story_impl,
    render_sprint_board as _render_sprint_board_impl,
    resolve_sprint as _resolve_sprint,
    running_sprints,
    save_sprint,
    sprint_blocked as _sprint_blocked_impl,
    start_sprint as _start_sprint_impl,
    wip_count as _wip_count_impl,
    write_sprint_board as _write_sprint_board_impl,
)
from kernel_storage import (  # noqa: E402
    PlanError,
    ReportError,
    _RESOURCE_ID,
    _canonical_hash,
    _delivery_dir,
    _file_lock,
    _now_utc,
    _observability_path,
    _observability_view_path,
    _parse_utc_timestamp,
    _path_is_within,
    _paths_overlap,
    _project_path,
    _safe_identifier,
    _sprint_dir,
    _sprint_state_path,
    _sprint_view_path,
    _state_lock_path,
    _state_path,
    _write_text_atomic,
)
from kernel_usage import (  # noqa: E402
    OBSERVABILITY_EVENT_TYPES,
    OBSERVABILITY_FIELDS,
    OBSERVABILITY_SCHEMA,
    _BENCHMARK_POLICY,
    _BUDGET_KEYS,
    _BUDGET_POLICY,
    _CHECKPOINT_POLICY,
    _CONTEXT_POLICY,
    _CRITERION_POLICY,
    _EMPTY_USAGE,
    _FEEDBACK_POLICY,
    _LOOP_POLICY,
    _OBSERVABILITY_POLICY,
    _RECOVERY_POLICY,
    _RECOVERY_SOURCES,
    _RETRY_POLICY,
    _RETRY_SOURCES,
    _WORKER_EVENTS,
    _active_seconds,
    _agent_mutations,
    _agent_profiles,
    _harness_registry,
    _normalize_budget,
    _normalize_usage,
    _repeated_tool_cycle,
    _usage_budget_reason,
    _validate_budgets,
    tool_call_signature,
    usage_cost,
    usage_tokens,
)
from kernel_views import (  # noqa: E402
    _BOARD_MARK,
    format_board_line as _format_board_line_impl,
    render_checkpoints,
    render_close_text as _render_close_text_impl,
    render_feedback,
    render_graph,
    render_loops,
    render_recoveries,
    render_retries,
    render_transitions,
    write_delivery_views as _write_delivery_views_impl,
)

_LABELS = ("STATUS", "DID", "VERIFIED", "NOT-CHECKED", "FLAGS", "NEXT")
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_VERIFICATION_RUNNERS = {
    "artisan-test": ("php", "artisan", "test"),
    "artisan-route-list": ("php", "artisan", "route:list"),
    "composer-audit": ("composer", "audit"),
    "git-diff-check": ("git", "diff", "--check"),
    "git-status": ("git", "status", "--short"),
    "npm-build": ("npm", "run", "build"),
    "npm-lint": ("npm", "run", "lint"),
    "npm-test": ("npm", "test", "--"),
    "outcome-benchmark": (
        "python3",
        "scripts/outcome-benchmark.py",
        "verify",
        "--root",
        ".",
        "--",
    ),
    "phpstan": ("vendor/bin/phpstan",),
    "phpunit": ("vendor/bin/phpunit",),
    "pint-test": ("vendor/bin/pint", "--test"),
    "pnpm-build": ("pnpm", "build"),
    "pnpm-lint": ("pnpm", "lint"),
    "pnpm-test": ("pnpm", "test"),
    "pest": ("vendor/bin/pest",),
    "python-unittest": ("python3", "-m", "unittest"),
    "sail-artisan-test": ("./vendor/bin/sail", "artisan", "test"),
    "sail-artisan-route-list": ("./vendor/bin/sail", "artisan", "route:list"),
    "sail-phpstan": ("./vendor/bin/sail", "bin", "phpstan"),
    "sail-phpunit": ("./vendor/bin/sail", "bin", "phpunit"),
    "sail-pint-test": ("./vendor/bin/sail", "bin", "pint", "--test"),
    "sail-pest": ("./vendor/bin/sail", "bin", "pest"),
}
_INTERNAL_VERIFICATION_RUNNERS = {"file-exists", "file-has-lines"}
_CRITERION_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_CHECKPOINT_ID = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
_TOOL_SIGNATURE = re.compile(r"^[0-9a-f]{64}$")
_RETRY_EVENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_STAGE_TRANSITIONS = {
    "queued": frozenset({"running", "paused"}),
    "running": frozenset(
        {"queued", "paused", "interrupted", "done", "failed", "budget_exceeded"}
    ),
    "paused": frozenset({"queued", "failed"}),
    "interrupted": frozenset({"queued", "failed"}),
    "done": frozenset({"queued", "failed"}),
    "failed": frozenset(),
    "budget_exceeded": frozenset(),
    "skipped": frozenset(),
}
AGENTS = frozenset(
    {
        "backend-developer",
        "business-analyst",
        "database-developer",
        "delivery-coordinator",
        "devops-engineer",
        "frontend-developer",
        "mobile-developer",
        "package-developer",
        "peer-router",
        "performance-engineer",
        "product-owner",
        "qa-engineer",
        "scrum-master",
        "security-engineer",
        "solution-architect",
        "tech-lead",
        "technical-writer",
        "ui-ux-designer",
    }
)


@dataclass
class StageSpec:
    id: str
    agent: str
    role: str
    success_criteria: list
    depends_on: list
    status: str = "queued"
    did: list = field(default_factory=list)
    verified: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    pair: str = ""
    awaiting_pair: bool = False
    reopens: int = 0
    owned_paths: list = field(default_factory=list)
    approval_categories: list = field(default_factory=list)
    approvals: list = field(default_factory=list)
    budget: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)
    claimed_at: str = ""
    claim_usage: dict = field(default_factory=dict)
    budget_events: list = field(default_factory=list)
    budget_exceeded_reason: str = ""
    criterion_ids: list = field(default_factory=list)
    criterion_waivers: list = field(default_factory=list)
    criterion_contract: int = 2
    checkpoint_id: str = ""
    loop_history: list = field(default_factory=list)
    loop_detected_reason: str = ""
    attempts: int = 0
    retry_reason: str = ""
    retry_source: str = ""
    last_activity_at: str = ""
    recovery_event_id: str = ""
    recovery_reason: str = ""
    recovery_source: str = ""
    feedback_checks: list = field(default_factory=list)
    feedback_event_ids: list = field(default_factory=list)
    benchmark_criteria: list = field(default_factory=list)


@dataclass
class Delivery:
    name: str
    done_when: str
    cap: int
    status: str
    stages: list
    spawns: int = 0
    sprint: str = ""
    rules_printed: list = field(default_factory=list)
    issue: dict = field(default_factory=dict)
    pr: dict = field(default_factory=dict)
    repo: str = ""
    seen_checks: list = field(default_factory=list)
    seen_comments: list = field(default_factory=list)
    max_parallel: int = 3
    checkpoints: list = field(default_factory=list)
    loop_events: list = field(default_factory=list)
    retry_events: list = field(default_factory=list)
    transition_events: list = field(default_factory=list)
    recovery_events: list = field(default_factory=list)
    feedback_events: list = field(default_factory=list)
    observability_events: list = field(default_factory=list)


def _record_eligibility_changes(delivery, at):
    return _record_eligibility_changes_impl(
        delivery,
        at,
        eligible_stages_fn=_eligible_stages,
        dispatch_allowed_fn=_dispatch_allowed,
    )


def save(
    root,
    delivery,
    *,
    event_type="state.synchronized",
    stage_id="",
    actor="kernel",
    worker_hash="",
):
    append_event = True
    errors = _event_chain_errors(delivery.observability_events, delivery.name)
    if errors:
        raise PlanError(f"observability ledger is invalid: {errors[0]}")
    if event_type == "state.synchronized" and delivery.observability_events:
        append_event = (
            delivery.observability_events[-1].get("stateHash")
            != _observable_state_hash(delivery)
        )
    if append_event:
        at = _now_utc()
        _append_observability_event(
            delivery, event_type, stage_id=stage_id, actor=actor,
            at=at, worker_hash=worker_hash,
        )
        if event_type not in (*_WORKER_EVENTS.values(), "tool.metered", "usage.recorded"):
            _record_eligibility_changes(delivery, at)
    path = _state_path(root, delivery.name)
    _write_text_atomic(path, json.dumps(asdict(delivery), indent=2) + "\n")
    _write_observability_views(root, delivery)


def load(root, name):
    data = json.loads(_state_path(root, name).read_text())
    data.setdefault("sprint", "")
    data.setdefault("rules_printed", [])
    data.setdefault("issue", {})
    data.setdefault("pr", {})
    data.setdefault("repo", "")
    data.setdefault("seen_checks", [])
    data.setdefault("seen_comments", [])
    data.setdefault("max_parallel", 1)
    data.setdefault("checkpoints", [])
    data.setdefault("loop_events", [])
    data.setdefault("retry_events", [])
    data.setdefault("transition_events", [])
    data.setdefault("recovery_events", [])
    data.setdefault("feedback_events", [])
    data.setdefault("observability_events", [])
    stages = []
    for stage in data.pop("stages"):
        stage.setdefault("flags", [])
        stage.setdefault("pair", "")
        stage.setdefault("awaiting_pair", False)
        stage.setdefault("reopens", 0)
        stage.setdefault("owned_paths", [])
        stage.setdefault("approval_categories", [])
        stage.setdefault("approvals", [])
        stage["budget"] = _normalize_budget(stage.get("budget", {}))
        stage["usage"] = _normalize_usage(stage.get("usage", {}))
        stage.setdefault("claimed_at", "")
        claim_usage = stage.get("claim_usage", {})
        stage["claim_usage"] = (
            _normalize_usage(claim_usage) if claim_usage else {}
        )
        stage.setdefault("budget_events", [])
        stage.setdefault("budget_exceeded_reason", "")
        stage.setdefault("criterion_contract", 1)
        stage["criterion_ids"] = _normalize_criterion_ids(
            stage.get("success_criteria", []), stage.get("criterion_ids", [])
        )
        stage.setdefault("criterion_waivers", [])
        stage.setdefault("checkpoint_id", "")
        stage.setdefault("loop_history", [])
        stage.setdefault("loop_detected_reason", "")
        stage.setdefault(
            "attempts",
            stage.get("reopens", 0) + (0 if stage.get("status") == "queued" else 1),
        )
        stage.setdefault("retry_reason", "")
        stage.setdefault("retry_source", "")
        stage.setdefault("last_activity_at", stage.get("claimed_at", ""))
        stage.setdefault("recovery_event_id", "")
        stage.setdefault("recovery_reason", "")
        stage.setdefault("recovery_source", "")
        stage.setdefault("feedback_checks", [])
        stage.setdefault("feedback_event_ids", [])
        stage.setdefault("benchmark_criteria", [])
        stages.append(StageSpec(**stage))
    return Delivery(stages=stages, **data)


def observability_rows(root, name):
    return list(load(root, name).observability_events)


def timing_rows(root, name):
    delivery = load(root, name)
    errors = _event_chain_errors(delivery.observability_events, delivery.name)
    if errors:
        raise PlanError(f"observability ledger is invalid: {errors[0]}")
    return _stage_timings(delivery)


def observability_status(root, name):
    delivery = load(root, name)
    events = delivery.observability_events
    if not events:
        return {
            "status": "unavailable",
            "events": 0,
            "latestStateHash": "",
            "errors": [],
        }
    errors = _event_chain_errors(events, delivery.name)
    latest = events[-1] if isinstance(events[-1], dict) else {}
    expected_state_hash = _observable_state_hash(delivery)
    if latest.get("stateHash") != expected_state_hash:
        errors.append("latest event state hash does not match kernel state")
    try:
        event_path = _observability_path(root, name)
    except PlanError:
        errors.append("derived event ledger escapes the project")
        event_path = None
    if event_path is None or event_path.is_symlink() or not event_path.is_file():
        if event_path is not None:
            errors.append("derived event ledger is missing or not a regular file")
    else:
        try:
            derived = [
                json.loads(line)
                for line in event_path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        except (OSError, UnicodeError, json.JSONDecodeError):
            errors.append("derived event ledger is unreadable")
        else:
            if derived != events:
                errors.append("derived event ledger does not match kernel state")
    try:
        view_path = _observability_view_path(root, name)
    except PlanError:
        errors.append("derived observability view escapes the project")
        view_path = None
    if view_path is None or view_path.is_symlink() or not view_path.is_file():
        if view_path is not None:
            errors.append("derived observability view is missing or not a regular file")
    else:
        try:
            rendered = view_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            errors.append("derived observability view is unreadable")
        else:
            try:
                expected_view = render_observability(delivery)
            except (KeyError, TypeError, ValueError, PlanError):
                errors.append("derived observability view cannot be rendered from invalid state")
            else:
                if rendered != expected_view:
                    errors.append("derived observability view does not match kernel state")
    return {
        "status": "unhealthy" if errors else "healthy",
        "events": len(events),
        "latestStateHash": latest.get("stateHash", ""),
        "errors": errors,
    }


def repair_observability_views(root, name):
    delivery = load(root, name)
    events = delivery.observability_events
    if not events:
        raise PlanError("observability is unavailable for this legacy delivery")
    errors = _event_chain_errors(events, delivery.name)
    latest = events[-1] if isinstance(events[-1], dict) else {}
    if latest.get("stateHash") != _observable_state_hash(delivery):
        errors.append("latest event state hash does not match kernel state")
    if errors:
        raise PlanError(f"authoritative observability state is invalid: {errors[0]}")
    _write_observability_views(root, delivery)
    return observability_status(root, name)


def _norm_flag(text):
    return " ".join(text.strip().lower().split())


def _lesson_id(norm):
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:12]


def _lessons_path(root):
    return _project_path(
        root, "docs", "team", "lessons.json", label="lesson path"
    )


def _lessons_lock_path(root):
    return _project_path(
        root, "docs", "team", "lessons.lock", label="lesson lock path"
    )


def _load_lessons(root):
    path = _lessons_path(root)
    if not path.is_file():
        return {"lessons": []}
    data = json.loads(path.read_text())
    for lesson in data.get("lessons", []):
        norm = lesson.setdefault("norm", _norm_flag(lesson.get("text", "")))
        lesson.setdefault("id", _lesson_id(norm))
        lesson.setdefault("kind", "learned_hypothesis")
        deliveries = lesson.setdefault("deliveries", [])
        scope = lesson.setdefault("scope", [])
        provenance = lesson.setdefault(
            "provenance",
            {
                "source": "stage_flag",
                "observations": [
                    {"delivery": delivery, "agent": "unknown"}
                    for delivery in deliveries
                ],
            },
        )
        provenance.setdefault("source", "stage_flag")
        provenance.setdefault("observations", [])
        # Pre-provenance stores used `taught` as an automatic promotion. They
        # are hypotheses, not human instructions, until explicitly approved.
        status = lesson.get("status", "observed")
        if status == "seen":
            status = "candidate" if len(deliveries) >= 2 else "observed"
        elif status == "taught":
            approval = provenance.get("approval")
            status = "approved" if approval and approval.get("by") == "user" else "candidate"
        lesson["status"] = status
        if status == "approved" and not provenance.get("approval"):
            lesson["status"] = "candidate"
        if not scope:
            lesson["scope"] = ["unknown"]
    return data


def _save_lessons(root, data):
    path = _lessons_path(root)
    _write_text_atomic(path, json.dumps(data, indent=2) + "\n")


def render_lessons(data):
    lessons = data.get("lessons", [])
    if not lessons:
        return "LESSONS: none\n"
    lines = ["LESSONS:"]
    for lesson in lessons:
        scope = ", ".join(lesson.get("scope", []))
        observations = lesson.get("provenance", {}).get("observations", [])
        approval = lesson.get("provenance", {}).get("approval") or {}
        lines.append(f"ID: {lesson['id']}")
        lines.append(f"RULE: {lesson['text']}")
        lines.append(f"SCOPE: {scope}")
        lines.append(f"STATUS: {lesson['status']}")
        lines.append(f"PROVENANCE: stage_flag ({len(observations)} observations)")
        if lesson["status"] == "approved":
            lines.append(
                f"APPROVED-BY: {approval['by']} at {approval['at']}"
            )
    return "\n".join(lines) + "\n"


def write_lessons_view(root, data):
    path = _project_path(
        root, "docs", "team", "lessons.md", label="lesson path"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_text_atomic(path, render_lessons(data))


def _record_lesson(root, delivery_name, agent, text):
    norm = _norm_flag(text)
    if not norm or norm == "none":
        return
    with _file_lock(_lessons_lock_path(root)):
        _record_lesson_unlocked(root, delivery_name, agent, text, norm)


def _record_lesson_unlocked(root, delivery_name, agent, text, norm):
    data = _load_lessons(root)
    for lesson in data["lessons"]:
        if lesson.get("norm") != norm:
            continue
        if delivery_name in lesson.get("deliveries", []):
            _save_lessons(root, data)
            write_lessons_view(root, data)
            return
        lesson["deliveries"].append(delivery_name)
        if agent not in lesson["scope"]:
            lesson["scope"].append(agent)
        lesson["provenance"]["observations"].append(
            {"delivery": delivery_name, "agent": agent}
        )
        if len(lesson["deliveries"]) >= 2 and lesson["status"] != "approved":
            lesson["status"] = "candidate"
        _save_lessons(root, data)
        write_lessons_view(root, data)
        return
    data["lessons"].append(
        {
            "id": _lesson_id(norm),
            "kind": "learned_hypothesis",
            "norm": norm,
            "text": text,
            "status": "observed",
            "scope": [agent],
            "deliveries": [delivery_name],
            "provenance": {
                "source": "stage_flag",
                "observations": [{"delivery": delivery_name, "agent": agent}],
            },
        }
    )
    _save_lessons(root, data)
    write_lessons_view(root, data)


def approve_lesson(root, lesson_id, *, approved_by="user"):
    if approved_by != "user":
        raise PlanError("learned rules can only be approved by the user")
    with _file_lock(_lessons_lock_path(root)):
        data = _load_lessons(root)
        for lesson in data.get("lessons", []):
            if lesson.get("id") != lesson_id:
                continue
            lesson["status"] = "approved"
            lesson["provenance"]["approval"] = {
                "by": "user",
                "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            _save_lessons(root, data)
            write_lessons_view(root, data)
            return lesson
    raise PlanError(f"unknown lesson id: {lesson_id}")


def _approved_rules(root, stages):
    with _file_lock(_lessons_lock_path(root)):
        data = _load_lessons(root)
    agents = {stage.agent for stage in stages}
    rules = []
    for lesson in data.get("lessons", []):
        approval = lesson.get("provenance", {}).get("approval") or {}
        if lesson.get("status") != "approved" or approval.get("by") != "user":
            continue
        if agents.intersection(lesson.get("scope", [])):
            rules.append(lesson["text"])
    return rules


def board_line(delivery):
    return _format_board_line_impl(
        delivery,
        pending_approvals_fn=_pending_approvals,
        criterion_rows_fn=criterion_rows_for_stage,
    )


def render_close(delivery, *, verified="none", not_checked="none"):
    return _render_close_text_impl(
        delivery,
        board_line_text=board_line(delivery),
        verified=verified,
        not_checked=not_checked,
    )


def write_views(root, delivery, *, verified="none", not_checked="none"):
    _write_delivery_views_impl(
        root,
        delivery,
        close_text=render_close(
            delivery, verified=verified, not_checked=not_checked
        ),
    )


def _has_criteria(stage):
    return bool(stage.success_criteria) and all(
        isinstance(item, str) and item.strip() for item in stage.success_criteria
    )


def _normalize_criterion_ids(criteria, raw_ids):
    if not isinstance(criteria, list):
        raise PlanError("success_criteria must be a list")
    if raw_ids in (None, []):
        raw_ids = [f"criterion-{index}" for index in range(1, len(criteria) + 1)]
    if not isinstance(raw_ids, list) or len(raw_ids) != len(criteria):
        raise PlanError("criterion_ids must match success_criteria one-to-one")
    if any(not isinstance(item, str) or not _CRITERION_ID.fullmatch(item) for item in raw_ids):
        raise PlanError("criterion_ids must be unique lowercase kebab-case identifiers")
    if len(raw_ids) != len(set(raw_ids)):
        raise PlanError("criterion_ids must be unique lowercase kebab-case identifiers")
    return list(raw_ids)


def _valid_waivers(stage):
    valid = {}
    for waiver in stage.criterion_waivers:
        if not isinstance(waiver, dict):
            continue
        criterion = waiver.get("criterion")
        if (
            criterion in stage.criterion_ids
            and waiver.get("by") == "user"
            and isinstance(waiver.get("reason"), str)
            and waiver["reason"].strip()
            and isinstance(waiver.get("at"), str)
            and waiver["at"]
        ):
            valid[criterion] = waiver
    return valid


def _verified_criterion_ids(stage):
    verified = {
        entry.get("criterion")
        for entry in stage.verified
        if isinstance(entry, dict)
        and entry.get("exit") == 0
        and entry.get("criterion") in stage.criterion_ids
    }
    if (
        stage.criterion_contract < 2
        and stage.status in ("done", "skipped")
        and any(
            isinstance(entry, dict) and entry.get("exit") == 0
            for entry in stage.verified
        )
    ):
        verified.update(stage.criterion_ids)
    return verified


def criterion_rows_for_stage(stage):
    verified = _verified_criterion_ids(stage)
    waived = _valid_waivers(stage)
    rows = []
    for criterion_id, text in zip(stage.criterion_ids, stage.success_criteria):
        status = (
            "verified" if criterion_id in verified
            else "waived" if criterion_id in waived
            else "pending"
        )
        rows.append(
            {
                "id": criterion_id,
                "text": text,
                "status": status,
                "mark": {"verified": "✓", "waived": "~", "pending": "·"}[status],
                "waiver": waived.get(criterion_id),
                "benchmarkRequired": criterion_id in stage.benchmark_criteria,
            }
        )
    return rows


def _criterion_coverage_complete(stage):
    return all(row["status"] in ("verified", "waived") for row in criterion_rows_for_stage(stage))


def _validate_criteria(stages):
    for stage in stages:
        if not _has_criteria(stage):
            raise PlanError(f"stage {stage.id} requires nonempty success criteria")
        if len(stage.success_criteria) != len(set(stage.success_criteria)):
            raise PlanError(f"stage {stage.id} success criteria must be unique")
        stage.criterion_ids = _normalize_criterion_ids(
            stage.success_criteria, stage.criterion_ids
        )
        if not isinstance(stage.benchmark_criteria, list) or any(
            not isinstance(item, str) for item in stage.benchmark_criteria
        ):
            raise PlanError(
                f"benchmark_criteria for stage {stage.id} must be a list of criterion ids"
            )
        if len(stage.benchmark_criteria) != len(set(stage.benchmark_criteria)):
            raise PlanError(
                f"benchmark_criteria for stage {stage.id} must be unique"
            )
        unknown_benchmarks = [
            item
            for item in stage.benchmark_criteria
            if item not in stage.criterion_ids
        ]
        if unknown_benchmarks:
            raise PlanError(
                f"benchmark criterion {unknown_benchmarks[0]!r} is not declared "
                f"for stage {stage.id}"
            )
        if stage.criterion_waivers:
            raise PlanError(f"new stage {stage.id} cannot start with criterion waivers")
        stage.criterion_contract = 2


def _validate_approval_categories(stages):
    profiles = _agent_profiles()
    for stage in stages:
        categories = stage.approval_categories
        if not isinstance(categories, list):
            raise PlanError(
                f"approval_categories for stage {stage.id} must be a list"
            )
        if not all(
            isinstance(category, str) and category.strip()
            for category in categories
        ):
            raise PlanError(
                f"approval_categories for stage {stage.id} must contain strings"
            )
        if len(categories) != len(set(categories)):
            raise PlanError(
                f"duplicate approval category for stage {stage.id}"
            )
        allowed = profiles.get(stage.agent, {}).get("approvalCategories")
        if not isinstance(allowed, list):
            raise PlanError(
                f"cannot load approval categories for agent {stage.agent}"
            )
        for category in categories:
            if category not in allowed:
                raise PlanError(
                    f"unknown approval category for {stage.agent}: {category}"
                )
        if stage.approvals:
            raise PlanError(f"new stage {stage.id} cannot start with approval records")


def _pending_approvals(stage):
    if not isinstance(stage.approval_categories, list) or not all(
        isinstance(category, str) and category.strip()
        for category in stage.approval_categories
    ):
        raise PlanError(f"stage {stage.id} has invalid approval_categories")
    if not isinstance(stage.approvals, list):
        raise PlanError(f"stage {stage.id} has invalid approval records")
    approved = {
        record.get("category")
        for record in stage.approvals
        if isinstance(record, dict)
        and record.get("by") == "user"
        and isinstance(record.get("at"), str)
        and record.get("at")
    }
    return [
        category for category in stage.approval_categories
        if category not in approved
    ]


def approval_rows(root, name):
    delivery = load(root, name)
    rows = []
    for stage in delivery.stages:
        pending = set(_pending_approvals(stage))
        for category in stage.approval_categories:
            rows.append(
                {
                    "stage": stage.id,
                    "agent": stage.agent,
                    "category": category,
                    "status": "pending" if category in pending else "approved",
                }
            )
    return rows


def approve_stage_action(
    root, name, stage_id, category, *, approved_by="user"
):
    if approved_by != "user":
        raise PlanError("stage actions can only be approved by the user")
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next((item for item in delivery.stages if item.id == stage_id), None)
        if stage is None:
            raise PlanError(f"stage {stage_id} is missing")
        if stage.status != "queued":
            raise PlanError(f"stage {stage_id} is {stage.status}")
        if category not in stage.approval_categories:
            raise PlanError(
                f"approval category {category} was not declared for stage {stage_id}"
            )
        for record in stage.approvals:
            if (
                isinstance(record, dict)
                and record.get("category") == category
                and record.get("by") == "user"
                and isinstance(record.get("at"), str)
                and record.get("at")
            ):
                return record
        approval = {
            "category": category,
            "by": "user",
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        stage.approvals.append(approval)
        save(
            root,
            delivery,
            event_type="approval.granted",
            stage_id=stage.id,
            actor="user",
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return approval


def criterion_rows(root, name):
    delivery = load(root, name)
    return [
        {
            "stage": stage.id,
            "agent": stage.agent,
            "criteria": criterion_rows_for_stage(stage),
        }
        for stage in delivery.stages
    ]


def waive_stage_criterion(
    root,
    name,
    stage_id,
    criterion_id,
    reason,
    *,
    waived_by="user",
):
    if waived_by != "user":
        raise PlanError("criterion waivers can only be granted by the user")
    if not isinstance(reason, str) or not reason.strip():
        raise PlanError("criterion waiver requires a nonempty reason")
    reason = " ".join(reason.split())
    if len(reason) > 500:
        raise PlanError("criterion waiver reason exceeds 500 characters")
    lock_path = _state_lock_path(root, name)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next((item for item in delivery.stages if item.id == stage_id), None)
        if stage is None:
            raise PlanError(f"stage {stage_id} is missing")
        if stage.status not in ("queued", "running", "paused"):
            raise PlanError(f"stage {stage_id} is {stage.status}")
        if criterion_id not in stage.criterion_ids:
            raise PlanError(
                f"criterion {criterion_id} was not declared for stage {stage_id}"
            )
        for waiver in stage.criterion_waivers:
            if (
                isinstance(waiver, dict)
                and waiver.get("criterion") == criterion_id
                and waiver.get("by") == "user"
                and waiver.get("at")
            ):
                return waiver
        waiver = {
            "criterion": criterion_id,
            "reason": reason,
            "by": "user",
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        stage.criterion_waivers.append(waiver)
        save(
            root,
            delivery,
            event_type="criterion.waived",
            stage_id=stage.id,
            actor="user",
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return waiver


def _checkpoint_text(raw, label, *, limit, required=True):
    if not isinstance(raw, str):
        raise PlanError(f"checkpoint {label} must be text")
    normalized = " ".join(raw.split())
    if required and not normalized:
        raise PlanError(f"checkpoint {label} is required")
    if len(normalized) > limit:
        raise PlanError(f"checkpoint {label} exceeds {limit} characters")
    return normalized


def _normalize_checkpoint_options(options):
    if not isinstance(options, list) or not 2 <= len(options) <= 5:
        raise PlanError("checkpoint requires between 2 and 5 options")
    normalized = []
    for option in options:
        if not isinstance(option, dict) or set(option) != {"id", "label", "action"}:
            raise PlanError("checkpoint options require exactly id, label, and action")
        option_id = option.get("id")
        if not isinstance(option_id, str) or not _CHECKPOINT_ID.fullmatch(option_id):
            raise PlanError("checkpoint option ids must be lowercase kebab-case")
        action = option.get("action")
        if action not in _CHECKPOINT_POLICY["optionActions"]:
            raise PlanError("checkpoint option action must be continue or stop")
        normalized.append(
            {
                "id": option_id,
                "label": _checkpoint_text(
                    option.get("label"), "option label", limit=200
                ),
                "action": action,
            }
        )
    ids = [option["id"] for option in normalized]
    if len(ids) != len(set(ids)):
        raise PlanError("checkpoint option ids must be unique")
    return normalized


def _pending_checkpoint(delivery, stage_id=None):
    return next(
        (
            checkpoint
            for checkpoint in delivery.checkpoints
            if isinstance(checkpoint, dict)
            and checkpoint.get("status") == "pending"
            and (stage_id is None or checkpoint.get("stage") == stage_id)
        ),
        None,
    )


def checkpoint_rows(root, name):
    delivery = load(root, name)
    return list(delivery.checkpoints)


def loop_rows(root, name):
    delivery = load(root, name)
    return list(delivery.loop_events)


def open_checkpoint(
    root,
    name,
    stage_id,
    checkpoint_id,
    question,
    risk,
    options,
    recommended,
):
    if not isinstance(checkpoint_id, str) or not _CHECKPOINT_ID.fullmatch(checkpoint_id):
        raise PlanError("checkpoint id must be a lowercase kebab-case identifier")
    question = _checkpoint_text(question, "question", limit=500)
    risk = _checkpoint_text(risk, "risk", limit=500)
    options = _normalize_checkpoint_options(options)
    option_ids = {option["id"] for option in options}
    if recommended not in option_ids:
        raise PlanError("checkpoint recommended option must name a declared option")
    expected = {
        "id": checkpoint_id,
        "stage": stage_id,
        "question": question,
        "risk": risk,
        "options": options,
        "recommended": recommended,
    }
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next((item for item in delivery.stages if item.id == stage_id), None)
        if stage is None:
            raise PlanError(f"stage {stage_id} is missing")
        existing = next(
            (
                item for item in delivery.checkpoints
                if isinstance(item, dict) and item.get("id") == checkpoint_id
            ),
            None,
        )
        if existing is not None:
            actual = {key: existing.get(key) for key in expected}
            if existing.get("status") == "pending" and actual == expected:
                return existing
            raise PlanError(f"checkpoint id {checkpoint_id} already exists")
        pending = _pending_checkpoint(delivery, stage_id)
        if pending is not None:
            raise PlanError(
                f"stage {stage_id} already has pending checkpoint {pending['id']}"
            )
        if stage.status not in ("queued", "running"):
            raise PlanError(f"stage {stage_id} is {stage.status}")
        if stage.claimed_at:
            raise PlanError(
                f"stage {stage_id} requires completion telemetry before checkpoint"
            )
        checkpoint = {
            **expected,
            "status": "pending",
            "opened_by": "main",
            "opened_at": _now_utc().isoformat(timespec="seconds"),
            "answer": {},
        }
        delivery.checkpoints.append(checkpoint)
        stage.checkpoint_id = checkpoint_id
        _transition_stage(
            delivery,
            stage,
            "paused",
            source="checkpoint",
            reason=f"checkpoint opened: {checkpoint_id}",
            by="main",
        )
        save(
            root,
            delivery,
            event_type="checkpoint.opened",
            stage_id=stage.id,
            actor="main",
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return checkpoint


def resolve_checkpoint(
    root,
    name,
    checkpoint_id,
    option_id,
    *,
    note="",
    answered_by="user",
):
    if answered_by != "user":
        raise PlanError("checkpoints can only be answered by the user")
    note = _checkpoint_text(note, "answer note", limit=500, required=False)
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        checkpoint = next(
            (
                item for item in delivery.checkpoints
                if isinstance(item, dict) and item.get("id") == checkpoint_id
            ),
            None,
        )
        if checkpoint is None:
            raise PlanError(f"checkpoint {checkpoint_id} is missing")
        if checkpoint.get("status") == "resolved":
            answer = checkpoint.get("answer", {})
            if answer.get("option") == option_id and answer.get("note", "") == note:
                return checkpoint
            raise PlanError(f"checkpoint {checkpoint_id} is already resolved")
        if checkpoint.get("status") != "pending":
            raise PlanError(f"checkpoint {checkpoint_id} is invalid")
        option = next(
            (
                item for item in checkpoint.get("options", [])
                if isinstance(item, dict) and item.get("id") == option_id
            ),
            None,
        )
        if option is None:
            raise PlanError(
                f"checkpoint {checkpoint_id} option {option_id} is not declared"
            )
        stage = next(
            (item for item in delivery.stages if item.id == checkpoint.get("stage")),
            None,
        )
        if stage is None or stage.checkpoint_id != checkpoint_id or stage.status != "paused":
            raise PlanError(f"checkpoint {checkpoint_id} stage state is inconsistent")
        checkpoint["status"] = "resolved"
        checkpoint["answer"] = {
            "option": option["id"],
            "label": option["label"],
            "action": option["action"],
            "note": note,
            "by": "user",
            "at": _now_utc().isoformat(timespec="seconds"),
        }
        stage.checkpoint_id = ""
        if option["action"] == "stop":
            _transition_stage(
                delivery,
                stage,
                "failed",
                source="checkpoint",
                reason=f"checkpoint stopped: {checkpoint_id}",
                by="user",
            )
            delivery.status = "stopped"
        else:
            _transition_stage(
                delivery,
                stage,
                "queued",
                source="checkpoint",
                reason=f"checkpoint continued: {checkpoint_id}",
                by="user",
            )
        save(
            root,
            delivery,
            event_type="checkpoint.resolved",
            stage_id=stage.id,
            actor="user",
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return checkpoint


def _transition_stage(delivery, stage, to_status, *, source, reason, by):
    from_status = stage.status
    allowed = _STAGE_TRANSITIONS.get(from_status, frozenset())
    if to_status not in allowed:
        raise PlanError(
            f"illegal stage transition {stage.id}: {from_status} -> {to_status}"
        )
    if not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 500:
        raise PlanError("stage transition reason must be 1 to 500 characters")
    if not isinstance(source, str) or not source.strip() or len(source.strip()) > 64:
        raise PlanError("stage transition source must be 1 to 64 characters")
    if not isinstance(by, str) or not by.strip() or len(by.strip()) > 100:
        raise PlanError("stage transition actor must be 1 to 100 characters")
    event = {
        "stage": stage.id,
        "from": from_status,
        "to": to_status,
        "source": source.strip(),
        "reason": reason.strip(),
        "by": by.strip(),
        "at": _now_utc().isoformat(timespec="seconds"),
    }
    stage.status = to_status
    delivery.transition_events.append(event)
    return event


def transition_rows(root, name):
    delivery = load(root, name)
    return list(delivery.transition_events)


def retry_rows(root, name):
    delivery = load(root, name)
    return list(delivery.retry_events)


def _retry_event_seen(delivery, event_id):
    return next(
        (
            event
            for event in delivery.retry_events
            if isinstance(event, dict) and event.get("event_id") == event_id
        ),
        None,
    )


def _retry_text(value, label):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 500:
        raise PlanError(f"retry {label} must be 1 to 500 characters")
    if any(char in value for char in "\r\n"):
        raise PlanError(f"retry {label} must be a single line")
    return value.strip()


def _request_retry_unlocked(
    root,
    delivery,
    stage,
    *,
    source,
    reason,
    event_id,
    requested_by,
    observability_type="retry.requested",
):
    if requested_by != _RETRY_POLICY["requestAuthority"]:
        raise PlanError("stage retries can only be requested by the main thread")
    if source not in _RETRY_SOURCES:
        raise PlanError(
            "retry source must be one of: " + ", ".join(sorted(_RETRY_SOURCES))
        )
    reason = _retry_text(reason, "reason")
    if not isinstance(event_id, str) or not _RETRY_EVENT_ID.fullmatch(event_id):
        raise PlanError(
            "retry event id must use letters, numbers, dot, underscore, colon, or hyphen"
        )
    existing = _retry_event_seen(delivery, event_id)
    if existing is not None:
        expected = {
            "stage": stage.id,
            "source": source,
            "reason": reason,
            "by": requested_by,
        }
        if all(existing.get(key) == value for key, value in expected.items()):
            return existing
        raise PlanError(f"retry event id {event_id} already exists with different data")
    if delivery.status not in ("running", "done"):
        raise PlanError(f"delivery {delivery.name} is {delivery.status}")
    if stage.status not in ("running", "done"):
        raise PlanError(f"stage {stage.id} is {stage.status}; retry requires running or done")
    if stage.claimed_at:
        raise PlanError(
            f"stage {stage.id} requires completion telemetry before retry"
        )
    if _pending_checkpoint(delivery, stage.id) is not None:
        raise PlanError(f"stage {stage.id} has a pending checkpoint")

    exhausted = stage.reopens >= _RETRY_POLICY["maxRetries"]
    action = "stopped" if exhausted else "queued"
    event = {
        "stage": stage.id,
        "attempt": max(stage.attempts, 1),
        "source": source,
        "reason": reason,
        "event_id": event_id,
        "action": action,
        "by": requested_by,
        "at": _now_utc().isoformat(timespec="seconds"),
    }
    delivery.retry_events.append(event)
    if exhausted:
        _transition_stage(
            delivery,
            stage,
            _RETRY_POLICY["exhaustedStageStatus"],
            source=f"retry:{source}",
            reason=f"retry exhausted: {reason}",
            by=requested_by,
        )
        stage.retry_reason = reason
        stage.retry_source = source
        delivery.status = _RETRY_POLICY["exhaustedDeliveryStatus"]
    else:
        _transition_stage(
            delivery,
            stage,
            _RETRY_POLICY["retryStatus"],
            source=f"retry:{source}",
            reason=reason,
            by=requested_by,
        )
        stage.reopens += 1
        stage.did = []
        stage.verified = []
        stage.flags = []
        stage.awaiting_pair = False
        stage.claim_usage = {}
        stage.loop_history = []
        stage.loop_detected_reason = ""
        stage.retry_reason = reason
        stage.retry_source = source
        delivery.status = "running"
        delivery.cap = max(delivery.cap, delivery.spawns + 1)
    save(
        root,
        delivery,
        event_type=observability_type,
        stage_id=stage.id,
        actor=requested_by,
    )
    write_views(root, delivery, not_checked=delivery.done_when or "none")
    return event


def request_retry(
    root,
    name,
    stage_id,
    *,
    source,
    reason,
    event_id,
    requested_by="main",
):
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next((item for item in delivery.stages if item.id == stage_id), None)
        if stage is None:
            raise PlanError(f"stage {stage_id} is missing")
        return _request_retry_unlocked(
            root,
            delivery,
            stage,
            source=source,
            reason=reason,
            event_id=event_id,
            requested_by=requested_by,
        )


def _recovery_event_seen(delivery, event_id):
    return next(
        (
            event
            for event in delivery.recovery_events
            if isinstance(event, dict) and event.get("event_id") == event_id
        ),
        None,
    )


def recovery_rows(root, name):
    delivery = load(root, name)
    return {
        "delivery_status": delivery.status,
        "active_claims": [
            {
                "stage": stage.id,
                "agent": stage.agent,
                "attempt": stage.attempts,
                "claimed_at": stage.claimed_at,
                "last_activity_at": stage.last_activity_at,
            }
            for stage in delivery.stages
            if stage.status == "running" and stage.claimed_at
        ],
        "events": list(delivery.recovery_events),
    }


def interrupt_stage(
    root,
    name,
    stage_id,
    *,
    source,
    reason,
    event_id,
    recorded_by="main",
    now=None,
):
    """Freeze one stranded claim at its last kernel-observed activity."""
    if recorded_by != _RECOVERY_POLICY["interruptAuthority"]:
        raise PlanError("stage interruption can only be recorded by the main thread")
    if source not in _RECOVERY_SOURCES:
        raise PlanError(
            "recovery source must be one of: "
            + ", ".join(sorted(_RECOVERY_SOURCES))
        )
    reason = _retry_text(reason, "recovery reason")
    if not isinstance(event_id, str) or not _RETRY_EVENT_ID.fullmatch(event_id):
        raise PlanError(
            "recovery event id must use letters, numbers, dot, underscore, colon, or hyphen"
        )
    observed_at = now or _now_utc()
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next((item for item in delivery.stages if item.id == stage_id), None)
        if stage is None:
            raise PlanError(f"stage {stage_id} is missing")
        existing = _recovery_event_seen(delivery, event_id)
        if existing is not None:
            expected = {
                "stage": stage.id,
                "source": source,
                "reason": reason,
                "recorded_by": recorded_by,
            }
            if all(existing.get(key) == value for key, value in expected.items()):
                return existing
            raise PlanError(
                f"recovery event id {event_id} already exists with different data"
            )
        if delivery.status not in ("running", "interrupted"):
            raise PlanError(f"delivery {delivery.name} is {delivery.status}")
        if stage.status != "running" or not stage.claimed_at:
            raise PlanError(
                f"stage {stage.id} is not an actively claimed running stage"
            )
        claimed_at = _parse_utc_timestamp(
            stage.claimed_at, label=f"stage {stage.id} claimed_at"
        )
        activity_raw = stage.last_activity_at or stage.claimed_at
        activity_at = _parse_utc_timestamp(
            activity_raw, label=f"stage {stage.id} last_activity_at"
        )
        if activity_at < claimed_at:
            raise PlanError(f"stage {stage.id} last activity predates its claim")
        if activity_at > observed_at:
            raise PlanError(f"stage {stage.id} last activity is in the future")
        accounted_seconds = max(0.0, (activity_at - claimed_at).total_seconds())
        stage.usage["seconds"] += accounted_seconds
        stage.claimed_at = ""
        stage.claim_usage = {}
        event = {
            "stage": stage.id,
            "attempt": max(stage.attempts, 1),
            "source": source,
            "reason": reason,
            "event_id": event_id,
            "status": "pending",
            "recorded_by": recorded_by,
            "recorded_at": observed_at.isoformat(timespec="seconds"),
            "interrupted_at": activity_at.isoformat(timespec="seconds"),
            "accounted_seconds": round(accounted_seconds, 3),
            "unavailable_metrics": list(
                _RECOVERY_POLICY["unknownCompletionMetrics"]
            ),
            "resolution": {},
        }
        delivery.recovery_events.append(event)
        if stage.usage["seconds"] >= stage.budget["max_seconds"]:
            _transition_stage(
                delivery,
                stage,
                "budget_exceeded",
                source="recovery",
                reason="known activity reached budget max_seconds before interruption",
                by="kernel",
            )
            stage.budget_exceeded_reason = "max_seconds"
            event["status"] = "budget_exceeded"
            delivery.status = "budget_exceeded"
        else:
            _transition_stage(
                delivery,
                stage,
                _RECOVERY_POLICY["interruptedStatus"],
                source=f"recovery:{source}",
                reason=reason,
                by=recorded_by,
            )
            stage.recovery_event_id = event_id
            stage.recovery_reason = reason
            stage.recovery_source = source
            if not any(item.status == "running" for item in delivery.stages):
                delivery.status = "interrupted"
        save(
            root,
            delivery,
            event_type="recovery.interrupted",
            stage_id=stage.id,
            actor=recorded_by,
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return event


def resolve_recovery(
    root,
    name,
    event_id,
    *,
    action,
    note="",
    resolved_by="main",
):
    if resolved_by != _RECOVERY_POLICY["resolveAuthority"]:
        raise PlanError("interruption recovery can only be resolved by the main thread")
    if action not in ("continue", "stop"):
        raise PlanError("recovery action must be continue or stop")
    if not isinstance(note, str) or len(note.strip()) > 500:
        raise PlanError("recovery note must be at most 500 characters")
    if any(char in note for char in "\r\n"):
        raise PlanError("recovery note must be a single line")
    note = note.strip()
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        event = _recovery_event_seen(delivery, event_id)
        if event is None:
            raise PlanError(f"recovery event {event_id} is missing")
        resolution = event.get("resolution") or {}
        if resolution:
            expected = {
                "action": action,
                "note": note,
                "by": resolved_by,
            }
            if all(resolution.get(key) == value for key, value in expected.items()):
                return event
            raise PlanError(f"recovery event {event_id} is already resolved")
        if event.get("status") != "pending":
            raise PlanError(
                f"recovery event {event_id} is {event.get('status', 'invalid')}"
            )
        stage = next(
            (item for item in delivery.stages if item.id == event.get("stage")),
            None,
        )
        if (
            stage is None
            or stage.status != _RECOVERY_POLICY["interruptedStatus"]
            or stage.recovery_event_id != event_id
        ):
            raise PlanError(f"recovery event {event_id} does not own an interrupted stage")
        if action == "stop":
            _transition_stage(
                delivery,
                stage,
                _RECOVERY_POLICY["stopStageStatus"],
                source="recovery-resolution",
                reason=f"interrupted stage stopped: {note or event['reason']}",
                by=resolved_by,
            )
            event["status"] = "stopped"
            delivery.status = _RECOVERY_POLICY["stopDeliveryStatus"]
        else:
            _transition_stage(
                delivery,
                stage,
                _RECOVERY_POLICY["continueStatus"],
                source="recovery-resolution",
                reason=f"interrupted stage continued: {note or event['reason']}",
                by=resolved_by,
            )
            stage.loop_history = []
            stage.loop_detected_reason = ""
            event["status"] = "continued"
            delivery.status = (
                "interrupted"
                if any(item.status == "interrupted" for item in delivery.stages)
                else "running"
            )
        event["resolution"] = {
            "action": action,
            "note": note,
            "by": resolved_by,
            "at": _now_utc().isoformat(timespec="seconds"),
        }
        save(
            root,
            delivery,
            event_type="recovery.resolved",
            stage_id=stage.id,
            actor=resolved_by,
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return event


def _active_budget_targets(root, agent):
    base = pathlib.Path(root) / "docs" / "delivery"
    if not base.is_dir():
        return []
    targets = []
    for state_path in sorted(base.glob("*/kernel.json")):
        delivery = load(root, state_path.parent.name)
        if delivery.status != "running":
            continue
        for stage in delivery.stages:
            if stage.agent == agent and stage.status == "running":
                targets.append((delivery.name, stage.id))
    return targets


def _budget_target(root, agent):
    targets = _active_budget_targets(root, agent)
    if len(targets) > 1:
        raise PlanError(f"more than one running stage exists for agent {agent}")
    return targets[0] if targets else None


def record_worker_event(root, agent, worker_id, phase, *, expected_target=None):
    """Attach a worker lifecycle event to the current claim without changing its status."""
    kind = _WORKER_EVENTS[phase]
    worker_hash = hashlib.sha256(worker_id.encode("utf-8")).hexdigest()
    target = _budget_target(root, agent)
    if target is None or (expected_target is not None and target != expected_target):
        return
    name, stage_id = target
    with _file_lock(_state_lock_path(root, name)):
        delivery = load(root, name)
        stage = next(item for item in delivery.stages if item.id == stage_id)
        if delivery.status != "running" or stage.status != "running" or stage.agent != agent:
            return
        events = delivery.observability_events
        # Reject duplicate delivery of a hook and late stops from earlier attempts.
        if any(event.get("workerHash") == worker_hash and event["type"] == kind
               for event in events):
            return
        claim = next((event["seq"] for event in reversed(events)
                      if event["stage"] == stage_id and event["type"] == "stage.claimed"), 0)
        if not claim:
            return
        started = next((event for event in events[claim:]
                        if event["stage"] == stage_id and event["type"] == _WORKER_EVENTS["start"]), None)
        if phase == "start":
            if started is not None or not stage.claimed_at:
                return
        elif started is None or started["workerHash"] != worker_hash:
            return
        save(root, delivery, event_type=kind, stage_id=stage_id, actor=agent,
             worker_hash=worker_hash)


def _budget_event_seen(stage, event_id):
    return bool(event_id) and event_id in stage.budget_events


def _remember_budget_event(stage, event_id):
    if not event_id:
        return
    stage.budget_events.append(str(event_id))
    stage.budget_events = stage.budget_events[-128:]


def _mark_budget_exceeded(root, delivery, stage, reason, *, now):
    if stage.claimed_at:
        stage.usage["seconds"] = _active_seconds(stage, now)
    stage.claimed_at = ""
    _transition_stage(
        delivery,
        stage,
        "budget_exceeded",
        source="budget",
        reason=f"budget exceeded: {reason}",
        by="kernel",
    )
    stage.budget_exceeded_reason = reason
    delivery.status = "budget_exceeded"
    save(
        root,
        delivery,
        event_type="budget.exceeded",
        stage_id=stage.id,
        actor="kernel",
    )
    write_views(root, delivery, not_checked=delivery.done_when or "none")


def _mark_loop_detected(root, delivery, stage, history, cycle_length, *, now):
    repeats = _LOOP_POLICY["repeatThreshold"]
    pattern = history[-cycle_length:]
    fingerprint = hashlib.sha256(
        ":".join(entry["signature"] for entry in pattern).encode("ascii")
    ).hexdigest()[:16]
    reason = f"{cycle_length}-step-cycle-x{repeats}"
    if stage.claimed_at:
        stage.usage["seconds"] = _active_seconds(stage, now)
    stage.claimed_at = ""
    _transition_stage(
        delivery,
        stage,
        _LOOP_POLICY["terminalStageStatus"],
        source="loop",
        reason=f"unproductive loop: {reason}",
        by="kernel",
    )
    stage.loop_history = history[-_LOOP_POLICY["historyLimit"]:]
    stage.loop_detected_reason = reason
    delivery.status = _LOOP_POLICY["terminalDeliveryStatus"]
    delivery.loop_events.append(
        {
            "stage": stage.id,
            "cycle_length": cycle_length,
            "repeats": repeats,
            "tools": [entry["tool"] for entry in pattern],
            "fingerprint": fingerprint,
            "at": now.isoformat(timespec="seconds"),
        }
    )
    save(
        root,
        delivery,
        event_type="loop.detected",
        stage_id=stage.id,
        actor="kernel",
    )
    write_views(root, delivery, not_checked=delivery.done_when or "none")


def meter_tool_call(
    root,
    agent,
    *,
    event_id="",
    tool_name="",
    signature="",
    now=None,
):
    """Persist budgets and stop repeated exact tool-call cycles pre-execution."""
    if bool(tool_name) != bool(signature):
        raise PlanError("loop detection requires both tool name and signature")
    if signature and not _TOOL_SIGNATURE.fullmatch(signature):
        raise PlanError("loop detection signature must be a SHA-256 digest")
    if tool_name and (
        len(tool_name) > 100 or any(char in tool_name for char in "\r\n")
    ):
        raise PlanError("loop detection tool name is invalid")
    target = _budget_target(root, agent)
    if target is None:
        return None
    name, stage_id = target
    lock_path = _state_lock_path(root, name)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next(
            (
                item for item in delivery.stages
                if item.id == stage_id
                and item.agent == agent
                and item.status == "running"
            ),
            None,
        )
        if stage is None or delivery.status != "running":
            raise PlanError(f"running budget stage disappeared for agent {agent}")
        if _budget_event_seen(stage, event_id):
            return stage
        observed_at = now or _now_utc()
        stage.last_activity_at = observed_at.isoformat(timespec="seconds")
        elapsed = _active_seconds(stage, observed_at)
        if elapsed >= stage.budget["max_seconds"]:
            _mark_budget_exceeded(
                root, delivery, stage, "max_seconds", now=observed_at
            )
            raise PlanError(f"stage {stage.id} exceeded budget max_seconds")
        if stage.usage["tool_calls"] >= stage.budget["max_tool_calls"]:
            _mark_budget_exceeded(
                root, delivery, stage, "max_tool_calls", now=observed_at
            )
            raise PlanError(f"stage {stage.id} exceeded budget max_tool_calls")
        if signature:
            history = [
                *stage.loop_history,
                {
                    "signature": signature,
                    "tool": tool_name,
                    "at": observed_at.isoformat(timespec="seconds"),
                },
            ]
            cycle_length = _repeated_tool_cycle(history)
            if cycle_length:
                _remember_budget_event(stage, event_id)
                _mark_loop_detected(
                    root,
                    delivery,
                    stage,
                    history,
                    cycle_length,
                    now=observed_at,
                )
                raise PlanError(
                    f"stage {stage.id} stopped: unproductive {cycle_length}-step "
                    f"tool cycle repeated {_LOOP_POLICY['repeatThreshold']} times"
                )
            stage.loop_history = history[-_LOOP_POLICY["historyLimit"]:]
        stage.usage["tool_calls"] += 1
        _remember_budget_event(stage, event_id)
        save(
            root,
            delivery,
            event_type="tool.metered",
            stage_id=stage.id,
            actor=agent,
        )
        return stage


def stop_stage_for_budget(root, agent, reason, *, event_id="", now=None):
    """Fail closed when required runtime budget evidence is unavailable."""
    target = _budget_target(root, agent)
    if target is None:
        return None
    name, stage_id = target
    lock_path = _state_lock_path(root, name)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next(
            (
                item for item in delivery.stages
                if item.id == stage_id
                and item.agent == agent
                and item.status == "running"
            ),
            None,
        )
        if stage is None or delivery.status != "running":
            raise PlanError(f"running budget stage disappeared for agent {agent}")
        if _budget_event_seen(stage, event_id):
            return stage
        _remember_budget_event(stage, event_id)
        _mark_budget_exceeded(
            root, delivery, stage, str(reason), now=now or _now_utc()
        )
        return stage


def record_stage_usage(
    root,
    agent,
    metrics,
    *,
    event_id="",
    now=None,
    expected_target=None,
):
    """Record completion telemetry and stop a stage that crossed a ceiling."""
    required = {"seconds", "tool_calls", "turns", "tokens", "cost_usd"}
    if not isinstance(metrics, dict) or set(metrics) != required:
        raise PlanError("budget telemetry must contain all five usage dimensions")
    normalized = _normalize_usage(metrics)
    target = _budget_target(root, agent)
    if expected_target is not None and target != expected_target:
        return None
    if target is None:
        return None
    name, stage_id = target
    lock_path = _state_lock_path(root, name)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next(
            (
                item for item in delivery.stages
                if item.id == stage_id
                and item.agent == agent
                and item.status == "running"
            ),
            None,
        )
        if stage is None or delivery.status != "running":
            raise PlanError(f"running budget stage disappeared for agent {agent}")
        if _budget_event_seen(stage, event_id):
            return stage
        observed_at = now or _now_utc()
        stage.last_activity_at = observed_at.isoformat(timespec="seconds")
        current_seconds = 0.0
        if stage.claimed_at:
            current_seconds = max(
                0.0,
                (
                    observed_at
                    - _parse_utc_timestamp(
                        stage.claimed_at,
                        label=f"stage {stage.id} claimed_at",
                    )
                ).total_seconds(),
            )
        stage.usage["seconds"] += max(current_seconds, normalized["seconds"])
        claim_usage = stage.claim_usage or dict(_EMPTY_USAGE)
        metered_calls = max(
            0, stage.usage["tool_calls"] - claim_usage["tool_calls"]
        )
        stage.usage["tool_calls"] = (
            claim_usage["tool_calls"]
            + max(metered_calls, normalized["tool_calls"])
        )
        stage.usage["turns"] += normalized["turns"]
        stage.usage["tokens"] += normalized["tokens"]
        stage.usage["cost_usd"] += normalized["cost_usd"]
        stage.claimed_at = ""
        _remember_budget_event(stage, event_id)
        reason = _usage_budget_reason(stage)
        if reason:
            _mark_budget_exceeded(root, delivery, stage, reason, now=observed_at)
            raise PlanError(f"stage {stage.id} exceeded budget {reason}")
        save(
            root,
            delivery,
            event_type="usage.recorded",
            stage_id=stage.id,
            actor="main",
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return stage


def budget_rows(root, name):
    delivery = load(root, name)
    return [
        {
            "stage": stage.id,
            "agent": stage.agent,
            "status": stage.status,
            "budget": stage.budget,
            "usage": stage.usage,
            "reason": stage.budget_exceeded_reason or None,
        }
        for stage in delivery.stages
    ]


def _validate_owned_paths(stages):
    mutations = _agent_mutations()
    for stage in stages:
        if not isinstance(stage.owned_paths, list):
            raise PlanError(f"owned_paths for stage {stage.id} must be a list")
        if mutations.get(stage.agent) != "deny" and not stage.owned_paths:
            raise PlanError(
                f"stage {stage.id} for mutation-capable agent {stage.agent} "
                "requires at least one owned path"
            )
        seen = set()
        for owned_path in stage.owned_paths:
            if not isinstance(owned_path, str):
                raise PlanError(f"invalid owned path for stage {stage.id}: {owned_path!r}")
            path = pathlib.PurePosixPath(owned_path)
            if path.is_absolute() or ".." in path.parts or not owned_path.strip():
                raise PlanError(f"invalid owned path for stage {stage.id}: {owned_path}")
            normalized = path.as_posix()
            if normalized in seen:
                raise PlanError(f"duplicate owned path for stage {stage.id}: {owned_path}")
            seen.add(normalized)


def _validate_feedback_checks(stages):
    owners = {}
    for stage in stages:
        if not isinstance(stage.feedback_checks, list):
            raise PlanError(f"feedback_checks for stage {stage.id} must be a list")
        local = set()
        normalized = []
        for raw in stage.feedback_checks:
            if (
                not isinstance(raw, str)
                or not raw.strip()
                or len(raw.strip()) > 200
                or any(char in raw for char in "\r\n")
            ):
                raise PlanError(f"invalid feedback check for stage {stage.id}")
            check = raw.strip()
            if check in local:
                raise PlanError(f"duplicate feedback check for stage {stage.id}: {check}")
            if check in owners:
                raise PlanError(
                    f"feedback check {check} belongs to both {owners[check]} and {stage.id}"
                )
            local.add(check)
            normalized.append(check)
            owners[check] = stage.id
        stage.feedback_checks = normalized


def _validate_stages(stages):
    if not stages:
        raise PlanError("plan requires at least one stage")
    ids = [stage.id for stage in stages]
    if any(not isinstance(stage_id, str) or not stage_id.strip() for stage_id in ids):
        raise PlanError("stage ids must be nonempty strings")
    for stage_id in ids:
        _safe_identifier(stage_id, "stage id")
    if len(ids) != len(set(ids)):
        raise PlanError("stage ids must be unique")
    by_id = {stage.id: stage for stage in stages}
    for stage in stages:
        if stage.agent not in AGENTS:
            raise PlanError(f"unknown stage agent {stage.agent}")
        missing = [dep for dep in stage.depends_on if dep not in by_id]
        if missing:
            raise PlanError(f"stage {stage.id} has unknown dependency {missing[0]}")

    visiting = set()
    visited = set()

    def visit(stage_id):
        if stage_id in visiting:
            raise PlanError("stage dependency graph contains a cycle")
        if stage_id in visited:
            return
        visiting.add(stage_id)
        for dependency in by_id[stage_id].depends_on:
            visit(dependency)
        visiting.remove(stage_id)
        visited.add(stage_id)

    for stage_id in ids:
        visit(stage_id)
    _validate_criteria(stages)
    _validate_approval_categories(stages)
    _validate_budgets(stages)
    _validate_feedback_checks(stages)


def _wip_count(root, sprint):
    return _wip_count_impl(root, sprint, load_delivery=load)


def _attach_sprint(root, name, sprint_id):
    return _attach_sprint_impl(root, name, sprint_id, load_delivery=load)


def _remember_story(root, sprint_id, name):
    return _remember_story_impl(root, sprint_id, name, load_delivery=load)


def plan(
    *, root, name, done_when, stages, sprint="", issue=0, runner=None,
    max_parallel=3
):
    if _state_path(root, name).is_file():
        existing = load(root, name)
        existing.rules_printed = _approved_rules(root, existing.stages)
        save(root, existing)
        write_views(root, existing, not_checked=existing.done_when or "none")
        return existing
    _validate_stages(stages)
    if not done_when.strip() or any(not _has_criteria(stage) for stage in stages):
        raise PlanError("plan requires nonempty done_when and success criteria")
    if not isinstance(max_parallel, int) or not 1 <= max_parallel <= 8:
        raise PlanError("max_parallel must be between 1 and 8")
    _validate_owned_paths(stages)
    issue_data = {}
    if issue:
        if runner is None or not hasattr(runner, "capture"):
            raise PlanError("plan --issue requires a runner with capture")
        cmd = ["gh", "issue", "view", str(int(issue)), "--json", "number,title,url"]
        code, out = runner.capture(root, cmd)
        if code != 0:
            raise PlanError(f"gh issue view exited {code}")
        try:
            payload = json.loads(out)
        except json.JSONDecodeError as exc:
            raise PlanError("gh issue view returned malformed JSON") from exc
        if int(payload["number"]) != int(issue):
            raise PlanError("gh issue number does not match")
        issue_data = {
            "number": int(payload["number"]),
            "title": payload["title"],
            "url": payload["url"],
        }
    sprint_id = _attach_sprint(root, name, sprint)
    delivery = Delivery(
        name=name,
        done_when=done_when,
        cap=len(stages) + 2,
        status="running",
        stages=list(stages),
        spawns=0,
        sprint=sprint_id,
        issue=issue_data,
        max_parallel=max_parallel,
    )
    delivery.rules_printed = _approved_rules(root, delivery.stages)
    save(root, delivery, event_type="delivery.planned", actor="main")
    write_views(root, delivery, not_checked=done_when or "none")
    _remember_story(root, sprint_id, name)
    return delivery


def _dod_met(delivery):
    if _pending_checkpoint(delivery) is not None:
        return False
    if not all(stage.status in ("done", "skipped") for stage in delivery.stages):
        return False
    return all(
        stage.status == "skipped"
        or _criterion_coverage_complete(stage)
        for stage in delivery.stages
    )


def record_pr(root, name, number, runner):
    delivery = load(root, name)
    if not delivery.issue:
        raise PlanError("record_pr requires a delivery issue")
    repo_cmd = ["gh", "repo", "view", "--json", "nameWithOwner"]
    code, out = runner.capture(root, repo_cmd)
    if code != 0:
        raise PlanError(f"gh repo view exited {code}")
    try:
        repo_payload = json.loads(out)
        repo = repo_payload["nameWithOwner"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise PlanError("gh repo view returned malformed JSON") from exc
    pr_cmd = ["gh", "pr", "view", str(int(number)), "--json", "number,url,state"]
    code, out = runner.capture(root, pr_cmd)
    if code != 0:
        raise PlanError(f"gh pr view exited {code}")
    try:
        pr_payload = json.loads(out)
        pr_data = {
            "number": int(pr_payload["number"]),
            "url": pr_payload["url"],
            "state": str(pr_payload["state"]).lower(),
        }
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise PlanError("gh pr view returned malformed JSON") from exc
    delivery.repo = repo
    delivery.pr = pr_data
    if pr_data["state"] == "open" and _dod_met(delivery):
        delivery.status = "done"
    save(root, delivery, event_type="pr.recorded", actor="main")
    write_views(root, delivery, not_checked=delivery.done_when or "none")
    return delivery


def _external_retry_event_id(source, value):
    digest = hashlib.sha256(f"{source}:{value}".encode("utf-8")).hexdigest()[:20]
    return f"{source}:{digest}"


def _feedback_event_seen(delivery, event_id):
    return next(
        (
            event
            for event in delivery.feedback_events
            if isinstance(event, dict) and event.get("event_id") == event_id
        ),
        None,
    )


def feedback_rows(root, name):
    delivery = load(root, name)
    return {
        "delivery_status": delivery.status,
        "routes": [
            {"kind": "check", "selector": check, "stage": stage.id}
            for stage in delivery.stages
            for check in stage.feedback_checks
        ],
        "events": list(delivery.feedback_events),
    }


def _feedback_owned_depth(stage, raw_path):
    if not isinstance(raw_path, str) or not raw_path.strip():
        return -1
    path = pathlib.PurePosixPath(raw_path)
    if path.is_absolute() or ".." in path.parts:
        return -1
    best = -1
    for raw_owned in stage.owned_paths:
        owned = pathlib.PurePosixPath(raw_owned)
        if owned == pathlib.PurePosixPath("."):
            best = max(best, 0)
            continue
        try:
            path.relative_to(owned)
        except ValueError:
            continue
        best = max(best, len(owned.parts))
    return best


def _feedback_owner(delivery, *, kind, check="", path=""):
    if kind == "check":
        matches = [stage for stage in delivery.stages if check in stage.feedback_checks]
        return matches[0] if len(matches) == 1 else None
    ranked = [
        (depth, stage)
        for stage in delivery.stages
        if (depth := _feedback_owned_depth(stage, path)) >= 0
    ]
    if not ranked:
        return None
    best = max(depth for depth, _stage in ranked)
    matches = [stage for depth, stage in ranked if depth == best]
    return matches[0] if len(matches) == 1 else None


def _pending_feedback_route(delivery):
    return next(
        (
            event
            for event in delivery.feedback_events
            if event.get("status") == _FEEDBACK_POLICY["unroutedStatus"]
        ),
        None,
    )


def _feedback_result(event, *, duplicate=False):
    action = "noop" if duplicate else event.get("action") or event["status"]
    result = {
        "action": action,
        "event_id": event["event_id"],
        "stage": event.get("stage") or None,
    }
    if event.get("check"):
        result["check"] = event["check"]
    if event.get("comment"):
        result["comment"] = event["comment"]
    return result


def _activate_feedback_unlocked(root, delivery, event, stage, *, route):
    event["stage"] = stage.id
    event["route"] = route
    if event["event_id"] not in stage.feedback_event_ids:
        stage.feedback_event_ids.append(event["event_id"])
    if event["kind"] == "check" and event["check"] not in delivery.seen_checks:
        delivery.seen_checks.append(event["check"])
    if event["kind"] == "review" and event["comment"] not in delivery.seen_comments:
        delivery.seen_comments.append(event["comment"])

    if stage.status in ("queued", "running"):
        event["status"] = _FEEDBACK_POLICY["openStatus"]
        event["action"] = "attached"
        save(
            root,
            delivery,
            event_type="feedback.recorded",
            stage_id=stage.id,
            actor="main",
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return event
    if stage.status == "done":
        exhausted = stage.reopens >= _RETRY_POLICY["maxRetries"]
        event["status"] = (
            _FEEDBACK_POLICY["stoppedStatus"]
            if exhausted
            else _FEEDBACK_POLICY["openStatus"]
        )
        event["action"] = "stopped" if exhausted else "reopen"
        _request_retry_unlocked(
            root,
            delivery,
            stage,
            source="ci" if event["kind"] == "check" else "review",
            reason=event["summary"],
            event_id=event["event_id"],
            requested_by="main",
            observability_type="feedback.recorded",
        )
        return event
    event["status"] = _FEEDBACK_POLICY["stoppedStatus"]
    event["action"] = "stopped"
    save(
        root,
        delivery,
        event_type="feedback.recorded",
        stage_id=stage.id,
        actor="main",
    )
    write_views(root, delivery, not_checked=delivery.done_when or "none")
    return event


def _record_feedback(root, name, payload, *, asserted_stage=""):
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        existing = _feedback_event_seen(delivery, payload["event_id"])
        if existing is not None:
            if asserted_stage and existing.get("stage") not in ("", None, asserted_stage):
                raise PlanError(
                    f"feedback {payload['event_id']} belongs to stage {existing['stage']}"
                )
            return _feedback_result(existing, duplicate=True)
        owner = _feedback_owner(
            delivery,
            kind=payload["kind"],
            check=payload.get("check", ""),
            path=payload.get("path", ""),
        )
        if owner is not None and asserted_stage and owner.id != asserted_stage:
            raise PlanError(
                f"feedback {payload['event_id']} belongs to stage {owner.id}, not {asserted_stage}"
            )
        event = {
            **payload,
            "stage": owner.id if owner is not None else "",
            "status": _FEEDBACK_POLICY["unroutedStatus"],
            "route": "none",
            "action": "route_required",
            "first_seen_at": _now_utc().isoformat(timespec="seconds"),
            "resolved_at": "",
            "resolved_by": "",
            "resolved_attempt": 0,
        }
        delivery.feedback_events.append(event)
        if owner is None:
            save(
                root,
                delivery,
                event_type="feedback.recorded",
                actor="main",
            )
            write_views(root, delivery, not_checked=delivery.done_when or "none")
            return _feedback_result(event)
        route = "declared-check" if event["kind"] == "check" else "owned-path"
        _activate_feedback_unlocked(root, delivery, event, owner, route=route)
        return _feedback_result(event)


def assign_feedback(root, name, event_id, stage_id, *, assigned_by="main"):
    if assigned_by != _FEEDBACK_POLICY["assignAuthority"]:
        raise PlanError("feedback routes can only be assigned by the main thread")
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        event = _feedback_event_seen(delivery, event_id)
        if event is None:
            raise PlanError(f"feedback event {event_id} is missing")
        if event.get("status") != _FEEDBACK_POLICY["unroutedStatus"]:
            if event.get("stage") == stage_id:
                return _feedback_result(event, duplicate=True)
            raise PlanError(f"feedback event {event_id} is already routed")
        stage = next((item for item in delivery.stages if item.id == stage_id), None)
        if stage is None:
            raise PlanError(f"stage {stage_id} is missing")
        if event["kind"] == "review":
            owner = _feedback_owner(delivery, kind="review", path=event.get("path", ""))
            if owner is None or owner.id != stage.id:
                raise PlanError(
                    f"review feedback path is not owned by stage {stage.id}"
                )
        else:
            owner = _feedback_owner(delivery, kind="check", check=event["check"])
            if owner is not None and owner.id != stage.id:
                raise PlanError(
                    f"check {event['check']} is already routed to stage {owner.id}"
                )
            if event["check"] not in stage.feedback_checks:
                stage.feedback_checks.append(event["check"])
        _activate_feedback_unlocked(
            root, delivery, event, stage, route="main-assignment"
        )
        return _feedback_result(event)


def _check_rows(root, number, runner):
    cmd = ["gh", "pr", "checks", str(number), "--json", "name,bucket,link"]
    code, out = runner.capture(root, cmd)
    if code != 0:
        raise PlanError(f"gh pr checks exited {code}")
    try:
        payload = json.loads(out)
    except json.JSONDecodeError as exc:
        raise PlanError("gh pr checks returned malformed JSON") from exc
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise PlanError("gh pr checks returned malformed JSON")
    return payload


def _review_rows(root, delivery, number, runner):
    if not _REPO_RE.fullmatch(delivery.repo or ""):
        raise PlanError("repo must be owner/name")
    cmd = ["gh", "api", f"repos/{delivery.repo}/pulls/{number}/comments"]
    code, out = runner.capture(root, cmd)
    if code != 0:
        raise PlanError(f"gh api comments exited {code}")
    try:
        payload = json.loads(out)
    except json.JSONDecodeError as exc:
        raise PlanError("gh api comments returned malformed JSON") from exc
    if not isinstance(payload, list) or any(not isinstance(item, dict) for item in payload):
        raise PlanError("gh api comments returned malformed JSON")
    return payload


def _check_feedback_payload(item):
    check = str(item.get("name") or "").strip()
    link = str(item.get("link") or check).strip()
    if not check:
        raise PlanError("CI check name is missing")
    return {
        "event_id": _external_retry_event_id("ci", link),
        "kind": "check",
        "external_id": link,
        "summary": f"failing CI check: {check}",
        "check": check,
        "comment": "",
        "path": "",
        "line": 0,
        "url": link if link != check else "",
    }


def _review_feedback_payload(item):
    comment = str(item.get("id") or "").strip()
    if not comment:
        raise PlanError("review comment id is missing")
    line = item.get("line") or item.get("original_line") or 0
    if isinstance(line, bool) or not isinstance(line, int) or line < 0:
        line = 0
    return {
        "event_id": f"review:{comment}",
        "kind": "review",
        "external_id": comment,
        "summary": f"review comment requires changes: {comment}",
        "check": "",
        "comment": comment,
        "path": str(item.get("path") or ""),
        "line": line,
        "url": str(item.get("html_url") or ""),
    }


def ingest(root, name, *, kind, runner, stage_id="", check="", comment=""):
    delivery = load(root, name)
    if not delivery.issue or not delivery.pr.get("number"):
        raise PlanError("ingest requires issue and recorded PR")
    if delivery.pr.get("state") != "open":
        raise PlanError("ingest requires an open PR")
    if stage_id and not any(stage.id == stage_id for stage in delivery.stages):
        raise PlanError(f"stage {stage_id} is missing")
    if kind not in ("check", "review"):
        raise PlanError(f"unknown ingest kind {kind}")
    try:
        number = int(delivery.pr["number"])
    except (TypeError, ValueError) as exc:
        raise PlanError("pr number must be an integer") from exc
    if kind == "check":
        match = next(
            (item for item in _check_rows(root, number, runner) if item.get("name") == check),
            None,
        )
        if match is None:
            raise PlanError(f"check {check} not found")
        if match.get("bucket") != "fail":
            return {"action": "noop", "check": check}
        return _record_feedback(
            root, name, _check_feedback_payload(match), asserted_stage=stage_id
        )
    match = next(
        (
            item
            for item in _review_rows(root, delivery, number, runner)
            if str(item.get("id") or "") == str(comment)
        ),
        None,
    )
    if match is None:
        raise PlanError(f"review comment {comment} not found")
    return _record_feedback(
        root, name, _review_feedback_payload(match), asserted_stage=stage_id
    )


def watch_once(root, name, runner):
    delivery = load(root, name)
    if delivery.status in ("stopped", "budget_exceeded", "interrupted"):
        return {"action": "skip"}
    if not delivery.pr.get("number"):
        return {"action": "skip"}
    if delivery.pr.get("state") != "open":
        return {"action": "closed"}
    pending = _pending_feedback_route(delivery)
    if pending is not None:
        return _feedback_result(pending)
    try:
        number = int(delivery.pr["number"])
    except (TypeError, ValueError) as exc:
        raise PlanError("pr number must be an integer") from exc
    for item in _check_rows(root, number, runner):
        if item.get("bucket") != "fail":
            continue
        payload = _check_feedback_payload(item)
        if _feedback_event_seen(delivery, payload["event_id"]) is not None:
            continue
        return _record_feedback(root, name, payload)
    for item in _review_rows(root, delivery, number, runner):
        payload = _review_feedback_payload(item)
        if _feedback_event_seen(delivery, payload["event_id"]) is not None:
            continue
        return _record_feedback(root, name, payload)
    return {"action": "noop"}


def _did_on_disk(root, stage):
    root = pathlib.Path(root)
    return any((root / path).is_file() for path in stage.did if path)


def _cap_hit(delivery):
    return delivery.spawns >= delivery.cap and delivery.status != "done"


def _validate_reported_paths(stage, did_paths):
    if _agent_mutations().get(stage.agent) == "deny" or not stage.owned_paths:
        return
    for did_path in did_paths:
        if not isinstance(did_path, str):
            raise ReportError(f"invalid DID path for stage {stage.id}: {did_path!r}")
        path = pathlib.PurePosixPath(did_path)
        if path.is_absolute() or ".." in path.parts or not did_path.strip():
            raise ReportError(f"invalid DID path for stage {stage.id}: {did_path}")
        if not any(_path_is_within(did_path, owned) for owned in stage.owned_paths):
            raise ReportError(
                f"DID path {did_path} is outside stage {stage.id} owned paths"
            )


def _ownership_collision(stage, others):
    for other in others:
        for owned in stage.owned_paths:
            if any(_paths_overlap(owned, active) for active in other.owned_paths):
                return other
    return None


def ready_stages(root, name):
    """Return a deterministic, bounded wave of dependency-ready stages."""
    delivery = load(root, name)
    return _ready_for_delivery(delivery)


def stage_report_path(name, stage):
    return f"docs/delivery/{name}/stages/{stage.agent}--{stage.id}.md"


def _dispatch_allowed(delivery):
    return not (
        _dod_met(delivery)
        or delivery.status in ("stopped", "done", "budget_exceeded", "interrupted")
        or any(stage.status == "interrupted" for stage in delivery.stages)
        or _pending_feedback_route(delivery) is not None
        or _cap_hit(delivery)
    )


def _eligible_stages(delivery):
    by_id = {stage.id: stage for stage in delivery.stages}
    return [
        stage for stage in delivery.stages
        if stage.status == "queued" and not _pending_approvals(stage)
        and all(dep in by_id and by_id[dep].status in ("done", "skipped")
                for dep in stage.depends_on)
    ]


def _ready_for_delivery(delivery):
    if not _dispatch_allowed(delivery):
        return []
    active = [stage for stage in delivery.stages if stage.status == "running"]
    occupied_agents = {stage.agent for stage in active}
    occupied_agents.update(stage.pair for stage in active if stage.awaiting_pair)
    free = max(0, delivery.max_parallel - len(active))
    if not free:
        return []
    selected = []
    for stage in _eligible_stages(delivery):
        if stage.agent in occupied_agents:
            continue
        if _ownership_collision(stage, [*active, *selected]):
            continue
        selected.append(stage)
        occupied_agents.add(stage.agent)
        if len(selected) >= free:
            break
    return selected


def claim_stage(root, name, stage_id):
    """Atomically claim one ready lane before dispatching its agent."""
    lock_path = _state_lock_path(root, name)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(lock_path):
        delivery = load(root, name)
        stage = next((item for item in delivery.stages if item.id == stage_id), None)
        if stage is None:
            raise PlanError(f"stage {stage_id} is missing")
        if stage.status == "paused" and stage.checkpoint_id:
            raise PlanError(
                f"stage {stage_id} is paused at checkpoint {stage.checkpoint_id}"
            )
        pending = _pending_approvals(stage)
        if pending:
            raise PlanError(
                f"stage {stage_id} requires user approval before claim: "
                f"{', '.join(pending)}"
            )
        ready_ids = {item.id for item in _ready_for_delivery(delivery)}
        if stage_id not in ready_ids:
            active = [item for item in delivery.stages if item.status == "running"]
            collision = _ownership_collision(stage, active)
            if collision:
                raise PlanError(
                    f"stage {stage_id} path ownership collides with running stage {collision.id}"
                )
            raise PlanError(f"stage {stage_id} is not ready or parallel capacity is full")
        next_attempt = stage.attempts + 1
        claim_context = []
        if stage.retry_reason:
            claim_context.append(f"retry: {stage.retry_reason}")
        if stage.recovery_reason:
            claim_context.append(f"recovery: {stage.recovery_reason}")
        claim_reason = f"attempt {next_attempt} claimed"
        if claim_context:
            claim_reason += "; " + "; ".join(claim_context)
        _transition_stage(
            delivery,
            stage,
            "running",
            source="claim",
            reason=claim_reason,
            by="main",
        )
        stage.attempts = next_attempt
        stage.claimed_at = _now_utc().isoformat(timespec="seconds")
        stage.last_activity_at = stage.claimed_at
        stage.claim_usage = dict(stage.usage)
        stage.loop_history = []
        stage.loop_detected_reason = ""
        save(
            root,
            delivery,
            event_type="stage.claimed",
            stage_id=stage.id,
            actor="main",
        )
        write_views(root, delivery, not_checked=delivery.done_when or "none")
        return stage


def next_agent(root, name):
    delivery = load(root, name)
    pending_feedback = _pending_feedback_route(delivery)
    if pending_feedback is not None:
        return f"FEEDBACK_ROUTE_REQUIRED: {pending_feedback['event_id']}"
    if _dod_met(delivery):
        return "STOP"
    if delivery.status in ("stopped", "done", "budget_exceeded") or _cap_hit(delivery):
        if _cap_hit(delivery) and delivery.status not in (
            "stopped", "done", "budget_exceeded"
        ):
            delivery.status = "stopped"
            save(root, delivery, event_type="delivery.stopped", actor="kernel")
            write_views(root, delivery)
        return "STOP"
    interrupted = next(
        (stage for stage in delivery.stages if stage.status == "interrupted"),
        None,
    )
    if interrupted is not None:
        return f"RECOVERY_REQUIRED: {interrupted.recovery_event_id}"
    by_id = {stage.id: stage for stage in delivery.stages}
    for stage in delivery.stages:
        deps_met = all(
            by_id[dep].status in ("done", "skipped") for dep in stage.depends_on
        )
        if not deps_met:
            continue
        if stage.awaiting_pair and stage.pair:
            return stage.pair
        if stage.status == "paused" and stage.checkpoint_id:
            return f"CHECKPOINT_REQUIRED: {stage.checkpoint_id}"
        pending = _pending_approvals(stage)
        if stage.status == "queued" and pending:
            return f"APPROVAL_REQUIRED: {stage.id}: {', '.join(pending)}"
        if stage.status in ("queued", "running"):
            return stage.agent
        if (
            stage.role == "writer"
            and stage.status == "done"
            and not _did_on_disk(root, stage)
        ):
            return stage.agent
    return "STOP"


def pair(root, name, stage_id, *, reviewer="tech-lead"):
    delivery = load(root, name)
    stage = next((item for item in delivery.stages if item.id == stage_id), None)
    if stage is None:
        raise PlanError(f"stage {stage_id} is missing")
    if stage.status not in ("queued", "running"):
        raise PlanError(f"stage {stage_id} is {stage.status}")
    if reviewer not in AGENTS:
        raise PlanError(f"unknown reviewer {reviewer}")
    if reviewer == stage.agent:
        raise PlanError(f"reviewer cannot be the stage agent {reviewer}")
    if stage.pair and stage.pair != reviewer:
        raise PlanError(f"stage {stage_id} already paired with {stage.pair}")
    if stage.pair == reviewer:
        return delivery
    stage.pair = reviewer
    save(
        root,
        delivery,
        event_type="pair.assigned",
        stage_id=stage.id,
        actor="main",
    )
    return delivery


def _parse_labels(text):
    fields = {label: [] for label in _LABELS}
    for line in text.splitlines():
        for label in _LABELS:
            prefix = f"{label}:"
            if line.startswith(prefix):
                fields[label].append(line[len(prefix):].strip())
                break
    return fields


def _parse_verification(raw):
    payload = raw.split(" →", 1)[0].strip()
    try:
        spec = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise ReportError(
            "VERIFIED must be JSON: "
            '{"criterion":"criterion-1","runner":"artisan-test",'
            '"args":["--filter=TagTest"]}'
        ) from exc
    if not isinstance(spec, dict) or set(spec) != {"criterion", "runner", "args"}:
        raise ReportError("VERIFIED JSON requires exactly criterion, runner, and args")
    criterion = spec.get("criterion")
    if not isinstance(criterion, str) or not _CRITERION_ID.fullmatch(criterion):
        raise ReportError("VERIFIED criterion must be a lowercase kebab-case identifier")
    runner = spec.get("runner")
    args = spec.get("args", [])
    allowed_runners = set(_VERIFICATION_RUNNERS) | _INTERNAL_VERIFICATION_RUNNERS
    if runner not in allowed_runners:
        allowed = ", ".join(sorted(allowed_runners))
        raise ReportError(f"unknown verification runner {runner!r}; choose one of: {allowed}")
    if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
        raise ReportError("VERIFIED args must be a JSON array of strings")
    if len(args) > 32:
        raise ReportError("VERIFIED args exceeds the 32-argument limit")
    for arg in args:
        if not arg or len(arg) > 512 or any(char in arg for char in ("\x00", "\n", "\r")):
            raise ReportError("VERIFIED args must be nonempty single-line strings up to 512 characters")
    if runner == "file-exists" and not args:
        raise ReportError("file-exists requires at least one project-relative path")
    if runner == "file-has-lines" and len(args) < 2:
        raise ReportError("file-has-lines requires a project-relative path and at least one prefix")
    if runner == "outcome-benchmark" and len(args) != 1:
        raise ReportError("outcome-benchmark requires exactly one receipt path")
    return {"criterion": criterion, "runner": runner, "args": args}


def _verification_argv(spec):
    return [*_VERIFICATION_RUNNERS[spec["runner"]], *spec["args"]]


def _verification_text(spec):
    return json.dumps(spec, separators=(",", ":"), sort_keys=True)


def _project_file(root, raw_path):
    root = pathlib.Path(root).resolve()
    candidate = (root / raw_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ReportError("verification paths must stay inside the project") from exc
    return candidate


def _run_verification(root, spec, runner):
    if spec["runner"] == "file-exists":
        return 0 if all(_project_file(root, path).is_file() for path in spec["args"]) else 1
    if spec["runner"] == "file-has-lines":
        path = _project_file(root, spec["args"][0])
        if not path.is_file():
            return 1
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            return 1
        return 0 if all(any(line.startswith(prefix) for line in lines) for prefix in spec["args"][1:]) else 1
    return runner.run(root, _verification_argv(spec))


def _validate_verification_criteria(stage, verifications):
    unknown = [
        spec["criterion"]
        for spec in verifications
        if spec["criterion"] not in stage.criterion_ids
    ]
    if unknown:
        raise ReportError(
            f"unknown criterion {unknown[0]!r} for stage {stage.id}; "
            f"choose one of: {', '.join(stage.criterion_ids)}"
        )
    for spec in verifications:
        criterion = spec["criterion"]
        runner = spec["runner"]
        if (
            criterion in stage.benchmark_criteria
            and runner != _BENCHMARK_POLICY["runner"]
        ):
            raise ReportError(
                f"criterion {criterion!r} requires the outcome-benchmark runner"
            )
        if (
            criterion not in stage.benchmark_criteria
            and runner == _BENCHMARK_POLICY["runner"]
        ):
            raise ReportError(
                f"criterion {criterion!r} is not declared in benchmark_criteria"
            )


def _validate_criterion_coverage(stage, verifications):
    _validate_verification_criteria(stage, verifications)
    covered = _verified_criterion_ids(stage) | {
        spec["criterion"] for spec in verifications
    }
    covered.update(_valid_waivers(stage))
    missing = [item for item in stage.criterion_ids if item not in covered]
    if missing:
        raise ReportError(
            f"stage {stage.id} lacks verification or user waiver for criteria: "
            + ", ".join(missing)
        )


def _validate_not_checked(stage, not_checked):
    waived = _valid_waivers(stage)
    for criterion_id, criterion in zip(stage.criterion_ids, stage.success_criteria):
        if criterion_id in waived:
            continue
        if criterion_id in not_checked or criterion in not_checked:
            raise ReportError(
                f"NOT-CHECKED names unwaived success criterion: {criterion_id}"
            )


def _trusted_report_path(root, name, path):
    expected = _project_path(
        root,
        "docs",
        "delivery",
        _safe_identifier(name, "delivery name"),
        "stages",
        label="delivery stage directory",
    )
    candidate = pathlib.Path(path)
    if not candidate.is_absolute():
        candidate = pathlib.Path(root) / candidate
    if candidate.suffix != ".md" or candidate.is_symlink():
        raise ReportError(
            "report must be a regular Markdown file in the delivery stage directory"
        )
    try:
        parent = candidate.parent.resolve(strict=False)
        expected_parent = expected.resolve(strict=False)
    except OSError as exc:
        raise ReportError("cannot resolve the delivery stage directory") from exc
    if parent != expected_parent:
        raise ReportError("report must be inside the delivery stage directory")
    try:
        candidate.resolve(strict=False).relative_to(pathlib.Path(root).resolve())
    except ValueError as exc:
        raise ReportError("report must be inside the delivery stage directory") from exc
    return candidate


def _report_stage(delivery, path):
    agent, separator, stage_id = path.stem.partition("--")
    matching = [
        stage
        for stage in delivery.stages
        if (not separator or stage.id == stage_id)
        and (stage.agent == agent or (stage.awaiting_pair and stage.pair == agent))
    ]
    if not matching:
        raise ReportError(f"no stage matched report agent {agent}")
    if len(matching) != 1:
        raise ReportError(f"report for {agent} is ambiguous; use {agent}--<stage-id>.md")
    stage = matching[0]
    if stage.status == "paused" or _pending_checkpoint(delivery, stage.id):
        raise ReportError(f"stage {stage.id} is paused at checkpoint {stage.checkpoint_id}")
    if stage.status == "budget_exceeded":
        raise ReportError(f"stage {stage.id} exceeded budget {stage.budget_exceeded_reason}")
    if stage.status != "running":
        raise ReportError(
            f"stage {stage.id} is {stage.status}; report requires a claimed running stage"
        )
    return agent, stage


def report(root, name, path, runner):
    path = _trusted_report_path(root, name, path)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise ReportError("cannot read the delivery stage report") from exc
    fields = _parse_labels(text)
    verifications = []
    for raw in fields["VERIFIED"]:
        verifications.append(_parse_verification(raw))
    if not verifications:
        raise ReportError("VERIFIED must contain a structured verification record")

    delivery = load(root, name)
    _, stage = _report_stage(delivery, path)
    _validate_verification_criteria(stage, verifications)

    for spec in verifications:
        if _run_verification(root, spec, runner) != 0:
            raise ReportError(f"verification failed: {_verification_text(spec)}")

    with _file_lock(_state_lock_path(root, name)):
        return _commit_report(root, name, path, fields, verifications, stage)


def _resolve_stage_feedback(delivery, stage, *, resolved_by):
    resolved_at = _now_utc().isoformat(timespec="seconds")
    for event in delivery.feedback_events:
        if (
            event.get("stage") == stage.id
            and event.get("status") == _FEEDBACK_POLICY["openStatus"]
        ):
            event["status"] = _FEEDBACK_POLICY["resolvedStatus"]
            event["action"] = "resolved"
            event["resolved_at"] = resolved_at
            event["resolved_by"] = resolved_by
            event["resolved_attempt"] = stage.attempts
    stage.feedback_event_ids = [
        event_id
        for event_id in stage.feedback_event_ids
        if any(
            event.get("event_id") == event_id
            and event.get("status") == _FEEDBACK_POLICY["openStatus"]
            for event in delivery.feedback_events
        )
    ]


def _commit_report(root, name, path, fields, verifications, verified_stage):
    delivery = load(root, name)
    agent, stage = _report_stage(delivery, path)
    if (stage.id, stage.attempts, stage.awaiting_pair) != (
        verified_stage.id, verified_stage.attempts, verified_stage.awaiting_pair
    ):
        raise ReportError("stage changed during report verification")
    not_checked = " ".join(fields["NOT-CHECKED"])
    did_paths = [item for item in fields["DID"] if item and item != "none"]
    flag_texts = [
        raw
        for raw in fields["FLAGS"]
        if _norm_flag(raw) and _norm_flag(raw) != "none"
    ]
    reviewing_pair = stage.awaiting_pair and stage.pair == agent
    if stage.awaiting_pair and not reviewing_pair:
        raise ReportError(f"stage {stage.id} is awaiting pair {stage.pair}")
    if not reviewing_pair and stage.claimed_at:
        raise ReportError(f"stage {stage.id} requires budget telemetry before report")
    _validate_not_checked(stage, not_checked)
    _validate_criterion_coverage(stage, verifications)
    records = [{**spec, "exit": 0} for spec in verifications]
    if reviewing_pair:
        stage.verified = list(stage.verified) + records
    else:
        _validate_reported_paths(stage, did_paths)
        stage.did = did_paths
        stage.verified = records
        stage.flags = list(flag_texts)
    stage.awaiting_pair = bool(stage.pair and not reviewing_pair)
    if not stage.awaiting_pair:
        _transition_stage(
            delivery,
            stage,
            "done",
            source="report",
            reason=("paired review" if reviewing_pair else "stage report") + " verified all criteria",
            by=agent,
        )
        stage.retry_reason = ""
        stage.retry_source = ""
        stage.recovery_event_id = ""
        stage.recovery_reason = ""
        stage.recovery_source = ""
        _resolve_stage_feedback(delivery, stage, resolved_by=agent)
    for flag_text in flag_texts:
        _record_lesson(root, name, agent, flag_text)
    delivery.spawns += 1
    if all(stage.status in ("done", "skipped") for stage in delivery.stages):
        if not _dod_met(delivery):
            raise ReportError("DoD requires verified exit 0 on every done stage")
        if not (delivery.issue and delivery.pr.get("state") != "open"):
            delivery.status = "done"
    elif _cap_hit(delivery):
        delivery.status = "stopped"
    save(
        root,
        delivery,
        event_type="stage.reported",
        stage_id=stage.id,
        actor=agent,
    )
    write_views(
        root,
        delivery,
        verified=" ".join(_verification_text(spec) for spec in verifications),
        not_checked=not_checked or "none",
    )
    if delivery.sprint and (_sprint_dir(root, delivery.sprint) / "sprint.json").is_file():
        write_sprint_view(root, load_sprint(root, delivery.sprint))
    return delivery


def render_sprint(root, sprint):
    return _render_sprint_board_impl(root, sprint, load_delivery=load)


def write_sprint_view(root, sprint):
    return _write_sprint_board_impl(root, sprint, load_delivery=load)


def sprint_start(root, *, id, goal, wip):
    return _start_sprint_impl(root, id=id, goal=goal, wip=wip, load_delivery=load)


def _sprint_blocked(root, sprint):
    return _sprint_blocked_impl(root, sprint, load_delivery=load)


def sprint_close(root, sprint_id, *, force=False):
    return _close_sprint_impl(root, sprint_id, force=force, load_delivery=load)


def sprint_text(root, sprint_id):
    return _read_sprint_text_impl(root, sprint_id, load_delivery=load)
