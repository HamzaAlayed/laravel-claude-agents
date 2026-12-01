"""Derived markdown and board renderers for guild-kernel delivery state."""

from __future__ import annotations

from kernel_storage import _delivery_dir, _write_text_atomic

_BOARD_MARK = {
    "done": "✔",
    "running": "▶",
    "queued": "·",
    "failed": "✖",
    "paused": "⏸",
    "interrupted": "⚠",
    "budget_exceeded": "⛔",
    "skipped": "·",
}


def format_board_line(delivery, *, pending_approvals_fn, criterion_rows_fn):
    header = (
        f"{len(delivery.stages)} stages · cap: {delivery.cap} spawns · "
        f"done when: {delivery.done_when}"
    )
    lanes = []
    for stage in delivery.stages:
        pending = pending_approvals_fn(stage)
        mark = (
            "⏸"
            if stage.status == "queued" and pending
            else _BOARD_MARK.get(stage.status, "·")
        )
        label = (
            f"pair:{stage.pair}"
            if stage.awaiting_pair and stage.pair
            else stage.agent
        )
        if pending:
            label += f" approval:{','.join(pending)}"
        if stage.budget_exceeded_reason:
            label += f" budget:{stage.budget_exceeded_reason}"
        if stage.checkpoint_id:
            label += f" checkpoint:{stage.checkpoint_id}"
        if stage.loop_detected_reason:
            label += f" loop:{stage.loop_detected_reason}"
        if stage.retry_reason:
            label += (
                f" retry:{stage.retry_source} "
                f"attempt:{stage.attempts + (stage.status == 'queued')}"
            )
        if stage.recovery_reason:
            label += (
                f" recovery:{stage.recovery_source} "
                f"attempt:{stage.attempts + (stage.status == 'queued')}"
            )
        open_feedback = sum(
            1
            for event in delivery.feedback_events
            if event.get("stage") == stage.id and event.get("status") == "open"
        )
        if open_feedback:
            label += f" feedback:{open_feedback}"
        matrix = ",".join(
            f"{row['id']}:{row['mark']}" for row in criterion_rows_fn(stage)
        )
        label += f" criteria[{matrix}]"
        lanes.append(f"{stage.id} {mark} {label}")
    return " · ".join([header, *lanes]) if lanes else header


def render_close_text(
    delivery, *, board_line_text, verified="none", not_checked="none"
):
    issue_url = delivery.issue.get("url") or "none"
    pr_url = delivery.pr.get("url") or "none"
    return (
        f"VERIFIED: {verified}\n"
        f"NOT-CHECKED: {not_checked}\n"
        f"STATUS: {delivery.status}\n"
        f"BOARD: {board_line_text}\n"
        f"ISSUE: {issue_url}\n"
        f"PR: {pr_url}\n"
    )


def render_graph(delivery):
    nodes = ", ".join(stage.agent for stage in delivery.stages)
    by_id = {stage.id: stage for stage in delivery.stages}
    edges = []
    for stage in delivery.stages:
        for dep in stage.depends_on:
            upstream = by_id.get(dep)
            if upstream:
                edges.append(f"{upstream.agent} -> {stage.agent}")
    levels = {}
    remaining = list(delivery.stages)
    while remaining:
        progressed = False
        for stage in list(remaining):
            if all(dep in levels for dep in stage.depends_on):
                levels[stage.id] = (
                    max((levels[dep] for dep in stage.depends_on), default=-1) + 1
                )
                remaining.remove(stage)
                progressed = True
        if not progressed:
            break
    parallel = []
    for level in sorted(set(levels.values())):
        agents = [
            stage.agent
            for stage in delivery.stages
            if levels.get(stage.id) == level
        ]
        if len(agents) > 1:
            parallel.append(" + ".join(agents))
    return (
        f"NODES: {nodes}\n"
        f"EDGES: {', '.join(edges) if edges else 'none'}\n"
        f"PARALLEL: {'; '.join(parallel) if parallel else 'none'}\n"
        f"MAX-PARALLEL: {delivery.max_parallel}\n"
        f"ON-FAIL: stop\n"
    )


def render_checkpoints(delivery):
    lines = ["# Human checkpoints", ""]
    if not delivery.checkpoints:
        return "\n".join([*lines, "None.", ""])
    for checkpoint in delivery.checkpoints:
        lines.extend(
            [
                f"## {checkpoint['id']} — {checkpoint['status']}",
                "",
                f"- Stage: `{checkpoint['stage']}`",
                f"- Question: {checkpoint['question']}",
                f"- Risk: {checkpoint['risk']}",
                f"- Opened: {checkpoint['opened_at']} by {checkpoint['opened_by']}",
                "- Options:",
            ]
        )
        for index, option in enumerate(checkpoint["options"], start=1):
            recommended = (
                " (recommended)"
                if option["id"] == checkpoint["recommended"]
                else ""
            )
            lines.append(
                f"  {index}. `{option['id']}`{recommended} [{option['action']}] — "
                f"{option['label']}"
            )
        answer = checkpoint.get("answer") or {}
        if answer:
            note = f" — {answer['note']}" if answer.get("note") else ""
            lines.append(
                f"- Answer: `{answer['option']}` by {answer['by']} at {answer['at']}{note}"
            )
        else:
            lines.append("- Answer: pending")
        lines.append("")
    return "\n".join(lines)


def render_loops(delivery):
    lines = ["# Unproductive loops", ""]
    if not delivery.loop_events:
        return "\n".join([*lines, "None.", ""])
    for event in delivery.loop_events:
        tools = " → ".join(f"`{tool}`" for tool in event["tools"])
        lines.extend(
            [
                f"## {event['stage']} — stopped",
                "",
                f"- Detected: {event['at']}",
                f"- Pattern: {event['cycle_length']}-step cycle repeated "
                f"{event['repeats']} times",
                f"- Tools: {tools}",
                f"- Fingerprint: `{event['fingerprint']}`",
                "- Inputs: SHA-256 digests only; raw tool input is not persisted.",
                "",
            ]
        )
    return "\n".join(lines)


def render_retries(delivery):
    lines = ["# Stage retries", ""]
    if not delivery.retry_events:
        return "\n".join([*lines, "None.", ""])
    for event in delivery.retry_events:
        lines.extend(
            [
                f"## {event['stage']} — {event['action']}",
                "",
                f"- Event: `{event['event_id']}`",
                f"- Source: `{event['source']}`",
                f"- Attempt: {event['attempt']}",
                f"- Requested: {event['at']} by {event['by']}",
                f"- Reason: {event['reason']}",
                "",
            ]
        )
    return "\n".join(lines)


def render_transitions(delivery):
    lines = ["# Stage transitions", ""]
    if not delivery.transition_events:
        return "\n".join([*lines, "None.", ""])
    for event in delivery.transition_events:
        lines.append(
            f"- {event['at']} `{event['stage']}`: `{event['from']}` → "
            f"`{event['to']}` via `{event['source']}` by {event['by']} — "
            f"{event['reason']}"
        )
    lines.append("")
    return "\n".join(lines)


def render_recoveries(delivery):
    lines = ["# Interruption recovery", ""]
    if not delivery.recovery_events:
        return "\n".join([*lines, "None.", ""])
    for event in delivery.recovery_events:
        lines.extend(
            [
                f"## {event['stage']} — {event['status']}",
                "",
                f"- Event: `{event['event_id']}`",
                f"- Source: `{event['source']}`",
                f"- Attempt: {event['attempt']}",
                f"- Last activity: {event['interrupted_at']}",
                f"- Recorded: {event['recorded_at']} by {event['recorded_by']}",
                f"- Accounted seconds: {event['accounted_seconds']}",
                "- Unavailable completion metrics: "
                + ", ".join(f"`{item}`" for item in event["unavailable_metrics"]),
                f"- Reason: {event['reason']}",
            ]
        )
        resolution = event.get("resolution") or {}
        if resolution:
            note = f" — {resolution['note']}" if resolution.get("note") else ""
            lines.append(
                f"- Resolution: `{resolution['action']}` by {resolution['by']} "
                f"at {resolution['at']}{note}"
            )
        else:
            lines.append(
                "- Resolution: pending"
                if event["status"] == "pending"
                else "- Resolution: not applicable"
            )
        lines.append("")
    return "\n".join(lines)


def render_feedback(delivery):
    lines = ["# PR and CI feedback", ""]
    if not delivery.feedback_events:
        return "\n".join([*lines, "None.", ""])
    for event in delivery.feedback_events:
        stage = event.get("stage") or "unrouted"
        lines.extend(
            [
                f"## {event['kind']} `{event['external_id']}` — {event['status']}",
                "",
                f"- Event: `{event['event_id']}`",
                f"- Stage: `{stage}`",
                f"- First seen: {event['first_seen_at']}",
                f"- Route: `{event.get('route', 'none')}`",
                f"- Summary: {event['summary']}",
            ]
        )
        if event.get("check"):
            lines.append(f"- Check: `{event['check']}`")
        if event.get("path"):
            location = event["path"]
            if event.get("line"):
                location += f":{event['line']}"
            lines.append(f"- Path: `{location}`")
        if event.get("url"):
            lines.append(f"- URL: {event['url']}")
        if event.get("resolved_at"):
            lines.append(
                f"- Resolved: {event['resolved_at']} by {event['resolved_by']} "
                f"on attempt {event['resolved_attempt']}"
            )
        lines.append("")
    return "\n".join(lines)


def write_delivery_views(
    root, delivery, *, close_text,
):
    folder = _delivery_dir(root, delivery.name)
    folder.mkdir(parents=True, exist_ok=True)
    _write_text_atomic(folder / "close.md", close_text)
    _write_text_atomic(folder / "graph.md", render_graph(delivery))
    _write_text_atomic(folder / "checkpoints.md", render_checkpoints(delivery))
    _write_text_atomic(folder / "loops.md", render_loops(delivery))
    _write_text_atomic(folder / "retries.md", render_retries(delivery))
    _write_text_atomic(folder / "transitions.md", render_transitions(delivery))
    _write_text_atomic(folder / "recoveries.md", render_recoveries(delivery))
    _write_text_atomic(folder / "feedback.md", render_feedback(delivery))
