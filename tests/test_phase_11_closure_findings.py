"""Regression tests for the Phase 11 closure findings repaired on 2026-12-14
(ledger P11W): N1 objective loop, N2 "what can you do?", N3 arithmetic, N4
monitoring, and P11X-05 owner-state locations carried by Settings."""

from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.config.settings import Settings
from src.core.contracts import Task
from tests.gm_support import Device, System, allow_loopback, isolate_owner_state  # noqa: F401


@pytest.fixture
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


# =============================================================================
# N1 - a correct answer is never replaced by an unrelated later step
# =============================================================================

SKY = "explain in one sentence why the sky is blue"
ANSWER = "Rayleigh scattering spreads short wavelengths across the whole dome overhead."
WHOLE_HINT = '{"status":"continue","next_step":"what should be attempted next, or null (only for status=continue)"}'


@pytest.mark.usefixtures("_isolated")
class TestN1TheObjectiveLoopKeepsTheAnswer:
    def test_the_whole_schema_hint_is_an_echo(self):
        from src.manager.brain_prompts import _echoes_the_schema, parse_objective_or_unavailable

        assert _echoes_the_schema("what should be attempted next, or null (only for status=continue)")
        assert _echoes_the_schema("What should be attempted next?")
        assert not _echoes_the_schema("check my connected account: retrieve details for resource_key=res-9f2")
        assert not parse_objective_or_unavailable(WHOLE_HINT).decided

    def test_an_echoed_next_step_is_never_run(self):
        """Exactly what the real local model did on 2026-12-14: the placeholder
        was run as a request, reached the roster report, and replaced the answer."""
        from src.manager.objective_loop import pursue_objective
        from tests.test_agentic_objective_loop import _wired

        _, manager, _, _, provider = _wired(objective_script=[WHOLE_HINT], answer=ANSWER)
        outcome = pursue_objective(manager, Task(description=SKY))
        assert len(outcome.steps) == 1
        assert outcome.result.output == ANSWER

    def test_an_unrelated_later_step_never_replaces_the_answer(self):
        from src.manager.objective_loop import pursue_objective
        from tests.test_agentic_objective_loop import _wired

        _, manager, _, _, _ = _wired(
            objective_script=['{"status":"continue","next_step":"who is on your roster"}', "not valid json"],
            answer=ANSWER,
        )
        outcome = pursue_objective(manager, Task(description=SKY))
        assert len(outcome.steps) == 2                         # the step ran - the loop's contract is unchanged
        assert "specialists" in outcome.steps[1].result.output  # it reached the roster report
        assert outcome.result.output == ANSWER                 # and did not replace the answer

    def test_a_step_that_builds_on_the_first_still_stands(self):
        from src.manager.objective_loop import ObjectiveStep, _fallback_to_latest
        from src.core.contracts import TaskResult

        objective = Task(description="locate the item then get its details")
        first = TaskResult.success(objective, "Alfred", '{"resource_key": "res-9f2"}')
        second_task = Task(description="retrieve details for resource_key=res-9f2")
        second = TaskResult.success(second_task, "Alfred", '{"resource_key": "res-9f2", "detail": "observed"}')
        outcome = _fallback_to_latest(objective, [ObjectiveStep(objective, first), ObjectiveStep(second_task, second)])
        assert outcome.result is second


# =============================================================================
# N2 - "what can you do?" is the registered capabilities, as they stand now
# =============================================================================

def _handler_tools(capability) -> "set[str]":
    import src.manager.capabilities as capabilities_module
    import src.manager.ecosystem_capabilities as ecosystem_module

    constants = {k: v for m in (capabilities_module, ecosystem_module) for k, v in vars(m).items()
                 if k.endswith("_TOOL") and isinstance(v, str)}
    source = inspect.getsource(capability.handle)
    found = set(re.findall(r'permits\("([a-z_0-9]+)"\)', source)) | set(re.findall(r'invoke\(\s*"([a-z_0-9]+)"', source))
    return found | {constants[k] for k in re.findall(r"\b([A-Z_]+_TOOL)\b", source) if k in constants}


@pytest.mark.usefixtures("_isolated")
class TestN2WhatICanDo:
    def test_every_registered_capability_declares_its_needs(self):
        from src.manager.capabilities import MANAGER_CAPABILITIES
        from src.manager.capability_needs import CAPABILITY_NEEDS

        assert set(CAPABILITY_NEEDS) == set(MANAGER_CAPABILITIES)

    def test_declared_tools_cover_what_each_handler_invokes(self, tmp_path):
        from src.manager.capabilities import MANAGER_CAPABILITIES
        from src.manager.capability_needs import CAPABILITY_NEEDS

        for name, capability in MANAGER_CAPABILITIES.items():
            assert _handler_tools(capability) <= set(CAPABILITY_NEEDS[name].tools), name
        installed = set(System(tmp_path).manager.own_skills._tools.names())
        declared = {tool for needs in CAPABILITY_NEEDS.values() for tool in needs.tools}
        assert declared <= installed, declared - installed

    def test_half_brain_answer_names_availability_and_permissions(self, tmp_path):
        turn = System(tmp_path).say("what can you do?")
        out = turn.outcome
        assert turn.capability == "roster_report" and turn.succeeded
        assert "What I can do - 70 capabilities registered, 70 enabled; brain: HALF BRAIN" in out
        assert re.search(r"ready now \(\d+\): .*\barithmetic\b", out)
        assert "open conversation: needs model reasoning (currently HALF BRAIN)" in out
        assert "translate: needs an offline translation engine" in out
        assert "communication: needs a messaging backend - none is implemented yet" in out
        assert "only I hold: " in out and "deployment" in out.split("only I hold: ", 1)[1]
        assert "handles directly" in out                       # the identity lines are kept

    def test_a_switched_off_capability_is_said_to_be_off(self, tmp_path):
        system = System(tmp_path)
        system.cc("capabilities disable translate")
        out = system.say("what can you do?").outcome
        assert "switched off by you (1): translate" in out

    def test_a_verified_model_and_an_installed_engine_change_the_answer(self):
        from src.manager.capabilities import MANAGER_CAPABILITIES
        from src.manager.capability_needs import SystemFacts, availability, describe_what_i_can_do

        half = SystemFacts(permits=lambda tool: True, mode="HALF BRAIN", engines={})
        local = SystemFacts(permits=lambda tool: True, mode="LOCAL MODEL", has_model=True, engines={})
        assert availability("open_conversation", half)[0] == "unavailable"
        assert availability("open_conversation", local)[0] == "ready"
        assert availability("knowledge", half)[0] == "deeper"
        assert availability("translate", SystemFacts(permits=lambda t: True, translation=True))[0] == "ready"
        assert availability("live_information", SystemFacts(permits=lambda t: True, has_model=True,
                                                            engines={"live_information": False}))[0] == "unavailable"
        assert availability("create_3d_model", SystemFacts(permits=lambda t: False))[0] == "unavailable"
        unknown = SystemFacts(permits=lambda t: True, engines=None)
        assert availability("media_production", unknown) == ("unknown",
                                                             availability("media_production", unknown)[1])
        assert "brain: LOCAL MODEL" in describe_what_i_can_do(MANAGER_CAPABILITIES, local)[0]

    def test_the_engines_are_read_from_the_live_runtime(self, tmp_path):
        from src.composition import capability_engines

        engines = capability_engines(System(tmp_path).runtime)
        assert set(engines) == {"live_information", "media", "transcription", "communication", "speakers", "connection",
                                "artifact_runtime"}
        assert engines["communication"] is False and engines["connection"] is False


# =============================================================================
# N3 - basic arithmetic, exactly, with no model
# =============================================================================

@pytest.mark.usefixtures("_isolated")
class TestN3Arithmetic:
    @pytest.mark.parametrize("asked, answer", [
        ("what is 17 times 23?", "17 x 23 = 391"),
        ("what is 17*23", "17 x 23 = 391"),
        ("(12 + 8) * 3", "(12 + 8) x 3 = 60"),
        ("calculate 15% of 80", "(15 / 100) x 80 = 12"),
        ("what is the square root of 144?", "sqrt(144) = 12"),
        ("2 to the power of 10", "2 ^ 10 = 1024"),
        ("what is 1/3?", "1 / 3 = about 0.333333333333 (exactly 1/3)"),
        ("7 x 8", "7 x 8 = 56"),
        ("1,000,000 / 4", "1000000 / 4 = 250000"),
        ("whats 2.5 + 0.1", "2.5 + 0.1 = 2.6"),
        ("what is 7 minus 10", "7 - 10 = -3"),
        ("3 squared plus 4 squared", "3 ^ 2 + 4 ^ 2 = 25"),
        ("can you tell me what 144 divided by 12 is?", "144 / 12 = 12"),
        ("square root of 2", "sqrt(2) = about 1.41421356237"),
    ])
    def test_worked_out_exactly(self, asked, answer):
        from src.manager.arithmetic import work_out

        assert work_out(asked).text == answer

    @pytest.mark.parametrize("asked, reason", [
        ("what is 10 divided by 0", "dividing by zero"),
        ("what is 2 ** 5000", "exponent above 1000"),
        ("square root of -4", "no real square root"),
        ("99999999999999999999 ** 999", "too large"),
    ])
    def test_impossible_or_runaway_is_refused_plainly(self, asked, reason):
        from src.manager.arithmetic import ArithmeticError_, work_out

        with pytest.raises(ArithmeticError_, match=reason):
            work_out(asked)

    @pytest.mark.parametrize("text", [
        "clip this video from 9-4", "what is 5", "what is 5 days after March 3", "how many days until christmas",
        "on 2026-09-14", "remind me at 5 to 6", "tell me when the kiln goes above 900", "__import__(1) + 1",
        "what is 3 + 4 people", "open('x').read() + 1", "().__class__ + 1",
    ])
    def test_anything_else_is_not_arithmetic(self, text):
        from src.manager.arithmetic import is_arithmetic

        assert not is_arithmetic(text)

    def test_answers_are_plain_ascii(self):
        from src.manager.arithmetic import work_out

        for asked in ("17 times 23", "square root of 2", "10 / 4", "2 ^ 3"):
            assert work_out(asked).text.isascii()

    def test_half_brain_answers_through_the_real_door(self, tmp_path):
        system = System(tmp_path)
        turn = system.say("what is 17 times 23?")
        assert turn.capability == "arithmetic" and turn.succeeded and turn.outcome == "17 x 23 = 391"
        assert turn.brain_mode == "HALF BRAIN"
        refused = system.say("what is 10 divided by 0?")
        assert refused.capability == "arithmetic" and not refused.succeeded
        assert "dividing by zero has no answer" in refused.outcome


# =============================================================================
# N4 - monitored and not monitored are told apart
# =============================================================================

def _thermometer():
    return Device(get={"/reading": lambda d, p: {"temp_c": d.state.get("temp_c", 20)}})


@pytest.mark.usefixtures("_isolated")
class TestN4Monitoring:
    def test_a_condition_on_something_not_monitored_says_so(self, tmp_path):
        turn = System(tmp_path).say("tell me when the kiln goes above 900")
        assert turn.capability == "condition_watch" and not turn.succeeded
        assert "I'm not monitoring anything called 'kiln'" in turn.outcome
        assert "no watch and no condition is set" in turn.outcome

    def test_asking_about_something_not_monitored(self, tmp_path):
        turn = System(tmp_path).say("are you monitoring the kiln?")
        assert turn.capability == "condition_watch" and turn.succeeded
        assert turn.outcome.startswith("No - I'm not monitoring anything called 'kiln'.")

    def test_what_is_monitored_and_what_is_not(self, tmp_path, allow_loopback):
        device = _thermometer()
        try:
            system = System(tmp_path)
            system.cc(f"services thermometer declare {device.url} reading:GET:/reading:open")
            assert system.cc("observe thermometer reading every 30s").startswith("Watching:")
            set_up = system.say("tell me when the thermometer goes above 25")
            assert set_up.outcome.startswith("Condition set:"), set_up.outcome
            yes = system.say("are you monitoring the thermometer?")
            assert yes.outcome.startswith("Yes - I'm watching it:") and "conditions on it:" in yes.outcome
            passive = system.say("is the thermometer being watched?")
            assert passive.outcome.startswith("Yes -")
            listing = system.say("what are you monitoring?")
            assert listing.capability == "condition_watch"
            assert "watching:" in listing.outcome and "conditions:" in listing.outcome
            no = system.say("are you monitoring the kiln?")
            assert no.outcome.startswith("No - I'm not monitoring anything called 'kiln'.")
            assert "thermometer" in no.outcome                  # and says what is monitored instead
            unknown = system.say("tell me when the kiln goes above 900")
            assert "not monitoring anything called 'kiln'" in unknown.outcome and "thermometer" in unknown.outcome
            assert system.audit().count(("condition_watch", True)) == 1   # only the real condition was an action
        finally:
            device.close()

    @pytest.mark.parametrize("text", ["tell me when it is 5pm", "remind me when I get home",
                                      "are you watching the game tonight?", "tell me when it is over"])
    def test_other_requests_are_left_alone(self, text):
        from src.manager.ecosystem_capabilities import condition_watch_intent

        assert not condition_watch_intent(Task(description=text))


# =============================================================================
# P11X-05 - owner-state locations carried by Settings
# =============================================================================

OWNERS = {
    "governed_config_path": ("src.services.evolution.governed_config", "DEFAULT_CONFIG_PATH"),
    "evolution_ledger_path": ("src.services.evolution.ledger_store", "DEFAULT_LEDGER_PATH"),
    "accounts_path": ("src.services.credentials.account_store_file", "DEFAULT_ACCOUNTS_PATH"),
    "services_path": ("src.services.connections.service_registry", "DEFAULT_SERVICES_PATH"),
    "sites_path": ("src.services.connections.site_registry", "DEFAULT_SITES_PATH"),
    "action_log_path": ("src.services.audit.action_log", "DEFAULT_ACTION_LOG_PATH"),
    "sessions_dir": ("src.services.sessions.store", "DEFAULT_SESSIONS_DIR"),
    "evolution_staging_dir": ("src.services.evolution.ecosystem_evolution", "DEFAULT_STAGING_DIR"),
    "evolution_backups_dir": ("src.services.evolution.ecosystem_evolution", "DEFAULT_BACKUPS_DIR"),
    "tls_dir": ("scripts.dev_tls", "DEFAULT_TLS_DIR"),
}


class TestP11X05OwnerStateOnSettings:
    def test_the_defaults_are_exactly_where_persistence_already_is(self):
        """Existing installations find their data where it always was: each
        Settings default is the owning module's own built-in location."""
        import importlib

        from src.config.owner_state import OWNER_STATE_BINDINGS

        import ast

        assert set(OWNERS) == set(OWNER_STATE_BINDINGS)
        for field_name, (module_name, attribute) in OWNERS.items():
            # The module's declared default, read from its source: the suite
            # itself redirects some of these at run time (sessions, conftest).
            source = Path(importlib.import_module(module_name).__file__).read_text(encoding="utf-8")
            declared = next(node.value for node in ast.parse(source).body if isinstance(node, ast.Assign)
                            and any(getattr(t, "id", None) == attribute for t in node.targets))
            built_in = eval(compile(ast.Expression(declared), module_name, "eval"), {"Path": Path})  # noqa: S307
            assert Path(getattr(Settings(), field_name)) == Path(built_in), field_name

    def test_default_settings_bind_nothing(self):
        from src.config.owner_state import bind_owner_state, snapshot

        before = snapshot()
        assert bind_owner_state(Settings()) == {}
        assert snapshot() == before

    def test_a_settings_location_reaches_every_holder(self, tmp_path):
        import scripts.control_center as control_center_module
        import scripts.serve_ui as serve_ui_module
        import src.services.audit.action_log as action_log_module
        import src.services.credentials.account_store_file as accounts_module
        from src.config.owner_state import bind_owner_state

        bound = bind_owner_state(Settings(accounts_path=str(tmp_path / "a.json"),
                                          action_log_path=str(tmp_path / "log.json")))
        assert set(bound) == {"accounts_path", "action_log_path"}
        assert accounts_module.DEFAULT_ACCOUNTS_PATH == control_center_module.DEFAULT_ACCOUNTS_PATH == tmp_path / "a.json"
        assert action_log_module.DEFAULT_ACTION_LOG_PATH == serve_ui_module.DEFAULT_ACTION_LOG_PATH == tmp_path / "log.json"

    def test_locations_are_read_when_called_not_at_import(self, tmp_path):
        from src.config.owner_state import bind_owner_state
        from src.services.audit.action_log import ActionLogEntry, load_action_log, record_action

        bind_owner_state(Settings(action_log_path=str(tmp_path / "log.json")))
        record_action(ActionLogEntry(timestamp="2026-12-14T00:00:00+00:00", actor="probe",
                                     capability="connected_action", succeeded=True))
        assert (tmp_path / "log.json").exists()
        assert [e.actor for e in load_action_log()] == ["probe"]

    def test_a_system_built_from_settings_alone_keeps_every_write_there(self, tmp_path, monkeypatch):
        """No module patched: Settings is the whole isolation. Writes land in
        the Settings locations (and the conftest guard would fail the test on
        any write into the real data/)."""
        import scripts.control_center as control_center_module

        state = tmp_path / "owner"
        values = {name: str(state / Path(getattr(Settings(), name)).relative_to("data"))
                  for name in OWNERS if name != "tls_dir"}
        system = control_center_module.build(Settings.from_env(
            env={}, memory="ephemeral", profile_path=str(tmp_path / "USER.md"), ecosystem_dir=str(tmp_path / "eco"),
            artifacts_dir=str(tmp_path / "artifacts"), memory_dir=str(tmp_path / "memory"),
            access_path=str(tmp_path / "access.json"), **values))
        runtime, manager, channel, conversation = system
        centre = control_center_module._governed_control_center(runtime, manager)
        out = control_center_module.run_command(centre, "capabilities disable translate", 100, channel, conversation,
                                                action_log_path=control_center_module.DEFAULT_ACTION_LOG_PATH)
        assert "translate" in out
        assert (state / "evolution" / "config.json").exists()
        assert (state / "audit" / "action_log.json").exists()
        saved = json.loads((state / "evolution" / "config.json").read_text(encoding="utf-8"))
        assert "translate" in json.dumps(saved)

    def test_a_script_started_as_main_is_bound_too(self, tmp_path, monkeypatch):
        """`python scripts/serve_ui.py` keeps its globals in __main__, not in
        scripts.serve_ui - found at runtime: the served page's action log
        stayed in data/ while every other location moved."""
        import sys
        import types

        from src.config.owner_state import bind_owner_state, restore, snapshot

        repo = Path(__file__).resolve().parent.parent
        running = types.ModuleType("__main__")
        running.__file__ = str(repo / "scripts" / "serve_ui.py")
        running.DEFAULT_ACTION_LOG_PATH = Path("data") / "audit" / "action_log.json"
        monkeypatch.setitem(sys.modules, "__main__", running)
        before = snapshot()
        bind_owner_state(Settings(action_log_path=str(tmp_path / "log.json")))
        assert running.DEFAULT_ACTION_LOG_PATH == tmp_path / "log.json"
        restore(before)
        assert running.DEFAULT_ACTION_LOG_PATH == Path("data") / "audit" / "action_log.json"

    def test_snapshot_and_restore_round_trip(self, tmp_path):
        from src.config.owner_state import bind_owner_state, restore, snapshot

        before = snapshot()
        bind_owner_state(Settings(services_path=str(tmp_path / "s.json"), sites_path=str(tmp_path / "t.json")))
        assert snapshot() != before
        restore(before)
        assert snapshot() == before

    def test_a_fresh_location_is_an_empty_installation_not_an_error(self, tmp_path):
        from src.config.owner_state import bind_owner_state
        from src.services.connections.service_registry import load_service_registry
        from src.services.credentials.account_store_file import load_credential_store
        from src.services.evolution.governed_config import load_governed_config

        bind_owner_state(Settings(services_path=str(tmp_path / "none" / "s.json"),
                                  accounts_path=str(tmp_path / "none" / "a.json"),
                                  governed_config_path=str(tmp_path / "none" / "c.json")))
        assert load_service_registry() == {}
        assert dict(load_governed_config().values) == {}
        assert load_credential_store() is not None
        assert not (tmp_path / "none").exists()                 # reading a fresh location writes nothing
