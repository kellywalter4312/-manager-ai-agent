"""What a grant, a refusal or a decision is about - a typed reference.

A scope is a kind and a name: ``agent:Arthur``, ``capability:create_artifact``,
``artifact:3f9c2a1b7d0e``, ``connection:living-room-lamp``, ``account:mailbox``.
Kinds are an open registry, so a future kind of resource, a team-wide tool or
a new sort of device is one ``register_scope_kind`` row - never a new
permission system.

Each kind says which operations mean something for it. A grant names one or
more of them (or ``*``, every operation of that one scope), so "may read this
document" and "may revise this document" stay different permissions.
``connection`` is open-ended on purpose: a connection's operations are its own
(``turn_on``, ``read``, ``list_messages``), and a grant names them as the
connection does.

Administration is a kind too, and the one kind nobody can be granted here:
managing people, grants and the owner's policies is the installation owner's.
"""

from __future__ import annotations

from dataclasses import dataclass

ANY = "*"


@dataclass(frozen=True)
class ScopeKind:
    kind: str
    describes: str
    operations: "tuple[str, ...]" = ()     # empty: open - the resource names its own
    grantable: bool = True


_KINDS: "dict[str, ScopeKind]" = {}


def register_scope_kind(kind: ScopeKind) -> None:
    name = kind.kind.strip().lower()
    if not name or ":" in name:
        raise ValueError("a scope kind is a non-empty name without ':'")
    _KINDS[name] = ScopeKind(name, kind.describes, tuple(kind.operations), kind.grantable)


def scope_kind(kind: str) -> "ScopeKind | None":
    return _KINDS.get(str(kind or "").strip().lower())


def scope_kinds() -> "tuple[ScopeKind, ...]":
    return tuple(_KINDS.values())


@dataclass(frozen=True)
class Scope:
    kind: str
    name: str

    def __post_init__(self) -> None:
        kind = str(self.kind or "").strip().lower()
        name = " ".join(str(self.name or "").split())
        if not kind or not name:
            raise ValueError("a scope needs a kind and a name")
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "name", name)

    def __str__(self) -> str:
        return f"{self.kind}:{self.name}"

    @property
    def key(self) -> str:
        """Comparison form: names match regardless of case (agents and
        capabilities are named for people to say)."""
        return f"{self.kind}:{self.name.lower()}"

    def covers(self, other: "Scope") -> bool:
        """Whether a grant on this scope reaches ``other``: the same kind, and
        the same name or ``*`` (every scope of that kind)."""
        return self.kind == other.kind and (self.name == ANY or self.name.lower() == other.name.lower())

    @classmethod
    def parse(cls, text: str) -> "Scope":
        kind, sep, name = str(text or "").strip().partition(":")
        if not sep:
            raise ValueError(f"'{text}' is not a scope - write kind:name, e.g. capability:create_artifact")
        if scope_kind(kind) is None:
            known = ", ".join(sorted(k.kind for k in scope_kinds()))
            raise ValueError(f"'{kind}' is not a kind of scope here - known: {known}")
        return cls(kind, name)


def valid_operations(scope: Scope, operations: "tuple[str, ...]") -> "tuple[str, ...]":
    """``operations`` normalised and checked against the scope's kind -
    ``ValueError`` for one the kind does not have."""
    kind = scope_kind(scope.kind)
    if kind is None:
        raise ValueError(f"'{scope.kind}' is not a kind of scope here")
    wanted = tuple(dict.fromkeys(o.strip().lower() for o in operations if str(o).strip())) or (ANY,)
    if kind.operations:
        unknown = [o for o in wanted if o != ANY and o not in kind.operations]
        if unknown:
            raise ValueError(f"{scope.kind} has no operation {', '.join(unknown)} - it has: "
                             f"{', '.join(kind.operations)} (or *)")
    return wanted


for _kind in (
    ScopeKind("agent", "talking with, and handing work to, one agent (the Manager is everyone's)", ("engage",)),
    ScopeKind("capability", "one capability, whichever agent performs it", ("use",)),
    ScopeKind("tool", "one tool an agent works through", ("use",)),
    ScopeKind("artifact", "one artifact - a document, image, project, recording, capture or supplied file",
              ("read", "write")),
    ScopeKind("account", "an external account the installation holds, such as the mailbox", ("read", "send")),
    ScopeKind("connection", "a declared service, site or device - operations as the connection names them"),
    ScopeKind("admin", "administering the installation - people, grants, policies, the Control Center",
              ("manage",), grantable=False),
):
    register_scope_kind(_kind)
