"""Regression tests for the defects the 2026-12-14 whole-ecosystem audit found
(D1-D6, D8; D7 has its own file, tests/test_served_door_access.py).

Each class names the defect, reproduces the failing shape through the real
code path where one exists, and pins the repaired behaviour.
"""

from __future__ import annotations

import ast
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import REPO_ROOT, scrub_credentials
from tests.gm_support import System, isolate_owner_state


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


def _live(system):
    from scripts.serve_ui import LiveSystem

    return LiveSystem(runtime=system.runtime, manager=system.manager, channel=system.channel,
                      conversation=system.conversation, centre=system.centre, lock=threading.Lock())


# =============================================================================
# D1 - the streamed-input door was defined after the __main__ guard
# =============================================================================

class TestD1EntryPointsDefineEverythingBeforeRunning:
    def test_nothing_is_defined_after_a_main_guard_in_any_entry_point(self):
        """``python scripts/serve_ui.py`` runs ``main()`` from inside the guard
        and never returns while serving, so anything defined below the guard
        does not exist in the running server. ``_say_through_door`` was, and
        the input door raised NameError on the first streamed event."""
        entry_points = sorted((REPO_ROOT / "scripts").glob("*.py")) + [REPO_ROOT / "main.py"]
        for path in entry_points:
            body = ast.parse(path.read_text(encoding="utf-8")).body
            guards = [i for i, node in enumerate(body) if isinstance(node, ast.If)
                      and "__name__" in ast.unparse(node.test) and "__main__" in ast.unparse(node.test)]
            for index in guards:
                after = body[index + 1:]
                assert not after, f"{path.name}: {len(after)} statement(s) after the __main__ guard"

    def test_the_door_the_server_binds_says_the_words_in_the_room(self, tmp_path):
        """The real binding ``start_ecosystem_ticker`` makes - not a stand-in
        lambda, which is all the GM-10 stream test ever exercised."""
        from scripts.serve_ui import start_ecosystem_ticker

        system = System(tmp_path)
        live = _live(system)
        ticker = start_ecosystem_ticker(live, interval=3600)
        try:
            door = system.ecosystem.provider("input_door")
            turn = door("what time is it?", None)
        finally:
            ticker.stop()
        assert turn.capability == "current_datetime", turn.outcome
        assert "what time is it?" in [u.text for u in system.conversation.utterances]


# =============================================================================
# D2 - digits inside a file path were read as clip boundaries
# =============================================================================

class TestD2ClipRangesStandOnTheirOwn:
    @pytest.mark.parametrize("text, expected", [
        ("clip this video C:/tmp/905cd2e5-09b9-4c4a-9505-b8e37a870f7d/clip.mp4 from 0:01-0:03", [(1.0, 3.0)]),
        ("clip /videos/run-2079-4d6c/match.mp4 from 1:20-1:45, 2:10-2:40.", [(80.0, 105.0), (130.0, 160.0)]),
        ("on 2026-09-14 I recorded it - clip 10-20 please", [(10.0, 20.0)]),
        ("from 0:00 to 0:02", [(0.0, 2.0)]),
        ("seconds 2 to 4", [(2.0, 4.0)]),
    ])
    def test_only_real_ranges_are_read(self, text, expected):
        from src.agents.tools.media_production import clip_ranges

        assert clip_ranges(text) == expected

    def test_reading_never_raises_for_a_backwards_range(self):
        from src.agents.tools.media_production import clip_ranges

        assert clip_ranges("clip from 9-4") == [(9.0, 4.0)]

    def test_a_backwards_range_is_answered_not_thrown(self, tmp_path):
        """It used to surface as the reply 'ClippingError: a clip's end_seconds
        must be after its start_seconds (got start=9.0, end=4.0)'."""
        video = tmp_path / "905cd2e5-09b9-4c4a" / "match.mp4"
        video.parent.mkdir(parents=True)
        video.write_bytes(b"not decoded - the range is refused before the cut")
        system = System(tmp_path)
        turn = system.say(f"clip this video {video} from 0:09-0:04")
        assert turn.capability == "clip_video"
        assert "ClippingError" not in turn.outcome
        assert "has to end after it starts" in turn.outcome and "0:09-0:04" in turn.outcome


# =============================================================================
# D3 - read-only asks through a mixed capability were logged as actions
# =============================================================================

class TestD3OnlyChangesAreConsequentialActions:
    def test_asking_what_exists_is_not_recorded(self, tmp_path):
        system = System(tmp_path)
        turn = system.say("what gestures do you understand?")
        assert turn.capability == "spatial_interaction" and turn.succeeded, turn.outcome
        assert turn.read_only
        assert system.audit() == []

    def test_declaring_something_still_is(self, tmp_path):
        system = System(tmp_path)
        turn = system.say("anchor the wall screen at (0, 6)")
        assert turn.capability == "spatial_interaction" and turn.outcome.startswith("Anchor set:"), turn.outcome
        assert not turn.read_only
        assert system.audit() == [("spatial_interaction", True)]

    def test_the_boundary_counts_what_each_tool_declares(self):
        from src.agents.tools.tool import Tool, ToolSpec, operation_changes_state
        from src.agents.tools.toolset import ToolSet, counting_tool_use

        class Store(Tool):
            spec = ToolSpec(name="store", description="d", schema={"operation": str})

            def changes_state(self, arguments):
                return operation_changes_state(arguments, frozenset({"list"}))

            def run(self, **arguments):
                return "ok"

        tools = ToolSet([Store()])
        with counting_tool_use() as use:
            tools.invoke("store", {"operation": "list"})
        assert use.read_only
        with counting_tool_use() as use:
            tools.invoke("store", {"operation": "list"})
            tools.invoke("store", {"operation": "declare"})
        assert not use.read_only
        with counting_tool_use() as use:
            pass
        assert not use.read_only        # nothing ran: unknown, never assumed harmless

    def test_an_undeclared_tool_is_consequential(self):
        from src.agents.tools.tool import Tool, ToolSpec

        class Anything(Tool):
            spec = ToolSpec(name="anything", description="d")

            def run(self, **arguments):
                return "ok"

        assert Anything().changes_state({}) is True


# =============================================================================
# D4 - the knowledge refusal named unrelated memory "relevant passages"
# =============================================================================

class TestD4TheRefusalSaysWhatWasFound:
    def test_personal_context_is_never_called_a_relevant_passage(self):
        from src.manager.knowledge import KnowledgeEvidence

        held = KnowledgeEvidence(notes=("Personal context: my audit codeword is heliotrope",),
                                 sources=("personal_context",)).describe_held()
        assert "relevant passage" not in held
        assert "1 thing(s) you have told me about yourself" in held

    def test_document_hits_are_still_named_as_matches(self):
        from src.manager.knowledge import KnowledgeEvidence

        held = KnowledgeEvidence(notes=("From your own documents: [a.txt p1] text",),
                                 sources=("user_documents",)).describe_held()
        assert held == "1 relevant passage(s) from your own documents"

    def test_through_the_real_door_with_no_documents(self, tmp_path):
        system = System(tmp_path)
        system.say("remember that my audit codeword is heliotrope")
        # (Was "what is 17 times 23?" - arithmetic is answered exactly since
        # P11W-N3, so a knowledge question carries this test now.)
        turn = system.say("what is the capital of France?")
        assert turn.capability == "knowledge", turn.capability
        assert not turn.succeeded
        assert "relevant passage" not in turn.outcome
        assert "your own material" not in turn.outcome

    def test_a_lookup_that_finds_nothing_is_not_logged_as_an_error(self, tmp_path, caplog):
        from src.agents.tools.knowledge import KnowledgeLookupTool
        from src.agents.tools.toolset import ToolSet
        from src.providers.document_knowledge_provider import DocumentKnowledgeProvider

        (tmp_path / "docs").mkdir()
        tools = ToolSet([KnowledgeLookupTool(DocumentKnowledgeProvider(tmp_path / "docs"))])
        with caplog.at_level(logging.DEBUG):
            result = tools.invoke("knowledge_lookup", {"query": "seventeen times twenty three"})
        assert not result.ok and "nothing in the user's own documents matches" in result.error
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert not [r for r in caplog.records if r.exc_info]


# =============================================================================
# D5 - a verified local model was reported and gated as if absent
# =============================================================================

def _local_brain():
    from src.providers.availability import Availability, AvailabilityState

    return SimpleNamespace(name="llm", provider_name="local",
                           provider_availability=Availability(state=AvailabilityState.AVAILABLE))


class TestD5BrainModesAreReportedAsTheyAre:
    def test_three_distinct_modes(self):
        from src.manager.cognition import CognitiveMode, assess_cognition
        from src.providers.availability import Availability, AvailabilityState

        assert assess_cognition(None).mode is CognitiveMode.HALF_BRAIN
        assert assess_cognition(_local_brain()).mode is CognitiveMode.LOCAL_MODEL
        vendor = SimpleNamespace(name="llm", provider_name="anthropic",
                                 provider_availability=Availability(state=AvailabilityState.AVAILABLE))
        assert assess_cognition(vendor).mode is CognitiveMode.FULL_BRAIN
        unproven = SimpleNamespace(name="llm", provider_name="openai")
        assert assess_cognition(unproven).mode is CognitiveMode.HALF_BRAIN   # configured is not available

    def test_model_rows_are_ready_with_a_verified_local_model(self, tmp_path):
        from scripts.control_center import render_capabilities

        system = System(tmp_path)
        half = render_capabilities(system.centre)
        assert "[UNAVAILABLE] General Knowledge" in half
        system.manager.brain = _local_brain()
        local = render_capabilities(system.centre)
        assert "[   READY   ] General Knowledge" in local
        assert "LOCAL MODEL - a small model on this machine" in local
        assert "[   READY   ] Document Generation" in local

    def test_the_trail_reports_the_brain_the_turn_actually_used(self, tmp_path, monkeypatch):
        """Read only before the work, a model's first answer in a process was
        labelled HALF BRAIN 'not yet verified usable' on the turn it wrote."""
        import src.control_center.trail as trail
        from src.manager.cognition import assess_cognition

        system = System(tmp_path)
        readings = iter([assess_cognition(None), assess_cognition(_local_brain())])
        last = assess_cognition(_local_brain())
        monkeypatch.setattr(trail, "assess_manager", lambda manager: next(readings, last))
        turn = system.say("what time is it?")
        brain_step = next(step for step in turn.steps if step.label == "Manager brain")
        assert brain_step.detail.startswith("LOCAL MODEL"), brain_step.detail
        assert turn.brain_mode == "LOCAL MODEL"

    def test_a_verified_local_model_is_not_reported_as_unproven(self):
        from src.improvement.observers import unverified_reasoning

        manager = SimpleNamespace(brain=_local_brain(), router=None)
        assert unverified_reasoning(manager) == ()


# =============================================================================
# D6 - capture days followed the host clock, not MANAGER_TIMEZONE
# =============================================================================

class TestD6CaptureDaysFollowTheConfiguredCalendar:
    def test_the_ecosystem_carries_the_configured_calendar(self, tmp_path):
        from src.config.settings import Settings
        from src.services.ecosystem_state import build_ecosystem_state

        state = build_ecosystem_state(Settings(ecosystem_dir=str(tmp_path / "eco"), timezone="UTC"))
        assert str(state.calendar.zone) == "UTC"

    @pytest.mark.parametrize("zone, day", [("UTC", "2026-12-14"), ("Africa/Lagos", "2026-12-15")])
    def test_a_capture_belongs_to_the_configured_day(self, tmp_path, zone, day):
        from src.config.settings import Settings
        from src.services.capture.pipeline import _day_of
        from src.services.ecosystem_state import build_ecosystem_state

        state = build_ecosystem_state(Settings(ecosystem_dir=str(tmp_path / zone.replace("/", "_")), timezone=zone))
        late = SimpleNamespace(latest=SimpleNamespace(created_at=datetime(2026, 12, 14, 23, 30, tzinfo=timezone.utc)))
        assert _day_of(late, state) == day


# =============================================================================
# D8 - test isolation: the guard, the secret scrub
# =============================================================================

class TestD8TheSuiteCannotTouchTheOwnersTree:
    def test_open_for_writing_in_the_source_tree_is_refused(self):
        probe = REPO_ROOT / "src" / "_guard_probe_never_created.tmp"
        with pytest.raises(AssertionError, match="owner's working tree"):
            open(probe, "w")
        assert not probe.exists()

    def test_removing_or_renaming_in_the_tree_is_refused(self):
        with pytest.raises(AssertionError):
            os.remove(REPO_ROOT / "README.md")
        with pytest.raises(AssertionError):
            os.rename(REPO_ROOT / "README.md", REPO_ROOT / "README.moved")
        assert (REPO_ROOT / "README.md").exists()

    def test_bytecode_caches_and_tmp_paths_stay_writable(self, tmp_path):
        from conftest import _is_protected

        assert not _is_protected(tmp_path / "anything.txt")
        assert not _is_protected(REPO_ROOT / "src" / "__pycache__" / "x.pyc")
        assert _is_protected(REPO_ROOT / "data" / "memory" / "x.json")
        assert _is_protected(REPO_ROOT / "IDENTITY.md")

    def test_every_vendor_key_and_any_key_shaped_variable_is_scrubbed(self, monkeypatch):
        for name in ("OPENAI_API_KEY", "XAI_API_KEY", "RUNWAY_API_KEY", "VEO_API_KEY", "WHISPER_API_KEY",
                     "SOME_FUTURE_VENDOR_API_KEY", "ACME_AUTH_TOKEN"):
            monkeypatch.setenv(name, "a-real-looking-secret")
        scrub_credentials(monkeypatch)
        leaked = [name for name in os.environ if name.upper().endswith(("_API_KEY", "_AUTH_TOKEN"))]
        assert leaked == []

    def test_reading_git_state_never_writes_the_repository(self):
        source = (REPO_ROOT / "scripts" / "repo_recovery.py").read_text(encoding="utf-8")
        assert '"--no-optional-locks"' in source
