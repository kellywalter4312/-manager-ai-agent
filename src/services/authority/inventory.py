"""What exists, and whose - the owner's governance view, metadata only.

Phase 13, second milestone, review finding G1. A member's own things are the
member's: nobody else reads them, the owner included, without the member's
consent or an explicit, disclosed governance act (Milestone 3). But a
resource must never fall out of the owner's governance either - a person who
is revoked or leaves cannot leave files nobody can even see exist.

So the owner can always see **that** a resource exists and the facts about
it - whose it is, what kind, its id, when it was made, how many versions, its
size on disk, and its lifecycle status - and never **what it says**. Nothing
here opens a file (sizes are read from the filesystem, not the bytes), lists
a title or quotes a record; counts of memory records and saved sessions are
counts only.

Lifecycle, today: a resource is ``active`` while its person is, and ``held``
once its person is revoked or gone - kept untouched, owned by them still,
waiting for a governed decision. What that decision can be - return it,
transfer it, archive it, delete it - and how the person is told, is
Milestone 3's (``FUTURE_LIFECYCLE``); none of it is implemented here, and no
content access of any kind is.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.services.people.person import OWNER

ACTIVE = "active"
HELD = "held"
# Declared, not built: the governed lifecycle decisions Milestone 3 designs.
FUTURE_LIFECYCLE = ("returned", "transferred", "archived", "deleted")


@dataclass(frozen=True)
class InventoryEntry:
    kind: str
    resource_id: str
    owner: str
    type: str
    created_at: str
    versions: int
    size_bytes: "int | None"
    status: str

    def describe(self) -> str:
        size = f"{self.size_bytes:,} bytes" if self.size_bytes is not None else "size unknown"
        return (f"{self.kind} {self.resource_id}  {self.type:<16} owner {self.owner:<10} created "
                f"{self.created_at[:16] or '?'}  {self.versions} version(s)  {size}  {self.status}")


def lifecycle_status(person: str, people: Any) -> str:
    if person == OWNER:
        return ACTIVE
    found = people.get(person) if people is not None else None
    if found is None:
        return f"{HELD} - no person '{person}' is known"
    if found.active:
        return ACTIVE
    return f"{HELD} - {person} was revoked {str(found.revoked_at or '')[:10]}"


def _size(paths: "list[str]") -> "int | None":
    total, seen = 0, False
    for path in dict.fromkeys(p for p in paths if p):
        try:
            total += os.path.getsize(path)
            seen = True
        except OSError:
            continue
    return total if seen else None


def artifact_entries(artifacts: Any, people: Any) -> "list[InventoryEntry]":
    """Every artifact, everyone's - from the store itself, not the acting
    person's view of it - as metadata."""
    store = artifacts.unscoped() if hasattr(artifacts, "unscoped") else artifacts
    entries = []
    for artifact in store.all() if store is not None else ():
        owner = artifact.person or OWNER
        files = [str(p) for v in artifact.versions for p in (*dict(v.renditions).values(), v.content_path)]
        entries.append(InventoryEntry(
            kind="artifact", resource_id=artifact.artifact_id, owner=owner, type=artifact.type,
            created_at=artifact.versions[0].created_at.isoformat(), versions=len(artifact.versions),
            size_bytes=_size(files), status=lifecycle_status(owner, people)))
    return sorted(entries, key=lambda e: (e.owner != OWNER, e.owner, e.created_at))


def _count_by_person(paths: "list[Path]", records_key: "str | None") -> "dict[str, int]":
    counts: "dict[str, int]" = {}
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items = data.get(records_key, ()) if records_key and isinstance(data, dict) else [data]
        for item in items if isinstance(items, list) else ():
            if isinstance(item, dict):
                person = str(item.get("person") or "") or OWNER
                counts[person] = counts.get(person, 0) + 1
    return counts


def memory_counts(memory_dir: "str | Path | None") -> "dict[str, int]":
    """How many memory records each person has, across every agent's store -
    a count, never a record."""
    root = Path(memory_dir) if memory_dir else None
    return _count_by_person(sorted(root.glob("*.json")) if root and root.is_dir() else [], "records")


def session_counts(sessions_dir: "str | Path | None") -> "dict[str, int]":
    root = Path(sessions_dir) if sessions_dir else None
    return _count_by_person(sorted(root.glob("*.json")) if root and root.is_dir() else [], None)
