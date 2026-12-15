"""A durable, append-only record of consequential capability actions.

Foundation Repair #4 (reconciliation audit, 2026-09-05): the audit found a
real, complete, persisted history for *governed evolution* transitions
(``src.services.evolution.ledger_store``), and nothing equivalent for an
*ordinary* consequential action - a message actually sent, a document
actually generated, a connection actually acted through. Those were
observable only in the Control Center's own in-memory ``history`` command
(``src.control_center.observer.ControlCenter.history``), which is real but
does not survive a restart, because the object that holds it is rebuilt
fresh every process the same way the Manager itself is.

**What counts as "consequential" here, precisely.** Not "any capability that
happened to touch a tool" - ``ConversationTurn.tool_used`` names a need
declared by the small, separate ``GENERAL_CAPABILITIES`` table (today:
research/web_search and coding/code_assistant), which has nothing to do with
whether ``connected_action``, ``communication`` or ``media_production`` ever
ran. Consequential here means ``ConversationTurn.capability`` is one of
``CONSEQUENTIAL_CAPABILITIES`` (see below) - the small, named set of
capabilities whose own code in capabilities.py only ever returns
``TaskResult.success`` *after* a real ``request.tools.invoke()`` call
reported ``ok``. An ordinary conversational turn, or one of this project's
read-only lookups (``knowledge``, ``live_information``, ``web_search``),
writes nothing here, the same way ``retain_what_was_asked_for`` writes
nothing for an ordinary remark.

**Privacy discipline, unchanged from the rest of this project.**
``MemoryRecord.describe()`` excludes a record's own content from logs on
purpose (see its own docstring); this store follows the identical rule.
An entry names *what kind* of action was attempted, by whom, through which
capability, and whether it succeeded - never the request's words, never a
tool's arguments, never its output. "What did Alfred do" must be
answerable without also reconstructing a private conversation.

**Schema-versioned and append-only**, the same "read fresh, write whole"
discipline ``ledger_store.py`` already uses for exactly the same reason:
a partial write must never leave the file half old and half new.

**What "succeeded" precisely means, and does not.** ``succeeded=True`` is
exact: the capability's own code path proves the tool ran and returned
success. ``succeeded=False`` is honest but coarser: the action did not
complete, which covers both "the tool ran and failed" and "a permission or
authorization check upstream of the tool refused it first, and the tool
was never reached." This log answers "was a consequential action
attempted, and did it complete" - exactly which gate stopped it is what
the ordinary failure message already tells the person in the moment, and
is not duplicated here.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from src.core.versioning import MigrationChain, MigrationUnavailable
from src.utils.logging import get_logger

logger = get_logger(__name__)

DEFAULT_ACTION_LOG_PATH = Path("data") / "audit" / "action_log.json"

# This store's own on-disk shape - distinct from, and never derived from,
# any other store's SCHEMA_VERSION (src/core/versioning.py's own point).
SCHEMA_VERSION = 1
MIGRATIONS = MigrationChain(())

# The ManagerCapability names whose own code in src/manager/capabilities.py
# only ever returns TaskResult.success() after a real request.tools.invoke()
# call reported ok - see this module's own docstring for exactly why this,
# and not ConversationTurn.tool_used, is the accurate signal. Deliberately
# excludes this project's read-only lookups (knowledge, live_information,
# web_search): real and governed, but not consequential in the sense Phase 8
# means by the word - nothing external changes because of them.
CONSEQUENTIAL_CAPABILITIES: frozenset[str] = frozenset(
    {"connected_action", "communication", "media_production", "generate_document",
     # GM campaign: declaring what the ecosystem watches, or a condition over
     # it, is a durable write the person asked for, recorded like any other.
     "observation_watch", "condition_watch",
     # GM-13: a rule about how personal information is handled is policy.
     "sensitivity_rules",
     # GM-15: declaring a group, or an action confirmed on all its members.
     "entity_groups",
     # GM-06: declaring or changing a live view.
     "live_view",
     # GM-05: declaring a zone, or a measured model reconstructed from a capture.
     "spatial_model",
     # GM-12: the owner's capture policy - consent, pause, retention, redaction.
     "capture_policy",
     # GM-07: a project created or a new version of one made.
     "project_artifact",
     # GM-14: a voice in a recording named by a person.
     "speaker_separation",
     # GM-08: an artifact published (or rolled back) to a declared destination.
     "deployment",
     # GM-11: device work started, paused, resumed, cancelled or recovered.
     "supervised_task",
     # GM-10: an anchor placed, or what an input stands for declared.
     "spatial_interaction"}
)

# A hard cap on how many entries a single load keeps in memory / rewrites on
# each append. Bounded for the same reason Memory.recall takes a limit: an
# ever-growing single JSON file rewritten in full on every consequential
# action would make using the system slower the more it was used. Oldest
# entries are dropped first - "the last N consequential actions" is what
# the Control Center actually needs to answer "what did Alfred just do",
# not an unbounded ledger.
MAX_ENTRIES = 500


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ActionLogEntry:
    """One consequential action, attempted - never its content.

    ``capability`` is which ``ManagerCapability`` handled the request (one
    of ``CONSEQUENTIAL_CAPABILITIES`` above, e.g. "connected_action" or
    "communication") - never a specific tool name, because which
    concrete tool answered can vary per connection (see
    ``connected_action``'s own docstring on this) and is not this log's
    concern: the capability is what a person or a governance review would
    ask "did Alfred do X", not which internal tool happened to carry it
    out.
    """

    timestamp: str
    actor: str
    capability: str
    succeeded: bool
    # Phase 13: whose request this was, when it was not the installation
    # owner's - empty, and absent from the file, for the owner (every row ever
    # written before people were modelled, and every owner row since).
    person: str = ""

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "actor": self.actor,
            "capability": self.capability,
            "succeeded": self.succeeded,
            **({"person": self.person} if self.person else {}),
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "ActionLogEntry":
        return cls(
            timestamp=payload["timestamp"],
            actor=payload.get("actor", ""),
            capability=payload.get("capability", ""),
            succeeded=bool(payload.get("succeeded", False)),
            person=str(payload.get("person", "") or ""),
        )

    def describe(self) -> str:
        verdict = "ok" if self.succeeded else "failed"
        whose = f"  for {self.person}" if self.person else ""
        return f"{self.timestamp}  {self.actor:<12} {self.capability:<24} {verdict}{whose}"


def load_action_log(path: "Path | str | None" = None) -> tuple[ActionLogEntry, ...]:
    """Every entry on disk, oldest first - or an honestly empty tuple for
    a brand-new installation that has never taken a consequential action."""
    # P11X-05: read when called, so a location bound from Settings is the one used.
    path = DEFAULT_ACTION_LOG_PATH if path is None else path
    path = Path(path)
    if not path.exists():
        return ()

    payload = json.loads(path.read_text(encoding="utf-8"))
    on_disk_version = int(payload.get("schema_version", SCHEMA_VERSION))
    entries = payload.get("entries", ())
    if on_disk_version != SCHEMA_VERSION:
        try:
            migrated = MIGRATIONS.migrate(
                {"entries": entries}, from_version=on_disk_version, to_version=SCHEMA_VERSION
            )
        except MigrationUnavailable as exc:
            raise MigrationUnavailable(
                f"action log at '{path}' is schema version {on_disk_version}, "
                f"this code expects {SCHEMA_VERSION}, and no migration path exists: {exc}"
            ) from exc
        entries = migrated.get("entries", ())
    return tuple(ActionLogEntry.from_dict(entry) for entry in entries)


def record_action(
    entry: ActionLogEntry, path: "Path | str | None" = None
) -> tuple[ActionLogEntry, ...]:
    """Append one entry and persist the result, bounded to MAX_ENTRIES.

    Read-modify-write, like every other small persisted store in this
    project - the volume here (one entry per consequential action, not per
    conversational turn) is far too low to need anything else.
    """
    # P11X-05: read when called, so a location bound from Settings is the one used.
    path = DEFAULT_ACTION_LOG_PATH if path is None else path
    # Phase 13: the row says whose request it was whenever that was not the
    # installation owner's.
    if not entry.person:
        from src.services.people.acting import acting_person
        from src.services.people.person import OWNER

        person = acting_person()
        if person != OWNER:
            from dataclasses import replace

            entry = replace(entry, person=person)
    scope = _COLLECTING.get()
    if scope is not None and entry.succeeded and not entry.capability.startswith(OWNER_STATE_PREFIX):
        # A door recorded this action itself: the owner-state writes made
        # while doing it are part of that one row.
        scope.covered = True
    existing = list(load_action_log(path))
    existing.append(entry)
    if len(existing) > MAX_ENTRIES:
        existing = existing[-MAX_ENTRIES:]

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": SCHEMA_VERSION,
        "entries": [item.to_dict() for item in existing],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return tuple(existing)


# ---------------------------------------------------------------------------
# Owner-state writes, audited by default (P11X-05, second half; 2026-12-14).
#
# The rows above are written by a door - the Control Center records an
# administrative command, the conversation door a consequential turn - and a
# door records only when its caller passes a log. So a write to the owner's
# own state that came through no door, or through a door whose caller passed
# none, left no trail (P11X-03: three production writes in two days by ad-hoc
# probes, none recorded). Now the owner-state stores report each write
# themselves - governed config, credential store, service and site registries,
# the access record, and the owner-declared GM documents - and every such
# write is recorded unless a door records the same action itself:
#
#   * a store calls ``record_owner_state_write(store)`` after a write that
#     changed what is on disk (an identical rewrite is not written at all, so
#     reading never produces a row);
#   * a door runs its work inside ``owner_state_writes(actor)``, which collects
#     those writes, each store once. If the door records the action in a row
#     of its own that says it succeeded, that row is the record (one action,
#     one row). Otherwise - the door records nothing for this work, or its row
#     says the action failed although the owner's state changed - each store
#     written is recorded under the door's actor when the work ends;
#   * with no door around it the write is recorded at once, by ``DIRECT``.
#
# Deliberately not here: the evolution ledger (every governed transition is
# recorded in its own history by the code that makes it, a rejection
# included - P11-EXE/RBK; its component seeding is discovery, not a decision),
# memory (what an agent learned - written on ordinary
# remarks), sessions (the record of a conversation, saved every turn), the
# artifact store (its creations are consequential turns, recorded by the
# door), and the background tick's own bookkeeping (readings, condition
# state, events, capture and task progress, deployment history) - none is an
# owner's decision, and recording them would call ordinary use consequential.
# Like every row here, an entry names the store, never its content.
# ---------------------------------------------------------------------------

OWNER_STATE_PREFIX = "owner_state."

# Who wrote, when no door attributed the write: a script, a probe, a direct
# call into a store's own API.
DIRECT = "direct"


class OwnerStateWrites:
    """What one door's work wrote to owner state, and whether the door's own
    row already records it."""

    def __init__(self, actor: str, path: "Path | str | None" = None) -> None:
        self.actor = actor
        self.path = path
        self.stores: "list[str]" = []
        self.covered = False


_COLLECTING: "ContextVar[OwnerStateWrites | None]" = ContextVar("owner_state_writes", default=None)


def record_owner_state_write(store: str) -> None:
    """A store just changed the owner's state on disk. Collected for the door
    whose work this is, or - with no door around it - recorded now."""
    scope = _COLLECTING.get()
    if scope is not None:
        if store not in scope.stores:
            scope.stores.append(store)
        return
    _record_owner_state(store, actor=DIRECT)


@contextmanager
def owner_state_writes(actor: str, path: "Path | str | None" = None) -> Iterator[OwnerStateWrites]:
    """Run a door's work with its owner-state writes collected; when it ends
    (however it ends - a write that happened is recorded even if the work
    then raised), record them unless the door's own row covered them.
    ``actor`` may be changed inside, once the door knows who acted."""
    scope = OwnerStateWrites(actor, path)
    token = _COLLECTING.set(scope)
    try:
        yield scope
    finally:
        _COLLECTING.reset(token)
        if not scope.covered:
            for store in scope.stores:
                _record_owner_state(store, actor=scope.actor, path=scope.path)


def _record_owner_state(store: str, *, actor: str, path: "Path | str | None" = None) -> None:
    try:
        record_action(
            ActionLogEntry(
                timestamp=utc_now().isoformat(),
                actor=actor,
                capability=OWNER_STATE_PREFIX + store,
                succeeded=True,
            ),
            path=path,
        )
    except Exception as exc:  # the write itself already happened - never undo it, never hide this
        logger.warning("the write to owner state '%s' happened but could not be audited: %s", store, exc)


def unchanged_on_disk(path: "Path | str", text: str) -> bool:
    """True when ``path`` already holds exactly ``text`` - a save that would
    change nothing, so it is not written (no new modification time, no row)."""
    try:
        return Path(path).read_text(encoding="utf-8") == text
    except (OSError, UnicodeDecodeError):
        return False
