"""The governed boundary to supervised long-running device tasks (GM-11).

``tasks``, ``plan``, ``check`` and ``history`` only read (a check reads the
device's status through an operation that changes nothing). ``start`` and
``control`` act on a real device and are only ever invoked after a person
confirmed exactly that step - the conversation's confirmation gate or the
Control Center's confirmed, audited write.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from src.agents.tools.tool import Tool, ToolSpec, operation_changes_state
from src.services.supervision.tasks import CONTROL_ACTIONS, SupervisedTask, Supervisor

SUPERVISION_TOOL = "supervision"
_OPERATIONS = ("tasks", "plan", "start", "control", "check", "remove")
# Audit D3 (2026-12-14): the operations that only read. Asking what exists is
# never recorded as a consequential action; every other operation may change state.
_READS = frozenset({"tasks", "plan", "check"})
# The words an operation's own name or description uses for each control -
# read from what the connection declares, never a list of devices.
_CONTROL_WORDS = {
    "pause": ("pause", "suspend", "hold"),
    "resume": ("resume", "continue", "unpause"),
    "cancel": ("cancel", "abort", "stop", "halt"),
    "recover": ("recover", "retry", "reset", "restart", "unstick", "clear_fault"),
}
_STATUS_WORDS = ("status", "progress", "state", "job", "task", "telemetry")


def _words(connection: Any, operation: str) -> str:
    return f"{operation} {connection.operation_description_for(operation)}".lower().replace("-", "_")


def discover_controls(connection: Any, *, exclude: "tuple[str, ...]" = ()) -> "dict[str, dict]":
    """The connection's own operations that pause, resume, cancel or recover
    work - matched by the words its declaration uses."""
    found: dict = {}
    for action, words in _CONTROL_WORDS.items():
        for operation in connection.supported_operations:
            if operation in exclude or operation in [c["operation"] for c in found.values()]:
                continue
            if any(word in _words(connection, operation) for word in words):
                found[action] = {"operation": operation, "params": {}}
                break
    return found


def discover_status(connection: Any) -> "str | None":
    """The connection's read that reports how work is going."""
    reads = [op for op in connection.supported_operations if not connection.requires_confirmation_for(op)]
    for word in _STATUS_WORDS:
        for operation in reads:
            if word in _words(connection, operation):
                return operation
    return reads[0] if len(reads) == 1 else None


class SupervisionTool(Tool):
    def __init__(self, ecosystem: Any, connections: Any, *, owner_agent: str) -> None:
        self._supervisor = Supervisor(ecosystem, connections)
        self._connections = connections
        self._owner_agent = owner_agent

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=SUPERVISION_TOOL,
            description=("Long-running work a connected device does, supervised: plan a task (start, status and "
                         "control operations from the device's own declarations), start it after confirmation, "
                         "check its progress, pause/resume/cancel/recover it after confirmation."),
            schema={"operation": str},
            optional={"content": str},
        )

    def changes_state(self, arguments) -> bool:
        return operation_changes_state(arguments, _READS)

    def run(self, **arguments: str) -> str:
        operation = str(arguments.get("operation") or "").strip().lower()
        raw = str(arguments.get("content") or "").strip()
        content = json.loads(raw) if raw else {}
        if operation not in _OPERATIONS:
            raise ValueError(f"unknown supervision operation {operation!r}; expected one of {', '.join(_OPERATIONS)}")
        return json.dumps(getattr(self, f"_{operation}")(content), default=str)

    def _tasks(self, content: dict) -> dict:
        from src.services.authority.initiator import initiator_person, may_see
        from src.services.people.acting import acting_person

        # One's own first: where two people's tasks share a title, it means theirs.
        tasks = sorted((t for t in self._supervisor.tasks.all() if may_see(t.initiator)),
                       key=lambda t: initiator_person(t.initiator) != acting_person())
        return {"tasks": [{**t.to_dict(), "text": t.describe()} for t in tasks]}

    def _plan(self, content: dict) -> dict:
        """A task as it would be started - nothing runs."""
        name = str(content.get("connection") or "")
        connection = self._connections.get(name) if self._connections is not None else None
        if connection is None or connection.name != name:
            raise ValueError(f"'{name}' is not a connection this system has")
        start = str(content.get("start") or "")
        status = str(content.get("status") or "") or discover_status(connection)
        if not status:
            raise ValueError(f"'{name}' declares no read that reports progress - the task could not be supervised")
        controls = {k: {"operation": v, "params": {}} for k, v in dict(content.get("controls") or {}).items() if v}
        if content.get("discover_controls", True):
            for action, control in discover_controls(connection, exclude=(start, status)).items():
                controls.setdefault(action, control)
        task = SupervisedTask(
            task_id=uuid.uuid4().hex[:10], title=str(content.get("title") or f"{start} on {name}"), connection=name,
            start={"operation": start, "params": dict(content.get("params") or {})},
            status={"operation": status, "params": dict(content.get("status_params") or {}),
                    "progress_path": str(content.get("progress_path") or ""), "state_path": str(content.get("state_path") or "")},
            controls=controls, stall_seconds=int(content.get("stall_seconds") or 600),
            check_seconds=int(content.get("check_seconds") or 30),
            max_recoveries=int(content.get("max_recoveries") if content.get("max_recoveries") is not None else 3),
        )
        self._supervisor.validate(task)
        return {"task": task.to_dict(), "text": task.describe()}

    def _start(self, content: dict) -> dict:
        task = SupervisedTask.from_dict(content["task"])
        started, result = self._supervisor.start(task, by=str(content.get("by") or self._owner_agent))
        return {"task": started.to_dict(), "text": started.describe(), "started": started.state == "running",
                "detail": result.detail}

    def _control(self, content: dict) -> dict:
        action = str(content.get("action") or "")
        if action not in CONTROL_ACTIONS:
            raise ValueError(f"a task can be {', '.join(CONTROL_ACTIONS)}d - not '{action}'")
        task, result = self._supervisor.control(str(content.get("task") or ""), action,
                                                by=str(content.get("by") or self._owner_agent))
        return {"task": task.to_dict(), "text": task.describe(), "done": result.ok, "detail": result.detail}

    def _check(self, content: dict) -> dict:
        """A manual check. Phase 13 M2 final review (R2): it reads the task's
        device as whoever started the task - re-checking that they are still
        here and still hold the grant - never as whoever asked for the check;
        and a member may check only a task they started."""
        from src.services.authority.initiator import NotYours, acting_for, may_act_on
        from src.services.automation.tick import _authority

        task = self._supervisor.tasks.get(str(content.get("task") or ""))
        if task is None:
            raise ValueError(f"there is no supervised task called '{content.get('task')}'")
        if not may_act_on(task.initiator):
            raise NotYours(f"the task '{task.title}'")
        with acting_for(task.initiator, _authority(getattr(self._supervisor, "_ecosystem", None))):
            checked = self._supervisor.check(task)
        return {"task": checked.to_dict(), "text": checked.describe()}

    def _remove(self, content: dict) -> dict:
        from src.services.people.acting import is_owner_acting

        task = self._supervisor.tasks.get(str(content.get("task") or ""))
        # A task whose starter may no longer read it is already unsupervised,
        # and cannot be cancelled as them: the owner may clear it away.
        abandoned = task is not None and is_owner_acting() and self._supervisor.unfollowable(task)
        if task is not None and task.state in ("running", "stalled", "paused") and not abandoned:
            raise ValueError(f"'{task.title}' is still {task.state} - cancel it first, or it would run unsupervised")
        return {"removed": self._supervisor.tasks.remove(task.task_id if task is not None else "")}
