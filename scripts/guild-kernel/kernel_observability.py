"""Hash-chained delivery observability ledger and stage timing calculations."""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime

from kernel_storage import (
    PlanError,
    _canonical_hash,
    _now_utc,
    _observability_path,
    _observability_view_path,
    _write_text_atomic,
)
from kernel_usage import (
    OBSERVABILITY_EVENT_TYPES,
    OBSERVABILITY_FIELDS,
    OBSERVABILITY_SCHEMA,
    _EMPTY_USAGE,
    _WORKER_EVENTS,
    _normalize_usage,
)


def _observable_state(delivery):
    payload = asdict(delivery)
    payload.pop("observability_events", None)
    return payload


def _observable_state_hash(delivery):
    return _canonical_hash(_observable_state(delivery))


def _aggregate_usage(delivery):
    usage = dict(_EMPTY_USAGE)
    for stage in delivery.stages:
        stage_usage = _normalize_usage(stage.usage)
        for key in usage:
            usage[key] += stage_usage[key]
    usage["seconds"] = round(float(usage["seconds"]), 6)
    usage["cost_usd"] = round(float(usage["cost_usd"]), 8)
    return usage


def _event_digest(event):
    unsigned = dict(event)
    unsigned.pop("eventHash", None)
    return _canonical_hash(unsigned)


def _event_chain_errors(events, delivery_name=""):
    errors = []
    previous = ""
    if not isinstance(events, list):
        return ["observability events must be a list"]
    for index, event in enumerate(events, start=1):
        if not isinstance(event, dict):
            errors.append(f"event {index} is not an object")
            continue
        fields = set(OBSERVABILITY_FIELDS)
        if event.get("type") in _WORKER_EVENTS.values():
            fields.add("workerHash")
            if not re.fullmatch(r"[0-9a-f]{64}", str(event.get("workerHash", ""))):
                errors.append(f"event {index} worker hash is invalid")
        if set(event) != fields:
            errors.append(f"event {index} fields do not match schema")
        if event.get("schemaVersion") != OBSERVABILITY_SCHEMA:
            errors.append(f"event {index} schema version is invalid")
        if event.get("seq") != index:
            errors.append(f"event {index} sequence is invalid")
        if delivery_name and event.get("delivery") != delivery_name:
            errors.append(f"event {index} delivery is invalid")
        if event.get("eventId") != f"{event.get('delivery')}:{index}":
            errors.append(f"event {index} id is invalid")
        if event.get("traceId") != f"delivery:{event.get('delivery')}":
            errors.append(f"event {index} trace id is invalid")
        if event.get("spanId") != f"{event.get('delivery')}:{index:06d}":
            errors.append(f"event {index} span id is invalid")
        stage_id = event.get("stage")
        expected_parent = f"stage:{stage_id}" if stage_id else ""
        if event.get("parentSpanId") != expected_parent:
            errors.append(f"event {index} parent span id is invalid")
        if not isinstance(event.get("actor"), str) or not event.get("actor"):
            errors.append(f"event {index} actor is invalid")
        try:
            at = datetime.fromisoformat(event.get("at", ""))
        except (TypeError, ValueError):
            errors.append(f"event {index} timestamp is invalid")
        else:
            if at.tzinfo is None:
                errors.append(f"event {index} timestamp lacks a timezone")
        try:
            if not isinstance(event.get("usage"), dict):
                raise PlanError("event usage must be an object")
            _normalize_usage(event["usage"])
        except PlanError:
            errors.append(f"event {index} usage is invalid")
        state_hash = event.get("stateHash")
        if (
            not isinstance(state_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", state_hash)
        ):
            errors.append(f"event {index} state hash is invalid")
        if event.get("type") not in OBSERVABILITY_EVENT_TYPES:
            errors.append(f"event {index} type is invalid")
        if event.get("previousEventHash") != previous:
            errors.append(f"event {index} previous hash is invalid")
        if event.get("eventHash") != _event_digest(event):
            errors.append(f"event {index} hash is invalid")
        previous = event.get("eventHash", "")
    return errors


def _append_observability_event(
    delivery, event_type, *, stage_id="", actor="kernel", at=None, worker_hash=""
):
    if event_type not in OBSERVABILITY_EVENT_TYPES:
        raise PlanError(f"unknown observability event type: {event_type}")
    stage = next((item for item in delivery.stages if item.id == stage_id), None)
    if stage_id and stage is None:
        raise PlanError(f"observability stage {stage_id} is missing")
    seq = len(delivery.observability_events) + 1
    event = {
        "schemaVersion": OBSERVABILITY_SCHEMA,
        "seq": seq,
        "eventId": f"{delivery.name}:{seq}",
        "type": event_type,
        "at": (at or _now_utc()).isoformat(timespec="microseconds"),
        "traceId": f"delivery:{delivery.name}",
        "spanId": f"{delivery.name}:{seq:06d}",
        "parentSpanId": f"stage:{stage_id}" if stage_id else "",
        "delivery": delivery.name,
        "stage": stage_id,
        "actor": str(actor or "kernel"),
        "deliveryStatus": delivery.status,
        "stageStatus": stage.status if stage is not None else "",
        "usage": _aggregate_usage(delivery),
        "stateHash": _observable_state_hash(delivery),
        "previousEventHash": (
            delivery.observability_events[-1]["eventHash"]
            if delivery.observability_events
            else ""
        ),
        "eventHash": "",
    }
    if worker_hash:
        event["workerHash"] = worker_hash
    event["eventHash"] = _event_digest(event)
    delivery.observability_events.append(event)
    return event


def record_eligibility_changes(
    delivery, at, *, eligible_stages_fn, dispatch_allowed_fn
):
    eligible_ids = (
        {stage.id for stage in eligible_stages_fn(delivery)}
        if dispatch_allowed_fn(delivery)
        else set()
    )
    previous = {}
    for event in delivery.observability_events:
        if event["type"] in {"stage.eligible", "stage.ineligible", "stage.claimed"}:
            previous[event["stage"]] = event["type"] == "stage.eligible"
    for stage in delivery.stages:
        eligible = stage.id in eligible_ids
        if eligible != previous.get(stage.id, False):
            kind = "stage.eligible" if eligible else "stage.ineligible"
            _append_observability_event(delivery, kind, stage_id=stage.id, at=at)


def _duration_ms(start, end):
    if start is None or end is None:
        return None
    elapsed = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
    return round(elapsed * 1000, 3) if elapsed >= 0 else None


def _stage_timings(delivery):
    rows = []
    pending = {}
    active = {}
    checkpoints = {}
    attempts = {}
    for event in delivery.observability_events:
        stage, kind, at = event["stage"], event["type"], event["at"]
        if kind in {
            "stage.eligible",
            "stage.ineligible",
            "checkpoint.opened",
            "checkpoint.resolved",
            "stage.claimed",
        }:
            row = pending.setdefault(
                stage,
                {
                    "stage": stage,
                    "attempt": attempts.get(stage, 0) + 1,
                    "eligibleAt": None,
                    "claimedAt": None,
                    "startedAt": None,
                    "finishedAt": None,
                    "verifiedAt": None,
                    "checkpointWaitMs": 0,
                },
            )
            if kind == "stage.eligible":
                row["eligibleAt"] = at
            elif kind == "stage.ineligible":
                row["eligibleAt"] = None
            elif kind == "checkpoint.opened":
                checkpoints[stage] = at
            elif kind == "checkpoint.resolved":
                wait = _duration_ms(checkpoints.pop(stage, None), at)
                if wait is not None:
                    row["checkpointWaitMs"] += wait
            else:
                row["claimedAt"] = at
                attempts[stage] = row["attempt"]
                active[stage] = pending.pop(stage)
                rows.append(row)
        elif stage in active:
            row = active[stage]
            if kind == "stage.worker_started":
                row["startedAt"] = at
            elif kind == "stage.worker_finished":
                row["finishedAt"] = at
            elif kind == "stage.reported" and event["stageStatus"] == "done":
                row["verifiedAt"] = at
    rows.extend(
        row
        for stage, row in pending.items()
        if row["eligibleAt"] or row["checkpointWaitMs"] or stage in checkpoints
    )
    for row in rows:
        row["eligibleToClaimMs"] = _duration_ms(row["eligibleAt"], row["claimedAt"])
        row["claimToStartMs"] = _duration_ms(row["claimedAt"], row["startedAt"])
        row["executionMs"] = _duration_ms(row["startedAt"], row["finishedAt"])
        row["returnToVerifiedMs"] = _duration_ms(row["finishedAt"], row["verifiedAt"])
    return rows


def _render_observability_events(events):
    return "".join(
        json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n"
        for event in events
    )


def render_observability(delivery):
    events = delivery.observability_events
    counts = {}
    for event in events:
        counts[event["type"]] = counts.get(event["type"], 0) + 1
    usage = _aggregate_usage(delivery)
    lines = [
        "# Delivery observability",
        "",
        f"- Trace: `delivery:{delivery.name}`",
        f"- Schema: {OBSERVABILITY_SCHEMA}",
        f"- Events: {len(events)}",
        f"- Delivery status: `{delivery.status}`",
        f"- Latest state hash: `{events[-1]['stateHash'] if events else 'unavailable'}`",
        "- Usage: "
        f"{usage['seconds']}s, {usage['tool_calls']} tools, {usage['turns']} turns, "
        f"{usage['tokens']} tokens, ${usage['cost_usd']:.8f}",
        "",
        "## Event counts",
        "",
    ]
    if counts:
        for event_type in sorted(counts):
            lines.append(f"- `{event_type}`: {counts[event_type]}")
    else:
        lines.append("- none")
    lines.extend(["", "## Stage status", ""])
    for stage in delivery.stages:
        lines.append(f"- `{stage.id}` ({stage.agent}): `{stage.status}`")
    if any(kind in counts for kind in ("stage.eligible", *_WORKER_EVENTS.values())):
        lines.extend(
            [
                "",
                "## Stage timing (ms)",
                "",
                "| Stage | Attempt | Eligible to claim | Claim to start | Worker execution | Return to verified | Resolved checkpoint wait |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        columns = (
            "stage",
            "attempt",
            "eligibleToClaimMs",
            "claimToStartMs",
            "executionMs",
            "returnToVerifiedMs",
            "checkpointWaitMs",
        )
        for row in _stage_timings(delivery):
            cells = [str(row[key]) if row[key] is not None else "—" for key in columns]
            lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    return "\n".join(lines)


def _write_observability_views(root, delivery):
    _write_text_atomic(
        _observability_path(root, delivery.name),
        _render_observability_events(delivery.observability_events),
    )
    _write_text_atomic(
        _observability_view_path(root, delivery.name),
        render_observability(delivery),
    )
