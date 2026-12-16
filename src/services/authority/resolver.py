"""The one place a person's authority is decided.

Every boundary that guards something - the Manager handing work to an agent, a
capability about to run, a tool about to be invoked, an artifact, the mailbox,
a connection - asks this same question, so there is no route around it: a
specialist, a tool or a second door all arrive here.

The question is always: may *this person* do *this operation* on *this scope*?
The answer is a ``Decision`` that says yes or no and, either way, on what
basis - the six concepts this project keeps apart stay apart in it:

    OWNER        the installation's owner: Alfred's primary authority, who
                 governs every resource - sees that it exists and whose it is
                 (src/services/authority/inventory.py), grants and revokes
                 access to their own, decides lifecycle - but does not read a
                 member's own memories or files: those are the member's, and
                 any exceptional access to them must be explicit, disclosed
                 and audited (Milestone 3)
    OWN          the resource is this person's own (ownership)
    PERSONAL     open to every signed-in person by its own nature - talking,
                 their own memories, arithmetic - never anyone else's things
    GRANT        delegated: the owner granted this person this scope
    APPROVED     delegated, and the owner approved this one use
    ASSURANCE    refused: the grant asks for stronger authentication than this
                 request presented (authentication is not authorization, and
                 a grant can require more of it)
    APPROVAL     refused for now: the grant needs the owner's yes each time,
                 and a request is waiting for it
    ADMIN        refused: administration is the owner's alone
    INACTIVE     refused: the person is unknown or revoked
    DENIED       refused: nothing gives this person this authority

Least privilege: whatever is not the owner's, not the person's own, not open
by nature and not granted is refused - including anything this module has
never heard of. A grant reaches only the installation owner's resources: a
resource another person owns is never covered by one, wildcard included
(Phase 13 M2 review, R3).
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

from src.services.authentication.methods import assurance_for
from src.services.authority.approvals import ApprovalBook
from src.services.authority.grants import Grant, GrantStore
from src.services.authority.scope import Scope
from src.services.people.person import OWNER

logger = logging.getLogger(__name__)

OWNER_BASIS = "owner"
OWN = "own"
PERSONAL = "personal"
GRANT = "grant"
APPROVED = "approved"
ASSURANCE = "assurance"
APPROVAL = "approval"
ADMIN = "admin"
INACTIVE = "inactive"
DENIED = "denied"

# The same decision for the same person is audited once in this window, so a
# conversation using one grant leaves a readable trail, not one row per turn.
AUDIT_REPEAT_SECONDS = 60.0


@dataclass(frozen=True)
class Decision:
    allowed: bool
    basis: str
    reason: str
    person: str
    scope: Scope
    operation: str
    grant_id: str = ""
    approval_id: str = ""

    def __bool__(self) -> bool:
        return self.allowed

    @property
    def delegated(self) -> bool:
        """Allowed on authority the owner delegated, rather than the person's own."""
        return self.allowed and self.basis in (GRANT, APPROVED)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _what(scope: Scope) -> str:
    if scope.kind == "agent":
        return f"working with {scope.name}"
    if scope.kind == "capability":
        return f"'{scope.name}'"
    if scope.kind == "tool":
        return f"the {scope.name} tool"
    if scope.kind == "account":
        return f"the installation's {scope.name}"
    if scope.kind == "connection":
        return f"the connection '{scope.name}'"
    return f"{scope.kind} {scope.name}"


class Authority:
    """Decides for everyone but the installation's owner, who holds it all."""

    def __init__(self, *, people: Any = None, grants: "GrantStore | None" = None,
                 approvals: "ApprovalBook | None" = None, clock: "Callable[[], datetime]" = _now,
                 audit: bool = True) -> None:
        self.people = people
        self.grants = grants
        self.approvals = approvals
        self._clock = clock
        self._audit = audit
        self._recent: "dict[tuple, float]" = {}
        self._recent_lock = threading.Lock()

    @classmethod
    def from_settings(cls, settings: Any) -> "Authority":
        from src.services.authority.approvals import ApprovalBook
        from src.services.people.registry import PeopleRegistry

        return cls(people=PeopleRegistry(settings.people_path, owner_profile_path=settings.profile_path),
                   grants=GrantStore(settings.grants_path), approvals=ApprovalBook(settings.approvals_path))

    # -- the decision ---------------------------------------------------------

    def decide(self, person: str, scope: Scope, operation: str = "use", *, methods: Iterable[str] = (),
               resource_owner: "str | None" = None, personal: bool = False, record: bool = True,
               continuing: bool = False, spend: bool = True, ask: bool = True) -> Decision:
        """``spend=False``: a question about a use, not the use - an approval
        waiting for it answers yes and stays unspent for the use itself.
        ``ask=False``: do not put a request to the owner either (a listing, a
        routing choice - nobody has tried to do anything)."""
        operation = str(operation or "use").strip().lower()

        def answer(allowed: bool, basis: str, reason: str, **extra: str) -> Decision:
            decision = Decision(allowed, basis, reason, person, scope, operation, **extra)
            if record:
                self._record(decision)
            return decision

        if person == OWNER:
            if resource_owner is not None and resource_owner != OWNER:
                return Decision(False, DENIED, "That belongs to someone else.", person, scope, operation)
            return Decision(True, OWNER_BASIS, "the installation's owner", person, scope, operation)
        if self.people is not None and self.people.active(person) is None:
            return answer(False, INACTIVE, "You no longer have access here.")
        if scope.kind == "admin":
            return answer(False, ADMIN, "That is for the installation's owner to do.")
        if resource_owner is not None and resource_owner == person:
            return Decision(True, OWN, "it is yours", person, scope, operation)
        if resource_owner is not None and resource_owner != OWNER:
            # Phase 13 M2 review (R3): a grant delegates the installation
            # owner's resources, never another person's own - not even "*".
            # Sharing one's own things is that person's to do (Milestone 3).
            return answer(False, DENIED, "That belongs to someone else - it is theirs to share.")
        if personal:
            return Decision(True, PERSONAL, "open to everyone signed in, on their own things", person, scope, operation)

        now = self._clock()
        mine = self.grants.for_person(person) if self.grants is not None else ()
        covering = [g for g in mine if g.covers(scope, operation)]
        live = [g for g in covering if g.active(now)]
        if not live:
            if covering:
                ended = "was revoked" if all(g.revoked_at for g in covering) else "has expired"
                return answer(False, DENIED, f"Your access to {_what(scope)} {ended}. "
                                             "The installation's owner can grant it again.")
            return answer(False, DENIED, f"You haven't been given access to {_what(scope)}. "
                                         "The installation's owner can grant it.")

        presented = assurance_for(methods)
        strong_enough = [g for g in live if presented >= g.min_assurance]
        if not strong_enough:
            needed = min(g.min_assurance for g in live)
            return answer(False, ASSURANCE, f"{_what(scope).capitalize()} needs a {needed.label} sign-in; "
                                            f"this one is {presented.label}.")
        standing = [g for g in strong_enough if not g.requires_approval]
        if standing:
            return answer(True, GRANT, "granted by the installation's owner", grant_id=standing[0].grant_id)
        grant: Grant = strong_enough[0]
        if continuing:
            # The second half of one use the owner already approved - the yes to
            # an action raised under that approval. The grant must still hold
            # (checked above); no further approval is taken or asked for.
            return answer(True, APPROVED, "continuing a use the owner approved", grant_id=grant.grant_id)
        if self.approvals is None:
            return answer(False, APPROVAL, f"{_what(scope).capitalize()} needs the owner's approval each time, "
                                           "and approvals cannot be asked for here.", grant_id=grant.grant_id)
        used = (self.approvals.consume if spend else self.approvals.ready)(person, scope, operation)
        if used is not None:
            return answer(True, APPROVED, "approved by the installation's owner for this use",
                          grant_id=grant.grant_id, approval_id=used.request_id)
        if not ask:
            return answer(False, APPROVAL, f"{_what(scope).capitalize()} needs the owner's approval each time.",
                          grant_id=grant.grant_id)
        waiting = self.approvals.request(person, scope, operation, grant.grant_id)
        return answer(False, APPROVAL, f"{_what(scope).capitalize()} needs the owner's approval each time. "
                                       f"I've asked them (request {waiting.request_id}) - try again once they say yes.",
                      grant_id=grant.grant_id, approval_id=waiting.request_id)

    # -- the trail -------------------------------------------------------------

    def _record(self, decision: Decision) -> None:
        """Refusals, requests for approval and uses of delegated authority go
        into the one audit trail, naming the person. Never blocks the
        decision it records."""
        if not self._audit:
            return
        key = (decision.person, decision.scope.key, decision.operation, decision.basis)
        moment = time.monotonic()
        with self._recent_lock:
            last = self._recent.get(key)
            if last is not None and moment - last < AUDIT_REPEAT_SECONDS:
                return
            self._recent[key] = moment
            if len(self._recent) > 4096:
                cutoff = moment - AUDIT_REPEAT_SECONDS
                self._recent = {k: v for k, v in self._recent.items() if v >= cutoff}
        try:
            from src.services.audit.action_log import ActionLogEntry, record_action, utc_now

            record_action(ActionLogEntry(
                timestamp=utc_now().isoformat(), actor="authority",
                capability=f"{decision.scope} {decision.operation} [{decision.basis}]",
                succeeded=decision.allowed, person=decision.person))
        except Exception:  # noqa: BLE001 - recording a decision must never change it
            logger.debug("could not audit an authority decision", exc_info=True)
