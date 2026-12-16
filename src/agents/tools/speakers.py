"""The governed boundary to speaker separation (GM-14): who spoke when in a
recording an agent holds, through the configured separation axis
(``runtime.speaker_separation``), and the names a person gives those voices.

Separating only reads the recording; naming a voice is data kept beside it
(``SpeakerNames``), never a change to the recording or its transcript, and
never a guess about who anyone is.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.agents.tools.tool import Tool, ToolSpec, operation_changes_state
from src.services.speaker_names import SpeakerNames

SPEAKERS_TOOL = "speakers"
_AUDIO_FORMATS = ("wav", "webm", "ogg", "mp3", "m4a", "mp4", "mov", "mkv", "avi")


# Audit D3 (2026-12-14): the operations that only read. Asking what exists is
# never recorded as a consequential action; every other operation may change state.
_READS = frozenset({"separate", "names"})


class SpeakerTool(Tool):
    def __init__(self, separator: Any, artifacts: Any, root: "Path | str", *, owner_agent: str) -> None:
        self._separator = separator
        self._artifacts = artifacts
        self._names = SpeakerNames(root)
        self._owner_agent = owner_agent

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=SPEAKERS_TOOL,
            description=("Who spoke when in a recording this agent holds (the configured speaker separation), and "
                         "the names a person gives those voices."),
            schema={"operation": str},
            optional={"content": str},
        )

    def changes_state(self, arguments) -> bool:
        return operation_changes_state(arguments, _READS)

    def run(self, **arguments: str) -> str:
        operation = str(arguments.get("operation") or "").strip().lower()
        raw = str(arguments.get("content") or "").strip()
        content = json.loads(raw) if raw else {}
        if operation == "separate":
            return json.dumps(self._separate(content))
        if operation == "name":
            artifact = self._owned(content.get("artifact_id"))
            self._names.name(artifact.artifact_id, str(content.get("label") or ""), str(content.get("name") or ""),
                             declared_by=self._owner_agent)
            return json.dumps({"artifact_id": artifact.artifact_id, "title": artifact.latest.title,
                               "names": self._names.names(artifact.artifact_id)})
        if operation == "names":
            artifact = self._owned(content.get("artifact_id"))
            return json.dumps({"artifact_id": artifact.artifact_id, "names": self._names.names(artifact.artifact_id)})
        if operation == "apply":
            artifact = self._owned(content.get("artifact_id"))               # whose voices they are is the recording's to tell
            return json.dumps({"text": self._names.apply(artifact.artifact_id, str(content.get("text") or ""))})
        raise ValueError(f"unknown speakers operation {operation!r}; expected separate, name, names or apply")

    def _owned(self, artifact_id: Any):
        artifact = self._artifacts.get(str(artifact_id or "").strip().lower())
        if artifact is None or artifact.owner_agent != self._owner_agent:
            raise ValueError(f"no recording of mine found with id {artifact_id!r}")
        return artifact

    def _separate(self, content: dict) -> dict:
        from src.providers.media.video import extract_audio_wav

        if self._separator is None or not getattr(self._separator, "separates", False):
            raise ValueError("no speaker separation is configured "
                             "(in the Control Center: provider speaker_separation_provider use voiceprint)")
        artifact = self._owned(content.get("artifact_id"))
        renditions = dict(artifact.latest.renditions)
        fmt = next((f for f in _AUDIO_FORMATS if f in renditions and Path(str(renditions[f])).is_file()), None)
        if fmt is None:
            raise ValueError(f"'{artifact.latest.title}' has no audio or video to listen to")
        data = Path(str(renditions[fmt])).read_bytes()
        audio = data if fmt == "wav" and data[:4] == b"RIFF" else extract_audio_wav(data)
        speakers = content.get("speakers")
        turns = self._separator.separate(audio, speakers=int(speakers) if speakers else None)
        text = self._names.apply(artifact.artifact_id, turns.describe())
        return {"artifact_id": artifact.artifact_id, "title": artifact.latest.title, "backend": self._separator.name,
                "text": text, "names": self._names.names(artifact.artifact_id), **turns.to_dict()}
