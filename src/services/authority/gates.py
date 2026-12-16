"""The boundaries' side of authority - what each guard asks, read from the
acting context so it follows the request wherever it goes.

The four places work can reach something, and the one question each asks:

    agents      ``agent_refusal``      may this person work with this agent?
                (ManagerAgent.take_action - every routed, addressed or handed
                -over piece of work passes it; the Manager is everyone's)
    capability  ``capability_authority`` may this person use this capability?
                (the Manager's own dispatch and the specialists' - both)
    tools       ``tool_refusal``       may this person's request invoke this tool?
                (ToolSet.invoke - the one boundary every tool call crosses)
    resources   ``decide``             may this person read/write/operate this?
                (the artifact store, the mailbox, each connection - so a route
                nobody thought of still meets the check)

A capability declares how open it is to people other than the owner
(``ManagerCapability.person_access``):

    personal        every signed-in person, on their own things (talking, their
                    own memories, arithmetic, the clock)
    resource        open, because everything it reaches checks its own grants
                    (operating a connection: each connection is granted itself)
    delegated       the default: it works with the owner's resources, so it
                    needs a grant - a capability added tomorrow is closed to
                    everyone but the owner until somebody decides otherwise
    administrative  the owner's alone, never grantable

**Tools inside a granted capability.** When the owner grants someone a
capability, the tools that capability works through are part of what was
granted: while it runs, its tools need no separate grant. A capability open
by nature (open conversation, say) carries no such allowance - the Brain
talking to a member cannot pick up the owner's tools on the way.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from src.services.authority.resolver import ADMIN, DENIED, OWN, OWNER_BASIS, PERSONAL, Decision
from src.services.authority.scope import Scope
from src.services.people.acting import acting_context
from src.services.people.person import OWNER

PERSONAL_ACCESS = "personal"
RESOURCE_ACCESS = "resource"
DELEGATED_ACCESS = "delegated"
ADMINISTRATIVE_ACCESS = "administrative"
PERSON_ACCESS = (PERSONAL_ACCESS, RESOURCE_ACCESS, DELEGATED_ACCESS, ADMINISTRATIVE_ACCESS)

_GRANTED_CAPABILITY: "ContextVar[str]" = ContextVar("granted_capability", default="")
_RUNNING_CAPABILITY: "ContextVar[str]" = ContextVar("running_capability", default="")
_RUNNING_APPROVAL: "ContextVar[str]" = ContextVar("running_approval", default="")


def running_capability() -> str:
    """The capability the acting person is being served by right now - what a
    confirmation it raises was raised under."""
    return _RUNNING_CAPABILITY.get()


def running_approval() -> str:
    """The owner's approval the running capability was used under, if it was -
    so a confirmation it raises carries that one use forward, never a new one."""
    return _RUNNING_APPROVAL.get()


def decide(scope: Scope, operation: str = "use", *, resource_owner: "str | None" = None, personal: bool = False,
           record: bool = True, continuing: bool = False, spend: bool = True, ask: bool = True) -> Decision:
    """The acting person's authority for ``operation`` on ``scope``.
    ``spend``/``ask``: see ``Authority.decide`` - pass ``spend=False`` for any
    question asked before the use it is about, or a one-use approval is gone
    before the use happens."""
    context = acting_context()
    person = context.person
    if person == OWNER:
        if resource_owner is not None and resource_owner != OWNER:
            return Decision(False, DENIED, "That belongs to someone else.", person, scope, operation)
        return Decision(True, OWNER_BASIS, "the installation's owner", person, scope, operation)
    authority = context.authority
    if authority is None:
        # Nobody is deciding for this person, so nothing can have been granted:
        # only what is theirs by nature (fail closed).
        if scope.kind == "admin":
            return Decision(False, ADMIN, "That is for the installation's owner to do.", person, scope, operation)
        if resource_owner is not None and resource_owner == person:
            return Decision(True, OWN, "it is yours", person, scope, operation)
        if personal:
            return Decision(True, PERSONAL, "open to everyone signed in, on their own things", person, scope, operation)
        return Decision(False, DENIED, "You haven't been given access to that. The installation's owner can grant it.",
                        person, scope, operation)
    return authority.decide(person, scope, operation, methods=context.methods, resource_owner=resource_owner,
                            personal=personal, record=record, continuing=continuing, spend=spend, ask=ask)


def agent_refusal(agent_name: str, *, record: bool = True, spend: bool = True, ask: bool = True) -> "str | None":
    decision = decide(Scope("agent", agent_name), "engage", record=record, spend=spend, ask=ask)
    return None if decision.allowed else decision.reason


@contextmanager
def capability_authority(capability: Any, *, continuing_approval: bool = False) -> Iterator[Decision]:
    """Decide whether the acting person may use ``capability``, and - when the
    owner granted it - let the tools it works through run under that grant
    until it finishes. ``continuing_approval``: this is the second half of one
    use the owner already approved (a confirmation's yes) - no new approval."""
    name = str(getattr(capability, "name", capability))
    access = getattr(capability, "person_access", DELEGATED_ACCESS)
    if access == ADMINISTRATIVE_ACCESS:
        decision = decide(Scope("admin", name), "manage")
    else:
        decision = decide(Scope("capability", name), "use",
                          personal=access in (PERSONAL_ACCESS, RESOURCE_ACCESS), continuing=continuing_approval)
    token = _GRANTED_CAPABILITY.set(name) if decision.delegated else None
    running = _RUNNING_CAPABILITY.set(name) if decision.allowed else None
    approval = _RUNNING_APPROVAL.set(decision.approval_id) if decision.allowed else None
    try:
        yield decision
    finally:
        if approval is not None:
            _RUNNING_APPROVAL.reset(approval)
        if running is not None:
            _RUNNING_CAPABILITY.reset(running)
        if token is not None:
            _GRANTED_CAPABILITY.reset(token)


@contextmanager
def confirmation_authority(confirmation: Any, capabilities: Any) -> Iterator[Decision]:
    """The authority a "yes" executes ``confirmation`` under (Phase 13 M2
    review, R7): the capability it was raised under, decided again now for the
    person answering - who can only ever be the person it was raised for, since
    pending actions are kept per person. Never open conversation's authority:
    the tools the action works through run exactly as they did when it was
    raised, and no further. An action raised under an approved use carries that
    one approval to its yes; nothing else carries over. The owner's own pending
    actions are theirs, as always. ``capabilities`` maps names to capabilities."""
    person = acting_context().person
    if person == OWNER or confirmation is None:
        yield Decision(True, OWNER_BASIS, "the installation's owner", person, Scope("capability", "confirmation"), "use")
        return
    raised = str(getattr(confirmation, "raised_under", "") or "")
    capability = capabilities.get(raised) if raised else None
    if capability is None:
        yield Decision(False, DENIED, "Nothing was done: that action is not one you may confirm.", person,
                       Scope("capability", raised or "unknown"), "use")
        return
    with capability_authority(capability, continuing_approval=bool(getattr(confirmation, "raised_approval", ""))) as d:
        if not d.allowed:
            from dataclasses import replace as _replace

            d = _replace(d, reason=f"Nothing was done: {d.reason}")
        yield d


def confirmation_refusal(confirmation: Any, capabilities: Any) -> "str | None":
    """Whether a "yes" may still execute ``confirmation`` for the acting
    person - see ``confirmation_authority``."""
    with confirmation_authority(confirmation, capabilities) as decision:
        return None if decision.allowed else decision.reason


def capability_refusal(capability: Any) -> "str | None":
    with capability_authority(capability) as decision:
        return None if decision.allowed else decision.reason


def _administrative(tool: Any, arguments: Any) -> bool:
    """Whether this call changes something only the installation's owner may
    (``Tool.administrative_changes``). A call that cannot say what it does is
    treated as a change."""
    if not getattr(tool, "administrative_changes", False):
        return False
    try:
        return bool(tool.changes_state(dict(arguments or {})))
    except Exception:  # noqa: BLE001 - fail closed
        return True


def tool_refusal(tool_name: str, tool: Any = None, arguments: Any = None) -> "str | None":
    if acting_context().person == OWNER:
        return None
    # Final integrated review: what only the owner may administer stays the
    # owner's whichever route reaches it - a grant on the tool, or a capability
    # granted for something else, is not a way round "never granted".
    if _administrative(tool, arguments):
        return decide(Scope("admin", tool_name), "manage").reason
    if _GRANTED_CAPABILITY.get():
        return None
    # Phase 13 M2 review (R6): a tool whose every operation goes through a
    # resource that checks the acting person's own grant (a guarded connection)
    # needs no grant of its own - the resource decides, operation by operation.
    if getattr(tool, "resource_checked", False):
        return None
    decision = decide(Scope("tool", tool_name), "use")
    return None if decision.allowed else decision.reason


class AccessRefused(PermissionError):
    """A resource refused the acting person - the message says why, in words
    the person can be shown."""

    def __init__(self, decision: Decision) -> None:
        super().__init__(decision.reason)
        self.decision = decision


def require(scope: Scope, operation: str = "use", *, resource_owner: "str | None" = None) -> Decision:
    """``decide``, raising ``AccessRefused`` instead of returning a refusal."""
    decision = decide(scope, operation, resource_owner=resource_owner)
    if not decision.allowed:
        raise AccessRefused(decision)
    return decision
