"""Authorised deployment (GM-08): a created artifact published to a declared
destination - planned, confirmed by a person, carried out, verified by reading
back what arrived, recorded, and reversible to any earlier exact version.

**Destinations are declared data.** The owner names each place an artifact
may go - a folder on this machine or a network share (a web server's root, a
synced drive), or any declared connection whose operation accepts a file -
with an optional public address to verify against. Nothing here knows what a
website, an app store or a game portal is; each is a destination of one of the
publisher kinds, and a new kind of place is one more registered publisher.

**Nothing is published without a yes.** ``plan`` only reads: which files of
which exact artifact version, to where, replacing what. The plan is shown to
the person through the one confirmation gate (conversation) or the Control
Center's confirmed, audited write; only then does ``deploy`` run.

**Verified, not assumed.** After publishing, every file is read back from the
destination (or from its declared public address) and its SHA-256 compared
with what was sent. A deployment whose files do not all match is recorded as
FAILED with each mismatch named - never as done.

**Reversible by version, not by backup.** Artifact versions never change, so
rolling back is publishing the version the previous successful deployment
published - exactly those bytes, through the same gate.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from src.services.declared_store import DeclaredDocument, slug

@dataclass(frozen=True)
class Destination:
    name: str
    kind: str                 # a registered publisher kind ("folder", "connection", ...)
    target: str               # the folder path, or "<connection>/<operation>"
    url: str = ""             # where the published files can be read back from, when public
    declared_by: str = ""
    declared_at: str = ""

    def __post_init__(self) -> None:
        name = " ".join(str(self.name or "").split())
        if not name:
            raise ValueError("a destination needs a name")
        if str(self.kind) not in _PUBLISHERS:
            raise ValueError(f"a destination is one of {', '.join(sorted(_PUBLISHERS))} - not '{self.kind}'")
        if not str(self.target or "").strip():
            raise ValueError("a destination needs a target (a folder, or <connection>/<operation>)")
        if self.url and not str(self.url).startswith(("http://", "https://")):
            raise ValueError("a destination's public address is an http(s) URL")
        object.__setattr__(self, "name", name)

    @property
    def key(self) -> str:
        return slug(self.name)

    def describe(self) -> str:
        where = {"folder": f"the folder {self.target}", "connection": f"'{self.target}'"}.get(self.kind, self.target)
        return f"{self.name}: {self.kind} -> {where}" + (f", readable at {self.url}" if self.url else "")

    def to_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "target": self.target, "url": self.url,
                "declared_by": self.declared_by, "declared_at": self.declared_at}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Destination":
        return cls(name=str(data["name"]), kind=str(data["kind"]), target=str(data["target"]),
                   url=str(data.get("url") or ""), declared_by=str(data.get("declared_by") or ""),
                   declared_at=str(data.get("declared_at") or ""))


class DestinationRegistry:
    def __init__(self, root: "Path | str") -> None:
        self._document = DeclaredDocument(Path(root) / "destinations.json", key="destinations", audit=True)

    def all(self) -> "list[Destination]":
        found = []
        for item in self._document.load():
            try:
                found.append(Destination.from_dict(item))
            except (KeyError, ValueError):
                continue
        return found

    def get(self, name: str) -> "Destination | None":
        wanted = slug(name)
        return next((d for d in self.all() if d.key == wanted), None)

    def declare(self, destination: Destination) -> Destination:
        def change(items: list) -> Destination:
            items[:] = [i for i in items if slug(i.get("name", "")) != destination.key]
            items.append(destination.to_dict())
            return destination
        return self._document.update(change)

    def remove(self, name: str) -> bool:
        wanted = slug(name)

        def change(items: list) -> bool:
            before = len(items)
            items[:] = [i for i in items if slug(i.get("name", "")) != wanted]
            return len(items) < before
        return self._document.update(change)


# -- what an artifact publishes as ---------------------------------------------------

def deployable_files(artifact: Any, version: "int | None" = None) -> "dict[str, bytes]":
    """The files one exact artifact version publishes as: a project's whole
    tree; a page or code its source under its own file name; anything else
    its own renditions."""
    from src.services.artifacts.models import CODE_EXTENSIONS, CodeContent, DocumentContent
    from src.services.artifacts.projects import PROJECT_TYPE, project_bytes

    chosen = artifact.latest if version is None else next((v for v in artifact.versions if v.version == int(version)), None)
    if chosen is None:
        raise ValueError(f"artifact {artifact.artifact_id} has no version {version}")
    if artifact.type == PROJECT_TYPE:
        return project_bytes(artifact, chosen.version)
    stem = slug(chosen.title, limit=40) or artifact.artifact_id
    if artifact.type == "code":
        code = CodeContent.from_json(Path(chosen.content_path).read_text(encoding="utf-8"))
        extension = CODE_EXTENSIONS.get(code.language, "txt")
        name = "index.html" if extension == "html" else f"{stem}.{extension}"
        return {name: code.source.encode("utf-8")}
    if artifact.type == "document":
        from src.providers.browser_artifact_runtime import looks_like_html

        document = DocumentContent.from_json(Path(chosen.content_path).read_text(encoding="utf-8"))
        body = "\n".join(section.body for section in document.sections)
        if looks_like_html(body):
            return {"index.html": body.encode("utf-8")}
    files = {}
    for fmt, path in dict(chosen.renditions).items():
        if Path(str(path)).is_file():
            files[f"{stem}.{fmt}"] = Path(str(path)).read_bytes()
    if not files:
        raise ValueError(f"'{chosen.title}' has no file to publish")
    return files


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# -- publishers: one per kind of place ---------------------------------------------------

@dataclass
class PublishContext:
    destination: Destination
    connections: Any = None
    previous_files: "tuple[str, ...]" = ()


@dataclass
class Publisher:
    """``publish(files, ctx)`` sends every file and returns per-file problems
    (empty when all went); ``read_back(paths, ctx)`` returns what is now at
    the destination ({path: bytes or None}); ``withdraw(paths, ctx)`` removes
    files an earlier deployment placed that the new one does not have."""

    kind: str
    publish: "Callable[[Mapping[str, bytes], PublishContext], dict[str, str]]"
    read_back: "Callable[[Sequence[str], PublishContext], dict[str, bytes | None]]"
    withdraw: "Callable[[Sequence[str], PublishContext], list[str]] | None" = None
    describes: str = ""


_PUBLISHERS: "dict[str, Publisher]" = {}


def register_publisher(publisher: Publisher) -> None:
    _PUBLISHERS[publisher.kind] = publisher


def publisher_kinds() -> "tuple[str, ...]":
    return tuple(sorted(_PUBLISHERS))


def _inside(root: Path, path: str) -> Path:
    from src.services.artifacts.projects import safe_path

    target = root.joinpath(*safe_path(path).split("/"))
    if root.resolve() not in target.resolve().parents:
        raise ValueError(f"'{path}' would leave the destination")
    return target


def _folder_publish(files: Mapping[str, bytes], ctx: PublishContext) -> "dict[str, str]":
    root = Path(ctx.destination.target).expanduser()
    root.mkdir(parents=True, exist_ok=True)
    problems = {}
    for path, data in files.items():
        try:
            target = _inside(root, path)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(target.name + ".publishing")
            temporary.write_bytes(data)
            temporary.replace(target)
        except (OSError, ValueError) as exc:
            problems[path] = str(exc)
    return problems


def _folder_read(paths: Sequence[str], ctx: PublishContext) -> "dict[str, bytes | None]":
    root = Path(ctx.destination.target).expanduser()
    found = {}
    for path in paths:
        try:
            target = _inside(root, path)
            found[path] = target.read_bytes() if target.is_file() else None
        except (OSError, ValueError):
            found[path] = None
    return found


def _folder_withdraw(paths: Sequence[str], ctx: PublishContext) -> "list[str]":
    root = Path(ctx.destination.target).expanduser()
    removed = []
    for path in paths:
        try:
            target = _inside(root, path)
        except ValueError:
            continue
        if target.is_file():
            target.unlink()
            removed.append(path)
    return removed


def _connection_of(ctx: PublishContext) -> "tuple[Any, str]":
    name, _sep, operation = ctx.destination.target.partition("/")
    connection = ctx.connections.get(name) if ctx.connections is not None else None
    if connection is None or connection.name != name:
        raise ValueError(f"'{name}' is not a connection this system has")
    if operation not in connection.supported_operations:
        raise ValueError(f"'{name}' declares no operation '{operation}'")
    return connection, operation


def _connection_publish(files: Mapping[str, bytes], ctx: PublishContext) -> "dict[str, str]":
    import base64

    from src.providers.connection import ConnectionStatus

    try:
        connection, operation = _connection_of(ctx)
    except ValueError as exc:
        return {path: str(exc) for path in files}
    problems = {}
    for path, data in files.items():
        from src.services.artifacts.projects import media_type_of

        result = connection.execute(operation, path=path, content_base64=base64.b64encode(data).decode("ascii"),
                                    sha256=_sha(data), media_type=media_type_of(path))
        if result.status is not ConnectionStatus.SUCCEEDED:
            problems[path] = f"{result.status.value}: {result.detail}"
    return problems


def _url_read(paths: Sequence[str], ctx: PublishContext) -> "dict[str, bytes | None]":
    import urllib.parse
    import urllib.request

    base = ctx.destination.url.rstrip("/") + "/"
    found = {}
    for path in paths:
        url = base + "/".join(urllib.parse.quote(part) for part in path.split("/"))
        try:
            with urllib.request.urlopen(url, timeout=15) as response:
                found[path] = response.read()
        except Exception:  # noqa: BLE001 - anything unreadable is "not there", named by the caller
            found[path] = None
    return found


def _connection_read(paths: Sequence[str], ctx: PublishContext) -> "dict[str, bytes | None]":
    if ctx.destination.url:
        return _url_read(paths, ctx)
    return {}       # nothing to read back from: the deployment is recorded as unverified, honestly


register_publisher(Publisher("folder", _folder_publish, _folder_read, _folder_withdraw,
                             "files written into a folder on this machine or a network share"))
register_publisher(Publisher("connection", _connection_publish, _connection_read, None,
                             "each file sent through a declared connection's operation (its own credential)"))


# -- the plan, the deployment, the history --------------------------------------------------

@dataclass(frozen=True)
class Plan:
    artifact_id: str
    version: int
    title: str
    destination: str
    files: "dict[str, str]"           # path -> sha256
    size: int
    replaces: "dict | None" = None    # the deployment it supersedes there, if any
    withdraws: "tuple[str, ...]" = ()

    def describe(self) -> str:
        replacing = (f", replacing '{self.replaces['title']}' v{self.replaces['version']} published "
                     f"{self.replaces['at'][:16].replace('T', ' ')} UTC" if self.replaces else "")
        listed = ", ".join(sorted(self.files)[:8]) + (f" and {len(self.files) - 8} more" if len(self.files) > 8 else "")
        gone = f"; {len(self.withdraws)} file(s) the earlier one placed will be removed" if self.withdraws else ""
        return (f"Publish '{self.title}' v{self.version} to '{self.destination}': {len(self.files)} file(s), "
                f"{self.size:,} bytes ({listed}){replacing}{gone}.")

    def to_dict(self) -> dict:
        return {"artifact_id": self.artifact_id, "version": self.version, "title": self.title,
                "destination": self.destination, "files": dict(self.files), "size": self.size,
                "replaces": self.replaces, "withdraws": list(self.withdraws), "text": self.describe()}


class DeploymentLog:
    def __init__(self, root: "Path | str") -> None:
        self._document = DeclaredDocument(Path(root) / "deployments.json", key="deployments")

    def all(self) -> "list[dict]":
        return self._document.load()

    def append(self, record: dict) -> dict:
        self._document.update(lambda items: items.append(record))
        return record

    def latest_good(self, destination: str, *, before: "str | None" = None) -> "dict | None":
        wanted = slug(destination)
        good = [d for d in self.all() if slug(d.get("destination", "")) == wanted and d.get("status") == "verified"
                and (before is None or d.get("deployment_id") != before)]
        return good[-1] if good else None

    def current(self, destination: str) -> "dict | None":
        wanted = slug(destination)
        live = [d for d in self.all() if slug(d.get("destination", "")) == wanted and d.get("status") in ("verified", "unverified")]
        return live[-1] if live else None


class Deployments:
    """Plans, deploys and rolls back, over the ecosystem root's declared
    destinations and deployment history."""

    def __init__(self, root: "Path | str", artifacts: Any, connections: Any = None) -> None:
        self.destinations = DestinationRegistry(root)
        self.log = DeploymentLog(root)
        self._artifacts = artifacts
        self._connections = connections

    def plan(self, artifact: Any, destination_name: str, version: "int | None" = None) -> Plan:
        destination = self.destinations.get(destination_name)
        if destination is None:
            known = ", ".join(d.name for d in self.destinations.all()) or "none declared yet"
            raise ValueError(f"there is no destination called '{destination_name}' (destinations: {known})")
        files = deployable_files(artifact, version)
        chosen = artifact.latest if version is None else next(v for v in artifact.versions if v.version == int(version))
        current = self.log.current(destination.name)
        withdraws = tuple(sorted(set(current.get("files", {})) - set(files))) if current else ()
        return Plan(artifact_id=artifact.artifact_id, version=chosen.version, title=chosen.title,
                    destination=destination.name, files={p: _sha(b) for p, b in files.items()},
                    size=sum(len(b) for b in files.values()),
                    replaces={k: current[k] for k in ("deployment_id", "title", "version", "at")} if current else None,
                    withdraws=withdraws)

    def deploy(self, artifact: Any, destination_name: str, version: int, *, by: str,
               expected: "Mapping[str, str] | None" = None) -> dict:
        """Carry out a confirmed plan. ``expected`` (the plan's checksums)
        refuses to publish anything other than what the person saw."""
        destination = self.destinations.get(destination_name)
        if destination is None:
            raise ValueError(f"there is no destination called '{destination_name}'")
        publisher = _PUBLISHERS.get(destination.kind)
        if publisher is None:
            raise ValueError(f"no publisher for '{destination.kind}' destinations is installed")
        files = deployable_files(artifact, version)
        sent = {p: _sha(b) for p, b in files.items()}
        if expected is not None and dict(expected) != sent:
            raise ValueError("the artifact's files are not the ones that were confirmed - nothing was published")
        current = self.log.current(destination.name)
        ctx = PublishContext(destination, self._connections, tuple(current.get("files", {})) if current else ())
        problems = publisher.publish(files, ctx)
        withdrawn: "list[str]" = []
        if not problems and current and publisher.withdraw is not None:
            stale = sorted(set(current.get("files", {})) - set(files))
            withdrawn = publisher.withdraw(stale, ctx) if stale else []
        back = publisher.read_back(sorted(files), ctx) if not problems else {}
        mismatches = {}
        for path, digest in sent.items():
            if path in problems:
                mismatches[path] = problems[path]
            elif path in back and back[path] is None:
                mismatches[path] = "not found at the destination after publishing"
            elif path in back and _sha(back[path]) != digest:
                mismatches[path] = "what arrived differs from what was sent"
        if problems or mismatches:
            status = "failed"
        elif len(back) == len(files):
            status = "verified"
        else:
            status = "unverified"
        record = {
            "deployment_id": uuid.uuid4().hex[:10], "artifact_id": artifact.artifact_id, "version": int(version),
            "title": next(v.title for v in artifact.versions if v.version == int(version)),
            "destination": destination.name, "kind": destination.kind, "files": sent,
            "status": status, "problems": mismatches, "withdrawn": withdrawn, "by": by,
            "url": destination.url, "at": datetime.now(timezone.utc).isoformat(),
            "verified_files": sum(1 for p in sent if p in back and back[p] is not None and _sha(back[p]) == sent[p]),
        }
        return self.log.append(record)

    def rollback_target(self, destination_name: str) -> "tuple[Any, int]":
        """The artifact and exact version the deployment before the current
        one published there."""
        current = self.log.current(destination_name)
        if current is None:
            raise ValueError(f"nothing has been published to '{destination_name}' yet")
        earlier = [d for d in self.log.all() if slug(d.get("destination", "")) == slug(destination_name)
                   and d.get("status") == "verified" and d.get("deployment_id") != current["deployment_id"]
                   and (d.get("artifact_id"), d.get("version")) != (current.get("artifact_id"), current.get("version"))]
        if not earlier:
            raise ValueError(f"'{destination_name}' has no earlier verified deployment to return to")
        target = earlier[-1]
        artifact = self._artifacts.get(target["artifact_id"])
        if artifact is None:
            raise ValueError(f"the artifact published before ({target['artifact_id']}) no longer exists")
        return artifact, int(target["version"])
