"""GM-08: authorised deployment - a created artifact published to a declared
destination only after a person confirms the exact plan, verified by reading
every file back, recorded, and rolled back to an exact earlier version.

Two kinds of destination are proven: a folder on this machine, and a declared
connection (a real local HTTP service that stores what it is sent and serves
it back at a public address) - the latter through that connection's own
declared operation. Nothing a destination is "for" appears in src/."""

from __future__ import annotations

import base64
import json
import threading
from pathlib import Path
from urllib.parse import unquote

import pytest

from src.core.contracts import Task
from src.manager.ecosystem_capabilities import bind_ecosystem, deployment_intent
from src.services.artifacts.projects import create_project, revise_project
from src.services.artifacts.store import ArtifactStore
from src.services.deployment.deploy import Deployments, Destination, deployable_files
from src.services.ecosystem_state import build_ecosystem_state
from tests.gm_support import Device, System, allow_loopback, isolate_owner_state, settings_for  # noqa: F401

PAGE = b"<!doctype html><title>Board</title><h1>Score</h1><script src='app.js'></script>"
APP = b"document.title += ' ready';\n"


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


def _project(store, owner="Scribe"):
    return create_project(store, owner_agent=owner, title="Board", files={"index.html": PAGE, "app.js": APP})


class TestTheService:
    def test_plan_publish_verify_withdraw_and_roll_back_in_a_folder(self, tmp_path):
        store = ArtifactStore(tmp_path / "artifacts")
        project = _project(store)
        site = tmp_path / "site"
        (site).mkdir()
        (site / "keep.txt").write_text("not ours")           # something the deployments never placed
        deployments = Deployments(tmp_path / "eco", store)
        deployments.destinations.declare(Destination("staging", "folder", str(site)))
        plan = deployments.plan(project, "staging")
        assert plan.version == 1 and sorted(plan.files) == ["app.js", "index.html"] and plan.replaces is None
        first = deployments.deploy(project, "staging", 1, by="owner", expected=plan.files)
        assert first["status"] == "verified" and first["verified_files"] == 2
        assert (site / "index.html").read_bytes() == PAGE
        # v2 drops app.js: the publish removes what the earlier one placed, and nothing else.
        project = revise_project(store, project, put={"index.html": b"<h1>Score v2</h1>"}, remove=["app.js"])
        plan2 = deployments.plan(project, "staging")
        assert plan2.withdraws == ("app.js",) and plan2.replaces["version"] == 1
        second = deployments.deploy(project, "staging", 2, by="owner", expected=plan2.files)
        assert second["status"] == "verified" and second["withdrawn"] == ["app.js"]
        assert not (site / "app.js").exists() and (site / "keep.txt").read_text() == "not ours"
        # Rolling back publishes exactly v1 again.
        artifact, version = deployments.rollback_target("staging")
        assert (artifact.artifact_id, version) == (project.artifact_id, 1)
        third = deployments.deploy(artifact, "staging", version, by="owner")
        assert third["status"] == "verified" and (site / "app.js").read_bytes() == APP
        assert [d["version"] for d in Deployments(tmp_path / "eco", store).log.all()] == [1, 2, 1]   # persisted

    def test_only_the_confirmed_files_are_ever_published(self, tmp_path):
        store = ArtifactStore(tmp_path / "artifacts")
        project = _project(store)
        deployments = Deployments(tmp_path / "eco", store)
        deployments.destinations.declare(Destination("staging", "folder", str(tmp_path / "site")))
        plan = deployments.plan(project, "staging")
        project = revise_project(store, project, put={"app.js": b"changed after the plan was shown"})
        with pytest.raises(ValueError, match="not the ones that were confirmed"):
            deployments.deploy(project, "staging", 2, by="owner", expected=plan.files)
        assert not (tmp_path / "site" / "index.html").exists()

    def test_a_path_cannot_leave_the_destination(self, tmp_path):
        from src.services.deployment.deploy import _inside

        with pytest.raises(ValueError):
            _inside(tmp_path, "../outside.txt")

    def test_destinations_are_validated(self):
        with pytest.raises(ValueError):
            Destination("x", "teleport", "anywhere")
        with pytest.raises(ValueError):
            Destination("x", "folder", "C:/site", url="ftp://nope")

    def test_what_any_artifact_publishes_as(self, tmp_path):
        from src.agents.tools.code_assistant import CodeAssistantTool

        store = ArtifactStore(tmp_path)
        saved = json.loads(CodeAssistantTool(store, owner_agent="Scribe").run(operation="save", content=json.dumps(
            {"title": "Landing page", "language": "html", "source": "<h1>hi</h1>"})))
        assert deployable_files(store.get(saved["artifact_id"])) == {"index.html": b"<h1>hi</h1>"}


class HostService:
    """A real local HTTP service: POST /upload/{path} stores a file sent as
    content_base64; GET /files/<path> serves it back. ``tamper`` serves
    something else, as a broken host would."""

    def __init__(self, *, tamper=False):
        self.stored: dict = {}
        host = self

        def upload(device, payload):
            return {"stored": True}

        def raw_files(handler, device):
            path = unquote(handler.path.split("?")[0][len("/files/"):])
            data = host.stored.get(path)
            if data is None:
                handler.send_response(404)
                handler.send_header("Content-Length", "0")
                handler.end_headers()
                return
            data = data + b"!" if tamper else data
            handler.send_response(200)
            handler.send_header("Content-Length", str(len(data)))
            handler.end_headers()
            handler.wfile.write(data)

        self.device = Device(post={}, raw={})
        original = self.device.server.RequestHandlerClass

        class Handler(original):
            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                path = unquote(self.path.split("?")[0][len("/upload/"):])
                host.stored[path] = base64.b64decode(body["content_base64"])
                reply = json.dumps({"stored": path, "sha256": body.get("sha256")}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def do_GET(self):
                raw_files(self, host.device)

        self.device.server.RequestHandlerClass = Handler
        self.url = self.device.url

    def close(self):
        self.device.close()


class TestTheAskIsRecognisedByItsShape:
    def test_only_declared_destinations_are_claimed(self, tmp_path):
        ecosystem = build_ecosystem_state(settings_for(tmp_path))
        Deployments(ecosystem.root, None).destinations.declare(Destination("staging", "folder", str(tmp_path / "s")))
        bind_ecosystem(ecosystem)
        claims = lambda text: deployment_intent(Task(description=text))
        assert claims("publish the Board project to staging")
        assert claims("roll back staging")
        assert claims("what is deployed where? show my deployments")
        assert not claims("publish my thoughts on the matter")
        assert not claims("deploy the troops to the front")


class TestThroughTheRealSystem:
    def test_publish_is_planned_confirmed_verified_and_audited_in_conversation(self, tmp_path, monkeypatch):
        system = System(tmp_path)
        site = tmp_path / "public_site"
        turn = system.say(f"add a destination called staging that publishes to the folder {site}")
        assert turn.capability == "deployment" and turn.outcome.startswith("Destination set:"), turn.outcome
        project = _project(system.runtime.artifacts, owner=system.runtime.identity.name)
        asked = system.say("publish the Board project to staging")
        assert asked.capability == "deployment" and "Proceed? (yes/no)" in asked.outcome, asked.outcome
        assert not site.exists()                                     # nothing happens before the yes
        done = system.say("yes")
        assert "read every one of its 2 file(s) back - all match" in done.outcome, done.outcome
        assert (site / "index.html").read_bytes() == PAGE
        # "no" changes nothing.
        revise_project(system.runtime.artifacts, project, put={"index.html": b"<h1>v2</h1>"})
        system.say("publish the Board project to staging")
        refused = system.say("no")
        assert "nothing was changed" in refused.outcome and (site / "index.html").read_bytes() == PAGE
        listing = system.say("what is deployed where?")
        assert "staging" in listing.outcome and "v1 -> staging: verified" in listing.outcome, listing.outcome
        assert ("deployment", True) in system.audit()
        system.rebuild()
        assert "staging" in system.cc("deploy")

    def test_a_connection_destination_is_verified_at_its_public_address(self, tmp_path, allow_loopback):
        host = HostService()
        try:
            system = System(tmp_path)
            assert "declared" in system.cc(f"services host declare {host.url} upload:POST:/upload/{{path}}:open:path:path:required").lower()
            assert system.cc(f"deploy destination add live connection host/upload url {host.url}/files").startswith("Destination set:")
            project = _project(system.runtime.artifacts, owner=system.runtime.identity.name)
            out = system.cc(f"deploy {project.artifact_id} to live")
            assert out.startswith("Deployed:") and "verified, 2/2" in out, out
            assert host.stored["index.html"] == PAGE
            assert ("admin.deploy", True) in system.audit()
        finally:
            host.close()

    def test_a_host_that_serves_something_else_is_a_failed_deployment(self, tmp_path, allow_loopback):
        host = HostService(tamper=True)
        try:
            system = System(tmp_path)
            assert "declared" in system.cc(f"services host declare {host.url} upload:POST:/upload/{{path}}:open:path:path:required").lower()
            system.cc(f"deploy destination add live connection host/upload url {host.url}/files")
            project = _project(system.runtime.artifacts, owner=system.runtime.identity.name)
            out = system.cc(f"deploy {project.artifact_id} to live")
            assert out.startswith("FAILED") and "differs from what was sent" in out, out
            assert ("admin.deploy", False) in system.audit()
        finally:
            host.close()

    def test_a_specialist_cannot_publish(self, tmp_path):
        from src.manager.capabilities import MANAGER_CAPABILITIES

        assert MANAGER_CAPABILITIES["deployment"].authority == "manager"
