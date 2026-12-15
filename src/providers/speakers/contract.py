"""The speaker-separation provider axis (GM-14): who spoke when in a source
with several voices - the hearing leg of transcription and translation.

**A provider axis beside hearing, not inside it.** Transcription turns sound
into words; separation turns the same sound into turns ("Speaker 1 from 0:00
to 0:12, Speaker 2 from 0:12 to 0:30"). Kept apart so either can be replaced
without the other: a local voice-feature backend today, a trained diariser or
a vendor's API tomorrow - each one more provider of this contract, selected by
name like every other axis.

**Never a name it was not told.** A backend separates voices by how they
sound; it cannot know who anyone is. Labels are "Speaker 1", "Speaker 2" in
order of first appearance; a person may name them afterwards, and that naming
is data kept beside the recording, never a guess.

**Honest absence.** ``NullSpeakerSeparation`` refuses; a recording in which
only one voice is found says so rather than inventing a second.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
from typing import Any, Sequence

from src.providers.media.transcription import TranscriptionProvider


class SpeakerSeparationError(RuntimeError):
    """Separation could not be done - the reason is the message."""


@dataclass(frozen=True)
class SpeakerTurn:
    start_seconds: float
    end_seconds: float
    speaker: str


@dataclass(frozen=True)
class SpeakerTurns:
    turns: "tuple[SpeakerTurn, ...]"
    method: str
    notes: "tuple[str, ...]" = ()

    @property
    def speakers(self) -> "tuple[str, ...]":
        return tuple(dict.fromkeys(t.speaker for t in self.turns))

    def speaker_at(self, start: float, end: float) -> str:
        """The speaker heard most between ``start`` and ``end`` ("" for none)."""
        overlap: "dict[str, float]" = {}
        for turn in self.turns:
            shared = min(end, turn.end_seconds) - max(start, turn.start_seconds)
            if shared > 0:
                overlap[turn.speaker] = overlap.get(turn.speaker, 0.0) + shared
        return max(overlap, key=overlap.get) if overlap else ""

    def describe(self) -> str:
        def clock(seconds: float) -> str:
            minutes, secs = divmod(int(round(seconds)), 60)
            return f"{minutes}:{secs:02d}"

        speakers = self.speakers
        if not speakers:
            return "No speech was found."
        lines = [f"{len(speakers)} voice(s) found ({self.method})."]
        for speaker in speakers:
            spans = [t for t in self.turns if t.speaker == speaker]
            total = sum(t.end_seconds - t.start_seconds for t in spans)
            shown = ", ".join(f"{clock(t.start_seconds)}-{clock(t.end_seconds)}" for t in spans[:8])
            more = f" and {len(spans) - 8} more" if len(spans) > 8 else ""
            lines.append(f"  {speaker}: {total:.0f}s in {len(spans)} turn(s) - {shown}{more}")
        lines += [f"Note: {n}" for n in self.notes]
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {"method": self.method, "speakers": list(self.speakers), "notes": list(self.notes),
                "turns": [{"start": t.start_seconds, "end": t.end_seconds, "speaker": t.speaker} for t in self.turns]}


class SpeakerSeparationProvider(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        """The configured name this backend was selected under."""

    @property
    def describes(self) -> str:
        return "separates the voices in a recording"

    @property
    def separates(self) -> bool:
        """Whether this backend can separate anything at all."""
        return True

    @abstractmethod
    def separate(self, audio: bytes, *, speakers: "int | None" = None) -> SpeakerTurns:
        """Turns for ``audio`` (WAV bytes). ``speakers`` fixes how many voices
        there are, when the person said; otherwise the backend decides and
        says how. Raises ``SpeakerSeparationError`` with a plain reason."""


class NullSpeakerSeparation(SpeakerSeparationProvider):
    @property
    def name(self) -> str:
        return "null"

    @property
    def describes(self) -> str:
        return "no speaker separation is configured"

    @property
    def separates(self) -> bool:
        return False

    def separate(self, audio: bytes, *, speakers: "int | None" = None) -> SpeakerTurns:
        raise SpeakerSeparationError(
            "no speaker separation is configured - choose one with 'provider speaker_separation_provider use voiceprint'")


def label_segments(segments: Sequence[Any], turns: SpeakerTurns) -> tuple:
    """Each transcript segment with the speaker heard most during it - only
    when more than one voice was found (one voice labels nothing)."""
    if len(turns.speakers) < 2:
        return tuple(segments)
    return tuple(replace(s, speaker=turns.speaker_at(s.start_seconds, s.end_seconds)) for s in segments)


class SpeakerLabellingTranscriber(TranscriptionProvider):
    """The configured hearing engine with speakers added: every transcript it
    returns carries who spoke each segment, when a separation backend is
    configured and found more than one voice. Wraps, never replaces - the
    hearing engine is still the one the owner chose, and with no separation
    backend this is exactly that engine."""

    def __init__(self, transcriber: Any, separator: "SpeakerSeparationProvider | None") -> None:
        self._transcriber = transcriber
        self._separator = separator

    @property
    def name(self) -> str:
        return self._transcriber.name

    @property
    def inner(self) -> Any:
        return self._transcriber

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._transcriber, attribute)

    def transcribe(self, audio: bytes):
        transcript = self._transcriber.transcribe(audio)
        separator = self._separator
        if separator is None or not separator.separates:
            return transcript
        try:
            turns = separator.separate(audio)
        except Exception:  # noqa: BLE001 - separation adds to hearing; it never takes the words away
            return transcript
        return replace(transcript, segments=label_segments(transcript.segments, turns))

    def __repr__(self) -> str:
        return f"<SpeakerLabellingTranscriber {self._transcriber!r} + {self._separator!r}>"
