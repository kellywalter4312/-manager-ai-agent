"""People: who Alfred serves (Phase 13, multi-user and identity infrastructure).

A person is a principal: the one on whose behalf a request runs. Agents keep
their own canonical identities (SOUL.md, IDENTITY.md); a person has their own
profile (USER.md for the installation's owner) and their own memories, and the
acting person travels with every request so each store can tell whose it is.
"""

from src.services.people.acting import acting_as, acting_person, is_owner_acting
from src.services.people.person import MEMBER, OWNER, ROLES, Person, PersonError, valid_person_id
from src.services.people.registry import PeopleRegistry

__all__ = [
    "MEMBER", "OWNER", "ROLES", "Person", "PersonError", "PeopleRegistry",
    "acting_as", "acting_person", "is_owner_acting", "valid_person_id",
]
