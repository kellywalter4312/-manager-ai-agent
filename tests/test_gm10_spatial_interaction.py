"""GM-10: spatial interaction - gesture, gaze and pointing through the one
door, and surfaces anchored in physical space.

An input event never acts by itself: what it stands for is words, said in the
room exactly as if typed, so the confirmation gate and the audit trail apply
unchanged. Pointing makes something the room's referent for a few seconds, so
"turn that off" means it. The devices here are real local HTTP services; the
things pointed at appear nowhere in src/."""

from __future__ import annotations

import json
import threading
import time

import pytest

from src.core.contracts import Task
from src.manager.ecosystem_capabilities import bind_ecosystem, spatial_interaction_intent
from src.services.ecosystem_state import build_ecosystem_state
from src.services.interaction.spatial_input import Anchor, InputEvent, SpatialInteraction, _ray_distance
from src.services.spatial.model import Calibration
from tests.gm_support import Device, System, allow_loopback, isolate_owner_state, settings_for  # noqa: F401


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    isolate_owner_state(monkeypatch, tmp_path)


def _live(system):
    from scripts.serve_ui import LiveSystem

    return LiveSystem(runtime=system.runtime, manager=system.manager, channel=system.channel,
                      conversation=system.conversation, centre=system.centre, lock=threading.Lock())


def _lamp():
    return Device(get={"/state": lambda d, p: {"on": d.state.get("on", True)}},
                  post={"/off": lambda d, payload: d.state.update(on=False) or {"on": False},
                        "/on": lambda d, payload: d.state.update(on=True) or {"on": True}})


class TestFindingWhatIsAimedAt:
    def test_a_ray_reaches_the_anchor_it_passes_closest_to(self):
        distance, along = _ray_distance((0, 0), (1, 0), (5, 0.3))
        assert distance == pytest.approx(0.3) and along == pytest.approx(5)
        assert _ray_distance((0, 0), (1, 0), (-5, 0))[1] < 0                 # behind the hand is not pointed at

    def test_point_position_ray_and_name(self, tmp_path):
        interaction = SpatialInteraction(tmp_path)
        interaction.anchors.put(Anchor("porch lamp", "ground", (4, 0), radius=0.5, entity="lamp"))
        interaction.anchors.put(Anchor("wall screen", "ground", (0, 6), radius=1.0))
        assert interaction.resolve_target(InputEvent("point", "point", position=(4.2, 0.1)))[0] == "lamp"
        assert interaction.resolve_target(InputEvent("point", "point", ray=((0, 0), (0, 1))))[0] == "wall screen"
        assert interaction.resolve_target(InputEvent("point", "point", position=(9, 9)))[0] == ""
        assert interaction.resolve_target(InputEvent("gesture", "pinch", target="porch lamp"))[0] == "lamp"

    def test_a_point_in_a_camera_picture_is_placed_through_its_calibration(self, tmp_path):
        ecosystem = build_ecosystem_state(settings_for(tmp_path))
        ecosystem.spatial.calibrations.declare(Calibration(
            "room cam", "plane", ((0, 0), (1, 0), (1, 1), (0, 1)), ((0, 0), (10, 0), (10, 10), (0, 10))))
        ecosystem.interaction.anchors.put(Anchor("door", "ground", (5, 5), radius=0.6))
        event = InputEvent("point", "point", device="room cam", position=(0.52, 0.49), frame="image")
        assert ecosystem.interaction.resolve_target(event, ecosystem)[0] == "door"

    def test_anchors_are_validated_and_a_surface_is_an_open_kind(self):
        with pytest.raises(ValueError):
            Anchor("x", "sky", (1, 2))
        with pytest.raises(ValueError):
            Anchor("x", "ground", (1,))
        assert Anchor("x", "ground", (1, 2), surface="Status Board").surface == "status_board"

    def test_deixis_only_for_a_fresh_referent(self, tmp_path, monkeypatch):
        interaction = SpatialInteraction(tmp_path)
        assert interaction.resolve_deixis("turn that off") == "turn that off"
        interaction.set_referent("lamp")
        assert interaction.resolve_deixis("turn that off") == "turn the lamp off"
        assert interaction.resolve_deixis("what is this?") == "what is the lamp?"
        assert interaction.resolve_deixis("I think that we should go") == "I think that we should go"
        # Audit D8 (2026-12-14): the referent ages by the module's own clock,
        # moved forward here - not by sleep(0.01), which is shorter than one
        # tick of Windows' monotonic clock (~15.6 ms), so the referent was
        # sometimes still "fresh" and the test failed only when run in a batch.
        import src.services.interaction.spatial_input as spatial_input

        later = time.monotonic() + 1.0
        monkeypatch.setattr(spatial_input, "REFERENT_SECONDS", 0.5)
        monkeypatch.setattr(spatial_input, "time", type("Clock", (), {"monotonic": staticmethod(lambda: later)}))
        assert interaction.resolve_deixis("turn that off") == "turn that off"


class TestTheAskIsRecognisedByItsShape:
    def test_declaring_is_claimed_and_a_condition_is_not(self, tmp_path):
        bind_ecosystem(build_ecosystem_state(settings_for(tmp_path)))
        claims = lambda text: spatial_interaction_intent(Task(description=text))
        assert claims("when I pinch at the lamp, turn it off")
        assert claims("whenever I look at the wall screen, show the kiln dashboard")
        assert claims("anchor the wall screen at (0, 6) showing live view kiln_room")
        assert claims("what gestures do you understand?")
        assert claims("what am I pointing at?")
        assert not claims("when the kiln goes above 900, tell me")
        assert not claims("I pinched my finger")


class TestThroughTheRealSystem:
    def test_a_bound_gesture_goes_through_the_door_and_the_gate(self, tmp_path, allow_loopback):
        lamp = _lamp()
        try:
            system = System(tmp_path)
            system.cc(f"services lamp declare {lamp.url} turn_off:POST:/off:open,turn_on:POST:/on:open,state:GET:/state:open")
            bound = system.say("when I pinch at the lamp, turn it off")
            assert bound.capability == "spatial_interaction" and bound.outcome.startswith("Done:"), bound.outcome
            from scripts.serve_ui import route

            from scripts.serve_ui import route_input

            status, body, _ = route_input({"modality": "gesture", "name": "pinch", "target": "lamp", "device": "glasses"},
                                          _live(system))
            answer = json.loads(body)
            assert status == 200 and answer["says"] == "turn lamp off", answer
            assert answer["awaiting_confirmation"] and "Proceed" in answer["outcome"], answer
            assert lamp.state.get("on", True) is True                    # nothing happens before the yes
            done = system.say("yes")
            assert lamp.state["on"] is False, done.outcome
            assert system.ecosystem.observations.latest("glasses")["input.gesture"].value == "pinch -> lamp"
            assert ("spatial_interaction", True) in system.audit()
        finally:
            lamp.close()

    def test_pointing_gives_that_its_object(self, tmp_path, allow_loopback):
        lamp = _lamp()
        try:
            system = System(tmp_path)
            system.cc(f"services lamp declare {lamp.url} turn_off:POST:/off:open,turn_on:POST:/on:open,state:GET:/state:open")
            assert system.cc("anchors add porch ground 4,0 radius 0.5 for lamp").startswith("Anchor set:")
            from scripts.serve_ui import route_input

            status, body, _ = route_input({"modality": "point", "position": {"x": 4.1, "y": 0.2}}, _live(system))
            assert json.loads(body)["referent"] == "lamp"
            assert "lamp" in system.say("what am I pointing at?").outcome
            turn = system.say("turn that off")
            assert turn.awaiting_confirmation, turn.outcome
            assert "turn that off" in [u.text for u in system.conversation.utterances]     # the person's own words
            system.say("yes")
            assert lamp.state["on"] is False
        finally:
            lamp.close()

    def test_an_anchored_surface_shows_its_live_view(self, tmp_path):
        from src.services.observations.store import Observation
        from scripts.serve_ui import route

        system = System(tmp_path)
        system.ecosystem.observe([Observation("cold store", "temp_c", -18.0)])
        system.cc("views declare cold Cold_store value:cold_store/temp_c")
        turn = system.say("anchor the wall screen at (0, 6) showing live view cold for the cold store")
        assert turn.capability == "spatial_interaction" and turn.outcome.startswith("Anchor set:"), turn.outcome
        live = _live(system)
        listed = json.loads(route("/anchors.json", live)[1])["anchors"]
        assert [a["name"] for a in listed] == ["wall screen"] and listed[0]["surface"] == "live:cold"
        shown = json.loads(route("/anchor/wall%20screen.json", live)[1])
        assert shown["view"]["widgets"][0]["value"] == -18.0 and shown["latest"]["temp_c"]["value"] == -18.0
        assert route("/anchor/nowhere.json", live)[0] == 404
        system.rebuild()
        assert system.ecosystem.interaction.anchor("wall screen") is not None   # persisted

    def test_a_device_streaming_input_events_is_heard_through_the_same_door(self, tmp_path, allow_loopback):
        lamp = _lamp()

        def events(handler, device):
            handler.send_response(200)
            handler.send_header("Content-Type", "application/x-ndjson")
            handler.end_headers()
            for event in ({"modality": "gesture", "name": "wave"}, {"modality": "gesture", "name": "pinch", "target": "lamp"}):
                handler.wfile.write((json.dumps(event) + "\n").encode())
                handler.wfile.flush()
            handler.close_connection = True

        glasses = Device(raw={"/events": events})
        try:
            system = System(tmp_path)
            system.cc(f"services lamp declare {lamp.url} turn_off:POST:/off:open,state:GET:/state:open")
            system.cc(f"services glasses declare {glasses.url} events:GET:/events:open+stream")
            system.cc("input bind gesture pinch on lamp say turn lamp off")
            said: list = []
            system.ecosystem.bind_provider("input_door", lambda words, event: said.append(words))
            out = system.cc("observe glasses events every 30s frames input listen 3s")
            assert out.startswith("Watching:"), out
            said.clear()                       # declaring the watch listened once already
            report = system.cc("observe sample")
            assert said == ["turn lamp off"], (report, said)        # the wave is bound to nothing; the pinch is
            # The raw events are the consumer's to interpret - not kept as the device's readings.
            assert "modality" not in system.ecosystem.observations.attributes("glasses")
        finally:
            lamp.close()
            glasses.close()
