"""Shared test doubles, and the two guards that keep this suite offline.

ScriptedProvider is the key double: it lets us test LLM-driven routing with
fully deterministic "model" answers, so the tests never need a model, a key or
a network. A test double that you control completely is what makes an
unpredictable dependency testable.

The guards below exist because the situation changed. This suite was written
on a machine with no Anthropic credentials, where an accidental live call
would have failed instantly with "no API key". A real key now lives in the
Windows User environment, so the same mistake would instead succeed, bill the
account, and pass silently. Two independent guards, because either alone can
be defeated:

    _no_api_keys       removes the credentials, so nothing can authenticate
    _no_network        blocks the sockets, so nothing can connect

A test that genuinely wants to prove a request would be attempted asserts on
the loud failure rather than being exempted.
"""

from __future__ import annotations

import os
import socket
import ssl
from pathlib import Path

import pytest

from src.providers.base import Completion, LLMProvider

# The real runtime directory: Gmail-derived state, generated reports and the
# OAuth token all live here. Resolved from this file so it is correct whatever
# the working directory happens to be when pytest starts.
PRODUCTION_DATA_DIR = (Path(__file__).resolve().parent.parent / "data").resolve()
REPO_ROOT = PRODUCTION_DATA_DIR.parent

# Audit D8 (2026-12-14): the owner's working tree is protected too, not only
# data/. tests/test_repository_recovery.py used to append to README.md and
# create a probe file in tests/, restoring both afterwards - a run stopped part
# way (this machine's runs have been killed for memory) would have left the
# owner's tree changed. Source, pages, identity documents and records are
# never a test's to write; a test makes its files in its own tmp_path.
PROTECTED_TREE = tuple(
    (REPO_ROOT / name).resolve()
    for name in ("src", "scripts", "ui", "tests", "identities", "IDENTITY.md", "SOUL.md", "USER.md",
                 "SCHEDULE.md", "README.md", "ARCHITECTURE.md", "REQUIREMENT_LEDGER.md", "CURRENT_STATE.md",
                 "GM_WORK_IN_PROGRESS.md", "main.py", "conftest.py", "requirements.txt", ".env")
)

# Every variable that could authenticate a real request: this project's own,
# and the ones each vendor SDK finds by itself. Audit D8: the vendors added
# since this list was written (OpenAI, xAI, Runway, Veo, a Whisper API) were
# never scrubbed; the list now names them, and any variable whose name says
# it is a key, token or secret is removed as well, so the next vendor is
# covered before anyone remembers to add it.
CREDENTIAL_VARS = (
    "ANTHROPIC_API_KEY",
    "MANAGER_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ELEVENLABS_API_KEY",
    "OPENAI_API_KEY",
    "XAI_API_KEY",
    "RUNWAY_API_KEY",
    "VEO_API_KEY",
    "WHISPER_API_KEY",
)
CREDENTIAL_SUFFIXES = ("_API_KEY", "_AUTH_TOKEN", "_ACCESS_TOKEN", "_SECRET", "_SECRET_KEY")


# The owner's local, gitignored assets some tests genuinely exercise - a real
# profile, the real local voice and hearing models. Absent (a fresh clone, an
# isolated copy), those tests are skipped and say why, rather than failing as
# if the code were broken (audit D8, 2026-12-14).
OWNER_PROFILE = ("USER.md",)
KOKORO_FILES = ("data/voices/kokoro/kokoro-v1.0.int8.onnx", "data/voices/kokoro/voices.npz")
WHISPER_FILES = ("data/models/stt/faster-whisper-base",)


def needs_local_files(*relative: str):
    """Skip a test that reads the owner's local assets when they are absent."""
    missing = [name for name in relative if not (REPO_ROOT / name).exists()]
    return pytest.mark.skipif(
        bool(missing), reason="needs the owner's local files, absent from this checkout: " + ", ".join(missing)
    )


def _resolved(target: object) -> "Path | None":
    try:
        return Path(os.fspath(target)).resolve()
    except (TypeError, ValueError, OSError):
        return None


def _is_production_data(target: object) -> bool:
    """Whether a write target lands inside the real data/ directory."""
    resolved = _resolved(target)
    if resolved is None:
        return False
    return resolved == PRODUCTION_DATA_DIR or PRODUCTION_DATA_DIR in resolved.parents


_REPO_TEXT = os.path.normcase(os.path.abspath(REPO_ROOT))


def _is_protected(target: object) -> bool:
    """Whether a write target is production data or the owner's own tree.
    Bytecode caches are Python's own business, never the owner's work.

    A path whose absolute spelling is outside the repository (every tmp_path)
    is answered from the text alone; only one inside it is resolved, which
    touches the filesystem - resolving every write made the suite ~4x slower."""
    try:
        text = os.path.normcase(os.path.abspath(os.fspath(target)))
    except (TypeError, ValueError):
        return False
    if not text.startswith(_REPO_TEXT):
        return False
    if _is_production_data(target):
        return True
    resolved = _resolved(target)
    if resolved is None or "__pycache__" in resolved.parts or ".pytest_cache" in resolved.parts:
        return False
    return any(resolved == root or root in resolved.parents for root in PROTECTED_TREE)


@pytest.fixture(autouse=True)
def _no_production_writes(monkeypatch):
    """Make writing to the real data/ directory a hard failure in every test.

    This exists because a test already did it. tests/test_specialist_brain_
    architecture.py drove scripts/heartbeat.py with default settings, which
    resolve MANAGER_STATE_PATH to data/state/processed.json - so pytest ran a
    real heartbeat cycle and wrote sample-inbox message ids and fixture
    opportunities into the user's genuine Gmail-derived state, and filed a
    report alongside the real ones.

    Fixing that one test would leave the next one free to repeat the mistake.
    The rule this project applies to the model applies equally here: the wrong
    thing should be structurally difficult, not merely discouraged. So the
    write itself is blocked, wherever it comes from.

    Only writes are intercepted. Tests may still *read* production paths - and
    one of them deliberately does, to prove the state file is untouched.

    Audit D8 (2026-12-14): the guard now covers the owner's working tree as
    well as data/ (``PROTECTED_TREE``), and every way a file is written,
    replaced, renamed, removed or a directory made or removed - ``open()``
    itself, ``os.remove``/``unlink``/``rename``/``rmdir``/``mkdir`` (which
    ``pathlib`` and ``shutil`` call) - not only the five methods it began with.
    """
    import builtins
    import io

    def guard(operation, target):
        raise AssertionError(
            f"test attempted to {operation} inside the production data directory "
            f"or the owner's working tree: "
            f"{target}. "
            "Tests write only into their own tmp_path - pass paths through "
            "Settings (state_path, reports_dir, ecosystem_dir, access_path, ...), "
            "or inject a store built on tmp_path directly."
        )

    real_write_text = Path.write_text
    real_open = Path.open
    real_replace = os.replace
    real_os_open = os.open
    real_builtin_open = builtins.open
    real_mkdir = Path.mkdir

    def _writes(mode) -> bool:
        return any(flag in str(mode) for flag in ("w", "a", "x", "+"))

    def write_text(self, *args, **kwargs):
        if _is_protected(self):
            guard("write", self)
        return real_write_text(self, *args, **kwargs)

    def path_open(self, mode="r", *args, **kwargs):
        if _writes(mode) and _is_protected(self):
            guard("open for writing", self)
        return real_open(self, mode, *args, **kwargs)

    def builtin_open(file, mode="r", *args, **kwargs):
        if not isinstance(file, int) and _writes(mode) and _is_protected(file):
            guard("open for writing", file)
        return real_builtin_open(file, mode, *args, **kwargs)

    def replace(src, dst, *args, **kwargs):
        if _is_protected(dst) or _is_protected(src):
            guard("replace a file", dst)
        return real_replace(src, dst, *args, **kwargs)

    def os_open(path, flags, *args, **kwargs):
        writing = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND)
        if writing and _is_protected(path):
            guard("open for writing", path)
        return real_os_open(path, flags, *args, **kwargs)

    def mkdir(self, *args, **kwargs):
        """Creating a directory is a write too.

        Added after this guard let one through. PersistentMemory._save calls
        parent.mkdir(parents=True) before writing, so when persistent memory
        became the production default a test run created a real data/memory/
        directory - empty, because the write itself was still blocked, but
        created. The interception was of file writes rather than of *writing*,
        and a directory nobody asked for is the visible half of that gap.
        """
        if _is_protected(self):
            guard("create a directory", self)
        return real_mkdir(self, *args, **kwargs)

    def guarded(operation, real, *, two=False):
        def wrapper(*args, **kwargs):
            targets = args[:2] if two else args[:1]
            for target in targets:
                if _is_protected(target):
                    guard(operation, target)
            return real(*args, **kwargs)
        return wrapper

    monkeypatch.setattr(Path, "write_text", write_text)
    monkeypatch.setattr(Path, "open", path_open)
    monkeypatch.setattr(Path, "mkdir", mkdir)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(os, "open", os_open)
    monkeypatch.setattr(builtins, "open", builtin_open)
    monkeypatch.setattr(io, "open", builtin_open)
    monkeypatch.setattr(os, "remove", guarded("remove a file", os.remove))
    monkeypatch.setattr(os, "unlink", guarded("remove a file", os.unlink))
    monkeypatch.setattr(os, "rename", guarded("rename a file", os.rename, two=True))
    monkeypatch.setattr(os, "rmdir", guarded("remove a directory", os.rmdir))
    monkeypatch.setattr(os, "mkdir", guarded("create a directory", os.mkdir))


@pytest.fixture(autouse=True)
def _no_api_keys(monkeypatch):
    """Remove real credentials from the environment for every test.

    Autouse and unconditional. Tests that need a key pass an explicit fake one
    through Settings or an env mapping, which is what they already do - so
    this removes a way to fail without removing a way to test.
    """
    scrub_credentials(monkeypatch)


def scrub_credentials(monkeypatch) -> None:
    """Every named credential, and every variable whose name says it is a key,
    token or secret, removed for the duration of one test."""
    for name in CREDENTIAL_VARS:
        monkeypatch.delenv(name, raising=False)
    for name in list(os.environ):
        if name.upper().endswith(CREDENTIAL_SUFFIXES):
            monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _owner_state_bindings_restored():
    """P11X-05: a test that builds a system from Settings naming its own
    owner-state locations binds them (src/config/owner_state.py); each test
    gets back exactly the locations it started with, so one test's tmp paths
    never become the next test's."""
    from src.config.owner_state import restore, snapshot

    taken = snapshot()
    yield
    restore(taken)


@pytest.fixture(autouse=True)
def _sessions_in_tmp(tmp_path, monkeypatch):
    """Every test keeps its conversation sessions in its own temporary
    directory. Phase 10 saves a room's session after every turn through the
    real doors (the terminal's run_command, the served /message route), so
    without this any test driving those doors would try to write into the
    real data/sessions - which the guard above would, rightly, refuse. The
    store reads this attribute at each save, so redirecting it here is the
    whole isolation."""
    import src.services.sessions.store as session_store

    monkeypatch.setattr(session_store, "DEFAULT_SESSIONS_DIR", tmp_path / "sessions")


@pytest.fixture(autouse=True)
def _owner_state_audit_in_tmp(_owner_state_bindings_restored, tmp_path, monkeypatch):
    """P11X-05, second half: every owner-state write is audited by default, at
    the action log Settings names (src/services/audit/action_log.py). Each test
    keeps that log in its own temporary directory - a test that writes owner
    state through no door records it here, never in the owner's data/audit.
    A test that passes its own log path keeps using that one."""
    import src.services.audit.action_log as action_log

    monkeypatch.setattr(action_log, "DEFAULT_ACTION_LOG_PATH", tmp_path / "owner_state_audit" / "action_log.json")


@pytest.fixture(scope="session", autouse=True)
def _no_network():
    """Make any outbound connection a loud failure for the whole session.

    Patched at the method level rather than by replacing socket.socket, so the
    individual tests that swap out socket.socket to prove a specific point
    keep working unchanged.

    This is the guard that turns "we believe these tests are offline" into
    something the suite enforces. An accidental real call fails here, in the
    test that caused it, instead of on the credit card.
    """
    saved = (
        socket.socket.connect,
        socket.socket.connect_ex,
        socket.create_connection,
        socket.getaddrinfo,
        ssl.SSLContext.wrap_socket,
    )

    def blocked(*args, **kwargs):
        raise AssertionError(
            "outbound network access attempted during tests - "
            "inject a fake client instead of building a real one"
        )

    socket.socket.connect = blocked
    socket.socket.connect_ex = blocked
    socket.create_connection = blocked
    # DNS too: resolving api.anthropic.com is outbound traffic in its own
    # right, and blocking it stops the attempt a full round trip earlier.
    socket.getaddrinfo = blocked
    ssl.SSLContext.wrap_socket = blocked
    try:
        yield
    finally:
        (
            socket.socket.connect,
            socket.socket.connect_ex,
            socket.create_connection,
            socket.getaddrinfo,
            ssl.SSLContext.wrap_socket,
        ) = saved


class ScriptedProvider(LLMProvider):
    """Returns queued answers in order, then repeats the last one.

    It also records every prompt it was given, so tests can assert on what the
    router actually asked - not just on what it did with the reply.
    """

    def __init__(self, *answers: str, model: str | None = "scripted-1", fail: bool = False):
        self._answers = list(answers) or [""]
        self._model = model
        self._fail = fail
        self.prompts: list[str] = []
        self.systems: list[str | None] = []

    @property
    def name(self) -> str:
        return "scripted"

    @property
    def call_count(self) -> int:
        return len(self.prompts)

    def complete(self, prompt: str, *, system: str | None = None) -> Completion:
        if self._fail:
            raise RuntimeError("provider exploded")

        self.prompts.append(prompt)
        self.systems.append(system)

        text = self._answers.pop(0) if len(self._answers) > 1 else self._answers[0]
        return Completion(
            text=text,
            provider=self.name,
            model=self._model,
            input_tokens=len(prompt),
            output_tokens=len(text),
        )


@pytest.fixture
def scripted():
    """Factory fixture: build a ScriptedProvider with the answers a test needs."""
    return ScriptedProvider
