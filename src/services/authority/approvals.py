"""The owner's approval, asked for one use at a time.

A grant can say that each use still needs the installation owner's yes. When
the person tries, nothing runs: a request is recorded here and they are told
it is waiting. The owner sees it (``people approvals``) and approves or denies
it. An approval is good for one use, within a short window - after that the
next attempt asks again. Approving is never standing authority.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from src.services.audit.action_log import record_owner_state_write, unchanged_on_disk
from src.services.authority.scope import Scope

SCHEMA_VERSION = 1
APPROVAL_WINDOW = timedelta(minutes=15)
# Decided requests kept as history; pending ones are never dropped.
DECIDED_KEPT = 2000

PENDING, APPROVED, DENIED, USED = "pending", "approved", "denied", "used"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ApprovalRequest:
    request_id: str
    person: str
    scope: str
    operation: str
    grant_id: str
    requested_at: str
    status: str = PENDING
    decided_at: "str | None" = None
    valid_until: "str | None" = None

    def describe(self) -> str:
        line = f"{self.request_id}  {self.person} asks to {self.operation} {self.scope} (grant {self.grant_id}) - {self.status}"
        return line + (f" until {self.valid_until[:16]}" if self.status == APPROVED and self.valid_until else "")

    def to_dict(self) -> dict:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: dict) -> "ApprovalRequest":
        return cls(**{k: data.get(k) for k in cls.__dataclass_fields__ if k in data})


class ApprovalBook:
    def __init__(self, path: "str | Path", *, clock: "Callable[[], datetime]" = _now) -> None:
        self._path = Path(path)
        self._clock = clock
        self._lock = threading.Lock()

    @property
    def path(self) -> Path:
        return self._path

    def _load(self) -> "list[ApprovalRequest]":
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
            raise ValueError(f"{self._path} is not an approvals record this version can read")
        return [ApprovalRequest.from_dict(r) for r in data.get("requests", ())]

    def _save(self, requests: "list[ApprovalRequest]") -> None:
        decided = [r.request_id for r in requests if r.status not in (PENDING, APPROVED)]
        dropped = set(decided[:-DECIDED_KEPT]) if len(decided) > DECIDED_KEPT else set()
        kept = [r for r in requests if r.request_id not in dropped]
        text = json.dumps({"schema_version": SCHEMA_VERSION, "requests": [r.to_dict() for r in kept]}, indent=2)
        if unchanged_on_disk(self._path, text):
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, self._path)
        record_owner_state_write("approvals")

    def all(self) -> "tuple[ApprovalRequest, ...]":
        with self._lock:
            return tuple(self._load())

    def pending(self) -> "tuple[ApprovalRequest, ...]":
        return tuple(r for r in self.all() if r.status == PENDING)

    def request(self, person: str, scope: Scope, operation: str, grant_id: str) -> ApprovalRequest:
        """The waiting request for this use - an existing one, or a new one."""
        with self._lock:
            requests = self._load()
            for existing in requests:
                if (existing.status == PENDING and existing.person == person and existing.scope == str(scope)
                        and existing.operation == operation):
                    return existing
            taken = {r.request_id for r in requests}
            request_id = "a-" + secrets.token_hex(5)
            while request_id in taken:
                request_id = "a-" + secrets.token_hex(5)
            made = ApprovalRequest(request_id, person, str(scope), operation, grant_id, self._clock().isoformat())
            requests.append(made)
            self._save(requests)
            return made

    def _decide(self, request_id: str, status: str) -> "ApprovalRequest | None":
        with self._lock:
            requests = self._load()
            for index, request in enumerate(requests):
                if request.request_id == str(request_id).strip() and request.status == PENDING:
                    now = self._clock()
                    decided = replace(request, status=status, decided_at=now.isoformat(),
                                      valid_until=(now + APPROVAL_WINDOW).isoformat() if status == APPROVED else None)
                    requests[index] = decided
                    self._save(requests)
                    return decided
        return None

    def approve(self, request_id: str) -> "ApprovalRequest | None":
        return self._decide(request_id, APPROVED)

    def deny(self, request_id: str) -> "ApprovalRequest | None":
        return self._decide(request_id, DENIED)

    def ready(self, person: str, scope: Scope, operation: str) -> "ApprovalRequest | None":
        """An approval ``consume`` would spend for this use now - looked at,
        never spent. For a question asked before the use itself ("may they?",
        before "Proceed?")."""
        now = self._clock()
        return next((r for r in self.all() if self._usable(r, person, scope, operation, now)), None)

    @staticmethod
    def _usable(request: ApprovalRequest, person: str, scope: Scope, operation: str, now: datetime) -> bool:
        return bool(request.status == APPROVED and request.person == person and request.scope == str(scope)
                    and request.operation == operation and request.valid_until
                    and datetime.fromisoformat(request.valid_until) > now)

    def consume(self, person: str, scope: Scope, operation: str) -> "ApprovalRequest | None":
        """Use one approved, unexpired approval for exactly this use - then it
        is spent."""
        with self._lock:
            requests = self._load()
            now = self._clock()
            for index, request in enumerate(requests):
                if self._usable(request, person, scope, operation, now):
                    used = replace(request, status=USED)
                    requests[index] = used
                    self._save(requests)
                    return used
        return None
