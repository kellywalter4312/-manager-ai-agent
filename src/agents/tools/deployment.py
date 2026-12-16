"""The governed boundary to authorised deployment (GM-08): declared
destinations, plans, publishing, verification, history and rollback.

``plan`` and every read change nothing. ``deploy`` publishes - and is only
ever invoked after a person confirmed the exact plan (the conversation's
confirmation gate, or the Control Center's confirmed, audited write); it
refuses files that differ from the ones confirmed. Only artifacts this agent
owns can be published.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from src.agents.tools.tool import Tool, ToolSpec, operation_changes_state
from src.services.deployment.deploy import Deployments, Destination, publisher_kinds

DEPLOYMENT_TOOL = "deployment"
_OPERATIONS = ("destinations", "declare", "remove", "plan", "deploy", "history", "rollback_plan")
# Audit D3 (2026-12-14): the operations that only read. Asking what exists is
# never recorded as a consequential action; every other operation may change state.
_READS = frozenset({"destinations", "plan", "history", "rollback_plan"})


class DeploymentTool(Tool):
    administrative_changes = True

    def __init__(self, root: Any, artifacts: Any, connections: Any, *, owner_agent: str) -> None:
        self._deployments = Deployments(root, artifacts, connections)
        self._artifacts = artifacts
        self._owner_agent = owner_agent

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=DEPLOYMENT_TOOL,
            description=("Publishing created artifacts to declared destinations: destinations, a plan of exactly "
                         "what would be published, publishing a confirmed plan (verified by reading it back), "
                         "history and rollback to an earlier exact version."),
            schema={"operation": str},
            optional={"content": str},
        )

    def changes_state(self, arguments) -> bool:
        return operation_changes_state(arguments, _READS)

    def run(self, **arguments: str) -> str:
        operation = str(arguments.get("operation") or "").strip().lower()
        raw = str(arguments.get("content") or "").strip()
        content = json.loads(raw) if raw else {}
        if operation not in _OPERATIONS:
            raise ValueError(f"unknown deployment operation {operation!r}; expected one of {', '.join(_OPERATIONS)}")
        return json.dumps(getattr(self, f"_{operation}")(content), default=str)

    def _owned(self, artifact_id: Any):
        artifact = self._artifacts.get(str(artifact_id or "").strip().lower())
        if artifact is None or artifact.owner_agent != self._owner_agent:
            raise ValueError(f"no artifact of mine found with id {artifact_id!r}")
        return artifact

    def _destinations(self, content: dict) -> dict:
        return {"destinations": [{**d.to_dict(), "text": d.describe()} for d in self._deployments.destinations.all()],
                "kinds": list(publisher_kinds())}

    def _declare(self, content: dict) -> dict:
        destination = Destination(name=str(content.get("name") or ""), kind=str(content.get("kind") or ""),
                                  target=str(content.get("target") or ""), url=str(content.get("url") or ""),
                                  declared_by=str(content.get("declared_by") or self._owner_agent),
                                  declared_at=datetime.now(timezone.utc).isoformat())
        self._deployments.destinations.declare(destination)
        return {"destination": destination.to_dict(), "text": destination.describe()}

    def _remove(self, content: dict) -> dict:
        return {"removed": self._deployments.destinations.remove(str(content.get("name") or ""))}

    def _plan(self, content: dict) -> dict:
        artifact = self._owned(content.get("artifact_id"))
        version = content.get("version")
        return self._deployments.plan(artifact, str(content.get("destination") or ""),
                                      int(version) if version else None).to_dict()

    def _deploy(self, content: dict) -> dict:
        artifact = self._owned(content.get("artifact_id"))
        record = self._deployments.deploy(artifact, str(content.get("destination") or ""), int(content["version"]),
                                          by=str(content.get("by") or self._owner_agent),
                                          expected=content.get("expected"))
        return {"deployment": record}

    def _history(self, content: dict) -> dict:
        wanted = str(content.get("destination") or "")
        items = [d for d in self._deployments.log.all()
                 if not wanted or d.get("destination", "").lower() == wanted.lower()]
        return {"deployments": items[-int(content.get("limit") or 20):]}

    def _rollback_plan(self, content: dict) -> dict:
        artifact, version = self._deployments.rollback_target(str(content.get("destination") or ""))
        if artifact.owner_agent != self._owner_agent:
            raise ValueError("the version published before belongs to another agent")
        return self._deployments.plan(artifact, str(content.get("destination") or ""), version).to_dict()
