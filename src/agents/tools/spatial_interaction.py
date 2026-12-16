"""The governed boundary to spatial interaction (GM-10): anchors placed in
space, what gestures, looks and points stand for, handling an input event,
and what was last pointed at.

Declaring an anchor or a binding is a governed write (audited by the
capability or the Control Center that calls it). Handling an event never acts
by itself: it returns the words the event stands for, and whoever called it
says them through the conversation door.
"""

from __future__ import annotations

import json
from typing import Any

from src.agents.tools.tool import Tool, ToolSpec, operation_changes_state
from src.services.interaction.spatial_input import Anchor, InputEvent

INTERACTION_TOOL = "spatial_interaction"
_OPERATIONS = ("list", "anchor", "remove_anchor", "bind", "unbind", "handle", "referent")
# Audit D3 (2026-12-14): the operations that only read. Asking what exists is
# never recorded as a consequential action; every other operation may change state.
_READS = frozenset({"list", "referent"})


class SpatialInteractionTool(Tool):
    administrative_changes = True

    def __init__(self, ecosystem: Any, *, owner_agent: str) -> None:
        self._ecosystem = ecosystem
        self._owner_agent = owner_agent

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=INTERACTION_TOOL,
            description=("Anchors placed in physical space (optionally showing a surface), what gestures, looks and "
                         "points stand for, handling one such input event, and what was last pointed at."),
            schema={"operation": str},
            optional={"content": str},
        )

    @property
    def _interaction(self):
        return self._ecosystem.interaction

    def changes_state(self, arguments) -> bool:
        return operation_changes_state(arguments, _READS)

    def run(self, **arguments: str) -> str:
        operation = str(arguments.get("operation") or "").strip().lower()
        raw = str(arguments.get("content") or "").strip()
        content = json.loads(raw) if raw else {}
        if operation not in _OPERATIONS:
            raise ValueError(f"unknown spatial_interaction operation {operation!r}; expected one of {', '.join(_OPERATIONS)}")
        return json.dumps(getattr(self, f"_{operation}")(content), default=str)

    def _list(self, content: dict) -> dict:
        return {"anchors": [{**a.to_dict(), "text": a.describe()} for a in self._interaction.anchors.all()],
                "bindings": [{**b.to_dict(), "text": b.describe()} for b in self._interaction.bindings.all()]}

    def _anchor(self, content: dict) -> dict:
        anchor = Anchor(name=str(content.get("name") or ""), frame=str(content.get("frame") or "ground"),
                        position=tuple(content.get("position") or ()), radius=float(content.get("radius") or 1.0),
                        source=str(content.get("source") or ""), entity=str(content.get("entity") or ""),
                        surface=str(content.get("surface") or ""),
                        declared_by=str(content.get("declared_by") or self._owner_agent))
        self._interaction.anchors.put(anchor)
        return {"anchor": anchor.to_dict(), "text": anchor.describe()}

    def _remove_anchor(self, content: dict) -> dict:
        return {"removed": self._interaction.anchors.remove(str(content.get("name") or ""))}

    def _bind(self, content: dict) -> dict:
        binding = self._interaction.bind(str(content.get("modality") or ""), str(content.get("name") or ""),
                                         str(content.get("says") or ""), str(content.get("target") or "*"),
                                         declared_by=str(content.get("declared_by") or self._owner_agent))
        return {"binding": binding.to_dict(), "text": binding.describe()}

    def _unbind(self, content: dict) -> dict:
        return {"removed": self._interaction.bindings.remove(str(content.get("binding_id") or ""))}

    def _handle(self, content: dict) -> dict:
        return self._interaction.handle(InputEvent.from_dict(content), self._ecosystem)

    def _referent(self, content: dict) -> dict:
        return {"referent": self._interaction.referent()}
