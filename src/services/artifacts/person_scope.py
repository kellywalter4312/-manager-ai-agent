"""The one artifact store, seen as the acting person may see it.

Phase 13, second milestone. Every artifact belongs to a person (``Artifact
.person``; none named is the installation owner's - every artifact made before
people were modelled). This view is what ``Runtime.artifacts`` is, so every
route to an artifact - a capability, a tool, the served page's ``/artifact/``
and ``/project/`` files, the snapshot, a project importing an asset, the
capture pipeline on the tick - meets the same rule:

    read    your own, or one the owner granted you (``artifact:<id> read``) -
            the owner included: a member's own artifact is the member's
    write   your own, or one granted for ``write`` - and revising another's
            never makes it yours
    create  always yours: a new artifact names the person whose request made it

Anything else does not exist as far as the request can tell: ``get`` returns
None and listings leave it out, exactly as for an id nobody ever made.

Like the memory view, this is not a second store - it holds nothing of its own
and reports itself as the store it scopes. ``unscoped()`` is for the system's
own duties over everyone's artifacts, never a request's.
"""

from __future__ import annotations

from typing import Any

from src.services.artifacts.store import Artifact, ArtifactError, ArtifactStore
from src.services.authority.gates import decide
from src.services.authority.ownership import owner_of
from src.services.authority.scope import Scope


def may(artifact: Artifact, operation: str = "read", *, record: bool = False) -> bool:
    return decide(Scope("artifact", artifact.artifact_id), operation, resource_owner=owner_of(artifact),
                  record=record).allowed


class PersonScopedArtifacts:
    def __init__(self, inner: ArtifactStore) -> None:
        self._inner = inner

    def unscoped(self) -> ArtifactStore:
        return self._inner

    @property  # type: ignore[misc]
    def __class__(self):  # noqa: D401 - reads as the store it scopes
        return type(self._inner)

    def _visible(self, artifact: "Artifact | None") -> "Artifact | None":
        return artifact if artifact is not None and may(artifact) else None

    def get(self, artifact_id: str) -> "Artifact | None":
        return self._visible(self._inner.get(artifact_id))

    def all(self) -> "tuple[Artifact, ...]":
        return tuple(a for a in self._inner.all() if may(a))

    def find_latest(self, *, owner_agent: "str | None" = None, type: "str | None" = None) -> "Artifact | None":
        candidates = [a for a in self.all()
                      if (owner_agent is None or a.owner_agent == owner_agent) and (type is None or a.type == type)]
        return max(candidates, key=lambda a: a.latest.created_at) if candidates else None

    def find_by_rendition_path(self, path: str) -> "Artifact | None":
        return self._visible(self._inner.find_by_rendition_path(path))

    def revise(self, artifact_id: str, **changes: Any) -> Artifact:
        existing = self._inner.get(artifact_id)
        if existing is None or not may(existing):
            raise ArtifactError(f"no artifact found with id {artifact_id!r}")
        if not may(existing, "write", record=True):
            raise ArtifactError(f"'{existing.latest.title}' is not yours to change - "
                                "its owner can grant you that")
        return self._inner.revise(artifact_id, **changes)

    def __getattr__(self, name: str) -> Any:
        # create, artifact_dir, bind_creation_context - creation is always the
        # acting person's own (the store stamps it), so it needs no check.
        return getattr(self._inner, name)

    def __repr__(self) -> str:
        return f"<PersonScopedArtifacts over {self._inner!r}>"
