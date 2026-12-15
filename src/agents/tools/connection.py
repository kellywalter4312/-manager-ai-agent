"""The governed boundary between Alfred (or a specialist) and one
operation on one Connection - Stage 16's own analogue of
``src/agents/tools/communication.py``.

**One tool per (connection, operation) pair, bound at construction -
never a generic dispatch a Brain could exploit to request an operation
nobody granted.** The identical reasoning Stage 15's own
``CommunicationReadTool``/``SendTool``/``CallTool`` already state: a
``Tool`` is handed its arguments and nothing else, so binding both the
connection *and* the specific operation at construction time means
``ToolSet`` membership - the same binary per-tool-name permission model
every other tool in this project already lives under - is the entire
governance surface. Granting ``connection_read_email`` never implies
any other operation, on this connection or a future one, is granted.

Generic over *which* connection and *which* operation: this file names
neither Gmail nor any future service, so a calendar/commerce/travel
connection added later needs no new Tool subclass, only a new
``ConnectionActionTool(connection, operation=..., description=...)``
constructed wherever tools are granted (see ``scripts/control_center.py``
for the identical precedent Stage 14/15 already set).

**Data-flow-through-execution checkpoint: real arguments now actually
reach the connection.** Every earlier caller passed ``{}`` and this
tool used to silently discard even that, always calling
``execute(operation)`` with no parameters at all - harmless while
nothing ever supplied any, but a hard blocker for a step that
genuinely needs to pass along a value (its own, or one an earlier step
produced). ``parameters`` (the operation's own declared
``ServiceParameter`` list) becomes this Tool's declared schema - every
required parameter in ``ToolSpec.schema``, every optional one in
``ToolSpec.optional`` - so ``ToolSet.invoke``, the one real governance
boundary every tool call already crosses, accepts exactly those names
(rejecting anything undeclared) while still allowing an optional one to
be omitted. Defaults to empty, so every existing caller that never
passes it is completely unaffected.
"""

from __future__ import annotations

from src.agents.tools.tool import Tool, ToolSpec
from src.providers.connection import Connection


def tool_name_for(connection_name: str, operation: str) -> str:
    """The Tool name one (connection, operation) pair is granted under -
    deterministic from both, so a capability handler that knows which
    connection and which operation it means can always ask
    ``ToolSet.permits(tool_name_for(connection_name, operation))``.

    Connection-scoped (Phase 7 - Universal Connection Layer), not
    merely operation-scoped: once one agent can be granted more than
    one connection at once, two different connections declaring an
    operation of the same name (two declared services both offering
    "search", say) must never collide under one ToolSet entry -
    silently shadowing one of them. Granting
    ``connection_mysite_search`` never implies any other connection's
    own "search", or any other operation on this same connection, is
    granted."""
    return f"connection_{connection_name}_{operation}"


class ConnectionActionTool(Tool):
    """One governed action through one Connection.

    Phase 13 M2 review (R6): resource-checked - the connection is always the
    guarded one (``AuthorisedConnection``), which decides every operation for
    the acting person against their own connection grant, so a person granted
    ``connection:<name> <operation>`` reaches it through this tool and nothing
    else does."""

    resource_checked = True

    def __init__(
        self,
        connection: Connection,
        *,
        operation: str,
        description: str,
        parameters: "tuple" = (),
        observe: "object | None" = None,
    ) -> None:
        from src.providers.authorised_connection import AuthorisedConnection

        if type(connection) is not AuthorisedConnection:
            connection = AuthorisedConnection(connection, connection.name)
        self._connection = connection
        self._operation = operation
        self._description = description
        self._parameters = tuple(parameters)
        # GM-01: told of every successful answer, so a reading a person asked
        # for joins the history of an operation someone declared worth
        # watching - the same observation a scheduled sample would have kept.
        # None (the default) observes nothing.
        self._observe = observe

    @property
    def spec(self) -> ToolSpec:
        schema = {p.name: str for p in self._parameters if p.required}
        optional = {p.name: str for p in self._parameters if not p.required}
        return ToolSpec(
            name=tool_name_for(self._connection.name, self._operation), description=self._description,
            schema=schema, optional=optional,
        )

    def run(self, **arguments: object) -> str:
        result = self._connection.execute(self._operation, **arguments)
        if not result.ok:
            raise RuntimeError(result.detail or f"{self._operation} did not succeed")
        if self._observe is not None:
            try:
                self._observe(self._connection.name, self._operation, dict(arguments), result)
            except Exception:  # noqa: BLE001 - keeping a history never costs the answer
                pass
        return result.detail or f"{self._operation} succeeded"
