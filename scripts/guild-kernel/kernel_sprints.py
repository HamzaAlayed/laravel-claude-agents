"""Sprint state persistence, WIP tracking, and sprint board rendering."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass

from kernel_storage import (
    PlanError,
    _project_path,
    _safe_identifier,
    _sprint_dir,
    _sprint_state_path,
    _sprint_view_path,
    _state_path,
    _write_text_atomic,
)
from kernel_views import _BOARD_MARK


@dataclass
class Sprint:
    id: str
    goal: str
    wip: int
    stories: list
    status: str


def save_sprint(root, sprint):
    folder = _sprint_dir(root, sprint.id)
    folder.mkdir(parents=True, exist_ok=True)
    _write_text_atomic(
        _sprint_state_path(root, sprint.id),
        json.dumps(asdict(sprint), indent=2) + "\n",
    )


def load_sprint(root, sprint_id):
    data = json.loads(_sprint_state_path(root, sprint_id).read_text())
    return Sprint(**data)


def running_sprints(root):
    base = _project_path(root, "docs", "sprints", label="sprint path")
    if not base.is_dir():
        return []
    found = []
    for path in sorted(base.glob("*/sprint.json")):
        resolved = path.resolve(strict=False)
        try:
            resolved.relative_to(base.resolve())
        except ValueError as exc:
            raise PlanError("sprint state path escapes the project") from exc
        sprint = Sprint(**json.loads(resolved.read_text()))
        _safe_identifier(sprint.id, "sprint id")
        if sprint.id != path.parent.name:
            raise PlanError("sprint state id does not match its directory")
        if sprint.status == "running":
            found.append(sprint)
    return found


def _running_sprint(root):
    found = running_sprints(root)
    return found[0] if found else None


def wip_count(root, sprint, *, load_delivery):
    count = 0
    for name in sprint.stories:
        if not _state_path(root, name).is_file():
            continue
        if load_delivery(root, name).status == "running":
            count += 1
    return count


def resolve_sprint(root, sprint_id):
    running = running_sprints(root)
    if len(running) > 1:
        raise PlanError("two or more sprints are running")
    if sprint_id:
        path = _sprint_dir(root, sprint_id) / "sprint.json"
        if not path.is_file():
            raise PlanError(f"sprint {sprint_id} is missing")
        chosen = load_sprint(root, sprint_id)
        if chosen.status != "running":
            raise PlanError(f"sprint {sprint_id} is {chosen.status}")
        if any(sprint.id != chosen.id for sprint in running):
            raise PlanError("two or more sprints are running")
        return chosen
    if len(running) == 1:
        return running[0]
    return None


def attach_sprint(root, name, sprint_id, *, load_delivery):
    chosen = resolve_sprint(root, sprint_id)
    if chosen is None:
        return ""
    if wip_count(root, chosen, load_delivery=load_delivery) >= chosen.wip:
        raise PlanError("sprint WIP is full")
    return chosen.id


def render_sprint_board(root, sprint, *, load_delivery):
    lanes = []
    for name in sprint.stories:
        if not _state_path(root, name).is_file():
            lanes.append(f"· {name}")
            continue
        mark = _BOARD_MARK.get(load_delivery(root, name).status, "·")
        lanes.append(f"{mark} {name}")
    board = " ".join(lanes) if lanes else "none"
    return (
        f"GOAL: {sprint.goal}\n"
        f"WIP: {wip_count(root, sprint, load_delivery=load_delivery)}/{sprint.wip}\n"
        f"BOARD: {board}\n"
        f"STATUS: {sprint.status}\n"
    )


def write_sprint_board(root, sprint, *, load_delivery):
    folder = _sprint_dir(root, sprint.id)
    folder.mkdir(parents=True, exist_ok=True)
    _write_text_atomic(
        _sprint_view_path(root, sprint.id),
        render_sprint_board(root, sprint, load_delivery=load_delivery),
    )


def remember_story(root, sprint_id, name, *, load_delivery):
    if not sprint_id:
        return
    sprint = load_sprint(root, sprint_id)
    if name not in sprint.stories:
        sprint.stories.append(name)
        save_sprint(root, sprint)
    write_sprint_board(root, sprint, load_delivery=load_delivery)


def start_sprint(root, *, id, goal, wip, load_delivery):
    existing = _running_sprint(root)
    if existing is not None:
        write_sprint_board(root, existing, load_delivery=load_delivery)
        return existing
    sprint = Sprint(id=id, goal=goal, wip=wip, stories=[], status="running")
    save_sprint(root, sprint)
    write_sprint_board(root, sprint, load_delivery=load_delivery)
    return sprint


def sprint_blocked(root, sprint, *, load_delivery):
    for name in sprint.stories:
        if not _state_path(root, name).is_file():
            return True
        if load_delivery(root, name).status == "running":
            return True
    return False


def close_sprint(root, sprint_id, *, force=False, load_delivery):
    sprint = load_sprint(root, sprint_id)
    blocked = sprint_blocked(root, sprint, load_delivery=load_delivery)
    if blocked and not force:
        raise PlanError("sprint close rejected: a story is still running")
    sprint.status = "stopped" if blocked else "done"
    save_sprint(root, sprint)
    write_sprint_board(root, sprint, load_delivery=load_delivery)
    return sprint


def read_sprint_text(root, sprint_id, *, load_delivery):
    sprint = load_sprint(root, sprint_id)
    write_sprint_board(root, sprint, load_delivery=load_delivery)
    return _sprint_view_path(root, sprint_id).read_text()
