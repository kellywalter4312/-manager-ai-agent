"""Who may use the served door, and how each request proves it (audit D7).

The served page (``scripts/serve_ui.py``) is a second door into the one
running system: it can talk, run Control Center commands, upload files and
answer the confirmation gate with "yes". Until 2026-12-14 it asked nothing of
a request. Any page open in the owner's browser could POST to it - a
cross-site "simple" request needs no CORS permission to be *sent* - so another
site could say "turn the heater off" and then "yes". Started with
``--host 0.0.0.0``, any device on the network could do the same. A loopback
bind does not prevent either.

This module decides, for every request, whether it may proceed. It holds no
HTTP machinery (``src/`` never imports a server); the served door asks it.

    authentication   the owner proves who they are once with an access code
                     printed by the server (stored here only as a salted
                     hash) and receives a session - an HttpOnly, SameSite=
                     Strict cookie, idle- and age-limited. A device (glasses,
                     a phone held up to an anchor) carries a bearer token the
                     owner issued for it, also stored only as a hash.
    validation       the Host header must be one this server answers to (a
                     rebound DNS name is refused); a body is accepted only as
                     JSON (a cross-site form or text/plain post is refused
                     before it is read); a write's Origin must be this server.
    authorization    an owner session may use every route. A device token may
                     use only what its scopes name - ``input`` is POST /input
                     and nothing else - so a token on a pair of glasses can
                     never send a message, run a command or say "yes".
    CSRF             a cookie-authenticated write must also carry the
                     session's own token in a header, which another origin
                     cannot read and so cannot send.

Confirmation-gated actions are reached only through writes, and every write
needs one of the two proofs above - so no unauthenticated client and no other
origin can trigger one. A server built without a gate refuses everything.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from src.services.audit.action_log import record_owner_state_write, unchanged_on_disk
from src.services.people.person import OWNER

SCHEMA_VERSION = 1

SESSION_COOKIE = "door_session"
CSRF_HEADER = "X-Door-CSRF"

# A session ends after this long unused, and after this long whatever happens.
IDLE_SECONDS = 12 * 3600
ABSOLUTE_SECONDS = 7 * 24 * 3600

# Wrong access codes tolerated from one client inside the window, then 429.
LOGIN_FAILURES_ALLOWED = 5
LOGIN_WINDOW_SECONDS = 600

_PBKDF2_ROUNDS = 200_000

# Requests anyone may make: the sign-in page, asking whether one is signed
# in, signing in, and signing out (harmless without a session).
PUBLIC_ROUTES: "tuple[tuple[str, str], ...]" = (
    ("GET", "/login"),
    ("GET", "/session"),
    ("POST", "/session"),
    ("POST", "/session/end"),
)

# Phase 13: what a person other than the installation's owner may reach - the
# page, talking, hearing a reply, translating text (ledger P13-M1), and since
# the second milestone their own files: uploading one, and opening an artifact
# or project file. Artifacts are owned per person, and the store behind those
# routes shows each person only their own and what the owner granted them
# (src/services/artifacts/person_scope.py), so the route is open and the
# resource decides. Still the owner's alone: administrative commands, the
# owner's status and action log, live views, anchors, the shared recording
# session, avatar/voice/environment changes and workspace moves - which change
# agents everyone shares (ledger P13-M2).
# Exact routes - never the prefix rule ``_route_matches`` applies to a path
# ending in "/", which would make the page root "/" admit every GET.
MEMBER_ROUTES: "frozenset[tuple[str, str]]" = frozenset({
    ("GET", "/"),
    ("GET", "/snapshot.json"),
    ("POST", "/message"),
    ("POST", "/speech"),
    ("POST", "/translate/text"),
    ("POST", "/upload"),
})
# The page's own static assets, and a person's own artifact and project files.
MEMBER_PREFIXES: "tuple[tuple[str, str], ...]" = (
    ("GET", "/vendor/"), ("GET", "/artifact/"), ("GET", "/project/"))


def member_may(method: str, path: str) -> bool:
    """Whether this route is open to someone signed in who is not the owner.
    The one answer: the gate refuses by it, and the served page is told it, so
    a member is never shown a control that could only be refused."""
    return (method, path) in MEMBER_ROUTES or any(
        method == m and path.startswith(prefix) for m, prefix in MEMBER_PREFIXES)

# What a device token can be scoped to, as (method, path or path prefix
# ending in "/"). Open: a new kind of device joins by naming the scopes it
# needs, never by a new branch here.
DEVICE_SCOPES: "dict[str, tuple[tuple[str, str], ...]]" = {
    "input": (("POST", "/input"),),
    "anchors": (("GET", "/anchors.json"), ("GET", "/anchor/")),
    "views": (("GET", "/live.json"), ("GET", "/live/")),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalise_code(code: object) -> str:
    """An access code as typed - spaces, dashes and case ignored."""
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def _new_code() -> str:
    raw = base64.b32encode(secrets.token_bytes(15)).decode("ascii").rstrip("=")[:20]
    return "-".join(raw[i:i + 5] for i in range(0, 20, 5))


def _hash_code(code: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", normalise_code(code).encode("utf-8"), salt, _PBKDF2_ROUNDS).hex()


def _lookup_key(code: str) -> str:
    """Which stored code to check a typed one against - a fast, unsalted
    digest, so signing in costs one slow hash however many people there are.
    Safe to keep: a code is 100 random bits, far beyond guessing from a
    digest; the salted slow hash beside it is still what is verified."""
    return hashlib.sha256(b"door-code-lookup-v1:" + normalise_code(code).encode("utf-8")).hexdigest()


class AccessError(ValueError):
    """A request to change the access record that cannot be honoured."""


class AccessStore:
    """The durable access record: the owner's code and the device tokens -
    never either in the clear. Read fresh and written whole, atomically."""

    def __init__(self, path: "str | Path") -> None:
        self._path = Path(path)
        self._lock = threading.Lock()
        self._code_ids: "tuple[tuple[int, int], dict[str, str | None]] | None" = None

    @property
    def path(self) -> Path:
        return self._path

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"schema_version": SCHEMA_VERSION, "owner": None, "devices": []}
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
            raise AccessError(f"{self._path} is not an access record this version can read")
        data.setdefault("devices", [])
        # Phase 13: "people" (other people's sign-in codes, keyed by person id,
        # each only a salted hash) is added only when one is first issued, so an
        # owner-only access record keeps exactly its old shape.
        return data

    def _save(self, data: dict) -> None:
        text = json.dumps(data, indent=2)
        if unchanged_on_disk(self._path, text):
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, self._path)
        # P11X-05: the owner's code and the device tokens are owner state.
        record_owner_state_write("access")

    # -- the owner's code -------------------------------------------------

    def has_owner_code(self) -> bool:
        with self._lock:
            return bool(self._load().get("owner"))

    def issue_owner_code(self) -> str:
        """A new access code, returned once and stored only as its hash. Any
        earlier code stops working."""
        code = _new_code()
        salt = secrets.token_bytes(16)
        with self._lock:
            data = self._load()
            data["owner"] = {"salt": salt.hex(), "hash": _hash_code(code, salt), "issued_at": _now_iso()}
            self._save(data)
        return code

    # -- people other than the owner (Phase 13) ----------------------------------

    def issue_person_code(self, person_id: str) -> str:
        """A sign-in code for one person, returned once and stored only as its
        hash. Any earlier code of theirs stops working. The owner's code is
        ``issue_owner_code``'s, as it always was."""
        if person_id == OWNER:
            return self.issue_owner_code()
        code = _new_code()
        salt = secrets.token_bytes(16)
        with self._lock:
            data = self._load()
            data.setdefault("people", {})[person_id] = {"salt": salt.hex(), "hash": _hash_code(code, salt),
                                                        "lookup": _lookup_key(code), "issued_at": _now_iso()}
            self._save(data)
        return code

    def people_with_codes(self) -> "frozenset[str]":
        """Which people (other than the owner) hold a working code - ids only."""
        with self._lock:
            return frozenset(self._load().get("people", {}))

    def code_id(self, person_id: str) -> "str | None":
        """Which issue of this person's code is the working one - an id that
        changes every time a code is issued and is None when they hold none.
        It is the code's salt, never anything a code could be found from. Asked
        on every signed-in request, so the record is read again only when the
        file has changed."""
        try:
            found = self._path.stat()
        except FileNotFoundError:
            return None
        stamp = (found.st_mtime_ns, found.st_size)
        with self._lock:
            if self._code_ids is None or self._code_ids[0] != stamp:
                data = self._load()
                ids = {p: e.get("salt") for p, e in data.get("people", {}).items()}
                ids[OWNER] = (data.get("owner") or {}).get("salt")
                self._code_ids = (stamp, ids)
            return self._code_ids[1].get(person_id)

    def revoke_person_code(self, person_id: str) -> bool:
        with self._lock:
            data = self._load()
            if data.get("people", {}).pop(person_id, None) is None:
                return False
            self._save(data)
        return True

    def person_for_code(self, code: object) -> "str | None":
        """Whose code this is - the owner's, another person's - or None."""
        if not normalise_code(code):
            return None
        if self.check_owner_code(code):
            return OWNER
        with self._lock:
            people = dict(self._load().get("people", {}))
        lookup = _lookup_key(str(code))
        # One candidate by its lookup key; a code issued before lookup keys
        # existed (Phase 13 M1) is still checked, among those alone.
        candidates = [(p, e) for p, e in people.items() if e.get("lookup") == lookup] or [
            (p, e) for p, e in people.items() if not e.get("lookup")]
        for person_id, entry in candidates:
            given = _hash_code(str(code), bytes.fromhex(entry.get("salt", "")))
            if hmac.compare_digest(given, entry.get("hash", "")):
                return person_id
        return None

    def check_owner_code(self, code: object) -> bool:
        with self._lock:
            owner = self._load().get("owner")
        if not owner or not normalise_code(code):
            return False
        expected = owner.get("hash", "")
        given = _hash_code(str(code), bytes.fromhex(owner.get("salt", "")))
        return hmac.compare_digest(given, expected)

    # -- device tokens ----------------------------------------------------

    def issue_device(self, name: str, scopes: Iterable[str], person: str = OWNER) -> str:
        """A bearer token for a device, returned once and stored only as its
        hash. Each scope must be one ``DEVICE_SCOPES`` names."""
        name = " ".join(str(name or "").split())
        wanted = tuple(dict.fromkeys(s.strip().lower() for s in scopes if str(s).strip()))
        if not name:
            raise AccessError("a device needs a name")
        if not wanted:
            raise AccessError(f"name at least one scope: {', '.join(sorted(DEVICE_SCOPES))}")
        unknown = [s for s in wanted if s not in DEVICE_SCOPES]
        if unknown:
            raise AccessError(f"unknown scope(s) {', '.join(unknown)} - known: {', '.join(sorted(DEVICE_SCOPES))}")
        token = secrets.token_urlsafe(32)
        with self._lock:
            data = self._load()
            if any(d["name"] == name and not d.get("revoked_at") for d in data["devices"]):
                raise AccessError(f"a device called '{name}' already has a token - revoke it first")
            device = {"name": name, "token_sha256": _sha256(token), "scopes": list(wanted),
                      "issued_at": _now_iso(), "revoked_at": None}
            if person != OWNER:
                # Phase 13: whose device this is - absent for the owner's, as before.
                device["person"] = person
            data["devices"].append(device)
            self._save(data)
        return token

    def revoke_device(self, name: str) -> bool:
        name = " ".join(str(name or "").split())
        with self._lock:
            data = self._load()
            hit = False
            for device in data["devices"]:
                if device["name"] == name and not device.get("revoked_at"):
                    device["revoked_at"] = _now_iso()
                    hit = True
            if hit:
                self._save(data)
        return hit

    def devices(self) -> "list[dict]":
        """Every device ever issued a token - name, scopes, when - never a
        token or its hash."""
        with self._lock:
            return [{**{k: d.get(k) for k in ("name", "scopes", "issued_at", "revoked_at")},
                     "person": d.get("person") or OWNER}
                    for d in self._load()["devices"]]

    def device_for(self, token: str) -> "dict | None":
        digest = _sha256(token)
        with self._lock:
            for device in self._load()["devices"]:
                if not device.get("revoked_at") and hmac.compare_digest(device["token_sha256"], digest):
                    return {"name": device["name"], "scopes": tuple(device["scopes"]),
                            "person": device.get("person") or OWNER}
        return None


@dataclass
class DoorSession:
    session_id: str
    csrf: str
    created: float
    last_seen: float
    # Phase 13: whose session this is, and the role they signed in with.
    person: str = OWNER
    role: str = OWNER
    # Phase 13 M2: the authentication methods that opened it
    # (src/services/authentication) - a sign-in code, today.
    methods: "tuple[str, ...]" = ("access_code",)
    # Final integrated review: which issue of their code opened it
    # (``AccessStore.code_id``). A code is replaced because the old one is
    # lost or known to someone else - so what it opened ends with it.
    code_id: str = ""


class SessionBook:
    """Signed-in sessions, held in this process only: a restart signs
    everyone out, which is the safe direction to fail."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic,
                 idle_seconds: float = IDLE_SECONDS, absolute_seconds: float = ABSOLUTE_SECONDS) -> None:
        self._clock = clock
        self._idle = idle_seconds
        self._absolute = absolute_seconds
        self._sessions: "dict[str, DoorSession]" = {}
        self._lock = threading.Lock()

    def open(self, person: str = OWNER, role: str = OWNER, code_id: str = "") -> DoorSession:
        now = self._clock()
        session = DoorSession(secrets.token_urlsafe(32), secrets.token_urlsafe(32), now, now, person, role,
                              code_id=code_id)
        with self._lock:
            self._sessions[session.session_id] = session
        return session

    def get(self, session_id: "str | None") -> "DoorSession | None":
        if not session_id:
            return None
        now = self._clock()
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if now - session.last_seen > self._idle or now - session.created > self._absolute:
                del self._sessions[session_id]
                return None
            session.last_seen = now
            return session

    def close(self, session_id: "str | None") -> None:
        with self._lock:
            self._sessions.pop(session_id or "", None)

    def close_all(self) -> None:
        with self._lock:
            self._sessions.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._sessions)


class LoginThrottle:
    """Wrong codes counted per client; past the limit, sign-in waits."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic,
                 allowed: int = LOGIN_FAILURES_ALLOWED, window: float = LOGIN_WINDOW_SECONDS) -> None:
        self._clock = clock
        self._allowed = allowed
        self._window = window
        self._failures: "dict[str, list[float]]" = {}
        self._lock = threading.Lock()

    def _recent(self, client: str) -> "list[float]":
        cutoff = self._clock() - self._window
        kept = [t for t in self._failures.get(client, []) if t > cutoff]
        self._failures[client] = kept
        return kept

    def blocked(self, client: str) -> bool:
        with self._lock:
            return len(self._recent(client)) >= self._allowed

    def failed(self, client: str) -> None:
        with self._lock:
            self._recent(client).append(self._clock())

    def succeeded(self, client: str) -> None:
        with self._lock:
            self._failures.pop(client, None)


@dataclass(frozen=True)
class Principal:
    kind: str                      # "owner", "person" (anyone else signed in) or "device"
    name: str
    scopes: "frozenset[str]" = frozenset()
    session: "DoorSession | None" = None
    # Phase 13: the person this request runs for, and their role. The served
    # door sets the acting person from this for the whole request.
    person: str = OWNER
    role: str = OWNER
    # Phase 13 M2: how this request proved who it is - the authentication
    # methods it presented, never a recognition signal.
    methods: "tuple[str, ...]" = ()


@dataclass(frozen=True)
class Verdict:
    allowed: bool
    status: int = 200
    reason: str = ""
    principal: "Principal | None" = None
    redirect: "str | None" = None


def _header(headers: Mapping[str, str], name: str) -> str:
    getter = getattr(headers, "get", None)
    value = getter(name) if getter is not None else None
    if value is None and getter is not None:
        value = getter(name.lower())
    return str(value or "").strip()


def cookie_value(headers: Mapping[str, str], name: str) -> "str | None":
    for part in _header(headers, "Cookie").split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key == name:
            return value
    return None


def _route_matches(method: str, path: str, allowed: "Iterable[tuple[str, str]]") -> bool:
    for want_method, want_path in allowed:
        if method != want_method:
            continue
        if want_path.endswith("/") and path.startswith(want_path):
            return True
        if path == want_path:
            return True
    return False


@dataclass
class DoorGate:
    """The one decision every served request passes through."""

    store: AccessStore
    allowed_hosts: "frozenset[str]"
    secure: bool = False
    sessions: SessionBook = field(default_factory=SessionBook)
    throttle: LoginThrottle = field(default_factory=LoginThrottle)
    # Phase 13: who exists and in what role (src/services/people/registry.py).
    # None - a gate built before people were modelled - admits the owner only.
    people: Any = None
    # Phase 13 M2: who decides what each admitted person may do
    # (src/services/authority). Handed to every request the gate admits for
    # someone other than the owner; None - only what is theirs by nature.
    authority: Any = None

    def _role_of(self, person: str) -> "str | None":
        """The role of an active person, or None (unknown, revoked, or no
        registry to say)."""
        if person == OWNER:
            return OWNER
        if self.people is None:
            return None
        found = self.people.active(person)
        return found.role if found is not None else None

    @property
    def scheme(self) -> str:
        return "https" if self.secure else "http"

    # -- the check ----------------------------------------------------------

    def check(self, method: str, path: str, headers: Mapping[str, str]) -> Verdict:
        method = str(method or "").upper()
        path_only = str(path or "").split("?", 1)[0]
        host = _header(headers, "Host").lower()
        if not host or host not in self.allowed_hosts:
            return Verdict(False, 421, "this server does not answer to that host name")

        if method == "POST":
            kind = _header(headers, "Content-Type").split(";", 1)[0].strip().lower()
            if kind != "application/json":
                return Verdict(False, 415, "requests to this server must be sent as application/json")

        origin = _header(headers, "Origin")
        own_origin = f"{self.scheme}://{host}"
        if origin and origin.lower() != own_origin:
            return Verdict(False, 403, "requests from another site are refused")
        # A write another site's page sent, as the browser itself reports it.
        # (A GET navigation from elsewhere is allowed to reach the sign-in
        # page; the SameSite=Strict cookie never rides along with it.)
        if method == "POST" and _header(headers, "Sec-Fetch-Site").lower() == "cross-site":
            return Verdict(False, 403, "requests from another site are refused")

        if _route_matches(method, path_only, PUBLIC_ROUTES):
            return Verdict(True, principal=self._session_principal(headers))

        authorization = _header(headers, "Authorization")
        if authorization:
            scheme, _sep, token = authorization.partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                return Verdict(False, 401, "unsupported authorization")
            device = self.store.device_for(token.strip())
            if device is None:
                return Verdict(False, 401, "that device token is not valid (unknown or revoked)")
            device_role = self._role_of(device["person"])
            if device_role is None:
                return Verdict(False, 401, "that device's person is no longer here")
            scopes = frozenset(device["scopes"])
            permitted = [route for scope in scopes for route in DEVICE_SCOPES.get(scope, ())]
            if not _route_matches(method, path_only, permitted):
                return Verdict(False, 403, f"device '{device['name']}' is not authorised for {method} {path_only}")
            return Verdict(True, principal=Principal("device", device["name"], scopes,
                                                     person=device["person"], role=device_role,
                                                     methods=("device_token",)))

        principal = self._session_principal(headers)
        if principal is None:
            if method == "GET" and path_only == "/":
                return Verdict(False, 303, "sign in first", redirect="/login")
            return Verdict(False, 401, "sign in first")

        if principal.role != OWNER and not member_may(method, path_only):
            return Verdict(False, 403, f"{method} {path_only} is not open to a {principal.role} yet")

        if method == "POST":
            # Every browser sends Origin on a POST; a cookie-authenticated
            # write without one did not come from this page.
            if not origin:
                return Verdict(False, 403, "a signed-in write must come from this server's own page")
            given = _header(headers, CSRF_HEADER)
            if not given or not hmac.compare_digest(given, principal.session.csrf):
                return Verdict(False, 403, "missing or wrong request token - reload the page")
        return Verdict(True, principal=principal)

    def _session_principal(self, headers: Mapping[str, str]) -> "Principal | None":
        session = self.sessions.get(cookie_value(headers, SESSION_COOKIE))
        if session is None:
            return None
        if session.code_id and self.store.code_id(session.person) != session.code_id:
            # The code that opened it was replaced or withdrawn since.
            self.sessions.close(session.session_id)
            return None
        if session.person == OWNER:
            return Principal("owner", "owner", frozenset(DEVICE_SCOPES), session, methods=session.methods)
        role = self._role_of(session.person)
        if role is None:
            # Revoked (or gone) since signing in: signed out from here on.
            self.sessions.close(session.session_id)
            return None
        return Principal("person", session.person, frozenset(), session, person=session.person, role=role,
                         methods=session.methods)

    # -- signing in and out -------------------------------------------------

    def sign_in(self, code: object, client: str) -> "tuple[Verdict, DoorSession | None]":
        if self.throttle.blocked(client):
            return Verdict(False, 429, "too many wrong codes - wait a few minutes and try again"), None
        person = self.store.person_for_code(code)
        role = self._role_of(person) if person is not None else None
        if role is None:
            # Unknown, revoked, or a code with nobody behind it - one answer for all.
            self.throttle.failed(client)
            return Verdict(False, 401, "that access code is not right"), None
        self.throttle.succeeded(client)
        session = self.sessions.open(person, role, self.store.code_id(person) or "")
        if person == OWNER:
            return Verdict(True, principal=Principal("owner", "owner", frozenset(DEVICE_SCOPES), session,
                                                     methods=session.methods)), session
        return Verdict(True, principal=Principal("person", person, frozenset(), session, person=person, role=role,
                                                 methods=session.methods)), session

    def sign_out(self, headers: Mapping[str, str]) -> None:
        self.sessions.close(cookie_value(headers, SESSION_COOKIE))

    def session_cookie(self, session: DoorSession) -> str:
        cookie = f"{SESSION_COOKIE}={session.session_id}; Path=/; HttpOnly; SameSite=Strict; Max-Age={ABSOLUTE_SECONDS}"
        return cookie + ("; Secure" if self.secure else "")

    def clearing_cookie(self) -> str:
        cookie = f"{SESSION_COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
        return cookie + ("; Secure" if self.secure else "")


def host_headers(names: Iterable[str], port: int) -> "frozenset[str]":
    """Every Host header value a browser sends for ``names`` on ``port``:
    "name:port" (IPv6 in brackets), and the bare name on a default port."""
    found: set[str] = set()
    for name in names:
        name = str(name or "").strip().lower()
        if not name or name in ("0.0.0.0", "::"):
            continue
        shown = f"[{name}]" if ":" in name and not name.startswith("[") else name
        found.add(f"{shown}:{port}")
        if port in (80, 443):
            found.add(shown)
    return frozenset(found)
