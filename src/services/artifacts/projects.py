"""Multi-file project artifacts (GM-07): many files created, run, tested and
versioned as one unit, with assets imported from other artifacts.

**One more open content type, never a second store.** A project is an
ordinary artifact of type ``project`` in the one ``ArtifactStore`` - same
identity, same version chain, same owner, same workspace attribution - whose
content is a ``ProjectContent`` manifest and whose files live as a real
directory tree inside each version's own directory
(``<root>/<id>/v<N>/files/...``). Every version is a complete snapshot: a
change to one file is a new version of the whole project, so "version 3" always
means one exact, runnable set of files, and an earlier version is never edited.
Its rendition is the whole project as one zip.

**Files are paths, nothing else.** Nothing here knows what a game, a site or an
app is: a file is a relative path and its bytes. A path that could leave the
project (absolute, a drive, ``..``) is refused, so a project can never write or
serve anything outside its own directory.

**Assets keep their provenance.** A file imported from another artifact (a
picture, a 3D model, a recording, a document, written code) records which
artifact and which version it came from, and the project lists that artifact as
related - the same lineage ``related_artifact_ids`` gives every derived artifact.

**Checks are data.** What "works" means for a project is declared with it: CSS
selectors that must match at least so many elements, words the running page
must show, and that it must run without errors - tested by whatever runtime
runs it (``ArtifactRuntimeProvider.run_project``), never by code that knows the
project's subject.
"""

from __future__ import annotations

import hashlib
import io
import json
import mimetypes
import posixpath
import re
import shutil
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from src.services.artifacts.store import Artifact, ArtifactError, ArtifactStore

PROJECT_TYPE = "project"
MAX_FILES = 500
MAX_TOTAL_BYTES = 50 * 1024 * 1024
ENTRY_PREFERENCE = ("index.html", "index.htm", "main.html", "main.js", "index.js", "main.py", "app.py")
_TEXT_TYPES = ("text/", "application/json", "application/javascript", "image/svg+xml", "application/xml")
_DRIVE = re.compile(r"^[a-zA-Z]:")


def safe_path(path: str) -> str:
    """A project-relative POSIX path, or ValueError for one that could reach
    outside the project."""
    raw = str(path or "").strip().replace("\\", "/")
    if not raw or raw.startswith("/") or _DRIVE.match(raw):
        raise ValueError(f"'{path}' is not a path inside a project - give a relative path like 'src/main.js'")
    normal = posixpath.normpath(raw)
    if normal in (".", "") or normal.startswith("../") or normal == ".." or "/../" in f"/{normal}/":
        raise ValueError(f"'{path}' would leave the project")
    if any(part in ("", ".") for part in normal.split("/")):
        raise ValueError(f"'{path}' is not a clean path")
    return normal


def media_type_of(path: str) -> str:
    guessed, _ = mimetypes.guess_type(path)
    extension = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return {"js": "text/javascript", "mjs": "text/javascript", "glb": "model/gltf-binary",
            "gltf": "model/gltf+json", "webm": "video/webm", "md": "text/markdown",
            "py": "text/x-python", "ts": "text/plain"}.get(extension) or guessed or "application/octet-stream"


def is_text(path: str) -> bool:
    return media_type_of(path).startswith(_TEXT_TYPES)


@dataclass(frozen=True)
class ProjectFile:
    path: str
    size: int
    sha256: str
    media_type: str
    source: str = "written"          # written | imported:<artifact_id>@v<N> | carried (unchanged from the last version)

    def to_dict(self) -> dict:
        return {"path": self.path, "size": self.size, "sha256": self.sha256, "media_type": self.media_type,
                "source": self.source}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ProjectFile":
        return cls(path=str(data["path"]), size=int(data.get("size") or 0), sha256=str(data.get("sha256") or ""),
                   media_type=str(data.get("media_type") or ""), source=str(data.get("source") or "written"))


def _check(check: Mapping[str, Any]) -> dict:
    """One declared expectation: {"selector": css, "at_least": n} |
    {"text": words} | {"no_errors": true}."""
    if check.get("no_errors"):
        return {"no_errors": True}
    if str(check.get("selector") or "").strip():
        return {"selector": str(check["selector"]).strip(), "at_least": max(1, int(check.get("at_least") or 1))}
    if str(check.get("text") or "").strip():
        return {"text": " ".join(str(check["text"]).split())}
    raise ValueError("a check is a selector (with at_least), a text the page must show, or no_errors")


@dataclass(frozen=True)
class ProjectContent:
    title: str
    entry: str
    files: "tuple[ProjectFile, ...]"
    checks: "tuple[dict, ...]" = ()
    request: str = ""
    change: str = ""

    def __post_init__(self) -> None:
        if not " ".join(str(self.title or "").split()):
            raise ValueError("a project needs a title")
        if not self.files:
            raise ValueError("a project needs at least one file")
        paths = [f.path for f in self.files]
        if len(set(paths)) != len(paths):
            raise ValueError("a project cannot hold two files at the same path")
        if self.entry not in paths:
            raise ValueError(f"the entry '{self.entry}' is not one of the project's files")
        object.__setattr__(self, "checks", tuple(_check(c) for c in self.checks))

    def file(self, path: str) -> "ProjectFile | None":
        return next((f for f in self.files if f.path == path), None)

    def to_json(self) -> str:
        return json.dumps({"title": self.title, "entry": self.entry, "files": [f.to_dict() for f in self.files],
                           "checks": list(self.checks), "request": self.request, "change": self.change}, indent=2)

    @classmethod
    def from_json(cls, data: str) -> "ProjectContent":
        payload = json.loads(data)
        if not isinstance(payload, dict):
            raise ValueError("project content must be an object")
        return cls(title=str(payload.get("title", "")), entry=str(payload.get("entry", "")),
                   files=tuple(ProjectFile.from_dict(f) for f in payload.get("files") or ()),
                   checks=tuple(payload.get("checks") or ()), request=str(payload.get("request", "")),
                   change=str(payload.get("change", "")))

    def describe(self) -> str:
        size = sum(f.size for f in self.files)
        return (f"'{self.title}': {len(self.files)} file(s), {size:,} bytes, entry {self.entry}"
                + (f", {len(self.checks)} check(s)" if self.checks else ""))


def choose_entry(paths: Iterable[str], wanted: str = "") -> str:
    paths = list(paths)
    if wanted:
        wanted = safe_path(wanted)
        if wanted not in paths:
            raise ValueError(f"the entry '{wanted}' is not one of the project's files")
        return wanted
    for preferred in ENTRY_PREFERENCE:
        if preferred in paths:
            return preferred
    pages = sorted(p for p in paths if p.endswith((".html", ".htm")))
    return pages[0] if pages else sorted(paths)[0]


def _limits(files: Mapping[str, bytes]) -> None:
    if len(files) > MAX_FILES:
        raise ValueError(f"a project holds at most {MAX_FILES} files")
    total = sum(len(b) for b in files.values())
    if total > MAX_TOTAL_BYTES:
        raise ValueError(f"a project holds at most {MAX_TOTAL_BYTES // (1024 * 1024)} MB")


def _zip(files: Mapping[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(files):
            archive.writestr(path, files[path])
    return buffer.getvalue()


def _write_version(version_dir: Path, files: Mapping[str, bytes], sources: Mapping[str, str]) -> "tuple[ProjectFile, ...]":
    root = version_dir / "files"
    written = []
    for path in sorted(files):
        target = root.joinpath(*path.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(files[path])
        data = files[path]
        written.append(ProjectFile(path=path, size=len(data), sha256=hashlib.sha256(data).hexdigest(),
                                   media_type=media_type_of(path), source=sources.get(path, "written")))
    return tuple(written)


def create_project(
    store: ArtifactStore, *, owner_agent: str, title: str, files: Mapping[str, bytes], entry: str = "",
    checks: Sequence[Mapping[str, Any]] = (), sources: "Mapping[str, str] | None" = None,
    related_artifact_ids: "tuple[str, ...]" = (), request: str = "",
) -> Artifact:
    """A brand-new project at version 1."""
    clean = {safe_path(p): bytes(b) for p, b in files.items()}
    if not clean:
        raise ValueError("a project needs at least one file")
    _limits(clean)
    sources = {safe_path(p): s for p, s in dict(sources or {}).items()}
    artifact_id = uuid.uuid4().hex[:12]
    version_dir = store.artifact_dir(artifact_id) / "v1"
    version_dir.mkdir(parents=True, exist_ok=True)
    content = ProjectContent(title=title, entry=choose_entry(clean, entry), files=_write_version(version_dir, clean, sources),
                             checks=tuple(checks), request=request, change="created")
    (version_dir / "content.json").write_text(content.to_json(), encoding="utf-8")
    (version_dir / "rendition.zip").write_bytes(_zip(clean))
    return store.create(
        artifact_id=artifact_id, type=PROJECT_TYPE, owner_agent=owner_agent, title=title,
        content_path=(version_dir / "content.json").as_posix(),
        renditions={"zip": (version_dir / "rendition.zip").as_posix()},
        related_artifact_ids=tuple(dict.fromkeys(related_artifact_ids)),
        metadata={"content_kind": "project", "entry": content.entry, "files": str(len(content.files))},
    )


def read_project(artifact: Artifact, version: "int | None" = None) -> "tuple[ProjectContent, Path, Any]":
    """(manifest, files directory, the version) of a project artifact."""
    if artifact.type != PROJECT_TYPE:
        raise ArtifactError(f"artifact {artifact.artifact_id} is a {artifact.type}, not a project")
    chosen = artifact.latest if version is None else next((v for v in artifact.versions if v.version == int(version)), None)
    if chosen is None:
        raise ArtifactError(f"project {artifact.artifact_id} has no version {version}")
    content = ProjectContent.from_json(Path(chosen.content_path).read_text(encoding="utf-8"))
    return content, Path(chosen.content_path).parent / "files", chosen


def project_bytes(artifact: Artifact, version: "int | None" = None) -> "dict[str, bytes]":
    content, root, _ = read_project(artifact, version)
    found = {}
    for entry in content.files:
        path = root.joinpath(*entry.path.split("/"))
        if not path.is_file():
            raise ArtifactError(f"project file '{entry.path}' is missing on disk")
        found[entry.path] = path.read_bytes()
    return found


def revise_project(
    store: ArtifactStore, artifact: Artifact, *, put: "Mapping[str, bytes] | None" = None,
    remove: Iterable[str] = (), entry: "str | None" = None, checks: "Sequence[Mapping[str, Any]] | None" = None,
    sources: "Mapping[str, str] | None" = None, related_artifact_ids: "tuple[str, ...]" = (), change: str = "",
    title: "str | None" = None,
) -> Artifact:
    """The next version of the whole project: every file of the latest
    version carried over, then ``put`` written and ``remove`` dropped."""
    current, _root, latest = read_project(artifact)
    files = project_bytes(artifact)
    previous_sources = {f.path: f.source for f in current.files}
    removed = [safe_path(p) for p in remove]
    for path in removed:
        if path not in files:
            raise ValueError(f"the project has no file '{path}'")
        files.pop(path)
    new_sources = {p: ("carried" if previous_sources.get(p, "written") == "written" else previous_sources[p])
                   for p in files}
    for path, data in dict(put or {}).items():
        clean = safe_path(path)
        files[clean] = bytes(data)
        new_sources[clean] = "written"
    for path, source in dict(sources or {}).items():
        new_sources[safe_path(path)] = source
    if not files:
        raise ValueError("that would leave the project with no files")
    _limits(files)
    if entry is None:
        wanted = current.entry if current.entry in files else ""
    else:
        wanted = entry
    number = latest.version + 1
    version_dir = store.artifact_dir(artifact.artifact_id) / f"v{number}"
    if version_dir.exists():
        shutil.rmtree(version_dir)
    version_dir.mkdir(parents=True)
    content = ProjectContent(
        title=title or current.title, entry=choose_entry(files, wanted),
        files=_write_version(version_dir, files, new_sources),
        checks=tuple(current.checks if checks is None else checks), request=current.request, change=change,
    )
    (version_dir / "content.json").write_text(content.to_json(), encoding="utf-8")
    (version_dir / "rendition.zip").write_bytes(_zip(files))
    related = tuple(dict.fromkeys((*latest.related_artifact_ids, *related_artifact_ids)))
    return store.revise(
        artifact.artifact_id, title=title, content_path=(version_dir / "content.json").as_posix(),
        renditions={"zip": (version_dir / "rendition.zip").as_posix()}, related_artifact_ids=related,
        metadata={**dict(latest.metadata), "entry": content.entry, "files": str(len(content.files)),
                  "change": change[:200]},
    )


def asset_from_artifact(artifact: Artifact) -> "tuple[bytes, str]":
    """(bytes, file extension) an artifact contributes as a project asset:
    written code is its source; anything else its first real rendition."""
    from src.services.artifacts.models import CODE_EXTENSIONS, CodeContent

    if artifact.type == "code":
        code = CodeContent.from_json(Path(artifact.latest.content_path).read_text(encoding="utf-8"))
        return code.source.encode("utf-8"), CODE_EXTENSIONS.get(code.language, "txt")
    if artifact.type == PROJECT_TYPE:
        raise ArtifactError("a project is imported file by file, not as one asset")
    for fmt, path in dict(artifact.latest.renditions).items():
        if Path(str(path)).is_file():
            return Path(str(path)).read_bytes(), fmt
    raise ArtifactError(f"'{artifact.latest.title}' has no file to import")


def asset_name(artifact: Artifact, extension: str) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", artifact.latest.title.lower()).strip("-")[:40] or artifact.artifact_id
    if stem.endswith("-" + extension):
        stem = stem[: -len(extension) - 1]
    return f"{stem}.{extension}"
