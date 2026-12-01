"""Harness registry loading, budget policy, usage metering, and loop-cycle helpers."""

from __future__ import annotations

import hashlib
import json
import pathlib

from kernel_storage import PlanError, _parse_utc_timestamp

OBSERVABILITY_SCHEMA = 1
OBSERVABILITY_FIELDS = (
    "schemaVersion",
    "seq",
    "eventId",
    "type",
    "at",
    "traceId",
    "spanId",
    "parentSpanId",
    "delivery",
    "stage",
    "actor",
    "deliveryStatus",
    "stageStatus",
    "usage",
    "stateHash",
    "previousEventHash",
    "eventHash",
)
OBSERVABILITY_EVENT_TYPES = (
    "delivery.planned",
    "approval.granted",
    "criterion.waived",
    "checkpoint.opened",
    "checkpoint.resolved",
    "retry.requested",
    "recovery.interrupted",
    "recovery.resolved",
    "budget.exceeded",
    "loop.detected",
    "tool.metered",
    "usage.recorded",
    "pr.recorded",
    "feedback.recorded",
    "stage.eligible",
    "stage.ineligible",
    "stage.claimed",
    "stage.worker_started",
    "stage.worker_finished",
    "delivery.stopped",
    "pair.assigned",
    "stage.reported",
    "state.synchronized",
)
_WORKER_EVENTS = {"start": "stage.worker_started", "finish": "stage.worker_finished"}
_OBSERVABILITY_POLICY = {
    "schemaVersion": OBSERVABILITY_SCHEMA,
    "eventField": "observability_events",
    "authority": "kernel.json",
    "derivedArtifacts": ["events.jsonl", "observability.md"],
    "verifyCommand": "observe verify",
    "rawPayloads": False,
    "eventManifest": "config/observability-harness.json",
}
_BUDGET_KEYS = (
    "max_seconds",
    "max_tool_calls",
    "max_turns",
    "max_tokens",
    "max_usd",
)
_BUDGET_POLICY = {
    "stageField": "budget",
    "usageField": "usage",
    "requiredBeforeClaim": True,
    "preToolDimensions": ["max_seconds", "max_tool_calls"],
    "completionDimensions": ["max_turns", "max_tokens", "max_usd"],
    "onBreach": "budget_exceeded",
}
_CRITERION_POLICY = {
    "idsField": "criterion_ids",
    "evidenceField": "verified",
    "waiversField": "criterion_waivers",
    "requiredCoverage": "all",
    "waiverAuthority": "user",
}
_BENCHMARK_POLICY = {
    "stageField": "benchmark_criteria",
    "runner": "outcome-benchmark",
    "manifest": "config/benchmark-harness.json",
    "requiredVerdict": "pass",
    "databaseMode": "read-only",
}
_CONTEXT_POLICY = {
    "manifest": "config/context-harness.json",
    "artifactPattern": "docs/delivery/{delivery}/context/{stage}.json",
    "buildCommand": "context build",
    "verifyCommand": "context verify",
    "sourceTrust": "untrusted-data-not-instructions",
    "staleSourcePolicy": "fail",
}
_CHECKPOINT_POLICY = {
    "recordField": "checkpoints",
    "stageField": "checkpoint_id",
    "pausedStatus": "paused",
    "answerAuthority": "user",
    "optionActions": ["continue", "stop"],
}
_LOOP_POLICY = {
    "historyField": "loop_history",
    "eventField": "loop_events",
    "repeatThreshold": 3,
    "maxCycleLength": 4,
    "historyLimit": 24,
    "terminalStageStatus": "failed",
    "terminalDeliveryStatus": "stopped",
}
_RETRY_POLICY = {
    "attemptField": "attempts",
    "reasonField": "retry_reason",
    "eventField": "retry_events",
    "transitionField": "transition_events",
    "maxRetries": 1,
    "requestAuthority": "main",
    "retryStatus": "queued",
    "exhaustedStageStatus": "failed",
    "exhaustedDeliveryStatus": "stopped",
}
_RETRY_SOURCES = frozenset({"stage-return", "verification", "ci", "review"})
_RECOVERY_POLICY = {
    "eventField": "recovery_events",
    "stageEventField": "recovery_event_id",
    "activityField": "last_activity_at",
    "interruptAuthority": "main",
    "resolveAuthority": "main",
    "interruptedStatus": "interrupted",
    "continueStatus": "queued",
    "stopStageStatus": "failed",
    "stopDeliveryStatus": "stopped",
    "unknownCompletionMetrics": ["turns", "tokens", "cost_usd"],
}
_RECOVERY_SOURCES = frozenset(
    {"user", "process-exit", "runtime-error", "host-restart"}
)
_FEEDBACK_POLICY = {
    "eventField": "feedback_events",
    "stageChecksField": "feedback_checks",
    "stageEventsField": "feedback_event_ids",
    "assignAuthority": "main",
    "ciRouting": "exact-check-name",
    "reviewRouting": "longest-owned-path",
    "unroutedStatus": "route_required",
    "openStatus": "open",
    "resolvedStatus": "resolved",
    "stoppedStatus": "stopped",
}
_EMPTY_USAGE = {
    "seconds": 0.0,
    "tool_calls": 0,
    "turns": 0,
    "tokens": 0,
    "cost_usd": 0.0,
}


def _harness_registry():
    path = pathlib.Path(__file__).resolve().parents[2] / "config" / "agent-harness.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        profiles = payload["agents"]
        shared = payload["shared"]
        approval_policy = shared["approvalPolicy"]
        budget_policy = shared["budgetPolicy"]
        criterion_policy = shared["criterionPolicy"]
        benchmark_policy = shared["benchmarkPolicy"]
        context_policy = shared["contextPolicy"]
        checkpoint_policy = shared["checkpointPolicy"]
        loop_policy = shared["loopPolicy"]
        feedback_policy = shared["feedbackPolicy"]
        observability_policy = shared["observabilityPolicy"]
        budgets = shared["budgets"]
        if not isinstance(profiles, dict):
            raise TypeError("agent profiles must be an object")
        if approval_policy != {
            "stageField": "approval_categories",
            "recordField": "approvals",
            "authority": "user",
            "requiredBeforeClaim": True,
        }:
            raise TypeError("approval policy is invalid")
        if budget_policy != _BUDGET_POLICY:
            raise TypeError("budget policy is invalid")
        if criterion_policy != _CRITERION_POLICY:
            raise TypeError("criterion policy is invalid")
        if benchmark_policy != _BENCHMARK_POLICY:
            raise TypeError("benchmark policy is invalid")
        if context_policy != _CONTEXT_POLICY:
            raise TypeError("context policy is invalid")
        if checkpoint_policy != _CHECKPOINT_POLICY:
            raise TypeError("checkpoint policy is invalid")
        if loop_policy != _LOOP_POLICY:
            raise TypeError("loop policy is invalid")
        if feedback_policy != _FEEDBACK_POLICY:
            raise TypeError("feedback policy is invalid")
        if observability_policy != _OBSERVABILITY_POLICY:
            raise TypeError("observability policy is invalid")
        defaults = budgets["defaults"]
        ceilings = budgets["hardCeilings"]
        if set(defaults) != set(_BUDGET_KEYS) or set(ceilings) != set(_BUDGET_KEYS):
            raise TypeError("budget dimensions are invalid")
        return payload
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise PlanError(f"cannot load agent harness policy from {path}") from exc


def _agent_profiles():
    return _harness_registry()["agents"]


def _agent_mutations():
    try:
        return {
            name: profile["mutation"]
            for name, profile in _agent_profiles().items()
        }
    except (KeyError, TypeError) as exc:
        raise PlanError("cannot load agent mutation policy") from exc


def _normalize_budget(value):
    budgets = _harness_registry()["shared"]["budgets"]
    defaults = budgets["defaults"]
    ceilings = budgets["hardCeilings"]
    if value in (None, {}):
        value = {}
    if not isinstance(value, dict) or set(value) - set(_BUDGET_KEYS):
        raise PlanError(f"budget accepts only {', '.join(_BUDGET_KEYS)}")
    normalized = dict(defaults)
    for key, raw in value.items():
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw <= 0:
            raise PlanError(f"budget {key} must be a positive number")
        if key != "max_usd" and not isinstance(raw, int):
            raise PlanError(f"budget {key} must be a positive integer")
        if raw > ceilings[key]:
            raise PlanError(
                f"budget {key} exceeds hard ceiling {ceilings[key]}"
            )
        normalized[key] = raw
    for key in _BUDGET_KEYS:
        raw = normalized[key]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw <= 0:
            raise PlanError(f"invalid default budget {key}")
        if raw > ceilings[key]:
            raise PlanError(f"default budget {key} exceeds hard ceiling")
        if key != "max_usd" and not isinstance(raw, int):
            raise PlanError(f"default budget {key} must be an integer")
    normalized["max_usd"] = float(normalized["max_usd"])
    return normalized


def _normalize_usage(value):
    if value in (None, {}):
        return dict(_EMPTY_USAGE)
    if not isinstance(value, dict) or set(value) != set(_EMPTY_USAGE):
        raise PlanError("stage usage has invalid dimensions")
    normalized = {}
    for key, raw in value.items():
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw < 0:
            raise PlanError(f"stage usage {key} must be nonnegative")
        if key in {"tool_calls", "turns", "tokens"} and not isinstance(raw, int):
            raise PlanError(f"stage usage {key} must be an integer")
        normalized[key] = float(raw) if key in {"seconds", "cost_usd"} else raw
    return normalized


def usage_tokens(usage):
    if not isinstance(usage, dict):
        raise PlanError("usage telemetry must be an object")
    total = 0
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    ):
        raw = usage.get(key, 0)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw < 0:
            raise PlanError(f"usage telemetry {key} must be nonnegative")
        total += raw
    return int(total)


def usage_cost(usage, model):
    registry = _harness_registry()
    pricing = registry["shared"]["budgets"].get("pricing")
    if not isinstance(pricing, dict):
        raise PlanError("budget pricing policy is missing")
    rates_by_model = pricing.get("models")
    fallback = pricing.get("unknownModel")
    if not isinstance(rates_by_model, dict) or not isinstance(fallback, dict):
        raise PlanError("budget pricing policy is invalid")
    model_name = str(model or "")
    rates = None
    # Prefer the longest match when one model ID prefixes another.
    for alias in sorted(rates_by_model, key=len, reverse=True):
        if (
            model_name == alias
            or model_name.startswith(alias + "-")
            or model_name.startswith(alias + "[")
        ):
            rates = rates_by_model[alias]
            break
    rates = rates or fallback
    try:
        input_rate = float(rates["input"])
        output_rate = float(rates["output"])
        cache_read_multiplier = float(pricing["cacheReadMultiplier"])
        cache_write_multiplier = float(pricing["cacheWriteMultiplier"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PlanError("budget pricing policy is invalid") from exc
    tokens = {}
    for key in (
        "input_tokens",
        "output_tokens",
        "cache_read_input_tokens",
        "cache_creation_input_tokens",
    ):
        raw = usage.get(key, 0) if isinstance(usage, dict) else None
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw < 0:
            raise PlanError(f"usage telemetry {key} must be nonnegative")
        tokens[key] = float(raw)
    return (
        tokens["input_tokens"] * input_rate
        + tokens["output_tokens"] * output_rate
        + tokens["cache_read_input_tokens"] * input_rate * cache_read_multiplier
        + tokens["cache_creation_input_tokens"]
        * input_rate
        * cache_write_multiplier
    ) / 1_000_000


def _validate_budgets(stages):
    for stage in stages:
        stage.budget = _normalize_budget(stage.budget)
        stage.usage = _normalize_usage(stage.usage)
        if (
            stage.claimed_at
            or stage.claim_usage
            or stage.budget_events
            or stage.budget_exceeded_reason
            or stage.loop_history
            or stage.loop_detected_reason
        ):
            raise PlanError(f"new stage {stage.id} cannot start with runtime state")


def _active_seconds(stage, now):
    elapsed = float(stage.usage["seconds"])
    if stage.claimed_at:
        started = _parse_utc_timestamp(
            stage.claimed_at, label=f"stage {stage.id} claimed_at"
        )
        elapsed += max(0.0, (now - started).total_seconds())
    return elapsed


def _usage_budget_reason(stage):
    dimensions = (
        ("max_seconds", "seconds"),
        ("max_tool_calls", "tool_calls"),
        ("max_turns", "turns"),
        ("max_tokens", "tokens"),
        ("max_usd", "cost_usd"),
    )
    for budget_key, usage_key in dimensions:
        if stage.usage[usage_key] > stage.budget[budget_key]:
            return budget_key
    return ""


def tool_call_signature(tool_name, tool_input):
    """Return a deterministic digest without persisting raw tool input."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        raise PlanError("loop detection requires a tool name")
    if not isinstance(tool_input, dict):
        raise PlanError("loop detection requires an object tool input")
    canonical = json.dumps(
        {"tool": tool_name, "input": tool_input},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _repeated_tool_cycle(history):
    signatures = [entry["signature"] for entry in history]
    repeats = _LOOP_POLICY["repeatThreshold"]
    max_cycle = min(
        _LOOP_POLICY["maxCycleLength"],
        len(signatures) // repeats,
    )
    for cycle_length in range(1, max_cycle + 1):
        width = cycle_length * repeats
        tail = signatures[-width:]
        pattern = tail[:cycle_length]
        if tail == pattern * repeats:
            return cycle_length
    return 0
