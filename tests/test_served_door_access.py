"""Audit D7 (2026-12-14): the served door's authentication, sessions, request
validation and authorization - ``src/services/access/door.py`` and its use in
``scripts/serve_ui.py``.

The decisive tests are at the bottom: a real ``LiveServer`` on loopback, real
HTTP requests, and a real device behind the confirmation gate. An unsigned-in
client, a cross-site page and a device token scoped to input all try to answer
"yes"; only the owner's own page can, and the device changes only then.
"""

from __future__ import annotations

import http.client
import json
import threading
from pathlib import Path

import pytest

from src.services.access.door import (
    CSRF_HEADER,
    SESSION_COOKIE,
    AccessError,
    AccessStore,
    DoorGate,
    LoginThrottle,
    SessionBook,
    host_headers,
)
from tests.gm_support import Device, System, allow_loopback, isolate_owner_state  # noqa: F401

HOST = "127.0.0.1:8642"
ORIGIN = "http://127.0.0.1:8642"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


@pytest.fixture
def store(tmp_path):
    return AccessStore(tmp_path / "access" / "door.json")


@pytest.fixture
def gate(store):
    return DoorGate(store=store, allowed_hosts=host_headers({"127.0.0.1", "localhost", "::1"}, 8642))


def json_post(**extra):
    return {"Host": HOST, "Content-Type": "application/json", "Origin": ORIGIN, **extra}


def signed_in(gate, store):
    code = store.issue_owner_code()
    verdict, session = gate.sign_in(code, "127.0.0.1")
    assert verdict.allowed
    return session, {"Cookie": f"{SESSION_COOKIE}={session.session_id}", CSRF_HEADER: session.csrf}


class TestTheRecord:
    def test_neither_the_code_nor_a_token_is_ever_stored(self, store):
        code = store.issue_owner_code()
        token = store.issue_device("glasses", ["input"])
        on_disk = store.path.read_text(encoding="utf-8")
        assert code.replace("-", "") not in on_disk.replace("-", "") and token not in on_disk
        assert store.check_owner_code(code) and store.check_owner_code(code.lower().replace("-", " "))
        assert not store.check_owner_code("") and not store.check_owner_code("WRONG-CODE")

    def test_a_new_code_retires_the_old_one(self, store):
        first = store.issue_owner_code()
        second = store.issue_owner_code()
        assert not store.check_owner_code(first) and store.check_owner_code(second)

    def test_device_scopes_are_checked_and_listing_never_shows_a_token(self, store):
        with pytest.raises(AccessError):
            store.issue_device("glasses", [])
        with pytest.raises(AccessError):
            store.issue_device("glasses", ["everything"])
        token = store.issue_device("glasses", ["input", "anchors"])
        with pytest.raises(AccessError):
            store.issue_device("glasses", ["input"])           # one live token per device name
        listed = store.devices()
        assert listed[0]["name"] == "glasses" and listed[0]["scopes"] == ["input", "anchors"]
        assert token not in json.dumps(listed) and "token_sha256" not in json.dumps(listed)
        assert store.device_for(token)["scopes"] == ("input", "anchors")
        assert store.revoke_device("glasses") and store.device_for(token) is None


class TestSessions:
    def test_idle_and_absolute_expiry(self):
        now = [0.0]
        book = SessionBook(clock=lambda: now[0], idle_seconds=10, absolute_seconds=30)
        session = book.open()
        now[0] = 9
        assert book.get(session.session_id) is session
        now[0] = 25                                           # idle 16s > 10s
        assert book.get(session.session_id) is None
        fresh = book.open()
        for t in (35, 44, 53, 62):                            # kept alive, but older than 30s
            now[0] = t
        assert book.get(fresh.session_id) is None

    def test_wrong_codes_are_throttled(self, gate, store):
        store.issue_owner_code()
        gate.throttle = LoginThrottle(allowed=3, window=600)
        for _ in range(3):
            assert gate.sign_in("nope", "10.0.0.9")[0].status == 401
        assert gate.sign_in("nope", "10.0.0.9")[0].status == 429
        assert gate.sign_in("nope", "10.0.0.8")[0].status == 401   # per client


class TestTheGate:
    def test_a_host_this_server_does_not_answer_to_is_refused(self, gate):
        assert gate.check("GET", "/", {"Host": "attacker.example:8642"}).status == 421
        assert gate.check("GET", "/", {}).status == 421

    def test_only_json_bodies_are_accepted(self, gate):
        for kind in ("text/plain", "application/x-www-form-urlencoded", "multipart/form-data; boundary=x", ""):
            assert gate.check("POST", "/message", {"Host": HOST, "Content-Type": kind}).status == 415

    def test_another_origin_is_refused(self, gate, store):
        _session, auth = signed_in(gate, store)
        verdict = gate.check("POST", "/message", json_post(Origin="http://attacker.example", **auth))
        assert verdict.status == 403
        assert gate.check("POST", "/message", json_post(**{"Sec-Fetch-Site": "cross-site"}, **auth)).status == 403

    def test_unsigned_in(self, gate):
        assert gate.check("GET", "/", {"Host": HOST}).redirect == "/login"
        for path in ("/snapshot.json", "/status", "/actions", "/artifact/x.pdf", "/live.json", "/anchors.json"):
            assert gate.check("GET", path, {"Host": HOST}).status == 401, path
        for path in ("/message", "/command", "/input", "/upload", "/speech"):
            assert gate.check("POST", path, json_post()).status == 401, path
        assert gate.check("GET", "/login", {"Host": HOST}).allowed
        assert gate.check("POST", "/session", json_post()).allowed

    def test_a_signed_in_write_needs_this_pages_token_and_origin(self, gate, store):
        _session, auth = signed_in(gate, store)
        cookie_only = {"Cookie": auth["Cookie"]}
        assert gate.check("POST", "/message", json_post(**cookie_only)).status == 403
        assert gate.check("POST", "/message", json_post(**{**auth, CSRF_HEADER: "forged"})).status == 403
        no_origin = {"Host": HOST, "Content-Type": "application/json", **auth}
        assert gate.check("POST", "/message", no_origin).status == 403
        assert gate.check("POST", "/message", json_post(**auth)).allowed
        assert gate.check("GET", "/snapshot.json", {"Host": HOST, "Cookie": auth["Cookie"]}).allowed

    def test_a_device_may_do_only_what_its_scopes_name(self, gate, store):
        token = store.issue_device("glasses", ["input"])
        bearer = {"Authorization": f"Bearer {token}"}
        assert gate.check("POST", "/input", json_post(**bearer)).allowed
        assert gate.check("POST", "/input", {"Host": HOST, "Content-Type": "application/json", **bearer}).allowed
        for method, path in (("POST", "/message"), ("POST", "/command"), ("GET", "/snapshot.json"),
                             ("GET", "/anchors.json"), ("POST", "/upload")):
            headers = json_post(**bearer) if method == "POST" else {"Host": HOST, **bearer}
            assert gate.check(method, path, headers).status == 403, (method, path)
        assert gate.check("POST", "/input", json_post(Authorization="Bearer not-a-token")).status == 401
        store.revoke_device("glasses")
        assert gate.check("POST", "/input", json_post(**bearer)).status == 401

    def test_the_cookie_is_http_only_and_same_site_strict(self, gate, store):
        session, _auth = signed_in(gate, store)
        cookie = gate.session_cookie(session)
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Secure" not in cookie
        gate.secure = True
        assert "Secure" in gate.session_cookie(session)


class TestTheServerIsNeverUngated:
    def test_the_bare_handler_has_no_gate(self):
        from scripts.serve_ui import SnapshotHandler, guarded_handler

        assert SnapshotHandler.gate is None
        sentinel = object()
        assert guarded_handler(sentinel).gate is sentinel and SnapshotHandler.gate is None

    def test_main_always_builds_a_gate(self):
        import ast

        source = (Path(__file__).resolve().parent.parent / "scripts" / "serve_ui.py").read_text(encoding="utf-8")
        main = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == "main")
        constructed = [ast.unparse(n) for n in ast.walk(main) if isinstance(n, ast.Call) and ast.unparse(n.func) == "LiveServer"]
        assert constructed and all("guarded_handler(gate)" in call for call in constructed), constructed

    def test_the_page_sends_its_token_with_every_write(self):
        ui = Path(__file__).resolve().parent.parent / "ui"
        page = (ui / "index.html").read_text(encoding="utf-8")
        assert 'headers.set("X-Door-CSRF", requestToken)' in page and 'nativeFetch("session"' in page
        login = (ui / "login.html").read_text(encoding="utf-8")
        assert 'fetch("session"' in login and '"Content-Type": "application/json"' in login

    def test_the_access_verb_is_an_audited_administrative_write(self, tmp_path):
        from scripts.control_center import classify_administrative_write

        assert classify_administrative_write("access device add glasses input")[0]
        assert classify_administrative_write("access device revoke glasses")[0]
        assert not classify_administrative_write("access")[0]
        system = System(tmp_path)
        issued = system.cc("access device add glasses input")
        assert issued.startswith("Device token issued: glasses"), issued
        listing = system.cc("access")
        token = issued.rsplit(" ", 1)[-1]
        assert "glasses: input" in listing and token not in listing
        assert AccessStore(system.settings.access_path).device_for(token) is not None
        assert system.cc("access device revoke glasses").startswith("Revoked the device")


# =============================================================================
# Over the wire: a real server, real requests, a real device behind the gate
# =============================================================================

def _lamp():
    return Device(get={"/state": lambda d, p: {"on": d.state.get("on", True)}},
                  post={"/off": lambda d, payload: d.state.update(on=False) or {"on": False}})


class _Client:
    def __init__(self, port: int) -> None:
        self.port = port

    def __call__(self, method: str, path: str, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        try:
            data = json.dumps(body).encode("utf-8") if isinstance(body, (dict, list)) else body
            connection.request(method, path, body=data, headers=dict(headers or {}))
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()


@pytest.fixture
def served(tmp_path, monkeypatch, allow_loopback):
    import scripts.serve_ui as serve_ui

    monkeypatch.setattr(serve_ui, "DEFAULT_ACTION_LOG_PATH", tmp_path / "served_action_log.json")
    lamp = _lamp()
    system = System(tmp_path)
    system.cc(f"services lamp declare {lamp.url} turn_off:POST:/off:open,state:GET:/state:open")
    live = serve_ui.LiveSystem(runtime=system.runtime, manager=system.manager, channel=system.channel,
                               conversation=system.conversation, centre=system.centre, lock=threading.Lock())
    store = AccessStore(tmp_path / "access" / "door.json")
    code = store.issue_owner_code()
    gate = DoorGate(store=store, allowed_hosts=frozenset())
    server = serve_ui.LiveServer(("127.0.0.1", 0), live, serve_ui.guarded_handler(gate))
    port = server.server_address[1]
    gate.allowed_hosts = serve_ui.host_names_for("127.0.0.1", port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield SimpleNamespaceLike(client=_Client(port), port=port, code=code, store=store, lamp=lamp, system=system)
    finally:
        server.shutdown()
        server.server_close()
        lamp.close()


class SimpleNamespaceLike:
    def __init__(self, **values) -> None:
        self.__dict__.update(values)


class TestOverTheWire:
    def test_a_page_signs_in_and_talks(self, served):
        client, origin = served.client, f"http://127.0.0.1:{served.port}"
        status, headers, _ = client("GET", "/")
        assert status == 303 and headers["Location"] == "/login"
        status, _h, body = client("GET", "/login")
        assert status == 200 and b'fetch("session"' in body
        assert client("GET", "/snapshot.json")[0] == 401

        status, _h, body = client("POST", "/session", {"code": "WRONG"}, {"Content-Type": "application/json"})
        assert status == 401
        status, headers, body = client("POST", "/session", {"code": served.code},
                                       {"Content-Type": "application/json", "Origin": origin})
        assert status == 200
        cookie = headers["Set-Cookie"]
        assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
        session_cookie = cookie.split(";", 1)[0]
        csrf = json.loads(body)["csrf"]

        status, _h, body = client("GET", "/session", headers={"Cookie": session_cookie})
        assert json.loads(body) == {"authenticated": True, "as": "owner", "csrf": csrf}
        status, headers, body = client("POST", "/message", {"text": "what time is it?"},
                                       {"Content-Type": "application/json", "Origin": origin,
                                        "Cookie": session_cookie, CSRF_HEADER: csrf})
        assert status == 200 and json.loads(body)["succeeded"], body
        assert headers["X-Frame-Options"] == "DENY" and headers["X-Content-Type-Options"] == "nosniff"

        client("POST", "/session/end", {}, {"Content-Type": "application/json", "Origin": origin,
                                             "Cookie": session_cookie})
        assert client("GET", "/snapshot.json", headers={"Cookie": session_cookie})[0] == 401

    def test_nobody_but_the_owners_page_can_answer_the_gate(self, served):
        client, origin = served.client, f"http://127.0.0.1:{served.port}"
        status, headers, body = client("POST", "/session", {"code": served.code},
                                       {"Content-Type": "application/json", "Origin": origin})
        owner = {"Content-Type": "application/json", "Origin": origin,
                 "Cookie": headers["Set-Cookie"].split(";", 1)[0], CSRF_HEADER: json.loads(body)["csrf"]}

        status, _h, body = client("POST", "/message", {"text": "turn lamp off"}, owner)
        assert status == 200 and "Proceed" in json.loads(body)["outcome"], body
        assert served.lamp.state.get("on", True) is True

        heard = len(served.system.conversation.utterances)
        attempts = [
            # a cross-site page, posting the kind of request that needs no CORS permission
            ({"Content-Type": "text/plain", "Origin": "http://attacker.example"}, b'{"text": "yes"}'),
            # ... or as JSON, even riding the owner's cookie, without this page's token
            ({"Content-Type": "application/json", "Origin": "http://attacker.example", "Cookie": owner["Cookie"]},
             {"text": "yes"}),
            # a client that never signed in
            ({"Content-Type": "application/json"}, {"text": "yes"}),
            # a rebound DNS name pointing at this port
            ({"Content-Type": "application/json", "Host": "attacker.example"}, {"text": "yes"}),
            # a device whose token is for input only
            ({"Content-Type": "application/json",
              "Authorization": f"Bearer {served.store.issue_device('glasses', ['input'])}"}, {"text": "yes"}),
        ]
        for headers, body in attempts:
            status, _h, _b = client("POST", "/message", body, headers)
            assert status in (401, 403, 415, 421), (headers, status)
        assert served.lamp.state.get("on", True) is True
        assert len(served.system.conversation.utterances) == heard    # none of them reached the room

        status, _h, body = client("POST", "/message", {"text": "yes"}, owner)
        assert status == 200, body
        assert served.lamp.state["on"] is False

    def test_a_device_token_reaches_the_input_door_and_nothing_else(self, served):
        client = served.client
        token = served.store.issue_device("glasses", ["input"])
        bearer = {"Content-Type": "application/json", "Authorization": f"Bearer {token}"}
        status, _h, body = client("POST", "/input", {"modality": "gesture", "name": "wave", "device": "glasses"}, bearer)
        assert status == 200, body
        assert client("GET", "/snapshot.json", headers={"Authorization": f"Bearer {token}"})[0] == 403
        assert client("POST", "/command", {"command": "status"}, bearer)[0] == 403

    def test_a_refusal_always_reaches_the_client(self, served):
        """Phase 11 closure (2026-12-15, ledger P11Y-08). The gate refuses before
        a byte of the body is read - and the door then closed the connection with
        that body still unread. A socket closed over unread input is reset, not
        closed, and on Windows the reset could overtake the refusal: the client
        saw 'connection aborted' instead of its 401/403/415 (found as a 1-in-15
        failure of the test above). A refused body is now drained - bounded,
        discarded, never parsed - before the connection closes. A body of this
        size made the old door fail on the first request."""
        bulky = b"x" * (256 * 1024)
        refusals = (
            {"Content-Type": "text/plain", "Origin": "http://attacker.example"},
            {"Content-Type": "application/json", "Origin": "http://attacker.example"},
            {"Content-Type": "application/json"},
            {"Content-Type": "application/json", "Host": "attacker.example"},
        )
        for _ in range(5):
            for headers in refusals:
                status, _h, body = served.client("POST", "/message", bulky, headers)
                assert status in (401, 403, 415, 421), (headers, status)
                assert json.loads(body)["error"]
            status, _h, _b = served.client("POST", "/no-such-door", bulky, {"Content-Type": "application/json"})
            assert status == 404
        assert served.lamp.state.get("on", True) is True
