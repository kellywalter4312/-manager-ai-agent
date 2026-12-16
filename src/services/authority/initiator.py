"""Who set deferred work going - and running it as them, never as the owner.

Phase 13, second milestone, review finding R2. Work that runs later - a watch
sampled on the ecosystem tick, a supervised task checked while nobody is
talking - used to run as whoever the tick runs as: the installation's owner.
Work a member set going must never borrow the owner's authority that way.

So the record of deferred work keeps its **initiator**: the person, and the
authentication methods they had proved themselves with when they set it going
(the names of the methods, never a secret). Whatever runs it later runs it as
that person, under the authority deciding for them at that moment: they must
still be an active person, their grant must still be in force and the
resource must still allow the operation - so revoking the person or the grant
stops the very next run. A record with no initiator is the owner's, as every
record made before people were modelled is; the initiator is written only for
someone else, so the owner's records keep their old shape.

Nothing here ever substitutes the owner for a member: with no authority to
decide for them, a member's deferred work runs with nothing granted at all.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Mapping

from src.services.people.acting import acting_as, acting_context
from src.services.people.person import OWNER

BACKGROUND = "background"


def initiator_now() -> dict:
    """The acting person as the initiator of work being set going now - empty
    for the installation's owner."""
    context = acting_context()
    if context.person == OWNER:
        return {}
    return {"person": context.person, "methods": list(context.methods),
            "at": datetime.now(timezone.utc).isoformat()}


def initiator_person(initiator: "Mapping[str, Any] | None") -> str:
    return str((initiator or {}).get("person") or "").strip() or OWNER


def may_act_on(initiator: "Mapping[str, Any] | None") -> bool:
    """Whether the acting person may change, trigger or remove deferred work
    with this initiator: the owner may (governance over the installation -
    and the work still runs as its initiator); anyone else only their own."""
    person = acting_context().person
    return person == OWNER or initiator_person(initiator) == person


def may_see(initiator: "Mapping[str, Any] | None") -> bool:
    """Whether deferred work with this initiator is the acting person's to be
    shown: the owner sees what runs on the installation; anyone else sees their
    own and the installation owner's (what a granted capability opens to them)
    - never another member's, which is not the owner's to share (R3)."""
    person = acting_context().person
    return person == OWNER or initiator_person(initiator) in (OWNER, person)


class NotYours(PermissionError):
    """Deferred work someone else set going - not the acting person's to change."""

    def __init__(self, what: str = "that") -> None:
        super().__init__(f"{what[:1].upper()}{what[1:]} was set going by someone else - it is not yours to change.")


@contextmanager
def addressing(initiator: "Mapping[str, Any] | None", authority: Any) -> Iterator[str]:
    """Run the enclosed *telling* as the person it is for, whoever's reading
    brought it about: their room, their pending question. Unlike ``acting_for``
    this always changes to the owner for the owner's own - a member's watch can
    be what makes the owner's condition true, and the owner is still the one to
    be told and asked. For saying things only: nothing is executed in here."""
    person = initiator_person(initiator)
    if person != OWNER:
        with acting_for(initiator, authority) as told:
            yield told
        return
    with acting_as(OWNER, methods=("local_process",), via=BACKGROUND):
        yield OWNER


@contextmanager
def acting_for(initiator: "Mapping[str, Any] | None", authority: Any) -> Iterator[str]:
    """Run the enclosed deferred work as the person who set it going. The
    owner's own work runs in the context it is run from, as always."""
    person = initiator_person(initiator)
    if person == OWNER:
        yield OWNER
        return
    methods = tuple(str(m) for m in (initiator or {}).get("methods") or ())
    with acting_as(person, authority=authority, methods=methods, via=BACKGROUND):
        yield person
