"""A connection, operated only by those who may.

Phase 13, second milestone. Declared services, sites and the devices behind
them are the installation owner's (``connection:<name>``). Every connection an
agent is equipped with comes from ``build_all_connections``, which wraps each
in this guard, so any route that reaches one - the connected-action
capability, a tool, a watch, a live view - meets the same check at the one
place an operation actually happens: ``execute`` and ``stream``.

The owner operates everything, as always. Anyone else needs a grant naming
the connection and the operation (``connection:living-room-lamp turn_on``, or
``*`` for all of that one connection's operations). A refusal is an honest
``UNAUTHORIZED`` result saying why - it never marks the connection unavailable,
because one person's lack of access says nothing about the device.

Describing a connection (its name, operations, availability) needs no grant:
it is how a refusal can be explained at all.
"""

from __future__ import annotations

from typing import Any

from src.providers.connection import Connection, ConnectionResult, ConnectionStatus, StreamResult
from src.services.authority.gates import decide
from src.services.authority.scope import Scope


class AuthorisedConnection:
    def __init__(self, inner: Connection, name: str) -> None:
        self._inner = inner
        self._scope_name = name

    @property  # type: ignore[misc]
    def __class__(self):  # noqa: D401 - reads as the connection it guards
        return type(self._inner)

    def unguarded(self) -> Connection:
        return self._inner

    def refusal_for(self, operation: str, *, ask: bool = True) -> "str | None":
        """Why the acting person may not perform ``operation`` here, or None -
        asked before a confirmation is offered (Phase 13 M2 review), so nobody
        is asked "Proceed?" about something they cannot do. Only a question:
        an approval the owner gave for one use is left for that use (final
        integrated review - asking used to spend it, so an operation granted
        "with approval" could never actually run)."""
        decision = decide(Scope("connection", self._scope_name), operation, spend=False, ask=ask)
        return None if decision.allowed else decision.reason

    def _refusal(self, operation: str) -> "str | None":
        """The use itself: decided again, spending a one-use approval."""
        decision = decide(Scope("connection", self._scope_name), operation)
        return None if decision.allowed else decision.reason

    def execute(self, operation: str, **params: Any) -> ConnectionResult:
        refusal = self._refusal(operation)
        if refusal:
            return ConnectionResult(operation=operation, status=ConnectionStatus.UNAUTHORIZED, detail=refusal,
                                    source=self._scope_name)
        return self._inner.execute(operation, **params)

    def stream(self, operation: str, **kwargs: Any) -> StreamResult:
        refusal = self._refusal(operation)
        if refusal:
            return StreamResult(operation=operation, status=ConnectionStatus.UNAUTHORIZED, detail=refusal,
                                source=self._scope_name, ended_because="error")
        return self._inner.stream(operation, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def __repr__(self) -> str:
        return f"<AuthorisedConnection {self._scope_name!r} over {self._inner!r}>"
