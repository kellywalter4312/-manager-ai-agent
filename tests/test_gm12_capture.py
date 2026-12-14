"""GM-12: the consented capture pipeline - capture -> understanding ->
organised memory -> day summaries -> recall, under the owner's policy
(consent per kind, pause, retention, redaction).

Captures are made through the real door (the served page's recording save)
and understood on the ecosystem tick. The hearing engine is the configured
transcription axis; these tests bind a scripted one (and prove the null axis
waits honestly), because what is under test is the pipeline, not speech
recognition. Nothing spoken below appears in src/."""

from __future__ import annotations

import base64
import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from src.core.contracts import Task
from src.manager.ecosystem_capabilities import bind_ecosystem, capture_policy_intent
from src.providers.media.transcription import Transcript, TranscriptionProvider, TranscriptSegment
from src.services.capture.pipeline import CaptureLedger, capture_frames, capture_step, day_summaries
from src.services.capture.policy import CapturePolicy, redact
from src.services.ecosystem_state import build_ecosystem_state
from tests.gm_support import System, isolate_owner_state, settings_for

SPOKEN = [(0.0, 4.0, "The quarterly kiln inspection is booked with Zephyr Holdings."),
          (4.0, 9.0, "Remember the kiln shelf needs replacing before the inspection."),
          (9.0, 12.5, "Zephyr said the invoice is due Friday.")]


class ScriptedHearing(TranscriptionProvider):
    """A hearing engine that hears exactly what it was told was said."""

    def __init__(self, segments=SPOKEN) -> None:
        self.segments = segments
        self.heard: list = []

    @property
    def name(self) -> str:
        return "scripted"

    def transcribe(self, audio: bytes) -> Transcript:
        self.heard.append(len(audio))
        return Transcript(segments=tuple(TranscriptSegment(a, b, t) for a, b, t in self.segments), provider="scripted")


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


def _live(system):
    from scripts.serve_ui import LiveSystem

    return LiveSystem(runtime=system.runtime, manager=system.manager, channel=system.channel,
                      conversation=system.conversation, centre=system.centre, lock=threading.Lock())


def _record(system, purpose="site notes", kind="audio") -> str:
    """A recording saved exactly as the served page saves one."""
    from scripts.serve_ui import route_recording_save, route_recording_started

    live = _live(system)
    agent = system.runtime.identity.name
    route_recording_started(agent, purpose, live, kind)
    status, body, _ = route_recording_save(agent, purpose, base64.b64encode(b"RIFF....WAVEfmt fake audio").decode(),
                                           "audio/wav", 12.5, live, kind)
    assert status == 200, body
    return json.loads(body)["artifact_id"]


def _reference(system, artifact_id):
    found = system.manager.memory.recall(tags=(f"audio_recording:{artifact_id}",), limit=5)
    return found[0] if found else None


class TestThePolicy:
    def test_nothing_is_automatic_until_the_owner_says_so(self, tmp_path):
        policy = CapturePolicy(tmp_path)
        assert all(policy.state().consent_for(k) == "ask" for k in ("audio", "screen", "camera", "device"))
        policy.set_consent("audio", "automatic")
        policy.set_retention("camera", 7)
        policy.redact_word("Zephyr")
        again = CapturePolicy(tmp_path).state()
        assert again.consent_for("audio") == "automatic" and again.consent_for("screen") == "ask"
        assert again.retention_days == {"camera": 7} and again.redact == ("Zephyr",)
        with pytest.raises(ValueError):
            policy.set_consent("thoughts", "automatic")
        with pytest.raises(ValueError):
            policy.set_consent("audio", "sometimes")

    def test_a_pause_is_a_moment_not_a_switch(self, tmp_path):
        policy = CapturePolicy(tmp_path)
        policy.pause(datetime.now(timezone.utc) + timedelta(minutes=30))
        assert policy.state().paused()
        assert not policy.state().paused(datetime.now(timezone.utc) + timedelta(hours=1))
        policy.pause(None)
        assert not policy.state().paused()

    def test_redaction_is_whole_word_and_case_blind(self):
        text, count = redact("zephyr met Zephyrine and ZEPHYR", ("Zephyr",))
        assert text == "[redacted] met Zephyrine and [redacted]" and count == 2


class TestThePipelineThroughTheRealDoor:
    def test_ask_means_nothing_happens_on_its_own(self, tmp_path):
        system = System(tmp_path)
        system.ecosystem.bind_provider("transcriber", ScriptedHearing())
        artifact_id = _record(system)
        system.cc("tick")
        assert CaptureLedger(system.ecosystem.root).get(artifact_id) is None
        assert _reference(system, artifact_id).context["transcription_status"] == "not_available"

    def test_automatic_capture_is_heard_redacted_kept_remembered_and_its_reference_corrected(self, tmp_path):
        system = System(tmp_path)
        hearing = ScriptedHearing()
        system.ecosystem.bind_provider("transcriber", hearing)
        turn = system.say("automatically transcribe my voice recordings")
        assert turn.capability == "capture_policy", turn.outcome
        assert system.say("redact the word Zephyr in my transcripts").capability == "capture_policy"
        artifact_id = _record(system)
        report = system.cc("tick")
        assert f"{artifact_id} understood" in report, report
        entry = CaptureLedger(system.ecosystem.root).get(artifact_id)
        assert entry["status"] == "understood" and entry["redactions"] == 2 and entry["memory"] == "kept"
        assert entry["reference"] == "updated"
        # The words are kept as a document derived from the capture.
        transcript = system.runtime.artifacts.get(entry["transcript_id"])
        assert artifact_id in transcript.latest.related_artifact_ids
        body = open(transcript.latest.content_path, encoding="utf-8").read()
        assert "Zephyr" not in body and "[redacted]" in body and "kiln shelf" in body
        # Organised into memory through the Manager's own governed retain.
        heard = system.manager.memory.recall(tags=(f"capture:{artifact_id}",), limit=3)
        assert heard and "kiln shelf" in heard[0].content and "Zephyr" not in heard[0].content
        # The recording's own reference now says what is true.
        reference = _reference(system, artifact_id)
        assert reference.context["transcription_status"] == "complete"
        assert reference.context["transcript_artifact_id"] == entry["transcript_id"]
        assert len(system.manager.memory.recall(tags=(f"audio_recording:{artifact_id}",), limit=5)) == 1
        # Recall works on what was understood, like on anything remembered.
        assert "kiln shelf" in system.say("what do you remember about the kiln shelf?").outcome
        # Understood once: the next tick does not hear it again.
        system.cc("tick")
        assert len(hearing.heard) == 1

    def test_no_hearing_engine_waits_honestly_and_a_later_engine_finishes_it(self, tmp_path):
        system = System(tmp_path)
        system.cc("capture consent audio automatic")
        artifact_id = _record(system)
        system.cc("tick")
        entry = CaptureLedger(system.ecosystem.root).get(artifact_id)
        assert entry["status"] == "waiting" and "no hearing engine is configured" in entry["detail"]
        assert _reference(system, artifact_id).context["transcription_status"] == "not_available"
        system.ecosystem.bind_provider("transcriber", ScriptedHearing())
        system.cc("tick")
        assert CaptureLedger(system.ecosystem.root).get(artifact_id)["status"] == "understood"

    def test_a_pause_stops_everything(self, tmp_path):
        system = System(tmp_path)
        system.ecosystem.bind_provider("transcriber", ScriptedHearing())
        system.cc("capture consent all automatic")
        turn = system.say("pause capturing for 2 hours")
        assert turn.capability == "capture_policy" and "paused until" in turn.outcome, turn.outcome
        artifact_id = _record(system)
        system.cc("tick")
        assert CaptureLedger(system.ecosystem.root).get(artifact_id) is None
        assert system.say("resume capturing").capability == "capture_policy"
        system.cc("tick")
        assert CaptureLedger(system.ecosystem.root).get(artifact_id)["status"] == "understood"

    def test_days_are_summarised_once_finished_and_raw_media_retired_only_after_its_words(self, tmp_path):
        system = System(tmp_path)
        system.ecosystem.bind_provider("transcriber", ScriptedHearing())
        system.cc("capture consent audio automatic")
        assert system.say("delete raw voice recordings after 7 days").capability == "capture_policy"
        artifact_id = _record(system)
        now = datetime.now(timezone.utc)
        capture_step(system.ecosystem, None, now)
        assert day_summaries(system.ecosystem.root) == []          # today is not finished
        today = now.astimezone().date().isoformat()        # the person's own day
        summary = system.say("summarise my day")
        assert summary.capability == "capture_policy" and "1 capture(s) understood" in summary.outcome, summary.outcome
        line = capture_step(system.ecosystem, None, now + timedelta(days=1))
        assert f"day {today} summarised" in line
        kept = system.manager.memory.recall(tags=("day_summary",), limit=3)
        assert kept and kept[0].context["day"] == today and "kiln" in kept[0].content
        capture_step(system.ecosystem, None, now + timedelta(days=8))
        entry = CaptureLedger(system.ecosystem.root).get(artifact_id)
        assert entry["raw_forgotten"] and entry["raw_files_removed"] == 1
        artifact = system.runtime.artifacts.get(artifact_id)
        assert not any(__import__("pathlib").Path(p).is_file() for p in dict(artifact.latest.renditions).values())
        assert system.runtime.artifacts.get(entry["transcript_id"]) is not None   # the words stay

    def test_everything_survives_a_restart(self, tmp_path):
        system = System(tmp_path)
        system.cc("capture consent screen automatic")
        system.cc("capture redact Zephyr")
        system.rebuild()
        state = CapturePolicy(system.ecosystem.root).state()
        assert state.consent_for("screen") == "automatic" and state.redact == ("Zephyr",)
        assert "screen automatic" in system.cc("capture")
        assert ("admin.capture", True) in system.audit()


class TestDeviceMedia:
    def _items(self):
        return [SimpleNamespace(payload=b"RIFF" + bytes(40), content_type="audio/wav",
                                received_at=datetime.now(timezone.utc))]

    def test_device_media_is_captured_only_with_consent_and_owned_by_the_orchestrator(self, tmp_path):
        system = System(tmp_path)
        watch = SimpleNamespace(watch_id="w1", entity="porch mic")
        system.cc("capture consent device off")
        assert "device capture is off" in capture_frames(watch, system.ecosystem, self._items())
        system.cc("capture consent device ask")
        line = capture_frames(watch, system.ecosystem, self._items())
        captured = [a for a in system.runtime.artifacts.all() if a.type == "device_capture"]
        assert len(captured) == 1 and captured[0].owner_agent == system.runtime.identity.name, line
        system.cc("capture pause 1h")
        assert "paused" in capture_frames(watch, system.ecosystem, self._items())

    def test_without_an_owner_bound_nothing_is_captured(self, tmp_path):
        ecosystem = build_ecosystem_state(settings_for(tmp_path))
        from src.services.artifacts.store import ArtifactStore

        ecosystem.bind_provider("artifacts", ArtifactStore(tmp_path / "artifacts"))
        watch = SimpleNamespace(watch_id="w1", entity="porch mic")
        assert "no agent is bound" in capture_frames(watch, ecosystem, self._items())


class TestTheAskIsRecognisedByItsShape:
    def test_policy_asks_are_claimed_and_single_recordings_are_not(self, tmp_path):
        bind_ecosystem(build_ecosystem_state(settings_for(tmp_path)))
        claims = lambda text: capture_policy_intent(Task(description=text))
        for text in ("automatically transcribe my voice recordings", "pause capturing for an hour",
                     "resume capturing", "keep raw camera recordings for 30 days", "redact the word Zephyr",
                     "what's my capture policy?", "summarise my day", "what did I talk about yesterday",
                     "never capture anything from my camera", "stop automatically transcribing my recordings"):
            assert claims(text), text
        for text in ("start recording", "stop recording", "record this meeting", "transcribe this video",
                     "what is a capture card?", "pause the music"):
            assert not claims(text), text

    def test_through_the_real_system_the_recording_capabilities_keep_their_asks(self, tmp_path):
        system = System(tmp_path)
        assert system.say("stop recording").capability != "capture_policy"
        assert system.say("what's my capture policy?").capability == "capture_policy"
