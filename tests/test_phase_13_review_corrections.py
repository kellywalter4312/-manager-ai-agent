"""Phase 13, second milestone - the pre-merge review's findings, each reproduced
and held closed (ledger P13-M2, "Review corrections").

    R1  a file named by path is opened, for anyone but the owner, only as an
        artifact they may read - on all four routes, whatever the spelling
    R2  deferred work keeps its initiator and runs as them, re-checked every
        run, never as the owner in their place
    R3  no grant reaches a resource another person owns - not even "*"
    R4  one person's live interpretation never appears on another's page
    R5  a member's snapshot and page carry nothing about the owner's equipment
    R6  a valid connection grant reaches the connection's tool, operation by
        operation
    R7  a member's yes executes their own pending action under the authority it
        was raised under - and never anyone else's
    G1  the owner sees what exists and whose, never its contents

Synthetic people, files and devices (a real local HTTP device, the real
system, the real served page); nothing touches real credentials."""

from __future__ import annotations

import base64
import io
import json
import threading

import pytest

from tests.gm_support import Device, System, allow_loopback  # noqa: F401
from tests.test_phase_13_people import _Client

CODE = ("access_code",)


def _as(person, authority):
    from src.services.people import acting_as

    return acting_as(person, authority=authority, methods=CODE, via="test")


def _png(colour=(200, 30, 30)) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), colour).save(buffer, format="PNG")
    return buffer.getvalue()


def _system(tmp_path, **overrides):
    system = System(tmp_path, **overrides)
    system.runtime.authority.people.add("ada", "Ada")
    return system, system.runtime.authority


def _hers(system, authority, filename, data, media_type):
    from src.services.artifacts.ingestion import ingest_supplied_file

    with _as("ada", authority):
        artifact, _ = ingest_supplied_file(system.runtime.artifacts, owner_agent="Alfred", filename=filename,
                                           data=data, source="test", media_type=media_type)
    return artifact, next(iter(artifact.latest.renditions.values()))


def _outside(tmp_path, name="holiday.png", data=None):
    folder = tmp_path / "owners_private_pictures"
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_bytes(data if data is not None else _png())
    return path


# =============================================================================
# R1 - named files
# =============================================================================

class TestNamedFilesAreArtifactsOnly:
    def test_the_helper_resolves_every_spelling_to_one_real_file(self, tmp_path):
        from src.services.artifacts.named_files import NamedFileRefused, authorise_named_file

        system, authority = _system(tmp_path)
        _artifact, mine = _hers(system, authority, "mine.png", _png(), "image/png")
        outside = _outside(tmp_path)
        store = system.runtime.artifacts
        with _as("ada", authority):
            assert authorise_named_file(mine, store).read_bytes() == _png()
            for spelling in (str(mine).upper(), str(mine).replace("\\", "/"),
                             str(tmp_path / "artifacts" / ".." / "artifacts" / str(mine)[len(str(tmp_path / "artifacts")) + 1:])):
                assert authorise_named_file(spelling, store).is_file(), spelling
            for spelling in (outside, str(outside).upper(), tmp_path / "artifacts" / ".." / "owners_private_pictures" / "holiday.png",
                             tmp_path / "nothing-here.png"):
                with pytest.raises(NamedFileRefused) as refused:
                    authorise_named_file(spelling, store)
                assert "yours or that you've been given" in str(refused.value)    # one answer, exists or not
            with pytest.raises(NamedFileRefused):
                authorise_named_file(mine, None)                                   # no store: nothing named opens
        assert authorise_named_file(outside, store) == outside                     # the owner's own machine

    def test_image_authenticity(self, tmp_path):
        from src.services.authority import Scope

        system, authority = _system(tmp_path)
        authority.grants.grant("ada", Scope("capability", "image_authenticity"))
        _artifact, mine = _hers(system, authority, "mine.png", _png(), "image/png")
        outside = _outside(tmp_path)
        with _as("ada", authority):
            refused = system.say(f"is {outside.as_posix()} edited or AI generated?").outcome
            assert "yours or that you've been given" in refused and "8x8" not in refused
            assert "8x8" in system.say(f"is {mine} edited or AI generated?").outcome     # her own still opens
        assert "8x8" in system.say(f"is {outside.as_posix()} edited or AI generated?").outcome   # the owner, as ever

    def test_image_analysis(self, tmp_path):
        from src.core.contracts import Task
        from src.manager.capabilities import CapabilityRequest, image_analysis

        system, authority = _system(tmp_path)
        _artifact, mine = _hers(system, authority, "mine.png", _png(), "image/png")
        outside = _outside(tmp_path)
        seen = []
        skills = system.manager.own_skills

        def ask(path):
            request = CapabilityRequest(task=Task(description=f"what is in {path}?"), identity=skills._identity,
                                        roster=lambda: (), own_name=skills.name, own_capabilities=(),
                                        analyze_image=lambda data, prompt: seen.append(len(data)),
                                        artifacts=system.runtime.artifacts)
            return image_analysis(request)

        with _as("ada", authority):
            refused = ask(outside.as_posix())
            assert "yours or that you've been given" in refused.error and seen == []   # never read
            ask(mine)
        assert seen == [len(_png())]

    def _media(self, system, authority, operation, content):
        from src.services.authority import Scope

        authority.grants.grant("ada", Scope("tool", "media_production"))
        with _as("ada", authority):
            return system.manager.own_skills.tools.invoke("media_production",
                                                          {"operation": operation, "content": content})

    def test_clipping(self, tmp_path):
        system, authority = _system(tmp_path)
        outside = _outside(tmp_path, "family.mp4", b"\x00\x00\x00\x18ftypmp42not-really-a-video")
        refused = self._media(system, authority, "clip", f"{outside}\n0-1")
        assert not refused.ok and "NamedFileRefused" in refused.error
        _artifact, mine = _hers(system, authority, "mine.mp4", b"\x00\x00\x00\x18ftypmp42not-really-a-video", "video/mp4")
        attempted = self._media(system, authority, "clip", f"{mine}\n0-1")
        assert "NamedFileRefused" not in attempted.error                           # hers: reached the clipper

    def test_transcription_and_media_translation(self, tmp_path):
        system, authority = _system(tmp_path)
        outside = _outside(tmp_path, "call.wav", b"RIFF\x00\x00\x00\x00WAVEfmt ")
        refused = self._media(system, authority, "transcribe", str(outside))
        assert not refused.ok and "NamedFileRefused" in refused.error
        _artifact, mine = _hers(system, authority, "mine.wav", b"RIFF\x00\x00\x00\x00WAVEfmt ", "audio/wav")
        assert "NamedFileRefused" not in self._media(system, authority, "transcribe", str(mine)).error

    def test_perception(self, tmp_path):
        from src.services.authority import Scope

        system, authority = _system(tmp_path)
        authority.grants.grant("ada", Scope("tool", "perception"))
        outside = _outside(tmp_path)
        _artifact, mine = _hers(system, authority, "mine.png", _png(), "image/png")
        tools = system.manager.own_skills.tools
        with _as("ada", authority):
            refused = tools.invoke("perception", {"operation": "analyze", "content": json.dumps({"path": str(outside)})})
            assert not refused.ok and "yours or that you've been given" in refused.error
            reached = tools.invoke("perception", {"operation": "analyze", "content": json.dumps({"path": str(mine)})})
            assert "yours or that you've been given" not in (reached.error or "")


# =============================================================================
# R2 - deferred work runs as whoever set it going
# =============================================================================

def _proofer(tmp_path):
    device = Device(get={"/status": lambda d, p: {"cabinet": {"temp_c": 27.5}}},
                    post={"/set": lambda d, p: {"ok": True}})
    system, authority = _system(tmp_path)
    system.cc(f"services proofer declare {device.url} status:GET:/status:open,set_temp:POST:/set:open:target:body:required")
    system.rebuild()
    return device, system, system.runtime.authority


def _authority_rows(system, person="ada"):
    from src.services.audit.action_log import load_action_log

    return [(e.capability, e.succeeded) for e in load_action_log(system.settings.action_log_path)
            if e.actor == "authority" and e.person == person]


class TestDeferredWorkKeepsItsInitiator:
    def test_a_watch_runs_as_its_member_until_the_grant_ends(self, tmp_path, allow_loopback):
        from src.services.authority import Scope

        device, system, authority = _proofer(tmp_path)
        try:
            authority.grants.grant("ada", Scope("capability", "observation_watch"))
            with _as("ada", authority):
                refused = system.say("keep an eye on the proofer every 10 seconds").outcome
            assert "connection 'proofer'" in refused and system.ecosystem.watches.all() == []
            grant = authority.grants.grant("ada", Scope("connection", "proofer"), ("status",))
            with _as("ada", authority):
                assert "Watching" in system.say("keep an eye on the proofer every 10 seconds").outcome
            (watch,) = system.ecosystem.watches.all()
            assert watch.initiator["person"] == "ada" and watch.initiator["methods"] == ["access_code"]
            stored = json.loads((tmp_path / "ecosystem" / "watches.json").read_text())
            assert stored["watches"][0]["initiator"]["person"] == "ada"

            before = len(device.calls)
            assert "ok" in system.cc("observe sample")                         # the tick's own path, no person around
            assert len(device.calls) == before + 1
            assert ("connection:proofer status [grant]", True) in _authority_rows(system)

            authority.grants.revoke(grant.grant_id)
            before = len(device.calls)
            sampled = system.cc("observe sample")
            assert len(device.calls) == before and "was revoked" in sampled     # never the owner in her place
            system.rebuild()                                                    # a restart keeps whose it is
            assert system.ecosystem.watches.all()[0].initiator["person"] == "ada"
            assert len(device.calls) == before and "revoked" in system.cc("observe sample")
        finally:
            device.close()

    def test_the_tick_itself_runs_a_members_watch_as_her(self, tmp_path, allow_loopback):
        from datetime import datetime, timedelta, timezone

        from src.services.authority import Scope
        from src.services.automation.tick import run_ecosystem_tick

        device, system, authority = _proofer(tmp_path)
        try:
            authority.grants.grant("ada", Scope("capability", "observation_watch"))
            grant = authority.grants.grant("ada", Scope("connection", "proofer"), ("status",))
            with _as("ada", authority):
                system.say("keep an eye on the proofer every 10 seconds")
            authority.people.revoke("ada")
            before = len(device.calls)
            run_ecosystem_tick(system.ecosystem, system.runtime.connections,
                               now=datetime.now(timezone.utc) + timedelta(minutes=5))
            assert len(device.calls) == before                                  # revoked person: no read at all
            assert grant.grant_id
        finally:
            device.close()

    def test_a_member_cannot_touch_deferred_work_someone_else_set_going(self, tmp_path, allow_loopback):
        from src.services.authority import Scope
        from src.services.authority.initiator import NotYours

        device, system, authority = _proofer(tmp_path)
        try:
            assert system.cc("observe proofer status every 5s as proofing cabinet").startswith("Watching:")
            (owners,) = system.ecosystem.watches.all()
            authority.grants.grant("ada", Scope("capability", "observation_watch"))
            authority.grants.grant("ada", Scope("connection", "proofer"), ("status",))
            with _as("ada", authority):
                for attempt in (lambda: system.ecosystem.watches.remove(owners.watch_id),
                                lambda: system.ecosystem.watches.set_enabled(owners.watch_id, False),
                                lambda: system.ecosystem.watches.declare(owners)):
                    with pytest.raises(NotYours):
                        attempt()
                system.say("stop watching the proofer")
            assert system.ecosystem.watches.get(owners.watch_id).enabled             # untouched
        finally:
            device.close()

    def test_a_supervised_task_is_checked_as_whoever_started_it(self, tmp_path, allow_loopback):
        from src.services.authority import Scope
        from src.services.authority.initiator import NotYours
        from src.services.supervision.tasks import SupervisedTask, Supervisor, TaskRegistry, supervision_step

        device, system, authority = _proofer(tmp_path)
        try:
            grant = authority.grants.grant("ada", Scope("connection", "proofer"), ("status", "set_temp"))
            task = SupervisedTask(task_id="t1", title="Proof dough", connection="proofer",
                                  start={"operation": "set_temp", "params": {"target": "30"}},
                                  status={"operation": "status"}, check_seconds=1)
            supervisor = Supervisor(system.ecosystem, system.runtime.connections)
            with _as("ada", authority):
                started, result = supervisor.start(task, by="Alfred")
            assert result.ok and started.initiator["person"] == "ada"
            tasks = TaskRegistry(system.ecosystem.root)
            assert tasks.get("t1").initiator["person"] == "ada"
            from datetime import datetime, timedelta, timezone

            later = datetime.now(timezone.utc) + timedelta(minutes=1)
            before = len(device.calls)
            supervision_step(system.ecosystem, system.runtime.connections, later)
            assert len(device.calls) == before + 1                               # checked, as Ada
            authority.grants.revoke(grant.grant_id)
            before = len(device.calls)
            supervision_step(system.ecosystem, system.runtime.connections, later + timedelta(minutes=1))
            assert len(device.calls) == before                                   # revoked: no read
            assert "revoked" in json.dumps(tasks.get("t1").history)
            authority.people.add("bob", "Bob")
            with _as("bob", authority):
                with pytest.raises(NotYours):
                    supervisor.control("t1", "cancel", by="Alfred")
        finally:
            device.close()

    def test_what_cannot_carry_its_initiator_is_the_owners_alone_for_now(self, tmp_path):
        import src.manager.capabilities as capabilities
        from src.services.authority import GrantError, Scope, capability_refusal

        authority = _system(tmp_path)[1]
        for name in ("condition_watch", "spatial_interaction"):
            capability = next(v for v in vars(capabilities).values()
                              if isinstance(v, capabilities.ManagerCapability) and v.name == name)
            assert capability.person_access == "administrative" and "R2" in capability.person_access_reason
            authority.grants.grant("ada", Scope("capability", name))
            with _as("ada", authority):
                assert capability_refusal(capability) == "That is for the installation's owner to do."
            with pytest.raises(GrantError):
                authority.grants.grant("ada", Scope("admin", name), ("manage",))


# =============================================================================
# R3 - no grant reaches another person's own resource
# =============================================================================

class TestOnePersonsOwnIsNeverGrantedToAnother:
    def test_cross_person_grants_and_wildcards(self, tmp_path):
        from src.services.authority import Scope

        system, authority = _system(tmp_path)
        authority.people.add("bob", "Bob")
        diary, _path = _hers(system, authority, "diary.txt", b"Ada's diary", "text/plain")
        plan = system.runtime.artifacts.create(artifact_id="plan", type="document", owner_agent="Alfred",
                                               title="Plan", content_path="p.json")
        refused = system.cc(f"people grant bob artifact:{diary.artifact_id} read")
        assert refused.startswith("nothing granted:") and "ada's own" in refused
        assert system.cc("people grant bob artifact:no-such-id read").startswith("nothing granted: there is no artifact")
        # even a grant record that reached the file by another route opens nothing
        authority.grants.grant("bob", Scope("artifact", diary.artifact_id), ("read", "write"))
        wildcard = system.cc("people grant bob artifact:* read")
        assert wildcard.startswith("Granted:") and "your own artifacts only" in wildcard
        with _as("bob", authority):
            assert system.runtime.artifacts.get(diary.artifact_id) is None
            assert [a.artifact_id for a in system.runtime.artifacts.all()] == [plan.artifact_id]
            assert "theirs to share" in authority.decide("bob", Scope("artifact", diary.artifact_id), "read",
                                                         methods=CODE, resource_owner="ada").reason
        with _as("ada", authority):
            assert system.runtime.artifacts.get(diary.artifact_id) is not None            # still hers
        assert system.runtime.artifacts.get(diary.artifact_id) is None                     # and not the owner's


# =============================================================================
# R6 / R7 - connections through conversation, and a member's own yes
# =============================================================================

def _lamp(tmp_path):
    state = {"on": True}
    lamp = Device(get={"/state": lambda d, p: {"on": state["on"]}},
                  post={"/off": lambda d, p: state.update(on=False) or {"ok": True},
                        "/on": lambda d, p: state.update(on=True) or {"ok": True}})
    system, authority = _system(tmp_path)
    system.cc(f"services lamp declare {lamp.url} turn_off:POST:/off:open,turn_on:POST:/on:open,state:GET:/state:open")
    system.rebuild()
    return lamp, state, system, system.runtime.authority


class TestConnectionsThroughConversation:
    def test_a_connection_grant_reaches_its_tool_operation_by_operation(self, tmp_path, allow_loopback):
        from src.services.authority import Scope

        lamp, state, system, authority = _lamp(tmp_path)
        try:
            with _as("ada", authority):
                assert "connection 'lamp'" in system.say("lamp: state").outcome          # no grant: the connection refuses
            grant = authority.grants.grant("ada", Scope("connection", "lamp"), ("state",))
            with _as("ada", authority):
                assert '"on": true' in system.say("lamp: state").outcome
                turn = system.say("turn the lamp off")
                assert not turn.awaiting_confirmation and "connection 'lamp'" in turn.outcome and state["on"]
            system.rebuild()                                                             # grants outlive a restart
            authority = system.runtime.authority
            with _as("ada", authority):
                assert '"on": true' in system.say("lamp: state").outcome
            authority.grants.revoke(grant.grant_id)
            with _as("ada", authority):
                assert "was revoked" in system.say("lamp: state").outcome
        finally:
            lamp.close()


class TestAMembersOwnYes:
    def test_her_yes_runs_her_action_and_nobody_elses(self, tmp_path, allow_loopback):
        from src.services.authority import Scope

        lamp, state, system, authority = _lamp(tmp_path)
        try:
            authority.grants.grant("ada", Scope("connection", "lamp"), ("turn_off", "turn_on"))
            assert system.say("turn the lamp off").awaiting_confirmation                 # the owner's pending act
            with _as("ada", authority):
                system.say("yes")
                assert state["on"]                                                       # her yes is not his
                assert system.say("turn the lamp off").awaiting_confirmation             # her own
            assert state["on"]
            system.say("no")                                                             # the owner declines his
            assert state["on"]
            with _as("ada", authority):
                system.say("yes")                                                        # she confirms hers
            assert state["on"] is False
        finally:
            lamp.close()

    def test_a_yes_cannot_outlive_or_widen_the_authority_it_was_raised_under(self, tmp_path, allow_loopback):
        from src.services.authority import Scope

        lamp, state, system, authority = _lamp(tmp_path)
        try:
            grant = authority.grants.grant("ada", Scope("connection", "lamp"), ("turn_off",))
            with _as("ada", authority):
                assert system.say("turn the lamp off").awaiting_confirmation
                authority.grants.revoke(grant.grant_id)
                assert "was revoked" in system.say("yes").outcome
                assert state["on"]
                assert not system.say("yes").awaiting_confirmation                       # gone, not reusable
            assert state["on"]
        finally:
            lamp.close()

    def test_an_approved_use_carries_to_its_yes_and_no_further(self, tmp_path, allow_loopback):
        from src.services.authority import Scope

        lamp, state, system, authority = _lamp(tmp_path)
        try:
            authority.grants.grant("ada", Scope("connection", "lamp"), ("turn_off", "turn_on"))
            authority.grants.grant("ada", Scope("capability", "communication"), requires_approval=True)
            from src.services.authority.gates import capability_authority, running_approval
            import src.manager.capabilities as capabilities

            communication = next(v for v in vars(capabilities).values()
                                 if isinstance(v, capabilities.ManagerCapability) and v.name == "communication")
            with _as("ada", authority):
                with capability_authority(communication) as first:
                    assert first.basis == "approval"
                authority.approvals.approve(first.approval_id)
                with capability_authority(communication) as used:
                    assert used.basis == "approved" and running_approval() == first.approval_id
                with capability_authority(communication, continuing_approval=True) as yes:
                    assert yes.basis == "approved"                                       # its own yes: no second approval
                with capability_authority(communication) as next_use:
                    assert next_use.basis == "approval"                                  # the next use asks again
        finally:
            lamp.close()


# =============================================================================
# G1 - the owner's inventory: metadata, never contents
# =============================================================================

class TestTheOwnersInventory:
    def test_what_exists_and_whose_never_what_it_says(self, tmp_path):
        system, authority = _system(tmp_path)
        diary, _path = _hers(system, authority, "my-secret-diary.txt", b"the contents nobody else reads", "text/plain")
        listing = system.cc("people resources")
        assert diary.artifact_id in listing and "owner ada" in listing and "active" in listing
        assert "my-secret-diary" not in listing and "contents nobody" not in listing
        assert "bytes" in listing and "memory record(s)" in listing
        assert system.cc("people resources ada").count(diary.artifact_id) == 1
        system.cc("people revoke ada")
        held = system.cc("people resources ada")
        assert "held - ada was revoked" in held and diary.artifact_id in held
        system.rebuild()
        assert "held - ada was revoked" in system.cc("people resources")
        assert system.runtime.artifacts.get(diary.artifact_id) is None                  # metadata, not access
        assert ("governance.inventory", True) in system.audit() or any(
            "governance.inventory" in c for c, _ in system.audit())

    def test_only_the_owner_sees_it(self, tmp_path):
        from src.services.people import acting_as

        system, _authority = _system(tmp_path)
        with acting_as("ada"):
            assert system.cc("people resources") == "only the installation's owner manages people"


# =============================================================================
# R4 / R5 - the served page: snapshot API and the page itself
# =============================================================================

@pytest.fixture
def served(tmp_path, monkeypatch, allow_loopback):
    import scripts.serve_ui as serve_ui

    device = Device(get={"/status": lambda d, p: {"t": 1}})
    monkeypatch.setattr(serve_ui, "DEFAULT_ACTION_LOG_PATH", tmp_path / "served_action_log.json")
    system = System(tmp_path)
    system.cc(f"services proofer declare {device.url} status:GET:/status:open")
    live = serve_ui.build_live_system(system.settings)
    gate, owner_code = serve_ui.build_door_gate(system.settings, host="127.0.0.1", port=0)
    server = serve_ui.LiveServer(("127.0.0.1", 0), live, serve_ui.guarded_handler(gate))
    port = server.server_address[1]
    gate.allowed_hosts = serve_ui.host_names_for("127.0.0.1", port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = _Client(port)
    origin = f"http://127.0.0.1:{port}"

    def sign_in(code):
        status, headers, body = client("POST", "/session", {"code": code}, {"Content-Type": "application/json", "Origin": origin})
        assert status == 200, body
        return {"Content-Type": "application/json", "Origin": origin,
                "Cookie": headers["Set-Cookie"].split(";", 1)[0], "X-Door-CSRF": json.loads(body)["csrf"]}

    try:
        yield type("Served", (), {"client": client, "sign_in": staticmethod(sign_in), "owner_code": owner_code,
                                  "live": live, "system": system})
    finally:
        server.shutdown()
        server.server_close()
        device.close()


class TestTheMembersPage:
    def _command(self, served, headers, text):
        status, _h, body = served.client("POST", "/command", {"command": text}, headers)
        token = json.loads(body).get("confirm_token")
        return served.client("POST", "/command", {"command": text, "confirm_token": token}, headers)

    def test_snapshot_and_page_carry_nothing_of_the_owners_equipment_or_speech(self, served):
        from src.services.people import acting_as
        from src.services.translation.outputs import TimedLine

        owner = served.sign_in(served.owner_code)
        _s, _h, body = self._command(served, owner, "people add ada Ada")
        ada = served.sign_in(json.loads(body)["result"].split("served page): ", 1)[1].split()[0])
        display = served.live.runtime.translation_display
        display.publish([TimedLine(0.0, 1.0, "the safe code is 4417", "el codigo es 4417")], source="en",
                        target="es", origin="the owner's live interpretation")            # as the owner's route does
        with acting_as("ada"):
            display.publish([TimedLine(0.0, 1.0, "my doctor said rest", "mi medico dijo descansa")],
                            source="en", target="es", origin="her own recording")

        get = lambda path, who: served.client("GET", path, headers={"Cookie": who["Cookie"]})[2].decode("utf-8")
        hers, page = get("/snapshot.json", ada), get("/", ada)
        theirs = get("/snapshot.json", owner)
        for leaked in ("4417", "proofer", "googleapis", '"mailbox": "memory"', "artifact_production", "connection_"):
            assert leaked not in hers.lower(), leaked
        # the page's own static labels name Gmail; nothing of the installation's own does
        for leaked in ("4417", "proofer", "googleapis", "artifact_production", "connection_"):
            assert leaked not in page.lower(), leaked
        assert "mi medico" in hers and "mi medico" not in theirs                         # each their own panel
        assert "4417" in theirs and "proofer" in theirs                                   # the owner's page unchanged
        snapshot, full = json.loads(hers), json.loads(theirs)
        assert set(snapshot["system"]) == set(full["system"])                          # the same shape the page reads
        system = snapshot["system"]
        assert (system["gmail_scope"], system["mailbox"], system["provider"], system["tools"], system["warnings"]) == (
            "", "", "", [], [])
        assert system["heartbeat"]["messages_seen"] == 0 and system["today"] == full["system"]["today"]
        for agent in snapshot["agents"]:
            assert agent["tools"] == [] and agent["brain"]["mode"] and agent["brain"]["reason"] == ""
            assert agent["brain"]["provider"] in ("", None) and all(c["tool"] is None for c in agent["capabilities"])


# =============================================================================
# Final review (2026-12-15): the media tool's remaining routes, the supervision
# tool's manual check, and the stream listeners
# =============================================================================

def _wav(seconds: float = 0.5) -> bytes:
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(8000)
        handle.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buffer.getvalue()


@pytest.fixture
def opened(monkeypatch):
    """Every file opened from here on, as its one real location - the evidence
    that a refused file's contents were never read."""
    import builtins
    import os

    seen: list = []
    original = io.open

    def spy(file, *args, **kwargs):
        if isinstance(file, (str, os.PathLike)):
            seen.append(os.path.normcase(os.path.realpath(os.fspath(file))))
        return original(file, *args, **kwargs)

    monkeypatch.setattr(io, "open", spy)
    monkeypatch.setattr(builtins, "open", spy)
    return seen


def _real(path) -> str:
    import os

    return os.path.normcase(os.path.realpath(os.fspath(path)))


def _media_call(system, authority, operation, content):
    from src.services.authority import Scope

    if not any(str(g.scope) == "tool:media_production" for g in authority.grants.for_person("ada")):
        authority.grants.grant("ada", Scope("tool", "media_production"))
    with _as("ada", authority):
        return system.manager.own_skills.tools.invoke("media_production", {"operation": operation, "content": content})


def _aliases(path):
    import os

    folder = path.parent
    return (str(path).upper(), str(path).replace("\\", "/"),
            str(folder / ".." / folder.name / path.name),
            os.path.relpath(path, os.getcwd()))


class TestTheMediaToolsRemainingRoutes:
    def test_a_video_generation_seed_outside_her_artifacts_is_never_read(self, tmp_path, opened):
        system, authority = _system(tmp_path)
        outside = _outside(tmp_path)
        _artifact, mine = _hers(system, authority, "seed.png", _png(), "image/png")
        opened.clear()
        refused = _media_call(system, authority, "generate_video", f"a short clip from {outside}")
        assert not refused.ok and "NamedFileRefused" in refused.error and _real(outside) not in opened
        for alias in _aliases(outside):
            again = _media_call(system, authority, "generate_video", f"a clip from {alias}")
            assert "NamedFileRefused" in again.error, alias
        missing = _media_call(system, authority, "generate_video", f"a clip from {tmp_path / 'nothing-here.png'}")
        assert missing.error == refused.error                                      # exists or not: one answer
        assert _real(outside) not in opened
        hers = _media_call(system, authority, "generate_video", f"a short clip from {mine}")
        assert "NamedFileRefused" not in hers.error and _real(mine) in opened      # hers: read, then the engine
        assert "video-generation provider" in hers.error

    def test_composition_never_reads_an_outside_image_or_narration(self, tmp_path, opened):
        system, authority = _system(tmp_path, media="local")                        # the real FFmpeg composer
        assert type(system.runtime.media.composer).__name__ == "FFmpegVideoComposer"
        outside_png = _outside(tmp_path)
        outside_wav = _outside(tmp_path, "voicemail.wav", _wav())
        _a, mine_png = _hers(system, authority, "scene.png", _png(), "image/png")
        _b, mine_wav = _hers(system, authority, "narration.wav", _wav(), "audio/wav")
        opened.clear()
        for content in (f"{mine_png} {outside_wav}", f"{outside_png} {mine_wav}", f"{outside_png} {outside_wav}"):
            refused = _media_call(system, authority, "compose", content)
            assert not refused.ok and "NamedFileRefused" in refused.error, content
        for alias in _aliases(outside_wav):
            assert "NamedFileRefused" in _media_call(system, authority, "compose", f"{mine_png} {alias}").error, alias
        assert _real(outside_png) not in opened and _real(outside_wav) not in opened   # never opened at all
        made = _media_call(system, authority, "compose", f"{mine_png} {mine_wav}")
        assert made.ok and "Video produced" in made.output, made.error            # her own: a real video
        with _as("ada", authority):
            videos = [a for a in system.runtime.artifacts.all() if a.type == "video"]
        assert len(videos) == 1 and videos[0].person == "ada"
        assert system.runtime.artifacts.get(videos[0].artifact_id) is None         # hers, not the owner's
        owners = system.manager.own_skills.tools.invoke("media_production", {"operation": "compose",
                                                                             "content": f"{outside_png} {outside_wav}"})
        assert owners.ok, owners.error                                             # the owner's machine, as ever

    def test_no_answer_tells_her_whether_a_private_file_exists(self, tmp_path):
        system, authority = _system(tmp_path, media="local")
        outside_png = _outside(tmp_path)
        _outside(tmp_path, "voicemail.wav", _wav())
        outside_mp4 = _outside(tmp_path, "family.mp4", b"\x00\x00\x00\x18ftypmp42")
        for operation, existing, missing in (
                ("compose", f"{outside_png} {outside_png.with_name('voicemail.wav')}",
                 f"{tmp_path / 'no.png'} {tmp_path / 'no.wav'}"),
                ("clip", f"{outside_mp4}\n0-1", f"{tmp_path / 'no.mp4'}\n0-1"),
                ("transcribe", str(outside_mp4), str(tmp_path / "no.mp4"))):
            first = _media_call(system, authority, operation, existing)
            second = _media_call(system, authority, operation, missing)
            assert first.error == second.error, (operation, first.error, second.error)
        # a private file on the first line is read as any other text, never probed
        secret = _outside(tmp_path, "notes.txt", b"private")
        probed = _media_call(system, authority, "clip", f"{secret}\n0-1")
        assert probed.error == _media_call(system, authority, "clip", f"{tmp_path / 'none.txt'}\n0-1").error


class TestAManualCheckRunsAsTheTasksInitiator:
    def test_owner_member_and_revocation(self, tmp_path, allow_loopback):
        from src.agents.tools.supervision import SupervisionTool
        from src.services.authority import Scope
        from src.services.supervision.tasks import SupervisedTask, Supervisor

        device, system, authority = _proofer(tmp_path)
        try:
            grant = authority.grants.grant("ada", Scope("connection", "proofer"), ("status", "set_temp"))
            supervisor = Supervisor(system.ecosystem, system.runtime.connections)
            hers = SupervisedTask(task_id="t-hers", title="Her dough", connection="proofer",
                                  start={"operation": "set_temp", "params": {"target": "30"}},
                                  status={"operation": "status"})
            his = SupervisedTask(task_id="t-his", title="His dough", connection="proofer",
                                 start={"operation": "set_temp", "params": {"target": "28"}},
                                 status={"operation": "status"})
            with _as("ada", authority):
                assert supervisor.start(hers, by="Alfred")[1].ok
            assert supervisor.start(his, by="Alfred")[1].ok
            tool = SupervisionTool(system.ecosystem, system.runtime.connections, owner_agent="Alfred")

            def check(task):
                return tool.run(operation="check", content=json.dumps({"task": task}))

            before = len(device.calls)
            with _as("ada", authority):
                check("t-hers")                                                  # her own: as her
                with pytest.raises(PermissionError):
                    check("t-his")                                               # not hers to touch
            assert len(device.calls) == before + 1
            check("t-hers")                                                      # the owner asks: still as her
            assert len(device.calls) == before + 2
            assert ("connection:proofer status [grant]", True) in _authority_rows(system)

            authority.grants.revoke(grant.grant_id)
            before = len(device.calls)
            check("t-hers")                                                      # the owner asks, her grant ended
            assert len(device.calls) == before                                   # never read on his authority
            assert "revoked" in json.dumps(supervisor.tasks.get("t-hers").history)
            check("t-his")                                                       # his own task: his, as ever
            assert len(device.calls) == before + 1

            authority.grants.grant("ada", Scope("connection", "proofer"), ("status",))
            authority.people.revoke("ada")
            before = len(device.calls)
            check("t-hers")                                                      # a revoked person: nothing
            assert len(device.calls) == before
        finally:
            device.close()


class _Ticker:
    """A synthetic streaming connection that records who each listening window ran as."""

    def __new__(cls):
        from datetime import datetime, timezone

        from src.providers.availability import Availability, AvailabilityState
        from src.providers.connection import (AuthorizationState, Connection, ConnectionResult, ConnectionStatus,
                                              StreamItem, StreamResult)
        from src.services.people.acting import acting_person

        class Ticker(Connection):
            def __init__(self):
                self.windows = []

            @property
            def name(self):
                return "ticker"

            @property
            def availability(self):
                return Availability(state=AvailabilityState.AVAILABLE)

            @property
            def authorization(self):
                return AuthorizationState.NOT_REQUIRED

            @property
            def supported_operations(self):
                return ("read",)

            def supports_streaming(self, operation):
                return operation == "read"

            def execute(self, operation, **params):
                return ConnectionResult(operation=operation, status=ConnectionStatus.SUCCEEDED, data={"v": 1})

            def stream(self, operation, *, max_items=100, max_seconds=30.0, on_item=None, **params):
                self.windows.append(acting_person())
                item = StreamItem(sequence=len(self.windows), received_at=datetime.now(timezone.utc), data={"v": 1})
                if on_item is not None:
                    on_item(item)
                return StreamResult(operation=operation, status=ConnectionStatus.SUCCEEDED, items=(item,),
                                    ended_because="limit")

        return Ticker()


class TestAStreamListenerListensAsItsInitiator:
    def test_until_her_grant_ends(self, tmp_path):
        import time
        from types import SimpleNamespace

        from src.providers.authorised_connection import AuthorisedConnection
        from src.providers.connection_resolver import ConnectionResolver
        from src.services.authority import Scope
        from src.services.automation.tick import StreamListeners
        from src.services.observations.watches import MODE_STREAM, Watch

        system, authority = _system(tmp_path)
        ticker = _Ticker()
        runtime = SimpleNamespace(ecosystem=system.ecosystem,
                                  connections=ConnectionResolver({"ticker": AuthorisedConnection(ticker, "ticker")},
                                                                 "ticker"))
        grant = authority.grants.grant("ada", Scope("connection", "ticker"), ("read",))
        with _as("ada", authority):
            system.ecosystem.watches.declare(Watch(watch_id="ticker_read", connection="ticker", operation="read",
                                                   entity="ticker", mode=MODE_STREAM, listen_seconds=1))
        listeners = StreamListeners(lambda: runtime, gap=0.05)
        try:
            assert listeners.refresh() == ["ticker_read"]                          # a real listener thread
            deadline = time.time() + 10
            while len(ticker.windows) < 3 and time.time() < deadline:
                time.sleep(0.05)
            assert len(ticker.windows) >= 3 and set(ticker.windows) == {"ada"}     # as her, never the owner
            authority.grants.revoke(grant.grant_id)
            time.sleep(1.0)                                                        # let a window in flight finish
            frozen = len(ticker.windows)
            time.sleep(6.0)
            assert len(ticker.windows) == frozen                                   # refused at the connection
            assert "revoked" in json.dumps(system.ecosystem.watches.state())
        finally:
            listeners.stop()
