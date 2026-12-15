"""A person Alfred serves - an identity, never an agent.

``OWNER`` is the installation's owner: the person this installation has
always served. Everything that existed before people were modelled - USER.md,
every memory, the served page's access code, the device tokens, the action
log - is the owner's, used in place; nothing is migrated and no owner is
invented. A person added later is a ``MEMBER`` until roles grow (Phase 13).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

OWNER = "owner"
MEMBER = "member"
# Roles, least privilege first after the owner. A member converses and owns
# their own memories and room; the owner alone administers the installation.
ROLES: "tuple[str, ...]" = (OWNER, MEMBER)

_PERSON_ID = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


class PersonError(ValueError):
    """A person cannot be added, changed or found as asked."""


def valid_person_id(text: object) -> bool:
    """A short, stable, lower-case id: it names a person's files and travels
    with their requests, so it is never a display name and never changes."""
    return bool(_PERSON_ID.match(str(text or "")))


@dataclass(frozen=True)
class Person:
    person_id: str
    name: str
    role: str
    added_at: str = ""
    revoked_at: "str | None" = None

    @property
    def active(self) -> bool:
        return self.revoked_at is None

    @property
    def is_owner(self) -> bool:
        return self.person_id == OWNER

    def to_dict(self) -> dict:
        return {"person_id": self.person_id, "name": self.name, "role": self.role,
                "added_at": self.added_at, "revoked_at": self.revoked_at}

    @classmethod
    def from_dict(cls, data: dict) -> "Person":
        return cls(person_id=str(data["person_id"]), name=str(data.get("name") or data["person_id"]),
                   role=str(data.get("role") or MEMBER), added_at=str(data.get("added_at") or ""),
                   revoked_at=data.get("revoked_at"))
