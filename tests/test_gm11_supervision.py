"""GM-11: supervised long-running device tasks - started on a yes, progress
followed on the ecosystem's clock and kept as observations, paused / resumed
/ cancelled through the device's own declared operations on a yes, and a
failure or a stall answered with a proposed recovery that runs only when a
person approves. Survives a restart.

The device is a real local HTTP service running a job whose progress moves
each time it is read. What the job is appears nowhere in src/."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.core.contracts import Task
from src.manager.ecosystem_capabilities import bind_ecosystem, supervised_task_intent
from src.services.supervision.tasks import Supervisor, classify_state, progress_fraction
from tests.gm_support import Device, System, allow_loopback, isolate_owner_state  # noqa: F401


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


def _machine():
    """A job: start -> running; every status read advances 25%; pause/resume;
    cancel; a fault can be injected; retry clears it."""

    def start(device, payload):
        device.state.update(phase="running", progress=0, fault=False)
        return {"accepted": True}

    def status(device, path):
        state = device.state
        if state.get("phase") == "running" and not state.get("fault") and not state.get("frozen"):
            state["progress"] = min(100, state.get("progress", 0) + 25)
            if state["progress"] >= 100:
                state["phase"] = "done"
        if state.get("fault"):
            return {"job": {"phase": "error", "percent": state.get("progress", 0)}, "message": "brush jammed"}
        return {"job": {"phase": state.get("phase", "idle"), "percent": state.get("progress", 0)}}

    def act(phase):
        def handler(device, payload):
            device.state["phase"] = phase
            if phase == "running":
                device.state["fault"] = False
            return {"ok": True}
        return handler

    return Device(get={"/job": status}, post={"/job/start": start, "/job/pause": act("paused"),
                                             "/job/resume": act("running"), "/job/cancel": act("cancelled"),
                                             "/job/retry": act("running")})


DECLARE = ("services rig declare {url} begin_cycle:POST:/job/start:open,job_status:GET:/job:open,"
           "pause_cycle:POST:/job/pause:open,resume_cycle:POST:/job/resume:open,abort_cycle:POST:/job/cancel:open,"
           "retry_cycle:POST:/job/retry:open")


class TestReadingADevice:
    def test_progress_and_state_in_any_shape(self):
        assert progress_fraction("40%") == 0.4 and progress_fraction(0.25) == 0.25 and progress_fraction(75) == 0.75
        assert progress_fraction(None) is None and progress_fraction(True) is None
        assert [classify_state(w) for w in ("Finished", "ERROR", "paused", "aborted", "busy")] == \
            ["completed", "failed", "paused", "failed", "running"]


class TestThroughTheRealSystem:
    def test_started_on_yes_followed_paused_resumed_and_finished(self, tmp_path, allow_loopback):
        rig = _machine()
        try:
            system = System(tmp_path)
            system.cc(DECLARE.format(url=rig.url))
            asked = system.say("begin a cycle on the rig and supervise it, called Panel run, every 30 seconds")
            assert asked.capability == "supervised_task" and "Proceed? (yes/no)" in asked.outcome, asked.outcome
            assert "pause with 'pause_cycle'" in asked.outcome and "recover with 'retry_cycle'" in asked.outcome
            assert "phase" not in rig.state                              # nothing ran before the yes
            started = system.say("yes")
            assert "Started: Panel run on 'rig': running" in started.outcome, started.outcome
            assert rig.state["phase"] == "running"
            report = system.cc("tick")
            assert "Panel run: running 25%" in report, report
            how = system.say("how is Panel run going?")
            assert how.capability == "supervised_task" and "50% done" in how.outcome, how.outcome
            assert system.say("pause Panel run").capability == "supervised_task"
            assert "Done - Panel run on 'rig': paused" in system.say("yes").outcome
            assert rig.state["phase"] == "paused"
            system.say("resume Panel run")
            system.say("yes")
            for _ in range(3):
                Supervisor(system.ecosystem, system.runtime.connections).check(
                    system.ecosystem and Supervisor(system.ecosystem, system.runtime.connections).tasks.get("Panel run"))
            task = Supervisor(system.ecosystem, system.runtime.connections).tasks.get("Panel run")
            assert task.state == "completed" and task.progress == 1.0
            # Kept as observations - its history and conditions work like any reading.
            assert system.ecosystem.observations.latest("Panel run")["state"].value == "completed"
            assert any(e.label == "Panel run finished" for e in system.ecosystem.events.all())
            assert ("supervised_task", True) in system.audit()
        finally:
            rig.close()

    def test_a_failure_proposes_recovery_that_runs_only_when_approved(self, tmp_path, allow_loopback):
        rig = _machine()
        try:
            system = System(tmp_path)
            system.cc(DECLARE.format(url=rig.url))
            out = system.cc("supervise start rig begin_cycle as Panel_run")
            assert out.startswith("Supervising:"), out
            rig.state["fault"] = True
            system.cc("supervise check Panel run")
            events = [e for e in system.ecosystem.events.all() if e.label == "Panel run failed"]
            assert len(events) == 1 and events[0].status == "proposed" and "brush jammed" in events[0].detail
            assert events[0].action["operation"] == "retry_cycle"
            assert rig.state["fault"] is True                           # proposed, never taken
            assert system.cc(f"events approve {events[0].event_id}").startswith("Executed:")
            assert rig.state["fault"] is False
            checked = system.cc("supervise check Panel run")
            assert "running" in checked, checked
            assert ("admin.supervise", True) in system.audit() and ("admin.events", True) in system.audit()
        finally:
            rig.close()

    def test_a_stall_is_noticed_and_the_limit_on_recoveries_holds(self, tmp_path, allow_loopback):
        rig = _machine()
        try:
            system = System(tmp_path)
            system.cc(DECLARE.format(url=rig.url))
            system.cc("supervise start rig begin_cycle stall 1m as Panel_run")
            supervisor = Supervisor(system.ecosystem, system.runtime.connections)
            rig.state["frozen"] = True
            supervisor.check(supervisor.tasks.get("Panel run"))           # the first reading is the baseline
            later = datetime.now(timezone.utc) + timedelta(minutes=2)
            task = supervisor.check(supervisor.tasks.get("Panel run"), later)
            assert task.state == "stalled" and task.recoveries == 1
            stalled = [e for e in system.ecosystem.events.all() if e.label == "Panel run has stalled"]
            assert stalled and stalled[0].status == "proposed"
            from dataclasses import replace

            supervisor.tasks.put(replace(supervisor.tasks.get("Panel run"), recoveries=3, state="running",
                                         progressed_at=datetime.now(timezone.utc).isoformat()))
            task = supervisor.check(supervisor.tasks.get("Panel run"), later + timedelta(minutes=5))
            last = [e for e in system.ecosystem.events.all() if e.label == "Panel run has stalled"][-1]
            assert last.status == "new" and last.action is None and "its limit; it needs a person" in last.detail
        finally:
            rig.close()

    def test_it_survives_a_restart_and_the_tick_carries_on(self, tmp_path, allow_loopback):
        rig = _machine()
        try:
            system = System(tmp_path)
            system.cc(DECLARE.format(url=rig.url))
            system.cc("supervise start rig begin_cycle every 1s as Panel_run")
            system.rebuild()
            assert "Panel run" in system.cc("supervise")
            import time

            time.sleep(1.1)
            assert "Panel run: running 25%" in system.cc("tick")
        finally:
            rig.close()

    def test_a_status_operation_must_only_read(self, tmp_path, allow_loopback):
        rig = _machine()
        try:
            system = System(tmp_path)
            system.cc(DECLARE.format(url=rig.url))
            out = system.cc("supervise start rig begin_cycle status pause_cycle as x")
            assert out.startswith("FAILED") and "changes something" in out, out
        finally:
            rig.close()


class TestTheAskIsRecognisedByItsShape:
    def test_supervising_is_not_a_watch_and_unknown_tasks_are_left_alone(self, tmp_path, allow_loopback):
        rig = _machine()
        try:
            system = System(tmp_path)
            system.cc(DECLARE.format(url=rig.url))
            claims = lambda text: supervised_task_intent(Task(description=text))
            assert claims("begin a cycle on the rig and keep an eye on it")
            assert not claims("keep an eye on the rig every 5 minutes")           # a watch, GM-01
            assert system.say("keep an eye on the rig every 5 minutes").capability == "observation_watch"
            assert not claims("pause the music")
            assert claims("what tasks are running?")
        finally:
            rig.close()
