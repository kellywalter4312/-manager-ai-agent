"""The speaker-separation axis (GM-14) - selected by name from
``Settings.speaker_separation``, replaceable like every other axis, governed
through ``provider speaker_separation_provider use <backend>``.

    null        no separation - transcripts carry no speakers (the default)
    voiceprint  voices told apart by how they sound - local, no model

A trained diariser or a vendor's API is one more entry here and one more
provider beside these; nothing that hears changes.
"""

from __future__ import annotations

from typing import Any

from src.providers.speakers.contract import NullSpeakerSeparation, SpeakerSeparationProvider


def available_speaker_separation_backends() -> "list[str]":
    return ["null", "voiceprint"]


def build_speaker_separation(settings: Any) -> SpeakerSeparationProvider:
    choice = str(getattr(settings, "speaker_separation", "null") or "null").strip().lower()
    if choice == "null":
        return NullSpeakerSeparation()
    if choice == "voiceprint":
        from src.providers.speakers.voiceprint import VoiceprintSpeakerSeparation

        return VoiceprintSpeakerSeparation()
    raise ValueError(
        f"Unknown speaker separation backend {choice!r}. Available: {', '.join(available_speaker_separation_backends())}")
