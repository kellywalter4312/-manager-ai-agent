"""Who owns what - one convention for every resource, and the declared list.

**One convention, every store.** A record that can belong to a person names
that person in a ``person`` field. A record that names nobody is the
installation owner's - which is every record written before people were
modelled, so nothing was migrated and nothing was transferred. The field is
written only for someone other than the owner, so an owner-only installation's
files keep exactly their old shape. Memory records (Phase 13 M1), artifacts,
saved conversation sessions, audit rows and paired devices all follow it, and a
future resource type follows it too: ``owner_of`` and ``stamped`` below are the
whole of what it needs - never a second ownership system.

**Ownership is not permission.** Owning a resource means it is yours by
nature: you reach it without anyone's grant. Anyone else reaches it only
through a grant from the installation's owner (``grants.py``), and using it
under a grant never makes them its owner - a document a delegate revises is
still its owner's. What the owner has not granted, nobody else reaches.

**Every persisted location is declared** in ``RESOURCE_KINDS`` with its rule:

    per record        each record names its person; none named is the owner's
    per person        each person's own file (a profile)
    installation      the installation owner's - reached by others only
                      through a grant on the scope named
    agent             the agent's own identity - never any person's
    through artifact  files owned through the artifact that names them

A test holds every ``Settings`` location to this list, so a store added later
without an ownership rule is caught before it ships.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from src.services.people.person import OWNER

PER_RECORD = "per record"
PER_PERSON = "per person"
INSTALLATION = "installation"
AGENT = "agent"
THROUGH_ARTIFACT = "through artifact"
RULES = (PER_RECORD, PER_PERSON, INSTALLATION, AGENT, THROUGH_ARTIFACT)


def owner_of(record: Any) -> str:
    """The person a record belongs to: the one it names, else the owner."""
    if isinstance(record, Mapping):
        named = record.get("person")
    else:
        named = getattr(record, "person", None)
    named = str(named or "").strip()
    return named or OWNER


def stamped(data: "dict[str, Any]", person: str) -> "dict[str, Any]":
    """``data`` naming ``person`` - unchanged for the owner, whose records name
    nobody (their old shape)."""
    if person and person != OWNER:
        return {**data, "person": person}
    return data


@dataclass(frozen=True)
class ResourceKind:
    kind: str
    holds: str
    rule: str
    settings: "tuple[str, ...]" = ()     # the Settings fields that locate it
    scope_kind: str = ""                 # how anyone else is granted it ("" - not grantable)

    def __post_init__(self) -> None:
        if self.rule not in RULES:
            raise ValueError(f"'{self.rule}' is not an ownership rule - one of {', '.join(RULES)}")

    def describe(self) -> str:
        grant = f"granted as {self.scope_kind}:<name>" if self.scope_kind else "not grantable"
        return f"{self.kind:<20} {self.rule:<16} {grant:<28} {self.holds}"


RESOURCE_KINDS: "dict[str, ResourceKind]" = {}


def register_resource_kind(kind: ResourceKind) -> None:
    RESOURCE_KINDS[kind.kind] = kind


for _resource in (
    # -- a person's own, by record ------------------------------------------------
    ResourceKind("memory", "what each agent remembers - facts, tasks, taught context, workspace visits, preferences",
                 PER_RECORD, ("memory_dir",)),
    ResourceKind("artifact", "documents, images, code, projects, recordings, captures, transcripts, supplied files",
                 PER_RECORD, ("artifacts_dir",), "artifact"),
    ResourceKind("artifact_files", "rendered files an artifact names (generated documents, media assets)",
                 THROUGH_ARTIFACT, ("documents_dir", "media_asset_dir"), "artifact"),
    ResourceKind("conversation_session", "saved conversations", PER_RECORD, ("sessions_dir",)),
    ResourceKind("audit_row", "who an audited action was for (the log itself is the owner's to read)",
                 PER_RECORD, ("action_log_path",)),
    ResourceKind("sign_in", "each person's sign-in code (a hash) and each paired device's token (a hash)",
                 PER_RECORD, ("access_path",)),
    # -- a person's own, by file -------------------------------------------------
    ResourceKind("profile", "who an agent serves: USER.md is the owner's; each person's own under the people dir",
                 PER_PERSON, ("profile_path",)),
    # -- the installation owner's ---------------------------------------------
    ResourceKind("people", "who the installation serves", INSTALLATION, ("people_path",)),
    ResourceKind("grant", "what the owner has granted each person", INSTALLATION, ("grants_path",)),
    ResourceKind("approval", "each request for the owner's approval, and the answer", INSTALLATION,
                 ("approvals_path",)),
    ResourceKind("mailbox", "the external mail account the installation is connected to", INSTALLATION,
                 ("gmail_credentials_path", "gmail_token_path"), "account"),
    ResourceKind("provider_credential", "API keys and accounts for providers - used, never shown to anyone",
                 INSTALLATION, ("accounts_path",)),
    ResourceKind("connection", "declared services, sites and the devices behind them", INSTALLATION,
                 ("services_path", "sites_path"), "connection"),
    ResourceKind("ecosystem_state", "observations, watches, live views, groups, capture and sensitivity policy, "
                 "supervised work", INSTALLATION, ("ecosystem_dir",), "capability"),
    ResourceKind("knowledge", "the documents settled questions are answered from", INSTALLATION,
                 ("knowledge_dir",), "capability"),
    ResourceKind("schedule", "the owner's schedule", INSTALLATION, ("schedule_path",)),
    ResourceKind("governance", "governed configuration, the evolution ledger, staged and backed-up specialists",
                 INSTALLATION, ("governed_config_path", "evolution_ledger_path", "evolution_staging_dir",
                                "evolution_backups_dir")),
    ResourceKind("system_state", "what the heartbeat processed, generated reports, the served page's TLS keys",
                 INSTALLATION, ("state_path", "reports_dir", "tls_dir")),
    ResourceKind("local_model", "local language and vision models", INSTALLATION,
                 ("local_model_path", "local_vision_model_path", "local_vision_projector_path")),
    # -- an agent's own ---------------------------------------------------------
    ResourceKind("agent_identity", "SOUL.md and IDENTITY.md - who each agent is, never copied per person",
                 AGENT, ("soul_path", "identity_path", "identities_dir")),
):
    register_resource_kind(_resource)


def kind_for_setting(field_name: str) -> "ResourceKind | None":
    return next((k for k in RESOURCE_KINDS.values() if field_name in k.settings), None)
