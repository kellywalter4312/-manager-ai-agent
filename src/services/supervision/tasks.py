"""Supervised long-running device tasks (GM-11): work a connected device does
over minutes or hours - started on a person's yes, its progress followed,
paused, resumed or cancelled through the device's own declared operations,
and recovered only through the same confirmation every consequential step
takes.

**A task is declared data over a connection.** Which operation starts it,
which one reports its state (and where in that report its progress and state
are), which ones pause, resume, cancel or recover it - all named from the
connection's own declared operations. Nothing here knows what a robot, a
printer, a drone or a cleaner is; a new kind of device task is a new
declaration.

**Supervised on the ecosystem's own clock.** Every tick, each running task
that is due is read (its status operation is a read: it changes nothing) and
what it said is observed (GM-01: ``<task>`` ``progress`` / ``state``), so its
history, conditions over it (GM-02) and live views (GM-06) work like any
other reading.

**Recovery is proposed, never taken.** A task the device reports as failed,
or one whose progress has not moved for longer than its stall limit, raises an
event through the one event path (GM-02); when a recovery operation is
declared, the event proposes it, and it runs only when a person approves
(``events approve`` in the Control Center, or "yes" in conversation). How
many recoveries were attempted is kept.

**It survives a restart.** Tasks are persisted; after a restart the next tick
simply reads each running task's status again - the device, not this process,
is the truth about where the work is.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from src.services.declared_store import DeclaredDocument, slug

STATES = ("running", "paused", "completed", "failed", "cancelled", "stalled")
ACTIVE = ("running", "stalled")
_DONE_WORDS = {"done", "complete", "completed", "finished", "success", "succeeded", "idle_done", "ok_done"}
_FAILED_WORDS = {"failed", "failure", "error", "errored", "fault", "faulted", "aborted", "stuck"}
_PAUSED_WORDS = {"paused", "suspended", "on_hold", "held"}
_CANCELLED_WORDS = {"cancelled", "canceled", "stopped"}
CONTROL_ACTIONS = ("pause", "resume", "cancel", "recover")


def _lookup(data: Any, path: str) -> Any:
    current = data
    for part in [p for p in str(path or "").split(".") if p]:
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        else:
            return None
    return current


def _find(data: Any, names: Sequence[str]) -> "tuple[str, Any]":
    """The first top-level (or one level down) key among ``names``."""
    if not isinstance(data, Mapping):
        return "", None
    for name in names:
        if name in data:
            return name, data[name]
    for key, value in data.items():
        if isinstance(value, Mapping):
            for name in names:
                if name in value:
                    return f"{key}.{name}", value[name]
    return "", None


def progress_fraction(value: Any) -> "float | None":
    """0..1 from a progress reading: a fraction, a percentage, or "37%"."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).strip().rstrip("%"))
    except ValueError:
        return None
    if isinstance(value, str) and value.strip().endswith("%") or number > 1.0:
        number /= 100.0
    return max(0.0, min(1.0, number))


def classify_state(value: Any) -> str:
    word = slug(str(value or ""))
    if not word:
        return ""
    if word in _DONE_WORDS:
        return "completed"
    if word in _FAILED_WORDS or word.startswith("error"):
        return "failed"
    if word in _PAUSED_WORDS:
        return "paused"
    if word in _CANCELLED_WORDS:
        return "cancelled"
    return "running"


@dataclass(frozen=True)
class SupervisedTask:
    task_id: str
    title: str
    connection: str
    start: "Mapping[str, Any]"                       # {"operation", "params"}
    status: "Mapping[str, Any]"                      # {"operation", "params", "progress_path", "state_path"}
    controls: "Mapping[str, Mapping[str, Any]]" = field(default_factory=dict)   # pause/resume/cancel/recover
    stall_seconds: int = 600
    check_seconds: int = 30
    max_recoveries: int = 3
    state: str = "running"
    progress: "float | None" = None
    last_reading: "Mapping[str, Any]" = field(default_factory=dict)
    started_by: str = ""
    started_at: str = ""
    checked_at: str = ""
    progressed_at: str = ""
    recoveries: int = 0
    history: "tuple[dict, ...]" = ()
    # Phase 13 M2 review (R2): who started it, when not the installation's
    # owner - checked on the tick as that person (src/services/authority/
    # initiator.py); empty, and absent from the file, for the owner.
    initiator: "Mapping[str, Any]" = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not " ".join(str(self.title or "").split()):
            raise ValueError("a supervised task needs a title")
        if not str(self.connection or "").strip():
            raise ValueError("a supervised task runs on a connection")
        if not str(self.start.get("operation") or "").strip():
            raise ValueError("a supervised task names the operation that starts it")
        if not str(self.status.get("operation") or "").strip():
            raise ValueError("a supervised task names the operation that reports its state - it cannot be followed otherwise")
        for action in self.controls:
            if action not in CONTROL_ACTIONS:
                raise ValueError(f"a task's controls are {', '.join(CONTROL_ACTIONS)} - not '{action}'")
        if self.state not in STATES:
            raise ValueError(f"a task is {', '.join(STATES)} - not '{self.state}'")

    @property
    def key(self) -> str:
        return slug(self.title)

    def describe(self) -> str:
        progress = f", {self.progress:.0%} done" if self.progress is not None else ""
        controls = f"; can {', '.join(sorted(self.controls))}" if self.controls else ""
        return f"{self.title} on '{self.connection}': {self.state}{progress}{controls}"

    def to_dict(self) -> dict:
        return {"task_id": self.task_id, "title": self.title, "connection": self.connection, "start": dict(self.start),
                "status": dict(self.status), "controls": {k: dict(v) for k, v in self.controls.items()},
                "stall_seconds": self.stall_seconds, "check_seconds": self.check_seconds,
                "max_recoveries": self.max_recoveries, "state": self.state, "progress": self.progress,
                "last_reading": dict(self.last_reading), "started_by": self.started_by, "started_at": self.started_at,
                "checked_at": self.checked_at, "progressed_at": self.progressed_at, "recoveries": self.recoveries,
                "history": list(self.history)[-40:], **({"initiator": dict(self.initiator)} if self.initiator else {})}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SupervisedTask":
        return cls(task_id=str(data["task_id"]), title=str(data["title"]), connection=str(data["connection"]),
                   start=dict(data.get("start") or {}), status=dict(data.get("status") or {}),
                   controls={k: dict(v) for k, v in dict(data.get("controls") or {}).items()},
                   stall_seconds=int(data.get("stall_seconds") or 600), check_seconds=int(data.get("check_seconds") or 30),
                   max_recoveries=int(data.get("max_recoveries") if data.get("max_recoveries") is not None else 3),
                   state=str(data.get("state") or "running"), progress=data.get("progress"),
                   last_reading=dict(data.get("last_reading") or {}), started_by=str(data.get("started_by") or ""),
                   started_at=str(data.get("started_at") or ""), checked_at=str(data.get("checked_at") or ""),
                   progressed_at=str(data.get("progressed_at") or ""), recoveries=int(data.get("recoveries") or 0),
                   history=tuple(data.get("history") or ()), initiator=dict(data.get("initiator") or {}))


class TaskRegistry:
    def __init__(self, root: "Path | str") -> None:
        self._document = DeclaredDocument(Path(root) / "supervised_tasks.json", key="tasks")

    def all(self) -> "list[SupervisedTask]":
        found = []
        for item in self._document.load():
            try:
                found.append(SupervisedTask.from_dict(item))
            except (KeyError, ValueError, TypeError):
                continue
        return found

    def get(self, reference: str) -> "SupervisedTask | None":
        """The task with this id, or this title. Two people may each have a
        task by the same title: a title means the acting person's own first."""
        from src.services.authority.initiator import initiator_person
        from src.services.people.acting import acting_person

        tasks, wanted = self.all(), slug(reference)
        exact = next((t for t in tasks if t.task_id == reference), None)
        if exact is not None:
            return exact
        named = [t for t in tasks if t.key == wanted]
        person = acting_person()
        return next((t for t in named if initiator_person(t.initiator) == person), named[0] if named else None)

    def put(self, task: SupervisedTask) -> SupervisedTask:
        def change(items: list) -> SupervisedTask:
            items[:] = [i for i in items if i.get("task_id") != task.task_id]
            items.append(task.to_dict())
            return task
        return self._document.update(change)

    def remove(self, reference: str) -> bool:
        from src.services.authority.initiator import NotYours, may_act_on

        task = self.get(reference)
        if task is None:
            return False
        if not may_act_on(task.initiator):
            raise NotYours(f"the task '{task.title}'")

        def change(items: list) -> bool:
            items[:] = [i for i in items if i.get("task_id") != task.task_id]
            return True
        return self._document.update(change)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _note(task: SupervisedTask, what: str, at: datetime) -> SupervisedTask:
    return replace(task, history=(*task.history, {"at": at.isoformat(), "what": what})[-40:])


class Supervisor:
    """Starts, checks, controls and recovers supervised tasks over the
    ecosystem's connections; observes what each says through the one door."""

    def __init__(self, ecosystem: Any, connections: Any) -> None:
        self._ecosystem = ecosystem
        self._connections = connections
        self.tasks = TaskRegistry(ecosystem.root)

    def _connection(self, name: str) -> Any:
        connection = self._connections.get(name) if self._connections is not None else None
        if connection is None or connection.name != name:
            raise ValueError(f"'{name}' is not a connection this system has now")
        return connection

    def validate(self, task: SupervisedTask) -> None:
        connection = self._connection(task.connection)
        operations = set(connection.supported_operations)
        named = [task.start["operation"], task.status["operation"], *[c["operation"] for c in task.controls.values()]]
        missing = [op for op in named if op not in operations]
        if missing:
            raise ValueError(f"'{task.connection}' declares no operation {', '.join(repr(m) for m in missing)}")
        if connection.requires_confirmation_for(task.status["operation"]):
            raise ValueError(f"'{task.status['operation']}' changes something on '{task.connection}' - a task's state "
                             "is followed through a read, never through an operation that acts")

    def _run(self, task: SupervisedTask, operation: str, params: Mapping[str, Any]):
        connection = self._connection(task.connection)
        return connection.execute(operation, **{k: v for k, v in dict(params or {}).items()})

    def start(self, task: SupervisedTask, *, by: str) -> "tuple[SupervisedTask, Any]":
        """Carry out a confirmed start: run the start operation, then begin
        supervising. A start the device refused leaves no running task."""
        from src.services.authority.initiator import NotYours, initiator_now, initiator_person
        from src.services.people.acting import acting_person

        self.validate(task)
        # Phase 13 M2 review (R2): started as the acting person, and checked on
        # the tick as them from now on. Final integrated review: whoever the
        # given task *says* started it is never believed - the arguments may
        # come from a member's request or a model - and an id already in use is
        # never a way to take over a task someone else started.
        taken = next((t for t in self.tasks.all() if t.task_id == task.task_id), None)
        if taken is not None and initiator_person(taken.initiator) != acting_person():
            raise NotYours(f"the task '{taken.title}'")
        task = replace(task, initiator=initiator_now())
        at = _now()
        result = self._run(task, task.start["operation"], task.start.get("params") or {})
        if not result.ok:
            failed = _note(replace(task, state="failed", started_by=by, started_at=at.isoformat()),
                           f"start refused: {result.detail or result.status.value}", at)
            self.tasks.put(failed)
            return failed, result
        running = _note(replace(task, state="running", started_by=by, started_at=at.isoformat(),
                                progressed_at=at.isoformat()), f"started ({task.start['operation']})", at)
        self.tasks.put(running)
        self._observe(running, at)
        return running, result

    def control(self, reference: str, action: str, *, by: str) -> "tuple[SupervisedTask, Any]":
        """A confirmed pause / resume / cancel / recover, through the task's
        own declared operation for it - run as whoever started the task, like
        its checks (final integrated review). What a task's "resume" does was
        chosen by its starter, so the owner asking for it must not lend it the
        owner's authority: if the starter may no longer do it, it is refused
        and the owner is told how to act on the device themselves."""
        from src.services.authority.initiator import NotYours, acting_for, initiator_person, may_act_on
        from src.services.automation.tick import _authority
        from src.services.people.acting import acting_person

        task = self.tasks.get(reference)
        if task is None:
            raise ValueError(f"there is no supervised task called '{reference}'")
        if not may_act_on(task.initiator):
            raise NotYours(f"the task '{task.title}'")
        if action not in task.controls:
            offered = ", ".join(sorted(task.controls)) or "nothing"
            raise ValueError(f"'{task.title}' declares no way to {action} it (it can: {offered})")
        if action == "recover" and task.recoveries >= task.max_recoveries:
            raise ValueError(f"'{task.title}' has been recovered {task.recoveries} time(s), its limit - "
                             "it needs a person to look at it")
        control = task.controls[action]
        at = _now()
        with acting_for(task.initiator, _authority(self._ecosystem)):
            result = self._run(task, control["operation"], control.get("params") or {})
        starter = initiator_person(task.initiator)
        if not result.ok and starter != acting_person() and self._starter_refused(task, control["operation"]):
            result = replace(result, detail=(
                f"it runs as {starter}, who started it and may not do that now - nothing was done. To act on the "
                f"device yourself, use '{control['operation']}' on '{task.connection}'; the task can then be removed"))
        if not result.ok:
            noted = _note(task, f"{action} refused by the device: {result.detail or result.status.value}", at)
            self.tasks.put(noted)
            return noted, result
        state = {"pause": "paused", "resume": "running", "cancel": "cancelled", "recover": "running"}[action]
        changed = replace(task, state=state, recoveries=task.recoveries + (1 if action == "recover" else 0),
                          progressed_at=at.isoformat() if state == "running" else task.progressed_at)
        changed = _note(changed, f"{action} by {by}", at)
        self.tasks.put(changed)
        self._observe(changed, at)
        return changed, result

    def _starter_refused(self, task: SupervisedTask, operation: str) -> bool:
        """Whether the task's starter's own authority (not the device) refuses
        ``operation`` now. Asked only - nothing runs, no approval is spent."""
        from src.services.authority.initiator import acting_for
        from src.services.automation.tick import _authority

        refusal_for = getattr(self._connection(task.connection), "refusal_for", None)
        with acting_for(task.initiator, _authority(self._ecosystem)):
            return bool(callable(refusal_for) and refusal_for(operation, ask=False))

    def unfollowable(self, task: SupervisedTask) -> bool:
        """Whether someone else started this task and may no longer even read
        its state - so nothing is supervising it, and nothing could cancel it
        as them."""
        from src.services.authority.initiator import initiator_person
        from src.services.people.person import OWNER

        if initiator_person(task.initiator) == OWNER:
            return False
        try:
            return self._starter_refused(task, task.status["operation"])
        except ValueError:
            return True

    def check(self, task: SupervisedTask, at: "datetime | None" = None) -> SupervisedTask:
        """Read the task's status now, observe it, and move its state - raising
        an event (with the recovery proposed, when one is declared) on a
        failure or a stall."""
        at = at or _now()
        try:
            result = self._run(task, task.status["operation"], task.status.get("params") or {})
        except ValueError as exc:
            noted = _note(replace(task, checked_at=at.isoformat()), f"could not check: {exc}", at)
            self.tasks.put(noted)
            return noted
        if not result.ok:
            noted = _note(replace(task, checked_at=at.isoformat()), f"status unreadable: {result.detail}", at)
            self.tasks.put(noted)
            return noted
        data = result.data if result.data is not None else {}
        progress_value = (_lookup(data, task.status["progress_path"]) if task.status.get("progress_path")
                          else _find(data, ("progress", "percent", "percentage", "completion", "done_fraction"))[1])
        state_value = (_lookup(data, task.status["state_path"]) if task.status.get("state_path")
                       else _find(data, ("state", "status", "phase"))[1])
        progress = progress_fraction(progress_value)
        reported = classify_state(state_value)
        previous_state = task.state
        moved = progress is not None and (task.progress is None or abs(progress - task.progress) > 1e-9)
        state = task.state
        if reported in ("completed", "failed", "cancelled", "paused"):
            state = reported
        elif progress is not None and progress >= 1.0 and not reported:
            state = "completed"
        elif reported == "running" and task.state in ("stalled", "paused", "failed"):
            state = "running"
        progressed_at = at.isoformat() if moved or state != previous_state else (task.progressed_at or at.isoformat())
        if state == "running" and task.progressed_at:
            try:
                quiet = (at - datetime.fromisoformat(progressed_at)).total_seconds()
            except ValueError:
                quiet = 0
            if quiet >= task.stall_seconds:
                state = "stalled"
        checked = replace(task, state=state, progress=progress if progress is not None else task.progress,
                          last_reading=data if isinstance(data, Mapping) else {"value": data},
                          checked_at=at.isoformat(), progressed_at=progressed_at)
        if state != previous_state:
            checked = _note(checked, f"{previous_state} -> {state}", at)
        if state != previous_state and state in ("failed", "stalled"):
            # Offering a recovery is an attempt: counted when offered, so the
            # limit holds however (and wherever) the person answers.
            offers = "recover" in checked.controls and checked.recoveries < checked.max_recoveries
            checked = replace(checked, recoveries=checked.recoveries + (1 if offers else 0))
            self.tasks.put(checked)
            self._observe(checked, at)
            self._raise(checked, at, offered=offers)
            return checked
        self.tasks.put(checked)
        self._observe(checked, at)
        if state != previous_state and state == "completed":
            self._raise(checked, at, finished=True)
        return checked

    def due(self, at: datetime) -> "list[SupervisedTask]":
        found = []
        for task in self.tasks.all():
            if task.state not in ACTIVE:
                continue
            try:
                last = datetime.fromisoformat(task.checked_at) if task.checked_at else None
            except ValueError:
                last = None
            if last is None or (at - last).total_seconds() >= task.check_seconds:
                found.append(task)
        return found

    def _observe(self, task: SupervisedTask, at: datetime) -> None:
        from src.services.observations.store import Observation

        batch = [Observation(task.title, "state", task.state, observed_at=at, source=f"task:{task.task_id}")]
        if task.progress is not None:
            batch.append(Observation(task.title, "progress", round(task.progress * 100, 2), observed_at=at, unit="%",
                                     source=f"task:{task.task_id}"))
        self._ecosystem.observe(batch)

    def _raise(self, task: SupervisedTask, at: datetime, *, finished: bool = False, offered: bool = False) -> None:
        from src.services.automation.conditions import Event

        recover = task.controls.get("recover")
        can_recover = recover is not None and offered and not finished
        if finished:
            label, detail = f"{task.title} finished", f"'{task.title}' on '{task.connection}' reports it is done"
        elif task.state == "stalled":
            label = f"{task.title} has stalled"
            detail = f"no progress for {task.stall_seconds // 60} min (last {task.progress or 0:.0%})"
        else:
            label = f"{task.title} failed"
            reading = task.last_reading.get("error") or task.last_reading.get("message") or ""
            detail = f"'{task.connection}' reports it failed" + (f": {reading}" if reading else "")
        if recover is not None and not can_recover and not finished:
            detail += f" - recovery offered {task.recoveries} time(s) already, its limit; it needs a person"
        elif can_recover:
            detail += f" (recovery {task.recoveries} of {task.max_recoveries})"
        event = Event(
            event_id=uuid.uuid4().hex[:12], condition_id=f"task:{task.task_id}", label=label,
            fired_at=at.isoformat(), value=task.state, detail=detail,
            response="propose" if can_recover else "notify",
            action={"connection": task.connection, "operation": recover["operation"],
                    "params": dict(recover.get("params") or {}), "task": task.task_id} if can_recover else None,
            status="proposed" if can_recover else "new", initiator=dict(task.initiator),
        )
        self._ecosystem.engine.publish(event)


def supervision_step(ecosystem: Any, connections: Any, now: datetime) -> "str | None":
    """The tick step: check every running task that is due."""
    from src.services.authority.initiator import acting_for
    from src.services.automation.tick import _authority

    supervisor = Supervisor(ecosystem, connections)
    lines = []
    for task in supervisor.due(now):
        # Phase 13 M2 review (R2): checked as whoever started it - never the
        # owner in their place.
        with acting_for(task.initiator, _authority(ecosystem)):
            checked = supervisor.check(task, now)
        progress = f" {checked.progress:.0%}" if checked.progress is not None else ""
        lines.append(f"{checked.title}: {checked.state}{progress}")
    return ("supervised: " + "; ".join(lines)) if lines else None


from src.services.automation.tick import register_tick_step  # noqa: E402

register_tick_step("supervision", supervision_step)
