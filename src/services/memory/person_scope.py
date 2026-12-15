"""One canonical store per agent, seen per person (Phase 13).

Every agent keeps one memory - Alfred his, each specialist its own - and that
does not change: there is no store per person and no copy of an agent per
person. What changes is that each record now says whose it is
(``MemoryRecord.person``), and this view, put around every store the memory
factory builds, shows the acting person (``src/services/people/acting.py``)
only their own records:

    remember   a record with no owner is written as the acting person's (the
               owner's records keep the empty owner they have always had, so a
               single-owner installation's files are byte-for-byte unchanged)
    recall     returns only records visible to the acting person
    forget     removes a record only if it is visible to the acting person
    clear      removes only the acting person's records

A record written before people were modelled has no owner and is the
installation owner's - that is the existing installation used in place, with
nothing migrated. So a delegated specialist, a capability or the Brain's
profile view each reach exactly the requesting person's memories through the
store they already use, and never another person's because Alfred delegated
the work.

``unscoped()`` is the whole store, for the system's own duties that span
everyone - retention purging, schema maintenance - never for answering a
person.
"""

from __future__ import annotations

import dataclasses
from typing import Any, Iterable

from src.services.memory.memory import Memory, MemoryRecord
from src.services.people.acting import acting_person
from src.services.people.person import OWNER

_ALL = 2 ** 31 - 1


def visible_to(record: MemoryRecord, person: str) -> bool:
    """Whether ``person`` may see ``record``: their own, or - for the owner -
    one written before records had owners."""
    owner = getattr(record, "person", "") or ""
    return owner == person or (not owner and person == OWNER)


class PersonScopedMemory:
    """A view, not a memory implementation: it stores nothing of its own and
    is not a third ``Memory`` (the canonical two stay the only ones). It reads
    as the backend it scopes - ``isinstance(view, Memory)`` and
    ``isinstance(view, PersistentMemory)`` hold - and answers the same four
    calls."""

    def __init__(self, inner: Memory) -> None:
        self._inner = inner

    def unscoped(self) -> Memory:
        return self._inner

    @property  # type: ignore[misc]
    def __class__(self):  # noqa: D105 - the proxy's own identity
        """Reads as the backend it scopes, the way a proxy does: a persistent
        store is still ``isinstance(store, PersistentMemory)``, and a screen
        naming the backend names the real one. ``type(store)`` is this view."""
        return type(self._inner)

    def remember(self, record: MemoryRecord) -> MemoryRecord:
        person = acting_person()
        if not record.person and person != OWNER:
            record = dataclasses.replace(record, person=person)
        return self._inner.remember(record)

    def recall(self, query: str = "", *, kind: "str | None" = None, tags: Iterable[str] = (),
               limit: int = 10) -> "tuple[MemoryRecord, ...]":
        person = acting_person()
        found = self._inner.recall(query, kind=kind, tags=tags, limit=_ALL)
        return tuple(r for r in found if visible_to(r, person))[:limit]

    def _visible(self) -> "tuple[MemoryRecord, ...]":
        person = acting_person()
        return tuple(r for r in self._inner.recall(limit=_ALL) if visible_to(r, person))

    def forget(self, record_id: str) -> bool:
        if not any(r.id == record_id for r in self._visible()):
            return False
        return self._inner.forget(record_id)

    def clear(self) -> int:
        removed = 0
        for record in self._visible():
            removed += bool(self._inner.forget(record.id))
        return removed

    def __len__(self) -> int:
        return len(self._visible())

    def __getattr__(self, name: str) -> Any:
        # Anything a particular backend offers beyond the contract (its path,
        # its schema helpers) is the backend's, reached as before.
        return getattr(self._inner, name)

    def __repr__(self) -> str:
        return f"PersonScopedMemory({self._inner!r})"
