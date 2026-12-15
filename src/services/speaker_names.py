"""The names people give the voices a speaker-separation backend found in a
recording (GM-14) - data kept beside the recording, never a change to it,
and never a guess: a voice is "Speaker 2" until a person says who it is.
Stored under the ecosystem root (``speaker_names.json``), so a name given
once is used by every later transcript, subtitle and answer about that
recording, across restarts.
"""

from __future__ import annotations

import re
from pathlib import Path

from src.services.declared_store import DeclaredDocument

_LABEL = re.compile(r"\bSpeaker (\d+)\b")


class SpeakerNames:
    """The names people gave the voices in each recording
    (``<ecosystem>/speaker_names.json``)."""

    def __init__(self, root: "Path | str") -> None:
        self._document = DeclaredDocument(Path(root) / "speaker_names.json", key="names", audit=True)

    def names(self, artifact_id: str) -> "dict[str, str]":
        return {i["label"]: i["name"] for i in self._document.load() if i.get("artifact_id") == artifact_id}

    def name(self, artifact_id: str, label: str, name: str, *, declared_by: str = "") -> None:
        label, name = " ".join(str(label).split()), " ".join(str(name).split())
        if not _LABEL.fullmatch(label):
            raise ValueError(f"'{label}' is not a separated voice - they are 'Speaker 1', 'Speaker 2', ...")
        if not name:
            raise ValueError("name the voice")

        def change(items: list) -> None:
            items[:] = [i for i in items if not (i.get("artifact_id") == artifact_id and i.get("label") == label)]
            items.append({"artifact_id": artifact_id, "label": label, "name": name, "declared_by": declared_by})
        self._document.update(change)

    def apply(self, artifact_id: str, text: str) -> str:
        names = self.names(artifact_id)
        if not names:
            return text
        return _LABEL.sub(lambda m: names.get(m.group(0), m.group(0)), text)
