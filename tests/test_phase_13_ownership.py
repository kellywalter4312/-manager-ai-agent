"""Phase 13, second milestone: resource ownership, owner-centred delegated
authority and extensible authentication (ledger P13-M2).

The installation's owner is Alfred's primary authority and holds everything.
Anyone else reaches what is theirs by nature (talking, their own memories and
files) and what the owner delegated to them - one agent, one capability, one
tool, one artifact, one account, one connection - and nothing else, along any
route: the Manager's dispatch, a specialist's, a tool, the stores themselves.
Who someone is (authentication) never decides what they may do
(authorization); owning a resource is not the same as being granted it.

Synthetic people and resources only; nothing here touches real credentials or
biometric data."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import fields
from datetime import datetime, timedelta, timezone

import pytest

from tests.gm_support import System, allow_loopback  # noqa: F401
from tests.test_phase_13_people import _Client, two_people  # noqa: F401 - the served fixture


def _authority(tmp_path, *, clock=None, audit=False):
    from src.services.authority import ApprovalBook, Authority, GrantStore
    from src.services.people import PeopleRegistry

    kwargs = {"clock": clock} if clock is not None else {}
    people = PeopleRegistry(tmp_path / "people" / "people.json", owner_profile_path=tmp_path / "USER.md")
    return Authority(people=people, grants=GrantStore(tmp_path / "people" / "grants.json", **kwargs),
                     approvals=ApprovalBook(tmp_path / "people" / "approvals.json", **kwargs), audit=audit, **kwargs)


CODE = ("access_code",)     # what the served door records for someone signed in with their code


def _as(person, authority, methods=CODE):
    from src.services.people import acting_as

    return acting_as(person, authority=authority, methods=methods, via="test")


# =============================================================================
# Authentication: what proves who someone is - never what they may do
# =============================================================================

class TestAuthenticationIsNotAuthorization:
    def test_only_built_methods_count_and_recognition_never_proves(self):
        from src.services.authentication import (Assurance, Factor, MethodUnavailable, RecognitionSignal,
                                                 assurance_for, declared_methods, require_implemented)

        assert assurance_for(["access_code"]) is Assurance.SINGLE_FACTOR
        assert assurance_for(["access_code", "device_token"]) is Assurance.MULTI_FACTOR   # two factors, two kinds
        for unproven in (["face_recognition"], ["voice_speaker"], ["passkey"], ["no-such-method"], []):
            assert assurance_for(unproven) is Assurance.NONE, unproven
        for unbuilt in ("passkey", "platform_biometric", "face_recognition", "voice_speaker", "iris", "totp"):
            with pytest.raises(MethodUnavailable):
                require_implemented(unbuilt)
        assert not RecognitionSignal("ada", "voice_speaker", 0.99).proves_anything
        # Every biometric method is declared, none is built, and none keeps raw biometric data.
        inherence = [m for m in declared_methods() if m.factor is Factor.INHERENCE]
        assert inherence and not any(m.implemented for m in inherence)
        assert {m.method_id for m in declared_methods() if m.implemented} == {
            "access_code", "device_token", "local_process"}

    def test_a_recognition_only_method_cannot_be_declared_as_proof(self):
        from src.services.authentication import Assurance, AuthenticationMethod, Factor, register_method

        with pytest.raises(ValueError):
            register_method(AuthenticationMethod("gait", "how someone walks", Factor.BEHAVIOUR,
                                                 Assurance.SINGLE_FACTOR, "not available", keeps="nothing",
                                                 recognition_only=True))

    def test_an_authenticated_member_is_still_a_member(self, tmp_path):
        from src.services.authority import Scope

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        decide = authority.decide
        assert decide("ada", Scope("capability", "create_artifact"), methods=CODE).basis == "denied"
        assert decide("ada", Scope("capability", "arithmetic"), personal=True).basis == "personal"
        assert decide("ada", Scope("admin", "people"), "manage").basis == "admin"
        assert decide("owner", Scope("admin", "people"), "manage").basis == "owner"

    def test_a_grant_can_ask_for_stronger_authentication(self, tmp_path):
        from src.services.authority import Scope

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        authority.grants.grant("ada", Scope("capability", "calendar"), min_assurance="multi")
        weak = authority.decide("ada", Scope("capability", "calendar"), methods=CODE)
        assert not weak and weak.basis == "assurance" and "multi-factor" in weak.reason
        strong = authority.decide("ada", Scope("capability", "calendar"), methods=["access_code", "device_token"])
        assert strong and strong.basis == "grant"
        # A recognition signal adds nothing, however confident.
        assert not authority.decide("ada", Scope("capability", "calendar"), methods=["access_code", "face_recognition"])

    def test_a_new_method_needs_no_change_to_people_grants_or_the_resolver(self, tmp_path):
        # A synthetic method registered for this test only - the contract a real
        # passkey verifier would meet. Nothing else is touched to add it.
        import importlib

        from src.services.authentication import Assurance, AuthenticationMethod, Factor, assurance_for, register_method
        from src.services.authority import Scope

        methods_module = importlib.import_module("src.services.authentication.methods")

        register_method(AuthenticationMethod("synthetic_key", "a test-only hardware key", Factor.POSSESSION,
                                             Assurance.PHISHING_RESISTANT, "implemented", keeps="a public key",
                                             presented_by="this test"))
        try:
            assert assurance_for(["synthetic_key"]) is Assurance.PHISHING_RESISTANT
            authority = _authority(tmp_path)
            authority.people.add("ada", "Ada")
            authority.grants.grant("ada", Scope("account", "mailbox"), ("read",), min_assurance="phishing-resistant")
            assert not authority.decide("ada", Scope("account", "mailbox"), "read", methods=CODE)
            assert authority.decide("ada", Scope("account", "mailbox"), "read", methods=["synthetic_key"])
        finally:
            methods_module._METHODS.pop("synthetic_key", None)


# =============================================================================
# Ownership: one convention, every store; legacy is the owner's, untouched
# =============================================================================

class TestOwnership:
    def test_every_persisted_location_has_an_ownership_rule(self):
        from src.config.settings import Settings
        from src.services.authority.ownership import RESOURCE_KINDS, kind_for_setting

        located = [f.name for f in fields(Settings) if f.name.endswith(("_path", "_dir"))]
        assert located and all(kind_for_setting(name) is not None for name in located), [
            name for name in located if kind_for_setting(name) is None]
        assert RESOURCE_KINDS["agent_identity"].rule == "agent"          # SOUL.md / IDENTITY.md: never a person's
        assert RESOURCE_KINDS["provider_credential"].scope_kind == ""      # never grantable, never shown

    def _store(self, tmp_path):
        from src.services.artifacts.person_scope import PersonScopedArtifacts
        from src.services.artifacts.store import ArtifactStore

        return PersonScopedArtifacts(ArtifactStore(tmp_path / "artifacts"))

    def _make(self, store, title):
        return store.create(artifact_id=title.lower().replace(" ", "-"), type="document", owner_agent="Alfred",
                            title=title, content_path=f"{title}.json", renditions={"txt": f"{title}.txt"})

    def test_an_artifact_is_its_persons_and_the_owners_keep_their_old_shape(self, tmp_path):
        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        store = self._store(tmp_path)
        self._make(store, "Owner notes")
        with _as("ada", authority):
            mine = self._make(store, "Ada notes")
        assert mine.person == "ada" and mine.owner_agent == "Alfred"       # the person owns; the agent produced
        entries = {e["artifact_id"]: e for e in json.loads((tmp_path / "artifacts" / "artifacts.json").read_text())["artifacts"]}
        assert "person" not in entries["owner-notes"] and entries["ada-notes"]["person"] == "ada"

    def test_each_person_sees_only_their_own_everywhere(self, tmp_path):
        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        store = self._store(tmp_path)
        self._make(store, "Owner notes")
        with _as("ada", authority):
            self._make(store, "Ada notes")
            assert [a.artifact_id for a in store.all()] == ["ada-notes"]
            assert store.get("owner-notes") is None
            assert store.find_by_rendition_path("Owner notes.txt") is None
            assert store.find_latest(type="document").artifact_id == "ada-notes"
        assert [a.artifact_id for a in store.all()] == ["owner-notes"]
        assert store.get("ada-notes") is None                               # the owner's view is the owner's own

    def test_legacy_artifacts_are_the_owners_and_nothing_is_rewritten(self, tmp_path):
        from src.services.artifacts.store import ArtifactStore

        legacy = ArtifactStore(tmp_path / "artifacts")
        legacy.create(artifact_id="old", type="document", owner_agent="Alfred", title="Old", content_path="o.json")
        index = tmp_path / "artifacts" / "artifacts.json"
        before = index.read_bytes()
        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        store = self._store(tmp_path)
        assert store.get("old") is not None
        with _as("ada", authority):
            assert store.get("old") is None and store.all() == ()
        assert index.read_bytes() == before                                 # read, never migrated

    def test_ownership_survives_a_restart(self, tmp_path):
        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        with _as("ada", authority):
            self._make(self._store(tmp_path), "Ada notes")
        reopened = self._store(tmp_path)
        assert reopened.get("ada-notes") is None
        with _as("ada", _authority(tmp_path)):
            assert reopened.get("ada-notes").person == "ada"

    def test_using_under_a_grant_never_transfers_ownership(self, tmp_path):
        from src.services.artifacts.store import ArtifactError
        from src.services.authority import Scope

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        store = self._store(tmp_path)
        self._make(store, "Plan")
        self._make(store, "Diary")
        authority.grants.grant("ada", Scope("artifact", "plan"), ("read",))
        with _as("ada", authority):
            assert store.get("plan") is not None and store.get("diary") is None      # exactly what was granted
            with pytest.raises(ArtifactError):
                store.revise("plan", content_path="v2.json")                     # read is not write
        authority.grants.grant("ada", Scope("artifact", "plan"), ("write",))
        with _as("ada", authority):
            revised = store.revise("plan", content_path="v2.json")
        assert revised.latest.version == 2 and revised.person == ""          # still the owner's

    def test_a_supplied_file_is_never_matched_to_another_persons(self, tmp_path):
        from src.services.artifacts.ingestion import ingest_supplied_file

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        store = self._store(tmp_path)
        owners, _ = ingest_supplied_file(store, owner_agent="Alfred", filename="a.txt", data=b"same bytes",
                                         source="test", media_type="text/plain")
        with _as("ada", authority):
            hers, created = ingest_supplied_file(store, owner_agent="Alfred", filename="a.txt", data=b"same bytes",
                                                 source="test", media_type="text/plain")
        assert created and hers.artifact_id != owners.artifact_id and hers.person == "ada"


# =============================================================================
# Delegated authority: identified, bounded, expiring, revocable, approvable
# =============================================================================

class TestDelegatedAuthority:
    def test_the_owner_holds_everything_without_a_single_record(self, tmp_path):
        from src.services.authority import Scope

        authority = _authority(tmp_path)
        for scope in (Scope("agent", "Arthur"), Scope("account", "mailbox"), Scope("connection", "lamp"),
                      Scope("admin", "people")):
            assert authority.decide("owner", scope, "anything").basis == "owner"
        assert not (tmp_path / "people").exists()

    def test_a_grant_identifies_everything_and_persists(self, tmp_path):
        from src.services.authority import GrantStore, Scope

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        until = datetime.now(timezone.utc) + timedelta(days=3)
        made = authority.grants.grant("ada", Scope("connection", "lamp"), ("turn_on", "turn_off"), expires_at=until,
                                      requires_approval=True, min_assurance="multi", note="evenings")
        (reloaded,) = GrantStore(tmp_path / "people" / "grants.json").for_person("ada")
        assert reloaded == made
        assert (made.grantee, made.granted_by, str(made.scope), made.operations) == (
            "person:ada", "owner", "connection:lamp", ("turn_on", "turn_off"))
        assert made.requires_approval and made.min_assurance.label == "multi-factor" and made.expires_at

    def test_only_the_owner_grants_and_administration_is_never_granted(self, tmp_path):
        from src.services.authority import GrantError, Scope

        grants = _authority(tmp_path).grants
        for attempt in (lambda: grants.grant("ada", Scope("capability", "x"), granted_by="ada"),
                        lambda: grants.grant("ada", Scope("admin", "people"), ("manage",)),
                        lambda: grants.grant("owner", Scope("capability", "x")),
                        lambda: grants.grant("ada", Scope("artifact", "x"), ("delete",)),
                        lambda: grants.grant("ada", Scope("capability", "x"),
                                             expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))):
            with pytest.raises(GrantError):
                attempt()

    def test_revocation_and_expiry_end_a_grant(self, tmp_path):
        from src.services.authority import Scope

        moment = [datetime(2027, 1, 1, tzinfo=timezone.utc)]
        authority = _authority(tmp_path, clock=lambda: moment[0])
        authority.people.add("ada", "Ada")
        scope = Scope("capability", "calendar")
        lasting = authority.grants.grant("ada", scope)
        assert authority.decide("ada", scope, methods=CODE).basis == "grant"
        authority.grants.revoke(lasting.grant_id)
        refused = authority.decide("ada", scope, methods=CODE)
        assert not refused and "was revoked" in refused.reason
        authority.grants.grant("ada", scope, expires_at=moment[0] + timedelta(hours=1))
        assert authority.decide("ada", scope, methods=CODE)
        moment[0] += timedelta(hours=2)
        assert "has expired" in authority.decide("ada", scope, methods=CODE).reason

    def test_a_revoked_person_holds_nothing(self, tmp_path):
        from src.services.authority import Scope

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        authority.grants.grant("ada", Scope("capability", "*"))
        assert authority.decide("ada", Scope("capability", "calendar"), methods=CODE)     # "*" - every capability
        authority.people.revoke("ada")
        for scope, personal in ((Scope("capability", "calendar"), False), (Scope("capability", "small_talk"), True)):
            assert authority.decide("ada", scope, methods=CODE, personal=personal).basis == "inactive"
        # Without any verified method a grant gives nothing, whoever the context names.
        authority.people.add("bob", "Bob")
        authority.grants.grant("bob", Scope("capability", "calendar"))
        assert authority.decide("bob", Scope("capability", "calendar")).basis == "assurance"

    def test_each_use_waits_for_the_owners_yes(self, tmp_path):
        from src.services.authority import Scope

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        scope = Scope("connection", "front-door")
        authority.grants.grant("ada", scope, ("unlock",), requires_approval=True)
        first = authority.decide("ada", scope, "unlock", methods=CODE)
        assert not first and first.basis == "approval" and first.approval_id
        assert [r.request_id for r in authority.approvals.pending()] == [first.approval_id]
        assert authority.decide("ada", scope, "unlock", methods=CODE).approval_id == first.approval_id   # one request
        authority.approvals.approve(first.approval_id)
        assert authority.decide("ada", scope, "unlock", methods=CODE).basis == "approved"
        again = authority.decide("ada", scope, "unlock", methods=CODE)        # an approval is one use
        assert not again and again.approval_id != first.approval_id
        authority.approvals.deny(again.approval_id)
        assert not authority.decide("ada", scope, "unlock", methods=CODE)


# =============================================================================
# Enforcement everywhere: the Manager, a specialist, a tool, a store
# =============================================================================

class _Lamp:
    """A synthetic connection that records what reached it."""

    def __new__(cls):
        from src.providers.availability import Availability, AvailabilityState
        from src.providers.connection import AuthorizationState, Connection, ConnectionResult, ConnectionStatus

        class Lamp(Connection):
            calls: list = []

            @property
            def name(self):
                return "lamp"

            @property
            def availability(self):
                return Availability(state=AvailabilityState.AVAILABLE)

            @property
            def authorization(self):
                return AuthorizationState.NOT_REQUIRED

            @property
            def supported_operations(self):
                return ("turn_on", "turn_off")

            def execute(self, operation, **params):
                self.calls.append(operation)
                return ConnectionResult(operation=operation, status=ConnectionStatus.SUCCEEDED, detail="done")

        return Lamp()


class TestEnforcementEverywhere:
    def _system(self, tmp_path):
        system = System(tmp_path)
        system.runtime.authority.people.add("ada", "Ada")
        return system, system.runtime.authority

    def _say(self, system, authority, text):
        with _as("ada", authority):
            return system.say(text)

    def test_personal_work_is_open_and_delegated_work_needs_a_grant(self, tmp_path):
        from src.services.authority import Scope

        system, authority = self._system(tmp_path)
        assert self._say(system, authority, "what is 15% of 240?").outcome == "(15 / 100) x 240 = 36"   # Half Brain
        refused = self._say(system, authority, "list my recordings").outcome
        assert "haven't been given access to 'list_recordings'" in refused
        grant = authority.grants.grant("ada", Scope("capability", "list_recordings"))
        assert "no saved recordings" in self._say(system, authority, "list my recordings").outcome
        authority.grants.revoke(grant.grant_id)
        assert "was revoked" in self._say(system, authority, "list my recordings").outcome
        assert "no saved recordings" in system.say("list my recordings").outcome                    # the owner: unchanged

    def test_a_specialist_is_not_a_route_around_permissions(self, tmp_path):
        from src.services.authority import Scope

        system, authority = self._system(tmp_path)
        system.say("Arthur, remember that the safe code is 4417")
        refused = self._say(system, authority, "Arthur, check my email")
        assert refused.handled_by == "Arthur" and "working with Arthur" in refused.outcome
        authority.grants.grant("ada", Scope("agent", "Arthur"), ("engage",))
        mail = self._say(system, authority, "Arthur, check my email").outcome
        assert "mailbox" in mail and "message(s)" not in mail                 # Arthur yes, the owner's mail no
        assert "4417" not in self._say(system, authority, "Arthur, what do you remember?").outcome
        # Arthur holds list_recordings (every agent does); she does not - his dispatch asks the same question.
        assert "'list_recordings'" in self._say(system, authority, "Arthur, list my recordings").outcome
        authority.grants.grant("ada", Scope("account", "mailbox"), ("read",))
        assert "message(s)" in self._say(system, authority, "Arthur, check my email").outcome

    def test_handed_over_work_carries_whose_it_is(self, tmp_path):
        from src.manager.delegation import ON_BEHALF_OF_KEY
        from src.services.authority import Scope

        system, authority = self._system(tmp_path)
        authority.grants.grant("ada", Scope("agent", "Arthur"), ("engage",))
        handed = []
        original = system.manager.take_action
        system.manager.take_action = lambda agent, task: (handed.append(task), original(agent, task))[1]
        self._say(system, authority, "ask Arthur to check my email")
        system.say("ask Arthur to check my email")
        inner = [t for t in handed if "delegated_by" in t.payload]
        assert inner[0].payload[ON_BEHALF_OF_KEY] == "ada" and ON_BEHALF_OF_KEY not in inner[-1].payload

    def test_a_tool_runs_only_for_the_owner_a_grant_or_inside_a_granted_capability(self, tmp_path):
        from src.agents.tools.tool import Tool, ToolSpec
        from src.agents.tools.toolset import ToolSet
        from src.manager.capabilities import ManagerCapability
        from src.services.authority import Scope, capability_authority

        class Echo(Tool):
            @property
            def spec(self):
                return ToolSpec(name="echo", description="says it back")

            def run(self, **arguments):
                return "echo"

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        tools = ToolSet([Echo()])
        assert tools.invoke("echo").ok                                         # the owner
        with _as("ada", authority):
            assert not tools.invoke("echo").ok
            granted = ManagerCapability(name="echo_work", capabilities=frozenset({"echo"}), handle=lambda r: None)
            authority.grants.grant("ada", Scope("capability", "echo_work"))
            with capability_authority(granted) as decision:
                assert decision.delegated and tools.invoke("echo").ok          # part of what was granted
            open_by_nature = ManagerCapability(name="chat", capabilities=frozenset({"chat"}), handle=lambda r: None,
                                               person_access="personal", person_access_reason="talking")
            with capability_authority(open_by_nature):
                assert not tools.invoke("echo").ok                             # talking picks up no tools
            authority.grants.grant("ada", Scope("tool", "echo"))
            assert tools.invoke("echo").ok

    def test_a_connection_checks_every_operation_where_it_happens(self, tmp_path):
        from src.providers.authorised_connection import AuthorisedConnection
        from src.providers.connection import Connection, ConnectionStatus
        from src.services.authority import Scope

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        lamp = _Lamp()
        guarded = AuthorisedConnection(lamp, "lamp")
        assert isinstance(guarded, Connection) and guarded.name == "lamp"
        assert guarded.execute("turn_on").ok and lamp.calls == ["turn_on"]   # the owner
        with _as("ada", authority):
            refused = guarded.execute("turn_on")
            assert refused.status is ConnectionStatus.UNAUTHORIZED and lamp.calls == ["turn_on"]
            assert guarded.stream("turn_on").status is ConnectionStatus.UNAUTHORIZED
            authority.grants.grant("ada", Scope("connection", "lamp"), ("turn_on",))
            assert guarded.execute("turn_on").ok
            assert guarded.execute("turn_off").status is ConnectionStatus.UNAUTHORIZED   # only what was granted
        assert guarded.availability.state.value == "available"               # a refusal is never an outage

    def test_the_mailbox_refuses_a_person_without_failing_for_everyone(self, tmp_path):
        from src.services.email.authorised import AuthorisedMailbox, MailboxAccessRefused
        from src.services.email.mailbox import Mailbox, MailboxError
        from src.services.email.sample_inbox import sample_inbox

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        mailbox = AuthorisedMailbox(sample_inbox())
        assert isinstance(mailbox, Mailbox) and mailbox.fetch(limit=3)
        with _as("ada", authority):
            with pytest.raises(MailboxAccessRefused) as refused:
                mailbox.fetch(limit=3)
        assert isinstance(refused.value, MailboxError) and isinstance(refused.value, PermissionError)
        assert mailbox.fetch(limit=3)

    def test_one_persons_yes_never_answers_anothers_question(self, tmp_path):
        from src.manager.activity_session import ActivitySessions, PendingConfirmation

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        sessions = ActivitySessions()
        sessions.raise_confirmation("Alfred", PendingConfirmation(operation="send", description="Send it?",
                                                                  party="Kai", content="hi"))
        with _as("ada", authority):
            assert sessions.pending_confirmation("Alfred") is None and not sessions.awaits_reply("Alfred")
            sessions.clear_confirmation("Alfred")                              # cannot clear the owner's either
        assert sessions.pending_confirmation("Alfred").party == "Kai"

    def test_a_yes_executes_only_while_the_authority_holds(self, tmp_path):
        from src.manager.activity_session import ActivitySessions, PendingConfirmation
        from src.manager.capabilities import ManagerCapability
        from src.services.authority import Scope, capability_authority
        from src.services.authority.gates import confirmation_refusal

        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        work = ManagerCapability(name="lamp_work", capabilities=frozenset({"lamp"}), handle=lambda r: None)
        grant = authority.grants.grant("ada", Scope("capability", "lamp_work"))
        sessions = ActivitySessions()
        with _as("ada", authority):
            with capability_authority(work):
                sessions.raise_confirmation("Alfred", PendingConfirmation(operation="turn_on", description="On?",
                                                                          connection="lamp"))
            pending = sessions.pending_confirmation("Alfred")
            assert pending.raised_under == "lamp_work"
            assert confirmation_refusal(pending, {"lamp_work": work}) is None
            authority.grants.revoke(grant.grant_id)
            assert confirmation_refusal(pending, {"lamp_work": work}).startswith("Nothing was done")


# =============================================================================
# Capabilities declare how open they are; new ones are closed by default
# =============================================================================

class TestCapabilityDeclarations:
    def _all(self):
        import src.manager.capabilities as capabilities
        import src.manager.ecosystem_capabilities as ecosystem
        from src.manager.capabilities import ManagerCapability

        found = {}
        for module in (capabilities, ecosystem):
            found.update({v.name: v for v in vars(module).values() if isinstance(v, ManagerCapability)})
        return found

    def test_every_capability_declares_its_access_and_says_why_when_open_or_closed(self):
        from src.services.authority import DELEGATED_ACCESS, PERSON_ACCESS

        everything = self._all()
        assert len(everything) >= 60
        for capability in everything.values():
            assert capability.person_access in PERSON_ACCESS
            if capability.person_access != DELEGATED_ACCESS:
                assert capability.person_access_reason.strip(), capability.name
        administrative = {n for n, c in everything.items() if c.person_access == "administrative"}
        # condition_watch and spatial_interaction: owner-only for now, until their
        # deferred work can run as the person who declared it (review R2).
        assert administrative == {"capture_policy", "sensitivity_rules", "deployment", "condition_watch",
                                  "spatial_interaction"}
        for owners_resource in ("connected_action", "communication", "calendar", "knowledge", "create_artifact",
                                "start_recording", "live_view", "select_voice"):
            assert everything[owners_resource].person_access in ("delegated", "resource"), owners_resource

    def test_a_capability_added_later_is_closed_to_everyone_but_the_owner(self, tmp_path):
        from src.manager.capabilities import ManagerCapability
        from src.services.authority import capability_refusal

        later = ManagerCapability(name="tomorrows_capability", capabilities=frozenset({"tomorrow"}),
                                  handle=lambda r: None)
        assert later.person_access == "delegated" and capability_refusal(later) is None
        authority = _authority(tmp_path)
        authority.people.add("ada", "Ada")
        with _as("ada", authority):
            assert "haven't been given access" in capability_refusal(later)
        with _as("ada", None):                                                 # nobody deciding: fail closed
            assert capability_refusal(later)
        with pytest.raises(ValueError):
            ManagerCapability(name="x", capabilities=frozenset({"x"}), handle=lambda r: None, person_access="public")


# =============================================================================
# Scale: no ceiling on people or grants, and lookups that stay lookups
# =============================================================================

class TestScale:
    PEOPLE = 5000
    GRANTS_EACH = 4

    def test_thousands_of_people_and_grants_decide_quickly(self, tmp_path):
        from src.services.authority import Scope

        root = tmp_path / "people"
        root.mkdir()
        now = datetime.now(timezone.utc).isoformat()
        ids = [f"p{n}" for n in range(self.PEOPLE)]
        (root / "people.json").write_text(json.dumps({"schema_version": 1, "people": [
            {"person_id": i, "name": i, "role": "member", "added_at": now, "revoked_at": None} for i in ids]}))
        (root / "grants.json").write_text(json.dumps({"schema_version": 1, "grants": [
            {"grant_id": f"g-{i}-{k}", "grantee": f"person:{i}", "scope": f"capability:c{k}", "operations": ["*"],
             "granted_by": "owner", "granted_at": now, "expires_at": None, "revoked_at": None,
             "requires_approval": False, "min_assurance": "single-factor"}
            for i in ids for k in range(self.GRANTS_EACH)]}))
        authority = _authority(tmp_path)
        assert len(authority.people.all()) == self.PEOPLE + 1
        assert len(authority.grants.for_person("p4999")) == self.GRANTS_EACH
        started = time.perf_counter()
        for n in range(2000):
            person = ids[n * 7 % self.PEOPLE]
            assert authority.decide(person, Scope("capability", f"c{n % self.GRANTS_EACH}"), methods=CODE)
            assert not authority.decide(person, Scope("capability", "unlisted"), methods=CODE)
        assert time.perf_counter() - started < 10.0                           # 4,000 decisions over 25,000 records
        authority.people.add("p-new", "One more")                              # and the population still grows
        assert authority.people.active("p-new") is not None

    def test_signing_in_hashes_one_code_however_many_people(self, tmp_path, monkeypatch):
        import src.services.access.door as door

        store = door.AccessStore(tmp_path / "door.json")
        real = store.issue_person_code("p2999")
        data = json.loads((tmp_path / "door.json").read_text())
        for n in range(3000):
            if f"p{n}" != "p2999":
                data["people"][f"p{n}"] = {"salt": "00" * 16, "hash": "11" * 32, "lookup": f"{n:064x}",
                                           "issued_at": "2026-12-15T00:00:00+00:00"}
        (tmp_path / "door.json").write_text(json.dumps(data))
        hashed = []
        original = door._hash_code
        monkeypatch.setattr(door, "_hash_code", lambda code, salt: (hashed.append(1), original(code, salt))[1])
        assert store.person_for_code(real) == "p2999" and len(hashed) == 1
        hashed.clear()
        assert store.person_for_code("AAAAA-BBBBB-CCCCC-DDDDD") is None and hashed == []


# =============================================================================
# The owner's command; replacing a component; the served door
# =============================================================================

class TestTheOwnersCommand:
    def test_grant_list_end_and_approve_confirmed_and_audited(self, tmp_path):
        from scripts.control_center import classify_administrative_write

        system = System(tmp_path)
        system.cc("people add ada Ada")
        assert classify_administrative_write("people grant ada agent:Arthur engage")[0] is True
        assert classify_administrative_write("people grants")[0] is False
        granted = system.cc("people grant ada agent:Arthur engage for 2 days")
        assert granted.startswith("Granted: g-") and "agent:Arthur engage" in granted and "until" in granted
        assert system.cc("people grant ada admin:people").startswith("nothing granted:")
        assert system.cc("people grant ada nonsense").startswith("nothing granted:")
        grant_id = granted.split()[1]
        assert grant_id in system.cc("people grants ada")
        assert system.cc(f"people ungrant {grant_id}").startswith("Grant ended:")
        assert "revoked" in system.cc("people grants")
        system.cc("people grant ada connection:lamp turn_on with approval")
        authority = system.runtime.authority
        from src.services.authority import Scope

        waiting = authority.decide("ada", Scope("connection", "lamp"), "turn_on", methods=CODE)
        assert waiting.approval_id in system.cc("people approvals")
        assert system.cc(f"people approve {waiting.approval_id}").startswith("Approved:")
        assert ("admin.people", True) in system.audit()

    def test_what_proves_who_and_who_owns_what(self, tmp_path):
        from src.services.people import acting_as

        system = System(tmp_path)
        auth = system.cc("people auth")
        assert "access_code" in auth and "passkey" in auth and "never simulated" in auth and "recovery" in auth
        assert "artifact" in system.cc("people ownership") and "agent_identity" in system.cc("people ownership")
        with acting_as("ada"):
            assert system.cc("people grant ada agent:Arthur") == "only the installation's owner manages people"


class TestReplacingAComponent:
    def test_identity_ownership_and_authority_survive_replacing_the_brain(self, tmp_path):
        from src.services.authority import Scope

        half = System(tmp_path)
        half.runtime.authority.people.add("ada", "Ada")
        half.runtime.authority.grants.grant("ada", Scope("agent", "Arthur"), ("engage",))
        with _as("ada", half.runtime.authority):
            made = half.runtime.artifacts.create(artifact_id="hers", type="document", owner_agent="Alfred",
                                                 title="Hers", content_path="h.json")
        local = System(tmp_path, provider="local", local_model_path=str(tmp_path / "no-model.gguf"))
        assert local.runtime.settings.provider == "local" and local.runtime.identity.name == half.runtime.identity.name
        assert local.runtime.authority.decide("ada", Scope("agent", "Arthur"), "engage", methods=CODE).basis == "grant"
        assert local.runtime.artifacts.get("hers") is None                    # still not the owner's
        with _as("ada", local.runtime.authority):
            assert local.runtime.artifacts.get("hers").person == made.person == "ada"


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

    def test_own_files_granted_agents_and_approvals_over_the_wire(self, two_people):
        owner = two_people.sign_in(two_people.owner_code)
        _status, added = self._command(two_people, owner, "people add ada Ada")
        ada = two_people.sign_in(added.split("served page): ", 1)[1].split()[0])
        state = json.loads(two_people.client("GET", "/session", headers={"Cookie": ada["Cookie"]})[2])
        assert state["assurance"] == "single-factor"

        upload = {"agent": "Alfred", "filename": "notes.txt", "mime_type": "text/plain", "source": "conversation",
                  "data_base64": base64.b64encode(b"Ada's own notes").decode()}
        status, _h, body = two_people.client("POST", "/upload", upload, ada)
        assert status == 200, body
        made = json.loads(body)
        path = f"/artifact/{made['artifact_id']}.{made['rendition_format']}"
        assert two_people.client("GET", path, headers={"Cookie": ada["Cookie"]})[2] == b"Ada's own notes"
        assert two_people.client("GET", path, headers={"Cookie": owner["Cookie"]})[0] == 404   # hers, not the owner's
        hers = json.loads(two_people.client("GET", "/snapshot.json", headers={"Cookie": ada["Cookie"]})[2])
        theirs = json.loads(two_people.client("GET", "/snapshot.json", headers={"Cookie": owner["Cookie"]})[2])
        assert made["artifact_id"] in json.dumps(hers["artifacts"]) and made["artifact_id"] not in json.dumps(theirs["artifacts"])

        assert "working with Arthur" in self._say(two_people, ada, "Arthur, what do you remember?")
        status, granted = self._command(two_people, owner, "people grant ada agent:Arthur engage")
        assert status == 200 and granted.startswith("Granted:")
        assert "working with Arthur" not in self._say(two_people, ada, "Arthur, what do you remember?")

        self._command(two_people, owner, "people grant ada capability:list_recordings use with approval")
        waiting = self._say(two_people, ada, "list my recordings")
        request = waiting.split("(request ", 1)[1].split(")", 1)[0]
        status, approved = self._command(two_people, owner, f"people approve {request}")
        assert approved.startswith("Approved:")
        assert "no saved recordings" in self._say(two_people, ada, "list my recordings")
        assert "approval" in self._say(two_people, ada, "list my recordings")   # one use, then ask again
        assert two_people.client("POST", "/command", {"command": "people grants"}, ada)[0] == 403
