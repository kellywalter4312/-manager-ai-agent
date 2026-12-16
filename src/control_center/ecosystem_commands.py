"""The Control Center's management verbs for the ecosystem's general
mechanisms (GM campaign) - one module, dispatched from
``scripts/control_center.py``'s ``run_command`` like every other verb.

**A surface, not the mechanism.** Every verb here reads or writes through the
same stores and tools conversation uses (``runtime.ecosystem`` and the GM
tools); nothing about a watch, a condition or a group is decided here. Replace
this Control Center with another surface and every mechanism keeps working,
because none of them lives in this file.

**Writes are governed exactly like the rest of the Control Center.**
``classify_mechanism_write`` names every verb that changes declared state, so
``run_command`` gates it behind confirmation and records it in the durable
audit trail; ``mechanism_write_succeeded`` recognises each verb's own success
sentence, so the trail never records a refusal as a change (or the reverse).
"""

from __future__ import annotations

import json
import re
from typing import Any

from src.services.observations.store import parse_duration

MECHANISM_VERBS = ("observe", "observations", "conditions", "events", "tick", "listen", "sensitivity", "perceive",
                   "groups", "analyze", "views", "spatial", "capture", "projects", "deploy", "supervise", "anchors", "input",
                   # Audit D7: who may use the served page from a device.
                   "access",
                   # Phase 13: who this installation serves.
                   "people")

MECHANISM_HELP = """\
ECOSYSTEM MECHANISMS (GM campaign)
  ("confirmed" below: the served page asks before such a write runs; typing it
   at this terminal is itself the owner's confirmation. Every write is audited.)
  observe                  every watch: what is read, how often, last result
  observe <connection> <operation> [every <30s|5m|1h>] [as <entity>]
          [keep <path>,<path>] [with <param>=<value>,...]
          [frames perception] [listen <20s>]
                           watch a safe read (or listen to a stream) and keep
                           what it says as observations - confirmed, audited;
                           "frames perception" hands every picture it delivers
                           to the perception axis (what is in view, counted)
  observe remove|pause|resume <watch-id>
  observe sample [<watch-id>]
                           read every watch (or one) now
  observations             every observed entity, its attributes and counts
  observations <entity> [<attribute>] [last <30m|2h|7d>]
                           that entity's history - summary, or latest values
  conditions               every declared condition and whether it holds now
  conditions add <entity> <attribute> <test> [<threshold>] [over <10m> <mean|max|min|count|change|rate>]
                 [then <connection> <operation> [<param>=<value>,...]]
                           notify when it becomes true - or propose the action
                           and wait for approval (never taken alone)
                           tests: above below at_least at_most equals
                           not_equals changes rises_by falls_by stale
  conditions remove|pause|resume <condition-id>
  conditions check [<condition-id>]
                           evaluate now
  events                   what conditions have raised, newest last
  events approve <event-id>
                           run a proposed action on its connection - confirmed,
                           audited, never implicit
  events dismiss <event-id>
  tick                     run everything due now (watches, conditions, ...)
  perceive <artifact-id|path> [about <what>]
                           find, follow and count what is in a picture or
                           recording through the perception axis; what was
                           seen is kept as observations
  analyze                  every series technique available now (governed as
                           series_technique.<id> in ecosystem)
  analyze <technique> <entity>/<attribute> [with <entity>/<attribute>] [last <7d>]
                           what that technique finds in the history
  views                    every live view (dashboard) and where it is served
  views <id>               the view resolved now, as text
  views declare <id> <Title_words> <widget> ... [every=10] [shows=personal]
                           widgets: value:<entity>/<attr>
                                    series:<entity>/<attr>[@technique][~24h]
                                    group:<name> look:<watch-id> events
                                    reading:<connection>/<operation>
                           ("_" stands for a space) - confirmed, audited;
                           shown at live/<id> and as the workspace panel live:<id>
  views remove <id>
  groups                   every group: its members, across connections
  groups <name>            its members resolved, and their latest state
  groups add <name> <connection|entity|group>:<member>[,...]
  groups remove <name> [<member>,...]
                           declare, extend or shrink a group - confirmed, audited
  listen <connection> <operation> [for <30s>] [as <entity>]
                           listen to a stream the connection declares
                           (open+stream) within limits; each event is kept
                           as an observation the moment it arrives
  sensitivity              the owner's rules for personal information,
                           retention per level, and what a cloud model may
                           receive
  sensitivity word|source|kind <match> <personal|sensitive|restricted>
                           declare a rule (a word or phrase, a connection or
                           capture, a memory kind)
  sensitivity remove <match|rule-id>
  sensitivity retention <level> <days|off>
                           forget records and readings of that level after N days
  sensitivity cloud <ordinary|personal|sensitive|restricted>
                           the highest level a vendor's reasoning model may
                           receive (default personal) - local models are
                           trusted up to sensitive
  spatial                  calibrations and zones (GM-05)
  spatial calibrate <source> plane|scale|ground <x,y=X,Y;...> [geo <lat>,<lon>] [bearing <deg>]
                           fix where a source's positions are in metres (four
                           or more ground points for a camera's picture, two
                           for a top-down frame) - confirmed, audited
  spatial zone <name> image|ground|geo <x,y;x,y;x,y...> [of <source>]
                           declare a zone; what is inside it is counted as
                           positions arrive - confirmed, audited
  spatial remove zone|calibration <name>
  spatial where <entity>   its latest position in every frame it has
  spatial measure <entity> [last <1h>]
                           distance travelled, displacement and speeds
  spatial distance <a> <b> how far apart two positioned things are
  spatial inside <zone>    what is inside it now
  spatial reconstruct <artifact-id> depth|height|stereo [<right-id>] [fx=.. baseline=.. pitch=.. units=..]
                           a measured 3D model from a depth-bearing capture
  capture                  the owner's capture policy and what the pipeline
                           has understood (GM-12)
  capture consent <audio|screen|camera|device|all> <off|ask|automatic>
                           automatic: transcribed, kept, organised into
                           memory and summarised by day on its own
  capture pause <2h> | capture resume
  capture retention <kind> <days|off>
                           forget raw media after N days (its words stay)
  capture redact|unredact <word>
  capture process          run the pipeline now
  capture summaries | capture day [<YYYY-MM-DD>]
  projects                 every multi-file project (GM-07)
  projects <id|title>      its files, provenance and checks
  projects create <Title_words> from <folder | artifact-id,artifact-id,...>
                           many files as one versioned artifact - confirmed,
                           audited
  projects put <project> <path> from <file>
  projects import <project> <artifact-id> [as <path>]
  projects remove <project> <path> ...
  projects entry <project> <path>
  projects check <project> selector <css> [<at least>] | text <words> | no_errors
                           each change is a new version of the whole project
  projects run|test <project>
                           run it in the artifact runtime; test against its
                           own checks (never changes it)
  deploy                   destinations and recent deployments (GM-08)
  deploy destination add <name> folder <path> [url <https://...>]
  deploy destination add <name> connection <connection>/<operation> [url <https://...>]
  deploy destination remove <name>
  deploy plan <artifact-id> to <destination> [v<N>]
                           exactly what would be published (changes nothing)
  deploy <artifact-id> to <destination> [v<N>]
                           publish it, then read every file back to verify -
                           confirmed, audited
  deploy rollback <destination>
                           publish the exact version that was there before
  deploy history [<destination>]
  supervise                long-running device work being supervised (GM-11)
  supervise start <connection> <operation> [status <op>] [pause <op>] [resume <op>]
          [cancel <op>] [recover <op>] [every <30s>] [stall <10m>] [progress <path>]
          [with k=v,...] [as <title>]
                           start it on the device and follow its progress;
                           controls not named are found from the device's own
                           declarations - confirmed, audited
  supervise pause|resume|cancel|recover <task>
                           through the task's own declared operation -
                           confirmed, audited
  supervise check <task>   read its progress now
  supervise remove <task>  forget a finished task
  anchors                  anchors placed in space, and input bindings (GM-10)
  anchors add <name> ground|geo|image <x,y[,z]> [radius <r>] [of <source>] [for <entity>]
          [surface <kind|live:view>]
                           a place in space, optionally showing a surface -
                           read by devices at anchors.json - confirmed, audited
  anchors remove <name>
  input bind <modality> <name> [on <target>] say <words ...>
                           what a gesture, look or point stands for - said
                           through the conversation door - confirmed, audited
  input unbind <binding-id>
  input <modality> <name> [at <x,y>] [in <frame>] [on <target>] [from <device>]
                           handle one input event as a device's would be
  access                   the devices allowed to use the served page, and
                           what each may do (never a token)
  access device add <name> <scope>[,<scope>]
                           issue a device a bearer token (shown once) -
                           scopes: input (POST /input), anchors, views
                           - audited; confirmed at the served page
  access device revoke <name>
                           that device's token stops working at once
                           The owner's own access code is issued by the
                           server: python scripts/serve_ui.py --new-access-code
  people                   who this installation serves: its owner, and the
                           people added (never a code)
  people add <id> <Name>   add a person (a member) and issue their sign-in
                           code, shown once - confirmed, audited
  people code <id>         a new sign-in code; the old one stops working
  people revoke <id>       they can no longer sign in; their memories are kept
  people grant <id> <kind>:<name> [operations] [for <n> minutes|hours|days]
         [until <YYYY-MM-DD>] [with approval] [needs single|multi|phishing-resistant]
                           delegate one thing - an agent (agent:<name>), a
                           capability (capability:create_artifact), a tool, an
                           artifact (artifact:<id> read,write), an account
                           (account:mailbox read) or a connection
                           (connection:<name> <operation>) - confirmed, audited
  people grants [<id>]     what has been granted, and whether it still holds
  people ungrant <grant>   end a grant now (its record stays)
  people approvals         uses waiting for the owner's yes
  people approve <request> | people deny <request>
                           one use, within 15 minutes - never standing authority
  people auth              how people prove who they are: the methods built
                           here, those declared but not built, and recovery
  people ownership         every kind of resource and who owns it
  people resources [<id>]  what exists and whose - owner, kind, id, created,
                           versions, size, lifecycle - never its contents
                           (the owner's alone; a member may talk, and keeps
                           their own memories, profile and room)
"""


def classify_mechanism_write(parts: "list[str]") -> "tuple[bool, str]":
    """``(True, description)`` for a verb that changes declared ecosystem
    state; ``(False, "")`` for every read."""
    if not parts:
        return False, ""
    verb = parts[0].lower()
    sub = parts[1].lower() if len(parts) > 1 else ""
    if verb == "observe":
        if sub in ("", "sample"):
            return False, ""
        if sub in ("remove", "pause", "resume") and len(parts) >= 3:
            return True, f"{sub} the watch '{parts[2]}'"
        if len(parts) >= 3:
            return True, f"watch '{parts[2]}' on '{parts[1]}' and keep what it says as observations"
    if verb == "conditions":
        if sub == "add" and len(parts) >= 5:
            then = " and propose an action when it holds" if "then" in [p.lower() for p in parts] else ""
            return True, f"declare the condition '{' '.join(parts[2:5])}'{then}"
        if sub in ("remove", "pause", "resume") and len(parts) >= 3:
            return True, f"{sub} the condition '{parts[2]}'"
    if verb == "sensitivity" and sub:
        if sub in ("word", "source", "kind") and len(parts) >= 4:
            return True, f"treat {sub} '{' '.join(parts[2:-1])}' as {parts[-1]}"
        if sub == "remove" and len(parts) >= 3:
            return True, f"remove the sensitivity rule '{' '.join(parts[2:])}'"
        if sub == "retention" and len(parts) >= 4:
            return True, f"keep {parts[2]} information for {parts[3]} day(s)"
        if sub == "cloud" and len(parts) >= 3:
            return True, f"let a vendor's reasoning model receive information up to '{parts[2]}'"
    if verb == "views" and sub in ("declare", "remove") and len(parts) >= 3:
        return True, (f"declare the live view '{parts[2]}'" if sub == "declare" else f"remove the live view '{parts[2]}'")
    if verb == "perceive" and len(parts) >= 2:
        return True, f"look at '{parts[1]}' and keep what was seen (observations and a picture)"
    if verb == "anchors" and sub in ("add", "remove") and len(parts) >= 3:
        return True, f"{sub} the anchor '{parts[2]}'"
    if verb == "input" and sub in ("bind", "unbind") and len(parts) >= 3:
        return True, f"{sub} what an input stands for"
    if verb == "supervise" and sub == "start" and len(parts) >= 4:
        return True, f"start '{parts[3]}' on '{parts[2]}' and supervise it"
    if verb == "supervise" and sub in ("pause", "resume", "cancel", "recover", "remove") and len(parts) >= 3:
        return True, f"{sub} the supervised task '{' '.join(parts[2:])}'"
    if verb == "deploy" and sub == "destination" and len(parts) >= 4:
        return True, f"{parts[2].lower()} the deployment destination '{parts[3]}'"
    if verb == "deploy" and sub == "rollback" and len(parts) >= 3:
        return True, f"publish the earlier version back to '{' '.join(parts[2:])}'"
    if verb == "deploy" and len(parts) >= 4 and parts[2].lower() == "to":
        return True, f"publish artifact '{parts[1]}' to '{parts[3]}' (outside this system)"
    if verb == "projects" and sub in ("create", "put", "import", "remove", "entry", "check") and len(parts) >= 3:
        return True, (f"create the project '{parts[2]}'" if sub == "create"
                      else f"make a new version of project '{parts[2]}' ({sub})")
    if verb == "capture" and sub in ("consent", "pause", "resume", "retention", "redact", "unredact"):
        if sub == "consent" and len(parts) >= 4:
            return True, f"set {parts[2]} capture to '{parts[3]}'"
        if sub == "pause" and len(parts) >= 3:
            return True, f"pause all capture for {parts[2]}"
        if sub == "resume":
            return True, "resume capture"
        if sub == "retention" and len(parts) >= 4:
            return True, f"forget raw {parts[2]} media after {parts[3]} day(s)"
        if sub in ("redact", "unredact") and len(parts) >= 3:
            return True, f"{sub} '{' '.join(parts[2:])}' in everything the capture pipeline keeps"
    if verb == "spatial":
        if sub == "calibrate" and len(parts) >= 3:
            return True, f"calibrate where '{parts[2]}' positions are in real units"
        if sub == "zone" and len(parts) >= 3:
            return True, f"declare the zone '{parts[2]}'"
        if sub == "remove" and len(parts) >= 4:
            return True, f"remove the {parts[2]} '{' '.join(parts[3:])}'"
        if sub == "reconstruct" and len(parts) >= 3:
            return True, f"reconstruct artifact '{parts[2]}' into a new measured 3D model artifact"
    if verb == "groups" and sub in ("add", "remove") and len(parts) >= 3:
        if sub == "add":
            return True, f"add {' '.join(parts[3:]) or 'members'} to the group '{parts[2]}'"
        return True, (f"remove {' '.join(parts[3:])} from the group '{parts[2]}'" if len(parts) > 3
                      else f"remove the group '{parts[2]}'")
    if verb == "people" and sub in ("add", "code", "revoke") and len(parts) >= 3:
        if sub == "add":
            return True, f"add '{parts[2]}' as a person this installation serves, and issue their sign-in code"
        if sub == "code":
            return True, f"issue '{parts[2]}' a new sign-in code (the old one stops working)"
        return True, f"revoke '{parts[2]}' - they can no longer sign in; their memories are kept"
    if verb == "people" and sub == "grant" and len(parts) >= 4:
        return True, f"grant '{parts[2]}' {' '.join(parts[3:])}"
    if verb == "people" and sub in ("ungrant", "approve", "deny") and len(parts) >= 3:
        return True, {"ungrant": f"end the grant {parts[2]} now",
                      "approve": f"approve the request {parts[2]} for one use",
                      "deny": f"deny the request {parts[2]}"}[sub]
    if verb == "access" and sub == "device" and len(parts) >= 4 and parts[2].lower() in ("add", "revoke"):
        if parts[2].lower() == "add":
            scopes = parts[4] if len(parts) >= 5 else ""
            return True, f"issue the device '{parts[3]}' an access token for {scopes or 'no scope'}"
        return True, f"revoke the access token of the device '{parts[3]}'"
    if verb == "events" and sub in ("approve", "dismiss") and len(parts) >= 3:
        if sub == "approve":
            return True, f"run the action proposed by event '{parts[2]}' on its real connection"
        return True, f"dismiss event '{parts[2]}'"
    return False, ""


def mechanism_write_succeeded(verb: str, text: str) -> bool:
    text = text.strip()
    if verb == "observe":
        return text.startswith(("Watching:", "Removed the watch", "Paused the watch", "Resumed the watch"))
    if verb == "conditions":
        return text.startswith(("Condition set:", "Removed the condition", "Paused the condition", "Resumed the condition"))
    if verb == "events":
        return text.startswith(("Executed:", "Dismissed"))
    if verb == "sensitivity":
        return text.startswith(("Rule set:", "Removed the rule", "Retention set:", "Cloud allowance set:"))
    if verb == "groups":
        return text.startswith(("Group set:", "Removed the group", "Group updated:"))
    if verb == "perceive":
        return text.startswith("Seen:")
    if verb == "views":
        return text.startswith(("View set:", "Removed the view"))
    if verb == "projects":
        return text.startswith(("Project created:", "Project updated:"))
    if verb == "deploy":
        return text.startswith(("Destination set:", "Removed the destination", "Deployed:"))
    if verb == "anchors":
        return text.startswith(("Anchor set:", "Removed the anchor"))
    if verb == "input":
        return text.startswith(("Binding set:", "Removed the binding"))
    if verb == "access":
        return text.startswith(("Device token issued:", "Revoked the device"))
    if verb == "people":
        return text.startswith(("Person added:", "Sign-in code issued:", "Revoked the person", "Granted:",
                                "Grant ended:", "Approved:", "Denied:"))
    if verb == "supervise":
        return text.startswith(("Supervising:", "Task pause", "Task resume", "Task cancel", "Task recover",
                                "Removed the task"))
    if verb == "capture":
        return text.startswith(("Consent set:", "Capture paused", "Capture resumed", "Capture retention set:",
                                "Redaction set:"))
    if verb == "spatial":
        return text.startswith(("Calibration set:", "Zone set:", "Removed the zone", "Removed the calibration",
                                "Reconstructed:"))
    return False


def _observation_tool(runtime: Any, owner: str):
    from src.agents.tools.observation import ObservationTool

    return ObservationTool(runtime.ecosystem, runtime.connections, owner_agent=owner, max_sensitivity="restricted")


def _call(tool: Any, operation: str, content: "dict | None" = None) -> "tuple[dict | None, str]":
    try:
        return json.loads(tool.run(operation=operation, content=json.dumps(content or {}))), ""
    except Exception as exc:  # noqa: BLE001 - a management screen reports, never crashes
        return None, str(exc)


def run_mechanism_command(runtime: Any, verb: str, rest: str, *, owner: str = "operator") -> str:
    if getattr(runtime, "ecosystem", None) is None:
        return "the ecosystem stores are not part of this runtime"
    if verb == "observe":
        return _run_observe(runtime, rest, owner)
    if verb == "observations":
        return _run_observations(runtime, rest)
    if verb == "conditions":
        return _run_conditions(runtime, rest, owner)
    if verb == "events":
        return _run_events(runtime, rest, owner)
    if verb == "tick":
        from src.services.automation.tick import run_ecosystem_tick

        return run_ecosystem_tick(runtime.ecosystem, runtime.connections).describe()
    if verb == "listen":
        return _run_listen(runtime, rest, owner)
    if verb == "sensitivity":
        return _run_sensitivity(runtime, rest, owner)
    if verb == "perceive":
        return _run_perceive(runtime, rest, owner)
    if verb == "groups":
        return _run_groups(runtime, rest, owner)
    if verb == "analyze":
        return _run_analyze(runtime, rest, owner)
    if verb == "views":
        return _run_views(runtime, rest, owner)
    if verb == "spatial":
        return _run_spatial(runtime, rest, owner)
    if verb == "capture":
        return _run_capture(runtime, rest, owner)
    if verb == "projects":
        return _run_projects(runtime, rest, owner)
    if verb == "deploy":
        return _run_deploy(runtime, rest, owner)
    if verb == "supervise":
        return _run_supervise(runtime, rest, owner)
    if verb == "anchors":
        return _run_anchors(runtime, rest, owner)
    if verb == "input":
        return _run_input(runtime, rest, owner)
    if verb == "access":
        return _run_access(runtime, rest)
    if verb == "people":
        return _run_people(runtime, rest)
    return f"unknown ecosystem verb '{verb}'"


# -- Audit D7: device access to the served page ---------------------------------

def _run_access(runtime: Any, rest: str) -> str:
    from src.services.access.door import DEVICE_SCOPES, AccessError, AccessStore

    store = AccessStore(getattr(getattr(runtime, "settings", None), "access_path", "data/access/door.json"))
    words = rest.split()
    if not words:
        devices = store.devices()
        lines = ["ACCESS - the served page",
                 f"  owner access code: {'issued' if store.has_owner_code() else 'not issued yet (the server issues one when it starts)'}",
                 f"  device scopes: {', '.join(sorted(DEVICE_SCOPES))}"]
        active = [d for d in devices if not d.get("revoked_at")]
        lines.append("  devices:" if active else "  devices: none have a token")
        lines += [f"    {d['name']}: {', '.join(d['scopes'])} (issued {d['issued_at'][:19]})" for d in active]
        revoked = len(devices) - len(active)
        if revoked:
            lines.append(f"  ({revoked} revoked token(s) kept for the record)")
        return "\n".join(lines)
    if words[0].lower() == "device" and len(words) >= 3 and words[1].lower() == "add":
        scopes = words[3].split(",") if len(words) >= 4 else []
        try:
            token = store.issue_device(words[2], scopes)
        except AccessError as exc:
            return f"no token issued: {exc}"
        return (f"Device token issued: {words[2]} may use {', '.join(s.strip() for s in scopes)}.\n"
                f"  token (shown once - give it to the device as 'Authorization: Bearer <token>'): {token}")
    if words[0].lower() == "device" and len(words) >= 3 and words[1].lower() == "revoke":
        return (f"Revoked the device '{words[2]}' - its token no longer works." if store.revoke_device(words[2])
                else f"no device called '{words[2]}' has a working token")
    return "use: access | access device add <name> <scope>[,<scope>] | access device revoke <name>"


# -- Phase 13: the people this installation serves ------------------------------

def _run_people(runtime: Any, rest: str) -> str:
    """List, add, re-code and revoke people. The owner's alone: a request
    running for anyone else is refused here as well as at the served door."""
    from src.services.access.door import AccessStore
    from src.services.people import OWNER, PeopleRegistry, PersonError, is_owner_acting

    settings = getattr(runtime, "settings", None)
    registry = PeopleRegistry(getattr(settings, "people_path", "data/people/people.json"),
                              owner_profile_path=getattr(settings, "profile_path", "USER.md"))
    store = AccessStore(getattr(settings, "access_path", "data/access/door.json"))
    words = rest.split()
    if words and not is_owner_acting():
        return "only the installation's owner manages people"
    if not words:
        coded = store.people_with_codes()
        lines = ["PEOPLE - who this installation serves (never a code)"]
        for person in registry.all():
            if person.person_id == OWNER:
                code = "issued" if store.has_owner_code() else "not issued yet"
                lines.append(f"  owner: the installation's owner - profile {registry.profile_path(OWNER)}, "
                             f"sign-in code {code}")
                continue
            state = f"revoked {person.revoked_at[:19]}" if not person.active else (
                "sign-in code issued" if person.person_id in coded else "no sign-in code")
            lines.append(f"  {person.person_id}: {person.name} ({person.role}) - {state}")
        if len(lines) == 2:
            lines.append("  nobody else yet - add one with: people add <id> <Name>")
        return "\n".join(lines)
    action = words[0].lower()
    if action == "add" and len(words) >= 2:
        try:
            person = registry.add(words[1], " ".join(words[2:]) or words[1])
        except PersonError as exc:
            return f"nobody added: {exc}"
        code = store.issue_person_code(person.person_id)
        return (f"Person added: {person.name} ({person.person_id}), a {person.role}.\n"
                f"  sign-in code (shown once - they enter it on the served page): {code}\n"
                f"  their own profile, if they write one: {registry.profile_path(person.person_id)}")
    if action == "code" and len(words) >= 2:
        person = registry.active(words[1])
        if person is None or person.person_id == OWNER:
            return (f"no active person '{words[1]}' to issue a code to"
                    + (" - the owner's code is the served page's (serve_ui.py --new-access-code)"
                       if words[1] == OWNER else ""))
        code = store.issue_person_code(person.person_id)
        return (f"Sign-in code issued: {person.person_id}'s earlier code no longer works, and anywhere it was "
                "signed in is signed out.\n"
                f"  sign-in code (shown once): {code}")
    if action == "revoke" and len(words) >= 2:
        try:
            revoked = registry.revoke(words[1])
        except PersonError as exc:
            return f"nobody revoked: {exc}"
        store.revoke_person_code(words[1])
        return (f"Revoked the person '{words[1]}' - they can no longer sign in, and a session they have ends; "
                "their memories are kept." if revoked else f"no active person '{words[1]}' to revoke")
    if action in ("grant", "grants", "ungrant", "approvals", "approve", "deny"):
        return _run_grants(runtime, registry, action, words[1:])
    if action in ("auth", "authentication"):
        return _describe_authentication()
    if action == "ownership":
        return _describe_ownership()
    if action in ("resources", "inventory"):
        return _describe_resources(runtime, registry, words[1] if len(words) > 1 else "")
    return ("use: people | people add <id> <Name> | people code <id> | people revoke <id> | "
            "people grant <id> <kind>:<name> [operations] [for/until ...] [with approval] [needs ...] | "
            "people grants [<id>] | people ungrant <grant> | people approvals | people approve|deny <request> | "
            "people auth | people ownership")


def _grant_terms(terms: "list[str]"):
    """(operations, expires_at, requires_approval, min_assurance) from the words
    after a grant's scope - ValueError for anything it cannot read."""
    from datetime import datetime, time as _time, timedelta, timezone

    operations: "list[str]" = []
    expires = None
    approval = False
    assurance = "single"
    units = {"minute": 60, "minutes": 60, "hour": 3600, "hours": 3600, "day": 86400, "days": 86400}
    index = 0
    while index < len(terms):
        word = terms[index].lower()
        if word == "for" and index + 2 < len(terms) and terms[index + 2].lower() in units:
            expires = datetime.now(timezone.utc) + timedelta(seconds=int(terms[index + 1]) * units[terms[index + 2].lower()])
            index += 3
        elif word == "until" and index + 1 < len(terms):
            day = datetime.fromisoformat(terms[index + 1])
            if len(terms[index + 1]) <= 10:
                day = datetime.combine(day.date(), _time(23, 59, 59))
            expires = day if day.tzinfo else day.replace(tzinfo=timezone.utc)
            index += 2
        elif word == "with" and index + 1 < len(terms) and terms[index + 1].lower() == "approval":
            approval = True
            index += 2
        elif word == "needs" and index + 1 < len(terms):
            assurance = terms[index + 1]
            index += 2
        else:
            operations.extend(o for o in word.split(",") if o)
            index += 1
    return tuple(operations), expires, approval, assurance


def _run_grants(runtime: Any, registry: Any, action: str, args: "list[str]") -> str:
    """The owner delegating one thing at a time, ending it, and answering the
    approvals grants ask for (src/services/authority)."""
    from src.services.authority import ApprovalBook, GrantError, GrantStore, Scope
    from src.services.people import OWNER

    settings = getattr(runtime, "settings", None)
    grants = GrantStore(getattr(settings, "grants_path", "data/people/grants.json"))
    approvals = ApprovalBook(getattr(settings, "approvals_path", "data/people/approvals.json"))
    if action == "grants":
        rows = grants.for_person(args[0]) if args else grants.all()
        if not rows:
            return ("GRANTS - none" + (f" for {args[0]}" if args else
                    " yet - delegate one thing with: people grant <id> <kind>:<name> [operations]"))
        return "\n".join(["GRANTS - what the owner has delegated, and whether it still holds"]
                         + [f"  {grant.describe()}" for grant in rows])
    if action == "grant":
        if len(args) < 2:
            return "use: people grant <id> <kind>:<name> [operations] [for <n> days] [until <date>] [with approval] [needs multi]"
        person = registry.active(args[0])
        if person is None or person.person_id == OWNER:
            return f"nothing granted: no active person '{args[0]}' (the owner holds everything already)"
        try:
            scope = Scope.parse(args[1])
            refusal = _not_the_owners_to_grant(runtime, scope)
            if refusal:
                return f"nothing granted: {refusal}"
            operations, expires, approval, assurance = _grant_terms(args[2:])
            grant = grants.grant(person.person_id, scope, operations, expires_at=expires,
                                 requires_approval=approval, min_assurance=assurance)
        except (ValueError, GrantError) as exc:
            return f"nothing granted: {exc}"
        how = {
            "artifact": (" - your own artifacts only: a person's own are never covered by a grant"
                         if scope.name == "*" else ""),
            "connection": " - they ask for it in conversation; the connection checks this grant on every operation",
            "account": " - checked wherever the account is reached, whichever agent or capability reads it",
            "agent": " - they may talk with and hand work to this agent; what it does for them is checked as it runs",
        }.get(scope.kind, "")
        return f"Granted: {grant.describe()}{how}"
    if action == "ungrant":
        ended = grants.revoke(args[0]) if args else None
        return f"Grant ended: {ended.describe()}" if ended is not None else (
            f"no active grant '{args[0] if args else ''}' to end - see: people grants")
    if action == "approvals":
        waiting = approvals.pending()
        if not waiting:
            return "APPROVALS - nothing is waiting for you"
        return "\n".join(["APPROVALS - uses waiting for your yes (people approve <request> | people deny <request>)"]
                         + [f"  {request.describe()}" for request in waiting])
    decided = (approvals.approve if action == "approve" else approvals.deny)(args[0]) if args else None
    if decided is None:
        return f"no waiting request '{args[0] if args else ''}' - see: people approvals"
    if action == "approve":
        return f"Approved: {decided.describe()} - good for one use, within 15 minutes"
    return f"Denied: {decided.describe()}"


def _not_the_owners_to_grant(runtime: Any, scope: Any) -> str:
    """Why ``scope`` cannot be granted by the installation's owner, or '' -
    Phase 13 M2 review (R3): a grant delegates the owner's own resources; an
    artifact that is another person's own is theirs to share (Milestone 3),
    and an id that names no artifact is refused rather than kept for later."""
    from src.services.people import OWNER

    if scope.kind != "artifact" or scope.name == "*":
        return ""
    store = getattr(runtime, "artifacts", None)
    store = store.unscoped() if hasattr(store, "unscoped") else store
    artifact = store.get(scope.name) if store is not None else None
    if artifact is None:
        return f"there is no artifact '{scope.name}'"
    if (artifact.person or OWNER) != OWNER:
        return (f"artifact {scope.name} is {artifact.person}'s own - a person's own things are theirs to share "
                "(governed sharing is Milestone 3); a grant delegates only your own")
    return ""


def _describe_resources(runtime: Any, registry: Any, only: str) -> str:
    """The owner's governance view (Phase 13 M2 review, G1): what exists and
    whose, as metadata - never a title, a record or a byte of content."""
    from src.services.audit.action_log import ActionLogEntry, record_action, utc_now
    from src.services.authority.grants import GrantStore
    from src.services.authority.inventory import (
        ACTIVE, FUTURE_LIFECYCLE, artifact_entries, lifecycle_status, memory_counts, session_counts)
    from src.services.people import OWNER

    settings = getattr(runtime, "settings", None)
    entries = artifact_entries(getattr(runtime, "artifacts", None), registry)
    memories = memory_counts(getattr(settings, "memory_dir", None))
    sessions = session_counts(getattr(settings, "sessions_dir", None))
    grants = GrantStore(getattr(settings, "grants_path", "data/people/grants.json"))
    people = [p.person_id for p in registry.all()]
    for person in {e.owner for e in entries} | set(memories) | set(sessions):
        if person not in people:
            people.append(person)
    if only:
        people = [p for p in people if p == only]
        if not people:
            return f"no person '{only}' holds anything here"
    lines = ["RESOURCES - what exists and whose: metadata only, never contents",
             "  (a member's own things stay theirs; what becomes of them when someone leaves - "
             f"{', '.join(FUTURE_LIFECYCLE)} - is decided in Milestone 3; until then they are held)"]
    for person in people:
        mine = [e for e in entries if e.owner == person]
        size = sum(e.size_bytes or 0 for e in mine)
        held = sum(1 for g in grants.for_person(person) if g.active()) if person != OWNER else 0
        status = lifecycle_status(person, registry)
        lines.append(f"  {person} ({status}): {len(mine)} artifact(s), {size:,} bytes; "
                     f"{memories.get(person, 0)} memory record(s); {sessions.get(person, 0)} saved session(s)"
                     + (f"; {held} active grant(s)" if person != OWNER else ""))
        lines += [f"    {entry.describe()}" for entry in mine]
    try:
        record_action(ActionLogEntry(timestamp=utc_now().isoformat(), actor="owner",
                                     capability="governance.inventory", succeeded=True))
    except Exception:  # noqa: BLE001 - recording a look never stops it
        pass
    if all(e.status == ACTIVE for e in entries):
        lines.append("  nothing is held for a person who has left")
    return "\n".join(lines)


def _describe_authentication() -> str:
    from src.services.authentication import RECOVERY_TODAY, declared_methods

    built = [m for m in declared_methods() if m.implemented]
    declared = [m for m in declared_methods() if not m.implemented]
    lines = ["AUTHENTICATION - how a person proves who they are (recognising someone is never proof)",
             "  built here:"]
    lines += [f"    {m.describe()}" for m in built]
    lines.append("  declared, not built - extension points, never simulated:")
    lines += [f"    {m.describe()}" for m in declared]
    lines.append("  recovery today:")
    lines += [f"    - {line}" for line in RECOVERY_TODAY]
    return "\n".join(lines)


def _describe_ownership() -> str:
    from src.services.authority.ownership import RESOURCE_KINDS

    lines = ["OWNERSHIP - every kind of resource, who owns it, and how anyone else is granted it",
             "  (a record naming no person is the installation owner's; owning is not the same as being granted)"]
    lines += [f"  {kind.describe()}" for kind in RESOURCE_KINDS.values()]
    return "\n".join(lines)


# -- GM-06 ---------------------------------------------------------------------

def _widget_spec(token: str) -> dict:
    """``value:<entity>/<attr>``, ``series:<entity>/<attr>[@technique][~24h]``,
    ``group:<name>``, ``look:<watch-id>``, ``reading:<connection>/<operation>``,
    ``events`` - "_" in a name stands for a space."""
    kind, _sep, spec = token.partition(":")
    kind = kind.lower()
    spec = spec.replace("_", " ") if kind in ("value", "series", "group") else spec
    if kind == "events":
        return {"kind": "events", "limit": int(spec or 8)}
    if kind == "group":
        return {"kind": "group", "group": spec}
    if kind == "look":
        return {"kind": "look", "watch": spec}
    if kind == "reading":
        connection, _s, operation = spec.partition("/")
        return {"kind": "reading", "connection": connection, "operation": operation}
    if kind in ("value", "series"):
        window = None
        if "~" in spec:
            spec, _s, span = spec.partition("~")
            window = parse_duration(span)
        technique = ""
        if "@" in spec:
            spec, _s, technique = spec.partition("@")
        entity, _s, attribute = spec.rpartition("/")
        widget = {"kind": kind, "entity": entity.strip(), "attribute": attribute.strip().replace(" ", "_")}
        if technique:
            widget["technique"] = technique.strip().replace(" ", "_")
        if window is not None:
            widget["window_seconds"] = window.total_seconds()
        return widget
    raise ValueError(f"'{token}' is not a widget - use value:, series:, group:, look:, reading: or events")


def _run_views(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.live_view import LiveViewTool

    tool = LiveViewTool(runtime.ecosystem, runtime.connections, owner_agent=owner, max_sensitivity="restricted")
    args = rest.split()
    if not args:
        listed, error = _call(tool, "views")
        if listed is None:
            return f"FAILED: {error}"
        if not listed["views"]:
            return ("no live views are declared.\n"
                    "declare one with: views declare <id> <title_words> <widget> <widget> ...")
        return "LIVE VIEWS\n" + "\n".join(f"  {v['text']}  -> {v['path']}" for v in listed["views"])
    sub = args[0].lower()
    try:
        if sub == "declare" and len(args) >= 4:
            view_id, title = args[1], args[2].replace("_", " ")
            widgets = [_widget_spec(t) for t in args[3:] if not t.lower().startswith(("every=", "shows="))]
            options = dict(t.split("=", 1) for t in args[3:] if t.lower().startswith(("every=", "shows=")))
            content = {"view_id": view_id, "title": title, "widgets": widgets, "declared_by": owner}
            if "every" in options:
                content["refresh_seconds"] = int(options["every"].rstrip("s"))
            if "shows" in options:
                content["max_sensitivity"] = options["shows"]
            done, error = _call(tool, "declare", content)
            if done is None:
                return f"FAILED: {error}"
            return f"View set: {done['text']} -> {done['path']}"
        if sub == "remove" and len(args) >= 2:
            done, error = _call(tool, "remove", {"view": args[1]})
            if done is None:
                return f"FAILED: {error}"
            return f"Removed the view '{args[1]}'." if done.get("removed") else f"no view called '{args[1]}'"
    except ValueError as exc:
        return f"FAILED: {exc}"
    resolved, error = _call(tool, "resolve", {"view": " ".join(args)})
    if resolved is None:
        return f"FAILED: {error}"
    lines = [f"VIEW {resolved['title']} (resolved {resolved['resolved_at'][11:19]} UTC)"]
    for widget in resolved["widgets"]:
        if widget.get("state") != "ok":
            lines.append(f"  {widget['label']}: {widget.get('note') or widget.get('state')}")
        elif "value" in widget:
            lines.append(f"  {widget['label']}: {widget['value']} {widget.get('unit', '')}".rstrip())
        elif "points" in widget:
            lines.append(f"  {widget['label']}: last {widget['last']}, range {widget['min']}..{widget['max']} "
                         f"({widget['count']} readings){' - ' + widget['technique']['detail'] if widget.get('technique') else ''}")
        elif "members" in widget:
            lines.append(f"  {widget['label']}: {len(widget['members'])} member(s), "
                         + "; ".join(f"{k} mean {a['mean']}" for k, a in widget["aggregates"].items()))
        elif "events" in widget:
            lines.append(f"  {widget['label']}: {len(widget['events'])} recent")
        else:
            lines.append(f"  {widget['label']}: ok")
    return "\n".join(lines)


# -- GM-09 ---------------------------------------------------------------------

def _run_analyze(runtime: Any, rest: str, owner: str) -> str:
    tool = _observation_tool(runtime, owner)
    text = rest.strip()
    if not text:
        listed, error = _call(tool, "techniques")
        if listed is None:
            return f"FAILED: {error}"
        return "SERIES TECHNIQUES\n" + "\n".join(
            f"  {t['id']} ({t['purpose']}{', two series' if t['inputs'] == 2 else ''}): {t['label']} - "
            f"{', '.join(t['words'][:4])}" for t in listed["techniques"])
    window = None
    match = re.search(r"\s+last\s+(\S+)\s*$", text)
    if match:
        window = parse_duration(match.group(1))
        if window is None:
            return f"'{match.group(1)}' is not a duration - try 30m, 2h, 7d"
        text = text[: match.start()].strip()
    technique, _, targets = text.partition(" ")
    first, _, second = targets.partition(" with ")
    content: dict = {"technique": technique.lower()}
    for key_entity, key_attribute, part in (("entity", "attribute", first), ("with_entity", "with_attribute", second)):
        if not part.strip():
            continue
        entity, slash, attribute = part.strip().rpartition("/")
        if not slash or not entity or not attribute:
            return "name each series as <entity>/<attribute>, e.g. analyze peaks hive counter/visits last 1d"
        content[key_entity], content[key_attribute] = entity.strip(), attribute.strip()
    if window is not None:
        content["window_seconds"] = window.total_seconds()
    done, error = _call(tool, "analyze", content)
    if done is None:
        return f"FAILED: {error}"
    result = done["result"]
    lines = [f"{result['label']}: {result['detail']}"]
    lines += [f"  {f['at'][:19].replace('T', ' ')} {f['what']} {f['value']}" for f in result["findings"][:20]]
    return "\n".join(lines)


# -- GM-15 ---------------------------------------------------------------------

def _run_groups(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.groups import GroupTool

    tool = GroupTool(runtime.ecosystem, runtime.connections, owner_agent=owner, max_sensitivity="restricted")
    args = rest.split()
    if not args:
        listed, error = _call(tool, "groups")
        if listed is None:
            return f"FAILED: {error}"
        if not listed["groups"]:
            return "no groups are declared.\ndeclare one with: groups add <name> <member>[,<member>...]"
        lines = ["GROUPS"]
        for group in listed["groups"]:
            lines.append(f"  {group['text']}")
            if group.get("missing"):
                lines.append(f"      not found now: {', '.join(m['name'] for m in group['missing'])}")
            if group.get("problem"):
                lines.append(f"      problem: {group['problem']}")
        return "\n".join(lines)
    sub = args[0].lower()
    if sub == "add" and len(args) >= 3:
        members = []
        for raw in " ".join(args[2:]).split(","):
            kind, _, name = raw.strip().partition(":")
            if not name:
                kind, name = "", kind
            members.append({"kind": kind.strip().lower(), "name": name.strip()} if kind else name.strip())
        existed = runtime.ecosystem.groups.get(args[1]) is not None
        done, error = _call(tool, "add" if existed else "declare",
                            {"name": args[1], "members": [m for m in members if m], "declared_by": owner})
        if done is None:
            return f"FAILED: {error}"
        missing = done["group"].get("missing") or []
        note = f"\nnot found now (kept as declared): {', '.join(m['name'] for m in missing)}" if missing else ""
        return f"{'Group updated' if existed else 'Group set'}: {done['group']['text']}{note}"
    if sub == "remove" and len(args) >= 2:
        if len(args) == 2:
            done, error = _call(tool, "remove", {"name": args[1]})
            if done is None:
                return f"FAILED: {error}"
            return f"Removed the group '{args[1]}'." if done.get("removed") else f"no group called '{args[1]}'"
        names = [n.strip() for n in " ".join(args[2:]).split(",") if n.strip()]
        done, error = _call(tool, "remove_members", {"name": args[1], "names": names})
        if done is None or not done.get("group"):
            return f"FAILED: {error or 'no group called ' + repr(args[1])}"
        return f"Group updated: {done['group']['text']}"
    state, error = _call(tool, "state", {"name": " ".join(args)})
    if state is None:
        return f"FAILED: {error}"
    lines = [f"GROUP {state['group']['text']}"]
    for member in state["members"]:
        latest = ", ".join(f"{a} {r['value']}{(' ' + r['unit']) if r.get('unit') else ''}"
                           for a, r in member["latest"].items())
        lines.append(f"  {member['entity']}: {latest or 'nothing observed yet'}")
    for attribute, agg in state["aggregates"].items():
        lines.append(f"  across the group - {attribute}: mean {agg['mean']}, min {agg['min']} ({agg['lowest']}), "
                     f"max {agg['max']} ({agg['highest']})")
    return "\n".join(lines)


# -- GM-03 ---------------------------------------------------------------------

def _run_perceive(runtime: Any, rest: str, owner: str) -> str:
    text = rest.strip()
    about = ""
    match = re.search(r"\s+about\s+(.+)$", text)
    if match:
        about, text = match.group(1).strip(), text[: match.start()].strip()
    if not text:
        backend = getattr(runtime, "perception", None)
        name = getattr(backend, "name", "none")
        return (f"perception backend: {name} - {getattr(backend, 'describes', 'not configured')}\n"
                "usage: perceive <artifact-id|path> [about <what>]")
    if getattr(runtime, "perception", None) is None:
        return "FAILED: no perception backend is part of this runtime"
    from src.agents.tools.perception import PerceptionTool

    # The Control Center looks on the owner's behalf at what the Manager holds.
    tool = PerceptionTool(runtime.artifacts, runtime.perception, runtime.ecosystem, owner_agent=runtime.identity.name)
    target = {"artifact_id": text} if re.fullmatch(r"[0-9a-f]{8,}", text.lower()) else {"path": text}
    result, error = _call(tool, "analyze", {**target, "about": about})
    if result is None:
        return f"FAILED: {error}"
    picture = f"\npicture: artifact {result['picture_artifact_id']}" if result.get("picture_artifact_id") else ""
    return f"Seen: {result['text']}\nkept: {result['observations_recorded']} observation(s){picture}"


# -- GM-13 ---------------------------------------------------------------------

def _run_sensitivity(runtime: Any, rest: str, owner: str) -> str:
    policy = runtime.ecosystem.sensitivity
    args = rest.split()
    try:
        if not args:
            lines = ["SENSITIVITY"]
            rules = policy.rules()
            lines += [f"  {r.rule_id}: {r.describe()}" for r in rules] or ["  no rules - only what a person marks in the moment"]
            retention = policy.retention()
            lines.append("  retention: " + (", ".join(f"{k} {v} day(s)" for k, v in retention.items()) or "none (kept until forgotten)"))
            lines.append(f"  a cloud reasoning model may receive up to: {policy.cloud_ceiling()}")
            return "\n".join(lines)
        sub = args[0].lower()
        if sub in ("word", "source", "kind"):
            if len(args) < 3:
                return f"usage: sensitivity {sub} <match> <personal|sensitive|restricted>"
            rule = policy.declare(sub, " ".join(args[1:-1]), args[-1], declared_by=owner)
            return f"Rule set: {rule.rule_id} - {rule.describe()}."
        if sub == "remove" and len(args) >= 2:
            target = " ".join(args[1:])
            return f"Removed the rule '{target}'." if policy.remove(target) else f"no rule matches '{target}'"
        if sub == "retention" and len(args) >= 3:
            days = None if args[2].lower() in ("off", "none", "0") else int(args[2])
            policy.set_retention(args[1], days)
            return f"Retention set: {args[1]} " + (f"kept {days} day(s)." if days else "kept until forgotten.")
        if sub == "cloud" and len(args) >= 2:
            policy.set_cloud_ceiling(args[1])
            return f"Cloud allowance set: a vendor's reasoning model may receive up to {policy.cloud_ceiling()}."
    except (ValueError, TypeError) as exc:
        return f"FAILED: {exc}"
    return "usage: sensitivity | sensitivity word|source|kind <match> <level> | remove <match> | retention <level> <days|off> | cloud <level>"


# -- GM-04 ---------------------------------------------------------------------

def _run_listen(runtime: Any, rest: str, owner: str) -> str:
    args = rest.split()
    if len(args) < 2:
        return "usage: listen <connection> <operation> [for <30s>] [as <entity>]"
    content: dict = {"connection": args[0], "operation": args[1], "seconds": 10}
    words = args[2:]
    index = 0
    while index < len(words):
        word = words[index].lower()
        if word == "for" and index + 1 < len(words):
            duration = parse_duration(words[index + 1])
            if duration is None:
                return f"'{words[index + 1]}' is not a duration - try 10s, 1m"
            content["seconds"] = duration.total_seconds()
            index += 2
        elif word == "as" and index + 1 < len(words):
            content["entity"] = " ".join(words[index + 1:])
            break
        else:
            return f"'{words[index]}' is not understood here - use for or as"
    heard, error = _call(_observation_tool(runtime, owner), "listen", content)
    if heard is None:
        return f"FAILED: {error}"
    kinds = ", ".join(f"{count} {kind}" for kind, count in heard["content_types"].items()) or "nothing"
    return (f"Listened to {args[0]}/{args[1]}: {heard['items']} item(s) ({kinds}), "
            f"{heard['recorded']} observation(s) kept as '{heard['entity']}', {heard['frames']} frame(s); "
            f"ended: {heard['ended_because']}")


# -- GM-02 ---------------------------------------------------------------------

def _automation_tool(runtime: Any, owner: str):
    from src.agents.tools.automation import AutomationTool

    return AutomationTool(runtime.ecosystem, runtime.connections, owner_agent=owner)


def _run_conditions(runtime: Any, rest: str, owner: str) -> str:
    tool = _automation_tool(runtime, owner)
    args = rest.split()
    if not args:
        listed, error = _call(tool, "conditions")
        if listed is None:
            return f"FAILED: {error}"
        if not listed["conditions"]:
            return "no conditions are declared.\ndeclare one with: conditions add <entity> <attribute> <test> [<threshold>]"
        lines = ["CONDITIONS"]
        for condition in listed["conditions"]:
            state = condition.get("state") or {}
            holds = ("holds now" if state.get("truth") else "not met") if "truth" in state else "not yet checked"
            lines.append(f"  {condition['condition_id']}: {condition['text']}"
                         f" [{'paused' if not condition['enabled'] else holds}"
                         f"{', last value ' + str(state.get('value')) if 'value' in state else ''}]")
        return "\n".join(lines)
    sub = args[0].lower()
    if sub in ("remove", "pause", "resume"):
        if len(args) < 2:
            return f"usage: conditions {sub} <condition-id>"
        outcome, error = _call(tool, sub, {"condition_id": args[1]})
        if outcome is None:
            return f"FAILED: {error}"
        if sub == "remove":
            return f"Removed the condition '{args[1]}'." if outcome.get("removed") else f"no condition called '{args[1]}'"
        if not outcome.get("condition"):
            return f"no condition called '{args[1]}'"
        return f"{'Paused' if sub == 'pause' else 'Resumed'} the condition '{outcome['condition']['condition_id']}'."
    if sub == "check":
        outcome, error = _call(tool, "evaluate", {"condition_id": args[1]} if len(args) > 1 else {})
        if outcome is None:
            return f"FAILED: {error}"
        if not outcome["fired"]:
            return "checked - nothing newly true"
        return "\n".join(f"  fired: {e['label']} - {e['detail']}" for e in outcome["fired"])
    if sub != "add" or len(args) < 4:
        return ("usage: conditions add <entity> <attribute> <test> [<threshold>] [over <10m> <aggregate>] "
                "[then <connection> <operation> [k=v,...]]")
    entity, attribute, operator = args[1], args[2], args[3]
    words = args[4:]
    content: dict = {"entity": entity, "attribute": attribute, "operator": operator, "declared_by": owner}
    if words and words[0].lower() not in ("over", "then"):
        content["threshold"] = words.pop(0)
    while words:
        word = words.pop(0).lower()
        if word == "over" and len(words) >= 2:
            duration = parse_duration(words.pop(0))
            if duration is None:
                return "'over' needs a duration, e.g. over 10m mean"
            content["window_seconds"] = duration.total_seconds()
            content["aggregate"] = words.pop(0).lower()
        elif word == "then" and len(words) >= 2:
            action = {"connection": words.pop(0), "operation": words.pop(0), "params": {}}
            if words:
                for pair in words.pop(0).split(","):
                    key, _, value = pair.partition("=")
                    if key and value:
                        action["params"][key] = value
            content["action"] = action
        else:
            return f"'{word}' is not understood here - use over or then"
    if runtime.ecosystem.observations.resolve_entity(entity):
        content["entity"] = runtime.ecosystem.observations.resolve_entity(entity)
    declared, error = _call(tool, "declare", content)
    if declared is None:
        return f"FAILED: {error}"
    fired = f"\nalready true: {declared['fired']['detail']}" if declared.get("fired") else ""
    return f"Condition set: {declared['condition']['condition_id']}: {declared['text']}{fired}"


def _run_events(runtime: Any, rest: str, owner: str) -> str:
    tool = _automation_tool(runtime, owner)
    args = rest.split()
    if not args:
        listed, error = _call(tool, "events", {"limit": 30})
        if listed is None:
            return f"FAILED: {error}"
        if not listed["events"]:
            return "no events yet"
        return "EVENTS\n" + "\n".join(f"  {e['event_id']} {e['text']}" for e in listed["events"])
    sub = args[0].lower()
    if sub in ("approve", "dismiss") and len(args) >= 2:
        outcome, error = _call(tool, sub, {"event_id": args[1]})
        if outcome is None:
            return f"FAILED: {error}"
        if sub == "dismiss":
            return f"Dismissed event '{args[1]}'."
        if outcome.get("executed"):
            return f"Executed: {outcome.get('detail') or 'done'}"
        return f"FAILED: the action did not succeed - {outcome.get('detail')}"
    return "usage: events | events approve <event-id> | events dismiss <event-id>"


# -- GM-01 ---------------------------------------------------------------------

def _run_observe(runtime: Any, rest: str, owner: str) -> str:
    tool = _observation_tool(runtime, owner)
    args = rest.split()
    if not args:
        listed, error = _call(tool, "watches")
        if listed is None:
            return f"FAILED: {error}"
        if not listed["watches"]:
            return ("nothing is watched yet.\n"
                    "watch a safe read with: observe <connection> <operation> [every 5m] [as <entity>]")
        lines = ["WATCHES"]
        for watch in listed["watches"]:
            state = watch.get("state") or {}
            last = state.get("last_sampled_at", "never")[:19].replace("T", " ")
            result = "ok" if state.get("last_ok") else ("failed" if state else "not yet")
            lines.append(f"  {watch['text']}")
            lines.append(f"      last: {last} ({result}) - {state.get('recorded', 0)} observation(s) kept"
                         + (f" - {state.get('last_detail')}" if state and not state.get('last_ok') else ""))
        return "\n".join(lines)
    sub = args[0].lower()
    if sub in ("remove", "pause", "resume"):
        if len(args) < 2:
            return f"usage: observe {sub} <watch-id>"
        registry = runtime.ecosystem.watches
        if sub == "remove":
            return (f"Removed the watch '{args[1]}'. What it observed is kept."
                    if registry.remove(args[1]) else f"no watch called '{args[1]}'")
        updated = registry.set_enabled(args[1], sub == "resume")
        if updated is None:
            return f"no watch called '{args[1]}'"
        return f"{'Resumed' if sub == 'resume' else 'Paused'} the watch '{updated.watch_id}'."
    if sub == "sample":
        sampled, error = _call(tool, "sample", {"watch_id": args[1]} if len(args) > 1 else {})
        if sampled is None:
            return f"FAILED: {error}"
        if not sampled["outcomes"]:
            return "nothing to sample - no watch is active"
        return "\n".join(
            f"  {o['watch_id']}: {'ok' if o['ok'] else 'FAILED'} - {o['detail']}" for o in sampled["outcomes"]
        )
    if len(args) < 2:
        return "usage: observe <connection> <operation> [every <30s|5m|1h>] [as <entity>] [keep <path>,...] [with k=v,...]"
    connection, operation = args[0], args[1]
    content: dict = {"connection": connection, "operation": operation, "declared_by": owner}
    words = args[2:]
    index = 0
    while index < len(words):
        word = words[index].lower()
        value = words[index + 1] if index + 1 < len(words) else ""
        if word == "every" and value:
            duration = parse_duration(value)
            if duration is None:
                return f"'{value}' is not a duration - try 30s, 5m, 1h"
            content["interval_seconds"] = int(duration.total_seconds())
        elif word == "as" and value:
            entity_words = []
            index += 1
            while index < len(words) and words[index].lower() not in ("every", "keep", "with", "frames", "listen"):
                entity_words.append(words[index])
                index += 1
            content["entity"] = " ".join(entity_words)
            continue
        elif word == "keep" and value:
            content["keep"] = [p for p in value.split(",") if p]
        elif word == "with" and value:
            params = {}
            for pair in value.split(","):
                key, _, raw = pair.partition("=")
                if key and raw:
                    params[key] = raw
            content["params"] = params
        elif word == "frames" and value:
            content["frames_to"] = value.lower()
        elif word == "listen" and value:
            duration = parse_duration(value)
            if duration is None:
                return f"'{value}' is not a duration - try 10s, 1m"
            content["listen_seconds"] = int(duration.total_seconds())
        else:
            return f"'{words[index]}' is not understood here - use every, as, keep, with, frames or listen"
        index += 2
    declared, error = _call(tool, "watch", content)
    if declared is None:
        return f"FAILED: {error}"
    sampled, _ = _call(tool, "sample", {"watch_id": declared["watch"]["watch_id"]})
    first = ""
    if sampled and sampled.get("outcomes"):
        outcome = sampled["outcomes"][0]
        first = f"\nfirst read: {'ok' if outcome['ok'] else 'FAILED'} - {outcome['detail']}"
    return f"Watching: {declared['text']}{' (replaced the previous declaration)' if declared.get('replaced') else ''}.{first}"


def _run_observations(runtime: Any, rest: str) -> str:
    tool = _observation_tool(runtime, "operator")
    args = rest.split()
    if not args:
        entities, error = _call(tool, "entities")
        if entities is None:
            return f"FAILED: {error}"
        if not entities["entities"]:
            return "nothing has been observed yet"
        lines = ["OBSERVED ENTITIES"]
        for entity in entities["entities"]:
            flag = f" [{entity['sensitivity']}]" if entity.get("sensitivity") else ""
            lines.append(f"  {entity['name']}{flag} - last {str(entity.get('last') or '?')[:19].replace('T', ' ')} UTC")
            for attribute in entity["attributes"]:
                lines.append(f"      {attribute} ({entity['counts'].get(attribute, 0)})")
        return "\n".join(lines)
    text = " ".join(args)
    window = None
    match = re.search(r"\blast\s+(\S+)\s*$", text)
    if match:
        window = parse_duration(match.group(1))
        if window is None:
            return f"'{match.group(1)}' is not a duration - try 30m, 2h, 7d"
        text = text[: match.start()].strip()
    entities, error = _call(tool, "entities")
    if entities is None:
        return f"FAILED: {error}"
    names = sorted((e["name"] for e in entities["entities"]), key=len, reverse=True)
    entity = next((n for n in names if text.lower().startswith(n.lower())), None)
    if entity is None:
        return f"'{text}' has not been observed. Observed: {', '.join(sorted(names)) or 'nothing yet'}"
    attribute = text[len(entity):].strip()
    if not attribute:
        latest, error = _call(tool, "latest", {"entity": entity})
        if latest is None:
            return f"FAILED: {error}"
        lines = [f"{entity} - latest"]
        for name, row in latest["latest"].items():
            lines.append(f"  {name}: {row['value']}{(' ' + row['unit']) if row.get('unit') else ''} at {row['at'][:19].replace('T', ' ')}")
        return "\n".join(lines)
    content = {"entity": entity, "attribute": attribute}
    if window is not None:
        content["window_seconds"] = window.total_seconds()
    summary, error = _call(tool, "summary", content)
    return summary["text"] if summary is not None else f"FAILED: {error}"


# -- GM-05 ---------------------------------------------------------------------

def _pairs(text: str) -> "list[list[float]]":
    """``x,y;x,y;...`` -> [[x, y], ...]."""
    found = []
    for chunk in text.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        x, _sep, y = chunk.partition(",")
        found.append([float(x), float(y)])
    return found


def _run_spatial(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.spatial import SpatialTool

    # The Control Center acts on the owner's behalf with what the Manager holds.
    manager = runtime.identity.name
    tool = SpatialTool(runtime.ecosystem, runtime.artifacts, owner_agent=manager, max_sensitivity="restricted")
    args = rest.split()
    if not args:
        zones, error = _call(tool, "zones")
        calibrations, error2 = _call(tool, "calibrations")
        if zones is None or calibrations is None:
            return f"FAILED: {error or error2}"
        lines = ["SPATIAL MODEL", "  calibrations:"]
        lines += [f"    {c['text']}" for c in calibrations["calibrations"]] or ["    none - positions stay in their own frame"]
        lines.append("  zones:")
        lines += [f"    {z['text']}" for z in zones["zones"]] or ["    none declared"]
        return "\n".join(lines)
    sub = args[0].lower()
    try:
        if sub == "calibrate" and len(args) >= 3:
            source, kind = args[1].replace("_", " "), args[2].lower()
            words = args[3:]
            image, world, geo, bearing = [], [], None, 0.0
            index = 0
            while index < len(words):
                word = words[index].lower()
                if word == "geo" and index + 1 < len(words):
                    lat, _sep, lon = words[index + 1].partition(",")
                    geo = [float(lat), float(lon)]
                    index += 2
                elif word == "bearing" and index + 1 < len(words):
                    bearing = float(words[index + 1])
                    index += 2
                else:
                    for pair in words[index].split(";"):
                        if not pair.strip():
                            continue
                        left, _eq, right = pair.partition("=")
                        if not right:
                            return f"'{pair}' is not <x>,<y>=<X>,<Y> (a point in the source, then its real place)"
                        image += _pairs(left)
                        world += _pairs(right)
                    index += 1
            done, error = _call(tool, "calibrate", {"source": source, "kind": kind, "image_points": image,
                                                    "world_points": world, "geo_origin": geo,
                                                    "bearing_degrees": bearing, "declared_by": owner})
            return f"Calibration set: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "zone" and len(args) >= 4:
            name, frame = args[1].replace("_", " "), args[2].lower()
            source = ""
            corners = " ".join(args[3:])
            match = re.search(r"\s+of\s+(.+)$", corners)
            if match:
                source, corners = match.group(1).replace("_", " ").strip(), corners[: match.start()]
            done, error = _call(tool, "zone", {"name": name, "frame": frame, "polygon": _pairs(corners.replace(" ", "")),
                                               "source": source, "declared_by": owner})
            return f"Zone set: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "remove" and len(args) >= 3 and args[1].lower() in ("zone", "calibration"):
            target = " ".join(args[2:]).replace("_", " ")
            if args[1].lower() == "zone":
                done, error = _call(tool, "remove_zone", {"name": target})
            else:
                done, error = _call(tool, "remove_calibration", {"source": target})
            if done is None:
                return f"FAILED: {error}"
            return (f"Removed the {args[1].lower()} '{target}'." if done.get("removed")
                    else f"no {args[1].lower()} called '{target}'")
        if sub == "where" and len(args) >= 2:
            where, error = _call(tool, "where", {"entity": " ".join(args[1:]).replace("_", " ")})
            if where is None:
                return f"FAILED: {error}"
            lines = [f"WHERE {where['entity']} ({'calibrated' if where['calibrated'] else 'uncalibrated'})"]
            lines += [f"  {n}: {r['value']} at {r['at'][:19].replace('T', ' ')}" for n, r in where["positions"].items()]
            return "\n".join(lines) if where["positions"] else f"no position observed for '{where['entity']}'"
        if sub == "measure" and len(args) >= 2:
            words = args[1:]
            content: dict = {}
            if len(words) >= 3 and words[-2].lower() == "last":
                window = parse_duration(words[-1])
                if window is None:
                    return f"'{words[-1]}' is not a duration"
                content["window_seconds"] = window.total_seconds()
                words = words[:-2]
            content["entity"] = " ".join(words).replace("_", " ")
            result, error = _call(tool, "measure", content)
            if result is None:
                return f"FAILED: {error}"
            if "travelled_m" not in result:
                return f"{content['entity']}: {result.get('points', 0)} position(s) - at least two are needed"
            units = "m" if not result.get("uncalibrated") else f"({result['frame']} units, uncalibrated)"
            return (f"{content['entity']}: travelled {result['travelled_m']:.4g} {units}, displacement "
                    f"{result['displacement_m']:.4g}, over {result['duration_s']:.0f}s, {result['points']} positions"
                    + (f", mean {result['mean_speed_mps']:.3g} m/s, top {result['top_speed_mps']:.3g} m/s"
                       if result.get("mean_speed_mps") is not None and not result.get("uncalibrated") else ""))
        if sub == "distance" and len(args) >= 3:
            a, b = args[1].replace("_", " "), args[2].replace("_", " ")
            result, error = _call(tool, "distance", {"a": a, "b": b})
            if result is None:
                return f"FAILED: {error}"
            if result.get("distance_m") is None:
                return f"{a} - {b}: {result['why']}"
            return f"{a} - {b}: {result['distance_m']:.4g} m ({result['frame']})"
        if sub == "inside" and len(args) >= 2:
            state, error = _call(tool, "zone_state", {"zone": " ".join(args[1:]).replace("_", " ")})
            if state is None:
                return f"FAILED: {error}"
            return f"{state['text']}\n  inside now: {len(state['members'])} - {', '.join(state['members']) or 'nothing'}"
        if sub == "reconstruct" and len(args) >= 3:
            artifact_id, kind = args[1], args[2].lower()
            content = {"artifact_id": artifact_id, "kind": kind, "params": {}}
            for token in args[3:]:
                key, _eq, value = token.partition("=")
                if not value:
                    content["other_artifact_id"] = key
                    continue
                content["params"][key] = value if key == "units" else float(value)
            result, error = _call(tool, "reconstruct", content)
            if result is None:
                return f"FAILED: {error}"
            return f"Reconstructed: {result['text']}\nmodel: artifact {result['model_artifact_id']}"
    except ValueError as exc:
        return f"FAILED: {exc}"
    return ("usage: spatial | spatial calibrate <source> plane|scale|ground <x,y=X,Y;...> [geo <lat>,<lon>] [bearing <deg>]"
            " | spatial zone <name> image|ground|geo <x,y;x,y;x,y...> [of <source>] | spatial remove zone|calibration <name>"
            " | spatial where <entity> | spatial measure <entity> [last <1h>] | spatial distance <a> <b>"
            " | spatial inside <zone> | spatial reconstruct <artifact-id> depth|height|stereo [<right-id>] [k=v ...]")


# -- GM-12 ---------------------------------------------------------------------

def _run_capture(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.capture import CaptureTool

    tool = CaptureTool(runtime.ecosystem, owner_agent=runtime.identity.name)
    args = rest.split()
    if not args:
        policy, error = _call(tool, "policy")
        status, error2 = _call(tool, "status", {"limit": 12})
        if policy is None or status is None:
            return f"FAILED: {error or error2}"
        lines = ["CAPTURE", f"  {policy['text']}"]
        if status["captures"]:
            lines.append("  what the pipeline has done:")
            for entry in status["captures"]:
                lines.append(f"    {entry.get('artifact_id')} {entry.get('kind')} {entry.get('status')}: {entry.get('title')}"
                             + (f" - {entry.get('detail')}" if entry.get("detail") else "")
                             + (f" (memory {entry.get('memory')})" if entry.get("memory") else ""))
        else:
            lines.append("  nothing has been through the pipeline yet")
        return "\n".join(lines)
    sub = args[0].lower()
    try:
        if sub == "consent" and len(args) >= 3:
            done, error = _call(tool, "consent", {"kind": args[1], "state": args[2]})
            return f"Consent set: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "pause" and len(args) >= 2:
            duration = parse_duration(args[1])
            if duration is None:
                return f"'{args[1]}' is not a duration - try 30m, 2h, 1d"
            done, error = _call(tool, "pause", {"minutes": duration.total_seconds() / 60})
            return f"Capture paused until {done['until'][:16].replace('T', ' ')} UTC." if done is not None else f"FAILED: {error}"
        if sub == "resume":
            done, error = _call(tool, "resume")
            return f"Capture resumed: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "retention" and len(args) >= 3:
            days = None if args[2].lower() in ("off", "none", "0") else int(args[2])
            done, error = _call(tool, "retention", {"kind": args[1], "days": days})
            return f"Capture retention set: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub in ("redact", "unredact") and len(args) >= 2:
            done, error = _call(tool, "redact", {"word": " ".join(args[1:]), "remove": sub == "unredact"})
            return f"Redaction set: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "process":
            done, error = _call(tool, "process")
            return f"Processed: {done['report']}" if done is not None else f"FAILED: {error}"
        if sub == "summaries":
            done, error = _call(tool, "summaries")
            if done is None:
                return f"FAILED: {error}"
            return "\n".join(f"{d['day']}:\n  " + d["text"].replace("\n", "\n  ") for d in done["days"]) or "no day summarised yet"
        if sub == "day":
            done, error = _call(tool, "day", {"day": args[1]} if len(args) > 1 else {})
            if done is None:
                return f"FAILED: {error}"
            return done["text"] or f"nothing understood on {done['day']}"
    except ValueError as exc:
        return f"FAILED: {exc}"
    return ("usage: capture | capture consent <audio|screen|camera|device|all> <off|ask|automatic> | capture pause <2h> "
            "| capture resume | capture retention <kind> <days|off> | capture redact|unredact <word> | capture process "
            "| capture summaries | capture day [<YYYY-MM-DD>]")


# -- GM-07 ---------------------------------------------------------------------

def _folder_files(folder: str) -> "dict[str, dict]":
    """Every file under a folder on this machine, by its path inside it -
    read only, never following a link out of the folder."""
    import base64
    from pathlib import Path

    root = Path(folder).expanduser()
    if not root.is_dir():
        raise ValueError(f"'{folder}' is not a folder on this machine")
    resolved = root.resolve()
    files: dict = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.is_symlink() or resolved not in path.resolve().parents:
            continue
        relative = path.relative_to(root).as_posix()
        if any(part.startswith(".") for part in relative.split("/")):
            continue
        files[relative] = {"base64": base64.b64encode(path.read_bytes()).decode()}
    if not files:
        raise ValueError(f"'{folder}' holds no files")
    return files


def _project_lines(result: dict) -> str:
    lines = [f"{result['title']} v{result['version']} ({result['engine']}): {result['summary']}"]
    for verdict in result.get("checks", ()):
        lines.append(f"  {'PASS' if verdict['passed'] else 'FAIL'} {verdict['check']} - observed {verdict['observed']}")
    return "\n".join(lines)


def _run_projects(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.project import ProjectTool

    tool = ProjectTool(runtime.artifacts, runtime.artifact_runtime, owner_agent=runtime.identity.name)
    args = rest.split()
    if not args:
        listed, error = _call(tool, "projects")
        if listed is None:
            return f"FAILED: {error}"
        if not listed["projects"]:
            return "no projects yet.\ncreate one with: projects create <Title_words> from <folder>"
        return "PROJECTS\n" + "\n".join(f"  {p['project_id']} v{p['version']}: {p['text']}" for p in listed["projects"])
    sub = args[0].lower()
    try:
        if sub == "create" and len(args) >= 4 and args[2].lower() == "from":
            title = args[1].replace("_", " ")
            source = " ".join(args[3:])
            content: dict = {"title": title, "checks": [{"no_errors": True}]}
            if re.fullmatch(r"[0-9a-f]{12}(?:,[0-9a-f]{12})*", source):
                content["imports"] = source.split(",")
            else:
                content["files"] = _folder_files(source)
            done, error = _call(tool, "create", content)
            return f"Project created: {done['project_id']} - {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "import" and len(args) >= 3:
            item = {"artifact_id": args[2]}
            if len(args) >= 5 and args[3].lower() == "as":
                item["path"] = args[4]
            done, error = _call(tool, "import", {"project": args[1], "imports": [item]})
            return f"Project updated: v{done['version']} - {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "put" and len(args) >= 4 and args[3].lower() == "from":
            from pathlib import Path

            path = Path(" ".join(args[4:])).expanduser()
            if not path.is_file():
                return f"FAILED: '{path}' is not a file on this machine"
            import base64

            done, error = _call(tool, "put", {"project": args[1], "files": {args[2]: {"base64": base64.b64encode(path.read_bytes()).decode()}}})
            return f"Project updated: v{done['version']} - {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "remove" and len(args) >= 3:
            done, error = _call(tool, "remove", {"project": args[1], "paths": args[2:]})
            return f"Project updated: v{done['version']} - {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "entry" and len(args) >= 3:
            done, error = _call(tool, "entry", {"project": args[1], "entry": args[2]})
            return f"Project updated: v{done['version']} - {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "check" and len(args) >= 4:
            current, error = _call(tool, "files", {"project": args[1]})
            if current is None:
                return f"FAILED: {error}"
            kind = args[2].lower()
            if kind == "selector":
                count = int(args[-1]) if len(args) >= 5 and args[-1].isdigit() else 1
                selector = " ".join(args[3:-1] if len(args) >= 5 and args[-1].isdigit() else args[3:])
                new = {"selector": selector, "at_least": count}
            elif kind == "text":
                new = {"text": " ".join(args[3:])}
            elif kind == "no_errors":
                new = {"no_errors": True}
            else:
                return "a check is: selector <css> [<at least>] | text <words> | no_errors"
            done, error = _call(tool, "checks", {"project": args[1], "checks": [*current["checks"], new]})
            return f"Project updated: v{done['version']} - {done['text']}" if done is not None else f"FAILED: {error}"
        if sub in ("run", "test") and len(args) >= 2:
            done, error = _call(tool, sub, {"project": " ".join(args[1:]).replace("_", " ")})
            return _project_lines(done) if done is not None else f"FAILED: {error}"
        done, error = _call(tool, "files", {"project": " ".join(args).replace("_", " ")})
        if done is None:
            return f"FAILED: {error}"
        lines = [f"PROJECT {done['project_id']} v{done['version']}: {done['text']}"]
        lines += [f"  {f['path']}  {f['size']:,} bytes  {f['source']}" for f in done["files"]]
        lines += [f"  check: {json.dumps(c)}" for c in done["checks"]]
        lines.append(f"  open: project/{done['project_id']}/")
        return "\n".join(lines)
    except ValueError as exc:
        return f"FAILED: {exc}"


# -- GM-08 ---------------------------------------------------------------------

def _run_deploy(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.deployment import DeploymentTool

    tool = DeploymentTool(runtime.ecosystem.root, runtime.artifacts, runtime.connections,
                          owner_agent=runtime.identity.name)
    args = rest.split()
    if not args:
        listed, error = _call(tool, "destinations")
        history, error2 = _call(tool, "history", {"limit": 10})
        if listed is None or history is None:
            return f"FAILED: {error or error2}"
        lines = ["DEPLOYMENT", "  destinations:"]
        lines += [f"    {d['text']}" for d in listed["destinations"]] or ["    none declared"]
        lines.append(f"  publisher kinds: {', '.join(listed['kinds'])}")
        lines.append("  recent:")
        lines += [f"    {d['deployment_id']} {d['at'][:16].replace('T', ' ')} '{d['title']}' v{d['version']} -> "
                  f"{d['destination']}: {d['status']}" for d in history["deployments"]] or ["    nothing published yet"]
        return "\n".join(lines)
    sub = args[0].lower()
    try:
        if sub == "destination" and len(args) >= 5 and args[1].lower() == "add":
            name, kind = args[2].replace("_", " "), args[3].lower()
            words = args[4:]
            url = ""
            if len(words) >= 2 and words[-2].lower() == "url":
                url, words = words[-1], words[:-2]
            done, error = _call(tool, "declare", {"name": name, "kind": kind, "target": " ".join(words), "url": url,
                                                  "declared_by": owner})
            return f"Destination set: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "destination" and len(args) >= 3 and args[1].lower() == "remove":
            done, error = _call(tool, "remove", {"name": " ".join(args[2:]).replace("_", " ")})
            if done is None:
                return f"FAILED: {error}"
            return "Removed the destination." if done["removed"] else "no destination by that name"
        if sub == "history":
            done, error = _call(tool, "history", {"destination": " ".join(args[1:]).replace("_", " "), "limit": 50})
            if done is None:
                return f"FAILED: {error}"
            return "\n".join(f"{d['deployment_id']} {d['at'][:19].replace('T', ' ')} '{d['title']}' v{d['version']} -> "
                             f"{d['destination']}: {d['status']} ({d['verified_files']}/{len(d['files'])} verified)"
                             + (f" problems: {d['problems']}" if d.get("problems") else "")
                             for d in done["deployments"]) or "nothing published yet"
        if sub == "plan" and len(args) >= 4 and args[2].lower() == "to":
            version = int(args[4][1:]) if len(args) >= 5 and args[4].lower().startswith("v") else None
            plan, error = _call(tool, "plan", {"artifact_id": args[1], "destination": args[3].replace("_", " "),
                                               **({"version": version} if version else {})})
            return f"PLAN {plan['text']}" if plan is not None else f"FAILED: {error}"
        if sub == "rollback" and len(args) >= 2:
            plan, error = _call(tool, "rollback_plan", {"destination": " ".join(args[1:]).replace("_", " ")})
            if plan is None:
                return f"FAILED: {error}"
            return _deploy_plan(tool, plan, owner)
        if len(args) >= 3 and args[1].lower() == "to":
            version = int(args[3][1:]) if len(args) >= 4 and args[3].lower().startswith("v") else None
            plan, error = _call(tool, "plan", {"artifact_id": args[0], "destination": args[2].replace("_", " "),
                                               **({"version": version} if version else {})})
            if plan is None:
                return f"FAILED: {error}"
            return _deploy_plan(tool, plan, owner)
    except (ValueError, IndexError) as exc:
        return f"FAILED: {exc}"
    return ("usage: deploy | deploy destination add <name> folder <path> [url <https://...>] "
            "| deploy destination add <name> connection <connection>/<operation> [url <https://...>] "
            "| deploy destination remove <name> | deploy plan <artifact-id> to <destination> [v<N>] "
            "| deploy <artifact-id> to <destination> [v<N>] | deploy rollback <destination> | deploy history [<destination>]")


def _deploy_plan(tool: Any, plan: dict, owner: str) -> str:
    """Publish exactly the plan this (already confirmed) command described."""
    done, error = _call(tool, "deploy", {"artifact_id": plan["artifact_id"], "version": plan["version"],
                                         "destination": plan["destination"], "expected": plan["files"], "by": owner})
    if done is None:
        return f"FAILED: {error}"
    record = done["deployment"]
    if record["status"] == "failed":
        return f"FAILED: published to '{record['destination']}' but {record['problems']}"
    return (f"Deployed: '{record['title']}' v{record['version']} -> {record['destination']} ({record['status']}, "
            f"{record['verified_files']}/{len(record['files'])} file(s) read back and matched) "
            f"[{record['deployment_id']}]")


# -- GM-11 ---------------------------------------------------------------------

def _run_supervise(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.supervision import SupervisionTool

    tool = SupervisionTool(runtime.ecosystem, runtime.connections, owner_agent=runtime.identity.name)
    args = rest.split()
    if not args:
        listed, error = _call(tool, "tasks")
        if listed is None:
            return f"FAILED: {error}"
        if not listed["tasks"]:
            return "nothing is being supervised.\nstart with: supervise start <connection> <operation> [status <op>] ..."
        lines = ["SUPERVISED TASKS"]
        for task in listed["tasks"]:
            lines.append(f"  {task['task_id']}: {task['text']}")
            for entry in task["history"][-3:]:
                lines.append(f"      {entry['at'][:19].replace('T', ' ')} {entry['what']}")
        return "\n".join(lines)
    sub = args[0].lower()
    try:
        if sub == "start" and len(args) >= 3:
            content: dict = {"connection": args[1], "start": args[2], "controls": {}, "params": {}}
            words = args[3:]
            index = 0
            while index < len(words):
                word = words[index].lower()
                if word in ("status", "pause", "resume", "cancel", "recover") and index + 1 < len(words):
                    if word == "status":
                        content["status"] = words[index + 1]
                    else:
                        content["controls"][word] = words[index + 1]
                    index += 2
                elif word in ("every", "stall") and index + 1 < len(words):
                    duration = parse_duration(words[index + 1])
                    if duration is None:
                        return f"'{words[index + 1]}' is not a duration"
                    content["check_seconds" if word == "every" else "stall_seconds"] = int(duration.total_seconds())
                    index += 2
                elif word == "progress" and index + 1 < len(words):
                    content["progress_path"] = words[index + 1]
                    index += 2
                elif word == "with" and index + 1 < len(words):
                    for pair in words[index + 1].split(","):
                        key, _eq, value = pair.partition("=")
                        content["params"][key] = value
                    index += 2
                elif word == "as" and index + 1 < len(words):
                    content["title"] = " ".join(words[index + 1:]).replace("_", " ")
                    break
                else:
                    return f"'{words[index]}' is not understood here"
            plan, error = _call(tool, "plan", content)
            if plan is None:
                return f"FAILED: {error}"
            done, error = _call(tool, "start", {"task": plan["task"], "by": owner})
            if done is None:
                return f"FAILED: {error}"
            if not done["started"]:
                return f"FAILED: the device refused to start it: {done['detail']}"
            return f"Supervising: {done['task']['task_id']} - {done['text']}"
        if sub in ("pause", "resume", "cancel", "recover") and len(args) >= 2:
            done, error = _call(tool, "control", {"task": " ".join(args[1:]).replace("_", " "), "action": sub, "by": owner})
            if done is None:
                return f"FAILED: {error}"
            return f"Task {sub}d: {done['text']}" if done["done"] else f"FAILED: the device refused: {done['detail']}"
        if sub == "check" and len(args) >= 2:
            done, error = _call(tool, "check", {"task": " ".join(args[1:]).replace("_", " ")})
            return done["text"] if done is not None else f"FAILED: {error}"
        if sub == "remove" and len(args) >= 2:
            done, error = _call(tool, "remove", {"task": " ".join(args[1:]).replace("_", " ")})
            if done is None:
                return f"FAILED: {error}"
            return "Removed the task." if done["removed"] else "no task by that name"
    except ValueError as exc:
        return f"FAILED: {exc}"
    return ("usage: supervise | supervise start <connection> <operation> [status <op>] [pause <op>] [resume <op>] "
            "[cancel <op>] [recover <op>] [every <30s>] [stall <10m>] [progress <path>] [with k=v,...] [as <title>] "
            "| supervise pause|resume|cancel|recover <task> | supervise check <task> | supervise remove <task>")


# -- GM-10 ---------------------------------------------------------------------

def _run_anchors(runtime: Any, rest: str, owner: str) -> str:
    from src.agents.tools.spatial_interaction import SpatialInteractionTool

    tool = SpatialInteractionTool(runtime.ecosystem, owner_agent=owner)
    args = rest.split()
    if not args:
        listed, error = _call(tool, "list")
        if listed is None:
            return f"FAILED: {error}"
        lines = ["ANCHORS"] + ([f"  {a['text']}" for a in listed["anchors"]] or ["  none placed"])
        lines += ["INPUT BINDINGS"] + ([f"  {b['binding_id']}: {b['text']}" for b in listed["bindings"]] or ["  none"])
        return "\n".join(lines)
    sub = args[0].lower()
    try:
        if sub == "add" and len(args) >= 4:
            content: dict = {"name": args[1].replace("_", " "), "frame": args[2].lower(),
                             "position": [float(v) for v in args[3].split(",")], "declared_by": owner}
            words = args[4:]
            index = 0
            while index + 1 < len(words):
                key, value = words[index].lower(), words[index + 1]
                if key == "radius":
                    content["radius"] = float(value)
                elif key == "of":
                    content["source"] = value.replace("_", " ")
                elif key == "for":
                    content["entity"] = value.replace("_", " ")
                elif key == "surface":
                    content["surface"] = value
                else:
                    return f"'{words[index]}' is not understood - use radius, of, for or surface"
                index += 2
            done, error = _call(tool, "anchor", content)
            return f"Anchor set: {done['text']}" if done is not None else f"FAILED: {error}"
        if sub == "remove" and len(args) >= 2:
            done, error = _call(tool, "remove_anchor", {"name": " ".join(args[1:]).replace("_", " ")})
            if done is None:
                return f"FAILED: {error}"
            return "Removed the anchor." if done["removed"] else "no anchor by that name"
    except ValueError as exc:
        return f"FAILED: {exc}"
    return ("usage: anchors | anchors add <name> ground|geo|image <x,y[,z]> [radius <r>] [of <source>] [for <entity>] "
            "[surface <kind|live:view>] | anchors remove <name>")


def _run_input(runtime: Any, rest: str, owner: str) -> str:
    """Bindings, and an input event handled exactly as a device's would be -
    its bound words said through the door when ``say`` is given."""
    from src.agents.tools.spatial_interaction import SpatialInteractionTool

    tool = SpatialInteractionTool(runtime.ecosystem, owner_agent=owner)
    args = rest.split()
    try:
        if len(args) >= 4 and args[0].lower() == "bind" and "say" in [a.lower() for a in args]:
            at = [a.lower() for a in args].index("say")
            head, words = args[1:at], " ".join(args[at + 1:])
            target = "*"
            if "on" in [h.lower() for h in head]:
                index = [h.lower() for h in head].index("on")
                target, head = " ".join(head[index + 1:]).replace("_", " "), head[:index]
            if len(head) < 2:
                return "usage: input bind <modality> <name> [on <target>] say <words ...>"
            done, error = _call(tool, "bind", {"modality": head[0], "name": " ".join(head[1:]).replace("_", " "),
                                               "says": words, "target": target, "declared_by": owner})
            return f"Binding set: {done['binding']['binding_id']} - {done['text']}" if done is not None else f"FAILED: {error}"
        if len(args) >= 2 and args[0].lower() == "unbind":
            done, error = _call(tool, "unbind", {"binding_id": args[1]})
            if done is None:
                return f"FAILED: {error}"
            return "Removed the binding." if done["removed"] else "no binding with that id"
        if len(args) >= 2:
            event: dict = {"modality": args[0], "name": args[1].replace("_", " ")}
            words = args[2:]
            index = 0
            while index + 1 < len(words):
                key, value = words[index].lower(), words[index + 1]
                if key == "at":
                    event["position"] = [float(v) for v in value.split(",")]
                elif key == "in":
                    event["frame"] = value.lower()
                elif key == "on":
                    event["target"] = value.replace("_", " ")
                elif key == "from":
                    event["device"] = value.replace("_", " ")
                else:
                    return f"'{words[index]}' is not understood - use at, in, on or from"
                index += 2
            done, error = _call(tool, "handle", event)
            if done is None:
                return f"FAILED: {error}"
            target = done["target"] or "nothing"
            line = f"Input {done['modality']} '{done['name']}' -> {target} ({done['how']})"
            return line + (f"; stands for: \"{done['says']}\"" if done["says"] else "; bound to nothing")
    except ValueError as exc:
        return f"FAILED: {exc}"
    return ("usage: input <modality> <name> [at <x,y>] [in <frame>] [on <target>] [from <device>] "
            "| input bind <modality> <name> [on <target>] say <words ...> | input unbind <binding-id>")
