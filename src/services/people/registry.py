"""Who this installation serves - the durable list of people.

The owner is always here and is never stored: the owner is the installation's
existing owner, whose profile is USER.md and whose data is everything written
before people were modelled. The file holds only the people added since, so an
installation that never adds anyone has no file at all and behaves exactly as
it always has.

Each person's own files live under ``<people dir>/<person id>/`` - for now
their profile, ``USER.md`` in the same form the owner's is written in. One
person's profile is never another's: the owner's stays where it always was.

No ceiling on how many people: the file is parsed once per change (cached
against its modification stamp) and indexed by id, so the door's check on every
request is a lookup, not a scan.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from src.services.audit.action_log import record_owner_state_write, unchanged_on_disk
from src.services.people.person import MEMBER, OWNER, ROLES, Person, PersonError, valid_person_id

SCHEMA_VERSION = 1
PROFILE_FILE = "USER.md"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PeopleRegistry:
    def __init__(self, path: "str | Path", *, owner_profile_path: "str | Path" = PROFILE_FILE,
                 owner_name: str = "the owner") -> None:
        self._path = Path(path)
        self._owner_profile = Path(owner_profile_path)
        self._owner = Person(OWNER, owner_name, OWNER)
        self._lock = threading.Lock()
        self._cache: "tuple[object, tuple[Person, ...], dict[str, Person]] | None" = None

    @property
    def path(self) -> Path:
        return self._path

    # -- reading --------------------------------------------------------------

    def _stamp(self) -> object:
        try:
            stat = self._path.stat()
        except FileNotFoundError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _read(self) -> "tuple[tuple[Person, ...], dict[str, Person]]":
        stamp = self._stamp()
        cached = self._cache
        if cached is not None and cached[0] == stamp:
            return cached[1], cached[2]
        people: "tuple[Person, ...]" = ()
        if stamp is not None:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
                raise PersonError(f"{self._path} is not a people record this version can read")
            people = tuple(Person.from_dict(p) for p in data.get("people", ()))
        index = {p.person_id: p for p in people}
        self._cache = (stamp, people, index)
        return people, index

    def _load(self) -> "list[Person]":
        return list(self._read()[0])

    def all(self) -> "tuple[Person, ...]":
        """The owner first, then everyone added, revoked ones included."""
        with self._lock:
            return (self._owner, *self._read()[0])

    def get(self, person_id: str) -> "Person | None":
        if person_id == OWNER:
            return self._owner
        with self._lock:
            return self._read()[1].get(person_id)

    def active(self, person_id: str) -> "Person | None":
        """The person, when they exist and are not revoked - else None."""
        person = self.get(person_id)
        return person if person is not None and person.active else None

    def profile_path(self, person_id: str) -> Path:
        """Where this person's profile lives: USER.md for the owner, their own
        USER.md under the people directory for anyone else."""
        if person_id == OWNER:
            return self._owner_profile
        if not valid_person_id(person_id):
            raise PersonError(f"'{person_id}' is not a person id")
        return self._path.parent / person_id / PROFILE_FILE

    # -- writing (each an owner-state write, audited) -------------------------

    def _save(self, people: "list[Person]") -> None:
        text = json.dumps({"schema_version": SCHEMA_VERSION, "people": [p.to_dict() for p in people]}, indent=2)
        if unchanged_on_disk(self._path, text):
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, self._path)
        self._cache = None
        record_owner_state_write("people")

    def add(self, person_id: str, name: str, role: str = MEMBER) -> Person:
        person_id = str(person_id or "").strip().lower()
        name = " ".join(str(name or "").split())
        if not valid_person_id(person_id):
            raise PersonError("a person id is 1-32 lower-case letters, digits, '-' or '_', starting with a letter")
        if person_id == OWNER:
            raise PersonError("'owner' is the installation's owner, who is always here")
        if role not in ROLES or role == OWNER:
            raise PersonError(f"a person added here is a {MEMBER}; the owner is the installation's own")
        with self._lock:
            people = self._load()
            if any(p.person_id == person_id for p in people):
                raise PersonError(f"'{person_id}' is already a person here (revoked ones keep their id)")
            person = Person(person_id, name or person_id, role, added_at=_now())
            people.append(person)
            self._save(people)
        return person

    def revoke(self, person_id: str) -> bool:
        """Stop a person signing in or acting. Their memories and files stay -
        revoking is not deleting."""
        if person_id == OWNER:
            raise PersonError("the owner cannot be revoked")
        with self._lock:
            people = self._load()
            hit = False
            for index, person in enumerate(people):
                if person.person_id == person_id and person.active:
                    people[index] = Person(person.person_id, person.name, person.role, person.added_at, _now())
                    hit = True
            if hit:
                self._save(people)
        return hit
