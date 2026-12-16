"""Whose request is running - the acting person, carried with the request.

A door establishes it once, where a request enters (the served page sets it
per request from the signed-in session or the device token's person), and
everything that request reaches - the Manager, a delegated specialist, a
capability, a tool, a memory store - reads it here. It is a context variable,
so it follows the request through every call on its thread and never leaks
into another request's thread.

With no door around a call - the terminal Control Center, the heartbeat, the
ecosystem tick, a script - the acting person is the installation's owner, as
it has always been: that is the single-owner installation working unchanged.

Phase 13, second milestone: the acting person travels as an ``ActingContext``
- the person, the authentication methods the request actually presented, and
the authority that decides what that person may do. The authority rides with
the person rather than living in a global, so a delegated specialist, a
capability or a tool deep inside the request asks the very authority the door
admitted the request under, and two requests never share one by accident.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

from src.services.people.person import OWNER, PersonError, valid_person_id


@dataclass(frozen=True)
class ActingContext:
    """Who a request runs for, how that was established, and who decides.

    ``authority`` is the ``src.services.authority.Authority`` deciding for this
    person; None means nobody was given the power to grant this person
    anything, so only what is theirs by nature is open (fail closed).
    ``methods`` are the authentication methods the door verified for this
    request (``src/services/authentication``) - never a recognition signal.
    """

    person: str
    authority: Any = None
    methods: "tuple[str, ...]" = ()
    via: str = ""
    # Final integrated review: the one-use approvals this request has already
    # spent on a resource it may open more than once while it runs (an artifact
    # is looked up, then read, then revised) - one request is one use.
    opened: "set" = field(default_factory=set, compare=False, repr=False)


_LOCAL = ActingContext(OWNER, methods=("local_process",), via="local")
_ACTING: "ContextVar[ActingContext | None]" = ContextVar("acting_context", default=None)


def acting_context() -> ActingContext:
    """The whole acting context: the one a door established, else the
    installation's owner at the machine Alfred runs on."""
    return _ACTING.get() or _LOCAL


def acting_person() -> str:
    """The person this request runs for: the one a door established, else the
    installation's owner."""
    return acting_context().person


def is_owner_acting() -> bool:
    return acting_person() == OWNER


def _context(person_id: str, authority: Any, methods: "Iterable[str]", via: str) -> ActingContext:
    if not valid_person_id(person_id):
        raise PersonError(f"'{person_id}' is not a person id")
    return ActingContext(person_id, authority, tuple(methods or ()), via)


def enter_acting(person_id: str, *, authority: Any = None, methods: "Iterable[str]" = (), via: str = "") -> Token:
    """Begin acting as ``person_id``; pass the token to ``leave_acting``.
    For a request handler whose one request spans several methods (the
    served door enters when its gate admits a request and leaves when the
    handler finishes) - everywhere else ``acting_as`` is the form to use."""
    return _ACTING.set(_context(person_id, authority, methods, via))


def leave_acting(token: Token) -> None:
    _ACTING.reset(token)


@contextmanager
def acting_as(person_id: str, *, authority: Any = None, methods: "Iterable[str]" = (),
              via: str = "") -> Iterator[str]:
    """Run the enclosed work as ``person_id``; restored however it ends."""
    token = _ACTING.set(_context(person_id, authority, methods, via))
    try:
        yield person_id
    finally:
        _ACTING.reset(token)
