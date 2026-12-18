"""
OBSController.ensure_comms_tracks against a fake OBS that behaves like the
user's real setup on 2026-09-29: OBS's global Desktop Audio and Mic/Aux on
every track, and a Discord_Audio source pointed at a bare "Discord.exe"
(which Application Audio Capture never matched -- the OBS log said "Failed
to find window"). The same routing was also run against a real portable OBS
32.1.1 with Discord open; see the 2026-09-30 notes in obs_controller.py.
"""
import json

import pytest

pytest.importorskip("obswebsocket")
import integration.obs_controller as oc  # noqa: E402


class FakeOBS:
    def __init__(self, fail_on=()):
        self.inputs = {"Desktop Audio": "wasapi_output_capture", "Mic/Aux": "wasapi_input_capture",
                       "Discord_Audio": "wasapi_process_output_capture", "Game Capture": "game_capture"}
        self.scene_items = {"R6_Comms": ["Discord_Audio"]}
        self.tracks = {n: {str(t): True for t in range(1, 7)} for n in self.inputs}
        self.settings = {"Discord_Audio": {"window": "Discord.exe"}}
        self.profile = {("Output", "Mode"): "Advanced", ("AdvOut", "RecTracks"): "3"}
        self.fail_on = set(fail_on)
        self.transforms = {}

    def call(self, req):
        d, name = req.dataout, req.name
        if name in self.fail_on:
            raise RuntimeError(f"{name} failed")
        if name == "GetSceneItemList":
            req.datain = {"sceneItems": [{"sourceName": s} for s in self.scene_items.get(d["sceneName"], [])]}
        elif name == "GetInputList":
            req.datain = {"inputs": [{"inputName": n, "inputKind": k} for n, k in self.inputs.items()]}
        elif name == "CreateInput":
            self.inputs[d["inputName"]] = d["inputKind"]
            self.scene_items.setdefault(d["sceneName"], []).append(d["inputName"])
            self.tracks[d["inputName"]] = {str(t): True for t in range(1, 7)}
            self.settings[d["inputName"]] = dict(d["inputSettings"])
            req.datain = {"sceneItemId": len(self.scene_items[d["sceneName"]])}
        elif name == "CreateSceneItem":
            self.scene_items.setdefault(d["sceneName"], []).append(d["sourceName"])
            req.datain = {"sceneItemId": len(self.scene_items[d["sceneName"]])}
        elif name == "GetSceneItemId":
            req.datain = {"sceneItemId": self.scene_items[d["sceneName"]].index(d["sourceName"]) + 1}
        elif name == "GetVideoSettings":
            req.datain = {"baseWidth": 1280, "baseHeight": 720, "outputWidth": 1280, "outputHeight": 720}
        elif name == "SetSceneItemTransform":
            self.transforms[(d["sceneName"], d["sceneItemId"])] = dict(d["sceneItemTransform"])
        elif name == "SetInputSettings":
            self.settings.setdefault(d["inputName"], {}).update(d["inputSettings"])
        elif name == "GetSpecialInputs":
            req.datain = {"desktop1": "Desktop Audio", "desktop2": None, "mic1": "Mic/Aux",
                          "mic2": None, "mic3": None, "mic4": None}
        elif name == "SetInputAudioTracks":
            if self.inputs.get(d["inputName"]) == "game_capture":
                raise RuntimeError("no audio")          # video-only source
            self.tracks[d["inputName"]] = dict(d["inputAudioTracks"])
        elif name == "GetProfileParameter":
            req.datain = {"parameterValue": self.profile.get((d["parameterCategory"], d["parameterName"]))}
        elif name == "SetProfileParameter":
            self.profile[(d["parameterCategory"], d["parameterName"])] = d["parameterValue"]
        return req


def on(tracks):
    return sorted(int(t) for t, v in tracks.items() if v)


@pytest.fixture
def controller(tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "TRACK_LAYOUT_FILE", tmp_path / "track_layouts.json")
    ctl = oc.OBSController()
    ctl._connected = True
    return ctl


def test_every_audio_source_is_routed(controller):
    """Each source goes on the full-mix track 1 AND a track of its own.

    Two properties, and the test holds both:
      * the STEMS stay clean -- Desktop Audio (which captures Discord's playback) must never reach
        the mic or Discord stems, the 2026-09-29 problem where both tracks were the whole talk;
      * every source ALSO reaches track 1, so a one-track recording still holds everything. Before
        2026-12-11 Discord sat alone on track 1, a fresh profile recorded only that track, and a pug
        (in-game voice, Discord empty) came out as digital silence.
    """
    obs = FakeOBS()
    controller._client = obs
    assert controller.ensure_comms_tracks("R6_Comms") is True
    assert on(obs.tracks["My_Mic"]) == [1, 2]
    assert on(obs.tracks["Discord_Audio"]) == [1, 3]
    assert on(obs.tracks["Desktop Audio"]) == [1, 4]
    assert on(obs.tracks["Mic/Aux"]) == [1, 4]
    # clean stems: nothing but the mic on 2, nothing but Discord on 3. Video-only sources (Game
    # Capture here) carry no audio -- routing one raises -- so their track map is meaningless.
    audio = {n: t for n, t in obs.tracks.items() if obs.inputs.get(n) != "game_capture"}
    assert [n for n, t in audio.items() if t.get("2")] == ["My_Mic"]
    assert [n for n, t in audio.items() if t.get("3")] == ["Discord_Audio"]
    assert "My_Mic" in obs.scene_items["R6_Comms"]
    assert obs.settings["Discord_Audio"] == {"window": "Discord:Chrome_WidgetWin_1:Discord.exe", "priority": 2}
    assert obs.profile[("AdvOut", "RecTracks")] == "15", "tracks 1-4"


def test_simple_output_mode_is_switched_to_advanced(controller):
    obs = FakeOBS()
    obs.profile[("Output", "Mode")] = "Simple"
    controller._client = obs
    controller.ensure_comms_tracks("R6_Comms")
    assert obs.profile[("Output", "Mode")] == "Advanced"


def test_layout_is_recorded_only_when_routing_worked(controller):
    controller._client = FakeOBS()
    controller.ensure_comms_tracks("R6_Comms")
    entries = json.loads(oc.TRACK_LAYOUT_FILE.read_text())
    assert entries[-1]["layout"] == {"mix": 0, "self": 1, "team": 2, "other": 3}

    controller._client = FakeOBS(fail_on={"SetInputAudioTracks"})
    assert controller.ensure_comms_tracks("R6_Comms") is False
    assert json.loads(oc.TRACK_LAYOUT_FILE.read_text())[-1]["layout"] is None


def test_track_layout_for_a_recording(tmp_path):
    f = tmp_path / "layouts.json"
    oc.record_track_layout(1000.0, oc.TRACK_LAYOUT, f)
    oc.record_track_layout(50000.0, None, f)                   # later session: routing failed
    assert oc.track_layout_for(1006.0, f) == oc.TRACK_LAYOUT  # OBS names its file a few s later
    assert oc.track_layout_for(990.0, f) is None               # recording started before routing
    assert oc.track_layout_for(50010.0, f) is None             # failed routing wins for its session
    assert oc.track_layout_for(1000.0 + 13 * 3600, f) is None  # far too old to trust
    assert oc.track_layout_for(1000.0, tmp_path / "missing.json") is None


def test_game_video_is_pointed_at_sieges_window_before_it_records():
    """Scenes saved before 2026-12-17 name "Rainbow Six Siege [RainbowSix.exe]", which matches no window."""
    from unittest.mock import MagicMock
    from integration.obs_controller import OBSController
    obs = OBSController()
    obs._connected, obs._client = True, MagicMock()
    obs._client.call.return_value.getOutputActive.return_value = False
    assert obs.start_game_recording()
    sent = [c.args[0] for c in obs._client.call.call_args_list]
    assert [type(r).__name__ for r in sent] == ["SetInputSettings", "SetCurrentProgramScene", "GetRecordStatus", "StartRecord"]
    aimed = sent[0].dataout["inputSettings"]
    assert aimed["window"].split(":") == ["Rainbow Six", "R6Game", "RainbowSix.exe"]     # title:class:exe
    assert aimed["capture_mode"] == "window"                        # not any_fullscreen: he also plays windowed


def test_the_game_picture_is_recorded_with_the_voices(controller):
    """2026-12-18: every recording the stick's OBS made from 2026-12-11 on was black. The recording scene held only
    the two voices; the game capture sat in R6_Game, which nothing records."""
    obs = FakeOBS()
    obs.inputs["R6_Game_Capture"] = "game_capture"           # made by "Set up scenes", in the other scene
    obs.scene_items["R6_Game"] = ["R6_Game_Capture"]
    controller._client = obs
    assert controller.ensure_comms_tracks("R6_Comms") is True
    assert "R6_Game_Capture" in obs.scene_items["R6_Comms"]
    item = obs.scene_items["R6_Comms"].index("R6_Game_Capture") + 1
    fit = obs.transforms[("R6_Comms", item)]
    assert (fit["boundsType"], fit["boundsWidth"], fit["boundsHeight"]) == ("OBS_BOUNDS_SCALE_INNER", 1280, 720)
    assert obs.settings["R6_Game_Capture"]["window"] == "Rainbow Six:R6Game:RainbowSix.exe"

    fresh = FakeOBS()                                         # a brand-new collection: no game capture anywhere
    controller._client = fresh
    controller.ensure_comms_tracks("R6_Comms")
    assert fresh.inputs["R6_Game_Capture"] == "game_capture"
    assert "R6_Game_Capture" in fresh.scene_items["R6_Comms"]
    assert fresh.settings["R6_Game_Capture"]["allow_transparency"] is False

    again = len(fresh.scene_items["R6_Comms"])                # every Start runs this: no second copy
    controller.ensure_comms_tracks("R6_Comms")
    assert len(fresh.scene_items["R6_Comms"]) == again


def test_a_failing_picture_does_not_spoil_the_voice_tracks(controller):
    controller._client = FakeOBS(fail_on={"GetVideoSettings"})
    assert controller.ensure_comms_tracks("R6_Comms") is True
    assert json.loads(oc.TRACK_LAYOUT_FILE.read_text())[-1]["layout"] is not None