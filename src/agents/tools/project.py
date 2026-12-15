"""The governed boundary to multi-file project artifacts (GM-07): create a
project from files and from other artifacts, change it file by file (each
change a new version of the whole project), import assets with their
provenance, run it in the configured artifact runtime, and test it against
its own declared checks.

Like every artifact tool, it acts only on artifacts its own agent owns, and
running or testing never changes the project - correcting one is a new
version, asked for.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from src.agents.tools.tool import Tool, ToolSpec, operation_changes_state
from src.services.artifacts.projects import (
    PROJECT_TYPE,
    asset_from_artifact,
    asset_name,
    create_project,
    project_bytes,
    read_project,
    revise_project,
    safe_path,
)
from src.services.artifacts.store import ArtifactError

PROJECT_TOOL = "project"
_OPERATIONS = ("projects", "create", "put", "remove", "import", "entry", "checks", "files", "read", "run", "test")
# Audit D3 (2026-12-14): the operations that only read. Asking what exists is
# never recorded as a consequential action; every other operation may change state.
_READS = frozenset({"projects", "checks", "files", "read"})


def _payload(item: Any) -> bytes:
    """A file's bytes from {"text": ...} or {"base64": ...} (or a bare string)."""
    if isinstance(item, str):
        return item.encode("utf-8")
    if isinstance(item, dict) and "base64" in item:
        return base64.b64decode(str(item["base64"]))
    if isinstance(item, dict) and "text" in item:
        return str(item["text"]).encode("utf-8")
    raise ValueError("a file is given as text or as {\"base64\": ...}")


class ProjectTool(Tool):
    def __init__(self, store: Any, runtime: Any, *, owner_agent: str) -> None:
        self._store = store
        self._runtime = runtime
        self._owner_agent = owner_agent

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name=PROJECT_TOOL,
            description=("Multi-file projects as one versioned artifact: create from files and other artifacts, "
                         "put/remove files, import assets with provenance, run in the artifact runtime and test "
                         "against the project's declared checks."),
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
            raise ValueError(f"unknown project operation {operation!r}; expected one of {', '.join(_OPERATIONS)}")
        return json.dumps(getattr(self, f"_{operation}")(content), default=str)

    # -- resolution ----------------------------------------------------------

    def _owned(self, artifact_id: str):
        artifact = self._store.get(str(artifact_id or "").strip().lower())
        if artifact is None or artifact.owner_agent != self._owner_agent:
            raise ArtifactError(f"no artifact of mine found with id {artifact_id!r}")
        return artifact

    def _project(self, reference: str):
        """A project of mine by id or by title (any case)."""
        reference = str(reference or "").strip()
        artifact = self._store.get(reference.lower())
        if artifact is not None and artifact.owner_agent == self._owner_agent and artifact.type == PROJECT_TYPE:
            return artifact
        wanted = " ".join(reference.lower().split())
        found = [a for a in self._store.all() if a.type == PROJECT_TYPE and a.owner_agent == self._owner_agent
                 and " ".join(a.latest.title.lower().split()) == wanted]
        if not found:
            raise ArtifactError(f"I have no project called {reference!r}")
        return max(found, key=lambda a: str(a.latest.created_at))

    def _summary(self, artifact) -> dict:
        content, _root, version = read_project(artifact)
        return {"project_id": artifact.artifact_id, "version": version.version, "title": content.title,
                "entry": content.entry, "files": [f.to_dict() for f in content.files], "checks": list(content.checks),
                "text": content.describe(), "related": list(version.related_artifact_ids)}

    # -- operations ------------------------------------------------------------

    def _projects(self, content: dict) -> dict:
        return {"projects": [self._summary(a) for a in self._store.all()
                             if a.type == PROJECT_TYPE and a.owner_agent == self._owner_agent]}

    def _imports(self, items: list) -> "tuple[dict, dict, list]":
        files, sources, related = {}, {}, []
        for item in items or ():
            item = {"artifact_id": item} if isinstance(item, str) else dict(item)
            artifact = self._owned(item["artifact_id"])
            data, extension = asset_from_artifact(artifact)
            path = safe_path(item.get("path") or asset_name(artifact, extension))
            files[path] = data
            sources[path] = f"imported:{artifact.artifact_id}@v{artifact.latest.version}"
            related.append(artifact.artifact_id)
        return files, sources, related

    def _create(self, content: dict) -> dict:
        files = {path: _payload(item) for path, item in dict(content.get("files") or {}).items()}
        imported, sources, related = self._imports(content.get("imports") or [])
        clash = set(files) & set(imported)
        if clash:
            raise ValueError(f"two files would share the path {sorted(clash)[0]!r}")
        files.update(imported)
        artifact = create_project(
            self._store, owner_agent=self._owner_agent, title=str(content.get("title") or "").strip(),
            files=files, entry=str(content.get("entry") or ""), checks=content.get("checks") or (),
            sources=sources, related_artifact_ids=tuple(related), request=str(content.get("request") or ""),
        )
        return self._summary(artifact)

    def _put(self, content: dict) -> dict:
        artifact = self._project(content.get("project"))
        files = {path: _payload(item) for path, item in dict(content.get("files") or {}).items()}
        paths = ", ".join(sorted(files))
        artifact = revise_project(self._store, artifact, put=files, change=str(content.get("change") or f"wrote {paths}"))
        return self._summary(artifact)

    def _remove(self, content: dict) -> dict:
        artifact = self._project(content.get("project"))
        paths = [str(p) for p in content.get("paths") or ()]
        artifact = revise_project(self._store, artifact, remove=paths, change=f"removed {', '.join(paths)}")
        return self._summary(artifact)

    def _import(self, content: dict) -> dict:
        artifact = self._project(content.get("project"))
        files, sources, related = self._imports(content.get("imports") or [])
        if not files:
            raise ValueError("name the artifact to import")
        artifact = revise_project(self._store, artifact, put=files, sources=sources, related_artifact_ids=tuple(related),
                                  change=f"imported {', '.join(sorted(files))}")
        return self._summary(artifact)

    def _entry(self, content: dict) -> dict:
        artifact = self._project(content.get("project"))
        entry = safe_path(str(content.get("entry") or ""))
        return self._summary(revise_project(self._store, artifact, entry=entry, change=f"entry is now {entry}"))

    def _checks(self, content: dict) -> dict:
        artifact = self._project(content.get("project"))
        checks = list(content.get("checks") or ())
        return self._summary(revise_project(self._store, artifact, checks=checks,
                                            change=f"{len(checks)} check(s) declared"))

    def _files(self, content: dict) -> dict:
        return self._summary(self._project(content.get("project")))

    def _read(self, content: dict) -> dict:
        artifact = self._project(content.get("project"))
        path = safe_path(str(content.get("path") or ""))
        files = project_bytes(artifact, content.get("version"))
        if path not in files:
            raise ValueError(f"the project has no file '{path}'")
        data = files[path]
        try:
            return {"path": path, "text": data.decode("utf-8")}
        except UnicodeDecodeError:
            return {"path": path, "size": len(data), "binary": True}

    def _run(self, content: dict) -> dict:
        artifact = self._project(content.get("project"))
        project, root, version = read_project(artifact, content.get("version"))
        probes = tuple(c["selector"] for c in project.checks if "selector" in c)
        texts = tuple(c["text"] for c in project.checks if "text" in c)
        observation = self._runtime.run_project(root=str(root), entry=project.entry, label=project.title,
                                                probes=probes, texts=texts)
        return {"project_id": artifact.artifact_id, "version": version.version, "title": project.title,
                "entry": project.entry, "engine": self._runtime.name, "ran": observation.ran,
                "clean": observation.clean, "errors": list(observation.errors),
                "observations": dict(observation.observations), "summary": observation.summary(),
                "detail": observation.detail}

    def _test(self, content: dict) -> dict:
        """Run, then judge the run against the project's own declared checks -
        plus the two every project is held to: it ran, and nothing it asked
        for was missing."""
        result = self._run(content)
        artifact = self._project(content.get("project"))
        project, _root, _version = read_project(artifact, content.get("version"))
        seen = result["observations"]
        verdicts = [{"check": "it runs", "passed": bool(result["ran"]), "observed": result["detail"]}]
        if result["ran"]:
            verdicts.append({"check": "every file it asks for is in the project",
                             "passed": not seen.get("missing_files"), "observed": seen.get("missing_files", 0)})
        for check in project.checks:
            if check.get("no_errors"):
                verdicts.append({"check": "no errors while running", "passed": result["ran"] and not result["errors"],
                                 "observed": len(result["errors"])})
            elif "selector" in check:
                count = seen.get(f"probe:{check['selector']}")
                verdicts.append({"check": f"at least {check['at_least']} '{check['selector']}'",
                                 "passed": isinstance(count, int) and count >= check["at_least"], "observed": count})
            elif "text" in check:
                shown = seen.get(f"text:{check['text']}")
                verdicts.append({"check": f"shows '{check['text']}'", "passed": shown is True, "observed": shown})
        passed = all(v["passed"] for v in verdicts)
        return {**result, "checks": verdicts, "passed": passed}
