"""Phase 13, first milestone: the person as a principal (ledger P13-M1).

A person is who a request runs for. The installation's owner is the first
person and owns everything that existed before people were modelled; anyone
added is a member with their own memories, profile and room. The acting person
is established where a request enters and read by the stores that hold a
person's data - so a delegated specialist, a capability or the Brain's profile
view reaches the requesting person's data and nobody else's."""

from __future__ import annotations

import http.client
import json
import threading

import pytest

from tests.gm_support import System, allow_loopback  # noqa: F401


# =============================================================================
# The registry: the owner is always here; people are added, never invented
# =============================================================================

class TestPeopleRegistry:
    def _registry(self, tmp_path):
        from src.services.people import PeopleRegistry

        return PeopleRegistry(tmp_path / "people" / "people.json", owner_profile_path=tmp_path / "USER.md")

    def test_a_single_owner_installation_is_the_owner_alone_and_writes_nothing(self, tmp_path):
        registry = self._registry(tmp_path)
        (owner,) = registry.all()
        assert owner.person_id == "owner" and owner.role == "owner" and owner.active
        assert not registry.path.exists()
        assert registry.profile_path("owner") == tmp_path / "USER.md"          # USER.md stays the owner's

    def test_adding_and_revoking_a_person(self, tmp_path):
        from src.services.people import PersonError

        registry = self._registry(tmp_path)
        ada = registry.add("ada", "Ada Lovelace")
        assert (ada.person_id, ada.name, ada.role) == ("ada", "Ada Lovelace", "member")
        assert registry.profile_path("ada") == tmp_path / "people" / "ada" / "USER.md"
        for bad in ("owner", "Ada", "1ada", "", "a" * 40):
            with pytest.raises(PersonError):
                registry.add(bad, "x")
        with pytest.raises(PersonError):
            registry.add("ada", "again")
        with pytest.raises(PersonError):
            registry.revoke("owner")
        assert registry.revoke("ada") and registry.active("ada") is None
        assert registry.get("ada").revoked_at                                  # kept, never deleted


# =============================================================================
# The acting person
# =============================================================================

class TestActingPerson:
    def test_the_owner_by_default_and_a_person_inside_acting_as(self):
        from src.services.people import PersonError, acting_as, acting_person

        assert acting_person() == "owner"
        with acting_as("ada"):
            assert acting_person() == "ada"
            with acting_as("bob"):
                assert acting_person() == "bob"
            assert acting_person() == "ada"
        assert acting_person() == "owner"
        with pytest.raises(PersonError):
            with acting_as("Not An Id"):
                pass

    def test_restored_however_the_work_ends(self):
        from src.services.people import acting_as, acting_person

        with pytest.raises(RuntimeError):
            with acting_as("ada"):
                raise RuntimeError("boom")
        assert acting_person() == "owner"


# =============================================================================
# Memory: one store per agent, seen per person
# =============================================================================

class TestMemoryOwnership:
    def _store(self, tmp_path):
        from src.config.settings import Settings
        from src.services.memory.factory import build_memory

        return build_memory(Settings.from_env(env={}, memory="persistent", memory_dir=str(tmp_path / "mem")), "manager")

    def test_each_person_sees_only_their_own_records(self, tmp_path):
        from src.services.memory.memory import MemoryRecord
        from src.services.people import acting_as

        store = self._store(tmp_path)
        store.remember(MemoryRecord(content="my sister lives in Lisbon"))
        with acting_as("ada"):
            store.remember(MemoryRecord(content="I like green tea"))
            assert [r.content for r in store.recall()] == ["I like green tea"]
            assert store.recall("Lisbon") == ()
            assert len(store) == 1
        assert [r.content for r in store.recall()] == ["my sister lives in Lisbon"]
        assert store.recall("tea") == ()

    def test_a_record_from_before_people_is_the_owners(self, tmp_path):
        from src.services.memory.memory import MemoryRecord
        from src.services.people import acting_as

        store = self._store(tmp_path)
        store.unscoped().remember(MemoryRecord(content="a note from the old days"))   # no owner at all
        assert [r.content for r in store.recall()] == ["a note from the old days"]
        with acting_as("ada"):
            assert store.recall() == ()

    def test_the_owners_file_keeps_its_shape_and_a_members_record_says_whose(self, tmp_path):
        from src.services.memory.memory import MemoryRecord
        from src.services.people import acting_as

        store = self._store(tmp_path)
        store.remember(MemoryRecord(content="owner note"))
        with acting_as("ada"):
            store.remember(MemoryRecord(content="ada note"))
        records = json.loads((tmp_path / "mem" / "manager.json").read_text(encoding="utf-8"))["records"]
        by_content = {r["content"]: r for r in records}
        assert "person" not in by_content["owner note"]
        assert by_content["ada note"]["person"] == "ada"

    def test_forgetting_and_clearing_reach_only_ones_own(self, tmp_path):
        from src.services.memory.memory import MemoryRecord
        from src.services.people import acting_as

        store = self._store(tmp_path)
        mine = store.remember(MemoryRecord(content="owner note"))
        with acting_as("ada"):
            store.remember(MemoryRecord(content="ada note"))
            assert store.forget(mine.id) is False                             # not hers to forget
            assert store.clear() == 1
            assert store.recall() == ()
        assert [r.content for r in store.recall()] == ["owner note"]

    def test_isolation_survives_a_restart(self, tmp_path):
        from src.services.memory.memory import MemoryRecord
        from src.services.people import acting_as

        store = self._store(tmp_path)
        with acting_as("ada"):
            store.remember(MemoryRecord(content="ada note"))
        reopened = self._store(tmp_path)
        assert reopened.recall() == ()
        with acting_as("ada"):
            assert [r.content for r in reopened.recall()] == ["ada note"]

    def test_still_the_backend_it_scopes(self, tmp_path):
        from src.services.memory.persistent import PersistentMemory
        from src.services.memory.person_scope import PersonScopedMemory

        store = self._store(tmp_path)
        assert isinstance(store, PersistentMemory) and type(store) is PersonScopedMemory

    def test_retention_is_the_systems_duty_over_everyone(self, tmp_path):
        from src.services.memory.memory import MemoryRecord
        from src.services.people import acting_as

        store = self._store(tmp_path)
        with acting_as("ada"):
            store.remember(MemoryRecord(content="ada note"))
        assert [r.content for r in store.unscoped().recall()] == ["ada note"]   # the tick can reach it


# =============================================================================
# The running system, per person
# =============================================================================

class TestTheSystemPerPerson:
    def test_what_one_person_tells_alfred_never_reaches_another(self, tmp_path):
        from src.services.people import acting_as

        system = System(tmp_path)
        system.say("remember that my sister lives in Lisbon")
        with acting_as("ada"):
            assert "Lisbon" not in system.say("what do you remember about me?").outcome
            assert "Lisbon" not in system.say("where does my sister live?").outcome
            system.say("remember that my favourite colour is green")
            assert "green" in system.say("what do you remember?").outcome
        assert "green" not in system.say("what do you remember?").outcome
        assert "Lisbon" in system.say("where does my sister live?").outcome

    def test_a_delegated_specialist_reaches_only_the_requesting_persons_data(self, tmp_path):
        # Phase 13 M2: working with Arthur at all is now the owner's to grant
        # (ledger P13-M2); granted, he still reaches only the asker's records.
        from src.services.authority import Scope
        from src.services.people import acting_as

        system = System(tmp_path)
        authority = system.runtime.authority
        authority.people.add("ada", "Ada")
        authority.grants.grant("ada", Scope("agent", "Arthur"), ("engage",))
        system.say("remember that my passport is in the blue folder")
        system.say("Arthur, remember that I prefer short emails")
        with acting_as("ada", authority=authority, methods=("access_code",)):
            about = system.say("Arthur, what do you remember about me?")
            assert about.handled_by == "Arthur" and "working with Arthur" not in about.outcome   # he answered her
            assert "passport" not in about.outcome
            assert "short emails" not in system.say("Arthur, what do you remember?").outcome

    def test_usermd_is_the_owners_profile_alone(self, tmp_path):
        from src.services.people import acting_as

        system = System(tmp_path)
        knowledge = system.manager.own_skills.user_knowledge
        owner_base = knowledge.base_profile
        with acting_as("ada"):
            assert knowledge.base_profile is None or knowledge.base_profile is not owner_base
            assert system.manager.own_skills.schedule.describe() == type(system.manager.own_skills.schedule)().describe()

    def test_a_persons_own_profile_is_theirs(self, tmp_path):
        from src.services.people import acting_as

        system = System(tmp_path)
        own = tmp_path / "people" / "ada" / "USER.md"
        own.parent.mkdir(parents=True)
        own.write_text("# Ada\n\n## Skills\n\n### Strong\n- Python\n", encoding="utf-8")
        with acting_as("ada"):
            profile = system.manager.own_skills.user_knowledge.base_profile
            assert profile is not None and "python" in {s.lower() for s in profile.skills}


class TestAuditAndSessionsPerPerson:
    def test_an_audit_row_names_the_person_and_the_owners_keeps_its_shape(self, tmp_path):
        from src.services.audit.action_log import ActionLogEntry, load_action_log, record_action, utc_now
        from src.services.people import acting_as

        path = tmp_path / "log.json"
        record_action(ActionLogEntry(utc_now().isoformat(), "Alfred", "communication", True), path=path)
        with acting_as("ada"):
            record_action(ActionLogEntry(utc_now().isoformat(), "Alfred", "communication", True), path=path)
        rows = json.loads(path.read_text(encoding="utf-8"))["entries"]
        assert "person" not in rows[0] and rows[1]["person"] == "ada"
        assert [e.person for e in load_action_log(path)] == ["", "ada"]

    def test_a_saved_session_is_its_persons_own(self, tmp_path):
        from src.conversation.conversation import Conversation
        from src.services.people import acting_as
        from src.services.sessions.store import SessionStore

        store = SessionStore(tmp_path / "sessions")
        with acting_as("ada"):
            room = Conversation()
            session = store.session_for(room)
            assert session.person == "ada"
            assert store.save(session)
            assert [s["id"] for s in store.saved()] == [session.id]
            assert store.load(session.id).person == "ada"
        assert store.saved() == ()
        with pytest.raises(FileNotFoundError):
            store.load(session.id)


# =============================================================================
# The served door: codes, sessions, roles, revocation
# =============================================================================

HOST = "127.0.0.1:8000"


def _gate(tmp_path):
    from src.services.access.door import AccessStore, DoorGate
    from src.services.people import PeopleRegistry

    store = AccessStore(tmp_path / "access" / "door.json")
    people = PeopleRegistry(tmp_path / "people" / "people.json")
    return DoorGate(store=store, allowed_hosts=frozenset({HOST}), people=people), store, people


def _as(gate, code):
    verdict, session = gate.sign_in(code, "10.0.0.1")
    assert verdict.allowed, verdict.reason
    return verdict.principal, {"Host": HOST, "Content-Type": "application/json", "Origin": f"http://{HOST}",
                               "Cookie": f"door_session={session.session_id}", "X-Door-CSRF": session.csrf}


class TestTheDoorKnowsPeople:
    def test_an_owner_only_record_keeps_its_shape(self, tmp_path):
        gate, store, people = _gate(tmp_path)
        store.issue_owner_code()
        assert "people" not in json.loads(store.path.read_text(encoding="utf-8"))

    def test_each_code_signs_in_its_own_person(self, tmp_path):
        gate, store, people = _gate(tmp_path)
        owner_code = store.issue_owner_code()
        people.add("ada", "Ada")
        ada_code = store.issue_person_code("ada")
        owner, _ = _as(gate, owner_code)
        ada, _ = _as(gate, ada_code)
        assert (owner.kind, owner.person, owner.role) == ("owner", "owner", "owner")
        assert (ada.kind, ada.person, ada.role) == ("person", "ada", "member")
        assert gate.sign_in("not-a-code", "10.0.0.2")[0].status == 401

    def test_a_member_reaches_only_what_is_theirs(self, tmp_path):
        gate, store, people = _gate(tmp_path)
        people.add("ada", "Ada")
        _, headers = _as(gate, store.issue_person_code("ada"))
        assert gate.check("POST", "/message", headers).allowed
        assert gate.check("GET", "/snapshot.json", headers).allowed
        for method, path in (("POST", "/command"), ("GET", "/actions"), ("GET", "/status"),
                             ("GET", "/live.json"), ("POST", "/avatar"), ("POST", "/recording/save")):
            verdict = gate.check(method, path, headers)
            assert verdict.status == 403, (method, path)
        # Phase 13 M2: artifacts are owned per person, so these routes are open
        # and the artifact store decides which artifacts exist for her.
        for method, path in (("GET", "/artifact/abc"), ("GET", "/project/abc/"), ("POST", "/upload")):
            assert gate.check(method, path, headers).allowed, (method, path)

    def test_revoking_ends_the_code_and_the_session(self, tmp_path):
        gate, store, people = _gate(tmp_path)
        people.add("ada", "Ada")
        code = store.issue_person_code("ada")
        _, headers = _as(gate, code)
        people.revoke("ada")
        assert gate.check("POST", "/message", headers).status == 401
        assert gate.sign_in(code, "10.0.0.3")[0].status == 401

    def test_a_device_acts_for_its_person(self, tmp_path):
        gate, store, people = _gate(tmp_path)
        people.add("ada", "Ada")
        token = store.issue_device("ada-glasses", ["input"], person="ada")
        headers = {"Host": HOST, "Content-Type": "application/json", "Authorization": f"Bearer {token}"}
        verdict = gate.check("POST", "/input", headers)
        assert verdict.allowed and verdict.principal.person == "ada"
        people.revoke("ada")
        assert gate.check("POST", "/input", headers).status == 401


class TestThePeopleCommand:
    def test_add_list_code_revoke_confirmed_and_audited(self, tmp_path):
        from scripts.control_center import classify_administrative_write

        system = System(tmp_path)
        assert classify_administrative_write("people add ada Ada")[0] is True
        assert classify_administrative_write("people")[0] is False
        added = system.cc("people add ada Ada Lovelace")
        assert added.startswith("Person added: Ada Lovelace (ada), a member.") and "sign-in code" in added
        listing = system.cc("people")
        assert "ada: Ada Lovelace (member) - sign-in code issued" in listing and "owner: the installation's owner" in listing
        assert added.rsplit(" ", 1)[-1] not in listing                                       # never a code
        assert system.cc("people code ada").startswith("Sign-in code issued:")
        assert system.cc("people revoke ada").startswith("Revoked the person 'ada'")
        assert ("admin.people", True) in system.audit()

    def test_only_the_owner_manages_people(self, tmp_path):
        from src.services.people import acting_as

        system = System(tmp_path)
        with acting_as("ada"):
            assert system.cc("people add bob Bob") == "only the installation's owner manages people"


# =============================================================================
# Over the wire: two people, one Alfred
# =============================================================================

class _Client:
    def __init__(self, port):
        self.port = port

    def __call__(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        try:
            data = json.dumps(body).encode() if body is not None else None
            connection.request(method, path, body=data, headers=dict(headers or {}))
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()


@pytest.fixture
def two_people(tmp_path, monkeypatch, allow_loopback):
    import scripts.serve_ui as serve_ui

    monkeypatch.setattr(serve_ui, "DEFAULT_ACTION_LOG_PATH", tmp_path / "served_action_log.json")
    system = System(tmp_path)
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
        yield type("Served", (), {"client": client, "sign_in": staticmethod(sign_in), "owner_code": owner_code})
    finally:
        server.shutdown()
        server.server_close()


class TestOverTheWire:
    def _say(self, served, headers, text):
        status, _h, body = served.client("POST", "/message", {"text": text, "voice_output": "device"}, headers)
        assert status == 200, body
        return json.loads(body)["outcome"]

    def _command(self, served, headers, text):
        status, _h, body = served.client("POST", "/command", {"command": text}, headers)
        token = json.loads(body).get("confirm_token")
        status, _h, body = served.client("POST", "/command", {"command": text, "confirm_token": token}, headers)
        return status, json.loads(body).get("result", "")

    def test_two_people_one_alfred(self, two_people):
        owner = two_people.sign_in(two_people.owner_code)
        status, added = self._command(two_people, owner, "people add ada Ada")
        assert status == 200 and added.startswith("Person added:"), added
        ada = two_people.sign_in(added.split("served page): ", 1)[1].split()[0])

        assert json.loads(two_people.client("GET", "/session", headers={"Cookie": ada["Cookie"]})[2])["person"] == "ada"
        self._say(two_people, owner, "remember that my sister lives in Lisbon")
        self._say(two_people, ada, "remember that my favourite colour is green")
        assert "green" in self._say(two_people, ada, "what do you remember?")
        assert "Lisbon" not in self._say(two_people, ada, "what do you remember?")
        assert "green" not in self._say(two_people, owner, "what do you remember?")

        status, _h, body = two_people.client("GET", "/snapshot.json", headers={"Cookie": ada["Cookie"]})
        view = json.loads(body)
        assert view["viewer"]["person"] == "ada" and view["artifacts"] == []
        said = " ".join(u.get("text", "") for u in view["conversation"].get("utterances", ()))
        assert "green" in said and "Lisbon" not in said                       # her room, not the owner's
        assert two_people.client("POST", "/command", {"command": "status"}, ada)[0] == 403

        status, revoked = self._command(two_people, owner, "people revoke ada")
        assert revoked.startswith("Revoked the person 'ada'")
        assert two_people.client("POST", "/message", {"text": "hello"}, ada)[0] == 401
