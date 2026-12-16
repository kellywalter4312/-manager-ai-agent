"""How a person proves who they are - the authentication methods, kept apart
from recognising them and from what they may do.

Three questions this project never answers with one check:

    recognition      who Alfred *believes* is there - a voice that sounds
                     familiar, a face a camera saw. A hint at most: it may
                     shape a greeting, never open anything. ``RecognitionSignal``
                     is its type, and no function here turns one into proof.
    authentication   what *evidence verifies* that person - a code only they
                     were given, a token only their device holds. Each method
                     says which factor it is and how much assurance it can
                     confer; a door records which methods a request presented.
    authorization    what that person may *do* - ``src/services/authority/``.
                     Proving who you are never decides it: an authenticated
                     member is still a member.

**Methods are an open registry.** Each one declares its factor (knowledge,
possession, inherence, behaviour, the local machine), the assurance it can
confer, what it keeps (never raw biometric material) and whether it is
implemented here. A method not built yet is still declared - with what it
needs and when it is planned - so adding it later is one door that presents it
and verifies it against this contract, never a change to people, grants or the
resolver. A declared-but-unbuilt method cannot be recorded as presented:
``require_implemented`` raises ``MethodUnavailable`` for it, and
``assurance_for`` counts it as nothing. Nothing here simulates success.

**Biometrics belong to the device.** Fingerprint and face are planned through
platform authenticators (a passkey unlocked by the device's own biometric
prompt): the biometric never leaves the person's device and Alfred keeps only a
public key. Camera face recognition and voice speaker matching are recognition
until a liveness-checked verifier exists - Phase 14 for the perception, Phase
15 for production hardening.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Iterable


class Factor(str, Enum):
    KNOWLEDGE = "knowledge"        # something only they know (a code, a PIN)
    POSSESSION = "possession"      # something only they hold (a device token, a security key)
    INHERENCE = "inherence"        # something they are (a fingerprint, a face) - device-verified
    BEHAVIOUR = "behaviour"        # how they act (typing rhythm) - never alone
    LOCAL = "local"                # the machine the installation runs on, under the operating system's sign-in


class Assurance(IntEnum):
    """How strongly a request's person is established - ordered, so a rule can
    ask for "at least" one level."""

    NONE = 0                  # not authenticated (or only recognised)
    SINGLE_FACTOR = 1         # one verified factor
    MULTI_FACTOR = 2          # two verified factors of different kinds
    PHISHING_RESISTANT = 3    # a device-bound cryptographic credential (a passkey)

    @classmethod
    def parse(cls, value: "str | int | Assurance") -> "Assurance":
        if isinstance(value, Assurance):
            return value
        if isinstance(value, int):
            return cls(value)
        text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {"none": cls.NONE, "single": cls.SINGLE_FACTOR, "single_factor": cls.SINGLE_FACTOR,
                   "multi": cls.MULTI_FACTOR, "multi_factor": cls.MULTI_FACTOR, "mfa": cls.MULTI_FACTOR,
                   "phishing_resistant": cls.PHISHING_RESISTANT, "strongest": cls.PHISHING_RESISTANT}
        if text not in aliases:
            raise ValueError(f"'{value}' is not an assurance level - one of: none, single, multi, phishing-resistant")
        return aliases[text]

    @property
    def label(self) -> str:
        return self.name.lower().replace("_", "-")


IMPLEMENTED = "implemented"
NOT_AVAILABLE = "not available"


class MethodUnavailable(RuntimeError):
    """Raised when a method that is not built here is offered as proof."""


@dataclass(frozen=True)
class AuthenticationMethod:
    method_id: str
    label: str
    factor: Factor
    confers: Assurance
    status: str
    keeps: str                       # what is retained - never the secret, never raw biometric material
    presented_by: str = ""           # which door presents it today
    needs: str = ""                  # what an unbuilt method requires
    planned: str = ""                # where it is planned, honestly
    recognition_only: bool = False   # a signal that can never be proof on its own

    @property
    def implemented(self) -> bool:
        return self.status == IMPLEMENTED

    def describe(self) -> str:
        head = f"{self.method_id:<19} {self.factor.value:<10} {self.confers.label:<18} {self.status}"
        if self.implemented:
            return f"{head} - presented by {self.presented_by}; keeps {self.keeps}"
        tail = "recognition only, never proof on its own; " if self.recognition_only else ""
        return f"{head} - {tail}needs {self.needs}; planned {self.planned}"


_METHODS: "dict[str, AuthenticationMethod]" = {}


def register_method(method: AuthenticationMethod) -> None:
    """Declare a method. A new one is a row here plus the door that presents
    it - never a change to people, grants or authorization."""
    if not method.method_id.strip():
        raise ValueError("an authentication method needs an id")
    if method.recognition_only and method.confers > Assurance.NONE:
        raise ValueError(f"'{method.method_id}' is recognition only and cannot confer assurance")
    _METHODS[method.method_id] = method


def method(method_id: str) -> "AuthenticationMethod | None":
    return _METHODS.get(str(method_id or "").strip())


def declared_methods() -> "tuple[AuthenticationMethod, ...]":
    return tuple(_METHODS.values())


def require_implemented(method_id: str) -> AuthenticationMethod:
    """The method, when it is built here - else ``MethodUnavailable``. A door
    calls this before recording that a request presented ``method_id``."""
    found = method(method_id)
    if found is None:
        raise MethodUnavailable(f"no authentication method '{method_id}' is declared")
    if not found.implemented:
        raise MethodUnavailable(f"'{method_id}' is declared but not available here: needs {found.needs}")
    return found


def assurance_for(presented: Iterable[str]) -> Assurance:
    """The assurance a request carries from the methods it actually presented.
    Unknown, unbuilt and recognition-only methods count for nothing; two
    implemented methods of different factors make it multi-factor."""
    verified = [m for m in (method(p) for p in presented) if m is not None and m.implemented and not m.recognition_only]
    if not verified:
        return Assurance.NONE
    best = max(m.confers for m in verified)
    if len({m.factor for m in verified}) >= 2:
        best = max(best, Assurance.MULTI_FACTOR)
    return Assurance(best)


@dataclass(frozen=True)
class RecognitionSignal:
    """Who Alfred *believes* is present, and from what - a voice, a face, a
    habit. Deliberately not convertible to authentication: nothing in this
    module or the authority resolver accepts one as proof, whatever its
    confidence."""

    person: str
    method_id: str
    confidence: float = 0.0
    notes: "tuple[str, ...]" = field(default=())

    @property
    def proves_anything(self) -> bool:
        return False


# -- what exists here today -----------------------------------------------------

for _declared in (
    AuthenticationMethod(
        "access_code", "a sign-in code issued to one person", Factor.KNOWLEDGE, Assurance.SINGLE_FACTOR, IMPLEMENTED,
        keeps="a salted PBKDF2-SHA256 hash and a SHA-256 lookup key - never the code",
        presented_by="the served page's sign-in (POST /session)"),
    AuthenticationMethod(
        "device_token", "a bearer token issued to one device", Factor.POSSESSION, Assurance.SINGLE_FACTOR, IMPLEMENTED,
        keeps="the token's SHA-256 - never the token",
        presented_by="a device's Authorization header, limited to its scopes"),
    AuthenticationMethod(
        "local_process", "the machine the installation runs on", Factor.LOCAL, Assurance.SINGLE_FACTOR, IMPLEMENTED,
        keeps="nothing - the operating system's own sign-in is the proof",
        presented_by="the terminal, the heartbeat and the tick (always the installation's owner)"),
    # -- declared, not built: each one an extension point, never a simulation --
    AuthenticationMethod(
        "passkey", "a passkey or FIDO2 security key", Factor.POSSESSION, Assurance.PHISHING_RESISTANT, NOT_AVAILABLE,
        keeps="a public key and a signature counter",
        needs="a WebAuthn verifier library and an HTTPS origin the browser trusts", planned="Phase 13 M4 / Phase 15"),
    AuthenticationMethod(
        "platform_biometric", "fingerprint or face unlocking a passkey on the person's own device", Factor.INHERENCE,
        Assurance.PHISHING_RESISTANT, NOT_AVAILABLE,
        keeps="nothing biometric - the device verifies; the installation keeps only the passkey's public key",
        needs="the passkey method with user verification required", planned="Phase 15"),
    AuthenticationMethod(
        "face_recognition", "a camera recognising a face", Factor.INHERENCE, Assurance.NONE, NOT_AVAILABLE,
        keeps="nothing until consented templates exist", recognition_only=True,
        needs="a face model, liveness detection and per-person observation consent", planned="Phase 14 (perception)"),
    AuthenticationMethod(
        "voice_speaker", "a voice recognised as a person's", Factor.INHERENCE, Assurance.NONE, NOT_AVAILABLE,
        keeps="nothing until consented voiceprints exist", recognition_only=True,
        needs="a speaker-verification model with anti-spoofing and per-person consent", planned="Phase 14"),
    AuthenticationMethod(
        "iris", "an iris scan", Factor.INHERENCE, Assurance.NONE, NOT_AVAILABLE,
        keeps="nothing", recognition_only=True,
        needs="dedicated hardware that reports a verified result", planned="Phase 14 or later"),
    AuthenticationMethod(
        "behavioural", "how a person types, speaks or moves", Factor.BEHAVIOUR, Assurance.NONE, NOT_AVAILABLE,
        keeps="nothing", recognition_only=True,
        needs="a consented behavioural model - only ever a risk signal", planned="Phase 15"),
    AuthenticationMethod(
        "totp", "a one-time code from an authenticator app", Factor.POSSESSION, Assurance.SINGLE_FACTOR, NOT_AVAILABLE,
        keeps="an encrypted shared secret", needs="enrolment, a TOTP verifier and secret storage",
        planned="Phase 13 M4"),
    AuthenticationMethod(
        "recovery_code", "a one-time recovery code", Factor.KNOWLEDGE, Assurance.SINGLE_FACTOR, NOT_AVAILABLE,
        keeps="hashes of unused codes",
        needs="issuing and consuming one-time codes (today the owner reissues a person's code)",
        planned="Phase 13 M4"),
):
    register_method(_declared)

# The recovery that exists today, stated where the methods are listed.
RECOVERY_TODAY = (
    "a person who loses their code is issued a new one by the owner (people code <id>), which ends the old one",
    "a lost device is revoked by the owner, and its token stops working at once",
    "the owner's own code is reissued on the machine the installation runs on - the local factor",
)
