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
from src.services.authority.resolver import APPROVED
from src.services.authority.scope import Scope
from src.services.people.acting import acting_context


def may(artifact: Artifact, operation: str = "read", *, record: bool = False, use: bool = True) -> bool:
    """Whether the acting person may ``operation`` this artifact. ``use=False``
    only looks - for a listing, or a check made before the use itself: it
    neither spends the owner's one-use approval nor asks for one. A use that
    was approved stays approved for the rest of the same request, which may
    look an artifact up several times while doing one thing with it."""
    opened = acting_context().opened
    key = (artifact.artifact_id, operation)
    decision = decide(Scope("artifact", artifact.artifact_id), operation, resource_owner=owner_of(artifact),
                      record=record, continuing=key in opened, spend=use, ask=use)
    if use and decision.allowed and decision.basis == APPROVED:
        opened.add(key)
    return decision.allowed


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
        return tuple(a for a in self._inner.all() if may(a, use=False))

    def find_latest(self, *, owner_agent: "str | None" = None, type: "str | None" = None) -> "Artifact | None":
        candidates = [a for a in self.all()
                      if (owner_agent is None or a.owner_agent == owner_agent) and (type is None or a.type == type)]
        return max(candidates, key=lambda a: a.latest.created_at) if candidates else None

    def find_by_rendition_path(self, path: str) -> "Artifact | None":
        return self._visible(self._inner.find_by_rendition_path(path))

    def _require_write(self, artifact_id: str) -> "Artifact | None":
        existing = self._inner.get(artifact_id)
        if existing is None:
            return None
        if not may(existing):
            raise ArtifactError(f"no artifact found with id {artifact_id!r}")
        if not may(existing, "write", record=True):
            raise ArtifactError(f"'{existing.latest.title}' is not yours to change - "
                                "its owner can grant you that")
        return existing

    def artifact_dir(self, artifact_id: str) -> Any:
        """Where a version's files are written. Final integrated review: every
        writer asks for this before it writes and calls ``revise`` after, so
        the question "may they change it?" is asked here too - a refused change
        used to leave its files in the other person's artifact folder. A new
        artifact's id names nothing yet and needs no check."""
        self._require_write(artifact_id)
        return self._inner.artifact_dir(artifact_id)

    def revise(self, artifact_id: str, **changes: Any) -> Artifact:
        if self._require_write(artifact_id) is None:
            raise ArtifactError(f"no artifact found with id {artifact_id!r}")
        return self._inner.revise(artifact_id, **changes)

    def __getattr__(self, name: str) -> Any:
        # create, bind_creation_context - creation is always the
        # acting person's own (the store stamps it), so it needs no check.
        return getattr(self._inner, name)

    def __repr__(self) -> str:
        return f"<PersonScopedArtifacts over {self._inner!r}>"
