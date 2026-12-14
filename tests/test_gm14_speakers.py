"""GM-14: speaker separation - who spoke when in a source with several
voices, for transcription and translation, as its own provider axis.

The recordings here are real speech: this machine's own installed voices
(Windows speech synthesis, the same engine the speech axis uses) reading a
short exchange - two voices of different kinds, two voices of the same kind,
and one voice alone. Skipped, never silently passed, where those voices are
not installed. Nothing said in them appears in src/."""

from __future__ import annotations

import base64
import io
import json
import subprocess
import sys
import threading
import wave
from pathlib import Path

import numpy as np
import pytest

from src.core.contracts import Task
from src.manager.ecosystem_capabilities import speaker_separation_intent
from src.providers.media.transcription import Transcript, TranscriptionProvider, TranscriptSegment
from src.providers.speakers.contract import (
    NullSpeakerSeparation,
    SpeakerLabellingTranscriber,
    SpeakerSeparationError,
    SpeakerTurn,
    SpeakerTurns,
    label_segments,
)
from src.providers.speakers.factory import available_speaker_separation_backends, build_speaker_separation
from src.providers.speakers.voiceprint import VoiceprintSpeakerSeparation, decode
from src.services.translation.outputs import TimedLine, TranslatedMedia, to_srt, to_webvtt
from tests.gm_support import System, isolate_owner_state, settings_for

LINES = (
    "Good morning. I checked the inventory numbers before the meeting and they look right to me.",
    "Thanks. Did you also confirm the shipment that was delayed last week?",
    "Yes, it arrived on Tuesday, but two of the boxes were damaged in transit.",
    "Then we should file a claim today and order replacements from the second supplier.",
)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


def _installed_voices() -> "list[tuple[str, str]]":
    if sys.platform != "win32":
        return []
    script = ("Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer)"
              ".GetInstalledVoices() | % { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Gender }")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [tuple(line.strip().split("|", 1)) for line in out.stdout.splitlines() if "|" in line]


def _say(folder: Path, name: str, voice: str, text: str) -> Path:
    path = folder / f"{name}.wav"
    script = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              f"$s.SelectVoice('{voice}'); $f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, "
              "[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono); "
              f"$s.SetOutputToWaveFile('{path}', $f); $s.Speak([IO.File]::ReadAllText('{path}.txt')); $s.Dispose()")
    Path(f"{path}.txt").write_text(text, encoding="utf-8")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True, timeout=120)
    return path


def _conversation(parts: "list[Path]") -> "tuple[bytes, list[tuple[float, float, int]]]":
    pieces, truth, t = [], [], 0.0
    for index, path in enumerate(parts):
        samples = decode(path.read_bytes())
        pieces += [samples, np.zeros(8000)]
        truth.append((t, t + len(samples) / 16000, index % 2))
        t += len(samples) / 16000 + 0.5
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes((np.clip(np.concatenate(pieces), -1, 1) * 32767).astype("<i2").tobytes())
    return buffer.getvalue(), truth


@pytest.fixture(scope="module")
def speech(tmp_path_factory):
    voices = _installed_voices()
    male = [n for n, g in voices if g == "Male"]
    female = [n for n, g in voices if g == "Female"]
    if not male or len(female) < 2:
        pytest.skip("this machine does not have the installed voices these recordings are made with")
    folder = tmp_path_factory.mktemp("speech")
    made = {}
    for key, pair in (("mixed", (male[0], female[0])), ("alike", (female[0], female[1])), ("solo", (male[0], male[0]))):
        files = [_say(folder, f"{key}{i}", pair[i % 2], line) for i, line in enumerate(LINES)]
        made[key] = _conversation(files)
    return made


def _agreement(turns: SpeakerTurns, truth) -> float:
    """The share of true speech whose separated voice matches the truth, under
    the best mapping of labels to true speakers."""
    labels = turns.speakers
    best = 0.0
    for flip in (False, True):
        mapping = {labels[0]: 0 if not flip else 1, **({labels[1]: 1 if not flip else 0} if len(labels) > 1 else {})}
        right = total = 0.0
        for start, end, who in truth:
            for step in np.arange(start, end, 0.1):
                heard = turns.speaker_at(step, step + 0.1)
                if heard:
                    total += 1
                    right += mapping.get(heard) == who
        best = max(best, right / max(total, 1))
    return best


class TestRealSpeech:
    def test_two_different_voices_are_told_apart_turn_by_turn(self, speech):
        audio, truth = speech["mixed"]
        turns = VoiceprintSpeakerSeparation().separate(audio)
        assert len(turns.speakers) == 2, turns.describe()
        assert _agreement(turns, truth) > 0.9, turns.describe()

    def test_two_voices_of_the_same_kind_are_told_apart(self, speech):
        audio, truth = speech["alike"]
        turns = VoiceprintSpeakerSeparation().separate(audio)
        assert len(turns.speakers) == 2, turns.describe()
        assert _agreement(turns, truth) > 0.85, turns.describe()

    def test_one_voice_is_never_split_into_two(self, speech):
        turns = VoiceprintSpeakerSeparation().separate(speech["solo"][0])
        assert len(turns.speakers) == 1, turns.describe()
        assert "no second voice stood apart" in turns.describe()

    def test_the_number_the_person_gives_is_used(self, speech):
        turns = VoiceprintSpeakerSeparation().separate(speech["mixed"][0], speakers=2)
        assert len(turns.speakers) == 2 and "as you said" in turns.describe()


class TestTheContract:
    def test_segments_take_the_voice_heard_most_and_one_voice_labels_nothing(self):
        turns = SpeakerTurns((SpeakerTurn(0, 4, "Speaker 1"), SpeakerTurn(4, 9, "Speaker 2")), "test")
        segments = (TranscriptSegment(0.0, 3.5, "a"), TranscriptSegment(3.8, 8.0, "b"))
        assert [s.speaker for s in label_segments(segments, turns)] == ["Speaker 1", "Speaker 2"]
        alone = SpeakerTurns((SpeakerTurn(0, 9, "Speaker 1"),), "test")
        assert [s.speaker for s in label_segments(segments, alone)] == ["", ""]
        rendered = Transcript(segments=label_segments(segments, turns)).as_timestamped_text()
        assert rendered.splitlines()[1] == "0:04-0:08: [Speaker 2] b"      # the time prefix every parser reads is kept

    def test_subtitles_name_the_voice(self):
        media = TranslatedMedia("en", "fr", (TimedLine(0, 2, "hi", "salut", "Speaker 1"), TimedLine(2, 4, "yo", "oui")))
        assert "<v Speaker 1>salut" in to_webvtt(media) and "\noui\n" in to_webvtt(media)
        assert "Speaker 1: salut" in to_srt(media)

    def test_null_refuses_and_the_wrapper_then_hears_exactly_as_before(self):
        with pytest.raises(SpeakerSeparationError, match="no speaker separation is configured"):
            NullSpeakerSeparation().separate(b"RIFF")

        class Hearing(TranscriptionProvider):
            name = "scripted"

            def transcribe(self, audio):
                return Transcript(segments=(TranscriptSegment(0, 1, "x"),))

        wrapped = SpeakerLabellingTranscriber(Hearing(), NullSpeakerSeparation())
        assert wrapped.name == "scripted" and wrapped.transcribe(b"").segments[0].speaker == ""

    def test_the_axis_is_named_and_selected_by_settings(self, tmp_path):
        assert available_speaker_separation_backends() == ["null", "voiceprint"]
        assert build_speaker_separation(settings_for(tmp_path)).name == "null"
        assert build_speaker_separation(settings_for(tmp_path, speaker_separation="voiceprint")).name == "voiceprint"
        with pytest.raises(ValueError):
            build_speaker_separation(settings_for(tmp_path, speaker_separation="psychic"))


class TestTheAskIsRecognisedByItsShape:
    @pytest.mark.parametrize("text", [
        "how many people are speaking in this recording?", "who spoke when in the meeting recording?",
        "separate the speakers in this audio", "who said what in this call?", "speaker 2 is Ada",
    ])
    def test_claimed(self, text):
        assert speaker_separation_intent(Task(description=text))

    @pytest.mark.parametrize("text", [
        "how many people live in Lagos?", "who spoke at the 1963 march on Washington?", "transcribe this video",
        "separate the eggs from the yolks",
    ])
    def test_left_alone(self, text):
        assert not speaker_separation_intent(Task(description=text))


# -- through the real system ----------------------------------------------------------

def _share(system, name: str, data: bytes, mime: str) -> str:
    from scripts.serve_ui import LiveSystem, route_upload

    live = LiveSystem(runtime=system.runtime, manager=system.manager, channel=system.channel,
                      conversation=system.conversation, centre=system.centre, lock=threading.Lock())
    status, body, _ = route_upload(system.runtime.identity.name, name, mime, base64.b64encode(data).decode(),
                                   "conversation", live)
    assert status == 200, body
    return json.loads(body)["artifact_id"]


class TestThroughTheRealSystem:
    def test_half_brain_how_many_voices_naming_and_persistence(self, tmp_path, speech):
        system = System(tmp_path)
        refused = system.say("how many people are speaking in this recording?")   # nothing shared yet, null axis
        assert refused.capability == "speaker_separation"
        assert "Applied live" in system.cc("provider speaker_separation_provider use voiceprint")
        source = _share(system, "standup.wav", speech["mixed"][0], "audio/wav")
        turn = system.say("how many people are speaking in this recording?")
        assert turn.capability == "speaker_separation" and "2 voice(s) found" in turn.outcome, turn.outcome
        named = system.say("speaker 2 is Ada")
        assert named.capability == "speaker_separation" and "Speaker 2 is Ada" in named.outcome, named.outcome
        again = system.say("who spoke when in this recording?")
        assert "Ada:" in again.outcome and "Speaker 1:" in again.outcome, again.outcome
        assert ("speaker_separation", True) in system.audit()
        system.rebuild()
        assert system.runtime.speaker_separation.name == "voiceprint"           # the owner's choice persisted
        from src.services.speaker_names import SpeakerNames

        assert SpeakerNames(system.ecosystem.root).names(source) == {"Speaker 2": "Ada"}

    def test_every_hearing_path_carries_speakers(self, tmp_path, speech):
        """The hearing engine is wrapped once at composition: the capture
        pipeline's transcripts (and transcription and translation, which hear
        through the same engine) say who spoke each line."""
        system = System(tmp_path, speaker_separation="voiceprint")
        transcriber = system.runtime.media.transcriber
        assert isinstance(transcriber, SpeakerLabellingTranscriber)
        audio, truth = speech["mixed"]

        class Hearing(TranscriptionProvider):
            name = "scripted"

            def transcribe(self, data):
                return Transcript(segments=tuple(TranscriptSegment(s, e, LINES[i]) for i, (s, e, _w) in enumerate(truth)))

        heard = SpeakerLabellingTranscriber(Hearing(), system.runtime.speaker_separation).transcribe(audio)
        speakers = [s.speaker for s in heard.segments]
        assert speakers[0] == speakers[2] != speakers[1] == speakers[3], speakers
        # The capture pipeline hears through the bound engine.
        system.ecosystem.bind_provider("transcriber", SpeakerLabellingTranscriber(Hearing(), system.runtime.speaker_separation))
        from tests.test_gm12_capture import CaptureLedger, _live
        from scripts.serve_ui import route_recording_save, route_recording_started

        system.cc("capture consent audio automatic")
        live = _live(system)
        route_recording_started(system.runtime.identity.name, "standup", live, "audio")
        status, body, _ = route_recording_save(system.runtime.identity.name, "standup", base64.b64encode(audio).decode(),
                                               "audio/wav", 30.0, live, "audio")
        artifact_id = json.loads(body)["artifact_id"]
        system.cc("tick")
        entry = CaptureLedger(system.ecosystem.root).get(artifact_id)
        transcript = system.runtime.artifacts.get(entry["transcript_id"])
        body = Path(transcript.latest.content_path).read_text(encoding="utf-8")
        assert "[Speaker 1]" in body and "[Speaker 2]" in body
