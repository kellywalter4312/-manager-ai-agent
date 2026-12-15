"""A file a request names by its path - reached, for anyone but the
installation's owner, only as an artifact they may read.

Phase 13, second milestone, review finding R1. A capability being granted says
what *work* a person may have done; it never says which *files* on this
machine they may open. So a path - typed by a person, written by a model,
passed along by a specialist or carried by a tool - is never trusted for its
own sake. For anyone but the owner it is resolved to the real file it names
(".." collapsed, links and junctions followed, short names and other
spellings of the same file made one) and opened only when that real file
belongs to an artifact the acting person may read: their own, or one the
owner granted them (the person-scoped artifact store decides which). Anything
else - another person's artifact, the owner's files, anything elsewhere on
disk - is refused with one answer, whether or not it exists, so a refusal
never tells anyone what is on the machine.

The installation's owner names files on their own machine as they always
have. Every place a request's path becomes a file read asks here:
``image_authenticity`` and ``image_analysis`` (``src/manager/capabilities.py``),
the media tool's clip/transcribe/translate source (``src/agents/tools/
media_production.py``) and the perception tool's named file
(``src/agents/tools/perception.py``).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Iterator

from src.services.people.acting import is_owner_acting

REFUSAL = ("I can only open a file that is yours or that you've been given - share it in this conversation, "
           "or name its artifact, and I'll use that.")


class NamedFileRefused(PermissionError):
    """The acting person may not open the file a request named."""

    def __init__(self, message: str = REFUSAL) -> None:
        super().__init__(message)


def real_location(path: Any) -> str:
    """One spelling for one file: absolute, links followed, case folded where
    the filesystem folds it - '' when it cannot be resolved at all."""
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(os.fspath(path))))
    except (OSError, TypeError, ValueError):
        return ""


def _files_of(artifact: Any) -> Iterator[str]:
    for version in artifact.versions:
        yield from (str(p) for p in dict(version.renditions).values() if p)
        if version.content_path:
            yield str(version.content_path)


def authorise_named_file(path: Any, artifacts: Any) -> Path:
    """``path`` as a file the acting person may open, or ``NamedFileRefused``.

    ``artifacts`` is the person-scoped artifact store (``Runtime.artifacts``):
    only what it shows the acting person counts. Without one, nobody but the
    owner may open a named file."""
    candidate = Path(os.fspath(path))
    if is_owner_acting():
        return candidate
    target = real_location(candidate)
    if not target or artifacts is None or not os.path.isfile(target):
        raise NamedFileRefused()
    directory = getattr(artifacts, "artifact_dir", None)
    for artifact in artifacts.all():
        for file in _files_of(artifact):
            if real_location(file) == target:
                return Path(file)
        if callable(directory):
            root = real_location(directory(artifact.artifact_id))
            if root and target.startswith(root.rstrip(os.sep) + os.sep):
                return Path(os.path.realpath(candidate))
    raise NamedFileRefused()
