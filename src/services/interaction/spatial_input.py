"""Spatial interaction (GM-10): input that is not words - a gesture, where
someone is looking, what they point at - reaching the system through the same
door words do, and surfaces placed at real positions in space.

**Input is an event, not a feature.** An ``InputEvent`` is a modality
(``gesture``, ``gaze``, ``point``, ``touch``, ``select`` - an open name), a
name ("pinch", "swipe_left", "dwell"), and optionally a position, a ray or a
named target, from some device. Whatever produced it - glasses, a phone, a
controller, a camera's perception - it arrives one of three ways (the served
page's ``POST /input``, a watch on a device that streams events, the Control
Center), and is handled here the same way.

**What it points at is found, not assumed.** A position is placed through the
spatial model (GM-05: the device's calibration, ground and geo frames) and
the nearest declared anchor - or positioned thing - within reach is the
target; a ray is followed to the anchor it passes closest to.

**What it means is declared data.** An ``InputBinding`` says which event, on
which target, stands for which words - and those words are then said through
the conversation door like anything typed, so every capability, every
confirmation gate and the audit trail apply unchanged. A gesture can never do
more than the same words could.

**Pointing gives words their object.** Pointing at or looking at something
makes it the room's referent for a few seconds; "turn that off" said then
means that thing (the door substitutes it; the room keeps the person's own
words).

**Anchored surfaces.** An anchor may carry a surface kind (an open name,
SRF-01): an AR client reads the anchors and draws that surface at that place -
what an anchor shows is the latest of what it stands for, or the live view it
is bound to (GM-06).
"""

from __future__ import annotations

import math
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from src.services.declared_store import DeclaredDocument, slug
from src.services.people.acting import acting_person

FRAMES = ("ground", "geo", "image")
REFERENT_SECONDS = 20.0
_DEICTIC = re.compile(
    r"\b(?:this|that)(?:\s+one)?\b(?=\s*(?:$|[?.!,;]|\s+(?:off|on|up|down|out|in|over|back|now|please|again|"
    r"for\s+me|to\b|into\b|onto\b|is\b|was\b|doing\b|showing\b|reading\b)))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Anchor:
    name: str
    frame: str
    position: "tuple[float, ...]"
    radius: float = 1.0
    source: str = ""          # the calibrated source / site whose frame the position is in
    entity: str = ""          # what it stands for (a connection, an observed entity, a group)
    surface: str = ""         # a surface kind placed here, or "live:<view>"
    declared_by: str = ""

    def __post_init__(self) -> None:
        name = " ".join(str(self.name or "").split())
        if not name:
            raise ValueError("an anchor needs a name")
        if self.frame not in FRAMES:
            raise ValueError(f"an anchor is placed in the {', '.join(FRAMES)} frame - not '{self.frame}'")
        position = tuple(float(v) for v in self.position)
        if len(position) not in (2, 3):
            raise ValueError("an anchor's position is (x, y) or (x, y, z) - or (lat, lon) in the geo frame")
        if float(self.radius) <= 0:
            raise ValueError("an anchor's reach must be positive")
        if self.surface and not self.surface.startswith("live:"):
            from src.control_center.interfaces import SurfaceKind

            object.__setattr__(self, "surface", str(SurfaceKind(self.surface)))
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "position", position)

    @property
    def key(self) -> str:
        return slug(self.name)

    def describe(self) -> str:
        where = ", ".join(f"{v:g}" for v in self.position)
        parts = [f"{self.name}: ({where}) in the {self.frame} frame" + (f" of {self.source}" if self.source else ""),
                 f"reach {self.radius:g}"]
        if self.entity:
            parts.append(f"stands for {self.entity}")
        if self.surface:
            parts.append(f"shows {self.surface}")
        return ", ".join(parts)

    def to_dict(self) -> dict:
        return {"name": self.name, "frame": self.frame, "position": list(self.position), "radius": self.radius,
                "source": self.source, "entity": self.entity, "surface": self.surface, "declared_by": self.declared_by}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Anchor":
        return cls(name=str(data["name"]), frame=str(data["frame"]), position=tuple(data["position"]),
                   radius=float(data.get("radius") or 1.0), source=str(data.get("source") or ""),
                   entity=str(data.get("entity") or ""), surface=str(data.get("surface") or ""),
                   declared_by=str(data.get("declared_by") or ""))


@dataclass(frozen=True)
class InputBinding:
    binding_id: str
    modality: str
    name: str
    says: str                 # the words this stands for; "{target}" is what it was aimed at
    target: str = "*"         # an anchor / entity name, or "*" for anywhere
    declared_by: str = ""

    def __post_init__(self) -> None:
        for value, what in ((self.modality, "modality"), (self.name, "name"), (self.says, "words")):
            if not " ".join(str(value or "").split()):
                raise ValueError(f"an input binding needs its {what}")

    def matches(self, event: "InputEvent", target: str) -> bool:
        return (slug(self.modality) == slug(event.modality) and slug(self.name) == slug(event.name)
                and (self.target == "*" or slug(self.target) == slug(target)))

    def words_for(self, target: str) -> str:
        return " ".join(self.says.replace("{target}", target or "it").split())

    def describe(self) -> str:
        where = "" if self.target == "*" else f" on {self.target}"
        return f"{self.modality} '{self.name}'{where} -> \"{self.says}\""

    def to_dict(self) -> dict:
        return {"binding_id": self.binding_id, "modality": self.modality, "name": self.name, "says": self.says,
                "target": self.target, "declared_by": self.declared_by}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "InputBinding":
        return cls(**{k: str(data.get(k) or ("*" if k == "target" else "")) for k in
                      ("binding_id", "modality", "name", "says", "target", "declared_by")})


@dataclass(frozen=True)
class InputEvent:
    modality: str
    name: str
    device: str = ""
    position: "tuple[float, ...] | None" = None
    ray: "tuple[tuple[float, ...], tuple[float, ...]] | None" = None   # (origin, direction)
    frame: str = "ground"
    target: str = ""
    at: str = ""

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "InputEvent":
        position = data.get("position")
        if isinstance(position, Mapping):
            position = [position.get(k) for k in (("lat", "lon") if "lat" in position else ("x", "y", "z")) if position.get(k) is not None]
        ray = data.get("ray")
        modality = " ".join(str(data.get("modality") or data.get("type") or "").split()).lower()
        name = " ".join(str(data.get("name") or data.get("gesture") or modality).split()).lower()
        if not modality:
            raise ValueError("an input event names its modality (gesture, gaze, point, ...)")
        return cls(modality=modality, name=name, device=str(data.get("device") or ""),
                   position=tuple(float(v) for v in position) if position else None,
                   ray=(tuple(float(v) for v in ray["origin"]), tuple(float(v) for v in ray["direction"])) if ray else None,
                   frame=str(data.get("frame") or "ground"), target=str(data.get("target") or ""),
                   at=str(data.get("at") or datetime.now(timezone.utc).isoformat()))


class _Registry:
    def __init__(self, path: Path, key: str, factory, id_field: str) -> None:
        self._document = DeclaredDocument(path, key=key, audit=True)
        self._factory = factory
        self._id = id_field

    def all(self) -> list:
        found = []
        for item in self._document.load():
            try:
                found.append(self._factory.from_dict(item))
            except (KeyError, ValueError, TypeError):
                continue
        return found

    def put(self, item) -> Any:
        ident = slug(getattr(item, self._id))

        def change(items: list):
            items[:] = [i for i in items if slug(str(i.get(self._id, ""))) != ident]
            items.append(item.to_dict())
            return item
        return self._document.update(change)

    def remove(self, ident: str) -> bool:
        wanted = slug(ident)

        def change(items: list) -> bool:
            before = len(items)
            items[:] = [i for i in items if slug(str(i.get(self._id, ""))) != wanted]
            return len(items) < before
        return self._document.update(change)


class SpatialInteraction:
    """Anchors, bindings and the room's current referent, under the
    ecosystem root."""

    def __init__(self, root: "Path | str") -> None:
        root = Path(root)
        self.anchors = _Registry(root / "anchors.json", "anchors", Anchor, "name")
        self.bindings = _Registry(root / "input_bindings.json", "bindings", InputBinding, "binding_id")
        self._lock = threading.Lock()
        # Final integrated review: kept per person. What the owner just pointed
        # at is not what a member's "that" means - and not theirs to be told.
        self._referents: "dict[str, tuple[str, float]]" = {}

    def anchor(self, name: str) -> "Anchor | None":
        wanted = slug(name)
        return next((a for a in self.anchors.all() if a.key == wanted), None)

    def bind(self, modality: str, name: str, says: str, target: str = "*", *, declared_by: str = "") -> InputBinding:
        binding = InputBinding(uuid.uuid4().hex[:8], modality.strip().lower(), name.strip().lower(), says,
                               target or "*", declared_by)
        existing = next((b for b in self.bindings.all() if slug(b.modality) == slug(modality)
                         and slug(b.name) == slug(name) and slug(b.target) == slug(target or "*")), None)
        if existing is not None:
            binding = InputBinding(existing.binding_id, binding.modality, binding.name, says, binding.target, declared_by)
        return self.bindings.put(binding)

    # -- the referent: what was last pointed at or looked at --------------------

    def set_referent(self, name: str) -> None:
        with self._lock:
            self._referents[acting_person()] = (name, time.monotonic())

    def referent(self) -> "str | None":
        with self._lock:
            held = self._referents.get(acting_person())
            if held is None or time.monotonic() - held[1] > REFERENT_SECONDS:
                return None
            return held[0]

    def resolve_deixis(self, words: str) -> str:
        """``words`` with a demonstrative ("turn that off", "what is this?")
        replaced by the thing pointed at moments ago - unchanged otherwise."""
        target = self.referent()
        if not target or not _DEICTIC.search(words):
            return words
        return _DEICTIC.sub(f"the {target}", words, count=1)

    # -- finding what an event is aimed at -----------------------------------------

    def resolve_target(self, event: InputEvent, ecosystem: Any = None) -> "tuple[str, str]":
        """(target name, how it was found) - "" when it was aimed at nothing
        declared within reach."""
        if event.target:
            anchor = self.anchor(event.target)
            return (anchor.entity or anchor.name if anchor else event.target), "named"
        anchors = self.anchors.all()
        if event.ray is not None:
            best = None
            origin, direction = event.ray
            for anchor in anchors:
                if anchor.frame != event.frame:
                    continue
                distance, along = _ray_distance(origin, direction, anchor.position)
                if along > 0 and distance <= anchor.radius and (best is None or distance < best[0]):
                    best = (distance, anchor)
            if best is not None:
                return best[1].entity or best[1].name, f"pointed at {best[1].name}"
            return "", "the ray passes no anchor within reach"
        if event.position is None:
            return "", "no position or target"
        point = tuple(event.position)
        frame = event.frame
        spatial = getattr(ecosystem, "spatial", None)
        if spatial is not None and event.device and frame in ("image", "planar"):
            places = spatial.places(event.device, {"x": point[0], "y": point[1], "frame": "image"})
            if "ground" in places:
                point, frame = places["ground"], "ground"
        best = None
        for anchor in anchors:
            if anchor.frame != frame:
                continue
            distance = _distance(point, anchor.position, geo=frame == "geo")
            if distance <= anchor.radius and (best is None or distance < best[0]):
                best = (distance, anchor)
        if best is not None:
            return best[1].entity or best[1].name, f"at {best[1].name}"
        return "", "nothing declared within reach of that place"

    def handle(self, event: InputEvent, ecosystem: Any = None) -> dict:
        """Observe the event, find its target, set the referent when it points
        or looks, and return the words a binding says it stands for (to be said
        through the door by the caller), or none."""
        from src.services.observations.store import Observation

        target, how = self.resolve_target(event, ecosystem)
        if target and event.modality in ("point", "gaze", "select", "touch"):
            self.set_referent(target)
        if ecosystem is not None:
            at = datetime.now(timezone.utc)
            device = event.device or "input"
            ecosystem.observe([Observation(device, f"input.{slug(event.modality)}",
                                           f"{event.name}" + (f" -> {target}" if target else ""), observed_at=at,
                                           source="input")])
        binding = next((b for b in self.bindings.all() if b.matches(event, target)), None)
        return {"modality": event.modality, "name": event.name, "target": target, "how": how,
                "binding": binding.to_dict() if binding else None,
                "says": binding.words_for(target) if binding else "", "referent": self.referent()}


def _distance(a: Sequence[float], b: Sequence[float], *, geo: bool = False) -> float:
    if geo:
        from src.services.spatial.geometry import haversine_metres

        return haversine_metres((a[0], a[1]), (b[0], b[1]))
    size = min(len(a), len(b))
    return math.dist(tuple(a[:size]), tuple(b[:size]))


def _ray_distance(origin: Sequence[float], direction: Sequence[float], point: Sequence[float]) -> "tuple[float, float]":
    """(perpendicular distance from ``point`` to the ray, how far along it)."""
    size = min(len(origin), len(direction), len(point))
    o, d, p = (tuple(v[:size]) for v in (origin, direction, point))
    norm = math.sqrt(sum(c * c for c in d)) or 1.0
    unit = tuple(c / norm for c in d)
    rel = tuple(pc - oc for pc, oc in zip(p, o))
    along = sum(r * u for r, u in zip(rel, unit))
    closest = tuple(oc + along * u for oc, u in zip(o, unit))
    return math.dist(p, closest), along


def anchor_view(anchor: Anchor, ecosystem: Any, connections: Any = None) -> dict:
    """What an anchored surface shows now: its bound live view, resolved; or
    the latest of what it stands for."""
    shown: dict = {"anchor": anchor.to_dict(), "text": anchor.describe()}
    if anchor.surface.startswith("live:"):
        from src.services.views.live_views import resolve_view

        view = ecosystem.views.get(anchor.surface[len("live:"):])
        shown["view"] = resolve_view(view, ecosystem, connections) if view is not None else {
            "error": f"there is no live view called '{anchor.surface[5:]}'"}
    if anchor.entity:
        resolved = ecosystem.observations.resolve_entity(anchor.entity)
        latest = ecosystem.observations.latest(resolved) if resolved else {}
        shown["latest"] = {name: {"value": o.value, "unit": o.unit, "at": o.observed_at.isoformat()}
                           for name, o in latest.items()}
    return shown


def input_frames(watch: Any, ecosystem: Any, items: list) -> "str | None":
    """GM-04 -> GM-10: a device that streams input events (``frames_to="input"``)
    - each JSON item is handled as an input event, and bound words are said
    through the door the live server binds (``input_door``)."""
    import json

    interaction = getattr(ecosystem, "interaction", None)
    if interaction is None:
        return "no spatial interaction is part of this ecosystem"
    door = ecosystem.provider("input_door")
    handled, said = 0, 0
    for item in items:
        try:
            data = item.data if getattr(item, "data", None) is not None else json.loads(bytes(item.payload or b"").decode("utf-8"))
            event = InputEvent.from_dict({"device": watch.entity, **data})
        except (ValueError, TypeError, AttributeError):
            continue
        outcome = interaction.handle(event, ecosystem)
        handled += 1
        if outcome["says"] and door is not None:
            door(outcome["says"], event)
            said += 1
    return f"{handled} input event(s) from {watch.entity}" + (f", {said} said through the door" if said else "")


from src.services.automation.tick import register_frame_consumer  # noqa: E402

register_frame_consumer("input", input_frames, structured=True)
