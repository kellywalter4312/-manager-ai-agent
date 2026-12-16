"""Authority: ownership, delegated grants, approvals and the one resolver
every boundary asks. See ``resolver.py`` for the decision and ``gates.py`` for
where it is enforced."""

from src.services.authority.approvals import ApprovalBook, ApprovalRequest
from src.services.authority.gates import (
    ADMINISTRATIVE_ACCESS,
    DELEGATED_ACCESS,
    PERSON_ACCESS,
    PERSONAL_ACCESS,
    RESOURCE_ACCESS,
    AccessRefused,
    agent_refusal,
    capability_authority,
    capability_refusal,
    decide,
    require,
    tool_refusal,
)
from src.services.authority.grants import Grant, GrantError, GrantStore, principals_of
from src.services.authority.ownership import RESOURCE_KINDS, ResourceKind, owner_of, stamped
from src.services.authority.resolver import Authority, Decision
from src.services.authority.scope import Scope, ScopeKind, register_scope_kind, scope_kinds

__all__ = [
    "ADMINISTRATIVE_ACCESS", "DELEGATED_ACCESS", "PERSON_ACCESS", "PERSONAL_ACCESS", "RESOURCE_ACCESS",
    "AccessRefused", "ApprovalBook", "ApprovalRequest", "Authority", "Decision", "Grant", "GrantError", "GrantStore",
    "RESOURCE_KINDS", "ResourceKind", "Scope", "ScopeKind", "agent_refusal", "capability_authority",
    "capability_refusal", "decide", "owner_of", "principals_of", "register_scope_kind", "require", "scope_kinds",
    "stamped", "tool_refusal",
]
