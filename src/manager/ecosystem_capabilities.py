"""Conversation's reach into the ecosystem's general mechanisms (GM campaign).

Each capability here is a ``ManagerCapability`` like every other - declared
words, a ``claims`` predicate, a handler that reaches its work only through a
granted tool - registered into ``MANAGER_CAPABILITIES`` by
``src/manager/capabilities.py``. They live in their own module because they
share one thing the older capabilities do not need: knowledge of what the
ecosystem currently holds.

**What the ecosystem holds is state, and a claim sees only words.** A request
is observation history only if it names something that has actually been
observed; a request declares a watch only if it names a connection this system
really has. So the composition root binds the live vocabulary here
(``bind_ecosystem``) - the same established pattern
``bind_image_technique_values`` uses for image techniques - and a claim asks it.
Nothing is named in this module: every entity, attribute and connection a
claim recognises comes from the bound state, so the same code recognises a
kiln, a beehive, an aircraft stand or something nobody has thought of yet.

**Half Brain throughout.** Every handler here is deterministic; none needs a
model, and none pretends to one.
"""

from __future__ import annotations

import json
import re
import threading
from typing import Any, Callable, Iterable, Sequence

from src.core.contracts import Task, TaskResult, tokenize

# -- the bound vocabulary ------------------------------------------------------

_BOUND: "dict[str, Any]" = {"ecosystem": None, "connections": None}
_BOUND_LOCK = threading.Lock()


def bind_ecosystem(ecosystem: Any, connections: Any = None) -> None:
    """Called by the composition root with the live ``EcosystemState`` (and
    the connection resolver) - and again after a live rebind."""
    with _BOUND_LOCK:
        _BOUND["ecosystem"] = ecosystem
        if connections is not None:
            _BOUND["connections"] = connections
    # The mechanisms whose consequential step waits for a person's yes in
    # the one confirmation gate register what that yes runs.
    _register_deployment_runner()
    _register_supervision_runner()


def bound_ecosystem() -> Any:
    return _BOUND["ecosystem"]


def bound_connections() -> Any:
    return _BOUND["connections"]


# -- words ---------------------------------------------------------------------

_STOP = frozenset(
    "a an the of to for in on at by and or is are was were be been it its this that these those my me "
    "what how has have had did do does from with over during since last past previous every each any "
    "all some please can could would you your i we our us tell show give let".split()
)


def _words(text: str) -> "list[str]":
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def _compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def names_in(text: str, name: str) -> bool:
    """Whether ``text`` names ``name`` as a whole run of up to five words -
    "proofing cabinet", "proofing-cabinet" and "proofing_cabinet" alike, and
    never a short name inside an unrelated word."""
    words = _words(text)
    target = _compact(name)
    if len(target) < 3:
        return False
    for start in range(len(words)):
        joined = ""
        for end in range(start, min(len(words), start + 5)):
            joined += words[end]
            if joined == target:
                return True
            if len(joined) >= len(target):
                break
    return False


def mentioned(text: str, names: Iterable[str]) -> "list[str]":
    """Every name in ``names`` that ``text`` names, longest first - so
    "hive sensor b" wins over "hive sensor"."""
    found = [name for name in names if names_in(text, name)]
    return sorted(found, key=lambda n: -len(_compact(n)))


def attribute_words(attribute: str) -> "list[str]":
    """The words an attribute path is spoken as: "chamber.temp_c" -> chamber,
    temp; the last segment first."""
    segments = [s for s in attribute.split(".") if s]
    spoken: list[str] = []
    for segment in reversed(segments):
        for word in _words(segment.replace("_", " ")):
            if len(word) >= 3 and word not in _STOP and word not in spoken:
                spoken.append(word)
    return spoken


def _same_word(attribute_word: str, spoken: "set[str]") -> bool:
    """An attribute's word said in full or abbreviated either way ("temp" and
    "temperature", "pct" and "pct"), never below three letters."""
    if attribute_word in spoken:
        return True
    return any(
        len(attribute_word) >= 3 and len(word) >= 3
        and (word.startswith(attribute_word) or attribute_word.startswith(word))
        for word in spoken
    )


def attributes_mentioned(text: str, attributes: Sequence[str], *, entity: str = "") -> "list[str]":
    """The attributes ``text`` asks about: a whole path named, or its last
    segment's own words (full or abbreviated); best (most specific) first.
    Words that are only the entity's own name are not evidence for an
    attribute - "proofing cabinet temperature" asks about temperature."""
    entity_words = set(_words(entity))
    words = {w for w in _words(text) if w not in entity_words and w not in _STOP and len(w) >= 3}
    scored: list[tuple[int, str]] = []
    for attribute in attributes:
        if names_in(text, attribute) or names_in(text, attribute.replace(".", " ")):
            scored.append((100, attribute))
            continue
        last = [w for w in _words(attribute.split(".")[-1].replace("_", " "))
                if len(w) >= 3 and w not in _STOP and w not in entity_words]
        spoken = [w for w in attribute_words(attribute) if w not in entity_words]
        if last and all(_same_word(w, words) for w in last):
            scored.append((10 + len(last), attribute))
        elif spoken and any(_same_word(w, words) for w in spoken):
            scored.append((sum(1 for w in spoken if _same_word(w, words)), attribute))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [attribute for _score, attribute in scored]


def _meaningful(text: str) -> "set[str]":
    return {w for w in tokenize(text) if len(w) >= 3 and w not in _STOP}


def pick_operation(text: str, connection: Any, candidates: Sequence[str]) -> "tuple[str | None, tuple[str, ...]]":
    """Which of ``candidates`` the words mean, from each operation's own
    declared name and description - one strictly best, or the tie."""
    if len(candidates) == 1:
        return candidates[0], ()
    wanted = _meaningful(text)
    scores = []
    for operation in candidates:
        vocabulary = _meaningful(operation.replace("_", " ")) | _meaningful(
            connection.operation_description_for(operation) if connection is not None else ""
        )
        scores.append((len(wanted & vocabulary), operation))
    scores.sort(key=lambda pair: (-pair[0], pair[1]))
    if not scores or scores[0][0] == 0:
        return None, tuple(candidates)
    tied = tuple(op for score, op in scores if score == scores[0][0])
    return (tied[0], ()) if len(tied) == 1 else (None, tied)


def parse_every(text: str) -> "int | None":
    """"every 5 minutes", "every thirty seconds", "hourly" -> seconds."""
    lowered = str(text or "").lower()
    numbers = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "five": 5, "ten": 10, "fifteen": 15,
               "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60, "ninety": 90}
    match = re.search(
        r"\bevery\s+(?:(\d+(?:\.\d+)?|a|an|one|two|three|five|ten|fifteen|twenty|thirty|forty|forty-five|sixty|ninety)\s+)?"
        r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)\b", lowered,
    )
    if match:
        amount = float(numbers.get(match.group(1), match.group(1))) if match.group(1) else 1.0
        unit = match.group(2)
        factor = 1 if unit.startswith("sec") else 60 if unit.startswith("min") else 3600 if unit.startswith(("hour", "hr")) else 86400
        return int(amount * factor)
    for word, seconds in (("hourly", 3600), ("daily", 86400), ("every minute", 60), ("every second", 5)):
        if word in lowered:
            return seconds
    return None


def _tool_json(request: Any, tool: str, operation: str, content: dict) -> "tuple[dict | None, str]":
    """Invoke a granted tool; (parsed output, "") or (None, reason)."""
    if not request.tools.permits(tool):
        return None, f"the '{tool}' capability is not installed for me right now"
    outcome = request.tools.invoke(tool, {"operation": operation, "content": json.dumps(content)})
    if not outcome.ok:
        return None, outcome.error or f"{tool} did not succeed"
    try:
        return json.loads(outcome.output), ""
    except ValueError:
        return None, f"{tool} answered with something that is not JSON"


# =============================================================================
# GM-01 - observation history
# =============================================================================

OBSERVATION_TOOL = "observation"

_HISTORY_SHAPE = re.compile(
    r"\b(?:history|over the (?:last|past)|in the (?:last|past)|(?:last|past|previous)\s+(?:\d+|few|several|an?|one|two|three|four|five|six|twelve|twenty-four)?\s*"
    r"(?:seconds?|minutes?|mins?|hours?|days?|weeks?|months?)|since|so far|today|this week|average|mean|"
    r"max(?:imum)?|min(?:imum)?|highest|lowest|peak|trend|readings?|observations?|observed|recorded|"
    r"has (?:it |that )?(?:been|changed|risen|fallen|gone)|have been|how many times|how often|range)\b",
    re.IGNORECASE,
)


def _observed_names() -> "list[str]":
    ecosystem = bound_ecosystem()
    if ecosystem is None:
        return []
    try:
        return [entry["name"] for entry in ecosystem.observations.entities()]
    except Exception:  # noqa: BLE001 - a claim never fails the request
        return []


def observation_history_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    """A question about what an observed entity *was* - its history, a
    window, an aggregate - naming an entity that has really been observed."""
    text = task.description
    if not _HISTORY_SHAPE.search(text):
        return False
    # GM-09: "the peaks in X over the last day" asks what can be *found* in
    # the history - series_analysis's own shape, whose name sorts later.
    if series_analysis_intent(task, participants):
        return False
    # GM-05: "how far did X travel in the last hour" asks for a path measured
    # in real units - spatial_model's own shape, whose name sorts later.
    if spatial_model_intent(task, participants):
        return False
    return bool(mentioned(text, _observed_names()))


def observation_history(request: Any) -> TaskResult:
    from src.services.observations.store import parse_window

    text = request.task.description
    entities, reason = _tool_json(request, OBSERVATION_TOOL, "entities", {})
    if entities is None:
        return TaskResult.failure(request.task, request.own_name, f"I can't look at what has been observed: {reason}.")
    by_name = {e["name"]: e for e in entities["entities"]}
    named = mentioned(text, by_name)
    if not named:
        known = ", ".join(sorted(by_name)) or "nothing yet"
        return TaskResult.failure(
            request.task, request.own_name,
            f"I don't have observations of anything by that name. What I have observed: {known}.",
        )
    entity = by_name[named[0]]
    window = parse_window(text)
    attributes = attributes_mentioned(text, entity["attributes"], entity=entity["name"])
    if not attributes:
        numeric_like = [a for a in entity["attributes"]]
        if len(numeric_like) == 1:
            attributes = numeric_like
    if not attributes:
        latest, reason = _tool_json(request, OBSERVATION_TOOL, "latest", {"entity": entity["name"]})
        if latest is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't read it: {reason}.")
        lines = [f"{entity['name']} - what I have observed (latest of each):"]
        for attribute, row in latest["latest"].items():
            unit = f" {row['unit']}" if row.get("unit") else ""
            lines.append(f"  {attribute}: {row['value']}{unit} (at {row['at'][:16].replace('T', ' ')} UTC)")
        lines.append("Name one of these to see its history over a window.")
        return TaskResult.success(
            request.task, request.own_name, "\n".join(lines),
            payload={"handled_by": "observation_history", "entity": entity["name"], "attributes": list(latest["latest"])},
        )
    attribute = attributes[0]
    content = {"entity": entity["name"], "attribute": attribute}
    if window is not None:
        content["window_seconds"] = window.total_seconds()
    summary, reason = _tool_json(request, OBSERVATION_TOOL, "summary", content)
    if summary is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't summarise it: {reason}.")
    return TaskResult.success(
        request.task, request.own_name, summary["text"],
        payload={"handled_by": "observation_history", "entity": entity["name"], "attribute": attribute,
                 "summary": summary["summary"]},
    )


# -- declaring what to watch ---------------------------------------------------

_WATCH_START = re.compile(
    r"\b(?:keep an eye on|keep watching|keep track of|start (?:watching|monitoring|tracking|observing|recording)|"
    r"(?:watch|monitor|observe|sample|log)\b(?!\s+(?:out|this video|the video|this film)))",
    re.IGNORECASE,
)
_WATCH_STOP = re.compile(r"\b(?:stop|cancel|end|quit)\s+(?:watching|monitoring|tracking|observing|sampling|logging|listening)\b", re.IGNORECASE)
_LISTEN = re.compile(r"\blisten\s+(?:to|in on|in to)\b", re.IGNORECASE)
# GM-03: a watch whose pictures should be looked at, not just kept - "count
# what's in view", "see how many are there", "track the movement".
_SEE_WHAT_IS_THERE = re.compile(
    r"\b(?:count(?:ing)?|how\s+many|in\s+view|in\s+frame|what(?:'s|\s+is)\s+there|who(?:'s|\s+is)\s+there|"
    r"track(?:ing)?\s+(?:the\s+)?(?:movement|motion|things|objects)|motion|movement|moving\s+things)\b",
    re.IGNORECASE,
)


def _connection_names() -> "list[str]":
    connections = bound_connections()
    if connections is None:
        return []
    try:
        return [name for name in connections.names if connections.get(name) is not None
                and (connections.get(name).supported_operations or name != connections.default_name)]
    except Exception:  # noqa: BLE001
        return []


def _watch_names() -> "list[str]":
    ecosystem = bound_ecosystem()
    if ecosystem is None:
        return []
    from src.services.authority.initiator import may_see

    try:
        names = set()
        for watch in ecosystem.watches.all():
            if may_see(watch.initiator):
                names.update({watch.entity, watch.connection, watch.watch_id})
        return sorted(names)
    except Exception:  # noqa: BLE001
        return []


def observation_watch_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    # GM-11: "start <work> on <connection> and keep an eye on it" starts
    # supervised work - supervised_task's own shape, whose name sorts later.
    if supervised_task_intent(task, participants):
        return False
    """Starting (or stopping) a watch on something this system can really
    read - a connection it has, or something it already watches."""
    text = task.description
    if _WATCH_STOP.search(text):
        return bool(mentioned(text, _watch_names()) or mentioned(text, _connection_names()))
    if not (_WATCH_START.search(text) or _LISTEN.search(text)):
        return False
    return bool(mentioned(text, _connection_names()))


def observation_watch(request: Any) -> TaskResult:
    text = request.task.description
    if _WATCH_STOP.search(text):
        listed, reason = _tool_json(request, OBSERVATION_TOOL, "watches", {})
        if listed is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't reach the watches: {reason}.")
        targets = [w for w in listed["watches"] if names_in(text, w["entity"]) or names_in(text, w["connection"]) or names_in(text, w["watch_id"])]
        if not targets:
            return TaskResult.failure(request.task, request.own_name, "I'm not watching anything by that name.")
        removed = []
        for watch in targets:
            outcome, _ = _tool_json(request, OBSERVATION_TOOL, "unwatch", {"watch_id": watch["watch_id"]})
            if outcome and outcome.get("removed"):
                removed.append(watch["text"])
        if not removed:
            return TaskResult.failure(request.task, request.own_name, "Nothing was removed.")
        return TaskResult.success(
            request.task, request.own_name,
            "Stopped: " + "; ".join(removed) + ". What was already observed is kept.",
            payload={"handled_by": "observation_watch", "removed": removed},
        )

    connections = request.connections
    named = mentioned(text, _connection_names())
    connection = connections.get(named[0]) if connections is not None and named else None
    if connection is None:
        return TaskResult.failure(request.task, request.own_name, "I don't have a connection by that name to watch.")
    if _LISTEN.search(text) and not _WATCH_START.search(text):
        return _listen_now(request, text, connection)
    readable = [op for op in connection.supported_operations if not connection.requires_confirmation_for(op)]
    if not readable:
        return TaskResult.failure(
            request.task, request.own_name,
            f"'{connection.name}' has nothing I can safely read on a schedule - every operation it offers changes something.",
        )
    operation, tied = pick_operation(text, connection, readable)
    if operation is None:
        options = ", ".join(tied or readable)
        return TaskResult.failure(request.task, request.own_name, f"Which reading of '{connection.name}' should I watch? It offers: {options}.")
    interval = parse_every(text) or 60
    # "... as <name>" ends where the next clause begins ("every ...", "and
    # count ...", "so ...") or at punctuation - never swallowing the rest.
    entity_match = re.search(
        r"\bas\s+['\"]?([a-z0-9][a-z0-9 _-]{1,40}?)['\"]?(?:\s+(?:every|and|so|then|to|for|while)\b|[,.;!?]|$)",
        text, re.IGNORECASE,
    )
    entity = entity_match.group(1).strip() if entity_match else connection.name
    content = {
        "connection": connection.name, "operation": operation, "entity": entity,
        "interval_seconds": interval, "declared_by": request.own_name,
    }
    if _SEE_WHAT_IS_THERE.search(text):
        # GM-03: "... and count what's in view" - whatever pictures this read
        # delivers go to the perception axis, whose counts become observations.
        content["frames_to"] = "perception"
    declared, reason = _tool_json(request, OBSERVATION_TOOL, "watch", content)
    if declared is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't start watching it: {reason}.")
    sampled, _ = _tool_json(request, OBSERVATION_TOOL, "sample", {"watch_id": declared["watch"]["watch_id"]})
    first = ""
    if sampled and sampled.get("outcomes"):
        outcome = sampled["outcomes"][0]
        first = (f" First reading taken: {outcome['detail']}." if outcome["ok"]
                 else f" The first reading did not succeed ({outcome['detail']}) - I'll keep trying on schedule.")
    return TaskResult.success(
        request.task, request.own_name,
        f"Watching: {declared['text']}.{first} Ask me about its history any time.",
        payload={"handled_by": "observation_watch", "watch": declared["watch"]},
    )


def _listen_now(request: Any, text: str, connection: Any) -> TaskResult:
    """GM-04: "listen to <connection> for 30 seconds" - a bounded listen to a
    stream it declares, now."""
    streams = [op for op in connection.supported_operations if connection.supports_streaming(op)]
    if not streams:
        return TaskResult.failure(request.task, request.own_name,
                                  f"'{connection.name}' declares no stream to listen to - every operation it offers answers once.")
    operation, tied = pick_operation(text, connection, streams)
    if operation is None:
        return TaskResult.failure(request.task, request.own_name, f"Which stream? It offers: {', '.join(tied or streams)}.")
    seconds = 10.0
    match = re.search(r"\bfor\s+(\d+(?:\.\d+)?)\s*(seconds?|secs?|minutes?|mins?)\b", text, re.IGNORECASE)
    if match:
        seconds = float(match.group(1)) * (60 if match.group(2).lower().startswith("min") else 1)
    heard, reason = _tool_json(request, OBSERVATION_TOOL, "listen", {
        "connection": connection.name, "operation": operation, "seconds": min(seconds, 300),
    })
    if heard is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't listen to it: {reason}.")
    kinds = ", ".join(f"{count} {kind}" for kind, count in heard["content_types"].items()) or "nothing"
    return TaskResult.success(
        request.task, request.own_name,
        f"Listened to {connection.name}/{operation} for up to {seconds:g}s: {heard['items']} item(s) ({kinds}); "
        f"{heard['recorded']} observation(s) kept as '{heard['entity']}'"
        + (f", {heard['frames']} frame(s) received" if heard["frames"] else "") + f". Ended: {heard['ended_because']}.",
        payload={"handled_by": "observation_watch", "listened": heard},
    )


# =============================================================================
# GM-02 - condition -> event -> response
# =============================================================================

AUTOMATION_TOOL = "automation"

_TELL_ME = re.compile(
    r"\b(?:tell|alert|warn|notify|ping|message|remind|let)\s+me\s+(?:know\s+)?(?:when|if|whenever|as soon as|once|the moment)\b"
    r"|\b(?:alert|notify|warn)\s+(?:me\s+)?(?:when|if|whenever)\b",
    re.IGNORECASE,
)
_IF_THEN = re.compile(r"^\s*(?:if|when|whenever|once)\b(?P<condition>.+?),\s*(?:then\s+)?(?P<action>.+)$", re.IGNORECASE)
_CONDITION_MANAGE = re.compile(
    r"\b(?:what|which|list|show)\b.{0,30}\b(?:alerts?|conditions?|triggers?|automations?)\b.{0,20}\b(?:do i have|are (?:set|active|there)|have i set)\b"
    r"|\b(?:stop|cancel|remove|delete|drop)\s+(?:the\s+|my\s+)?(?:alerts?|conditions?|triggers?|warnings?)\b"
    r"|\b(?:stop|quit)\s+(?:alerting|warning|telling|notifying)\s+me\b",
    re.IGNORECASE,
)
_EVENTS_ASK = re.compile(
    r"\b(?:any|what|which|show|list)\b.{0,20}\b(?:alerts?|events?|triggered|fired|went off)\b"
    r"|\bhas anything (?:happened|fired|triggered|gone off)\b",
    re.IGNORECASE,
)


def _operator_in(text: str) -> "tuple[Any, int, int] | None":
    """The registered operator whose words appear in ``text`` - the longest
    phrase wins, so "falls below" is not read as "below" plus something."""
    from src.services.automation.conditions import operators

    lowered = text.lower()
    best = None
    for operator in operators():
        for word in operator.words:
            for match in re.finditer(r"\b" + re.escape(word) + r"\b", lowered):
                span = (match.start(), match.end())
                if best is None or (span[1] - span[0]) > (best[2] - best[1]):
                    best = (operator, span[0], span[1])
    return best


def _condition_subject_names() -> "list[str]":
    return sorted(set(_observed_names()) | set(_connection_names()) | set(_group_names()))


def _group_names() -> "list[str]":
    ecosystem = bound_ecosystem()
    groups = getattr(ecosystem, "groups", None) if ecosystem is not None else None
    if groups is None:
        return []
    try:
        return [g.name for g in groups.all()]
    except Exception:  # noqa: BLE001
        return []


def condition_watch_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    # GM-10: "when I pinch at the lamp, turn it off" binds an input to words -
    # spatial_interaction's own shape, whose name sorts later.
    if spatial_interaction_intent(task, participants):
        return False
    """"Tell me when <something observed> <test> <threshold>", "if <...>,
    <do something>", or managing the conditions already declared."""
    text = task.description
    if _CONDITION_MANAGE.search(text):
        return True
    # P11W-N4: "are you monitoring X?", "is X being watched?", "what are you
    # monitoring?" - answered from the watches and conditions that exist.
    if _monitoring_ask(text):
        return True
    shaped = _TELL_ME.search(text) or _IF_THEN.match(text)
    if not shaped:
        return False
    if mentioned(text, _condition_subject_names()):
        return _operator_in(text) is not None
    # P11W-N4: a measured test about something nothing here observes - "tell me
    # when the kiln goes above 900" with no kiln - is still this capability's
    # to answer: that nothing by that name is being monitored, never a generic
    # "I can't reason about that". Only a measured test (a number, a length of
    # time, "unusual"), so "tell me when it is 5pm" stays a reminder's.
    return _unmonitored_subject(text) is not None


def _parse_action(request: Any, clause: str) -> "tuple[dict | None, str]":
    """``clause`` ("turn off the heater", "set the vent to 40") as a proposed
    action on a named connection - or (None, why not)."""
    connections = request.connections
    names = mentioned(clause, _connection_names())
    if not names or connections is None:
        return None, "I couldn't tell which connection the action is on"
    connection = connections.get(names[0])
    return _operation_on(connection, clause)


def _operation_on(connection: Any, clause: str) -> "tuple[dict | None, str]":
    """Which of ``connection``'s own operations ``clause`` asks for, with the
    parameters it states - or (None, why not). Shared by a condition's action
    and a group's per-member step, so both read an action the same way."""
    operations = list(connection.supported_operations)
    words = re.sub(r"\b" + re.escape(connection.name.replace("_", " ")) + r"\b", " ", clause.lower().replace("_", " "))
    operation, tied = pick_operation(words, connection, operations)
    if operation is None:
        return None, f"which action on '{connection.name}'? It offers: {', '.join(tied or operations)}"
    params: dict = {}
    required = [p for p in connection.parameters_for(operation) if getattr(p, "required", False)]
    number = re.search(r"\bto\s+(-?\d+(?:\.\d+)?)\b", clause)
    for match in re.finditer(r"\b([a-z_][a-z0-9_]*)\s*=\s*([^\s,]+)", clause, re.IGNORECASE):
        params[match.group(1)] = match.group(2)
    if len(required) == 1 and required[0].name not in params and number:
        params[required[0].name] = number.group(1)
    missing = [p.name for p in required if p.name not in params]
    if missing:
        return None, f"'{operation}' on '{connection.name}' needs {', '.join(missing)} - say it (e.g. {missing[0]}=...)"
    return {"connection": connection.name, "operation": operation, "params": params}, ""


# P11W-N4: asking what is monitored, in either voice. "watching" alone is a
# television word too, so it counts only when it names something really known.
_MONITORING_WORDS = r"(?:monitoring|tracking|keeping an eye on|keeping track of|observing|watching)"
_MONITORING_ACTIVE = re.compile(
    rf"\b(?:are|r)\s+you\s+(?:still\s+|currently\s+|now\s+)?{_MONITORING_WORDS}\b\s*(?P<subject>[^?.!]*)",
    re.IGNORECASE,
)
_MONITORING_PASSIVE = re.compile(
    r"\b(?:is|are)\s+(?P<subject>.{1,60}?)\s+(?:being|still being)\s+(?:monitored|tracked|watched|observed)\b",
    re.IGNORECASE,
)
_MONITORING_LIST = re.compile(
    rf"\bwhat\s+(?:are|r)\s+you\s+(?:currently\s+|now\s+)?{_MONITORING_WORDS}\b\s*[?.!]*\s*$"
    r"|\bwhat(?:'s| is)\s+being\s+(?:monitored|watched|tracked)\b",
    re.IGNORECASE,
)
_ARTICLES = re.compile(r"^(?:the|my|our|a|an|that|this)\s+", re.IGNORECASE)
_SUBJECT_VERBS = re.compile(
    r"\s+(?:goes|gets|is|are|reaches|rises|falls|drops|becomes|hits|climbs|stays|reads)\s*$", re.IGNORECASE,
)


def _clean_subject(phrase: str) -> str:
    phrase = " ".join(str(phrase or "").strip(" ,;:?.!").split())
    phrase = _ARTICLES.sub("", phrase)
    while True:
        trimmed = _SUBJECT_VERBS.sub("", phrase)
        if trimmed == phrase:
            return phrase
        phrase = trimmed


def _known_monitoring_names() -> "list[str]":
    from src.services.authority.initiator import may_see

    ecosystem = bound_ecosystem()
    names = set(_condition_subject_names())
    try:
        names |= {w.entity for w in ecosystem.watches.all() if may_see(w.initiator)} | {c.entity for c in ecosystem.conditions.all()}
    except Exception:  # noqa: BLE001 - a claim never fails the request
        pass
    return sorted(n for n in names if n)


def _monitoring_ask(text: str) -> bool:
    if _MONITORING_LIST.search(text) or _MONITORING_PASSIVE.search(text):
        return True
    active = _MONITORING_ACTIVE.search(text)
    if not active:
        return False
    if not re.search(r"\bwatching\b", active.group(0), re.IGNORECASE):
        return True
    return bool(mentioned(text, _known_monitoring_names()))


def _unmonitored_subject(text: str) -> "str | None":
    """The thing a measured "tell me when ..." test is about, when nothing
    here observes it - None when the request is not that shape."""
    found = _operator_in(text)
    if found is None:
        return None
    operator, start, end = found
    if operator.kind == "number":
        if not re.search(r"\d", text[end:]):
            return None
    elif operator.kind != "duration" and operator.name != "unusual":
        return None
    shaped = _TELL_ME.search(text)
    split = _IF_THEN.match(text)
    if shaped and shaped.end() <= start:
        subject = _clean_subject(text[shaped.end():start])
    elif split and split.start("condition") <= start:
        subject = _clean_subject(text[split.start("condition"):start])
    else:
        return None
    return subject or None


def _monitored_now(request: Any) -> "tuple[list[dict], list[dict], str]":
    watches, reason = _tool_json(request, OBSERVATION_TOOL, "watches", {})
    conditions, reason_c = _tool_json(request, AUTOMATION_TOOL, "conditions", {})
    problem = reason if watches is None else reason_c if conditions is None else ""
    return (watches or {}).get("watches", []), (conditions or {}).get("conditions", []), problem


def _monitoring_summary(watches: "list[dict]", conditions: "list[dict]") -> str:
    if not watches and not conditions:
        return "I'm not monitoring anything right now - no watch and no condition is set."
    parts = []
    if watches:
        parts.append("watching: " + "; ".join(w["text"] for w in watches))
    if conditions:
        parts.append("conditions: " + "; ".join(c["text"] for c in conditions))
    return "What I am monitoring - " + ". ".join(parts) + "."


def _monitoring_status(request: Any, text: str) -> TaskResult:
    """P11W-N4: yes or no, from what really exists - never a guess."""
    watches, conditions, problem = _monitored_now(request)
    if problem:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't read what I'm monitoring: {problem}.")
    summary = _monitoring_summary(watches, conditions)
    active, passive = _MONITORING_ACTIVE.search(text), _MONITORING_PASSIVE.search(text)
    asked = active.group("subject") if active else passive.group("subject") if passive else ""
    subject = _clean_subject(asked)
    payload = {"handled_by": "condition_watch", "action": "monitoring",
               "watches": len(watches), "conditions": len(conditions)}
    if _MONITORING_LIST.search(text) or not subject:
        return TaskResult.success(request.task, request.own_name, summary, payload=payload)
    on_watch = [w for w in watches if names_in(subject, w["entity"]) or names_in(subject, w.get("connection", ""))]
    on_condition = [c for c in conditions if names_in(subject, c["entity"])]
    if on_watch or on_condition:
        said = []
        if on_watch:
            said.append("I'm watching it: " + "; ".join(w["text"] for w in on_watch))
        said.append("conditions on it: " + "; ".join(c["text"] for c in on_condition) if on_condition
                    else "no condition is set on it")
        return TaskResult.success(request.task, request.own_name, "Yes - " + ". ".join(said) + ".",
                                  payload={**payload, "monitored": True, "subject": subject})
    return TaskResult.success(
        request.task, request.own_name,
        f"No - I'm not monitoring anything called '{subject}'. {summary}",
        payload={**payload, "monitored": False, "subject": subject},
    )


def condition_watch(request: Any) -> TaskResult:
    text = request.task.description
    if _CONDITION_MANAGE.search(text):
        return _manage_conditions(request, text)
    if _monitoring_ask(text):
        return _monitoring_status(request, text)

    split = _IF_THEN.match(text)
    condition_text = split.group("condition") if split else text
    action_text = split.group("action") if split else ""
    if split and _TELL_ME.search(action_text):
        action_text = ""  # "if X, tell me" is a notification, not an action
    subjects = mentioned(condition_text, _condition_subject_names())
    if not subjects:
        # P11W-N4: say what is and is not monitored, plainly - a condition can
        # only test something this system really observes or can read.
        unknown = _unmonitored_subject(text)
        watches, conditions, _problem = _monitored_now(request)
        named = f"anything called '{unknown}'" if unknown else "what that condition is about"
        return TaskResult.failure(
            request.task, request.own_name,
            f"I'm not monitoring {named} - nothing I observe, no connection and no group has that name, "
            f"so I can't set that condition. {_monitoring_summary(watches, conditions)} "
            "To monitor something new, declare it as a connection first "
            "(services <name> declare <url> ...), then ask again.",
        )
    subject = subjects[0]
    found = _operator_in(condition_text)
    if found is None:
        return TaskResult.failure(request.task, request.own_name, "I couldn't tell what test you mean (above, below, stops reporting, ...).")
    operator, start, end = found
    from src.services.automation.conditions import parse_threshold

    threshold = parse_threshold(operator, condition_text[end:])
    if operator.kind in ("number", "duration") and threshold is None:
        return TaskResult.failure(request.task, request.own_name, f"'{operator.name}' needs a {'number' if operator.kind == 'number' else 'length of time'} - I didn't find one.")
    if operator.kind == "text":
        threshold = " ".join(condition_text[end:].strip(" .?!,").split()[:4]) or None
        if threshold is None:
            return TaskResult.failure(request.task, request.own_name, "What value should I compare it with?")

    notes = []
    observed = _observed_names()
    entity = next((n for n in observed if n == subject), None)
    group_members = None
    if entity is None and subject in _group_names():
        entity = subject
        ecosystem = bound_ecosystem()
        group_members = ecosystem.group_entities(subject) if ecosystem is not None else []
    if entity is None:
        # A connection nobody watches yet: compose the watch first (GM-01),
        # so the condition has something to be tested against.
        interval = parse_every(text) or 60
        connection = request.connections.get(subject) if request.connections is not None else None
        readable = [op for op in (connection.supported_operations if connection else ())
                    if not connection.requires_confirmation_for(op)]
        if not readable:
            return TaskResult.failure(request.task, request.own_name, f"'{subject}' has nothing I can safely read to watch.")
        operation, tied = pick_operation(condition_text[:start], connection, readable)
        operation = operation or (readable[0] if len(readable) == 1 else None)
        if operation is None:
            return TaskResult.failure(request.task, request.own_name, f"Which reading of '{subject}'? It offers: {', '.join(tied or readable)}.")
        declared, reason = _tool_json(request, OBSERVATION_TOOL, "watch", {
            "connection": subject, "operation": operation, "entity": subject, "interval_seconds": interval,
            "declared_by": request.own_name,
        })
        if declared is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't start watching '{subject}': {reason}.")
        _tool_json(request, OBSERVATION_TOOL, "sample", {"watch_id": declared["watch"]["watch_id"]})
        notes.append(f"I'm now watching {declared['text']}.")
        entity = subject

    candidates_source = group_members or [entity]
    attributes: list[str] = []
    for member in candidates_source:
        latest, _ = _tool_json(request, OBSERVATION_TOOL, "latest", {"entity": member})
        for attribute in (latest or {}).get("latest", {}):
            if attribute not in attributes:
                attributes.append(attribute)
    chosen = attributes_mentioned(condition_text[:start] + " " + condition_text[:end], attributes, entity=entity)
    if not chosen:
        # "more than 3 things are in view": the reading named after the test.
        chosen = attributes_mentioned(condition_text, attributes, entity=entity)
    if not chosen:
        from src.services.observations.store import is_number

        if len(attributes) == 1:
            chosen = attributes
        elif operator.kind == "duration" and attributes:
            chosen = attributes[:1]
        else:
            listed = ", ".join(attributes) or "nothing yet"
            return TaskResult.failure(request.task, request.own_name, f"Which reading of '{entity}' should I test? It reports: {listed}.")
    attribute = chosen[0]

    window = None
    aggregate = "latest"
    lowered = condition_text.lower()
    from src.services.observations.store import parse_window

    if re.search(r"\b(?:average|mean)\b", lowered):
        aggregate = "mean"
        window = parse_window(lowered)
    elif re.search(r"\b(?:max|maximum|peak)\b", lowered):
        aggregate = "max"
        window = parse_window(lowered)

    action = None
    if action_text:
        action, why = _parse_action(request, action_text)
        if action is None:
            return TaskResult.failure(request.task, request.own_name, f"I understood the test but not the action: {why}.")
    quantifier = "all" if re.search(r"\b(?:all|every|each)\b", condition_text[:start].lower()) and group_members else "any"
    content = {
        "entity": entity, "attribute": attribute, "operator": operator.name, "threshold": threshold,
        "aggregate": aggregate, "window_seconds": window.total_seconds() if window else 0,
        "declared_by": request.own_name, "quantifier": quantifier,
    }
    if action:
        content["action"] = action
    declared, reason = _tool_json(request, AUTOMATION_TOOL, "declare", content)
    if declared is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't set that up: {reason}.")
    lines = [*notes, f"Condition set: {declared['text']}."]
    if action:
        lines.append("When it happens I'll propose the action and wait for your yes - I won't do it on my own.")
    else:
        lines.append("I'll tell you when it becomes true.")
    if declared.get("fired"):
        fired = declared["fired"]
        lines.append(f"It is already true now: {fired['detail']}.")
    return TaskResult.success(
        request.task, request.own_name, " ".join(lines),
        payload={"handled_by": "condition_watch", "condition": declared["condition"], "fired": declared.get("fired")},
    )


def _manage_conditions(request: Any, text: str) -> TaskResult:
    listed, reason = _tool_json(request, AUTOMATION_TOOL, "conditions", {})
    if listed is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't reach the conditions: {reason}.")
    conditions = listed["conditions"]
    if re.search(r"\b(?:stop|cancel|remove|delete|drop|quit)\b", text, re.IGNORECASE):
        targets = [c for c in conditions if names_in(text, c["entity"]) or names_in(text, c["condition_id"])]
        if not targets:
            return TaskResult.failure(request.task, request.own_name, "I don't have a condition about that.")
        removed = []
        for condition in targets:
            outcome, _ = _tool_json(request, AUTOMATION_TOOL, "remove", {"condition_id": condition["condition_id"]})
            if outcome and outcome.get("removed"):
                removed.append(condition["text"])
        return TaskResult.success(request.task, request.own_name, "Removed: " + "; ".join(removed) + ".",
                                  payload={"handled_by": "condition_watch", "removed": removed})
    if not conditions:
        return TaskResult.success(request.task, request.own_name, "No conditions are set.",
                                  payload={"handled_by": "condition_watch", "conditions": []})
    lines = ["Conditions I'm watching for:"]
    for condition in conditions:
        state = condition.get("state") or {}
        now = "true now" if state.get("truth") else "not met" if "truth" in state else "not yet checked"
        lines.append(f"  - {condition['text']} ({'paused' if not condition['enabled'] else now})")
    return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                              payload={"handled_by": "condition_watch", "conditions": [c["condition_id"] for c in conditions]})


def ecosystem_events_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    ecosystem = bound_ecosystem()
    if ecosystem is None:
        return False
    # GM-06: "a dashboard with ... any alerts" asks for a view that shows them.
    if live_view_intent(task, participants):
        return False
    return bool(_EVENTS_ASK.search(task.description)) and bool(
        re.search(r"\b(?:alerts?|conditions?|triggered|fired|went off|events?)\b", task.description, re.IGNORECASE)
    )


def ecosystem_events(request: Any) -> TaskResult:
    events, reason = _tool_json(request, AUTOMATION_TOOL, "events", {"limit": 10})
    if events is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't read the events: {reason}.")
    if not events["events"]:
        return TaskResult.success(request.task, request.own_name, "Nothing has fired.",
                                  payload={"handled_by": "ecosystem_events", "events": []})
    lines = ["Recent events:"] + [f"  - {e['text']}" for e in events["events"]]
    pending = [e for e in events["events"] if e["status"] in ("proposed",)]
    if pending:
        lines.append("A proposed action waits for your approval ('events approve <id>' in the Control Center).")
    return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                              payload={"handled_by": "ecosystem_events", "events": [e["event_id"] for e in events["events"]]})


# =============================================================================
# GM-13 - sensitivity rules
# =============================================================================

SENSITIVITY_TOOL = "sensitivity"
_LEVEL_WORD = r"(?P<level>sensitive|private|personal|restricted|confidential|secret)"
_TREAT_AS = re.compile(
    r"\b(?:treat|mark|consider|handle|regard|keep)\s+(?:anything|everything|all|any\s+\w+|readings?|data|information|records?|notes?)?\s*"
    r"(?:(?:about|mentioning|to do with|involving|regarding|on|concerning)\s+(?P<word>.+?)|(?:from|reported by|coming from)\s+(?P<source>.+?))"
    r"\s+as\s+" + _LEVEL_WORD + r"\b",
    re.IGNORECASE,
)
_STOP_TREATING = re.compile(
    r"\b(?:stop|no longer)\s+(?:treating|marking|considering)\s+(?P<match>.+?)\s+as\s+" + _LEVEL_WORD, re.IGNORECASE)
_WHAT_SENSITIVE = re.compile(
    r"\bwhat\b.{0,25}\b(?:treat|mark|consider|keep)\b.{0,20}\b(?:sensitive|private|restricted|confidential)\b"
    r"|\bsensitivity rules\b", re.IGNORECASE)
_RETENTION = re.compile(
    r"\b(?:forget|delete|purge|drop)\s+(?:all\s+)?(?:my\s+)?(?P<level>sensitive|private|personal|restricted|confidential)\s+"
    r"(?:things|information|records|notes|data|stuff)\s+after\s+(?P<days>\d+)\s+days?\b",
    re.IGNORECASE,
)


def _level_from(word: str) -> str:
    word = word.lower()
    return {"private": "personal", "confidential": "sensitive", "secret": "restricted"}.get(word, word)


def sensitivity_rules_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    text = task.description
    return bool(_TREAT_AS.search(text) or _STOP_TREATING.search(text) or _WHAT_SENSITIVE.search(text)
                or _RETENTION.search(text))


def sensitivity_rules(request: Any) -> TaskResult:
    text = request.task.description
    match = _RETENTION.search(text)
    if match:
        level, days = _level_from(match.group("level")), int(match.group("days"))
        done, reason = _tool_json(request, SENSITIVITY_TOOL, "retention", {"level": level, "days": days})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't set that: {reason}.")
        return TaskResult.success(
            request.task, request.own_name,
            f"From now on, anything {level} is forgotten after {days} day(s) - records and readings alike.",
            payload={"handled_by": "sensitivity_rules", "retention": done["retention"]},
        )
    match = _STOP_TREATING.search(text)
    if match:
        target = " ".join(match.group("match").strip(" '\"").split()).lower()
        target = re.sub(r"^(?:anything|everything|all)\s+(?:about|mentioning|from)\s+", "", target)
        done, reason = _tool_json(request, SENSITIVITY_TOOL, "remove", {"match": target})
        if done is None or not done.get("removed"):
            return TaskResult.failure(request.task, request.own_name, f"I don't have a rule about '{target}'.")
        return TaskResult.success(request.task, request.own_name, f"Done - '{target}' is no longer treated specially.",
                                  payload={"handled_by": "sensitivity_rules", "removed": target})
    match = _TREAT_AS.search(text)
    if match:
        level = _level_from(match.group("level"))
        kind, what = ("source", match.group("source")) if match.group("source") else ("word", match.group("word"))
        what = " ".join(what.strip(" '\".,").split())
        what = re.sub(r"^(?:the|my|our)\s+", "", what, flags=re.IGNORECASE)
        if kind == "source":
            names = mentioned(what, _connection_names())
            if names:
                what = names[0]
        done, reason = _tool_json(request, SENSITIVITY_TOOL, "declare",
                                  {"kind": kind, "match": what, "level": level, "declared_by": request.own_name})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't record that rule: {reason}.")
        return TaskResult.success(
            request.task, request.own_name,
            f"Understood: {done['text']}. From now on I keep it with me, never pass it to another agent, and never "
            "send it to a cloud model unless you allow that in the Control Center.",
            payload={"handled_by": "sensitivity_rules", "rule": done["rule"]},
        )
    rules, reason = _tool_json(request, SENSITIVITY_TOOL, "rules", {})
    if rules is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't read the rules: {reason}.")
    if not rules["rules"]:
        lines = ["Nothing is marked sensitive by a rule yet - only what you tell me in the moment "
                 "(\"remember privately ...\", \"this is confidential ...\")."]
    else:
        lines = ["What I treat carefully:"] + [f"  - {r['text']}" for r in rules["rules"]]
    if rules["retention"]:
        lines.append("Kept for: " + ", ".join(f"{level} {days} day(s)" for level, days in rules["retention"].items()))
    lines.append(f"A cloud model may receive up to: {rules['cloud_ceiling']}.")
    return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                              payload={"handled_by": "sensitivity_rules", "rules": len(rules["rules"])})


# =============================================================================
# GM-15 - groups across connections
# =============================================================================

GROUPS_TOOL = "groups"

_GROUP_WORD = re.compile(r"\bgroups?\b", re.IGNORECASE)
_GROUP_LIST = re.compile(
    r"\b(?:my|our)\s+groups\b|\bgroups\s+(?:do\s+(?:i|we)\s+have|are\s+(?:there|declared|set\s+up|defined))\b|"
    r"\blist\s+(?:the\s+|all\s+)?groups\b",
    re.IGNORECASE,
)
_GROUP_DECLARE = re.compile(
    r"\b(?:make|create|declare|define|start|set\s+up|form)\s+(?:a\s+|an\s+|the\s+)?(?:new\s+)?group\b|"
    r"^\s*(?:please\s+)?group\s+(?!called\b|named\b)\w|\bin(?:to)?\s+a\s+(?:new\s+)?group\b|"
    r"\b(?:add|put|include)\b.+\b(?:to|into|in)\s+(?:the\s+)?(?:[\w' -]+?\s+group\b|group\s+\w)",
    re.IGNORECASE,
)
_GROUP_REMOVE_MEMBER = re.compile(r"\b(?:remove|take|drop)\b.+\b(?:from|out\s+of)\b", re.IGNORECASE)
_GROUP_DELETE = re.compile(r"\b(?:delete|dissolve|ungroup|remove|forget)\s+(?:the\s+)?(?:[\w' -]+?\s+)?group\b", re.IGNORECASE)
_GROUP_STATE = re.compile(
    r"\bhow\s+(?:is|are)\b|\bhow's\b|\bstatus\b|\bstate\b|\bdoing\b|\bwhat(?:'s|\s+is)\s+(?:happening|going\s+on)\b|"
    r"\baverage\b|\bmean\b|\bhighest\b|\blowest\b|\bwarmest\b|\bcoldest\b|\breadings?\b|\bwho(?:'s|\s+is)\s+in\b|"
    r"\bwhat(?:'s|\s+is)\s+in\b|\bmembers?\b",
    re.IGNORECASE,
)
_GROUP_ACT = re.compile(
    r"\b(?:turn|switch|set|open|close|lock|unlock|start|stop|pause|resume|dim|raise|lower|arm|disarm|run|shut|"
    r"power|reset|restart|mute|unmute)\b",
    re.IGNORECASE,
)
_EVERYTHING = re.compile(r"\b(?:everything|all|every|each|whole)\b", re.IGNORECASE)
_GROUP_NAME_PATTERNS = (
    re.compile(r"\bgroup\s+(?:called|named)\s+[\"']?(?P<n>[^\"',.;!?]+?)[\"']?"
               r"(?=\s+(?:with|containing|of|that|which|made)\b|[,.;!?]|$)", re.IGNORECASE),
    re.compile(r"\b(?:to|into|in|from|of|out\s+of)\s+the\s+(?P<n>[\w' -]+?)\s+group\b", re.IGNORECASE),
    re.compile(r"\b(?:to|into|in|from)\s+group\s+[\"']?(?P<n>[^\"',.;!?]+?)[\"']?\s*[.!?]?$", re.IGNORECASE),
    re.compile(r"\b(?:together\s+)?(?:as|into)\s+(?:the\s+|a\s+)?[\"']?(?P<n>[^\"',.;!?]+?)[\"']?(?:\s+group)?\s*[.!?]?$",
               re.IGNORECASE),
    re.compile(r"\b(?:delete|dissolve|ungroup|remove|forget)\s+(?:the\s+)?(?P<n>[\w' -]+?)\s+group\b", re.IGNORECASE),
)


def _group_name_in(text: str) -> "tuple[str | None, tuple[int, int] | None]":
    """The group a request names: an existing group mentioned by name, or a
    name the request gives one ("a group called ...", "the ... group", "as ...")."""
    existing = mentioned(text, _group_names())
    for pattern in _GROUP_NAME_PATTERNS:
        match = pattern.search(text)
        if match:
            name = re.sub(r"^(?:the|a|an|my|our)\s+", "", " ".join(match.group("n").split()), flags=re.IGNORECASE)
            name = re.sub(r"\s+group$", "", name, flags=re.IGNORECASE)
            if name and name.lower() not in ("a", "the", "new", "group"):
                known = mentioned(name, _group_names())
                return (known[0] if known and _compact(known[0]) == _compact(name) else name), match.span("n")
    if existing:
        return existing[0], None
    return None, None


def _members_in(text: str) -> "list[str]":
    """Every connection, observed entity and group ``text`` names, longest
    first and each span once - so "hive sensor b" never also yields
    "hive sensor"."""
    names = sorted(set(_connection_names()) | set(_observed_names()) | set(_group_names()),
                   key=lambda n: -len(_compact(n)))
    remaining = " ".join(_words(text))
    found: list[str] = []
    for name in names:
        if names_in(remaining, name):
            found.append(name)
            spoken = " ".join(_words(name))
            remaining = remaining.replace(spoken, " ") if spoken in remaining else remaining
    return found


def entity_groups_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    """Declaring, reshaping, listing, reading or acting on a group of things
    across connections - by the word "group" in a declaring/managing shape,
    or by an existing group's name with a state or all-members action shape."""
    text = task.description
    named = mentioned(text, _group_names())
    if _GROUP_WORD.search(text):
        if _GROUP_LIST.search(text) or _GROUP_DECLARE.search(text) or _GROUP_DELETE.search(text):
            return True
        if named and (_GROUP_REMOVE_MEMBER.search(text) or _GROUP_STATE.search(text) or _GROUP_ACT.search(text)):
            return True
        return False
    return bool(named and (_GROUP_STATE.search(text) or (_GROUP_ACT.search(text) and _EVERYTHING.search(text))))


def _group_line(group: dict) -> str:
    missing = f" - not found now: {', '.join(m['name'] for m in group['missing'])}" if group.get("missing") else ""
    return f"{group['text']}{missing}"


def entity_groups(request: Any) -> TaskResult:
    text = request.task.description
    if _GROUP_LIST.search(text) and not mentioned(text, _group_names()):
        listed, reason = _tool_json(request, GROUPS_TOOL, "groups", {})
        if listed is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't read the groups: {reason}.")
        if not listed["groups"]:
            return TaskResult.success(request.task, request.own_name,
                                      "There are no groups yet. Say e.g. \"group the <a> and the <b> as <name>\".",
                                      payload={"handled_by": "entity_groups", "groups": 0})
        return TaskResult.success(request.task, request.own_name,
                                  "Your groups:\n" + "\n".join(f"  - {_group_line(g)}" for g in listed["groups"]),
                                  payload={"handled_by": "entity_groups", "groups": len(listed["groups"])})

    name, span = _group_name_in(text)
    if name is None:
        return TaskResult.failure(request.task, request.own_name, "Which group? Name it (\"the <name> group\").")
    rest = text if span is None else text[: span[0]] + " " + text[span[1]:]
    exists = name in _group_names()

    if _GROUP_DELETE.search(text) and not _members_in(rest):
        done, reason = _tool_json(request, GROUPS_TOOL, "remove", {"name": name})
        if done is None or not done.get("removed"):
            return TaskResult.failure(request.task, request.own_name, f"There is no group called '{name}'.")
        return TaskResult.success(request.task, request.own_name,
                                  f"Removed the group '{name}'. Its members are untouched.",
                                  payload={"handled_by": "entity_groups", "removed": name})

    if exists and _GROUP_REMOVE_MEMBER.search(text):
        members = [m for m in _members_in(rest) if _compact(m) != _compact(name)]
        if not members:
            return TaskResult.failure(request.task, request.own_name, f"What should I take out of '{name}'?")
        done, reason = _tool_json(request, GROUPS_TOOL, "remove_members", {"name": name, "names": members})
        if done is None or not done.get("group"):
            return TaskResult.failure(request.task, request.own_name, f"I couldn't change '{name}': {reason}.")
        return TaskResult.success(request.task, request.own_name,
                                  f"Group updated: {_group_line(done['group'])}.",
                                  payload={"handled_by": "entity_groups", "group": done["group"]["name"]})

    if _GROUP_DECLARE.search(text):
        members = [m for m in _members_in(rest) if _compact(m) != _compact(name)]
        if not members:
            known = ", ".join(sorted(set(_connection_names()) | set(_observed_names()))) or "nothing yet"
            return TaskResult.failure(
                request.task, request.own_name,
                f"I couldn't tell which things belong in '{name}'. I know: {known}.",
            )
        operation = "add" if exists else "declare"
        done, reason = _tool_json(request, GROUPS_TOOL, operation,
                                  {"name": name, "members": members, "declared_by": request.own_name})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't set up '{name}': {reason}.")
        group = done["group"]
        verb = "Group updated" if exists else "Group set"
        return TaskResult.success(
            request.task, request.own_name,
            f"{verb}: {_group_line(group)}. Ask how it is doing, set a condition on it, or act on all of it "
            "(I'll list every step and ask first).",
            payload={"handled_by": "entity_groups", "group": group["name"],
                     "members": [m["name"] for m in group["members"]]},
        )

    if not exists:
        return TaskResult.failure(request.task, request.own_name, f"There is no group called '{name}'.")

    if _GROUP_ACT.search(rest) and not _GROUP_STATE.search(rest):
        return _group_action(request, name, rest)
    return _group_state(request, name, text)


def _group_state(request: Any, name: str, text: str) -> TaskResult:
    from src.services.observations.store import parse_window

    window = parse_window(text)
    content: dict = {"name": name}
    if window is not None:
        content["window_seconds"] = window.total_seconds()
    state, reason = _tool_json(request, GROUPS_TOOL, "state", content)
    if state is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't read '{name}': {reason}.")
    group = state["group"]
    lines = [f"{group['name']} ({len(state['members'])} member(s)):"]
    for member in state["members"]:
        if not member["observed"]:
            lines.append(f"  {member['entity']}: nothing observed yet - watch it to keep its readings")
            continue
        parts = []
        for attribute, row in member["latest"].items():
            unit = f" {row['unit']}" if row.get("unit") else ""
            summary = (member.get("summary") or {}).get(attribute)
            if summary and summary.get("mean") is not None:
                parts.append(f"{attribute} mean {summary['mean']}{unit} (last {row['value']}{unit})")
            else:
                parts.append(f"{attribute} {row['value']}{unit}")
        lines.append(f"  {member['entity']}: " + ", ".join(parts))
    if state["aggregates"]:
        lines.append("Across the group:")
        for attribute, agg in state["aggregates"].items():
            lines.append(f"  {attribute}: mean {agg['mean']}, lowest {agg['min']} ({agg['lowest']}), "
                         f"highest {agg['max']} ({agg['highest']}) over {agg['members']} members")
    if group.get("missing"):
        lines.append("Not found now: " + ", ".join(m["name"] for m in group["missing"]))
    return TaskResult.success(
        request.task, request.own_name, "\n".join(lines),
        payload={"handled_by": "entity_groups", "group": group["name"], "aggregates": state["aggregates"],
                 "members": [m["entity"] for m in state["members"]]},
    )


def _group_action(request: Any, name: str, clause: str) -> TaskResult:
    """One step per member connection that offers what ``clause`` asks,
    every step listed in one confirmation - nothing runs until "yes"."""
    from src.manager.activity_session import PendingConfirmation

    resolved, reason = _tool_json(request, GROUPS_TOOL, "resolve", {"name": name})
    if resolved is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't read '{name}': {reason}.")
    connections = request.connections
    steps, skipped = [], []
    for member in resolved["group"]["resolved"]:
        if member["kind"] != "connection":
            continue
        connection = connections.get(member["name"]) if connections is not None else None
        if connection is None or connection.name != member["name"]:
            skipped.append(f"{member['name']} (not a connection I have now)")
            continue
        step, why = _operation_on(connection, clause)
        if step is None:
            skipped.append(f"{member['name']} ({why})")
            continue
        steps.append(step)
    if not steps:
        detail = "; ".join(skipped) or "it has no connection members to act on"
        return TaskResult.failure(request.task, request.own_name, f"Nothing in '{name}' can do that: {detail}.")
    if request.activity_sessions is None:
        return TaskResult.failure(request.task, request.own_name,
                                  "I can't confirm actions in this context, so I won't act on the group without asking.")
    listed = "\n".join(
        f"  {i}. '{s['operation']}' on '{s['connection']}'"
        + (f" with {', '.join(f'{k}={v}' for k, v in s['params'].items())}" if s["params"] else "")
        for i, s in enumerate(steps, 1)
    )
    skipped_text = f"\nNot included: {'; '.join(skipped)}." if skipped else ""
    description = (f"For the group '{name}' I would do {len(steps)} thing(s) on the real services:\n{listed}"
                   f"{skipped_text}\nProceed with all of them? (yes/no)")
    request.activity_sessions.raise_confirmation(
        request.own_name,
        PendingConfirmation(operation=f"act on the group '{name}'", description=description, group=name,
                            steps=tuple({"connection": s["connection"], "operation": s["operation"],
                                         "params": {k: str(v) for k, v in s["params"].items()}} for s in steps)),
    )
    return TaskResult.success(request.task, request.own_name, description,
                              payload={"handled_by": "entity_groups", "group": name, "awaiting": "confirmation",
                                       "steps": steps, "skipped": skipped})


# =============================================================================
# GM-09 - series analysis techniques
# =============================================================================

_NOT_NOW = re.compile(r"^\s*(?:please\s+)?(?:tell|warn|alert|notify|let)\s+(?:me|us)\b.*\b(?:when|if|whenever)\b",
                      re.IGNORECASE)


def _series_technique_in(text: str):
    from src.services.observations.techniques import current_techniques, technique_for_request

    try:
        return technique_for_request(text, current_techniques())
    except Exception:  # noqa: BLE001 - a claim never fails the request
        return None


def series_analysis_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    """A technique's own phrase ("peaks", "anything unusual", "a daily
    rhythm", "correlated with") about something that has really been
    observed - never a future condition ("tell me when ..." is GM-02's)."""
    text = task.description
    if _NOT_NOW.search(text):
        return False
    return _series_technique_in(text) is not None and bool(mentioned(text, _observed_names()))


def _numeric_attributes(request: Any, entity: str) -> "list[str]":
    from src.services.observations.store import is_number

    latest, _ = _tool_json(request, OBSERVATION_TOOL, "latest", {"entity": entity})
    return [a for a, row in ((latest or {}).get("latest") or {}).items() if is_number(row.get("value"))]


def _when(iso: str) -> str:
    return iso[:16].replace("T", " ")


def series_analysis(request: Any) -> TaskResult:
    from src.services.observations.store import parse_window

    text = request.task.description
    technique = _series_technique_in(text)
    if technique is None:
        return TaskResult.failure(request.task, request.own_name, "I couldn't tell which kind of analysis you mean.")
    entities = mentioned(text, _observed_names())
    pairs: list[tuple[str, str]] = []
    for entity in entities:
        numeric = _numeric_attributes(request, entity)
        chosen = attributes_mentioned(text, numeric, entity=entity) or (numeric if len(numeric) == 1 else [])
        if technique.inputs == 2 and len(entities) == 1:
            pairs.extend((entity, a) for a in chosen[:2])
        elif chosen:
            pairs.append((entity, chosen[0]))
        elif numeric:
            return TaskResult.failure(request.task, request.own_name,
                                      f"Which reading of '{entity}'? It reports: {', '.join(numeric)}.")
        if len(pairs) >= technique.inputs:
            break
    if len(pairs) < technique.inputs:
        need = "two readings to relate" if technique.inputs == 2 else "a reading made of numbers"
        return TaskResult.failure(request.task, request.own_name,
                                  f"{technique.label} needs {need}, and I couldn't find that in what you named.")
    content: dict = {"technique": technique.technique_id, "entity": pairs[0][0], "attribute": pairs[0][1]}
    if technique.inputs == 2:
        content.update(with_entity=pairs[1][0], with_attribute=pairs[1][1])
    window = parse_window(text)
    if window is not None:
        content["window_seconds"] = window.total_seconds()
    done, reason = _tool_json(request, OBSERVATION_TOOL, "analyze", content)
    if done is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't analyse that: {reason}.")
    result = done["result"]
    described = " and ".join(f"{i['entity']} {i['attribute'].replace('_', ' ')} ({i['readings']} readings)"
                             for i in done["inputs"])
    lines = [f"{result['label']} - {described}: {result['detail']}."]
    for finding in sorted(result["findings"], key=lambda f: f["at"])[:12]:
        extra = f" (from {finding['from']:.4g} to {finding['to']:.4g})" if "from" in finding else ""
        lines.append(f"  {_when(finding['at'])} UTC: {finding['what']} - {finding['value']:.4g}{extra}")
    if len(result["findings"]) > 12:
        lines.append(f"  ... and {len(result['findings']) - 12} more")
    return TaskResult.success(
        request.task, request.own_name, "\n".join(lines),
        payload={"handled_by": "series_analysis", "technique": result["technique"], "numbers": result["numbers"],
                 "found": len(result["findings"]), "inputs": done["inputs"]},
    )


# =============================================================================
# GM-06 - live data-bound views
# =============================================================================

LIVE_VIEW_TOOL = "live_view"
_VIEW_NOUN = re.compile(
    r"\b(?:dashboards?|live\s+views?|status\s+boards?|monitoring\s+(?:screens?|panels?|pages?|views?)|"
    r"control\s+panels?|live\s+panels?|operations?\s+(?:screens?|views?|interfaces?)|live\s+display)\b",
    re.IGNORECASE,
)
_VIEW_MAKE = re.compile(r"\b(?:make|create|build|set\s+up|put\s+together|give\s+me|i\s+want|i'd\s+like|show\s+me)\b",
                        re.IGNORECASE)
_VIEW_ADD = re.compile(r"\b(?:add|put|include)\b.+\b(?:to|on|onto|in)\b", re.IGNORECASE)
_VIEW_TAKE = re.compile(r"\b(?:remove|take|drop)\b.+\b(?:from|off|out\s+of)\b", re.IGNORECASE)
_VIEW_DELETE = re.compile(r"\b(?:delete|remove|get\s+rid\s+of)\s+(?:the\s+|my\s+)?(?:[\w' -]+?\s+)?(?:dashboard|live\s+view)\b",
                          re.IGNORECASE)
_VIEW_LIST = re.compile(r"\b(?:my|our|which|what|list)\b.*\b(?:dashboards|live\s+views)\b", re.IGNORECASE)
_VIEW_EVENTS = re.compile(r"\b(?:alerts?|events?|what\s+fired|warnings?|notifications?)\b", re.IGNORECASE)
_VIEW_TITLE = re.compile(r"\b(?:called|named|titled)\s+[\"']?(?P<t>[^\"',.;!?]+?)[\"']?(?=\s+(?:with|showing|for|of|that)\b|[,.;!?]|$)",
                         re.IGNORECASE)


def _view_names() -> "list[str]":
    ecosystem = bound_ecosystem()
    if ecosystem is None:
        return []
    try:
        return [v.title for v in ecosystem.views.all()] + [v.view_id for v in ecosystem.views.all()]
    except Exception:  # noqa: BLE001
        return []


def _bound_subjects(text: str) -> "list[str]":
    return mentioned(text, sorted(set(_observed_names()) | set(_group_names())))


def live_view_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    """A dashboard / live view named in a making, changing, listing or
    removing shape - bound to things that are really observed (a view of
    nothing observed is ordinary document work, not this)."""
    text = task.description
    if not _VIEW_NOUN.search(text):
        return False
    if _VIEW_LIST.search(text) or _VIEW_DELETE.search(text):
        return True
    if mentioned(text, _view_names()) and (_VIEW_ADD.search(text) or _VIEW_TAKE.search(text)):
        return True
    return bool(_VIEW_MAKE.search(text) and (_bound_subjects(text) or _VIEW_EVENTS.search(text)))


def _widgets_for(request: Any, text: str) -> "tuple[list[dict], list[str]]":
    """The widgets a request names: each observed reading as its history
    (and, when a series technique is named, through it), each group whole,
    what a camera watch sees, and the events conditions raised."""
    from src.services.observations.store import parse_window

    window = parse_window(text)
    seconds = window.total_seconds() if window else 86400
    technique = _series_technique_in(text)
    shaped = technique.technique_id if technique is not None and technique.inputs == 1 else ""
    widgets: list[dict] = []
    notes: list[str] = []
    ecosystem = bound_ecosystem()
    from src.services.authority.initiator import may_see

    watched_entities = ({w.entity: w for w in ecosystem.watches.all() if may_see(w.initiator)}
                        if ecosystem is not None else {})
    for name in _bound_subjects(text):
        if name in _group_names():
            widgets.append({"kind": "group", "group": name})
            continue
        watch = watched_entities.get(name)
        if watch is not None and watch.frames_to:
            widgets.append({"kind": "look", "watch": watch.watch_id})
        numeric = _numeric_attributes(request, name)
        chosen = attributes_mentioned(text, numeric, entity=name) or numeric[:4]
        if not chosen and not (watch is not None and watch.frames_to):
            notes.append(f"'{name}' has no numeric readings yet")
        for attribute in chosen:
            widget = {"kind": "series", "entity": name, "attribute": attribute, "window_seconds": seconds}
            if shaped:
                widget["technique"] = shaped
            widgets.append(widget)
    if _VIEW_EVENTS.search(text):
        widgets.append({"kind": "events", "limit": 8})
    return widgets, notes


def live_view(request: Any) -> TaskResult:
    text = request.task.description
    if _VIEW_LIST.search(text) and not mentioned(text, _view_names()):
        listed, reason = _tool_json(request, LIVE_VIEW_TOOL, "views", {})
        if listed is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't read the views: {reason}.")
        if not listed["views"]:
            return TaskResult.success(request.task, request.own_name,
                                      "There are no live views yet - ask for one, e.g. \"make me a dashboard of ...\".",
                                      payload={"handled_by": "live_view", "views": 0})
        lines = ["Your live views:"] + [f"  - {v['text']} (open: {v['path']})" for v in listed["views"]]
        return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                                  payload={"handled_by": "live_view", "views": len(listed["views"])})
    named = mentioned(text, _view_names())
    if named and _VIEW_DELETE.search(text) and not _VIEW_TAKE.search(text.replace(named[0], "")):
        done, reason = _tool_json(request, LIVE_VIEW_TOOL, "remove", {"view": named[0]})
        if done is None or not done.get("removed"):
            return TaskResult.failure(request.task, request.own_name, f"I couldn't remove '{named[0]}': {reason}.")
        return TaskResult.success(request.task, request.own_name, f"Removed the live view '{named[0]}'.",
                                  payload={"handled_by": "live_view", "removed": named[0]})
    if named and _VIEW_TAKE.search(text):
        rest = re.sub(re.escape(named[0]), " ", text, flags=re.IGNORECASE)
        labels = _bound_subjects(rest)
        if not labels:
            return TaskResult.failure(request.task, request.own_name, f"What should I take off '{named[0]}'?")
        done, reason = _tool_json(request, LIVE_VIEW_TOOL, "remove_widgets", {"view": named[0], "labels": labels})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't change '{named[0]}': {reason}.")
        return TaskResult.success(request.task, request.own_name, f"Updated: {done['text']}.",
                                  payload={"handled_by": "live_view", "view": done["view"]["view_id"]})
    rest = re.sub(re.escape(named[0]), " ", text, flags=re.IGNORECASE) if named else text
    widgets, notes = _widgets_for(request, rest)
    if not widgets:
        known = ", ".join(sorted(set(_observed_names()) | set(_group_names()))) or "nothing yet"
        return TaskResult.failure(request.task, request.own_name,
                                  f"I couldn't tell what the view should show. What is observed: {known}.")
    if named and _VIEW_ADD.search(text):
        done, reason = _tool_json(request, LIVE_VIEW_TOOL, "add", {"view": named[0], "widgets": widgets})
        verb = "Updated"
    else:
        match = _VIEW_TITLE.search(text)
        title = match.group("t").strip() if match else "Live view: " + ", ".join(_bound_subjects(text) or ["events"])
        done, reason = _tool_json(request, LIVE_VIEW_TOOL, "declare",
                                  {"title": title[:80], "widgets": widgets, "declared_by": request.own_name})
        verb = "Live view ready"
    if done is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't set up the view: {reason}.")
    view = done["view"]
    lines = [f"{verb}: {done['text']}.",
             f"Open it at live/{view['view_id']} - it redraws itself every {view['refresh_seconds']}s as readings arrive. "
             f"To keep it in a workspace, add the panel live:{view['view_id']} to that workspace in the Control Center."]
    lines += [f"Note: {n}." for n in notes]
    return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                              payload={"handled_by": "live_view", "view": view["view_id"],
                                       "widgets": [w["kind"] for w in view["widgets"]]})


# =============================================================================
# GM-05 - the spatial model
# =============================================================================
#
# Where an observed thing is, how far it went and how fast, how far apart two
# things are, what is inside a declared zone, declaring and removing zones, and
# reconstructing a depth-bearing capture into a measured 3D model - all through
# the governed spatial tool over ``EcosystemState.spatial``. Recognised by the
# shape of a spatial ask about something that has really been positioned, or a
# zone that has really been declared; never by what the thing is.

SPATIAL_TOOL = "spatial"

_WHERE = re.compile(r"\bwhere(?:'s|\s+(?:is|are|was|were|did|does|has|have))\b|\b(?:position|location)\s+of\b|"
                    r"\bwhich\s+zone\b", re.IGNORECASE)
_TRAVEL = re.compile(
    r"\bhow\s+(?:far|much\s+ground)\s+(?:did|has|have|had|does)\b.*\b(?:travel|move|go|gone|walk|run|drive|"
    r"driven|fl[oy]w?n?|cover|wander|roam)\w*|\bhow\s+fast\b|\b(?:top|average|mean|max(?:imum)?)\s+speed\b|"
    r"\bdistance\s+(?:travel+ed|covered|moved)\b",
    re.IGNORECASE,
)
_APART = re.compile(r"\bhow\s+far\s+(?:apart|away|is|are|was|were|from)\b|\bdistance\s+(?:between|from)\b|"
                    r"\bhow\s+close\s+(?:is|are|was|were)\b", re.IGNORECASE)
_IN_ZONE = re.compile(r"\b(?:how\s+many|who|what|which|anything|anyone|anybody|something|is\s+there|are\s+there)\b"
                      r".*\b(?:in|inside|within)\b", re.IGNORECASE)
_ZONE_WORD = re.compile(r"\bzones?\b", re.IGNORECASE)
_NOT_A_PLACE_ZONE = re.compile(r"\b(?:time|comfort|danger|friend|end|twilight|war)\s*zones?\b", re.IGNORECASE)
_ZONE_DECLARE = re.compile(r"\b(?:mark|draw|declare|define|set\s+up|create|add|make)\b.*\bzone\b", re.IGNORECASE)
_ZONE_REMOVE = re.compile(r"\b(?:remove|delete|forget|drop|get\s+rid\s+of)\s+(?:the\s+)?(?:[\w' -]+?\s+)?zone\b",
                          re.IGNORECASE)
_ZONE_LIST = re.compile(r"\b(?:what|which|list|my|our|show)\b.*\bzones\b", re.IGNORECASE)
_ZONE_NAME = re.compile(r"\b(?:called|named)\s+[\"']?(?P<n>[^\"',.;!?()]+?)[\"']?(?=\s+(?:from|with|in|on|at|of|"
                        r"covering|between|around)\b|[,.;!?(]|$)", re.IGNORECASE)
_PAIR = r"\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)"
_RECTANGLE = re.compile(r"\bfrom\s+" + _PAIR + r"\s+to\s+" + _PAIR, re.IGNORECASE)
_CORNER = re.compile(_PAIR)
_FRAME = re.compile(r"\b(?:in|on)\s+the\s+(image|picture|ground|geo|map)\b(?:\s+frame)?|\b(lat(?:itude)?/lon(?:gitude)?)\b",
                    re.IGNORECASE)
_RECONSTRUCT = re.compile(
    r"\breconstruct\w*\b|\b(?:3d|three[- ]dimensional)\s+(?:model|surface|mesh|shape)\s+(?:from|out\s+of)\b|"
    r"\b(?:turn|make|build)\b.*\binto\s+(?:a\s+)?(?:3d|three[- ]dimensional)\b|"
    r"\bmeasure\b.*\b(?:raised|parts|bumps|features|heights?|depths?)\b.*\b(?:scan|height\s*map|depth)",
    re.IGNORECASE,
)
_CAPTURE_KIND = re.compile(r"\b(depth\s*(?:image|map|picture|capture|frame)?|height\s*(?:map|grid|field|profile)|"
                           r"heightmap|surface\s+scan|scan|profil\w*|stereo(?:\s+pair)?)\b", re.IGNORECASE)
_NUMBER_PARAMS = (
    ("fx", r"(?:focal\s+length|fx)"), ("baseline", r"baseline"), ("pitch", r"(?:pitch|spacing|cell\s+size)"),
    ("height_scale", r"height\s+scale"), ("depth_scale", r"depth\s+scale"), ("fov_degrees", r"(?:field\s+of\s+view|fov)"),
)
_UNIT_WORD = re.compile(r"\bin\s+(millimet(?:er|re)s|mm|centimet(?:er|re)s|cm|met(?:er|re)s|m|inch(?:es)?|in)\b",
                        re.IGNORECASE)


def _spatial_model():
    return getattr(bound_ecosystem(), "spatial", None)


def _positioned_names() -> "list[str]":
    ecosystem = bound_ecosystem()
    if ecosystem is None:
        return []
    try:
        return [entry["name"] for entry in ecosystem.observations.entities()
                if any(a in ("position", "ground_position", "geo_position", "zone") or a.endswith(".position")
                       for a in entry.get("attributes", ()))]
    except Exception:  # noqa: BLE001 - a claim never fails the request
        return []


def _zone_names() -> "list[str]":
    spatial = _spatial_model()
    if spatial is None:
        return []
    try:
        return [zone.name for zone in spatial.zones.all()]
    except Exception:  # noqa: BLE001
        return []


def _declares_zone(text: str) -> bool:
    return bool(_ZONE_DECLARE.search(text) and (_RECTANGLE.search(text) or len(_CORNER.findall(text)) >= 3))


def _asks_reconstruction(text: str) -> bool:
    return bool(_RECONSTRUCT.search(text) and _CAPTURE_KIND.search(text))


def spatial_model_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    """A spatial ask: where something positioned is, how far it went or how
    fast, how far apart two positioned things are, what is in a declared zone,
    declaring/removing/listing zones, or reconstructing a depth-bearing
    capture. Only ever about things the ecosystem really positions."""
    text = str(task.description or "")
    if _spatial_model() is None:
        return False
    if _asks_reconstruction(text):
        return True
    if _ZONE_WORD.search(text) and not _NOT_A_PLACE_ZONE.search(text):
        if _declares_zone(text):
            return True
        if _ZONE_REMOVE.search(text) and mentioned(text, _zone_names()):
            return True
        if _ZONE_LIST.search(text) and not mentioned(text, _zone_names()):
            return True
    zones = mentioned(text, _zone_names())
    if zones and (_IN_ZONE.search(text) or _WHERE.search(text)):
        return True
    positioned = mentioned(text, _positioned_names())
    if positioned and (_WHERE.search(text) or _TRAVEL.search(text)):
        return True
    return len(positioned) >= 2 and bool(_APART.search(text))


def _metres(value: "float | None") -> str:
    if value is None:
        return "unknown"
    return f"{value / 1000:.3g} km" if abs(value) >= 1000 else f"{value:.3g} m"


def _zone_from(text: str, request: Any) -> "tuple[dict | None, str]":
    named = _ZONE_NAME.search(text)
    name = " ".join(named.group("n").split()) if named else ""
    if not name:
        return None, "What should the zone be called? (\"... a zone called <name> from (x, y) to (x, y)\")"
    rectangle = _RECTANGLE.search(text)
    if rectangle:
        x1, y1, x2, y2 = (float(v) for v in rectangle.groups())
        polygon = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
    else:
        polygon = [[float(x), float(y)] for x, y in _CORNER.findall(text)]
    frame_match = _FRAME.search(text)
    word = (frame_match.group(1) or frame_match.group(2) or "").lower() if frame_match else ""
    frame = ("image" if word in ("image", "picture") else "geo" if word in ("geo", "map") or word.startswith("lat")
             else "ground")
    rest = text[named.end():] if named else text
    source = ""
    for candidate in mentioned(rest, _positioned_names() + _watch_names()):
        source = candidate
        break
    return {"name": name, "frame": frame, "polygon": polygon, "source": source, "declared_by": request.own_name}, ""


def _reconstruct(request: Any, text: str) -> TaskResult:
    from src.manager.knowledge import artifact_ids_in, resolve_shared_media_all

    kind_word = (_CAPTURE_KIND.search(text).group(1) or "").lower()
    kind = "stereo" if kind_word.startswith("stereo") else "depth" if kind_word.startswith("depth") else "height"
    found = resolve_shared_media_all(text, tools=request.tools, history=request.history,
                                     shared_files=request.shared_files, kinds=(), limit=4)
    named = artifact_ids_in([text])
    ids = [f.get("artifact_id", "") for f in found if f.get("artifact_id")]
    ids = [i for i in named if i in ids] + [i for i in ids if i not in named] if named else ids
    needed = 2 if kind == "stereo" else 1
    if len(ids) < needed:
        what = "the left and right pictures of the stereo pair" if kind == "stereo" else "the capture"
        return TaskResult.failure(request.task, request.own_name,
                                  f"Which capture? Share {what} in this conversation (or name it with 'artifact <id>') "
                                  "and I'll reconstruct it.")
    params: dict = {}
    for key, words in _NUMBER_PARAMS:
        match = re.search(words + r"\s*(?:of|=|is|:)?\s*(-?\d+(?:\.\d+)?)", text, re.IGNORECASE)
        if match:
            params[key] = float(match.group(1))
    unit = _UNIT_WORD.search(text)
    if unit:
        word = unit.group(1).lower()
        params["units"] = "mm" if word.startswith(("mm", "milli")) else "cm" if word.startswith(("cm", "centi")) \
            else "in" if word.startswith("in") else "m"
    if kind == "stereo" and ("fx" not in params or "baseline" not in params):
        return TaskResult.failure(request.task, request.own_name,
                                  "A stereo pair needs the focal length (in pixels) and the baseline between the two "
                                  "cameras - say e.g. \"focal length 700, baseline 0.12\". I won't guess them.")
    content = {"kind": kind, "artifact_id": ids[0], "params": params}
    if kind == "stereo":
        content["other_artifact_id"] = ids[1]
    result, reason = _tool_json(request, SPATIAL_TOOL, "reconstruct", content)
    if result is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't reconstruct it: {reason}.")
    lines = [result["text"], f"The measured surface is saved as 3D model artifact {result['model_artifact_id']} "
             f"({result['vertices']} points, {result['triangles']} triangles)."]
    return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                              payload={"handled_by": "spatial_model", "action": "reconstruct", "kind": result["kind"],
                                       "model_artifact_id": result["model_artifact_id"],
                                       "features": len(result.get("features") or ()),
                                       "measurements": result.get("measurements", {})})


def spatial_model(request: Any) -> TaskResult:
    from src.services.observations.store import parse_window

    text = request.task.description
    if not request.tools.permits(SPATIAL_TOOL):
        return TaskResult.failure(request.task, request.own_name,
                                  "The spatial model is not installed for me right now, so I can't place anything.")
    if _asks_reconstruction(text):
        return _reconstruct(request, text)
    zones = mentioned(text, _zone_names())
    if _ZONE_WORD.search(text) and _declares_zone(text):
        zone, problem = _zone_from(text, request)
        if zone is None:
            return TaskResult.failure(request.task, request.own_name, problem)
        done, reason = _tool_json(request, SPATIAL_TOOL, "zone", zone)
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't set that zone: {reason}.")
        return TaskResult.success(request.task, request.own_name,
                                  f"Zone set: {done['text']}. Anything positioned inside it is counted as it arrives, "
                                  f"so you can ask what is in '{zone['name']}' or set a condition on it.",
                                  payload={"handled_by": "spatial_model", "action": "zone", "zone": done["zone"]})
    if zones and _ZONE_REMOVE.search(text):
        done, reason = _tool_json(request, SPATIAL_TOOL, "remove_zone", {"name": zones[0]})
        if done is None or not done.get("removed"):
            return TaskResult.failure(request.task, request.own_name, f"I couldn't remove '{zones[0]}': {reason}.")
        return TaskResult.success(request.task, request.own_name, f"Removed the zone '{zones[0]}'.",
                                  payload={"handled_by": "spatial_model", "action": "remove_zone", "zone": zones[0]})
    if _ZONE_WORD.search(text) and _ZONE_LIST.search(text) and not zones:
        listed, reason = _tool_json(request, SPATIAL_TOOL, "zones", {})
        if listed is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't read the zones: {reason}.")
        calibrations, _ = _tool_json(request, SPATIAL_TOOL, "calibrations", {})
        lines = (["Zones:"] + [f"  - {z['text']}" for z in listed["zones"]]) if listed["zones"] else ["No zones are declared yet."]
        if calibrations and calibrations["calibrations"]:
            lines += ["Calibrated sources:"] + [f"  - {c['text']}" for c in calibrations["calibrations"]]
        return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                                  payload={"handled_by": "spatial_model", "action": "zones", "zones": len(listed["zones"])})
    if zones:
        state, reason = _tool_json(request, SPATIAL_TOOL, "zone_state", {"zone": zones[0]})
        if state is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't read '{zones[0]}': {reason}.")
        members = state["members"]
        if state["at"] is None:
            line = f"Nothing positioned has been placed against '{zones[0]}' yet."
        elif members:
            line = f"In '{zones[0]}' now: {len(members)} - {', '.join(members)}."
        else:
            line = f"Nothing is in '{zones[0]}' right now (last placed {state['at'][:16].replace('T', ' ')} UTC)."
        return TaskResult.success(request.task, request.own_name, line,
                                  payload={"handled_by": "spatial_model", "action": "zone_state", "zone": zones[0],
                                           "inside": len(members), "members": members})
    positioned = mentioned(text, _positioned_names())
    if len(positioned) >= 2 and _APART.search(text) and not _TRAVEL.search(text):
        a, b = positioned[0], positioned[1]
        result, reason = _tool_json(request, SPATIAL_TOOL, "distance", {"a": a, "b": b})
        if result is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't measure that: {reason}.")
        if result.get("distance_m") is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't say how far apart they are: {result['why']}.")
        return TaskResult.success(request.task, request.own_name,
                                  f"{a} and {b} are {_metres(result['distance_m'])} apart (latest positions).",
                                  payload={"handled_by": "spatial_model", "action": "distance", "a": a, "b": b,
                                           "distance_m": result["distance_m"]})
    entity = positioned[0]
    if _TRAVEL.search(text):
        window = parse_window(text)
        content = {"entity": entity, **({"window_seconds": window.total_seconds()} if window else {})}
        result, reason = _tool_json(request, SPATIAL_TOOL, "measure", content)
        if result is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't measure its path: {reason}.")
        if "travelled_m" not in result:
            return TaskResult.failure(request.task, request.own_name,
                                      f"I need at least two positions of {entity} to measure a path; I have {result.get('points', 0)}.")
        if result.get("uncalibrated"):
            unit = f" (in its own {result['frame']} units - its source isn't calibrated, so this is not metres)"
            distance = f"{result['travelled_m']:.4g}"
        else:
            unit, distance = "", _metres(result["travelled_m"])
        speed = result.get("mean_speed_mps")
        top = result.get("top_speed_mps")
        speeds = (f" Average speed {speed:.3g} m/s, top {top:.3g} m/s." if speed is not None and not result.get("uncalibrated")
                  else "")
        line = (f"{entity} covered {distance}{unit} over {result['duration_s'] / 60:.1f} minute(s), "
                f"{result['points']} positions; straight-line displacement "
                f"{_metres(result['displacement_m']) if not result.get('uncalibrated') else round(result['displacement_m'], 4)}.{speeds}")
        return TaskResult.success(request.task, request.own_name, line,
                                  payload={"handled_by": "spatial_model", "action": "measure", "entity": entity,
                                           "measure": result})
    where, reason = _tool_json(request, SPATIAL_TOOL, "where", {"entity": entity})
    if where is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't place {entity}: {reason}.")
    positions = where["positions"]
    if not positions:
        return TaskResult.failure(request.task, request.own_name, f"I have no position for {entity}.")
    parts = []
    for name in ("geo_position", "ground_position", "zone"):
        row = positions.get(name)
        if row is None:
            continue
        value = row["value"]
        if name == "geo_position":
            parts.append(f"at {value['lat']:.6f}, {value['lon']:.6f}")
        elif name == "ground_position":
            parts.append(f"{value['x']:.3g} m, {value['y']:.3g} m on its site's ground")
        else:
            parts.append(f"in zone '{value}'" if value != "none" else "in no declared zone")
    raw = [(n, r) for n, r in positions.items() if n not in ("geo_position", "ground_position", "zone")]
    if raw and not parts:
        name, row = raw[0]
        value = row["value"]
        if "lat" in value:
            # A geographic position is already a real place on the Earth.
            parts.append(f"at {value['lat']:.6f}, {value['lon']:.6f} (latitude, longitude)")
        else:
            parts.append(f"at {value.get('x')}, {value.get('y')} in its own frame"
                         + ("" if where["calibrated"] else " (its source isn't calibrated, so not in metres)"))
    at = max(r["at"] for r in positions.values())
    return TaskResult.success(request.task, request.own_name,
                              f"{entity} was last placed {'; '.join(parts)} (at {at[:16].replace('T', ' ')} UTC).",
                              payload={"handled_by": "spatial_model", "action": "where", "entity": entity,
                                       "positions": positions})


# =============================================================================
# GM-12 - the consented capture pipeline
# =============================================================================
#
# The owner's capture policy in their own words - what may be captured and
# understood on its own, pauses, retention, redaction - what the pipeline has
# understood, and summaries of a day. Recognised by the shape of a request
# about capture as a practice ("automatically transcribe my recordings",
# "pause capturing for an hour", "keep raw camera captures for 7 days",
# "redact <word>", "summarise my day"); never by what was said in a capture.
# A single recording started or stopped now stays with the recording
# capabilities.

CAPTURE_TOOL = "capture"

_CAPTURE_NOUN = r"(?:captur\w*|recordings?|transcri\w*)"
_CAPTURE_KIND_WORDS = (
    ("audio", r"\b(?:audio|voice|sound|microphone|mic|spoken|speech)\b"),
    ("screen", r"\bscreen\b"),
    ("camera", r"\b(?:camera|webcam|video)\b"),
    ("device", r"\b(?:device|devices|sensor|stream(?:s|ed)?)\b"),
)
_CAPTURE_AUTOMATIC = re.compile(
    r"\b(?:automatically|always|on\s+(?:its|their)\s+own|by\s+itself|continuously)\b.*\b(?:transcrib\w*|understand\w*|"
    r"process\w*|captur\w*|summari[sz]\w*)|\b(?:turn|switch|set)\s+on\s+(?:automatic|continuous)\s+captur\w*|"
    r"\bautomatic\s+captur\w*\s+(?:on|for)\b",
    re.IGNORECASE,
)
_CAPTURE_STOP_AUTOMATIC = re.compile(
    r"\b(?:stop|don'?t|do\s+not|no\s+longer|never)\s+(?:automatically|always)\b|\b(?:turn|switch|set)\s+off\s+"
    r"(?:automatic|continuous)\s+captur\w*|\bonly\s+(?:when|if)\s+i\s+ask\b.*" + _CAPTURE_NOUN,
    re.IGNORECASE,
)
_CAPTURE_OFF = re.compile(
    r"\b(?:never|don'?t|do\s+not|stop)\s+(?:accept\w*|captur\w*|record\w*)\s+(?:anything\s+)?(?:from\s+)?(?:my\s+|the\s+|any\s+)?"
    r"(?:\w+\s+)?(?:audio|voice|screen|camera|webcam|device|devices|sensor)s?\b(?:\s+at\s+all)?|"
    r"\b(?:turn|switch)\s+off\s+(?:\w+\s+)?(?:audio|voice|screen|camera|device)\s+captur\w*",
    re.IGNORECASE,
)
_CAPTURE_PAUSE = re.compile(r"\bpause\s+(?:all\s+|the\s+|my\s+)?(?:automatic\s+|continuous\s+)?" + _CAPTURE_NOUN, re.IGNORECASE)
_CAPTURE_RESUME = re.compile(r"\b(?:resume|unpause|restart|continue)\s+(?:all\s+|the\s+|my\s+)?(?:automatic\s+|continuous\s+)?"
                             + _CAPTURE_NOUN, re.IGNORECASE)
_CAPTURE_RETENTION = re.compile(
    r"\b(?:keep|retain|hold\s+on\s+to)\s+(?:the\s+|my\s+)?raw\b.*\bfor\s+(?P<days>\d+)\s+days?\b|"
    r"\b(?:delete|forget|remove|drop)\s+(?:the\s+|my\s+)?raw\b.*\bafter\s+(?P<days2>\d+)\s+days?\b|"
    r"\b(?:keep|retain)\s+(?:the\s+|my\s+)?raw\b.*\b(?P<forever>forever|until\s+i\s+(?:remove|delete)\b)",
    re.IGNORECASE,
)
_CAPTURE_REDACT = re.compile(
    r"\b(?P<undo>stop\s+redacting|unredact|don'?t\s+redact|no\s+longer\s+redact)\s+(?:the\s+(?:word|name|phrase)\s+)?"
    r"[\"']?(?P<w2>[^\"'.;!?]+?)[\"']?\s*(?:$|[.;!?]|\s+(?:in|from)\b)|"
    r"\bredact\s+(?:the\s+(?:word|name|phrase)\s+)?[\"']?(?P<w>[^\"'.;!?]+?)[\"']?\s*(?:$|[.;!?]|\s+(?:in|from)\s+"
    r"(?:my\s+|every\s+|all\s+)?(?:transcripts?|captures?|recordings?|memor\w*)\b)|"
    r"\bnever\s+keep\s+(?:the\s+(?:word|name|phrase)\s+)?[\"']?(?P<w3>[^\"'.;!?]+?)[\"']?\s+in\s+(?:my\s+)?"
    r"(?:transcripts?|captures?)\b",
    re.IGNORECASE,
)
_CAPTURE_STATUS = re.compile(
    r"\b(?:capture|capturing)\s+(?:status|policy|settings|consent)\b|\bwhat\s+(?:has|have)\s+(?:been\s+)?"
    r"(?:captured|understood|transcribed)\b|\bwhat\s+(?:is|are)\s+(?:my|the)\s+captur\w*\s+(?:policy|settings|rules)\b|"
    r"\bwhat\s+(?:may|can)\s+(?:you|alfred|be)\s+captur\w*",
    re.IGNORECASE,
)
_CAPTURE_PROCESS = re.compile(r"\b(?:process|understand|transcribe)\s+(?:my\s+|the\s+)?(?:new\s+|waiting\s+|pending\s+)?"
                              r"(?:captures|recordings)\s+now\b", re.IGNORECASE)
_DAY_SUMMARY = re.compile(
    r"\bsummar(?:y|i[sz]e)\s+(?:of\s+)?(?:my|the|this)\s+(?:day|whole\s+day)\b|\b(?:my|the)\s+day\s+summar(?:y|ies)\b|"
    r"\bwhat\s+did\s+i\s+(?:talk\s+about|say|discuss)\s+(?P<when>today|yesterday|on\s+\d{4}-\d{2}-\d{2})\b|"
    r"\bsummar(?:y|i[sz]e)\s+(?P<when2>yesterday|today)\b",
    re.IGNORECASE,
)
_FOR_DURATION = re.compile(r"\bfor\s+(?:the\s+next\s+)?(?P<n>\d+(?:\.\d+)?|an?|one|two|three|half\s+an?)\s*"
                           r"(?P<unit>minutes?|mins?|hours?|hrs?|days?)\b", re.IGNORECASE)


def _capture_kinds(text: str) -> "list[str]":
    found = [kind for kind, pattern in _CAPTURE_KIND_WORDS if re.search(pattern, text, re.IGNORECASE)]
    return found or ["all"]


def capture_policy_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    text = str(task.description or "")
    if bound_ecosystem() is None:
        return False
    if _CAPTURE_PAUSE.search(text) or _CAPTURE_RESUME.search(text) or _CAPTURE_RETENTION.search(text):
        return True
    if _CAPTURE_REDACT.search(text) or _CAPTURE_STATUS.search(text) or _CAPTURE_PROCESS.search(text):
        return True
    if _DAY_SUMMARY.search(text):
        return True
    if re.search(_CAPTURE_NOUN, text, re.IGNORECASE) and (_CAPTURE_AUTOMATIC.search(text) or _CAPTURE_STOP_AUTOMATIC.search(text)):
        return True
    return bool(_CAPTURE_OFF.search(text))


def _pause_minutes(text: str) -> "float | None":
    match = _FOR_DURATION.search(text)
    if not match:
        return None
    raw = match.group("n").lower()
    amount = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3}.get(raw, None)
    if raw.startswith("half"):
        amount = 0.5
    amount = float(raw) if amount is None else float(amount)
    unit = match.group("unit").lower()
    return amount * (1 if unit.startswith("min") else 60 if unit.startswith(("hour", "hr")) else 1440)


def capture_policy(request: Any) -> TaskResult:
    text = request.task.description

    def done(result: "dict | None", reason: str, line: str, **payload: Any) -> TaskResult:
        if result is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't change that: {reason}.")
        return TaskResult.success(request.task, request.own_name, line,
                                  payload={"handled_by": "capture_policy", **payload})

    if not request.tools.permits(CAPTURE_TOOL):
        return TaskResult.failure(request.task, request.own_name,
                                  "The capture policy is the owner's to set through me, and that tool isn't granted here.")
    summary = _DAY_SUMMARY.search(text)
    if summary:
        from datetime import date, timedelta

        when = (summary.group("when") or summary.group("when2") or "today").lower()
        day = (date.today() - timedelta(days=1)).isoformat() if when == "yesterday" else (
            when.split()[-1] if when.startswith("on ") else date.today().isoformat())
        result, reason = _tool_json(request, CAPTURE_TOOL, "day", {"day": day})
        if result is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't read that day: {reason}.")
        if not result["captures"]:
            return TaskResult.success(request.task, request.own_name,
                                      f"Nothing captured on {day} has been understood - there is nothing to summarise.",
                                      payload={"handled_by": "capture_policy", "action": "day", "day": day, "captures": 0})
        return TaskResult.success(request.task, request.own_name, result["text"],
                                  payload={"handled_by": "capture_policy", "action": "day", "day": day,
                                           "captures": result["captures"], "kept": result["kept"]})
    if _CAPTURE_PAUSE.search(text):
        minutes = _pause_minutes(text)
        if minutes is None:
            return TaskResult.failure(request.task, request.own_name,
                                      "For how long? (\"pause capturing for 2 hours\") - I won't pause it indefinitely by guessing.")
        result, reason = _tool_json(request, CAPTURE_TOOL, "pause", {"minutes": minutes})
        return done(result, reason, f"Capture paused until {(result or {}).get('until', '')[:16].replace('T', ' ')} UTC - "
                    "nothing is accepted or understood until then.", action="pause")
    if _CAPTURE_RESUME.search(text):
        result, reason = _tool_json(request, CAPTURE_TOOL, "resume", {})
        return done(result, reason, f"Capture resumed. {(result or {}).get('text', '')}", action="resume")
    retention = _CAPTURE_RETENTION.search(text)
    if retention:
        days = retention.group("days") or retention.group("days2")
        kinds = [k for k in _capture_kinds(text) if k != "all"] or ["audio", "screen", "camera", "device"]
        result, reason = None, ""
        for kind in kinds:
            result, reason = _tool_json(request, CAPTURE_TOOL, "retention", {"kind": kind, "days": int(days) if days else None})
            if result is None:
                break
        line = (f"Raw {', '.join(kinds)} media will be forgotten {days} day(s) after capture - only once its words are kept."
                if days else f"Raw {', '.join(kinds)} media is kept until you remove it.")
        return done(result, reason, line, action="retention", kinds=kinds, days=int(days) if days else None)
    redaction = _CAPTURE_REDACT.search(text)
    if redaction:
        word = " ".join((redaction.group("w") or redaction.group("w2") or redaction.group("w3") or "").split())
        remove = bool(redaction.group("undo"))
        result, reason = _tool_json(request, CAPTURE_TOOL, "redact", {"word": word, "remove": remove})
        line = (f"'{word}' is no longer redacted." if remove
                else f"'{word}' will be replaced with [redacted] in every transcript and memory the pipeline keeps.")
        return done(result, reason, line, action="redact", word=word, removed=remove)
    if _CAPTURE_PROCESS.search(text):
        result, reason = _tool_json(request, CAPTURE_TOOL, "process", {})
        return done(result, reason, f"Ran the capture pipeline: {(result or {}).get('report', '')}.", action="process")
    if _CAPTURE_STATUS.search(text):
        policy, reason = _tool_json(request, CAPTURE_TOOL, "policy", {})
        status, _ = _tool_json(request, CAPTURE_TOOL, "status", {"limit": 5})
        if policy is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't read the capture policy: {reason}.")
        lines = [f"Capture policy - {policy['text']}."]
        for entry in (status or {}).get("captures", []):
            lines.append(f"  {entry.get('title')}: {entry.get('status')}"
                         + (f" ({entry.get('detail')})" if entry.get("detail") else ""))
        return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                                  payload={"handled_by": "capture_policy", "action": "status", "policy": policy["policy"]})
    state = ("off" if _CAPTURE_OFF.search(text) and not _CAPTURE_AUTOMATIC.search(text)
             else "ask" if _CAPTURE_STOP_AUTOMATIC.search(text) else "automatic")
    kinds = _capture_kinds(text)
    result, reason = None, ""
    for kind in kinds:
        result, reason = _tool_json(request, CAPTURE_TOOL, "consent", {"kind": kind, "state": state})
        if result is None:
            break
    meaning = {"automatic": "captured and understood on their own - transcribed, kept, organised into memory and "
                            "summarised by day",
               "ask": "understood only when you ask", "off": "not accepted at all"}[state]
    named = "every kind of capture" if kinds == ["all"] else ", ".join(kinds) + " captures"
    return done(result, reason, f"Done: {named} are now {meaning}. {(result or {}).get('text', '')}",
                action="consent", state=state, kinds=kinds)


# =============================================================================
# GM-07 - multi-file project artifacts
# =============================================================================
#
# A project is many files that are created, run, tested and versioned as one
# unit. Half Brain: from files the person gives (fenced blocks named by their
# path, files shared in this conversation, artifacts named by id), changed file
# by file, assets imported from other artifacts, run in the configured runtime
# and tested against the project's own declared checks. Full Brain: written
# from a description by the reasoning model, then run and tested, with one
# correction round from the real errors. Recognised by the shape of a request
# about a project as an artifact, never by what the project is for.

PROJECT_TOOL = "project"

_PROJECT_NOUN = re.compile(r"\bprojects?\b", re.IGNORECASE)
_PROJECT_CREATE = re.compile(
    # An ask, never a statement: the verb leads the request (after a name, a
    # "please", "can you", "I'd like you to" or "let's") - "I'm starting a
    # project called X at work" tells, it does not ask.
    r"^\s*(?:[\w'-]{1,30},\s*)?(?:(?:please|kindly|now|ok(?:ay)?|so)\s+)?"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|i\s+(?:want|need|would\s+like|'d\s+like)\s+(?:you\s+)?to\s+|"
    r"let'?s\s+|go\s+ahead\s+and\s+)?"
    r"(?:make|create|start|build|set\s+up|put\s+together|bundle|combine|assemble|write)\b",
    re.IGNORECASE,
)
_PROJECT_LIST = re.compile(r"\b(?:list|show|what|which)\b.*\b(?:my|the|our)\s+projects\b|\bwhat\s+projects\b",
                           re.IGNORECASE)
_PROJECT_REMOVE = re.compile(r"\b(?:remove|delete|drop)\s+(?:the\s+file\s+)?(?P<path>[\w./-]+\.\w+)\s+(?:from|out\s+of)\b",
                             re.IGNORECASE)
_PROJECT_RUN = re.compile(r"\b(?:run|test|check|try|verify|open)\b", re.IGNORECASE)
_PROJECT_FILES = re.compile(r"\b(?:what(?:'s|\s+is|\s+files?\s+are)?\s+in|files?\s+(?:in|of)|list\s+(?:the\s+)?files)\b",
                            re.IGNORECASE)
_PROJECT_ENTRY = re.compile(r"\bmake\s+(?P<path>[\w./-]+\.\w+)\s+(?:the\s+)?(?:entry|start|starting|main)\b", re.IGNORECASE)
_PROJECT_IMPORT = re.compile(r"\b(?:add|import|put|include|bring|copy)\b", re.IGNORECASE)
_PROJECT_AS_PATH = re.compile(r"\bas\s+(?P<path>[\w./-]+\.\w+)\b", re.IGNORECASE)
_PROJECT_TITLE = re.compile(r"\b(?:called|named|titled)\s+[\"']?(?P<t>[^\"'\n,.;:!?`]+?)[\"']?(?=\s+(?:from|with|that|which|"
                            r"using|out\s+of|for)\b|[\n,.;:!?`]|$)", re.IGNORECASE)
_FROM_FILES = re.compile(r"\bfrom\s+(?:these|those|the|my|this|that)\s+(?:files?|artifacts?|pictures?|images?|code)\b|"
                         r"\b(?:these|those)\s+files\b", re.IGNORECASE)
_MULTI_FILE = re.compile(r"\bmulti[- ]?file\b|\b(?:several|multiple|separate)\s+files\b", re.IGNORECASE)
_FENCE = re.compile(r"```(?P<info>[^\n`]*)\n(?P<body>.*?)```", re.DOTALL)
_DEFAULT_NAME = {"html": "index.html", "htm": "index.html", "css": "style.css", "javascript": "main.js", "js": "main.js",
                 "python": "main.py", "py": "main.py", "json": "data.json", "svg": "image.svg", "markdown": "README.md",
                 "md": "README.md", "typescript": "main.ts", "ts": "main.ts"}


def _project_titles() -> "list[str]":
    ecosystem = bound_ecosystem()
    artifacts = ecosystem.provider("artifacts") if ecosystem is not None else None
    if artifacts is None:
        return []
    try:
        return sorted({a.latest.title for a in artifacts.all() if a.type == "project"})
    except Exception:  # noqa: BLE001
        return []


def fenced_files(text: str) -> "dict[str, str]":
    """Every fenced block whose info string names a file path (or a language
    with one obvious file name) - ``{path: text}``."""
    from src.services.artifacts.projects import safe_path

    files: dict = {}
    for match in _FENCE.finditer(str(text or "")):
        info = match.group("info").strip()
        path = ""
        for token in re.split(r"[\s:=]+", info):
            token = token.strip("'\"")
            if ("." in token or "/" in token) and not token.startswith("."):
                try:
                    path = safe_path(token)
                    break
                except ValueError:
                    continue
        if not path:
            # A file often names itself in its own first line ("// clock.js",
            # "<!-- index.html -->", "# app.py") - the writer's own word for it.
            first = match.group("body").lstrip().split("\n", 1)[0]
            named = re.fullmatch(r"\s*(?://|#|<!--|/\*|--)\s*(?:file(?:name)?:\s*)?(?P<p>[\w./-]+\.\w+)\s*(?:-->|\*/)?\s*",
                                 first)
            if named:
                try:
                    path = safe_path(named.group("p"))
                except ValueError:
                    path = ""
        if not path:
            language = info.split()[0].lower() if info.split() else ""
            path = _DEFAULT_NAME.get(language, "")
        if path and path not in files:
            files[path] = match.group("body")
    return files


def creates_a_project(text: str) -> bool:
    """An unmistakable request to create a project: a creation verb, the word
    project, and a title, several files or file blocks - what it describes
    after that is the project's content, never a request of its own."""
    text = str(text or "")
    return bool(_PROJECT_CREATE.search(text) and _PROJECT_NOUN.search(text)
                and (_PROJECT_TITLE.search(text) or _MULTI_FILE.search(text) or fenced_files(text)))


def project_artifact_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    text = str(task.description or "")
    if bound_ecosystem() is None or not _PROJECT_NOUN.search(text):
        return False
    if _PROJECT_LIST.search(text):
        return True
    if mentioned(text, _project_titles()):
        return True
    if not _PROJECT_CREATE.search(text):
        return False
    return bool(fenced_files(text) or _FROM_FILES.search(text) or _MULTI_FILE.search(text)
                or _PROJECT_TITLE.search(text) or re.search(r"\bartifacts?\s+[0-9a-f]{12}\b", text))


def _shared_artifact_ids(request: Any, text: str, limit: int) -> "list[str]":
    from src.manager.knowledge import artifact_ids_in, resolve_shared_media_all

    named = artifact_ids_in([text])
    found = [d.get("artifact_id", "") for d in resolve_shared_media_all(
        text, tools=request.tools, history=request.history, shared_files=request.shared_files, kinds=(), limit=limit)]
    ordered = [i for i in named if i] + [i for i in found if i and i not in named]
    return [i for i in ordered if i][:limit]


def _test_lines(result: dict) -> "list[str]":
    lines = [f"Ran v{result['version']} in {result['engine']}: {result['summary']}."]
    for verdict in result.get("checks", ()):
        lines.append(f"  {'PASS' if verdict['passed'] else 'FAIL'} - {verdict['check']} (observed: {verdict['observed']})")
    return lines


def _test_project(request: Any, project_id: str) -> "tuple[dict | None, str]":
    return _tool_json(request, PROJECT_TOOL, "test", {"project": project_id})


def _author_with_brain(request: Any, text: str, title: str) -> TaskResult:
    """Full Brain: the reasoning model writes every file; the project is then
    run and tested, and the real errors (if any) are given back once for a
    correction - a new version, never a silent edit."""
    instructions = (
        "Write a complete multi-file project for the request below. Reply with every file as its own fenced code "
        "block whose info string is the file's relative path (for example ```index.html), and nothing else. Use "
        "relative paths between the files; keep it runnable in a browser unless the request says otherwise.\n\n"
        f"Request: {text}"
    )
    decision = request.converse(Task(description=instructions), ()) if request.converse is not None else None
    files = fenced_files(decision.text or decision.reason) if decision is not None and decision.is_decided else {}
    if not files:
        return TaskResult.failure(
            request.task, request.own_name,
            "Writing a multi-file project from a description needs a reasoning model that can write code, and "
            "none produced one here (no model is configured, or it wrote no files). Without one I can still build "
            "the project from files you give me - paste each as a fenced block named by its path (```index.html), "
            "share them in this conversation, or name artifacts by id - and then run and test it.",
        )
    made, reason = _tool_json(request, PROJECT_TOOL, "create", {
        "title": title, "files": files, "request": text,
        "checks": [{"no_errors": True}],
    })
    if made is None:
        return TaskResult.failure(request.task, request.own_name, f"The model wrote files, but I couldn't keep them as a project: {reason}.")
    tested, _ = _test_project(request, made["project_id"])
    lines = [f"Project created: {made['text']} (artifact {made['project_id']}, written by {decision.source})."]
    if tested is not None:
        lines += _test_lines(tested)
        if not tested["passed"] and tested.get("errors"):
            fix = request.converse(Task(description=(
                "This project failed when run. Errors:\n" + "\n".join(tested["errors"][:8])
                + "\n\nReply with only the files that must change, each as a fenced code block whose info string is "
                "its relative path.\n\n" + "\n".join(f"```{p}\n{t}```" for p, t in files.items())
            )), ())
            changed = fenced_files(fix.text or fix.reason) if fix.is_decided else {}
            if changed:
                _tool_json(request, PROJECT_TOOL, "put", {"project": made["project_id"], "files": changed,
                                                          "change": "corrected after a failing run"})
                retested, _ = _test_project(request, made["project_id"])
                if retested is not None:
                    lines.append("Corrected from the real errors:")
                    lines += _test_lines(retested)
                    tested = retested
    return TaskResult.success(request.task, request.own_name, "\n".join(lines), payload={
        "handled_by": "project_artifact", "action": "authored", "project_id": made["project_id"],
        "brain": decision.source, "passed": bool(tested and tested["passed"])})


def project_artifact(request: Any) -> TaskResult:
    text = request.task.description
    if not request.tools.permits(PROJECT_TOOL):
        return TaskResult.failure(request.task, request.own_name, "Projects are not installed for me right now.")
    titles = mentioned(text, _project_titles())
    if _PROJECT_LIST.search(text) and not titles:
        listed, reason = _tool_json(request, PROJECT_TOOL, "projects", {})
        if listed is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't read the projects: {reason}.")
        if not listed["projects"]:
            return TaskResult.success(request.task, request.own_name, "There are no projects yet.",
                                      payload={"handled_by": "project_artifact", "projects": 0})
        lines = ["Projects:"] + [f"  - {p['text']} (artifact {p['project_id']}, v{p['version']})" for p in listed["projects"]]
        return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                                  payload={"handled_by": "project_artifact", "projects": len(listed["projects"])})
    files = fenced_files(text)
    if titles:
        project = titles[0]
        rest = re.sub(re.escape(project), " ", text, flags=re.IGNORECASE)
        removal = _PROJECT_REMOVE.search(rest)
        if removal:
            done, reason = _tool_json(request, PROJECT_TOOL, "remove", {"project": project, "paths": [removal.group("path")]})
            if done is None:
                return TaskResult.failure(request.task, request.own_name, f"I couldn't change '{project}': {reason}.")
            return TaskResult.success(request.task, request.own_name, f"Removed {removal.group('path')}: now v{done['version']}, {done['text']}.",
                                      payload={"handled_by": "project_artifact", "action": "remove", "project_id": done["project_id"]})
        entry = _PROJECT_ENTRY.search(rest)
        if entry:
            done, reason = _tool_json(request, PROJECT_TOOL, "entry", {"project": project, "entry": entry.group("path")})
            if done is None:
                return TaskResult.failure(request.task, request.own_name, f"I couldn't change '{project}': {reason}.")
            return TaskResult.success(request.task, request.own_name, f"'{project}' now starts at {done['entry']} (v{done['version']}).",
                                      payload={"handled_by": "project_artifact", "action": "entry", "project_id": done["project_id"]})
        if files:
            done, reason = _tool_json(request, PROJECT_TOOL, "put", {"project": project, "files": files})
            if done is None:
                return TaskResult.failure(request.task, request.own_name, f"I couldn't change '{project}': {reason}.")
            tested, _ = _test_project(request, done["project_id"])
            lines = [f"Wrote {', '.join(sorted(files))} into '{project}': now v{done['version']}, {done['text']}."]
            lines += _test_lines(tested) if tested is not None else []
            return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                                      payload={"handled_by": "project_artifact", "action": "put", "project_id": done["project_id"],
                                               "version": done["version"], "passed": bool(tested and tested["passed"])})
        if _PROJECT_IMPORT.search(rest) and not _PROJECT_RUN.search(rest.split(" to ")[0] if " to " in rest else ""):
            ids = _shared_artifact_ids(request, rest, 1)
            if ids:
                as_path = _PROJECT_AS_PATH.search(rest)
                item = {"artifact_id": ids[0], **({"path": as_path.group("path")} if as_path else {})}
                done, reason = _tool_json(request, PROJECT_TOOL, "import", {"project": project, "imports": [item]})
                if done is None:
                    return TaskResult.failure(request.task, request.own_name, f"I couldn't import it: {reason}.")
                added = next((f for f in done["files"] if f["source"].startswith(f"imported:{ids[0]}")), None)
                return TaskResult.success(request.task, request.own_name,
                                          f"Imported artifact {ids[0]} into '{project}' as {added['path'] if added else 'a file'} "
                                          f"(its provenance kept): now v{done['version']}, {done['text']}.",
                                          payload={"handled_by": "project_artifact", "action": "import",
                                                   "project_id": done["project_id"], "imported": ids[0]})
        if _PROJECT_FILES.search(rest) and not _PROJECT_RUN.search(rest):
            done, reason = _tool_json(request, PROJECT_TOOL, "files", {"project": project})
            if done is None:
                return TaskResult.failure(request.task, request.own_name, f"I couldn't read '{project}': {reason}.")
            lines = [f"{done['text']} (v{done['version']}):"]
            lines += [f"  {f['path']} - {f['size']:,} bytes" + (f", {f['source']}" if f["source"] not in ("written", "carried") else "")
                      for f in done["files"]]
            return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                                      payload={"handled_by": "project_artifact", "action": "files", "project_id": done["project_id"]})
        tested, reason = _test_project(request, project)
        if tested is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't run '{project}': {reason}.")
        return TaskResult.success(request.task, request.own_name, "\n".join(_test_lines(tested)),
                                  payload={"handled_by": "project_artifact", "action": "test", "project_id": tested["project_id"],
                                           "ran": tested["ran"], "passed": tested["passed"]})
    # Creating a new project.
    named = _PROJECT_TITLE.search(text)
    title = " ".join(named.group("t").split()) if named else ""
    imports = _shared_artifact_ids(request, text, 20) if (_FROM_FILES.search(text) or re.search(r"\bartifacts?\s+[0-9a-f]{12}\b", text)) else []
    if not files and not imports:
        return _author_with_brain(request, text, title or "Project")
    if not title:
        first = sorted(files)[0] if files else "files"
        title = f"Project from {first}"
    made, reason = _tool_json(request, PROJECT_TOOL, "create", {
        "title": title, "files": files, "imports": imports, "request": text, "checks": [{"no_errors": True}],
    })
    if made is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't make that project: {reason}.")
    tested, _ = _test_project(request, made["project_id"])
    lines = [f"Project created: {made['text']} (artifact {made['project_id']}, v1)."]
    lines += _test_lines(tested) if tested is not None else []
    return TaskResult.success(request.task, request.own_name, "\n".join(lines), payload={
        "handled_by": "project_artifact", "action": "create", "project_id": made["project_id"],
        "files": [f["path"] for f in made["files"]], "passed": bool(tested and tested["passed"])})


# =============================================================================
# GM-14 - speaker separation
# =============================================================================
#
# How many voices are in a recording and who spoke when (Half Brain: through
# the speaker-separation axis, no hearing engine needed); who said what, when a
# hearing engine is configured too; and the names a person gives those voices,
# kept beside the recording and used by every later transcript and answer.
# Recognised by the shape of a question about voices in a medium, never by
# what is said.

SPEAKERS_TOOL = "speakers"

_SPEAKER_ASK = re.compile(
    r"\bhow\s+many\s+(?:different\s+)?(?:people|persons|speakers|voices)\b|"
    r"\bwho\s+(?:speaks|spoke|is\s+speaking|was\s+speaking|talks|talked|is\s+talking|was\s+talking|said\s+what)\b|"
    r"\b(?:separate|split|tell\s+apart|distinguish|label)\s+(?:the\s+|each\s+)?(?:speakers|voices)\b|"
    r"\bspeaker\s+(?:separation|diari[sz]ation|turns?)\b|\bdiari[sz]",
    re.IGNORECASE,
)
_SPEAKER_NAMING = re.compile(r"\bspeaker\s*(?P<n>\d+)\s+(?:is|was|=)\s+(?:called\s+)?(?P<name>[\w'-]+(?:\s+[A-Z][\w'-]*)?)",
                             re.IGNORECASE)
_SPEAKER_MEDIUM = re.compile(
    r"\b(?:recording|recordings|audio|video|clip|call|meeting|conversation|interview|podcast|voice\s+note|"
    r"debate|discussion|lecture|panel)s?\b|\S+\.(?:wav|mp3|m4a|ogg|webm|mp4|mov|mkv)\b|\bartifact\s+[0-9a-f]{12}\b",
    re.IGNORECASE,
)
_SAID_WHAT = re.compile(r"\bwho\s+said\s+what\b|\btranscri\w*\b.*\b(?:speaker|voices|who)\b|\bwith\s+(?:the\s+)?speakers\b",
                        re.IGNORECASE)
_HOW_MANY_SAID = re.compile(r"\b(?:two|three|four|five|six|2|3|4|5|6)\s+(?:people|speakers|voices|persons)\b", re.IGNORECASE)
_NUMBER = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def speaker_separation_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    text = str(task.description or "")
    if _SPEAKER_NAMING.search(text):
        return True
    return bool(_SPEAKER_ASK.search(text) and _SPEAKER_MEDIUM.search(text))


def _recording_for(request: Any, text: str) -> "dict | None":
    from src.manager.knowledge import describe_artifact, resolve_shared_media_all

    found = resolve_shared_media_all(text, tools=request.tools, history=request.history,
                                     shared_files=request.shared_files,
                                     kinds=("audio", "video", "voice_recording", "video_recording"), limit=1)
    if found:
        return found[0]
    if request.recall is None:
        return None
    for kind in ("audio_recording", "video_recording"):
        for record in request.recall(kind=kind, limit=1):
            described = describe_artifact(request.tools, str((record.context or {}).get("artifact_id") or ""))
            if described is not None:
                return described
    return None


def speaker_separation(request: Any) -> TaskResult:
    text = request.task.description
    if not request.tools.permits(SPEAKERS_TOOL):
        return TaskResult.failure(request.task, request.own_name, "Speaker separation is not installed for me right now.")
    recording = _recording_for(request, text)
    if recording is None:
        return TaskResult.failure(request.task, request.own_name,
                                  "Which recording? Share it in this conversation (or name it with 'artifact <id>').")
    artifact_id, title = recording.get("artifact_id", ""), recording.get("title", "the recording")
    naming = _SPEAKER_NAMING.search(text)
    if naming:
        label, name = f"Speaker {naming.group('n')}", naming.group("name").strip()
        done, reason = _tool_json(request, SPEAKERS_TOOL, "name", {"artifact_id": artifact_id, "label": label, "name": name})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't name that voice: {reason}.")
        return TaskResult.success(request.task, request.own_name,
                                  f"In '{title}', {label} is {name} from now on - every transcript and answer about it "
                                  "uses the name. (I can't tell who anyone is by myself; this is your word, kept.)",
                                  payload={"handled_by": "speaker_separation", "action": "name", "artifact_id": artifact_id,
                                           "names": done["names"]})
    said = _HOW_MANY_SAID.search(text)
    content: dict = {"artifact_id": artifact_id}
    if said:
        word = said.group(0).split()[0].lower()
        content["speakers"] = _NUMBER.get(word) or int(word)
    turns, reason = _tool_json(request, SPEAKERS_TOOL, "separate", content)
    if turns is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't separate the voices in '{title}': {reason}.")
    lines = [f"'{title}': {turns['text']}"]
    if _SAID_WHAT.search(text):
        from src.manager.capabilities import _rendition_path

        source = _rendition_path(recording) or ""
        heard = request.tools.invoke("media_production", {"operation": "transcribe", "content": str(source)}) \
            if request.tools.permits("media_production") and source else None
        if heard is not None and heard.ok:
            named, _ = _tool_json(request, SPEAKERS_TOOL, "apply", {"artifact_id": artifact_id, "text": heard.output})
            lines += ["Who said what:", (named or {}).get("text", heard.output)]
        else:
            lines.append("What each said needs a hearing engine as well, and none answered"
                         + (f": {heard.error}" if heard is not None and heard.error else "") + ".")
    return TaskResult.success(request.task, request.own_name, "\n".join(lines), payload={
        "handled_by": "speaker_separation", "action": "separate", "artifact_id": artifact_id,
        "speakers": turns["speakers"], "turns": len(turns["turns"]), "backend": turns["backend"]})


def speaker_names_applied(artifact_id: str, text: str) -> str:
    """``text`` with the names a person gave the voices of ``artifact_id``."""
    ecosystem = bound_ecosystem()
    if ecosystem is None or not artifact_id:
        return text
    from src.services.speaker_names import SpeakerNames

    try:
        return SpeakerNames(ecosystem.root).apply(artifact_id, text)
    except Exception:  # noqa: BLE001 - names are a courtesy; the transcript stands without them
        return text


# =============================================================================
# GM-08 - authorised deployment
# =============================================================================
#
# "Publish <artifact> to <destination>", "roll back <destination>", "what is
# deployed where", and declaring a destination: every publish is a plan shown
# to the person and carried out only on their yes, through the one
# confirmation gate (its fourth shape, ``mechanism="deployment"``), then
# verified by reading it back. Recognised by the shape of a request to put a
# created thing somewhere declared, never by what the thing or place is.

DEPLOYMENT_TOOL = "deployment"

_PUBLISH = re.compile(r"\b(?:publish|deploy|push|upload|ship|release|put\s+(?:it\s+)?(?:up|live))\b", re.IGNORECASE)
_ROLLBACK = re.compile(r"\b(?:roll\s*back|revert|undo\s+the\s+(?:last\s+)?(?:deploy\w*|publish\w*|release))\b", re.IGNORECASE)
_DEPLOY_LIST = re.compile(
    r"\bwhat(?:'s|\s+is|\s+has\s+been)\s+(?:deployed|published|live)\b|\b(?:my|list|show|which)\s+(?:deployments|destinations)\b|"
    r"\bdeployment\s+history\b|\bwhere\s+(?:is|was)\b.*\b(?:deployed|published)\b",
    re.IGNORECASE,
)
_DESTINATION_DECLARE = re.compile(
    r"\b(?:add|declare|create|set\s+up|make)\s+(?:a\s+)?(?:deployment\s+|publishing\s+)?destination\s+(?:called|named)\s+"
    r"[\"']?(?P<name>[\w' -]+?)[\"']?\s+(?:that\s+)?(?:publishes\s+|deploys\s+|goes\s+)?(?:to|in|into|at)\s+(?:the\s+)?"
    r"folder\s+(?P<target>\S.*?)(?:\s+readable\s+at\s+(?P<url>https?://\S+))?\s*$",
    re.IGNORECASE,
)
_VERSION = re.compile(r"\bv(?:ersion)?\s*(\d+)\b", re.IGNORECASE)


def _destination_names() -> "list[str]":
    ecosystem = bound_ecosystem()
    if ecosystem is None:
        return []
    from src.services.deployment.deploy import DestinationRegistry

    try:
        return [d.name for d in DestinationRegistry(ecosystem.root).all()]
    except Exception:  # noqa: BLE001
        return []


def deployment_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    text = str(task.description or "")
    if bound_ecosystem() is None:
        return False
    if _DESTINATION_DECLARE.search(text) or _DEPLOY_LIST.search(text):
        return True
    named = mentioned(text, _destination_names())
    return bool(named and (_PUBLISH.search(text) or _ROLLBACK.search(text)))


def _artifact_to_publish(request: Any, text: str) -> "dict | None":
    """The artifact named by id, else the project named by title, else the
    newest thing this agent made."""
    from src.manager.knowledge import artifact_ids_in, describe_artifact

    for artifact_id in artifact_ids_in([text]):
        described = describe_artifact(request.tools, artifact_id)
        if described is not None:
            return described
    ecosystem = bound_ecosystem()
    artifacts = ecosystem.provider("artifacts") if ecosystem is not None else None
    if artifacts is None:
        return None
    mine = [a for a in artifacts.all() if a.owner_agent == request.own_name]
    titled = [a for a in mine if names_in(text, a.latest.title)]
    pool = titled or [a for a in mine if a.type in ("project", "code", "document")]
    if not pool:
        return None
    newest = max(pool, key=lambda a: str(a.latest.created_at))
    return {"artifact_id": newest.artifact_id, "title": newest.latest.title, "type": newest.type}


def _confirm_publish(request: Any, plan: dict, *, why: str) -> TaskResult:
    from src.manager.activity_session import PendingConfirmation

    if request.activity_sessions is None:
        return TaskResult.failure(request.task, request.own_name,
                                  "I can't confirm a publish in this context, so I won't publish anything without asking.")
    description = f"{why}{plan['text']} This changes what is at '{plan['destination']}'. Proceed? (yes/no)"
    request.activity_sessions.raise_confirmation(request.own_name, PendingConfirmation(
        operation=f"publish '{plan['title']}' to '{plan['destination']}'", description=description,
        mechanism="deployment",
        payload={"artifact_id": plan["artifact_id"], "version": plan["version"], "destination": plan["destination"],
                 "expected": plan["files"]},
    ))
    return TaskResult.success(request.task, request.own_name, description,
                              payload={"handled_by": "deployment", "awaiting": "confirmation", "plan": plan})


def run_confirmed_deployment(request: Any, payload: dict) -> TaskResult:
    """What a "yes" to a publish plan does: publish exactly the confirmed
    files, then report what reading them back found."""
    done, reason = _tool_json(request, DEPLOYMENT_TOOL, "deploy", {**payload, "by": request.own_name})
    if done is None:
        return TaskResult.failure(request.task, request.own_name, f"Nothing was published: {reason}.")
    record = done["deployment"]
    where = f" It is readable at {record['url']}." if record.get("url") else ""
    if record["status"] == "verified":
        text = (f"Published '{record['title']}' v{record['version']} to '{record['destination']}' and read every one of "
                f"its {len(record['files'])} file(s) back - all match what was sent.{where}")
    elif record["status"] == "unverified":
        text = (f"Sent '{record['title']}' v{record['version']} to '{record['destination']}', but that destination "
                "gives me no way to read it back, so I can't confirm it arrived intact - recorded as unverified.")
    else:
        problems = "; ".join(f"{p}: {why}" for p, why in list(record["problems"].items())[:6])
        text = f"Publishing to '{record['destination']}' FAILED - {problems}. Recorded as failed."
    payload_out = {"handled_by": "deployment", "deployment_id": record["deployment_id"], "status": record["status"],
                   "destination": record["destination"], "confirmed": True}
    if record["status"] == "failed":
        return TaskResult.failure(request.task, request.own_name, text)
    return TaskResult.success(request.task, request.own_name, text, payload=payload_out)


def deployment(request: Any) -> TaskResult:
    text = request.task.description
    if not request.tools.permits(DEPLOYMENT_TOOL):
        return TaskResult.failure(request.task, request.own_name, "Publishing is not installed for me right now.")
    declared = _DESTINATION_DECLARE.search(text)
    if declared:
        done, reason = _tool_json(request, DEPLOYMENT_TOOL, "declare", {
            "name": declared.group("name").strip(), "kind": "folder", "target": declared.group("target").strip().strip("'\""),
            "url": (declared.group("url") or "").strip(), "declared_by": request.own_name})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't declare that destination: {reason}.")
        return TaskResult.success(request.task, request.own_name, f"Destination set: {done['text']}.",
                                  payload={"handled_by": "deployment", "action": "declare", "destination": done["destination"]})
    named = mentioned(text, _destination_names())
    if named and _ROLLBACK.search(text):
        plan, reason = _tool_json(request, DEPLOYMENT_TOOL, "rollback_plan", {"destination": named[0]})
        if plan is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't roll '{named[0]}' back: {reason}.")
        return _confirm_publish(request, plan, why="Rolling back means publishing the version that was there before. ")
    if named and _PUBLISH.search(text):
        target = _artifact_to_publish(request, re.sub(re.escape(named[0]), " ", text, flags=re.IGNORECASE))
        if target is None:
            return TaskResult.failure(request.task, request.own_name,
                                      "Which artifact? Name it (or its id) - I have nothing of mine to publish yet.")
        version = _VERSION.search(text)
        plan, reason = _tool_json(request, DEPLOYMENT_TOOL, "plan", {
            "artifact_id": target["artifact_id"], "destination": named[0],
            **({"version": int(version.group(1))} if version else {})})
        if plan is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't publish that: {reason}.")
        return _confirm_publish(request, plan, why="")
    listed, reason = _tool_json(request, DEPLOYMENT_TOOL, "destinations", {})
    history, _ = _tool_json(request, DEPLOYMENT_TOOL, "history", {"limit": 10})
    if listed is None:
        return TaskResult.failure(request.task, request.own_name, f"I can't read the destinations: {reason}.")
    lines = (["Destinations:"] + [f"  - {d['text']}" for d in listed["destinations"]]
             if listed["destinations"] else ["No destinations are declared yet."])
    for record in (history or {}).get("deployments", [])[-6:]:
        lines.append(f"  {record['at'][:16].replace('T', ' ')} '{record['title']}' v{record['version']} -> "
                     f"{record['destination']}: {record['status']}")
    return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                              payload={"handled_by": "deployment", "action": "list",
                                       "destinations": len(listed["destinations"])})


def _register_deployment_runner() -> None:
    from src.manager.guided_interaction import register_confirmed_action

    register_confirmed_action("deployment", run_confirmed_deployment)


# =============================================================================
# GM-11 - supervised long-running device tasks
# =============================================================================
#
# "Start <work> on <connection> and supervise it", "how is <task> going",
# "pause / resume / cancel / recover <task>", "what tasks are running". Every
# step that acts on the device waits for the person's yes in the one
# confirmation gate (``mechanism="supervision"``); following progress only
# reads. Recognised by the shape of a request about supervised work on a
# connection this system really has, or a task it really supervises.

SUPERVISION_TOOL = "supervision"

_SUPERVISE = re.compile(
    r"\bsupervis\w*\b|\bwatch\s+over\b|\bsee\s+it\s+through\b|\boversee\b|"
    r"\bkeep\s+(?:an\s+eye\s+on|track\s+of)\s+(?:it|the\s+(?:job|task|work|run|progress))\b",
    re.IGNORECASE,
)
_TASK_LIST = re.compile(r"\b(?:what|which|list|show|my|any)\b.*\b(?:supervised\s+tasks|tasks\s+(?:are\s+)?running|"
                        r"running\s+tasks|device\s+tasks|jobs\s+(?:are\s+)?running)\b", re.IGNORECASE)
_TASK_STATUS = re.compile(r"\bhow(?:'s|\s+is|\s+are)\b.*\b(?:going|doing|progress\w*|coming\s+along)\b|\bprogress\s+of\b|"
                          r"\bis\b.*\b(?:done|finished|complete)\b|\bstatus\s+of\b|\bwhere\s+is\b.*\bup\s+to\b", re.IGNORECASE)
_TASK_CONTROL = (
    ("pause", re.compile(r"\b(?:pause|suspend|hold)\b", re.IGNORECASE)),
    ("resume", re.compile(r"\b(?:resume|continue|unpause|carry\s+on\s+with)\b", re.IGNORECASE)),
    ("cancel", re.compile(r"\b(?:cancel|abort|stop|halt|call\s+off)\b", re.IGNORECASE)),
    ("recover", re.compile(r"\b(?:recover|retry|restart|reset|unstick)\b", re.IGNORECASE)),
)


def _task_titles() -> "list[str]":
    ecosystem = bound_ecosystem()
    if ecosystem is None:
        return []
    from src.services.authority.initiator import may_see
    from src.services.supervision.tasks import TaskRegistry

    try:
        return [t.title for t in TaskRegistry(ecosystem.root).all() if may_see(t.initiator)]
    except Exception:  # noqa: BLE001
        return []


def supervised_task_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    text = str(task.description or "")
    if bound_ecosystem() is None:
        return False
    if _TASK_LIST.search(text):
        return True
    if mentioned(text, _task_titles()):
        return bool(_TASK_STATUS.search(text) or any(p.search(text) for _a, p in _TASK_CONTROL))
    return bool(_SUPERVISE.search(text) and mentioned(text, _connection_names()))


def _confirm_supervision(request: Any, operation: str, description: str, payload: dict) -> TaskResult:
    from src.manager.activity_session import PendingConfirmation

    if request.activity_sessions is None:
        return TaskResult.failure(request.task, request.own_name,
                                  "I can't confirm that here, so I won't act on the device without asking.")
    request.activity_sessions.raise_confirmation(request.own_name, PendingConfirmation(
        operation=operation, description=description, mechanism="supervision", payload=payload))
    return TaskResult.success(request.task, request.own_name, description,
                              payload={"handled_by": "supervised_task", "awaiting": "confirmation", **payload})


def run_confirmed_supervision(request: Any, payload: dict) -> TaskResult:
    """What a "yes" does: start the planned task, or carry out the control."""
    if payload.get("action") == "start":
        done, reason = _tool_json(request, SUPERVISION_TOOL, "start", {"task": payload["task"], "by": request.own_name})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"It was not started: {reason}.")
        if not done["started"]:
            return TaskResult.failure(request.task, request.own_name,
                                      f"The device refused to start it: {done['detail']}. Nothing is being supervised.")
        task = done["task"]
        return TaskResult.success(request.task, request.own_name,
                                  f"Started: {done['text']}. I'll check it every {task['check_seconds']}s, tell you when "
                                  f"it finishes, fails or stops making progress for {task['stall_seconds'] // 60} min - "
                                  "and any recovery waits for your yes.",
                                  payload={"handled_by": "supervised_task", "action": "start", "task_id": task["task_id"],
                                           "confirmed": True})
    done, reason = _tool_json(request, SUPERVISION_TOOL, "control", {"task": payload["task"], "action": payload["action"],
                                                                      "by": request.own_name})
    if done is None:
        return TaskResult.failure(request.task, request.own_name, f"I couldn't {payload['action']} it: {reason}.")
    if not done["done"]:
        return TaskResult.failure(request.task, request.own_name,
                                  f"The device refused to {payload['action']} it: {done['detail']}.")
    return TaskResult.success(request.task, request.own_name, f"Done - {done['text']}.",
                              payload={"handled_by": "supervised_task", "action": payload["action"],
                                       "task_id": done["task"]["task_id"], "confirmed": True})


def supervised_task(request: Any) -> TaskResult:
    text = request.task.description
    if not request.tools.permits(SUPERVISION_TOOL):
        return TaskResult.failure(request.task, request.own_name, "Supervising device work is not installed for me right now.")
    titles = mentioned(text, _task_titles())
    if _TASK_LIST.search(text) and not titles:
        listed, reason = _tool_json(request, SUPERVISION_TOOL, "tasks", {})
        if listed is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't read the tasks: {reason}.")
        lines = (["Supervised tasks:"] + [f"  - {t['text']}" for t in listed["tasks"]]) if listed["tasks"] else \
            ["Nothing is being supervised."]
        return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                                  payload={"handled_by": "supervised_task", "action": "list", "tasks": len(listed["tasks"])})
    if titles:
        title = titles[0]
        rest = re.sub(re.escape(title), " ", text, flags=re.IGNORECASE)
        for action, pattern in _TASK_CONTROL:
            if pattern.search(rest) and not _TASK_STATUS.search(rest):
                listed, _ = _tool_json(request, SUPERVISION_TOOL, "tasks", {})
                task = next((t for t in (listed or {}).get("tasks", []) if t["title"] == title), None)
                if task is None:
                    break
                if action not in task["controls"]:
                    offered = ", ".join(sorted(task["controls"])) or "nothing"
                    return TaskResult.failure(request.task, request.own_name,
                                              f"'{title}' declares no way to {action} it - it can: {offered}.")
                op = task["controls"][action]["operation"]
                return _confirm_supervision(
                    request, f"{action} '{title}'",
                    f"To {action} '{title}' I'd run '{op}' on '{task['connection']}' - that changes what the device is "
                    "doing. Proceed? (yes/no)", {"action": action, "task": task["task_id"]})
        checked, reason = _tool_json(request, SUPERVISION_TOOL, "check", {"task": title})
        if checked is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't check '{title}': {reason}.")
        task = checked["task"]
        last = ", ".join(f"{k} {v}" for k, v in list(task["last_reading"].items())[:6])
        return TaskResult.success(request.task, request.own_name,
                                  f"{checked['text']}." + (f" The device says: {last}." if last else ""),
                                  payload={"handled_by": "supervised_task", "action": "check", "task_id": task["task_id"],
                                           "state": task["state"], "progress": task["progress"]})
    connection_name = mentioned(text, _connection_names())[0]
    connections = request.connections
    connection = connections.get(connection_name) if connections is not None else None
    if connection is None or connection.name != connection_name:
        return TaskResult.failure(request.task, request.own_name, f"'{connection_name}' is not a connection I have now.")
    acting = [op for op in connection.supported_operations if connection.requires_confirmation_for(op)]
    from src.agents.tools.supervision import discover_controls

    controls = {c["operation"] for c in discover_controls(connection).values()}
    candidates = [op for op in acting if op not in controls] or acting
    rest = re.sub(re.escape(connection_name), " ", text, flags=re.IGNORECASE)
    start, tied = pick_operation(_SUPERVISE.sub(" ", rest), connection, candidates)
    if start is None:
        options = ", ".join(tied or candidates) or "nothing that starts work"
        return TaskResult.failure(request.task, request.own_name,
                                  f"Which work should '{connection_name}' start? It offers: {options}.")
    named = _VIEW_TITLE.search(text)
    plan, reason = _tool_json(request, SUPERVISION_TOOL, "plan", {
        "connection": connection_name, "start": start,
        **({"title": named.group("t").strip()} if named else {}),
        **({"check_seconds": parse_every(text)} if parse_every(text) else {}),
    })
    if plan is None:
        return TaskResult.failure(request.task, request.own_name, f"I can't supervise that: {reason}.")
    task = plan["task"]
    controls_text = ", ".join(f"{a} with '{c['operation']}'" for a, c in sorted(task["controls"].items())) or "no controls"
    description = (f"I'd start '{start}' on '{connection_name}' and supervise it as '{task['title']}': progress read through "
                   f"'{task['status']['operation']}' every {task['check_seconds']}s; {controls_text}. Starting it changes "
                   "what the device does. Proceed? (yes/no)")
    return _confirm_supervision(request, f"start '{start}' on '{connection_name}'", description,
                                {"action": "start", "task": task})


def _register_supervision_runner() -> None:
    from src.manager.guided_interaction import register_confirmed_action

    register_confirmed_action("supervision", run_confirmed_supervision)


# =============================================================================
# GM-10 - spatial interaction
# =============================================================================
#
# Declaring what a gesture, a look or a point stands for ("when I pinch at the
# lamp, turn it off"), placing anchors in space ("anchor the wall screen at
# (2, 3) showing live view kiln_room"), listing them, and "what am I pointing
# at". The events themselves arrive at POST /input, from a streaming device,
# or from the Control Center - never as words here.

INTERACTION_TOOL = "spatial_interaction"

_INPUT_VERBS = (
    ("gaze", r"(?:look|looks|looking|stare|stares|staring|gaze|gazes|gazing)\s+(?:at|towards?)"),
    ("point", r"(?:point|points|pointing)\s+(?:at|to|towards?)"),
    ("gesture", r"(?:double\s+tap|tap|pinch|swipe\s+(?:left|right|up|down)|swipe|wave|nod|shake\s+my\s+head|"
                r"thumbs\s+up|thumbs\s+down|clap|snap|fist|open\s+(?:my\s+)?hand|circle|flick)"),
)
_BINDING = re.compile(
    r"^\s*(?:when|whenever|if)\s+i\s+(?P<act>" + "|".join(p for _m, p in _INPUT_VERBS) + r")"
    r"(?:\s+(?:at|on|to|towards?)\s+)?(?:\s*(?:the\s+)?(?P<target>[\w' -]+?))?\s*,\s*(?:then\s+)?(?P<words>.+?)\s*$",
    re.IGNORECASE,
)
_ANCHOR = re.compile(
    r"\banchor\s+(?:the\s+|a\s+)?(?P<name>[\w' -]+?)\s+at\s+\(\s*(?P<a>-?\d+(?:\.\d+)?)\s*,\s*(?P<b>-?\d+(?:\.\d+)?)"
    r"(?:\s*,\s*(?P<c>-?\d+(?:\.\d+)?))?\s*\)", re.IGNORECASE)
_ANCHOR_FRAME = re.compile(r"\bin\s+the\s+(ground|geo|image|map|picture)\b", re.IGNORECASE)
_ANCHOR_SOURCE = re.compile(r"\bof\s+(?:the\s+)?(?P<s>[\w' -]+?)(?=\s+(?:for|showing|within|in)\b|[,.;]|$)", re.IGNORECASE)
_ANCHOR_ENTITY = re.compile(r"\bfor\s+(?:the\s+)?(?P<e>[\w' -]+?)(?=\s+(?:showing|within|in|of)\b|[,.;]|$)", re.IGNORECASE)
_ANCHOR_SURFACE = re.compile(r"\bshowing\s+(?:the\s+)?(?:live\s+view\s+(?P<view>[\w-]+)|(?P<kind>[\w-]+))", re.IGNORECASE)
_ANCHOR_REACH = re.compile(r"\bwithin\s+(?P<r>\d+(?:\.\d+)?)\b", re.IGNORECASE)
_INTERACTION_LIST = re.compile(r"\bwhat\s+gestures\b|\b(?:my|list|show|which)\s+(?:anchors|gestures|input\s+bindings)\b|"
                               r"\bwhat\s+(?:anchors|input\s+bindings)\b", re.IGNORECASE)
_POINTING_AT = re.compile(r"\bwhat\s+(?:am\s+i|was\s+i|is\s+being)\s+(?:pointing|looking)\s+at\b", re.IGNORECASE)
_PRONOUN = re.compile(r"\b(?:it|this|that|them)\b", re.IGNORECASE)


def spatial_interaction_intent(task: Task, participants: Sequence[str] = ()) -> bool:
    text = str(task.description or "")
    if getattr(bound_ecosystem(), "interaction", None) is None:
        return False
    return bool(_BINDING.search(text) or _ANCHOR.search(text) or _INTERACTION_LIST.search(text)
                or _POINTING_AT.search(text))


def spatial_interaction(request: Any) -> TaskResult:
    text = request.task.description
    if not request.tools.permits(INTERACTION_TOOL):
        return TaskResult.failure(request.task, request.own_name, "Spatial interaction is not installed for me right now.")
    if _POINTING_AT.search(text):
        current, reason = _tool_json(request, INTERACTION_TOOL, "referent", {})
        if current is None:
            return TaskResult.failure(request.task, request.own_name, f"I can't tell: {reason}.")
        line = (f"You pointed at {current['referent']} a moment ago." if current["referent"]
                else "Nothing has been pointed at or looked at in the last few seconds.")
        return TaskResult.success(request.task, request.own_name, line,
                                  payload={"handled_by": "spatial_interaction", "action": "referent",
                                           "referent": current["referent"]})
    binding = _BINDING.search(text)
    if binding:
        act = " ".join(binding.group("act").lower().split())
        modality = next(m for m, p in _INPUT_VERBS if re.fullmatch(p, act, re.IGNORECASE))
        name = modality if modality in ("gaze", "point") else act.replace(" my ", " ")
        target = " ".join((binding.group("target") or "").split()).strip()
        words = binding.group("words").strip()
        if target and _PRONOUN.search(words):
            words = _PRONOUN.sub("{target}", words, count=1)
        done, reason = _tool_json(request, INTERACTION_TOOL, "bind", {
            "modality": modality, "name": name, "target": target or "*", "says": words, "declared_by": request.own_name})
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't set that up: {reason}.")
        return TaskResult.success(request.task, request.own_name,
                                  f"Done: {done['text']}. Those words go through the conversation like anything you "
                                  "type, so anything that needs your yes still asks for it.",
                                  payload={"handled_by": "spatial_interaction", "action": "bind", "binding": done["binding"]})
    anchor = _ANCHOR.search(text)
    if anchor:
        frame_word = (_ANCHOR_FRAME.search(text).group(1).lower() if _ANCHOR_FRAME.search(text) else "ground")
        frame = {"map": "geo", "picture": "image"}.get(frame_word, frame_word)
        rest = text[anchor.end():]
        position = [float(anchor.group("a")), float(anchor.group("b"))] + ([float(anchor.group("c"))] if anchor.group("c") else [])
        surface = _ANCHOR_SURFACE.search(rest)
        content = {
            "name": anchor.group("name").strip(), "frame": frame, "position": position,
            "source": (_ANCHOR_SOURCE.search(rest).group("s").strip() if _ANCHOR_SOURCE.search(rest) else ""),
            "entity": (_ANCHOR_ENTITY.search(rest).group("e").strip() if _ANCHOR_ENTITY.search(rest) else ""),
            "surface": (f"live:{surface.group('view')}" if surface and surface.group("view")
                        else surface.group("kind") if surface else ""),
            "radius": float(_ANCHOR_REACH.search(rest).group("r")) if _ANCHOR_REACH.search(rest) else 1.0,
            "declared_by": request.own_name,
        }
        done, reason = _tool_json(request, INTERACTION_TOOL, "anchor", content)
        if done is None:
            return TaskResult.failure(request.task, request.own_name, f"I couldn't place that anchor: {reason}.")
        return TaskResult.success(request.task, request.own_name, f"Anchor set: {done['text']}.",
                                  payload={"handled_by": "spatial_interaction", "action": "anchor", "anchor": done["anchor"]})
    listed, reason = _tool_json(request, INTERACTION_TOOL, "list", {})
    if listed is None:
        return TaskResult.failure(request.task, request.own_name, f"I can't read them: {reason}.")
    lines = ["Anchors:"] + [f"  - {a['text']}" for a in listed["anchors"]] if listed["anchors"] else ["No anchors are placed."]
    lines += (["What gestures, looks and points stand for:"] + [f"  - {b['text']}" for b in listed["bindings"]]
              if listed["bindings"] else ["No gestures are bound to anything yet."])
    return TaskResult.success(request.task, request.own_name, "\n".join(lines),
                              payload={"handled_by": "spatial_interaction", "action": "list",
                                       "anchors": len(listed["anchors"]), "bindings": len(listed["bindings"])})


# =============================================================================
# Requests about declared ecosystem objects
# =============================================================================

def declared_object_request(task: Task, participants: Sequence[str] = ()) -> bool:
    """Whether ``task`` is a request one of the ecosystem capabilities owns
    about something the owner declared (a zone, a group, a live view, ...) -
    so a capability whose words overlap ("remove", "forget", "delete") never
    takes it for its own. Each claim below recognises only names that really
    are declared, so nothing else is affected."""
    for claim in (spatial_model_intent, entity_groups_intent, live_view_intent, *_DECLARED_OBJECT_CLAIMS):
        try:
            if claim(task, participants):
                return True
        except Exception:  # noqa: BLE001 - a claim never fails the request
            continue
    return False


# Mechanisms added later register their own claim here (one list, read per call).
_DECLARED_OBJECT_CLAIMS: "list[Callable[[Task, Sequence[str]], bool]]" = [
    deployment_intent, supervised_task_intent, spatial_interaction_intent]
