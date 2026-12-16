"""Serve the interface against the live running system - and now talk to it.

    python scripts/serve_ui.py [--host 127.0.0.1] [--port 8642]
                                [--https] [--tls-host HOST ...]

**Private device access (2026-09-09).** `--https` wraps this exact server -
same routes, same one `LiveSystem`, nothing duplicated - in a locally
generated TLS certificate (`scripts/dev_tls.py`), so a browser reached over
`--host 0.0.0.0` from another device on the same private network gets a
real secure context and can therefore use microphone-dependent capabilities
(Recording, ambient voice activation) that browsers otherwise refuse
outside `localhost`. This is never a public deployment: the certificate is
self-signed, covers only addresses this machine is actually reachable at on
its own network (detected live - see `dev_tls.detect_private_addresses`),
and each device must explicitly trust it once, the same way any internal-
only HTTPS site is trusted on a phone that has never heard of a public CA.
Omitting `--https` leaves this file's behaviour byte-identical to before -
plain HTTP, `localhost`-only by default, exactly as it always was.

**Access control (audit D7, 2026-12-14).** Every request passes one gate
(`src/services/access/door.py`) before anything is read or routed: the Host
must be one this server answers to, a body must be JSON, a write must come
from this server's own page (Origin, plus the session's request token in a
header) and the request must be signed in - the owner with the access code
printed when the server starts (kept only as a salted hash under
`Settings.access_path`), or a device with a bearer token scoped to what it
may do (`input` = `POST /input` only). `GET /login` is the sign-in page,
`POST /session` signs in, `GET /session` says whether this request is signed
in, `POST /session/end` signs out. No unauthenticated client and no other
origin can reach a write - and so none can reach the confirmation gate.

**Phase 6 changes what "live" means here.** The read-only milestone before
this one rebuilt the whole system fresh on every request - correct for
observation, and exactly wrong for interaction: a message sent against a
freshly-rebuilt Manager would be answered by one with no memory of the
previous turn, in a room that had just been recreated empty. So this file
now assembles **one** system - one `runtime`, one `ManagerAgent`, one
`Channel`, one `Conversation` - when the process starts, and holds it for
as long as the process runs. Every GET reads that one system; the one POST
route acts on it. This is not a second orchestrator, a second Brain or a
second Conversation architecture: it is the same one
`scripts/control_center.py`'s `interactive()` loop already holds for a
terminal session, held here instead for an HTTP session. Nothing about
*how* a request is answered changed - `build_live_system` calls the exact
function that already builds that session (`scripts.control_center.build`),
and `POST /message` calls the exact function a terminal `talk` command
already calls (`scripts.exchange.exchange`).

**Why this doesn't weaken the no-server guard.**
`tests/test_architecture_audit.py::test_no_server_or_voice_module_is_imported`
forbids `src/` from importing `http.server`/`socketserver` (among others) -
a guard that keeps the domain layer free of serving concerns, not one that
forbids this project from ever serving anything. That test only scans
`src/`. `scripts/` is already where every entry point lives (`main.py`,
`scripts/heartbeat.py`, `scripts/control_center.py`, `scripts/export_ui.py`)
without being part of the architecture those files assemble. This file
joins them; it does not cross the boundary the guard protects.

Stdlib only - no dependency was added to reach this.

Seven routes:

    GET  /              the rendered page, current as of the live system now
    GET  /snapshot.json the same data, as JSON, for the page's own refresh
    POST /message       {"text": "...", "to": "<agent name>"?} -> one
                         exchange, honestly reported. "to" is Stage 17's
                         explicit agent-selector: an override resolved
                         through the same registry lookup the Manager
                         already uses (scripts/exchange.py's own
                         ``addressed`` parameter), never a new routing
                         mechanism. Omitted or unrecognised, addressing
                         falls back to the words themselves, exactly as
                         before this route existed. Stage 17.3: also the
                         real production speech/presence path - see
                         route_message()'s own docstring below.
    POST /avatar        {"agent": "...", "avatar_id": "..."} -> Stage 17's
                         governed avatar-preference write, through the
                         identical set_avatar_preference() a terminal
                         session's own ``avatar`` command calls - never a
                         second write path.
    POST /profile       {"agent": "...", "fields": {"posture": "...", ...}}
                         -> Stage 17.4's governed DigitalHumanProfile style
                         write, through the identical
                         set_digital_human_style() a terminal session's
                         own ``profile`` command calls. Never the avatar
                         itself - that stays POST /avatar above.
    POST /environment   {"agent": "...", "environment_id": "..."} ->
                         Whole-System Reality Audit's governed
                         environment-preference write, through the
                         identical set_environment_preference() a
                         terminal session's own ``environment`` command
                         calls - never a second write path.
    POST /recording/started {"agent": "...", "purpose": "..."?} -> the
                         frontend's own acknowledgement that a real
                         browser microphone stream actually opened.
    POST /recording/save {"agent": "...", "purpose": "...", "audio_base64":
                         "...", "mime_type": "...", "duration_seconds": N} ->
                         registers a real, persistent audio artifact
                         (register_new_artifact) and a governed Memory
                         reference (retain_for) - the actual save.
    POST /recording/cancel {"agent": "..."} -> discards an in-progress
                         recording session without saving it.
    POST /recording/failed {"agent": "...", "reason": "..."} -> the
                         frontend's own honest report that capture could
                         not happen (denied permission, unsupported
                         runtime, a genuine MediaRecorder error).
    POST /recording/clear {"agent": "..."} -> returns an agent to the
                         honest READY default once a SAVED/FAILED/
                         CANCELLED session has been acknowledged on screen.
    POST /upload        {"agent": "...", "filename": "...", "mime_type": "...",
                         "data_base64": "...", "source": "conversation" |
                         "control_center"} -> REPAIR-01/02's one governed
                         ingestion door for a user-supplied file (PDF,
                         document, image, audio, video), registered as a
                         supplied_file artifact; shared from the
                         conversation, also recorded in the room.
    POST /speech        {"agent": "...", "text": "..."} -> those words as
                         audio in that agent's own configured voice, for the
                         listener's device to play, with the provider, voice,
                         language, pace and synthesis time that produced it.
                         409 (with the reason) when no voice provider is
                         configured - never another voice instead. The page
                         sends POST /message with "voice_output": "device" so
                         the reply is not also played on this machine.
    POST /workspace/select {"agent": "...", "workspace": "<id>"} -> moves that
                         agent into one of its workspaces - the identical saved
                         choice 'workspace <agent> use <id>' makes in the
                         Control Center and the agent makes in conversation.
    POST /workspace/enter {"agent": "..."} -> the one real acknowledgement
                         a served page calls once a person has genuinely
                         entered an agent's own 3D Workspace, through
                         record_workspace_entry() -
                         refused for an agent that never declared
                         InterfaceFeature.WORKSPACE.
    GET  /vendor/...    a fixed, explicit allowlist of static presentation
                         assets (today: the vendored Three.js build and the
                         one font ui/index.html actually declares) - never
                         an arbitrary-path file server

Nothing else - no PUT, no DELETE, no session, no auth beyond whatever
`build_live_system` already wires (today: no tools, same as `main.py`).
Binds to loopback by default; reaching it from another machine is an
explicit `--host` choice.

**Concurrency.** GET reads are unlocked - each call to `snapshot()` builds a
fresh dict from state that is only ever appended to, never rewritten, so
there is nothing for a concurrent read to see half-finished. `POST
/message` is different: `exchange()` says something in the room, asks the
Manager, and may retain a memory - four steps that must happen as one, or
two requests arriving together could interleave into a transcript that
never happened. `LiveSystem.lock` serialises exactly that one call, and
nothing else.
"""

from __future__ import annotations

import argparse
import base64
import json
import secrets
import ssl
import sys
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.control_center import (  # noqa: E402
    ConfigurationError,
    ProviderConfigurationError,
    TimezoneError,
    bind_room,
    build as assemble_system,
    check_configuration,
    classify_administrative_write,
    run_command,
)
from scripts.exchange import (  # noqa: E402
    build_recording_record,
    default_session_store,
    exchange,
    memory_for,
    record_shared_file,
    retain_for,
)
from src.control_center.ecosystem_commands import MECHANISM_VERBS  # noqa: E402
from src.services.access.door import AccessStore, DoorGate, host_headers, member_may  # noqa: E402
from src.services.people import OWNER, PeopleRegistry, acting_person  # noqa: E402
from src.services.people.acting import enter_acting, leave_acting  # noqa: E402
from src.services.authority.resolver import Authority  # noqa: E402
from src.services.audit.action_log import DEFAULT_ACTION_LOG_PATH, load_action_log, owner_state_writes  # noqa: E402
from scripts.export_ui import render  # noqa: E402
from src.config.settings import Settings  # noqa: E402
from src.channels.channel import speakable  # noqa: E402
from src.control_center.interfaces import InterfaceFeature, describe_interface  # noqa: E402
from src.control_center.observer import ControlCenter  # noqa: E402
from src.control_center.render import render_overview  # noqa: E402
from src.control_center.snapshot import snapshot  # noqa: E402
from src.manager.proactive_experience import deliver_experience  # noqa: E402
from src.services.artifacts.content import SHARED_FILE_PREFIX, read_artifact_units  # noqa: E402
from src.services.evolution.governed_config import load_governed_config  # noqa: E402
from src.services.artifacts.ingestion import IngestionError, MAX_SUPPLIED_FILE_BYTES, ingest_supplied_file  # noqa: E402
from src.services.artifacts.models import VideoRecordingContent, VoiceRecordingContent  # noqa: E402
from src.services.artifacts.registration import register_new_artifact  # noqa: E402
from src.services.identity.presence import (  # noqa: E402
    PresenceState,
    set_avatar_preference,
    set_digital_human_style,
    set_environment_preference,
)
from src.services.identity.workspace import record_workspace_entry  # noqa: E402
from src.utils.logging import configure_logging, get_logger  # noqa: E402

logger = get_logger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8642

VENDOR_DIR = Path(__file__).resolve().parent.parent / "ui" / "vendor"
# A fixed, explicit allowlist of static presentation assets - not an
# arbitrary-path file server. This route exists to hand the browser one
# vendored rendering library, nothing else; a path that isn't in this map
# is 404, the same as any other unknown route.
VENDOR_ASSETS = {
    "/vendor/three.module.min.js": ("three.module.min.js", "text/javascript; charset=utf-8"),
    # three.module.min.js imports this sibling module by relative path at
    # the browser's own request time - it is not optional.
    "/vendor/three.core.min.js": ("three.core.min.js", "text/javascript; charset=utf-8"),
    # The one font the interface actually declares. A stylesheet that names
    # a family nobody ships is a stylesheet that silently renders in
    # whatever the system happened to have - which is what ui/index.html
    # did for its whole life, declaring "IBM Plex Mono"/"Space Mono" and
    # shipping neither. Vendored at ui/vendor/CascadiaMono.ttf and loaded
    # by that file's own @font-face through a relative URL, so the static
    # export (opened from disk, beside ui/vendor/) and the served page
    # both resolve it and neither ever touches the network.
    "/vendor/CascadiaMono.ttf": ("CascadiaMono.ttf", "font/ttf"),
    # The two faces the typography system actually sets text in - a
    # display face for identity and headings, a text face for prose and
    # controls - alongside the mono above, which is now scoped to
    # metadata and technical readouts rather than being the whole
    # interface. Both are SIL OFL variable fonts, vendored with their
    # licences beside them (ui/vendor/INTER_LICENSE,
    # ui/vendor/SPACE_GROTESK_LICENSE); woff2 because a variable woff2
    # is one file for the whole weight range.
    "/vendor/SpaceGrotesk.woff2": ("SpaceGrotesk.woff2", "font/woff2"),
    "/vendor/Inter.woff2": ("Inter.woff2", "font/woff2"),
}


@dataclass
class LiveSystem:
    """One assembled system, held for the life of the server process.

    Exactly what `scripts/control_center.py`'s `interactive()` loop already
    holds for a terminal session - the same runtime, the same Manager, the
    same channel, the same conversation - just held here so a browser can
    ask the same questions and share the same room a terminal would. There
    is exactly one `manager`, built once by the one real composition root;
    nothing here is a second Brain, a second Memory or a second
    Conversation, because nothing here builds one - nothing here builds
    anything at all after construction. It only holds what
    `assemble_system` handed back.
    """

    runtime: Any
    manager: Any
    channel: Any
    conversation: Any
    centre: ControlCenter
    # Re-entrant (final integrated review): a condition can become true *during*
    # a turn - "keep an eye on the oven" takes a first reading - and is then
    # said into the room by the very thread already holding this. With a plain
    # lock that request waited for itself, for ever, and every later one too.
    lock: "threading.RLock"
    # Phase 13: one room per person. ``conversation`` is the installation
    # owner's - the room this page has always had; anyone else signed in gets
    # their own, opened the first time they speak. Nothing one person says is
    # in another person's room, so it never reaches their turn.
    rooms: "dict[str, Any]" = field(default_factory=dict)
    rooms_lock: threading.Lock = field(default_factory=threading.Lock)

    def room(self) -> Any:
        """The acting person's room."""
        person = acting_person()
        if person == OWNER:
            return self.conversation
        with self.rooms_lock:
            room = self.rooms.get(person)
            if room is None:
                from src.composition import build_conversation

                room = build_conversation(self.manager)
                self.rooms[person] = room
            return room


def _governed_centre(runtime, manager) -> ControlCenter:
    """A Control Center view that reads governed surface states from the
    Control Center's own config path, looked up at call time so a redirected
    path (a test, an isolated harness) is the one read."""
    import scripts.control_center as control_center_module

    centre = ControlCenter(runtime, manager)
    centre.bind_governed_config(
        lambda: load_governed_config(control_center_module.DEFAULT_CONFIG_PATH).values
    )
    return centre


def build_live_system(settings: Settings) -> LiveSystem:
    """Assemble the one system this process will serve, once.

    Calls the exact function a terminal session calls to open
    (`scripts.control_center.build`) - not a second assembly path that
    could quietly drift from it.
    """
    runtime, manager, channel, conversation = assemble_system(settings)
    live = LiveSystem(
        runtime=runtime,
        manager=manager,
        channel=channel,
        conversation=conversation,
        centre=_governed_centre(runtime, manager),
        lock=threading.RLock(),
    )
    # Phase 13: the Manager's and every specialist's reading of "this
    # conversation" is the acting person's room.
    bind_room(manager, live.room)
    return live


def _current_snapshot(system: LiveSystem) -> dict:
    """The one snapshot contract, read from the one held system - for the
    acting person: their room, and (through the person-scoped stores) their
    own personal context, calendar and experiences."""
    data = snapshot(system.centre, conversation=system.room(), channel=system.channel)
    return data if acting_person() == OWNER else _member_view(data)


def _member_view(data: dict) -> dict:
    """Phase 13: what a person other than the owner sees. Their own memories,
    profile, room and - since the second milestone - artifacts already are
    theirs (the artifact store shows each person their own and what was
    granted). What is left out is what agents everyone shares hold: the
    Manager's activity history, the shared recording session and workspace
    panels, which stay the owner's."""
    data = dict(data)
    history = data.get("history")
    if isinstance(history, dict):
        data["history"] = {**history, "events": [], "total_available": 0}
    data["agents"] = [
        {**agent, "recordings": [], "recording_session": None} if isinstance(agent, dict) else agent
        for agent in data.get("agents", ())
    ]
    data["workspaces"] = [
        {**space, "panels": []} if isinstance(space, dict) else space for space in data.get("workspaces", ())
    ]
    # Phase 13 M2 review (R5): nothing about the installation's equipment or
    # operation - no tool names (which name the owner's connected devices and
    # services), no capability-to-tool mapping, no provider details or
    # warnings, no mailbox, account or heartbeat facts. A member keeps what
    # they need: who the agents are, the Brain mode they are answered in, and
    # the capability words they can ask for. Redacted by value, never by
    # removing a key, so the page reads the same shape for everyone.
    data["agents"] = [_member_agent(agent) if isinstance(agent, dict) else agent for agent in data["agents"]]
    system = data.get("system")
    if isinstance(system, dict):
        data["system"] = {key: value if key in ("system_version", "timezone", "today") else _blank(value)
                          for key, value in system.items()}
    data["viewer"] = {"person": acting_person(), "closed": closed_to_members(),
                      "scope": "member - your own things, and what the owner granted you"}
    return data


def _blank(value: Any) -> Any:
    """``value`` with nothing in it, its type kept - what a member's page reads
    in place of the installation's own facts."""
    if isinstance(value, dict):
        return {key: _blank(inner) for key, inner in value.items()}
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return 0
    if isinstance(value, str):
        return ""
    if isinstance(value, (list, tuple)):
        return []
    return None


def _member_agent(agent: dict) -> dict:
    agent = dict(agent)
    agent["tools"] = []
    agent["capabilities"] = [
        {**c, "tool": None} if isinstance(c, dict) else c for c in agent.get("capabilities", ())
    ]
    brain = agent.get("brain")
    if isinstance(brain, dict):
        agent["brain"] = {key: value if key in ("mode", "indicator", "verified") else _blank(value)
                          for key, value in brain.items()}
    return agent


def route(path: str, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for one GET path. No socket involved - callable
    directly from a test.

    Reads the held system; builds nothing. `snapshot()` returns a fresh
    dict/tuple structure on every call even though the system underneath is
    the same one every time, so nothing a caller does to one response can
    reach back and change another.
    """
    if path == "/snapshot.json":
        data = _current_snapshot(system)
        return 200, json.dumps(data).encode("utf-8"), "application/json; charset=utf-8"
    if path == "/status":
        # Foundation Repair #5 (reconciliation audit, 2026-09-05): the
        # Control Center's own `status` view, reachable over the second
        # door this project already has for everything else - `talk`/
        # `message` share exchange(), and this shares render_overview()
        # with the terminal's own `status` command. Not a second summary
        # with its own JSON schema to keep in sync: the identical text a
        # terminal session would see for the identical question.
        return (
            200,
            render_overview(system.centre.overview()).encode("utf-8"),
            "text/plain; charset=utf-8",
        )
    if path == "/actions":
        # The durable counterpart to /status above - what `actions` shows
        # in the terminal, read from the identical store
        # exchange()'s own consequential-action recording writes to.
        entries = load_action_log(DEFAULT_ACTION_LOG_PATH)
        body = (
            "\n".join(entry.describe() for entry in entries[-20:])
            if entries
            else "no consequential actions recorded yet"
        )
        return 200, body.encode("utf-8"), "text/plain; charset=utf-8"
    if path == "/":
        data = _current_snapshot(system)
        return 200, render(data).encode("utf-8"), "text/html; charset=utf-8"
    if path in VENDOR_ASSETS:
        filename, content_type = VENDOR_ASSETS[path]
        return 200, (VENDOR_DIR / filename).read_bytes(), content_type
    if path.startswith("/artifact/"):
        return _route_artifact_file(path, system)
    if path.startswith("/project/"):
        return route_project_file(path, system)
    if path.split("?", 1)[0] == "/anchors.json" or path.startswith("/anchor/"):
        return route_anchor(path, system)
    if path.startswith("/surface/"):
        return route_surface(path, system)
    if path.split("?", 1)[0] == "/live.js":
        return 200, LIVE_RENDERER.read_bytes(), "text/javascript; charset=utf-8"
    if path.split("?", 1)[0] == "/live.json" or path.split("?", 1)[0] in ("/live", "/live/") or path.startswith("/live/"):
        return route_live(path, system)
    return 404, b"not found", "text/plain; charset=utf-8"


# GM-06: the one renderer every surface draws a live view with, and the one
# page a view is served on - both static files in ui/, so no markup lives here.
LIVE_RENDERER = Path(__file__).resolve().parent.parent / "ui" / "live_view.js"
LIVE_PAGE = Path(__file__).resolve().parent.parent / "ui" / "live.html"


def route_live(path: str, system: LiveSystem) -> tuple[int, bytes, str]:
    """GM-06 - live data-bound views, generic over what they show:

        GET /live.json                every declared view (what the index lists)
        GET /live/                    the index page
        GET /live/<view>.json         the view resolved now (the one JSON every surface draws)
        GET /live/<view>              the page showing it, redrawn as the data changes
        GET /live/look/<watch>.png    the latest picture a camera watch's perception saw

    Resolving only reads - never an operation a connection says changes
    something (``src/services/views/live_views.py``)."""
    from urllib.parse import unquote

    from src.services.views.live_views import resolve_view

    def answer(status: int, data: dict) -> tuple[int, bytes, str]:
        return status, json.dumps(data, default=str).encode("utf-8"), "application/json; charset=utf-8"

    ecosystem = getattr(system.runtime, "ecosystem", None)
    if ecosystem is None:
        return answer(404, {"error": "this system has no ecosystem stores"})
    if path.split("?", 1)[0] == "/live.json":
        return answer(200, {"views": [
            {"view_id": v.view_id, "title": v.title, "describe": v.describe()} for v in ecosystem.views.all()
        ]})
    rest = unquote(path.split("?", 1)[0][len("/live"):].strip("/"))
    if not rest:
        return 200, LIVE_PAGE.read_bytes(), "text/html; charset=utf-8"
    if rest.startswith("look/") and rest.endswith(".png"):
        from src.services.perception.frames import look_path

        watch = ecosystem.watches.get(rest[len("look/"):-len(".png")])
        picture = look_path(ecosystem, watch.watch_id) if watch is not None else None
        if picture is None or not picture.is_file():
            return 404, b"nothing seen yet", "text/plain; charset=utf-8"
        return 200, picture.read_bytes(), "image/png"
    wants_json = rest.endswith(".json")
    view = ecosystem.views.get(rest[: -len(".json")] if wants_json else rest)
    if view is None:
        return answer(404, {"error": f"there is no live view called '{rest}'"})
    if wants_json:
        return answer(200, resolve_view(view, ecosystem, system.runtime.connections))
    return 200, LIVE_PAGE.read_bytes(), "text/html; charset=utf-8"


def route_anchor(path: str, system: LiveSystem) -> tuple[int, bytes, str]:
    """GM-10 - surfaces anchored in physical space:

        GET /anchors.json          every declared anchor (where, its reach, what it stands for, what surface)
        GET /anchor/<name>.json    what that anchored surface shows now

    A client placed in the space (glasses, a phone held up to it) reads these
    and draws each surface where its anchor is."""
    from urllib.parse import unquote

    from src.services.interaction.spatial_input import anchor_view

    def answer(status: int, data: dict) -> tuple[int, bytes, str]:
        return status, json.dumps(data, default=str).encode("utf-8"), "application/json; charset=utf-8"

    ecosystem = getattr(system.runtime, "ecosystem", None)
    interaction = getattr(ecosystem, "interaction", None)
    if interaction is None:
        return answer(404, {"error": "this system has no spatial interaction"})
    if path.split("?", 1)[0] == "/anchors.json":
        return answer(200, {"anchors": [{**a.to_dict(), "text": a.describe()} for a in interaction.anchors.all()]})
    name = unquote(path.split("?", 1)[0][len("/anchor/"):])
    name = name[: -len(".json")] if name.endswith(".json") else name
    anchor = interaction.anchor(name)
    if anchor is None:
        return answer(404, {"error": f"there is no anchor called '{name}'"})
    return answer(200, anchor_view(anchor, ecosystem, system.runtime.connections))


def route_input(payload: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """GM-10 - ``POST /input``: a gesture, gaze or pointing event from any
    device, handled through the one door. What it was aimed at is found from
    the declared anchors and the spatial model; when a binding says it stands
    for words, those words are said in the room exactly as if typed - every
    capability and confirmation gate applies."""
    from src.services.interaction.spatial_input import InputEvent

    def answer(status: int, data: dict) -> tuple[int, bytes, str]:
        return status, json.dumps(data, default=str).encode("utf-8"), "application/json; charset=utf-8"

    ecosystem = getattr(system.runtime, "ecosystem", None)
    interaction = getattr(ecosystem, "interaction", None)
    if interaction is None:
        return answer(404, {"error": "this system has no spatial interaction"})
    try:
        event = InputEvent.from_dict(payload if isinstance(payload, dict) else {})
    except (ValueError, TypeError, KeyError) as exc:
        return answer(400, {"error": f"not an input event: {exc}"})
    outcome = interaction.handle(event, ecosystem)
    if outcome["says"]:
        try:
            with system.lock:
                turn = exchange(system.channel, system.room(), outcome["says"],
                                action_log_path=DEFAULT_ACTION_LOG_PATH, sessions=default_session_store())
        except Exception:  # noqa: BLE001 - an HTTP boundary must not crash the process
            logger.exception("input handling failed")
            return answer(500, {**outcome, "error": "the system failed to handle what that input stands for"})
        outcome = {**outcome, "outcome": turn.outcome, "handled_by": turn.handled_by,
                   "awaiting_confirmation": bool(getattr(turn, "awaiting_confirmation", False))}
    return answer(200, outcome)


def route_project_file(path: str, system: LiveSystem) -> tuple[int, bytes, str]:
    """GM-07 - a multi-file project opened as what it is, a set of files:

        GET /project/<id>/             its entry file (latest version)
        GET /project/<id>/<path>       one of its files
        GET /project/<id>/v<N>/<path>  a file of an exact earlier version

    Relative links between the project's files resolve here exactly as on any
    web server. A path outside the project, or one it does not hold, is an
    honest 404."""
    from urllib.parse import unquote

    from src.services.artifacts.projects import PROJECT_TYPE, media_type_of, read_project, safe_path

    rest = unquote(path.split("?", 1)[0][len("/project/"):])
    artifact_id, _sep, inner = rest.partition("/")
    artifact = system.runtime.artifacts.get(artifact_id)
    if artifact is None or artifact.type != PROJECT_TYPE:
        return 404, b"no project with that id", "text/plain; charset=utf-8"
    version = None
    head, _sep2, tail = inner.partition("/")
    if head[:1] == "v" and head[1:].isdigit():
        version, inner = int(head[1:]), tail
    try:
        content, root, _chosen = read_project(artifact, version)
        wanted = safe_path(inner) if inner else content.entry
    except Exception:  # noqa: BLE001 - an unknown version or an unsafe path is a plain 404
        return 404, b"not in this project", "text/plain; charset=utf-8"
    if content.file(wanted) is None:
        return 404, b"not in this project", "text/plain; charset=utf-8"
    file_path = root.joinpath(*wanted.split("/"))
    if not file_path.is_file():
        return 404, b"the file is missing on disk", "text/plain; charset=utf-8"
    media = media_type_of(wanted)
    if media.startswith("text/") or media in ("application/json", "image/svg+xml"):
        media += "; charset=utf-8"
    return 200, file_path.read_bytes(), media


def route_surface(path: str, system: LiveSystem) -> tuple[int, bytes, str]:
    """`GET /surface/<agent>/<kind>.json` - what one agent's screen shows now.

    Generic over agents and kinds: the agent must be registered, must declare
    the surface implemented (``describe_interface``, governed evolution
    applied), and must answer it through its own ``surface_view``. Fetched only
    when the page opens that screen - never on the snapshot poll - so a real
    mailbox is not read every few seconds."""
    from urllib.parse import unquote

    def answer(status: int, data: dict) -> tuple[int, bytes, str]:
        return status, json.dumps(data, default=str).encode("utf-8"), "application/json; charset=utf-8"

    parts = path[len("/surface/"):].split("?", 1)[0].split("/")
    if len(parts) != 2 or not parts[1].endswith(".json"):
        return answer(400, {"error": "use /surface/<agent>/<kind>.json"})
    agent_name, kind = unquote(parts[0]), unquote(parts[1][: -len(".json")]).lower()
    manager_name = system.manager.own_skills.name if system.manager.own_skills else None
    agent = system.manager.own_skills if agent_name == manager_name else system.manager.registry.get(agent_name)
    if agent is None:
        return answer(404, {"error": f"no such agent: {agent_name!r}"})
    if not describe_interface(agent, governed=system.centre.governed_values()).can_render(kind):
        return answer(404, {"error": f"{agent_name} has no '{kind}' screen"})
    view = getattr(agent, "surface_view", None)
    if not callable(view):
        return answer(404, {"error": f"{agent_name} declares '{kind}' but has nothing to show for it"})
    try:
        data = view(kind)
    except Exception as exc:  # noqa: BLE001 - a mailbox that cannot be read is reported, never hidden
        return answer(502, {"error": f"{agent_name} could not read it: {type(exc).__name__}: {exc}"})
    if data is None:
        return answer(404, {"error": f"{agent_name} has nothing to show for '{kind}'"})
    return answer(200, data)


# Every rendition format an artifact could plausibly have produced so
# far, mapped to its real MIME type - never a closed catalog forcing a
# code change per artifact type: a future rendition extension this
# dict does not yet name still serves, just as an ordinary octet
# stream, rather than being refused.
_RENDITION_CONTENT_TYPES = {
    "pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg",
    "mp4": "video/mp4", "wav": "audio/wav", "txt": "text/plain; charset=utf-8",
    # Campaign 2: genuine 3D content and translated subtitles.
    "glb": "model/gltf-binary", "vtt": "text/vtt; charset=utf-8", "srt": "text/plain; charset=utf-8",
    # Real Audio Recording/Capture checkpoint: every real MediaRecorder
    # container this project's own frontend may produce (see
    # _RECORDING_EXTENSIONS above) - "m4a" rather than "mp4" for a
    # Safari-style AAC-in-MP4 recording specifically so it is never
    # served under the same extension "mp4" already means for video.
    "webm": "audio/webm", "ogg": "audio/ogg", "m4a": "audio/mp4", "mp3": "audio/mpeg",
    # Post-Pre-Stage-9: code artifacts - always served as plain text, so a
    # browser shows the source and never executes it.
    **{ext: "text/plain; charset=utf-8" for ext in (
        "py", "js", "ts", "html", "css", "sql", "sh", "ps1", "java", "cs", "go", "rs", "json", "c", "cpp",
        "rb", "php", "kt", "swift",
    )},
}


def _route_artifact_file(path: str, system: LiveSystem) -> tuple[int, bytes, str]:
    """Serve one real, already-produced artifact rendition file -
    ``/artifact/<id>.<format>`` for the latest version's rendition in
    that format (a document's "pdf", an image/diagram's "png", or any
    future format a future artifact type produces - this route does not
    hardcode which). Reads the identical, authoritative ArtifactStore
    ``/snapshot.json`` itself reads (``system.runtime.artifacts``) -
    never a second lookup, and never a fabricated response: a missing
    artifact or a version with no rendition in the requested format (no
    rendering/generation engine configured) is an honest 404, not an
    empty or placeholder file.
    """
    remainder = path[len("/artifact/") :]
    artifact_id, sep, extension = remainder.rpartition(".")
    if not sep:
        return 404, b"not found", "text/plain; charset=utf-8"

    artifact = system.runtime.artifacts.get(artifact_id)
    if artifact is None:
        return 404, b"no artifact with that id", "text/plain; charset=utf-8"

    rendition_path = artifact.latest.renditions.get(extension)
    if not rendition_path:
        return 404, f"this artifact has no {extension!r} rendition".encode(), "text/plain; charset=utf-8"

    file_path = Path(rendition_path)
    if not file_path.is_file():
        return 404, b"the rendered file is missing on disk", "text/plain; charset=utf-8"

    content_type = _RENDITION_CONTENT_TYPES.get(extension, "application/octet-stream")
    # T-REC-03: "webm" is an ambiguous container - a real MediaRecorder
    # produces both audio-only voice recordings and audio+video screen/
    # camera ones under the identical extension (_recording_extension's
    # own fallback). The default above is audio/webm; a video_recording
    # artifact's own declared type is the one honest place to tell the
    # two apart, so its "webm" rendition is served under the content
    # type a <video> element actually needs to play it.
    if extension == "webm" and artifact.type == "video_recording":
        content_type = "video/webm"
    return 200, file_path.read_bytes(), content_type


def route_message(
    text: object, system: LiveSystem, *, to: object = None, voice_output: object = None
) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /message`. No socket involved.

    ``voice_output="device"`` means the listener's own device will voice the
    reply (through ``POST /speech``, in the answering agent's configured
    voice): the server then does not also play it on this machine's speakers,
    and the written answer is returned at once instead of after that playback
    has finished. Anything else keeps the original behaviour below.

    Malformed or empty text never reaches `Conversation.say()` or
    `ManagerAgent.handle_task()` - both live only inside `exchange()`, and
    this function returns before calling it.

    ``to``, when a non-empty string, is passed through as `exchange()`'s own
    ``addressed`` override - Stage 17's explicit agent-selector. Anything
    else (absent, empty, not a string) is treated as "no explicit choice",
    falling back to `exchange()`'s own text-inferred addressing - the exact
    behaviour this route already had before ``to`` existed.

    **Stage 17.3: this is the real production path Agent Presence is wired
    to.** ``exchange(..., speak=True)`` is called - the identical function
    a terminal ``talk`` command uses, now also asking the channel to
    ``deliver()`` the answer, which is the one real place a real (if
    unconfigured, honestly instant) ``speak()`` call happens and the one
    real place SPEAKING is asserted (see ``scripts/exchange.py`` and
    ``VoiceChannel.deliver()``). No new speech path, no fake timer: this
    route was already the production entry point for a typed message,
    and now genuinely reaches all the way to real playback and back.

    The one mutating call is made under `system.lock`: `exchange()` speaks
    in the room, asks the Manager, and may retain a memory, and two of
    those interleaving on two threads would be two people talking over each
    other in the same room. A failure inside it is reported as a failure -
    never turned into an invented success. Deliberately *not* held across
    the whole call is a live poll of ``GET /snapshot.json``: `PresenceRegistry`
    has its own, separate lock (see presence.py), so a concurrent read
    genuinely can observe SPEAKING while this one is still inside a real,
    blocking engine - not merely possible in theory, proven in
    tests/test_stage17_3_live_speaking_presence.py.

    **Stage 17.16: the same real LISTENING signal
    ``VoiceActivationSession.hear_activation()`` already asserts for the
    ambient-voice flow, now asserted here too - for exactly the one case
    where who is about to receive this request is genuinely known before
    ``exchange()`` does any routing: an explicit ``to``. An unaddressed
    message is resolved by ``exchange()``'s own routing, which this
    function has no way to know the outcome of in advance - guessing
    would be exactly the "asserted, not derived" mistake this module
    refuses, so no LISTENING signal is asserted for that case at all,
    honestly. Cleared in ``finally`` so a raised exception can never
    leave a stale LISTENING behind - the identical exception-safety
    ``speaking()`` itself already has. Never a second presence
    mechanism: the same shared ``PresenceRegistry``
    ``VoiceChannel.deliver()``'s own SPEAKING assertion already writes
    to, through its own, already-existing ``set``/``clear`` pair.
    """
    if not isinstance(text, str) or not text.strip():
        return (
            400,
            json.dumps({"error": "message text must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    addressed = to.strip() if isinstance(to, str) and to.strip() else None
    # Only a real, registered agent is marked LISTENING - the identical
    # "is this an agent?" guard VoiceChannel.deliver() itself already
    # applies before attributing SPEAKING.
    listening_for = addressed if addressed and system.manager.registry.get(addressed) is not None else None

    presence = system.runtime.presence_registry
    if listening_for:
        presence.set(listening_for, PresenceState.LISTENING)
    try:
        with system.lock:
            turn = exchange(
                system.channel, system.room(), text.strip(),
                addressed=addressed, speak=voice_output != "device", action_log_path=DEFAULT_ACTION_LOG_PATH,
                sessions=default_session_store(),
            )
    except Exception:  # noqa: BLE001 - an HTTP boundary must not crash the process
        logger.exception("live message handling failed")
        return (
            500,
            json.dumps({"error": "the system failed to handle that message"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    finally:
        if listening_for:
            presence.clear(listening_for)

    body = json.dumps(
        {
            "handled_by": turn.handled_by,
            "delegated": turn.delegated,
            "outcome": turn.outcome,
            # What is said aloud - the identical words a spoken delivery on
            # this machine says (``speakable``), for a device that voices the
            # reply itself through POST /speech.
            "speech": speakable(turn),
            "succeeded": turn.succeeded,
            "brain_mode": turn.brain_mode,
            "specialist_brain_mode": turn.specialist_brain_mode,
            "memory_written": turn.memory_written,
            "invited": turn.invited,
            # Stage 12 closure: the presentation-shaped reaction a genuine
            # milestone produced, if any - the real event/consumption
            # boundary a future avatar/environment renderer would read
            # from. None for every ordinary turn.
            "celebration": turn.celebration,
            # Phase 10: a discussion's report (each turn under its own
            # speaker's name) and anyone excused from the room - read from
            # the turn, None for every ordinary turn.
            "discussion": turn.discussion,
            "dismissed": turn.dismissed,
        }
    ).encode("utf-8")
    return 200, body, "application/json; charset=utf-8"


def route_avatar(agent: object, avatar_id: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /avatar`. No socket involved.

    Resolves ``agent`` to its own real Memory through `memory_for()`
    (scripts/exchange.py) - the same rule
    `src/control_center/observer.py` already applies, shared rather than
    reimplemented here - and never a new agent: an unrecognised name
    writes nothing.

    The write itself is `set_avatar_preference()`, the identical governed
    path a terminal session's own `avatar` command uses - this route is
    another caller of it, not a second implementation.
    """
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    if not isinstance(avatar_id, str) or not avatar_id.strip():
        return (
            400,
            json.dumps({"error": "avatar_id must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    memory = memory_for(system.manager, agent)

    if memory is None:
        return (
            404,
            json.dumps({"error": f"no such agent: {agent!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    with system.lock:
        ok = set_avatar_preference(
            agent,
            avatar_id,
            provider=system.runtime.avatar_provider,
            recall=memory.recall,
            remember=memory.remember,
            forget=memory.forget,
        )

    if not ok:
        return (
            400,
            json.dumps({"error": f"no such avatar: {avatar_id!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    return (
        200,
        json.dumps({"agent": agent, "avatar_id": avatar_id.strip().lower()}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_experience(record_id: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /experience`. No socket involved.

    General Time/Event Awareness + Proactive Visual Experience
    checkpoint: the one real acknowledgement a served page calls once
    it has genuinely presented a pending experience - `deliver_experience()`
    (`src/manager/proactive_experience.py`), the identical governed
    write path Control Center's own read would otherwise never trigger,
    since presenting something is an action a *frontend* takes, never a
    side effect of merely reading a snapshot.

    Marking something delivered that was never genuinely presented
    would be exactly the "duplicate triggering never actually shown"
    failure requirement 10 refuses - so this route exists at all only
    because the caller (the served page's own render step) is the one
    place that can honestly say the presentation happened.
    """
    if not isinstance(record_id, str) or not record_id.strip():
        return (
            400,
            json.dumps({"error": "record_id must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    with system.lock:
        delivered = deliver_experience(system.manager, record_id.strip())

    if delivered is None:
        return (
            404,
            json.dumps({"error": f"no such pending experience: {record_id!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    return (
        200,
        json.dumps({"record_id": delivered.record_id, "delivered": delivered.delivered}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_profile(agent: object, fields: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /profile`. No socket involved.

    Stage 17.4: the write path for the *other* dimensions of a
    ``DigitalHumanProfile`` - posture, clothing, idle/listening/
    speaking behaviour, expression and gesture style - never the
    avatar itself, which stays exactly `POST /avatar` above.

    Resolves ``agent`` through `memory_for()`, the identical rule
    every other write route in this file already applies - an
    unrecognised name writes nothing. The write itself is
    `set_digital_human_style()`, the identical governed path a
    terminal session's own `profile` command uses - this route is
    another caller of it, not a second implementation.
    """
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    if not isinstance(fields, dict) or not fields:
        return (
            400,
            json.dumps({"error": "fields must be a non-empty object"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in fields.items()):
        return (
            400,
            json.dumps({"error": "every field name and value must be a string"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    memory = memory_for(system.manager, agent)

    if memory is None:
        return (
            404,
            json.dumps({"error": f"no such agent: {agent!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    with system.lock:
        ok = set_digital_human_style(
            agent, fields, recall=memory.recall, remember=memory.remember, forget=memory.forget
        )

    if not ok:
        return (
            400,
            json.dumps(
                {"error": f"invalid field(s) or empty value(s) in {fields!r}"}
            ).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    return (
        200,
        json.dumps({"agent": agent, "fields": fields}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_environment(agent: object, environment_id: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /environment`. No socket involved.

    Whole-System Reality Audit: the identical write path a terminal
    session's own `environment` command now calls
    (`set_environment_preference()`) - found missing entirely until
    that audit, the same gap avatar itself had before Stage 17's own
    preference work. This route is another caller of it, never a
    second implementation, mirroring `route_avatar` exactly.
    """
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    if not isinstance(environment_id, str) or not environment_id.strip():
        return (
            400,
            json.dumps({"error": "environment_id must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    memory = memory_for(system.manager, agent)

    if memory is None:
        return (
            404,
            json.dumps({"error": f"no such agent: {agent!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    with system.lock:
        ok = set_environment_preference(
            agent,
            environment_id,
            provider=system.runtime.environment_provider,
            recall=memory.recall,
            remember=memory.remember,
            forget=memory.forget,
        )

    if not ok:
        return (
            400,
            json.dumps({"error": f"no such environment: {environment_id!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    return (
        200,
        json.dumps({"agent": agent, "environment_id": environment_id.strip().lower()}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_workspace_enter(agent: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /workspace/enter`. No socket involved.

    The one real acknowledgement a served page calls once a person has
    genuinely entered an agent's own 3D Workspace - never a side effect of
    merely reading a snapshot (GET requests stay unlocked and idempotent),
    the identical "the caller is the only place that can honestly say the
    thing happened" reasoning `route_experience` above already documents
    for its own event.

    Resolves ``agent`` through `memory_for()`, the identical rule every
    other write route in this file already applies - an unrecognised name,
    or one with no Memory, writes nothing. Refuses an agent that has not
    actually declared `InterfaceFeature.WORKSPACE` (see
    `src/control_center/interfaces.py`): entering a Workspace that was never
    offered would be the frontend inventing a capability the agent itself
    never claimed, exactly what `InterfaceDescriptor`'s own docstring calls
    out as a lie a screen must not tell.

    The write itself is `record_workspace_entry()`
    (`src/services/identity/workspace.py`), the identical governed
    forget-then-remember path `set_avatar_preference` already established -
    this route is another caller of it, never a second implementation.
    """
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    manager_name = system.manager.own_skills.name if system.manager.own_skills else None
    resolved = system.manager.own_skills if agent == manager_name else system.manager.registry.get(agent)
    if resolved is None:
        return (
            404,
            json.dumps({"error": f"no such agent: {agent!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    interface = describe_interface(resolved, governed=system.centre.governed_values())
    if not interface.can_render(InterfaceFeature.WORKSPACE):
        return (
            400,
            json.dumps({"error": f"'{agent}' has no Workspace to enter"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    memory = memory_for(system.manager, agent)
    if memory is None:
        return (
            404,
            json.dumps({"error": f"no such agent: {agent!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    with system.lock:
        session = record_workspace_entry(
            agent, recall=memory.recall, remember=memory.remember, forget=memory.forget
        )

    return (
        200,
        json.dumps({"agent": agent, "workspace": session.to_dict()}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_workspace_select(agent: object, workspace: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /workspace/select`. No socket involved.

    The page's workspace switcher: one agent moved into one of the workspaces
    the owner gave it, through the Manager's own ``workspace`` tool - the same
    write conversation makes - so the page, the Control Center and the running
    agent read one saved fact. A workspace the agent does not have, an
    archived one or an unknown agent is refused with the reason."""
    if not isinstance(agent, str) or not agent.strip() or not isinstance(workspace, str) or not workspace.strip():
        return 400, json.dumps({"error": "agent and workspace must not be empty"}).encode("utf-8"), "application/json; charset=utf-8"
    tools = system.manager.own_skills.tools if system.manager.own_skills is not None else None
    if tools is None or not tools.permits("workspace"):
        return 409, json.dumps({"error": "workspaces are not available in this session"}).encode("utf-8"), "application/json; charset=utf-8"
    with system.lock:
        outcome = tools.invoke("workspace", {"operation": "enter", "content": json.dumps({"agent": agent, "workspace": workspace})})
    if not outcome.ok:
        reason = str(outcome.error or "").split(": ", 1)[-1]
        return 400, json.dumps({"error": reason}).encode("utf-8"), "application/json; charset=utf-8"
    return 200, outcome.output.encode("utf-8"), "application/json; charset=utf-8"


# Real Audio Recording/Capture: four small routes for the one thing only a
# browser can actually do - capture microphone bytes and hand them over.
# None of these touch a capability, a claims= predicate or the Brain:
# recognising "start recording" in words is a Manager capability's job
# (src/manager/capabilities.py's start_recording/stop_recording/
# cancel_recording), reached through the existing /message route exactly
# like every other natural-language request. These routes are the other
# half - what happens once a real user gesture and real captured bytes
# exist - mirroring route_workspace_enter's own "a UI action the frontend
# must actually perform" shape rather than a conversational one.
#
# Every real MediaRecorder mimeType this project's own frontend requests
# (see ui/index.html's own RECORDING_MIME_CANDIDATES), mapped to the file
# extension _RENDITION_CONTENT_TYPES already knows how to serve back -
# never a closed catalog forcing a code change per browser: an
# unrecognised mime type still saves, under "webm", the most broadly
# supported real container this project can honestly claim.
_RECORDING_EXTENSIONS = {
    "audio/webm": "webm",
    "audio/ogg": "ogg",
    "audio/mp4": "m4a",
    "audio/aac": "m4a",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/mpeg": "mp3",
}


def _recording_extension(mime_type: object) -> str:
    base = str(mime_type or "").split(";")[0].strip().lower()
    return _RECORDING_EXTENSIONS.get(base, "webm")


_RECORDING_KINDS = ("audio", "screen", "camera")


def route_recording_started(
    agent: object, purpose: object, system: LiveSystem, kind: object = None,
) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /recording/started`. No socket
    involved.

    The one real acknowledgement a served page calls once a genuine user
    gesture has actually opened a browser microphone/screen/camera
    stream - never called speculatively, and never a claim this route
    itself verifies (it cannot reach into a browser to check; it takes
    the caller's word for the same reason `route_experience` already
    does for "this was genuinely presented"). Works whether or not a
    natural-language "start recording" preceded it - see
    `RecordingSessionRegistry.mark_recording`'s own docstring for why a
    person pressing a real Start control with nothing said first must
    not be refused. ``kind`` (T-REC-03) names which real device the
    frontend actually opened - unrecognised or absent falls back to
    "audio" honestly, never guessed from anything else.
    """
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    if memory_for(system.manager, agent) is None:
        return (
            404,
            json.dumps({"error": f"no such agent: {agent!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    purpose_value = str(purpose).strip() if isinstance(purpose, str) and purpose.strip() else None
    kind_value = str(kind).strip().lower() if isinstance(kind, str) and kind.strip().lower() in _RECORDING_KINDS else None
    with system.lock:
        session = system.runtime.recording_sessions.mark_recording(agent, purpose_value, kind_value)
    return (
        200,
        json.dumps({"agent": agent, "session": session.to_dict()}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_recording_save(
    agent: object, purpose: object, audio_base64: object, mime_type: object,
    duration_seconds: object, system: LiveSystem, kind: object = None,
) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /recording/save`. No socket
    involved.

    The one real, governed write for a finished recording - a brand-new
    artifact (`register_new_artifact`, the identical shared helper every
    other real, produced artifact in this project already uses to write
    content.json plus one real rendition) and, alongside it, a real
    Memory reference under `MemoryCategory.AUDIO_RECORDING`/
    `VIDEO_RECORDING` (T-REC-03: screen and camera share the latter,
    distinguished by `source`), through `retain_for`'s own governed
    path - never the raw audio/video itself, which stays exactly where
    the artifact store already keeps every other media artifact's
    bytes. ``kind`` names which real device the frontend actually
    captured from - unrecognised or absent falls back to the live
    session's own kind, then honestly to "audio".

    The artifact write is the source of truth for "this recording is
    genuinely saved" - a Memory-policy refusal (vanishingly unlikely for
    a short, generated description) still leaves the real audio
    retrievable through the artifact store, honestly reported rather
    than silently discarding a person's real recording over a metadata
    technicality.
    """
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    if not isinstance(audio_base64, str) or not audio_base64.strip():
        return (
            400,
            json.dumps({"error": "audio_base64 must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    memory = memory_for(system.manager, agent)
    if memory is None:
        return (
            404,
            json.dumps({"error": f"no such agent: {agent!r}"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    retain = retain_for(system.manager, agent)
    if retain is None:
        return (
            404,
            json.dumps({"error": f"'{agent}' has no governed way to retain a recording"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    try:
        audio_bytes = base64.b64decode(audio_base64, validate=True)
    except (ValueError, TypeError):
        return (
            400,
            json.dumps({"error": "audio_base64 is not valid base64"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    if not audio_bytes:
        return (
            400,
            json.dumps({"error": "the recording is empty - nothing was captured"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    purpose_value = str(purpose).strip() if isinstance(purpose, str) and purpose.strip() else "general"
    extension = _recording_extension(mime_type)
    duration_value = duration_seconds if isinstance(duration_seconds, (int, float)) else None

    with system.lock:
        # The live session's own kind is the authoritative record of which
        # real device this capture actually used (set when the frontend's
        # getUserMedia/getDisplayMedia call opened it) - the explicit
        # ``kind`` argument only overrides it when the session itself
        # somehow disagrees or is absent, never guessed from the mime type.
        existing_session = system.runtime.recording_sessions.get(agent)
        kind_value = str(kind).strip().lower() if isinstance(kind, str) and kind.strip().lower() in _RECORDING_KINDS else None
        capture_kind = kind_value or (existing_session.kind if existing_session is not None else "audio")
        system.runtime.recording_sessions.mark_saving(agent)
        if capture_kind in ("screen", "camera"):
            artifact_type = "video_recording"
            title = f"{capture_kind.title()} recording ({purpose_value})"
            content_bytes = VideoRecordingContent(purpose=purpose_value, source=capture_kind).to_json().encode("utf-8")
        else:
            artifact_type = "voice_recording"
            title = f"Voice recording ({purpose_value})"
            content_bytes = VoiceRecordingContent(purpose=purpose_value).to_json().encode("utf-8")
        artifact = register_new_artifact(
            system.runtime.artifacts,
            type=artifact_type,
            owner_agent=agent,
            title=title,
            content_bytes=content_bytes,
            rendition_format=extension,
            rendition_bytes=audio_bytes,
        )
        record = build_recording_record(
            purpose=purpose_value,
            artifact_id=artifact.artifact_id,
            created_by=agent,
            duration_seconds=duration_value,
            mime_type=str(mime_type or ""),
            rendition_format=extension,
            capture_kind=capture_kind,
        )
        verdict = retain(record)
        session = system.runtime.recording_sessions.mark_saved(agent, artifact.artifact_id)

    return (
        200,
        json.dumps(
            {
                "agent": agent,
                "artifact_id": artifact.artifact_id,
                "rendition_format": extension,
                "memory_saved": bool(verdict.allowed),
                "memory_reason": verdict.reason if not verdict.allowed else "",
                "session": session.to_dict(),
            }
        ).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_translate_text(
    text: object, target: object, source: object, speak: object, system: LiveSystem,
) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /translate/text` - typed words translated
    offline, and spoken in that language when a local voice can. The
    interpreter's refusals are LookupErrors carrying a person-facing reason, so
    this route imports no domain module."""
    interpreter = getattr(system.runtime, "translation", None)
    if interpreter is None or not interpreter.translates:
        reason = interpreter.status()["reason"] if interpreter is not None else "translation is not assembled"
        return _json_error(409, reason)
    if not isinstance(text, str) or not text.strip():
        return _json_error(400, "'text' must be a non-empty string")
    if not isinstance(target, str) or not target.strip():
        return _json_error(400, "'target' must name a language")
    try:
        result = interpreter.translate_text(text, target, source if isinstance(source, str) and source.strip() else None)
        if speak in (True, "local"):
            wav, voice, spoken_by = interpreter.speak(result.text, result.target)
        else:
            wav, voice, spoken_by = None, "", ("device" if speak == "device" else "none")
    except LookupError as exc:
        return _json_error(400, str(exc))
    body = {
        "text": result.text, "source": result.source, "target": result.target, "route": list(result.route),
        "audio_base64": base64.b64encode(wav).decode("ascii") if wav else None,
        "audio_format": "wav" if wav else None, "voice": voice, "spoken_by": spoken_by,
    }
    return 200, json.dumps(body).encode("utf-8"), "application/json; charset=utf-8"


def route_translate_speech(
    audio_base64: object, target: object, pair: object, speak: object, system: LiveSystem,
    outputs: object = None,
) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /translate/speech` - one utterance heard,
    translated towards the other person of a language pair (or into ``target``),
    and returned as words plus audio this device plays."""
    interpreter = getattr(system.runtime, "translation", None)
    if interpreter is None:
        return _json_error(409, "translation is not assembled in this session")
    if not isinstance(audio_base64, str) or not audio_base64.strip():
        return _json_error(400, "audio_base64 must not be empty")
    try:
        audio = base64.b64decode(audio_base64, validate=True)
    except (ValueError, TypeError):
        return _json_error(400, "audio_base64 is not valid base64")
    languages = [str(item) for item in pair][:2] if isinstance(pair, list) and len(pair) >= 2 else None
    if languages is None and not (isinstance(target, str) and target.strip()):
        return _json_error(400, "give 'pair' (two languages) or 'target'")
    try:
        turn = interpreter.interpret_speech(
            audio, target=None if languages else target, pair=languages,
            speak=speak if isinstance(speak, str) else speak is not False,
        )
    except LookupError as exc:
        return _json_error(422 if interpreter.listens and interpreter.translates else 409, str(exc))
    body = turn.to_dict()
    # The same translated turn routed to further outputs - the live display
    # (subtitles on the page, the Control Center, a connected screen).
    if isinstance(outputs, list) and "display" in outputs:
        display = getattr(system.runtime, "translation_display", None)
        if display is not None:
            from src.services.translation.outputs import TimedLine

            display.publish([TimedLine(0.0, 0.0, turn.heard, turn.translation)], source=turn.source, target=turn.target,
                            origin="speech")
            body["routed_to"] = ["display"]
    return 200, json.dumps(body).encode("utf-8"), "application/json; charset=utf-8"


# REPAIR-01/02: where a supplied file may come from over HTTP. Two doors,
# one mechanism - the conversation composer and Control Center's Manage.
_UPLOAD_SOURCES = frozenset({"conversation", "control_center"})

# The largest request body this server reads at all: a base64-encoded file
# at the ingestion limit, plus its JSON envelope. Anything larger is refused
# before it is read into memory.
MAX_POST_BYTES = (MAX_SUPPLIED_FILE_BYTES * 4) // 3 + 64 * 1024

# Phase 11 closure (2026-12-15, ledger P11Y-08): a refused request's body is
# drained before its connection closes - at most this much, for at most this
# long, discarded and never parsed. See SnapshotHandler._discard_unread_body.
REFUSED_BODY_DRAIN_BYTES = 1024 * 1024
REFUSED_BODY_DRAIN_SECONDS = 2.0


def _json_error(status: int, message: str) -> tuple[int, bytes, str]:
    return status, json.dumps({"error": message}).encode("utf-8"), "application/json; charset=utf-8"


_SPEECH_LOCK = threading.Lock()


def route_speech(agent: object, text: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /speech` - one piece of an agent's reply
    in that agent's own configured voice, as audio the listener's device plays.

    The page asks sentence by sentence, fetching the next while the current
    one plays, so the first words are heard after one sentence's synthesis
    rather than the whole reply's. The voice is resolved by the channel exactly
    as a spoken delivery would be (``VoiceChannel.spoken_audio_for``); a system
    with no voice provider is refused with the reason and how to choose one -
    the page then says so in writing and never substitutes another voice.

    Held under its own lock, not the conversation's: a local engine is not
    safe to call from two threads, and a reply being voiced must not stop the
    next message from being answered."""
    from src.channels.speech import SpeechUnavailable

    if not isinstance(agent, str) or not agent.strip():
        return _json_error(400, "give the 'agent' whose voice this is")
    if not isinstance(text, str) or not text.strip():
        return _json_error(400, "give the 'text' to say")
    if system.manager.registry.get(agent.strip()) is None:
        return _json_error(404, f"no agent called '{agent.strip()}'")
    spoken_audio_for = getattr(system.channel, "spoken_audio_for", None)
    if not callable(spoken_audio_for):
        return _json_error(409, f"the {system.channel.name} channel carries no speech engine")
    try:
        with _SPEECH_LOCK:
            spoken = spoken_audio_for(agent.strip(), text.strip())
    except SpeechUnavailable as exc:
        return _json_error(409, str(exc))
    except Exception as exc:  # noqa: BLE001 - a provider failure is reported, never hidden
        logger.exception("speech synthesis failed")
        return _json_error(502, f"the voice provider could not speak that: {exc}")
    audio_seconds = None
    try:
        import io
        import wave

        with wave.open(io.BytesIO(spoken.audio)) as handle:
            audio_seconds = round(handle.getnframes() / handle.getframerate(), 3)
    except Exception:  # noqa: BLE001 - a non-WAV provider simply reports no duration
        audio_seconds = None
    body = {
        "agent": agent.strip(),
        "audio_base64": base64.b64encode(spoken.audio).decode("ascii"),
        "format": spoken.format,
        "provider": spoken.provider,
        "voice": spoken.voice,
        "language": spoken.language,
        "pace": spoken.pace,
        "text": spoken.text,
        "synthesis_seconds": round(spoken.synthesis_seconds, 3),
        "note": spoken.note,
        "audio_seconds": audio_seconds,
    }
    return 200, json.dumps(body).encode("utf-8"), "application/json; charset=utf-8"


def route_upload(
    agent: object, filename: object, mime_type: object, data_base64: object, source: object,
    system: LiveSystem,
) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /upload`. No socket involved.

    REPAIR-01/02 (user-facing file ingestion): the one HTTP door through
    which a person supplies a real file - a PDF, a document, an image, a
    recording, a video - as bytes, never as a server filesystem path.
    Registered through the one governed ingestion mechanism
    (``ingest_supplied_file``) into the identical ArtifactStore every other
    artifact lives in; identical bytes supplied twice are recognised rather
    than duplicated.

    Shared from the conversation (``source == "conversation"``), the share
    is also recorded in the room (``record_shared_file``) with the
    artifact's id, so "what does this PDF say" in the person's next line
    resolves to exactly this file. Added from the Control Center, it is
    registered and nothing is said in the room.
    """
    if not isinstance(agent, str) or not agent.strip():
        return _json_error(400, "agent must not be empty")
    if not isinstance(data_base64, str) or not data_base64.strip():
        return _json_error(400, "data_base64 must not be empty")
    origin = source if isinstance(source, str) else ""
    if origin not in _UPLOAD_SOURCES:
        return _json_error(400, f"source must be one of: {', '.join(sorted(_UPLOAD_SOURCES))}")
    if memory_for(system.manager, agent) is None:
        return _json_error(404, f"no such agent: {agent!r}")
    try:
        data = base64.b64decode(data_base64, validate=True)
    except (ValueError, TypeError):
        return _json_error(400, "data_base64 is not valid base64")

    with system.lock:
        try:
            artifact, created = ingest_supplied_file(
                system.runtime.artifacts, owner_agent=agent, filename=filename, data=data,
                source=origin, media_type=mime_type if isinstance(mime_type, str) else "",
            )
        except IngestionError as exc:
            return _json_error(413 if len(data) > MAX_SUPPLIED_FILE_BYTES else 400, str(exc))

        units = read_artifact_units(artifact)
        kind = artifact.latest.metadata.get("content_kind", "other")
        shared = False
        if origin == "conversation":
            readable = (
                f"{len(units)} readable {units[0].locator.split(' ', 1)[0]}(s)" if units else "no readable text"
            )
            shared = record_shared_file(
                system.room(),
                description=(
                    f"{SHARED_FILE_PREFIX} {artifact.latest.title} "
                    f"(artifact {artifact.artifact_id}, {kind}, {readable})"
                ),
                addressed=agent,
            )

    return (
        200,
        json.dumps(
            {
                "agent": agent,
                "artifact_id": artifact.artifact_id,
                "filename": artifact.latest.title,
                "created": created,
                "content_kind": kind,
                "rendition_format": next(iter(artifact.latest.renditions), ""),
                "readable_units": len(units),
                "shared_in_conversation": shared,
            }
        ).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_recording_cancel(agent: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /recording/cancel`. No socket
    involved. Discards an in-progress session without saving - refuses
    honestly (400) when nothing was in progress, rather than reporting a
    cancellation that did not happen."""
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    with system.lock:
        cancelled = system.runtime.recording_sessions.cancel(agent)
    if not cancelled:
        return (
            400,
            json.dumps({"error": "there is no recording in progress to cancel"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    return (
        200,
        json.dumps({"agent": agent, "cancelled": True}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_recording_failed(agent: object, reason: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /recording/failed`. No socket
    involved. The frontend's own honest report that capture could not
    happen - a denied microphone permission, an unsupported runtime, a
    genuine MediaRecorder error - so the session reads FAILED with the
    real reason rather than silently reverting to READY with nothing
    explained."""
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    reason_text = str(reason).strip() if isinstance(reason, str) and reason.strip() else "recording failed"
    with system.lock:
        session = system.runtime.recording_sessions.mark_failed(agent, reason_text)
    return (
        200,
        json.dumps({"agent": agent, "session": session.to_dict()}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


def route_recording_clear(agent: object, system: LiveSystem) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /recording/clear`. No socket
    involved. Returns this agent to the honest READY default once a
    SAVED/FAILED/CANCELLED session has genuinely been acknowledged on
    screen - see `RecordingSessionRegistry.clear`'s own docstring."""
    if not isinstance(agent, str) or not agent.strip():
        return (
            400,
            json.dumps({"error": "agent must not be empty"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    with system.lock:
        system.runtime.recording_sessions.clear(agent)
    return (
        200,
        json.dumps({"agent": agent, "cleared": True}).encode("utf-8"),
        "application/json; charset=utf-8",
    )


# Foundation Repair #5, part 2 (reconciliation audit, 2026-09-05): the
# management verbs run_command() already handles for a terminal, minus
# "talk"/free text. That one stays exclusively /message's - a second way to
# have a conversation would be a second implementation of the one thing
# exchange() exists to be the only door to (see route_message's own
# docstring). Everything below is administrative: provider/credential
# selection, connections, capabilities, voice, ecosystem, avatar/environment/
# profile by verb instead of by dedicated route, status, and durable history -
# exactly the surface an operator already has at a terminal, offered through
# this project's other door.
MANAGEMENT_VERBS = frozenset(
    {
        "status", "history", "actions", "unresolved", "avatar", "environment",
        "profile", "voice", "review", "capabilities", "provider", "connections",
        "services", "sites", "ecosystem", "tasks", "artifacts", "personal", "governance",
        "calendar", "experience", "workspace", "recordings", "translation",
        # Final ecosystem closure: creating specialists and granting capabilities.
        "agent", "agents",
    }
    # Integration repair (2026-12-14): the GM mechanisms' own Control Center
    # verbs (observe, conditions, spatial, projects, deploy, supervise,
    # anchors, input, capture, sensitivity, groups, views, analyze, ...,
    # access) were reachable from the terminal only - the page's console
    # refused every one as "not a management command". Their writes are
    # administrative writes (classify_mechanism_write), so here they still
    # need the confirmation token like every other. "tick" stays a terminal
    # and heartbeat verb: this server already runs the tick on its own.
    | frozenset(verb for verb in MECHANISM_VERBS if verb != "tick")
)

# No real terminal is attached to an HTTP request, so there is no width to
# ask for - a fixed, reasonable column count, the same role a default would
# play if run_command's own columns parameter had one.
COMMAND_COLUMNS = 100


# ---------------------------------------------------------------------------
# Control Center repair item #3 (2026-09-07): confirmation for
# administrative writes.
#
# Not the conversational PendingConfirmation/ActivitySessions machinery
# (src/manager/guided_interaction.py) - that mechanism is tied to a
# multi-turn Conversation and a Brain's own yes/no judgment, built for a
# fundamentally different shape of interaction (a person talking, across
# turns) than a stateless administrative POST. This is the same
# *principle* - nothing consequential happens without an explicit second,
# confirming step - applied to the shape /command actually has: describe,
# then require an exact, single-use, short-lived token back before
# executing. Enforced here, server-side, so a direct API call (curl,
# a script) cannot skip it by simply omitting a UI dialog - the dialog is
# not the governance boundary, this is.
#
# Scope, stated once: only the administrative-write examples the repair
# report actually named - provider add/select/revoke, connections
# connect/disconnect, capabilities enable/disable, and ecosystem's own
# approving run/rollback. Read-only verbs, and the pre-existing
# avatar/environment/profile/voice preference-setting verbs, are
# unaffected - those are cosmetic preferences, not the credential/
# provider/capability/evolution surface this item is about.
_PENDING_CONFIRMATIONS: "dict[str, tuple[str, float]]" = {}
_CONFIRMATION_TTL_SECONDS = 120


def _sweep_expired_confirmations(now: float) -> None:
    expired = [token for token, (_, expires_at) in _PENDING_CONFIRMATIONS.items() if now > expires_at]
    for token in expired:
        _PENDING_CONFIRMATIONS.pop(token, None)


def _issue_confirmation_token(command: str) -> str:
    now = time.monotonic()
    _sweep_expired_confirmations(now)
    token = secrets.token_urlsafe(16)
    _PENDING_CONFIRMATIONS[token] = (command, now + _CONFIRMATION_TTL_SECONDS)
    return token


def _consume_confirmation_token(token: object, command: str) -> bool:
    """True only if `token` is real, unexpired, single-use, and was
    issued for this *exact* command string - never a token from a
    different write, and never usable twice."""
    if not isinstance(token, str) or not token:
        return False
    entry = _PENDING_CONFIRMATIONS.pop(token, None)
    if entry is None:
        return False
    pending_command, expires_at = entry
    return time.monotonic() <= expires_at and pending_command == command


def route_command(
    command: object,
    confirm_token: object,
    system: LiveSystem,
    *,
    action_log_path: "str | Path | None" = None,
) -> tuple[int, bytes, str]:
    """Decide what to answer for `POST /command` - administrative Control
    Center commands, reachable over this project's second door.

    Reuses `run_command` verbatim - the identical function
    `scripts/control_center.py`'s own terminal loop calls for every one of
    these verbs, against the identical `ControlCenter`/`CredentialStore`/
    `EcosystemRegistry` a terminal session reads and writes. Nothing here is
    a second provider-management implementation, a second capability
    registry reader, or a second credential store - see
    `run_provider_command`'s own docstring for why an account added this
    way is exactly as real, and exactly as unable to echo a secret back
    (`ProviderAccount.describe()` never carries one), as one added from a
    terminal.

    Restricted to `MANAGEMENT_VERBS`: "talk" and free text are refused here
    with a clear pointer to `/message`, so this never becomes a second way
    to hold a conversation.

    Administrative writes (see `classify_administrative_write`) never
    execute on this call - the first call always returns a description and
    a fresh token; only a second call carrying that exact token, for that
    exact command, executes. Everything else (every read-only view, and
    every pre-existing preference-setting verb) executes immediately,
    exactly as before this item existed.

    ``action_log_path``, when given, is passed straight through to
    ``run_command`` - the one real place that both classifies and records
    an administrative write (see its own docstring), reused here rather
    than a second recording call at this layer, so a command run from a
    terminal and the identical command run from here are recorded by the
    identical code, once. Never recorded for the earlier "pending" return
    above, so a cancelled write leaves no record. None (the default)
    writes nothing - the identical opt-in shape ``scripts/exchange.py``'s
    own ``action_log_path`` parameter already has. Production callers
    pass the real, shared default path explicitly.
    """
    if not isinstance(command, str) or not command.strip():
        return (
            400,
            json.dumps({"error": "'command' must be a non-empty string"}).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    normalised = command.strip()
    verb = normalised.split(None, 1)[0].lower()
    # REPAIR-01/02: "artifacts add <path>" reads a file from *this machine's*
    # disk - the terminal's own local door. Over the network it would let a
    # request name any server path, so it is refused here; a browser
    # supplies the file's bytes through POST /upload instead.
    if verb == "artifacts" and normalised.split(None, 2)[1:2] == ["add"]:
        return _json_error(
            400,
            "'artifacts add' takes a path on the server's own disk and is refused over the "
            "network - use the Add file control (POST /upload) to supply a file instead",
        )
    if verb not in MANAGEMENT_VERBS:
        return (
            400,
            json.dumps(
                {
                    "error": (
                        f"'{verb}' is not a management command - use POST /message "
                        "to hold a conversation instead"
                    ),
                    "management_commands": sorted(MANAGEMENT_VERBS),
                }
            ).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    with system.lock:
        requires_confirmation, description = classify_administrative_write(normalised)
        if requires_confirmation and not _consume_confirmation_token(confirm_token, normalised):
            token = _issue_confirmation_token(normalised)
            return (
                200,
                json.dumps(
                    {
                        "requires_confirmation": True,
                        "description": description,
                        "confirm_token": token,
                    }
                ).encode("utf-8"),
                "application/json; charset=utf-8",
            )

        result = run_command(
            system.centre, normalised, COMMAND_COLUMNS, system.channel, system.room(),
            action_log_path=action_log_path,
        )
        # Pre-Stage-9 Campaign 4: a provider switch rebinds the held Control
        # Center's runtime in place; the held system follows it, so every later
        # request reads the provider that is actually live.
        system.runtime = system.centre.runtime

    if requires_confirmation:
        return (
            200,
            json.dumps({"requires_confirmation": False, "result": result}).encode("utf-8"),
            "application/json; charset=utf-8",
        )
    return 200, result.encode("utf-8"), "text/plain; charset=utf-8"


def deliver_condition_event(system: LiveSystem, event) -> bool:
    """GM-02: a condition that fired while the page is open is said into the
    room of the person it is for (``deliver_event`` in
    src/manager/proactive_conditions.py owns how), under this server's one
    lock. Final integrated review: *for* is whoever declared it - the owner's
    condition made true by a member's reading is still the owner's to hear and
    answer, and a member's task reports to the member."""
    from src.manager.proactive_conditions import deliver_event
    from src.services.authority.initiator import addressing

    runtime = system.centre.runtime
    with addressing(event.initiator, getattr(runtime, "authority", None)):
        return deliver_event(system.manager, system.room(), event,
                             ecosystem=getattr(runtime, "ecosystem", None), lock=system.lock)


def start_ecosystem_ticker(system: LiveSystem, *, interval: float = 15.0):
    """GM campaign: while this server runs, the ecosystem keeps its own time -
    due watches are sampled and every condition is checked every ``interval``
    seconds (``src/services/automation/tick.py``), and a condition that fires
    is delivered into the open conversation at once. Returns the ticker."""
    from src.services.automation.tick import BackgroundTicker

    ecosystem = getattr(system.centre.runtime, "ecosystem", None)
    if ecosystem is not None:
        ecosystem.engine.subscribe(lambda event: deliver_condition_event(system, event))
        # GM-10: what a device that streams input events means is said
        # through this server's one door, under its one lock.
        ecosystem.bind_provider("input_door", lambda words, event: _say_through_door(system, words))
    return BackgroundTicker(lambda: system.centre.runtime, interval=interval).start()


def _say_through_door(system: LiveSystem, words: str):
    """Words an input binding stands for, said in the room as if typed.

    Defined here, before ``main``, on purpose (audit D1, 2026-12-14): it used
    to sit below the ``if __name__ == "__main__"`` guard, so a server started
    as ``python scripts/serve_ui.py`` never reached its definition and the
    ``input_door`` binding above raised NameError on the first streamed event.
    """
    with system.lock:
        return exchange(system.channel, system.room(), words, action_log_path=DEFAULT_ACTION_LOG_PATH,
                        sessions=default_session_store())


class LiveServer(ThreadingHTTPServer):
    """A `ThreadingHTTPServer` carrying exactly one thing: the one system
    every request reads or acts on."""

    def __init__(self, address: tuple[str, int], system: LiveSystem,
                 handler: "type[BaseHTTPRequestHandler] | None" = None) -> None:
        super().__init__(address, handler or SnapshotHandler)
        self.system = system


# Audit D7: the sign-in page - a static file in ui/, like every other page.
LOGIN_PAGE = Path(__file__).resolve().parent.parent / "ui" / "login.html"

# Sent with every response: never framed by another site (clickjacking a
# "yes"), never content-sniffed, no referrer carried off this origin.
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "frame-ancestors 'none'"),
    ("Referrer-Policy", "same-origin"),
)


def guarded_handler(gate) -> "type[SnapshotHandler]":
    """The handler class for a server whose every request passes ``gate``
    (``src/services/access/door.py``, audit D7). A server built with the bare
    ``SnapshotHandler`` has no gate, and refuses every request."""
    return type("GuardedSnapshotHandler", (SnapshotHandler,), {"gate": gate})


# Every route this server takes a write on.
POST_ROUTES: "tuple[str, ...]" = (
    "/session",
    "/session/end",
    "/message",
    "/avatar",
    "/profile",
    "/environment",
    "/command",
    "/experience",
    "/workspace/enter",
    "/workspace/select",
    "/recording/started",
    "/recording/save",
    "/recording/cancel",
    "/recording/failed",
    "/recording/clear",
    "/upload",
    "/translate/text",
    "/translate/speech",
    "/speech",
    "/input",
)


def closed_to_members() -> "list[str]":
    """What this server does that only the owner may, by the gate's own rule
    (``member_may``) - told to a member's page as ``viewer.closed`` so it draws
    no control for any of it. The gate refuses them whatever a page draws."""
    closed = [path.lstrip("/") for path in POST_ROUTES
              if not path.startswith("/session") and not member_may("POST", path)]
    if not member_may("GET", "/surface/"):
        closed.append("surface")
    return sorted(closed)


def route_session_state(principal) -> tuple[int, bytes, str]:
    """`GET /session` - whether this request is signed in, and (for the
    owner's own page) the request token every write must carry. Readable only
    by this origin: no CORS header is ever sent, so another site cannot learn
    it."""
    if principal is None:
        body = {"authenticated": False}
    elif principal.kind == "owner" and principal.session is not None:
        body = {"authenticated": True, "as": "owner", "csrf": principal.session.csrf}
    elif principal.session is not None:
        # Phase 13: a person other than the owner, signed in with their own code.
        from src.services.authentication import assurance_for

        body = {"authenticated": True, "as": principal.kind, "person": principal.person,
                "role": principal.role, "assurance": assurance_for(principal.methods).label,
                "csrf": principal.session.csrf}
    else:
        body = {"authenticated": True, "as": principal.kind, "name": principal.name,
                "scopes": sorted(principal.scopes)}
    return 200, json.dumps(body).encode("utf-8"), "application/json; charset=utf-8"


class SnapshotHandler(BaseHTTPRequestHandler):
    server: LiveServer
    # Audit D7: the access gate every request passes before anything is read
    # or routed. None - a server built without one - refuses everything; an
    # ungated door is never the default.
    gate = None

    def _admit(self, method: str) -> bool:
        gate = type(self).gate
        if gate is None:
            self.close_connection = True
            self._respond(*_json_error(503, "this server was started without its access gate"))
            self._discard_unread_body()
            return False
        verdict = gate.check(method, self.path, self.headers)
        if verdict.allowed:
            self._principal = verdict.principal
            # Phase 13: everything this request reaches runs for its person,
            # under the authority that decides for them and with the methods
            # this request proved itself by - left again in finish(), however
            # the request ends. Entered afresh for every request, never carried
            # from an earlier one on the same connection.
            if self._principal is not None:
                earlier = getattr(self, "_acting_token", None)
                if earlier is not None:
                    self._acting_token = None
                    leave_acting(earlier)
                self._acting_token = enter_acting(self._principal.person, authority=gate.authority,
                                                  methods=self._principal.methods, via="served")
            return True
        self.close_connection = True
        if verdict.redirect:
            self._respond(verdict.status, b"", "text/plain; charset=utf-8", headers=(("Location", verdict.redirect),))
        else:
            self._respond(*_json_error(verdict.status, verdict.reason))
        self._discard_unread_body()
        return False

    def finish(self) -> None:
        token = getattr(self, "_acting_token", None)
        if token is not None:
            self._acting_token = None
            leave_acting(token)
        super().finish()

    def _discard_unread_body(self) -> None:
        """Drain a refused request's body before the connection closes.

        The gate decides before a byte of the body is read (Audit D7), and that
        stays true: what is drained here is discarded, never parsed, never kept.
        It has to be drained because a socket closed over unread input is reset
        rather than closed, and on Windows the reset can overtake the refusal
        already sent - the client then sees "connection aborted" instead of its
        401/403/415 (Phase 11 closure, ledger P11Y-08). Bounded in bytes and in
        time, so a client that declares a body it never sends, or a huge one,
        costs a few seconds at most; past the bound the connection closes as
        it always did."""
        try:
            remaining = min(int(self.headers.get("Content-Length") or 0), REFUSED_BODY_DRAIN_BYTES)
        except (TypeError, ValueError):
            return
        if remaining <= 0:
            return
        try:
            self.connection.settimeout(REFUSED_BODY_DRAIN_SECONDS)
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 64 * 1024))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            pass

    def do_GET(self) -> None:  # noqa: N802 - stdlib's naming, not ours to change
        if not self._admit("GET"):
            return
        path = self.path.split("?", 1)[0]
        if path == "/login":
            self._respond(200, LOGIN_PAGE.read_bytes(), "text/html; charset=utf-8")
            return
        if path == "/session":
            self._respond(*route_session_state(self._principal))
            return
        status, body, content_type = route(self.path, self.server.system)
        self._respond(status, body, content_type)

    def _sign_in_or_out(self, payload: object) -> None:
        gate = type(self).gate
        if self.path == "/session/end":
            gate.sign_out(self.headers)
            self._respond(200, json.dumps({"signed_in": False}).encode("utf-8"),
                          "application/json; charset=utf-8", headers=(("Set-Cookie", gate.clearing_cookie()),))
            return
        code = payload.get("code") if isinstance(payload, dict) else None
        verdict, session = gate.sign_in(code, str(self.client_address[0]))
        if session is None:
            self._respond(*_json_error(verdict.status, verdict.reason))
            return
        self._respond(200, json.dumps({"signed_in": True, "csrf": session.csrf}).encode("utf-8"),
                      "application/json; charset=utf-8", headers=(("Set-Cookie", gate.session_cookie(session)),))

    def do_POST(self) -> None:  # noqa: N802 - stdlib's naming, not ours to change
        if self.path not in POST_ROUTES:
            self._respond(404, b"not found", "text/plain; charset=utf-8")
            self._discard_unread_body()
            return
        # Audit D7: decided before a byte of the body is read.
        if not self._admit("POST"):
            return

        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_POST_BYTES:
            status, body, content_type = _json_error(413, "request body too large")
            self._respond(status, body, content_type)
            self._discard_unread_body()
            return
        raw = self.rfile.read(length) if length > 0 else b""
        try:
            payload = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            self._respond(
                400,
                json.dumps({"error": "malformed JSON"}).encode("utf-8"),
                "application/json; charset=utf-8",
            )
            return

        if self.path in ("/session", "/session/end"):
            self._sign_in_or_out(payload)
            return
        if self.path == "/message":
            text = payload.get("text") if isinstance(payload, dict) else None
            to = payload.get("to") if isinstance(payload, dict) else None
            voice_output = payload.get("voice_output") if isinstance(payload, dict) else None
            status, body, content_type = route_message(text, self.server.system, to=to, voice_output=voice_output)
        elif self.path == "/input":
            status, body, content_type = route_input(payload, self.server.system)
        elif self.path == "/speech":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            words = payload.get("text") if isinstance(payload, dict) else None
            status, body, content_type = route_speech(agent, words, self.server.system)
        elif self.path == "/avatar":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            avatar_id = payload.get("avatar_id") if isinstance(payload, dict) else None
            status, body, content_type = route_avatar(agent, avatar_id, self.server.system)
        elif self.path == "/environment":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            environment_id = payload.get("environment_id") if isinstance(payload, dict) else None
            status, body, content_type = route_environment(agent, environment_id, self.server.system)
        elif self.path == "/command":
            command = payload.get("command") if isinstance(payload, dict) else None
            confirm_token = payload.get("confirm_token") if isinstance(payload, dict) else None
            status, body, content_type = route_command(
                command, confirm_token, self.server.system, action_log_path=DEFAULT_ACTION_LOG_PATH
            )
        elif self.path == "/experience":
            record_id = payload.get("record_id") if isinstance(payload, dict) else None
            status, body, content_type = route_experience(record_id, self.server.system)
        elif self.path == "/workspace/select":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            workspace = payload.get("workspace") if isinstance(payload, dict) else None
            status, body, content_type = route_workspace_select(agent, workspace, self.server.system)
        elif self.path == "/workspace/enter":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            status, body, content_type = route_workspace_enter(agent, self.server.system)
        elif self.path == "/recording/started":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            purpose = payload.get("purpose") if isinstance(payload, dict) else None
            # T-REC-03: which real device the frontend actually opened -
            # "audio"/"screen"/"camera". Absent or unrecognised falls back
            # to "audio" honestly inside the route itself.
            kind = payload.get("kind") if isinstance(payload, dict) else None
            status, body, content_type = route_recording_started(agent, purpose, self.server.system, kind)
        elif self.path == "/recording/save":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            purpose = payload.get("purpose") if isinstance(payload, dict) else None
            # Still named "audio_base64" on the wire for every capture kind -
            # audio, screen and camera alike - the same base64 payload shape
            # regardless of which real device produced the bytes.
            audio_base64 = payload.get("audio_base64") if isinstance(payload, dict) else None
            mime_type = payload.get("mime_type") if isinstance(payload, dict) else None
            duration_seconds = payload.get("duration_seconds") if isinstance(payload, dict) else None
            kind = payload.get("kind") if isinstance(payload, dict) else None
            status, body, content_type = route_recording_save(
                agent, purpose, audio_base64, mime_type, duration_seconds, self.server.system, kind
            )
        elif self.path == "/recording/cancel":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            status, body, content_type = route_recording_cancel(agent, self.server.system)
        elif self.path == "/recording/failed":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            reason = payload.get("reason") if isinstance(payload, dict) else None
            status, body, content_type = route_recording_failed(agent, reason, self.server.system)
        elif self.path == "/recording/clear":
            agent = payload.get("agent") if isinstance(payload, dict) else None
            status, body, content_type = route_recording_clear(agent, self.server.system)
        elif self.path == "/translate/text":
            get = payload.get if isinstance(payload, dict) else (lambda _key: None)
            status, body, content_type = route_translate_text(
                get("text"), get("target"), get("source"), get("speak"), self.server.system,
            )
        elif self.path == "/translate/speech":
            get = payload.get if isinstance(payload, dict) else (lambda _key: None)
            status, body, content_type = route_translate_speech(
                get("audio_base64"), get("target"), get("pair"), get("speak"), self.server.system,
                outputs=get("outputs"),
            )
        elif self.path == "/upload":
            get = payload.get if isinstance(payload, dict) else (lambda _key: None)
            status, body, content_type = route_upload(
                get("agent"), get("filename"), get("mime_type"), get("data_base64"), get("source"),
                self.server.system,
            )
        else:
            agent = payload.get("agent") if isinstance(payload, dict) else None
            fields = payload.get("fields") if isinstance(payload, dict) else None
            status, body, content_type = route_profile(agent, fields, self.server.system)
        self._respond(status, body, content_type)

    def _respond(self, status: int, body: bytes, content_type: str, headers: "tuple[tuple[str, str], ...]" = ()) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (*SECURITY_HEADERS, *headers):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        pass  # the terminal already has enough; a hit counter is not this file's job


def host_names_for(host: str, port: int, tls_hosts: "tuple[str, ...]" = ()) -> "frozenset[str]":
    """Every Host header this server answers to (audit D7): loopback always,
    the bound address, any --tls-host, and - bound to every interface - the
    addresses this machine is reachable at on its own network. Any other name
    (a rebound DNS name pointing a hostile page at this port) is refused."""
    names = {"127.0.0.1", "localhost", "::1", host, *tls_hosts}
    if host in ("0.0.0.0", "::"):
        from scripts.dev_tls import detect_private_addresses

        names |= set(detect_private_addresses())
    return host_headers(names, port)


def build_door_gate(settings: Settings, *, host: str, port: int, https: bool = False,
                    tls_hosts: "tuple[str, ...]" = (), new_code: bool = False):
    """The access gate for this server, and the owner's access code when one
    was issued now (first start, or ``--new-access-code``) - else None. The
    code is shown once and kept only as a salted hash."""
    store = AccessStore(settings.access_path)
    # P11X-05: issuing the owner's code is an owner-state write, made by the
    # person starting the server.
    with owner_state_writes("operator"):
        code = store.issue_owner_code() if (new_code or not store.has_owner_code()) else None
    gate = DoorGate(store=store, allowed_hosts=host_names_for(host, port, tls_hosts), secure=https,
                    people=PeopleRegistry(settings.people_path, owner_profile_path=settings.profile_path),
                    authority=Authority.from_settings(settings))
    return gate, code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Serve the interface live.")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--https", action="store_true",
        help=(
            "wrap this same server in a private, locally-generated TLS "
            "certificate (see scripts/dev_tls.py) - never a public one - so "
            "another device on this machine's own private network can use "
            "microphone-dependent capabilities, which browsers otherwise "
            "refuse outside a secure context. Omit to keep serving plain "
            "HTTP, exactly as before."
        ),
    )
    parser.add_argument(
        "--tls-host", action="append", default=[], metavar="HOST",
        help=(
            "an extra hostname or IP to cover in the --https certificate, "
            "beyond what is auto-detected from this machine's own network "
            "right now (e.g. a router-assigned static IP or LAN DNS name). "
            "May be given more than once. Only meaningful with --https."
        ),
    )
    parser.add_argument(
        "--new-access-code", action="store_true",
        help=(
            "issue a new access code (shown once) and stop the old one working. "
            "Without it, a code is issued only the first time the server starts."
        ),
    )
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    configure_logging("WARNING")

    try:
        check_configuration(settings)
        system = build_live_system(settings)
    except (ConfigurationError, ProviderConfigurationError, TimezoneError) as exc:
        # Final comprehensive audit (2026-09-08): the identical guard
        # every other real entry point (main.py, control_center.py,
        # heartbeat.py) already runs before building anything - found
        # missing here, the one entry point that stays running longest.
        # A server that started anyway on an incoherent configuration
        # would keep answering requests from a system that should never
        # have been built.
        print(f"configuration error: {exc}")
        return 2

    gate, code = build_door_gate(settings, host=args.host, port=args.port, https=args.https,
                                 tls_hosts=tuple(args.tls_host), new_code=args.new_access_code)
    httpd = LiveServer((args.host, args.port), system, guarded_handler(gate))
    if args.port == 0:
        gate.allowed_hosts = host_names_for(args.host, httpd.server_address[1], tuple(args.tls_host))
    scheme = "http"
    if args.https:
        # Private device-access checkpoint (2026-09-09): a transport
        # decision made here, in main(), never inside LiveServer itself -
        # LiveServer still stores exactly the one `system` attribute the
        # architecture guard in tests/test_live_ui.py already requires.
        # Lazily imported so a plain-HTTP run (still the default) never
        # even attempts to import the optional 'cryptography' dependency
        # this needs.
        from scripts.dev_tls import (
            TLSUnavailable, build_ssl_context, describe_trust_steps, ensure_ca, ensure_certificate,
        )

        try:
            # A CA is ensured before any leaf, always (ensure_certificate
            # does this internally too) - fetched again here, separately,
            # purely to report it below; re-reading two small local files
            # is cheaper than widening ensure_certificate's own, otherwise
            # unchanged, single-value return contract.
            ca = ensure_ca()
            info = ensure_certificate(extra_hosts=tuple(args.tls_host))
            httpd.socket = build_ssl_context(info).wrap_socket(httpd.socket, server_side=True)
        except TLSUnavailable as exc:
            # The same honest-refusal shape as the configuration guard
            # above: no fallback to plain HTTP, which would silently
            # hand back a microphone-refusing origin while claiming
            # --https had been honoured.
            print(f"configuration error: {exc}")
            httpd.server_close()
            return 2
        scheme = "https"
        print(describe_trust_steps(ca, info))

    print(f"serving {scheme}://{args.host}:{httpd.server_address[1]}/  (Ctrl+C to stop)")
    if code:
        print(f"access code - shown once, enter it on the page to sign in: {code}")
    else:
        print("sign in with your access code (a new one: --new-access-code)")
    # GM campaign: watches, conditions and every other due step keep running
    # while the page is served, and fired conditions reach the conversation.
    ticker = start_ecosystem_ticker(system, interval=float(system.runtime.settings.ecosystem_tick_seconds))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ticker.stop()
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
