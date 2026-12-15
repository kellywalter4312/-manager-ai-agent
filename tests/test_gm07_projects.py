"""GM-07: multi-file project artifacts - many files created, run, tested and
versioned as one unit, with assets imported from other artifacts and their
provenance kept.

The browser runtime is driven here through a double that behaves like a
browser where it matters: it really fetches the entry page and every file the
page refers to from the runtime's own loopback server, so a file the project
lacks is genuinely asked for and genuinely missing. One real run in the real
installed browser is included and skips (never silently passes) when this
suite's socket guard makes it impossible. Nothing a project is "for" appears
in src/."""

from __future__ import annotations

import json
import re
import urllib.request
import zipfile
from pathlib import Path

import pytest

from src.agents.tools.project import ProjectTool
from src.core.contracts import Task
from src.manager.brain import BrainAction, BrainDecision
from src.providers.browser.cdp_browser import PageReceipt, find_browser_executable
from src.providers.browser_artifact_runtime import BrowserArtifactRuntime
from src.providers.null_artifact_runtime import NullArtifactRuntime
from src.services.artifacts.projects import (
    ProjectContent,
    create_project,
    project_bytes,
    read_project,
    revise_project,
    safe_path,
)
from src.services.artifacts.store import ArtifactStore
from tests.gm_support import System, allow_loopback, isolate_owner_state  # noqa: F401

INDEX = ('<!doctype html><html><head><meta charset="utf-8"><title>Board</title>'
         '<link rel="stylesheet" href="css/look.css"></head><body><h1 id="title">Score</h1>'
         '<canvas id="pitch"></canvas><button id="go">Go</button>'
         '<img src="assets/mark.png"><script type="module" src="js/main.js"></script></body></html>')
MAIN = "import { start } from './engine.js';\nstart(document.getElementById('pitch'));\n"
ENGINE = "export function start(canvas) {\n  canvas.width = 10;\n}\n"
LOOK = "body { margin: 0 }\n"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


class FetchingBrowser:
    """Navigates by really fetching the page and every file it refers to
    (stylesheets, scripts, images, module imports) from the server it was
    pointed at; answers the report from what it fetched."""

    def __init__(self, *, errors=()):
        self.errors = list(errors)
        self.fetched: "list[str]" = []
        self.failures: "list[str]" = []
        self.page = ""

    def _get(self, url):
        import time
        import urllib.error

        for attempt in range(5):
            try:
                with urllib.request.urlopen(url, timeout=5) as response:
                    self.fetched.append(url)
                    return response.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as exc:   # the server's own finding - a file it does not have
                self.failures.append(f"{url}: {exc}")
                return ""
            except OSError as exc:
                # Windows refuses a client connection whose 4-tuple is still in
                # TIME_WAIT from a server that just held the same loopback port
                # (WinError 10048) - this double's client, not the runtime.
                self.failures.append(f"{url}: {exc}")
                time.sleep(0.2 * (attempt + 1))
        return ""

    def navigate(self, url: str, *, settle_seconds: float = 0.4) -> PageReceipt:
        base = url.rsplit("/", 1)[0] + "/"
        self.page = self._get(url)
        pending = re.findall(r'(?:src|href)="([^"]+)"', self.page)
        seen = set()
        while pending:
            ref = pending.pop()
            if ref in seen:
                continue
            seen.add(ref)
            body = self._get(base + ref)
            folder = ref.rsplit("/", 1)[0] + "/" if "/" in ref else ""
            pending += [folder + m.lstrip("./") for m in re.findall(r"from\s+'([^']+)'", body)]
        return PageReceipt(url=url, title="Board")

    def evaluate(self, expression: str):
        probes = json.loads(re.search(r"var probes = (\[.*?\]), texts", expression).group(1))
        texts = json.loads(re.search(r"texts = (\[.*?\]), shown", expression).group(1))
        observations = {"loaded": bool(self.page), "elements": self.page.count("<"), "controls": self.page.count("<button"),
                        "canvases": self.page.count("<canvas")}
        for probe in probes:
            tag = probe.lstrip("#")
            observations[f"probe:{probe}"] = self.page.count(f'id="{tag}"') if probe.startswith("#") else self.page.count(f"<{probe}")
        for text in texts:
            observations[f"text:{text}"] = text in re.sub(r"<[^>]+>", " ", self.page)
        return json.dumps({"errors": self.errors, "title": "Board", "observations": observations})

    def close(self):
        pass


def _files(**extra) -> dict:
    files = {"index.html": INDEX, "js/main.js": MAIN, "js/engine.js": ENGINE, "css/look.css": LOOK,
             "assets/mark.png": b"\x89PNG\r\n\x1a\n" + bytes(16)}
    files.update(extra)
    return {k: (v if isinstance(v, bytes) else v.encode()) for k, v in files.items()}


class TestPaths:
    @pytest.mark.parametrize("bad", ["/etc/passwd", "../up.txt", "a/../../b", "C:/x.txt", "", r"\\server\share"])
    def test_nothing_can_leave_the_project(self, bad):
        with pytest.raises(ValueError):
            safe_path(bad)

    def test_a_clean_relative_path_is_kept(self):
        assert safe_path("src\\engine.js") == "src/engine.js" and safe_path("./a/b.css") == "a/b.css"


class TestFilesInWords:
    def test_a_fence_names_its_file_by_path_by_its_own_first_line_or_by_language(self):
        from src.manager.ecosystem_capabilities import fenced_files

        text = ("```js/app.js\nlet a = 1;\n```\n```javascript\n// clock.js\nlet b = 2;\n```\n"
                "```html\n<p>x</p>\n```\n```text\nno name\n```")
        assert sorted(fenced_files(text)) == ["clock.js", "index.html", "js/app.js"]
        # A first line naming a path outside the project is not a name.
        assert fenced_files("```javascript\n// ../../escape.js\nx\n```") == {"main.js": "// ../../escape.js\nx\n"}


class TestVersionedAsOneUnit:
    def test_every_version_is_a_complete_snapshot(self, tmp_path):
        store = ArtifactStore(tmp_path)
        project = create_project(store, owner_agent="Scribe", title="Board", files=_files())
        content, root, version = read_project(project)
        assert version.version == 1 and content.entry == "index.html" and len(content.files) == 5
        assert (root / "js" / "engine.js").read_text() == ENGINE
        changed = revise_project(store, project, put={"js/engine.js": b"export function start(c) {}\n"},
                                 remove=["css/look.css"], change="leaner")
        assert changed.latest.version == 2 and changed.artifact_id == project.artifact_id
        assert "css/look.css" not in project_bytes(changed) and "css/look.css" in project_bytes(changed, 1)
        assert project_bytes(changed, 1)["js/engine.js"] == ENGINE.encode()      # v1 is never edited
        with zipfile.ZipFile(Path(changed.latest.renditions["zip"])) as archive:
            assert sorted(archive.namelist()) == ["assets/mark.png", "index.html", "js/engine.js", "js/main.js"]
        reloaded = ArtifactStore(tmp_path).get(project.artifact_id)      # persisted
        assert reloaded.latest.version == 2 and read_project(reloaded)[0].change == "leaner"

    def test_a_manifest_refuses_what_is_not_a_project(self):
        from src.services.artifacts.projects import ProjectFile

        with pytest.raises(ValueError, match="entry"):
            ProjectContent(title="x", entry="missing.html", files=(ProjectFile("index.html", 1, "", "text/html"),))
        with pytest.raises(ValueError, match="at least one file"):
            ProjectContent(title="x", entry="index.html", files=())
        with pytest.raises(ValueError):
            ProjectContent.from_json(json.dumps({"title": "x", "entry": "a", "files": [], "checks": [{"bogus": 1}]}))


class TestTheTool:
    def test_assets_are_imported_with_their_provenance(self, tmp_path):
        from src.agents.tools.code_assistant import CodeAssistantTool

        store = ArtifactStore(tmp_path)
        saved = json.loads(CodeAssistantTool(store, owner_agent="Scribe").run(operation="save", content=json.dumps(
            {"title": "Physics helper", "language": "javascript", "source": "export const g = 9.81;\n"})))
        tool = ProjectTool(store, NullArtifactRuntime(), owner_agent="Scribe")
        made = json.loads(tool.run(operation="create", content=json.dumps({
            "title": "Board", "files": {"index.html": INDEX}, "imports": [{"artifact_id": saved["artifact_id"], "path": "js/physics.js"}]})))
        imported = next(f for f in made["files"] if f["path"] == "js/physics.js")
        assert imported["source"] == f"imported:{saved['artifact_id']}@v1" and saved["artifact_id"] in made["related"]
        assert json.loads(tool.run(operation="read", content=json.dumps({"project": "board", "path": "js/physics.js"})))["text"].startswith("export")
        # Another agent's artifact is not mine to import.
        other = ProjectTool(store, NullArtifactRuntime(), owner_agent="Someone")
        with pytest.raises(Exception, match="no artifact of mine"):
            other.run(operation="create", content=json.dumps({"title": "x", "imports": [saved["artifact_id"]]}))

    def test_a_runtime_that_cannot_run_projects_says_so(self, tmp_path):
        store = ArtifactStore(tmp_path)
        tool = ProjectTool(store, NullArtifactRuntime(), owner_agent="Scribe")
        tool.run(operation="create", content=json.dumps({"title": "Board", "files": {"index.html": INDEX}}))
        tested = json.loads(tool.run(operation="test", content=json.dumps({"project": "Board"})))
        assert not tested["ran"] and not tested["passed"]
        assert tested["checks"][0] == {"check": "it runs", "passed": False, "observed": tested["detail"]}

    def test_run_serves_every_file_and_finds_what_is_missing(self, tmp_path, allow_loopback):
        store = ArtifactStore(tmp_path)
        browser = FetchingBrowser()
        tool = ProjectTool(store, BrowserArtifactRuntime(browser=browser, settle_seconds=0), owner_agent="Scribe")
        tool.run(operation="create", content=json.dumps({
            "title": "Board", "files": {k: {"base64": __import__("base64").b64encode(v).decode()} for k, v in _files().items()},
            "checks": [{"selector": "#pitch"}, {"text": "Score"}, {"no_errors": True}]}))
        tested = json.loads(tool.run(operation="test", content=json.dumps({"project": "Board"})))
        assert tested["passed"], (tested["checks"], browser.failures)
        assert any(u.endswith("/js/engine.js") for u in browser.fetched)       # a module import, resolved relatively
        # Remove a file the page needs: the run finds it, the test fails, and v1 still passes.
        tool.run(operation="remove", content=json.dumps({"project": "Board", "paths": ["js/engine.js"]}))
        broken = json.loads(tool.run(operation="test", content=json.dumps({"project": "Board"})))
        assert not broken["passed"] and broken["observations"]["missing_files"] == 1, (broken, browser.failures)
        assert any("js/engine.js" in e for e in broken["errors"])
        assert json.loads(tool.run(operation="test", content=json.dumps({"project": "Board", "version": 1})))["passed"]


# -- through the real system -----------------------------------------------------------

def _fetching(monkeypatch) -> FetchingBrowser:
    browser = FetchingBrowser()
    monkeypatch.setattr(BrowserArtifactRuntime, "_driver", lambda self: (browser, False))
    return browser


MESSAGE = (
    "make a project called Scoreboard from these files:\n"
    f"```index.html\n{INDEX}\n```\n"
    f"```js/main.js\n{MAIN}```\n"
    f"```js/engine.js\n{ENGINE}```\n"
    f"```css/look.css\n{LOOK}```"
)


class TestThroughTheRealSystem:
    def test_created_run_tested_changed_and_served_from_conversation(self, tmp_path, monkeypatch, allow_loopback):
        _fetching(monkeypatch)
        system = System(tmp_path)
        turn = system.say(MESSAGE)
        assert turn.capability == "project_artifact", turn.outcome
        # The picture the page asks for is not in the project yet - the test says so.
        assert "Project created: 'Scoreboard': 4 file(s)" in turn.outcome
        assert "FAIL - every file it asks for is in the project" in turn.outcome, turn.outcome
        # A picture shared in the conversation becomes the missing asset, provenance kept.
        from tests.test_gm05_spatial import _share

        picture = _share(system, "mark.png", b"\x89PNG\r\n\x1a\n" + bytes(32), "image/png")
        imported = system.say("add this picture to the Scoreboard project as assets/mark.png")
        assert imported.capability == "project_artifact" and "now v2" in imported.outcome, imported.outcome
        tested = system.say("test the Scoreboard project")
        assert tested.capability == "project_artifact" and "Ran v2" in tested.outcome, tested.outcome
        assert "FAIL" not in tested.outcome, tested.outcome
        project = next(a for a in system.runtime.artifacts.all() if a.type == "project")
        assert picture in project.latest.related_artifact_ids
        # Served as a set of files.
        from scripts.serve_ui import route

        live = __import__("tests.test_gm12_capture", fromlist=["_live"])._live(system)
        status, body, ctype = route(f"/project/{project.artifact_id}/", live)
        assert status == 200 and b"Score" in body and ctype.startswith("text/html")
        assert route(f"/project/{project.artifact_id}/js/engine.js", live)[1] == ENGINE.encode()
        assert route(f"/project/{project.artifact_id}/../artifacts.json", live)[0] == 404
        assert route(f"/project/{project.artifact_id}/v1/assets/mark.png", live)[0] == 404   # v1 never had it
        listing = system.say("what files are in the Scoreboard project?")
        assert "assets/mark.png" in listing.outcome and f"imported:{picture}@v1" in listing.outcome
        assert ("project_artifact", True) in system.audit()
        system.rebuild()
        assert "Scoreboard" in system.cc("projects")

    def test_the_control_center_builds_a_project_from_a_folder(self, tmp_path, monkeypatch, allow_loopback):
        _fetching(monkeypatch)
        folder = tmp_path / "site"
        for path, data in _files().items():
            (folder / path).parent.mkdir(parents=True, exist_ok=True)
            (folder / path).write_bytes(data)
        (folder / ".secret").write_text("never taken")
        system = System(tmp_path)
        out = system.cc(f"projects create Site from {folder}")
        assert out.startswith("Project created:") and "5 file(s)" in out, out
        assert system.cc("projects check Site selector #go").startswith("Project updated:")
        report = system.cc("projects test Site")
        assert "PASS at least 1 '#go'" in report and "FAIL" not in report, report
        assert ("admin.projects", True) in system.audit()

    def test_what_a_project_should_do_is_never_itself_a_request(self, tmp_path):
        """Found with the real local model: the description "shows the current
        time" was answered by current_datetime instead of building anything."""
        system = System(tmp_path)
        turn = system.say("build a multi-file project called Clock: an index.html page that loads a separate "
                          "clock.js script which shows the current time")
        assert turn.capability == "project_artifact", turn.outcome
        assert system.say("I'm starting a project called Bluebird at work").capability != "project_artifact"

    def test_half_brain_never_pretends_to_write_a_project(self, tmp_path):
        system = System(tmp_path)
        turn = system.say("build a multi-file project called Orbit that animates a planet around a star")
        assert turn.capability == "project_artifact"
        assert "needs a reasoning model" in turn.outcome and not [a for a in system.runtime.artifacts.all() if a.type == "project"]

    def test_full_brain_writes_runs_and_corrects_from_real_errors(self, tmp_path, monkeypatch, allow_loopback):
        """The handler with a reasoning model behind ``converse``: the files it
        writes keep their layout (BrainDecision.text), the project is run, and
        the real error is handed back once for a correction - a new version."""
        from src.manager.capabilities import CapabilityRequest
        from src.manager.ecosystem_capabilities import project_artifact

        browser = _fetching(monkeypatch)
        system = System(tmp_path)
        written = "```index.html\n<!doctype html><title>Orbit</title><canvas id=\"sky\"></canvas><script src=\"orbit.js\"></script>\n```\n" \
                  "```orbit.js\nfunction tick() {\n    return 1;\n}\nmissingCall();\n```"
        fixed = "```orbit.js\nfunction tick() {\n    return 1;\n}\n```"
        answers = iter([written, fixed])

        def converse(task, notes):
            text = next(answers)
            return BrainDecision(action=BrainAction.REPORT, reason=text, source="scripted", text=text)

        browser.errors = ["ReferenceError: missingCall is not defined"]
        original_navigate = browser.navigate

        def navigate(url, *, settle_seconds=0.4):
            # What this navigation itself loaded decides the error - read from
            # a snapshot, since reading appends to ``fetched``.
            start = len(browser.fetched)
            receipt = original_navigate(url, settle_seconds=settle_seconds)
            scripts = [u for u in browser.fetched[start:] if u.endswith(".js")]
            browser.errors = (["ReferenceError: missingCall is not defined"]
                              if any("missingCall" in browser._get(u) for u in scripts) else [])
            return receipt

        browser.navigate = navigate
        tools = system.manager.own_skills._tools if hasattr(system.manager.own_skills, "_tools") else None
        request = CapabilityRequest(task=Task(description="build a multi-file project called Orbit with a planet circling a star"),
                                    identity=system.runtime.identity, roster=lambda: (), own_name=system.runtime.identity.name,
                                    own_capabilities=(), tools=tools, converse=converse)
        result = project_artifact(request)
        assert result.succeeded, result.error
        assert "Corrected from the real errors" in result.output and "Ran v2" in result.output, result.output
        project = next(a for a in system.runtime.artifacts.all() if a.type == "project")
        assert project_bytes(project)["orbit.js"] == b"function tick() {\n    return 1;\n}\n"   # layout kept
        assert project.latest.version == 2


class TestOneRealRunInTheRealBrowser:
    def test_a_real_multi_file_project_runs_with_its_modules(self, tmp_path):
        import socket

        if find_browser_executable() is None:
            pytest.skip("no Chromium-based browser is installed on this machine")
        if getattr(socket.create_connection, "__name__", "") == "blocked":
            pytest.skip("this suite blocks every socket, loopback included - the real run is verified outside it")
        store = ArtifactStore(tmp_path)
        tool = ProjectTool(store, BrowserArtifactRuntime(), owner_agent="Scribe")
        tool.run(operation="create", content=json.dumps({"title": "Board", "files": {k: v.decode("latin-1") for k, v in _files().items()},
                                                         "checks": [{"selector": "#pitch"}, {"no_errors": True}]}))
        tested = json.loads(tool.run(operation="test", content=json.dumps({"project": "Board"})))
        assert tested["ran"] and tested["passed"], tested
