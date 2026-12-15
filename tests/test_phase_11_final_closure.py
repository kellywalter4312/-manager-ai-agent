"""Regression tests for the Phase 11 final closure (2026-12-14, ledger P11Y):
owner-state writes audited by default (the second half of P11X-05), the governed
retirement of a stale ledger record (P11X-04), single-word retrieval (P11-G-08),
and capability availability shown where capabilities are managed."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import pytest

from tests.gm_support import Device, System, allow_loopback, isolate_owner_state  # noqa: F401


def _rows(path=None):
    from src.services.audit.action_log import load_action_log

    return [(e.actor, e.capability, e.succeeded) for e in load_action_log(path)]


def _thermometer():
    return Device(get={"/reading": lambda d, p: {"temp_c": d.state.get("temp_c", 20)}})


def _manifest(root: Path) -> "dict[str, tuple[int, bytes]]":
    return {str(p.relative_to(root)): (p.stat().st_mtime_ns, p.read_bytes())
            for p in sorted(root.rglob("*")) if p.is_file()}


# =============================================================================
# P11X-05, second half - a write to owner state is audited by default
# =============================================================================

class TestOwnerStateWritesAreAuditedByDefault:
    def test_a_write_through_no_door_is_recorded_by_direct(self, tmp_path):
        """P11X-03's case: a probe wrote the owner's config through no audited
        door and left no trail. Now the store itself reports the write."""
        from src.services.evolution.governed_config import GovernedConfig, save_governed_config

        save_governed_config(GovernedConfig(values={"capability.small_talk.enabled": "false"}), tmp_path / "config.json")
        assert _rows() == [("direct", "owner_state.governed_config", True)]

    def test_a_save_that_changes_nothing_is_neither_written_nor_recorded(self, tmp_path):
        from src.services.evolution.governed_config import GovernedConfig, save_governed_config

        path = tmp_path / "config.json"
        config = GovernedConfig(values={"a": "1"})
        save_governed_config(config, path)
        before = path.stat().st_mtime_ns
        os.utime(path, ns=(before - 10_000_000, before - 10_000_000))
        moved = path.stat().st_mtime_ns
        save_governed_config(config, path)
        assert path.stat().st_mtime_ns == moved          # not rewritten
        assert len(_rows()) == 1                          # and not recorded again
        save_governed_config(GovernedConfig(values={"a": "2"}), path)
        assert len(_rows()) == 2

    def test_every_owner_state_store_reports_its_own_writes(self, tmp_path):
        from src.providers.service_descriptor import ServiceDescriptor, ServiceOperation
        from src.providers.site_descriptor import SiteDescriptor
        from src.services.access.door import AccessStore
        from src.services.connections.service_registry import declare_service
        from src.services.connections.site_registry import declare_site
        from src.services.credentials.account import CredentialStore, ProviderAccount
        from src.services.credentials.account_store_file import save_credential_store
        from src.services.declared_store import DeclaredDocument

        store = CredentialStore()
        store.add(ProviderAccount(provider="anthropic", account_id="acc", credential="k", model=None), activate=True)
        save_credential_store(store, tmp_path / "accounts.json")
        declare_service(ServiceDescriptor(name="kiln", base_url="http://127.0.0.1:9", description="",
                                          operations=(ServiceOperation(name="read", method="GET", path="/r"),)),
                        tmp_path / "services.json")
        declare_site(SiteDescriptor(name="shop", base_url="https://example.invalid", auth_cookie_name="",
                                    description=""), tmp_path / "sites.json")
        AccessStore(tmp_path / "door.json").issue_owner_code()
        DeclaredDocument(tmp_path / "watches.json", key="watches", audit=True).save([{"id": "w"}])
        DeclaredDocument(tmp_path / "watch_state.json", key="state").save([{"id": "w", "last": 1}])
        assert [capability for _, capability, _ in _rows()] == [
            "owner_state.credential_store", "owner_state.service_registry", "owner_state.site_registry",
            "owner_state.access", "owner_state.watches",
        ]   # the tick's own state document is not an owner declaration

    def test_the_evolution_ledger_keeps_its_own_history_and_is_not_rewritten_unchanged(self, tmp_path):
        from src.evolution import EvolutionLedger
        from src.services.evolution.ledger_store import EvolutionState, save_evolution_state

        path = tmp_path / "state.json"
        state = EvolutionState(ledger=EvolutionLedger(current_versions={"provider.llm_provider": "null"}))
        save_evolution_state(state, path)
        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
        save_evolution_state(state, path)
        assert path.stat().st_mtime_ns == 1_000_000_000
        assert _rows() == []

    def test_a_door_row_is_the_record_of_its_own_writes(self, tmp_path):
        from src.services.audit.action_log import ActionLogEntry, owner_state_writes, record_action
        from src.services.evolution.governed_config import GovernedConfig, save_governed_config

        log = tmp_path / "log.json"
        with owner_state_writes("operator", log):
            save_governed_config(GovernedConfig(values={"a": "1"}), tmp_path / "config.json")
            record_action(ActionLogEntry("t", "operator", "admin.capabilities", True), log)
        assert _rows(log) == [("operator", "admin.capabilities", True)]

    def test_a_row_saying_failed_never_hides_a_write_that_happened(self, tmp_path):
        from src.services.audit.action_log import ActionLogEntry, owner_state_writes, record_action
        from src.services.evolution.governed_config import GovernedConfig, save_governed_config

        log = tmp_path / "log.json"
        with owner_state_writes("operator", log):
            save_governed_config(GovernedConfig(values={"a": "1"}), tmp_path / "config.json")
            record_action(ActionLogEntry("t", "operator", "admin.capabilities", False), log)
        assert _rows(log) == [("operator", "admin.capabilities", False),
                              ("operator", "owner_state.governed_config", True)]

    def test_a_write_is_recorded_even_when_the_work_then_fails(self, tmp_path):
        from src.services.audit.action_log import owner_state_writes
        from src.services.evolution.governed_config import GovernedConfig, save_governed_config

        log = tmp_path / "log.json"
        with pytest.raises(RuntimeError):
            with owner_state_writes("operator", log):
                save_governed_config(GovernedConfig(values={"a": "1"}), tmp_path / "config.json")
                raise RuntimeError("after the write")
        assert _rows(log) == [("operator", "owner_state.governed_config", True)]

    def test_an_audit_that_cannot_be_written_never_undoes_the_write(self, tmp_path, caplog):
        import src.services.audit.action_log as action_log
        from src.services.evolution.governed_config import GovernedConfig, load_governed_config, save_governed_config

        action_log.DEFAULT_ACTION_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        action_log.DEFAULT_ACTION_LOG_PATH.write_text(json.dumps({"schema_version": 99, "entries": []}), encoding="utf-8")
        with caplog.at_level(logging.WARNING):
            save_governed_config(GovernedConfig(values={"a": "1"}), tmp_path / "config.json")
        assert load_governed_config(tmp_path / "config.json").get("a") == "1"
        assert any("could not be audited" in r.getMessage() for r in caplog.records)

    def test_a_row_names_the_store_never_what_was_written(self, tmp_path):
        import src.services.audit.action_log as action_log
        from src.services.evolution.governed_config import GovernedConfig, save_governed_config

        save_governed_config(GovernedConfig(values={"agent_definition.x": "a very private remark"}), tmp_path / "c.json")
        text = action_log.DEFAULT_ACTION_LOG_PATH.read_text(encoding="utf-8")
        assert "private" not in text and "agent_definition" not in text

    def test_the_control_center_records_one_row_per_action(self, tmp_path):
        system = System(tmp_path)
        assert "now disabled" in system.cc("capabilities disable small_talk")
        assert system.audit() == [("admin.capabilities", True)]

    def test_the_control_center_audits_owner_state_even_when_no_log_is_passed(self, tmp_path):
        """The opt-in P11X-03 named: a caller passing no log used to leave the
        write unrecorded."""
        import scripts.control_center as control_center

        system = System(tmp_path)
        control_center.run_command(system.centre, "capabilities disable small_talk", 80, system.channel,
                                   system.conversation)
        assert ("operator", "owner_state.governed_config", True) in _rows()

    def test_reading_writes_nothing_and_records_nothing(self, tmp_path):
        system = System(tmp_path)
        reads = ("status", "capabilities", "capabilities list", "ecosystem", "ecosystem history", "services",
                 "sites", "provider", "observe", "conditions", "views", "groups", "sensitivity", "spatial",
                 "anchors", "deploy", "supervise", "projects", "access", "sessions")
        for command in reads:                      # a first round may seed the ledger
            system.cc(command)
        settled = _manifest(tmp_path)
        for command in reads:
            system.cc(command)
        changed = {k for k, v in _manifest(tmp_path).items() if settled.get(k) != v and not k.startswith("sessions")}
        assert changed == set()
        assert system.audit() == []

    def test_a_conversation_turn_is_one_row_whatever_it_wrote(self, tmp_path, allow_loopback):
        device = _thermometer()
        try:
            system = System(tmp_path)
            system.cc(f"services thermometer declare {device.url} reading:GET:/reading:open")
            system.cc("observe thermometer reading every 30s")
            before = system.audit()
            assert system.say("tell me when the thermometer goes above 25").outcome.startswith("Condition set:")
            assert system.audit()[len(before):] == [("condition_watch", True)]
        finally:
            device.close()

    def test_a_conversation_turn_with_no_log_still_audits_what_it_wrote(self, tmp_path, allow_loopback):
        from scripts.exchange import exchange

        device = _thermometer()
        try:
            system = System(tmp_path)
            system.cc(f"services thermometer declare {device.url} reading:GET:/reading:open")
            system.cc("observe thermometer reading every 30s")
            turn = exchange(system.channel, system.conversation, "tell me when the thermometer goes above 25")
            assert turn.outcome.startswith("Condition set:")
            assert (turn.handled_by, "owner_state.conditions", True) in _rows(tmp_path / "action_log.json")
        finally:
            device.close()

    def test_the_tick_records_nothing(self, tmp_path, allow_loopback):
        from src.services.automation.tick import run_ecosystem_tick

        device = _thermometer()
        try:
            system = System(tmp_path)
            system.cc(f"services thermometer declare {device.url} reading:GET:/reading:open")
            system.cc("observe thermometer reading every 30s")
            system.say("tell me when the thermometer goes above 25")
            device.state["temp_c"] = 30
            before = system.audit()
            for _ in range(2):
                run_ecosystem_tick(system.runtime.ecosystem, system.runtime.connections)
            assert system.audit() == before
        finally:
            device.close()

    def test_the_accounts_command_line_is_audited_as_the_operator(self, tmp_path):
        from scripts.ecosystem_cli import main

        assert main(["--accounts-path", str(tmp_path / "accounts.json"),
                     "add-account", "llm_provider", "acc", "--credential", "k"]) == 0
        assert _rows() == [("operator", "owner_state.credential_store", True)]

    def test_the_owner_code_issued_at_first_start_is_audited_once(self, tmp_path):
        from scripts.serve_ui import build_door_gate
        from src.config.settings import Settings

        settings = Settings.from_env(env={}, access_path=str(tmp_path / "door.json"))
        _, code = build_door_gate(settings, host="127.0.0.1", port=8000)
        assert code and _rows() == [("operator", "owner_state.access", True)]
        _, again = build_door_gate(settings, host="127.0.0.1", port=8000)
        assert again is None and len(_rows()) == 1


# =============================================================================
# P11X-04 - a record whose component is gone is retired, its history kept
# =============================================================================

def _state_with_stale_records(path: Path):
    from src.services.evolution.ledger_store import load_evolution_state, save_evolution_state
    from src.evolution import EvolutionLedger

    state = load_evolution_state(path)
    versions = dict(state.ledger.current_versions)
    versions["alfred"] = "5e42794fa40a"
    versions["connection.reservablething"] = "1 account(s), active=testaccount"
    save_evolution_state(state.with_ledger(EvolutionLedger(current_versions=versions)), path)


class TestRetiringAStaleRecord:
    def test_the_step_itself(self, tmp_path):
        from src.evolution import EvolutionLedger
        from src.services.evolution.ecosystem_evolution import retire
        from src.services.evolution.ledger_store import EvolutionState, load_evolution_state

        ledger = tmp_path / "state.json"
        state = EvolutionState(ledger=EvolutionLedger(current_versions={"gone": "7", "here": "1"}))
        assert not retire(state, component_id="nothing", installed=False, approved=True, ledger_path=ledger).success
        assert "reconcile" in retire(state, component_id="here", installed=True, approved=True, ledger_path=ledger).reason
        assert not retire(state, component_id="gone", installed=False, approved=False, ledger_path=ledger).success
        assert not ledger.exists()                       # nothing refused was written
        done = retire(state, component_id="gone", installed=False, approved=True, ledger_path=ledger)
        assert done.success
        reread = load_evolution_state(ledger)
        assert "gone" not in reread.ledger.current_versions and reread.ledger.current_versions["here"] == "1"
        (entry,) = reread.history_for("gone")
        assert (entry.from_status, entry.to_status) == ("recorded", "retired") and "'7'" in entry.detail

    def test_the_two_stale_records_through_the_control_center(self, tmp_path):
        system = System(tmp_path)
        system.cc("ecosystem")                           # seed the ledger from what is installed
        ledger = tmp_path / "ledger.json"
        _state_with_stale_records(ledger)
        listing = system.cc("ecosystem")
        assert "alfred: a legacy record" in listing and "connection.reservablething: recorded" in listing
        assert "retire yes" in listing

        assert system.cc("ecosystem manager retire yes").startswith("FAILED:")      # installed: never retired
        legacy = system.cc("ecosystem alfred retire yes")
        assert legacy.startswith("OK:") and "recorded as 'manager' now" in legacy
        residue = system.cc("ecosystem connection.reservablething retire yes")
        assert residue.startswith("OK:") and "nothing by this id is installed" in residue

        from src.services.evolution.ledger_store import load_evolution_state

        state = load_evolution_state(ledger)
        assert "alfred" not in state.ledger.current_versions
        assert "connection.reservablething" not in state.ledger.current_versions
        assert "manager" in state.ledger.current_versions                         # the Manager is untouched
        listing = system.cc("ecosystem")
        assert "alfred:" not in listing and "reservablething" not in listing
        history = system.cc("ecosystem history")
        assert "retired" in history and "testaccount" in history                # what it said is kept
        assert system.audit().count(("admin.ecosystem", True)) == 2
        # and it stays retired across a rebuild: nothing re-seeds a record of something not installed
        system.rebuild().cc("ecosystem")
        assert "alfred" not in load_evolution_state(ledger).ledger.current_versions

    def test_retiring_is_confirmed_like_any_other_governed_write(self):
        from scripts.control_center import classify_administrative_write

        assert classify_administrative_write("ecosystem alfred retire yes")[0] is True
        assert classify_administrative_write("ecosystem alfred retire no")[0] is False

    def test_the_served_page_asks_before_retiring(self, tmp_path):
        from scripts.serve_ui import build_live_system, route_command
        from src.services.evolution.ledger_store import load_evolution_state

        system = System(tmp_path)
        system.cc("ecosystem")
        _state_with_stale_records(tmp_path / "ledger.json")
        status, body, _ = route_command("ecosystem alfred retire yes", None, build_live_system(system.settings))
        assert json.loads(body).get("confirm_token")
        assert "alfred" in load_evolution_state(tmp_path / "ledger.json").ledger.current_versions


# =============================================================================
# P11-G-08 - a single distinctive word in the person's own material is found
# =============================================================================

DOCUMENT = ("The Zorblax is a ceremonial drum played at harvest festivals in the hill villages.\n\n"
            "Its frame is carved from a single trunk of seasoned wood.\n\n"
            "A quiet afternoon with tea and a book about gardens.\n")


@pytest.fixture
def documents(tmp_path):
    folder = tmp_path / "knowledge"
    folder.mkdir()
    (folder / "notes.txt").write_text(DOCUMENT, encoding="utf-8")
    from src.providers.document_knowledge_provider import DocumentKnowledgeProvider

    return DocumentKnowledgeProvider(folder)


class TestSingleWordRetrieval:
    @pytest.mark.parametrize("asked", ["Teach me about Zorblax", "what is a zorblax?", "Zorblax",
                                       "tell me about the Zorblax"])
    def test_the_rare_name_is_found(self, documents, asked):
        excerpts = documents.lookup(asked).excerpts
        assert [e.content[:11] for e in excerpts] == ["The Zorblax"]

    def test_function_words_are_never_evidence(self, documents):
        """'what is a zorblax?' used to quote the frame passage too, which shares
        nothing with it but 'is' and 'a'."""
        assert all("frame" not in e.content for e in documents.lookup("what is a zorblax?").excerpts)

    @pytest.mark.parametrize("asked", ["tell me about the weather", "explain photosynthesis", "what is it?"])
    def test_nothing_unrelated_is_quoted(self, documents, asked):
        assert documents.lookup(asked).excerpts == ()

    def test_two_shared_words_still_find_a_passage_the_question_does_not_end_on(self, documents):
        excerpts = documents.lookup("what do my documents say about harvest festivals").excerpts
        assert [e.content[:11] for e in excerpts] == ["The Zorblax"]

    def test_through_the_knowledge_capability_in_half_brain(self, tmp_path):
        """Both phrasings reach the person's own material in Half Brain; before
        the repair the first found nothing ('tell', 'about' were not in it) and
        the second quoted the unrelated frame passage too."""
        system = System(tmp_path)
        (tmp_path / "knowledge").mkdir(exist_ok=True)
        (tmp_path / "knowledge" / "notes.txt").write_text(DOCUMENT, encoding="utf-8")
        told = system.rebuild().say("tell me about Zorblax")
        assert told.capability == "knowledge" and "1 relevant passage(s) from your own documents" in told.outcome
        quoted = system.say("what is a Zorblax?")
        assert quoted.capability == "knowledge" and quoted.succeeded
        assert "notes.txt, paragraph 1] The Zorblax" in quoted.outcome and "frame" not in quoted.outcome


# =============================================================================
# Capability availability where capabilities are managed
# =============================================================================

class TestAvailabilityInTheControlCenter:
    def test_the_listing_says_what_can_run_here_now(self, tmp_path):
        from src.manager.capability_needs import availability

        system = System(tmp_path)
        listing = system.cc("capabilities list")
        assert "availability is read from this running system now (brain: HALF BRAIN)" in listing
        facts = system.manager.own_skills.capability_facts()
        lines = {line.split("] ", 1)[1].split(" ", 1)[0]: line for line in listing.splitlines() if "] " in line}
        for name in ("arithmetic", "open_conversation", "translate", "knowledge"):
            status, why = availability(name, facts)
            assert f" - {status}" in lines[name]
            if why:
                assert why in lines[name]

    def test_a_switched_off_capability_shows_no_availability(self, tmp_path):
        system = System(tmp_path)
        system.cc("capabilities disable small_talk")
        line = next(l for l in system.cc("capabilities list").splitlines() if l.strip().endswith("small_talk"))
        assert "[disabled" in line

    def test_running_an_artifact_needs_an_installed_browser(self, tmp_path, monkeypatch):
        import src.providers.browser.cdp_browser as cdp
        from src.composition import capability_engines

        runtime = System(tmp_path, artifact_runtime="browser").runtime
        monkeypatch.setattr(cdp, "find_browser_executable", lambda: None)
        assert capability_engines(runtime)["artifact_runtime"] is False
        monkeypatch.setattr(cdp, "find_browser_executable", lambda: "C:/browser.exe")
        assert capability_engines(runtime)["artifact_runtime"] is True
        assert capability_engines(System(tmp_path / "n", artifact_runtime="null").runtime)["artifact_runtime"] is False

    def test_what_can_you_do_says_why_running_an_artifact_is_unavailable(self, tmp_path, monkeypatch):
        import src.providers.browser.cdp_browser as cdp

        monkeypatch.setattr(cdp, "find_browser_executable", lambda: None)
        system = System(tmp_path, artifact_runtime="browser")
        outcome = system.say("what can you do?").outcome
        assert "run artifact: needs an engine that runs what is made" in outcome
