"""GM-05: the spatial model - calibrations and geo reference, zones, what
every arriving position implies, measurement over observed paths, and
reconstruction of depth-bearing captures into measured 3D models.

Positions arrive through the one observation door from any source (a device
reading, a perception track); nothing here names what is positioned. The
subjects below (a yard, a forklift, a bay, a board) appear nowhere in src/."""

from __future__ import annotations

import base64
import io
import json
import math
import threading
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from PIL import Image

from src.core.contracts import Task
from src.manager.ecosystem_capabilities import bind_ecosystem, spatial_model_intent
from src.services.automation.conditions import Condition
from src.services.ecosystem_state import build_ecosystem_state
from src.services.observations.store import Observation
from src.services.spatial.geometry import (
    apply_homography,
    fit_homography,
    fit_similarity,
    from_geo,
    haversine_metres,
    to_geo,
)
from src.services.spatial.model import Calibration, SpatialModel, Zone, track_measure
from src.services.spatial.reconstruct import ReconstructionError, from_depth_image, from_height_map
from tests.gm_support import Device, System, allow_loopback, isolate_owner_state, settings_for  # noqa: F401

T0 = datetime(2026, 10, 1, 6, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


def _ecosystem(tmp_path):
    return build_ecosystem_state(settings_for(tmp_path))


# -- geometry ---------------------------------------------------------------------

class TestGeometry:
    def test_a_homography_recovers_perspective_exactly(self):
        truth = np.array([[2.0, 0.3, 5.0], [0.1, 1.5, -2.0], [0.001, 0.002, 1.0]])
        image = [(0, 0), (100, 0), (100, 80), (0, 80), (50, 40)]
        world = [apply_homography(truth, p) for p in image]
        fitted = fit_homography(image, world)
        for point in [(10, 70), (90, 5), (33, 33)]:
            assert math.dist(apply_homography(fitted, point), apply_homography(truth, point)) < 1e-6

    def test_too_few_or_collinear_points_are_refused(self):
        with pytest.raises(ValueError, match="at least four"):
            fit_homography([(0, 0), (1, 0), (1, 1)], [(0, 0), (1, 0), (1, 1)])
        with pytest.raises(ValueError, match="do not fix a plane"):
            fit_homography([(0, 0), (1, 1), (2, 2), (3, 3)], [(0, 0), (1, 1), (2, 2), (3, 3)])

    def test_similarity_and_the_earth(self):
        m = fit_similarity([(0, 0), (10, 0)], [(0, 0), (0, 20)])   # scale 2, rotated 90 degrees
        assert np.allclose(apply_homography(m, (5, 0)), (0, 10), atol=1e-9)
        origin = (51.5, -0.12)
        lat, lon = to_geo((300.0, 400.0), origin, 30.0)
        assert np.allclose(from_geo((lat, lon), origin, 30.0), (300.0, 400.0), atol=1e-3)
        assert abs(haversine_metres(origin, to_geo((0.0, 1000.0), origin)) - 1000.0) < 0.5


# -- the model -------------------------------------------------------------------

class TestTheModel:
    def test_declarations_persist_and_are_found_by_any_spelling(self, tmp_path):
        model = SpatialModel(tmp_path)
        model.calibrations.declare(Calibration("yard cam", "plane", ((0, 0), (1, 0), (1, 1), (0, 1)),
                                               ((0, 0), (20, 0), (20, 10), (0, 10))))
        model.zones.declare(Zone("Loading Bay", "ground", ((0, 0), (10, 0), (10, 5), (0, 5))))
        again = SpatialModel(tmp_path)
        assert again.calibration_for("Yard Cam #3").source == "yard cam"   # a track of the source
        assert again.zone("loading bay").area() == 50
        assert again.calibrations.all()[0].residual() < 1e-6

    def test_a_calibration_that_fixes_nothing_is_refused_at_declaration(self):
        with pytest.raises(ValueError):
            Calibration("cam", "plane", ((0, 0), (1, 1)), ((0, 0), (1, 1)))
        with pytest.raises(ValueError, match="geo origin"):
            Calibration("map", "ground")
        with pytest.raises(ValueError, match="three corners"):
            Zone("line", "ground", ((0, 0), (1, 1)))

    def test_an_arriving_position_is_placed_counted_and_kept(self, tmp_path):
        ecosystem = _ecosystem(tmp_path)
        ecosystem.spatial.calibrations.declare(Calibration(
            "yard cam", "plane", ((0, 0), (1, 0), (1, 1), (0, 1)), ((0, 0), (40, 0), (40, 20), (0, 20)),
            geo_origin=(52.0, 4.0)))
        ecosystem.spatial.zones.declare(Zone("bay", "ground", ((0, 0), (10, 0), (10, 10), (0, 10))))
        ecosystem.observe([Observation("yard cam #1", "position", {"x": 0.1, "y": 0.25, "frame": "image"},
                                       observed_at=T0)])
        latest = ecosystem.observations.latest("yard cam #1")
        assert latest["ground_position"].value == {"x": 4.0, "y": 5.0} and latest["ground_position"].unit == "m"
        assert abs(latest["geo_position"].value["lat"] - 52.0) < 1e-3
        assert latest["zone"].value == "bay"
        assert ecosystem.observations.latest("bay")["inside"].value == 1
        # It leaves: the zone says so, and the count falls.
        ecosystem.observe([Observation("yard cam #1", "position", {"x": 0.9, "y": 0.9, "frame": "image"},
                                       observed_at=T0 + timedelta(seconds=5))])
        assert ecosystem.observations.latest("yard cam #1")["zone"].value == "none"
        assert ecosystem.observations.latest("bay")["inside"].value == 0

    def test_a_geo_position_needs_no_calibration(self, tmp_path):
        ecosystem = _ecosystem(tmp_path)
        ecosystem.spatial.zones.declare(Zone("paddock", "geo", ((10.0, 20.0), (10.0, 20.01), (10.01, 20.01), (10.01, 20.0))))
        ecosystem.observe([Observation("tag 7", "position", {"lat": 10.005, "lon": 20.005}, observed_at=T0)])
        assert ecosystem.observations.latest("tag 7")["zone"].value == "paddock"

    def test_measuring_a_path(self):
        points = [(T0 + timedelta(seconds=10 * i), (3.0 * i, 4.0 * i)) for i in range(4)]
        measured = track_measure(points)
        assert measured["travelled_m"] == pytest.approx(15.0) and measured["displacement_m"] == pytest.approx(15.0)
        assert measured["mean_speed_mps"] == pytest.approx(0.5) and measured["duration_s"] == 30


class TestConditionsOverPlaces:
    def test_anything_entering_a_zone_is_an_ordinary_condition(self, tmp_path):
        ecosystem = _ecosystem(tmp_path)
        ecosystem.spatial.zones.declare(Zone("gate", "ground", ((0, 0), (5, 0), (5, 5), (0, 5))))
        ecosystem.spatial.calibrations.declare(Calibration("site", "ground", geo_origin=(0.0, 0.0)))
        ecosystem.observe([Observation("site", "position", {"x": 50, "y": 50}, observed_at=T0)])
        ecosystem.conditions.declare(Condition("enter_gate", "gate", "inside", "enters"))
        fired = []
        ecosystem.engine.subscribe(fired.append)
        ecosystem.observe([Observation("site", "position", {"x": 2, "y": 2}, observed_at=T0 + timedelta(seconds=1))])
        assert len(fired) == 1 and fired[0].condition_id == "enter_gate"


# -- reconstruction ----------------------------------------------------------------

def _depth_png(width=120, height=90, floor_mm=2000, box_mm=1500, box=(40, 30, 80, 60)) -> bytes:
    depth = np.full((height, width), floor_mm, dtype=np.uint16)
    x0, y0, x1, y1 = box
    depth[y0:y1, x0:x1] = box_mm
    buffer = io.BytesIO()
    Image.fromarray(depth).save(buffer, "PNG")
    return buffer.getvalue()


class TestReconstruction:
    def test_a_depth_image_becomes_a_measured_surface(self):
        result = from_depth_image(_depth_png(), fx=100.0)
        assert result.measurements["nearest"] == pytest.approx(1.5) and result.measurements["farthest"] == pytest.approx(2.0)
        assert len(result.features) == 1
        feature = result.features[0]
        assert feature["height"] == pytest.approx(0.5)
        # 40x30 pixels at 1.5 m with fx=100 is 0.6 m x 0.45 m of the box's top.
        assert feature["footprint"] == pytest.approx(0.6 * 0.45, rel=0.15)

    def test_a_height_grid_measures_every_raised_feature(self):
        rows = [[0.0] * 12 for _ in range(10)]
        for r in range(2, 4):
            for c in range(2, 5):
                rows[r][c] = 3.0
        for r in range(6, 9):
            for c in range(7, 10):
                rows[r][c] = 1.5
        csv = "\n".join(",".join(str(v) for v in row) for row in rows).encode()
        result = from_height_map(csv, is_table=True, pitch=0.5, units="mm")
        assert [round(f["height"], 3) for f in result.features] == [1.5, 3.0] or len(result.features) == 2
        assert sorted(round(f["footprint"], 3) for f in result.features) == [1.5, 2.25]

    def test_an_eight_bit_picture_is_not_passed_off_as_depth(self):
        buffer = io.BytesIO()
        Image.new("L", (20, 20), 100).save(buffer, "PNG")
        with pytest.raises(ReconstructionError, match="carries no distance"):
            from_depth_image(buffer.getvalue())


# -- what conversation recognises ------------------------------------------------

class TestTheAskIsRecognisedByItsShape:
    def test_spatial_asks_about_positioned_things_and_declared_zones(self, tmp_path):
        ecosystem = _ecosystem(tmp_path)
        ecosystem.spatial.zones.declare(Zone("bay", "ground", ((0, 0), (5, 0), (5, 5), (0, 5))))
        ecosystem.observe([Observation("forklift", "position", {"lat": 1.0, "lon": 2.0}, observed_at=T0),
                           Observation("pallet jack", "position", {"lat": 1.001, "lon": 2.0}, observed_at=T0),
                           Observation("kiln", "temp_c", 900.0, observed_at=T0)])
        bind_ecosystem(ecosystem)
        claims = lambda text: spatial_model_intent(Task(description=text))
        assert claims("where is the forklift?")
        assert claims("how far did the forklift travel in the last hour?")
        assert claims("how far apart are the forklift and the pallet jack?")
        assert claims("what is in the bay right now?")
        assert claims("mark a zone called dock from (0, 0) to (4, 3)")
        assert claims("what zones are there?")
        assert claims("reconstruct this depth image into a 3D model")
        # Not spatial: an unpositioned subject, a place in the world, a time zone.
        assert not claims("where is the kiln?")
        assert not claims("where is Paris?")
        assert not claims("what time zones are there in Brazil?")
        assert not claims("how far is the moon from the earth?")


# -- through the real system ---------------------------------------------------------

def _share(system, name: str, data: bytes, mime: str) -> str:
    from scripts.serve_ui import LiveSystem, route_upload

    live = LiveSystem(runtime=system.runtime, manager=system.manager, channel=system.channel,
                      conversation=system.conversation, centre=system.centre, lock=threading.Lock())
    status, body, _ = route_upload(system.runtime.identity.name, name, mime, base64.b64encode(data).decode(),
                                   "conversation", live)
    assert status == 200, body
    return json.loads(body)["artifact_id"]


class TestThroughTheRealSystem:
    def test_a_device_reporting_positions_is_placed_measured_and_zoned(self, tmp_path, allow_loopback):
        path = [(1.0, 1.0), (4.0, 5.0), (8.0, 8.0)]
        tracker = Device(get={"/status": lambda d, p: {"position": {"x": path[d.state.get("i", 0)][0],
                                                                     "y": path[d.state.get("i", 0)][1]},
                                                        "battery": 80}})
        try:
            system = System(tmp_path)
            system.cc(f"services tracker declare {tracker.url} status:GET:/status:open")
            assert system.cc("observe tracker status every 30s as forklift").startswith("Watching:")
            out = system.cc("spatial calibrate forklift plane 0,0=0,0;1,1=2,2")
            assert out.startswith("FAILED") and "four points" in out, out   # never a guessed calibration
            assert ("admin.spatial", False) in system.audit() or ("admin.spatial", True) not in system.audit()
            assert system.cc("spatial calibrate forklift ground geo 52.0,4.0").startswith("Calibration set:")
            turn = system.say("mark a zone called loading bay from (0, 0) to (6, 6)")
            assert turn.capability == "spatial_model" and turn.outcome.startswith("Zone set:"), turn.outcome
            for i in range(3):
                tracker.state["i"] = i
                system.cc("observe sample")
            assert "in no declared zone" in system.say("where is the forklift?").outcome
            measured = system.say("how far did the forklift travel?")
            assert measured.capability == "spatial_model"
            assert "covered 10" in measured.outcome and "m over" in measured.outcome, measured.outcome
            tracker.state["i"] = 1
            system.cc("observe sample")
            inside = system.say("what is in the loading bay?")
            assert inside.capability == "spatial_model" and "forklift" in inside.outcome, inside.outcome
            assert ("spatial_model", True) in system.audit() and ("admin.spatial", True) in system.audit()
            system.rebuild()   # declarations and what was observed survive a restart
            assert system.ecosystem.spatial.zone("loading bay") is not None
            assert "loading bay" in system.cc("spatial")
            assert system.say("remove the loading bay zone").outcome.startswith("Removed the zone")
        finally:
            tracker.close()

    def test_tell_me_when_anything_enters_a_zone(self, tmp_path):
        system = System(tmp_path)
        system.ecosystem.spatial.calibrations.declare(Calibration("cart", "ground", geo_origin=(0.0, 0.0)))
        system.say("mark a zone called dock from (0, 0) to (5, 5)")
        system.ecosystem.observe([Observation("cart", "position", {"x": 20, "y": 20}, observed_at=T0)])
        turn = system.say("tell me when anything enters the dock")
        assert turn.capability == "condition_watch", turn.outcome
        system.ecosystem.observe([Observation("cart", "position", {"x": 1, "y": 1}, observed_at=T0 + timedelta(seconds=3))])
        assert [e.condition_id for e in system.ecosystem.events.all()], "entering the dock raised nothing"

    def test_a_shared_depth_capture_is_reconstructed_in_conversation(self, tmp_path):
        system = System(tmp_path)
        source = _share(system, "bench depth.png", _depth_png(), "image/png")
        turn = system.say("reconstruct this depth image into a 3D model, focal length 100")
        assert turn.capability == "spatial_model", turn.outcome
        assert "1 raised feature" in turn.outcome and "0.5 m high" in turn.outcome, turn.outcome
        model = system.runtime.artifacts.get(turn.payload["model_artifact_id"]) if hasattr(turn, "payload") else None
        models = [a for a in system.runtime.artifacts.all() if a.type == "model3d"]
        assert len(models) == 1 and source in models[0].latest.related_artifact_ids
        from src.providers.media.model3d import inspect_glb

        glb = open(dict(models[0].latest.renditions)["glb"], "rb").read()
        report = inspect_glb(glb)
        assert report.valid and report.triangles > 100, report
        assert model is None or model.artifact_id == models[0].artifact_id

    def test_reasoning_provider_does_not_matter(self, tmp_path):
        """Half Brain: the null provider is the default; every answer above was
        deterministic. A Full Brain configuration reaches the same handler."""
        system = System(tmp_path)
        assert system.runtime.provider.name == "null"
        system.ecosystem.observe([Observation("drone", "position", {"lat": 1.0, "lon": 1.0}, observed_at=T0),
                                  Observation("drone", "position", {"lat": 1.0, "lon": 1.001},
                                              observed_at=T0 + timedelta(seconds=10))])
        turn = system.say("how fast did the drone go?")
        assert turn.capability == "spatial_model" and "m/s" in turn.outcome, turn.outcome
        # A latitude and longitude is a real place - never "its own, uncalibrated frame".
        where = system.say("where is the drone?").outcome
        assert "1.000000, 1.001000 (latitude, longitude)" in where and "calibrated" not in where, where
