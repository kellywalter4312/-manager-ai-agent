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
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Iterator

from src.services.people.person import OWNER, PersonError, valid_person_id

_ACTING: "ContextVar[str | None]" = ContextVar("acting_person", default=None)


def acting_person() -> str:
    """The person this request runs for: the one a door established, else the
    installation's owner."""
    return _ACTING.get() or OWNER


def is_owner_acting() -> bool:
    return acting_person() == OWNER


def enter_acting(person_id: str) -> Token:
    """Begin acting as ``person_id``; pass the token to ``leave_acting``.
    For a request handler whose one request spans several methods (the
    served door enters when its gate admits a request and leaves when the
    handler finishes) - everywhere else ``acting_as`` is the form to use."""
    if not valid_person_id(person_id):
        raise PersonError(f"'{person_id}' is not a person id")
    return _ACTING.set(person_id)


def leave_acting(token: Token) -> None:
    _ACTING.reset(token)


@contextmanager
def acting_as(person_id: str) -> Iterator[str]:
    """Run the enclosed work as ``person_id``; restored however it ends."""
    if not valid_person_id(person_id):
        raise PersonError(f"'{person_id}' is not a person id")
    token = _ACTING.set(person_id)
    try:
        yield person_id
    finally:
        _ACTING.reset(token)
