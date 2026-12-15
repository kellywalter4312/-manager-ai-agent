"""What the installation's owner has granted someone - durable, scoped, revocable.

A grant says, in one record: who receives authority (``grantee``), who gave it
(``granted_by`` - the owner), what it covers (a ``Scope``), which operations,
until when, whether each use still needs the owner's approval, and how strongly
the person must be authenticated to use it. Revoking one is a timestamp, never
a deletion, so the record of what was granted and when it ended remains.

**Grantees are principal references** - ``person:<id>`` today. Teams, groups
and organisations are further kinds of principal; when one exists, a grant to
it is the same record and the resolver asks which principals a person belongs
to (``principals_of``) - no change to grants, scopes or the stores that check
them.

**No ceiling.** Nothing here limits how many people hold grants or how many
grants exist. The file is read once and cached against its modification stamp,
and grants are indexed by grantee, so a decision reads one person's grants -
not everyone's - however many there are.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from src.services.audit.action_log import record_owner_state_write, unchanged_on_disk
from src.services.authentication.methods import Assurance
from src.services.authority.scope import ANY, Scope, scope_kind, valid_operations
from src.services.people.person import OWNER, valid_person_id

SCHEMA_VERSION = 1
PERSON_PRINCIPAL = "person"


class GrantError(ValueError):
    """A grant that cannot be made as asked."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def principal_ref(person_id: str) -> str:
    return f"{PERSON_PRINCIPAL}:{person_id}"


def principals_of(person_id: str) -> "tuple[str, ...]":
    """Every principal a person acts as - themselves today; the teams and
    groups they belong to once those exist."""
    return (principal_ref(person_id),)


def _parse_time(text: "str | None") -> "datetime | None":
    if not text:
        return None
    moment = datetime.fromisoformat(str(text))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Grant:
    grant_id: str
    grantee: str
    scope: Scope
    operations: "tuple[str, ...]"
    granted_by: str
    granted_at: str
    expires_at: "str | None" = None
    revoked_at: "str | None" = None
    requires_approval: bool = False
    min_assurance: Assurance = Assurance.SINGLE_FACTOR
    note: str = ""

    @property
    def person(self) -> str:
        kind, _sep, name = self.grantee.partition(":")
        return name if kind == PERSON_PRINCIPAL else ""

    def expired(self, now: "datetime | None" = None) -> bool:
        until = _parse_time(self.expires_at)
        return until is not None and (now or _now()) >= until

    def active(self, now: "datetime | None" = None) -> bool:
        return not self.revoked_at and not self.expired(now)

    def permits(self, operation: str) -> bool:
        return ANY in self.operations or str(operation or "").strip().lower() in self.operations

    def covers(self, scope: Scope, operation: str) -> bool:
        return self.scope.covers(scope) and self.permits(operation)

    def state(self, now: "datetime | None" = None) -> str:
        if self.revoked_at:
            return "revoked"
        if self.expired(now):
            return "expired"
        return "active"

    def describe(self, now: "datetime | None" = None) -> str:
        parts = [f"{self.grant_id}  {self.person or self.grantee}  {self.scope} {','.join(self.operations)}",
                 self.state(now)]
        if self.expires_at and not self.revoked_at:
            parts.append(f"until {self.expires_at[:16]}")
        if self.requires_approval:
            parts.append("each use approved by the owner")
        if self.min_assurance > Assurance.SINGLE_FACTOR:
            parts.append(f"needs {self.min_assurance.label} sign-in")
        if self.note:
            parts.append(f"({self.note})")
        return " - ".join(parts)

    def to_dict(self) -> dict:
        data = {"grant_id": self.grant_id, "grantee": self.grantee, "scope": str(self.scope),
                "operations": list(self.operations), "granted_by": self.granted_by, "granted_at": self.granted_at,
                "expires_at": self.expires_at, "revoked_at": self.revoked_at,
                "requires_approval": self.requires_approval, "min_assurance": self.min_assurance.label}
        if self.note:
            data["note"] = self.note
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "Grant":
        kind, _sep, name = str(data["scope"]).partition(":")
        return cls(grant_id=str(data["grant_id"]), grantee=str(data["grantee"]), scope=Scope(kind, name),
                   operations=tuple(data.get("operations") or (ANY,)), granted_by=str(data.get("granted_by") or OWNER),
                   granted_at=str(data.get("granted_at") or ""), expires_at=data.get("expires_at"),
                   revoked_at=data.get("revoked_at"), requires_approval=bool(data.get("requires_approval")),
                   min_assurance=Assurance.parse(data.get("min_assurance") or "single"),
                   note=str(data.get("note") or ""))


class GrantStore:
    def __init__(self, path: "str | Path", *, clock: "Callable[[], datetime]" = _now) -> None:
        self._path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()
        self._cache: "tuple[object, tuple[Grant, ...], dict[str, tuple[Grant, ...]]] | None" = None

    @property
    def path(self) -> Path:
        return self._path

    # -- reading (cached against the file's stamp; indexed by grantee) ----------

    def _stamp(self) -> object:
        try:
            stat = self._path.stat()
        except FileNotFoundError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _read(self) -> "tuple[tuple[Grant, ...], dict[str, tuple[Grant, ...]]]":
        stamp = self._stamp()
        cached = self._cache
        if cached is not None and cached[0] == stamp:
            return cached[1], cached[2]
        grants: "tuple[Grant, ...]" = ()
        if stamp is not None:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
                raise GrantError(f"{self._path} is not a grants record this version can read")
            grants = tuple(Grant.from_dict(g) for g in data.get("grants", ()))
        index: "dict[str, list[Grant]]" = {}
        for grant in grants:
            index.setdefault(grant.grantee, []).append(grant)
        frozen = {key: tuple(value) for key, value in index.items()}
        self._cache = (stamp, grants, frozen)
        return grants, frozen

    def all(self) -> "tuple[Grant, ...]":
        with self._lock:
            return self._read()[0]

    def get(self, grant_id: str) -> "Grant | None":
        return next((g for g in self.all() if g.grant_id == str(grant_id).strip()), None)

    def for_person(self, person_id: str) -> "tuple[Grant, ...]":
        """Every grant reaching this person, through every principal they act as."""
        with self._lock:
            _grants, index = self._read()
        found: "list[Grant]" = []
        for principal in principals_of(person_id):
            found.extend(index.get(principal, ()))
        return tuple(found)

    # -- writing (each an owner-state write, audited) ---------------------------

    def _save(self, grants: "list[Grant]") -> None:
        text = json.dumps({"schema_version": SCHEMA_VERSION, "grants": [g.to_dict() for g in grants]}, indent=2)
        if unchanged_on_disk(self._path, text):
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, self._path)
        self._cache = None
        record_owner_state_write("grants")

    def grant(self, person_id: str, scope: Scope, operations: "tuple[str, ...]" = (), *, granted_by: str = OWNER,
              expires_at: "datetime | None" = None, requires_approval: bool = False,
              min_assurance: "Assurance | str" = Assurance.SINGLE_FACTOR, note: str = "") -> Grant:
        if not valid_person_id(person_id) or person_id == OWNER:
            raise GrantError("a grant is made to a person other than the owner - the owner holds everything already")
        if granted_by != OWNER:
            raise GrantError("only the installation's owner grants authority")
        kind = scope_kind(scope.kind)
        if kind is None:
            raise GrantError(f"'{scope.kind}' is not a kind of scope here")
        if not kind.grantable:
            raise GrantError(f"{scope.kind} is the installation owner's alone and cannot be granted")
        try:
            wanted = valid_operations(scope, tuple(operations))
        except ValueError as exc:
            raise GrantError(str(exc)) from exc
        now = self._clock()
        if expires_at is not None and expires_at <= now:
            raise GrantError("that expiry is already in the past")
        with self._lock:
            grants = list(self._read()[0])
            taken = {g.grant_id for g in grants}
            grant_id = "g-" + secrets.token_hex(6)
            while grant_id in taken:
                grant_id = "g-" + secrets.token_hex(6)
            grant = Grant(grant_id=grant_id, grantee=principal_ref(person_id), scope=scope, operations=wanted,
                          granted_by=granted_by, granted_at=now.isoformat(),
                          expires_at=expires_at.isoformat() if expires_at is not None else None,
                          requires_approval=bool(requires_approval),
                          min_assurance=Assurance.parse(min_assurance), note=" ".join(str(note or "").split()))
            grants.append(grant)
            self._save(grants)
        return grant

    def revoke(self, grant_id: str) -> "Grant | None":
        """End a grant now. The record stays, with when it ended."""
        with self._lock:
            grants = list(self._read()[0])
            for index, grant in enumerate(grants):
                if grant.grant_id == str(grant_id).strip() and not grant.revoked_at:
                    ended = replace(grant, revoked_at=self._clock().isoformat())
                    grants[index] = ended
                    self._save(grants)
                    return ended
        return None
