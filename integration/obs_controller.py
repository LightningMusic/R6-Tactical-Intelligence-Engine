import subprocess
import time
from typing import Optional

import psutil
import obswebsocket
from obswebsocket import requests as obs_requests

from app.config import RECORDINGS_DIR, OBS_EXE_PATH, OBS_DIR, settings

# Add these constants near the top of obs_controller.py
SCENE_COMMS = "R6_Comms"    # Discord audio capture scene
SCENE_GAME  = "R6_Game"     # Game capture scene for streaming/recording

# 2026-09-11: per-person audio capture, option 3 from
# claude/per-person-audio-capture-options.md -- separates "you" from
# "everyone else" as two genuinely distinct audio tracks in the recording
# itself, instead of relying entirely on voice-similarity clustering to
# untangle one already-mixed Discord signal. Discord's mixed output stays
# on track 1 (unchanged); your own mic gets its own source and its own
# track. This does NOT get all 5 teammates separated on its own -- it
# just means your own voice no longer needs to be guessed at by
# clustering at all, and clustering only has to work out the remaining
# (up to 4) voices in the Discord track instead of all 5.
MIC_INPUT_NAME  = "My_Mic"
DISCORD_INPUT_NAME = "Discord_Audio"
# Track 1 is a FULL MIX of every source, and each source ALSO has a track of its own.
#
# Before 2026-12-11 the layout put Discord ALONE on track 1, the mic on 2 and game audio on 3. That
# made the single-track case silent: on a fresh OBS profile the live recording output is built in
# Simple mode before ensure_comms_tracks switches the profile to Advanced, so OBS records ONE track
# whatever RecTracks now says -- and the routing, which does take effect live, had already moved the
# mic and game audio off it. The file held Discord only. In a pug the randoms talk through in-game
# voice chat, which is GAME audio, so Discord was empty and two whole matches came out as -91 dBFS
# digital silence, including the one with the best comms of the day.
#
# With track 1 as the mix, a one-track recording still holds everything, and a multi-track one gets
# the mix plus clean stems. The fallback can no longer be silent.
MIX_TRACK       = 1     # every source -- what a single-track recording contains
MIC_TRACK       = 2     # your mic alone
DISCORD_TRACK   = 3     # Discord's app audio alone
OTHER_TRACK     = 4     # game / desktop audio -- includes IN-GAME VOICE CHAT, which is how pugs talk
REC_TRACKS_MASK = "15"  # tracks 1-4

# In the recorded file the audio streams come out in track order, so with
# tracks 1-3 recorded: stream 0 = Discord (everyone else), 1 = your mic,
# 2 = everything else. Packaging reads this file to know the split is real
# (a recording made before routing ran has the same number of streams, but
# every one of them is the full mix).
TRACK_LAYOUT_FILE = RECORDINGS_DIR / "track_layouts.json"
# Audio STREAM index in the recorded file for each track (stream = track - 1). Recorded per
# recording in TRACK_LAYOUT_FILE, so recordings made under the old {"team":0,"self":1,"other":2}
# layout still extract correctly -- each carries its own.
TRACK_LAYOUT = {"mix": MIX_TRACK - 1, "self": MIC_TRACK - 1,
                "team": DISCORD_TRACK - 1, "other": OTHER_TRACK - 1}

# Application Audio Capture picks its target by "title:class:exe"; with
# priority 2 only the executable has to match, so Discord's changing window
# title (the channel you're in) doesn't matter.
_DISCORD_CAPTURE_SETTINGS = {"window": "Discord:Chrome_WidgetWin_1:Discord.exe", "priority": 2}
# Siege's window, read from the running game 2026-12-17. "window" here means this one window, whether it is fullscreen,
# borderless or windowed ("any_fullscreen" would miss a windowed game).
_GAME_CAPTURE_SETTINGS = {"capture_mode": "window", "window": "Rainbow Six:R6Game:RainbowSix.exe", "priority": 2}
GAME_INPUT_NAME = "R6_Game_Capture"
_ALIGN_TOP_LEFT = 5                     # OBS_ALIGN_LEFT | OBS_ALIGN_TOP


def record_track_layout(since_epoch: float, layout: dict, path=None) -> None:
    import json
    path = path or TRACK_LAYOUT_FILE
    try:
        entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except Exception:
        entries = []
    entries.append({"since": since_epoch, "layout": layout})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries[-200:], indent=1), encoding="utf-8")


def track_layout_for(recording_start_epoch: float, path=None) -> Optional[dict]:
    """The track layout in force when a recording started, if routing had
    been confirmed for it (see OBSController.ensure_comms_tracks)."""
    import json
    path = path or TRACK_LAYOUT_FILE
    try:
        entries = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except Exception:
        return None
    # Routing is written just before StartRecord; OBS names the file a
    # moment later, so allow a little slack either side.
    best = None
    for e in entries:
        if e["since"] <= recording_start_epoch + 5 and (best is None or e["since"] > best["since"]):
            best = e
    if best is None or recording_start_epoch - best["since"] > 12 * 3600:
        return None
    return best.get("layout")

# 2026-10-15: OBS's own profile and scene collection for R6 sessions on a PC whose OBS is someone's personal
# setup (the host's home PC). Recording here rewrites the ACTIVE profile (Advanced output, the stick as the
# recording folder, track routing) and adds sources to the active scene collection, so on a personal OBS that
# would wreck the owner's own recording setup. Instead the app switches OBS to these two for the session and
# back afterwards. A PC whose current scene collection already has the R6 scenes (the practice PC) is left
# exactly as it is.
OWN_PROFILE = "R6Analyzer"
OWN_COLLECTION = "R6Analyzer"
RESTORE_FILE = RECORDINGS_DIR / "obs_restore.json"   # what to switch back to; survives a crash mid-session


def _load_restore(path=None) -> Optional[dict]:
    import json
    path = path or RESTORE_FILE
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if d.get("profile") and d.get("collection") else None
    except Exception:
        return None


def _save_restore(target: Optional[dict], path=None) -> None:
    import json
    path = path or RESTORE_FILE
    try:
        if target is None:
            path.unlink(missing_ok=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(target), encoding="utf-8")
    except Exception as e:
        print(f"[OBS] Could not save which OBS setup to switch back to: {e}")


def _stick_websocket_profile(config_path=None) -> Optional[dict]:
    """The STICK's OWN portable OBS WebSocket settings (kept in the stick's portable config folder) as a
    connection profile, or None when the server is switched off. This is the instance the app launches and
    drives; the app deliberately does NOT read a machine-installed OBS's settings (%APPDATA%), so running on
    a PC that has its own OBS can never make the app talk to that OBS."""
    import json
    path = config_path or (OBS_DIR / "config" / "obs-studio" / "plugin_config" / "obs-websocket" / "config.json")
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except Exception:
        return None
    if not cfg.get("server_enabled"):
        return None
    return {"name": "USB stick OBS", "host": "localhost", "port": int(cfg.get("server_port") or 4455),
            "password": cfg.get("server_password", "") if cfg.get("auth_required", True) else ""}


def _discord_running() -> bool:
    """Whether Discord's desktop app is running — the team's voice is captured from Discord.exe, so a session
    with Discord closed records a silent team track."""
    for proc in psutil.process_iter(["name"]):
        try:
            if proc.info["name"] and proc.info["name"].lower() == "discord.exe":
                return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False


def _clear_obs_crash_sentinel() -> None:
    """Remove OBS's "did not shut down cleanly" markers so a launch goes
    straight into OBS instead of stopping on the Safe Mode / Normal Mode
    dialog.

    The app ends OBS with TerminateProcess, which OBS always reads as a
    crash, so without this every launch opens that dialog and waits for a
    click -- and the dialog blocks OBS's websocket too, so Connect can't get
    through until someone clicks it. The --disable-shutdown-check launch flag
    used to suppress the dialog, but OBS 32.0.0 removed that flag (ignored on
    32.0.2, restored in 32.0.3), so the dependable fix is to clear the crash
    sentinel ourselves before launching -- the same thing companion/obs_link
    already does for the stick's OBS.

    Only ever called with OBS not running (see connect()), so any marker
    present is stale. Harmless when a folder doesn't exist; never raises.
    """
    from pathlib import Path
    import os
    import shutil

    # Only the stick's own portable OBS — we never launch or touch a machine-installed OBS, so its
    # %APPDATA% sentinel is not ours to clear.
    candidates = [
        OBS_EXE_PATH.parents[2] / "config" / "obs-studio" / ".sentinel",    # the stick's OBS (portable mode)
    ]
    for sentinel in candidates:
        try:
            if sentinel.exists():
                shutil.rmtree(sentinel, ignore_errors=True)
                print(f"[OBS] Cleared stale crash sentinel so OBS skips the Safe Mode prompt: {sentinel}")
        except Exception as e:
            print(f"[OBS] Could not clear crash sentinel {sentinel}: {e}")


def _obs_is_running() -> bool:
    """True only when OUR stick's OBS (exactly OBS_EXE_PATH) is already running. A machine's own
    installed OBS, or the R6Companion stick's OBS, does NOT count: the app is USB-centralised, so it
    launches and drives the stick's portable OBS and never attaches to a machine's installed one."""
    target = str(OBS_EXE_PATH).lower()
    for proc in psutil.process_iter(["name", "exe"]):
        try:
            if proc.info["name"] and "obs64" in proc.info["name"].lower():
                if (proc.info.get("exe") or "").lower() == target:
                    return True
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return False


class OBSController:
    """
    Manages OBS Studio connection and recording lifecycle.
    Auto-launches OBS Portable from the USB if not already running.

    connect() rotates through every saved OBS profile (Settings -> OBS
    profiles -- one per PC this USB stick has been used on) trying each
    profile's host/port/password in turn, instead of requiring the
    correct profile to be hand-picked as "active" beforehand. The
    profile that was active last time is tried first (fast path when
    nothing changed); if that fails, every other saved profile is tried
    before giving up. Whichever profile actually connects is remembered
    as the new active profile, so the next launch on the same PC tries
    the right one first. "Failed to connect to OBS" is only reported
    once every saved profile has been tried and none worked.
    """
    # Add these constants near the top of obs_controller.py
    SCENE_COMMS = "R6_Comms"    # Discord audio capture scene
    SCENE_GAME  = "R6_Game"     # Game capture scene for streaming/recording
    LAUNCH_WAIT_SEC    = 12   # max seconds to wait for OBS to open
    CONNECT_ROUNDS      = 4   # full passes over every saved profile
    CONNECT_RETRY_WAIT  = 2   # seconds between rounds (lets OBS's own
                              # websocket server finish starting up --
                              # a wrong password fails instantly, so
                              # this only costs time when OBS itself
                              # genuinely isn't ready yet)

    def __init__(self) -> None:
        self._connected       = False
        self._client: Optional[obswebsocket.obsws] = None
        self._launched_by_us  = False
        self._started_at: Optional[float] = None  # when this session's recording was started
        self._restore_to: Optional[dict] = None   # the user's own OBS profile/collection, while we're on ours


    def _require_client(self) -> obswebsocket.obsws:
        if not self._connected or self._client is None:
            raise RuntimeError("OBS client is not connected.")
        return self._client


    # =====================================================
    # LAUNCH
    # =====================================================

    def _launch_obs(self) -> bool:
        if not OBS_EXE_PATH.exists():
            print(f"[OBS] Not found at: {OBS_EXE_PATH}")
            return False

        print(f"[OBS] Launching: {OBS_EXE_PATH}")
        # Clear OBS's stale crash sentinel first, so it opens straight up instead of stopping on the Safe
        # Mode / Normal Mode dialog (OBS always reads our TerminateProcess shutdown as a crash). This is the
        # part that actually works on current OBS; the --disable-shutdown-check flag below was the old fix but
        # OBS 32 removed/neutered it. OBS isn't running here (connect() checked), so the marker is stale.
        _clear_obs_crash_sentinel()
        try:
            subprocess.Popen(
                # --portable: force portable mode so the stick's OBS keeps its config/profiles/scenes in
                # <OBS>/config on the USB and NEVER reads or writes %APPDATA%\obs-studio. Without this the
                # stick's OBS shares the machine's installed-OBS config and clobbers it (the whole reason this
                # is meant to be USB-centralised). Belt-and-suspenders with the portable_mode.txt marker on the
                # stick, so a hand-launch is portable too.
                # --disable-shutdown-check: kept because it still suppresses the "Safe Mode?" dialog on OBS
                # versions that honour it (harmlessly ignored on those that don't -- see _clear_obs_crash_sentinel).
                # --disable-missing-files-check likewise suppresses the "some sources are missing" prompt on a
                # fresh profile.
                # --multi: start even when the machine's own OBS is already running (its single-instance check
                # would otherwise block or defer to that OBS). With --portable above, ours runs as a separate,
                # self-contained instance alongside whatever is installed, and we talk to it on its own websocket.
                [str(OBS_EXE_PATH), "--portable", "--multi", "--disable-shutdown-check", "--disable-missing-files-check"],
                cwd=str(OBS_EXE_PATH.parent),
                # no CREATE_NO_WINDOW — let it show
            )
            self._launched_by_us = True
        except Exception as e:
            print(f"[OBS] Launch failed: {e}")
            return False

        print(f"[OBS] Waiting up to {self.LAUNCH_WAIT_SEC}s...")
        for i in range(self.LAUNCH_WAIT_SEC):
            time.sleep(1)
            if _obs_is_running():
                print(f"[OBS] Detected after {i+1}s. Waiting 4s for websocket...")
                time.sleep(4)
                return True

        print("[OBS] Never appeared.")
        return False

    # =====================================================
    # CONNECTION
    # =====================================================

    def connect(self) -> bool:
        if self._connected:
            return True

        # ── Ensure OBS is running ─────────────────────────────
        if not _obs_is_running():
            print("[OBS] OBS not running — attempting launch...")
            if not self._launch_obs():
                print("[OBS] Could not launch OBS.")
                return False
        else:
            print("[OBS] OBS already running.")

        # ── Build the list of credentials to try ──────────────
        # settings.get_obs_profiles() is the real source of truth (one
        # profile per PC this stick has been used on); the legacy single
        # obs_host/obs_port/obs_password keys are read here only as a
        # last-resort fallback if no profiles exist at all.
        profiles = settings.get_obs_profiles()
        if not profiles:
            profiles = [{
                "name":     "Default",
                "host":     settings.OBS_HOST,
                "port":     settings.OBS_PORT,
                "password": settings.OBS_PASSWORD,
            }]

        active_idx = int(settings.get("obs_active_profile") or 0)
        if not (0 <= active_idx < len(profiles)):
            active_idx = 0

        # Active profile first (fast path), then every other profile,
        # skipping exact host/port/password duplicates.
        order = [active_idx] + [i for i in range(len(profiles)) if i != active_idx]
        seen_creds = set()
        candidates = []  # list of (original_index, profile_dict)
        for i in order:
            p = profiles[i]
            creds = (
                str(p.get("host", "localhost")),
                int(p.get("port", 4455)),
                p.get("password", ""),
            )
            if creds in seen_creds:
                continue
            seen_creds.add(creds)
            candidates.append((i, p))

        # The stick's OWN portable OBS (the instance we launch) — tried FIRST so the app drives it and never
        # a machine-installed OBS. Its websocket settings live in the stick's portable config.
        stick = _stick_websocket_profile()
        if stick is not None:
            creds = (stick["host"], stick["port"], stick["password"])
            if creds not in seen_creds:
                seen_creds.add(creds)
                candidates.insert(0, (len(profiles), stick))

        print(f"[OBS] Will try {len(candidates)} saved profile(s): "
              f"{', '.join(p.get('name', f'Profile {i+1}') for i, p in candidates)}")

        # ── Connect: rotate through every profile, retrying the whole
        # rotation a few times in case OBS's websocket server just hasn't
        # finished starting up yet ────────────────────────────────────
        last_error = None
        for round_num in range(1, self.CONNECT_ROUNDS + 1):
            for idx, profile in candidates:
                name     = profile.get("name", f"Profile {idx + 1}")
                host     = str(profile.get("host", "localhost"))
                port     = int(profile.get("port", 4455))
                password = profile.get("password", "")
                try:
                    # Always create a fresh client — avoids stale connection state
                    self._client = obswebsocket.obsws(host, port, password)
                    self._client.connect()
                    self._connected = True

                    # On a personal OBS, move to our own profile/collection before changing anything.
                    self.use_own_setup()

                    # Point OBS at the USB recordings folder
                    self._client.call(
                        obs_requests.SetRecordDirectory(
                            recordDirectory=str(RECORDINGS_DIR)
                        )
                    )
                    print(f"[OBS] Connected using profile '{name}'. "
                          f"Recording dir → {RECORDINGS_DIR}")

                    if idx == len(profiles):            # the stick's own portable OBS: remember it as a profile
                        profiles = profiles + [dict(profile)]
                        print(f"[OBS] Connected to the stick's own OBS; saved as '{name}'.")
                    if idx != active_idx:
                        print(f"[OBS] '{name}' worked — making it the active "
                              f"profile so this PC connects on the first try "
                              f"next time.")
                        settings.set_obs_profiles(profiles, idx)
                        settings.save()

                    return True

                except Exception as e:
                    last_error = e
                    self._client = None
                    print(f"[OBS] Profile '{name}' failed: {e}")

            if round_num < self.CONNECT_ROUNDS:
                time.sleep(self.CONNECT_RETRY_WAIT)

        print(f"[OBS] Failed to connect to OBS. Tried {len(candidates)} saved "
              f"profile(s), none worked. Last error: {last_error}")
        return False

    # =====================================================
    # THE USER'S OWN OBS SETUP
    # =====================================================

    def use_own_setup(self) -> bool:
        """Switches OBS to the R6Analyzer profile and scene collection (creating them the first time),
        remembering the user's current ones, unless the current collection already is an R6 setup.
        Returns True when OBS is now on ours. Never raises: a failure here just means recording happens
        in whatever setup is active, as before this existed."""
        client = self._client
        if client is None or not self._connected:
            return False
        try:
            profs = client.call(obs_requests.GetProfileList()).datain or {}
            colls = client.call(obs_requests.GetSceneCollectionList()).datain or {}
            cur_p, cur_c = profs.get("currentProfileName"), colls.get("currentSceneCollectionName")
            if cur_p == OWN_PROFILE and cur_c == OWN_COLLECTION:
                # Already ours: a session is running, or the app stopped without switching back last time.
                self._restore_to = self._restore_to or _load_restore()
                return True
            scenes = {s.get("sceneName") for s in (client.call(obs_requests.GetSceneList()).getScenes() or [])}
            if SCENE_COMMS in scenes:
                return False        # this PC's OBS is already set up for R6 (the practice PC): leave it alone
            if client.call(obs_requests.GetRecordStatus()).getOutputActive():
                print("[OBS] OBS is already recording; not switching its profile.")
                return False
            self._restore_to = {"profile": cur_p, "collection": cur_c}
            _save_restore(self._restore_to)
            if OWN_PROFILE in (profs.get("profiles") or []):
                client.call(obs_requests.SetCurrentProfile(profileName=OWN_PROFILE))
            else:
                client.call(obs_requests.CreateProfile(profileName=OWN_PROFILE))       # creating switches to it
                # Our own profile, so its recording settings can be set outright: Matroska, which can be read
                # while it's still being written (mid-session match slicing) and holds the separate tracks.
                for cat, name, value in (("Output", "Mode", "Advanced"), ("AdvOut", "RecType", "Standard"),
                                         ("AdvOut", "RecFormat2", "mkv")):
                    client.call(obs_requests.SetProfileParameter(parameterCategory=cat, parameterName=name,
                                                                 parameterValue=value))
            if OWN_COLLECTION in (colls.get("sceneCollections") or []):
                client.call(obs_requests.SetCurrentSceneCollection(sceneCollectionName=OWN_COLLECTION))
            else:
                client.call(obs_requests.CreateSceneCollection(sceneCollectionName=OWN_COLLECTION))
            time.sleep(1.5)         # OBS finishes loading a scene collection after answering
            print(f"[OBS] Switched OBS to its '{OWN_PROFILE}' profile and scene collection for this session "
                  f"(yours, '{cur_p}' / '{cur_c}', come back when it ends).")
            return True
        except Exception as e:
            print(f"[OBS] Could not switch OBS to its own setup ({e}); using the current one.")
            return False

    def restore_user_setup(self) -> bool:
        """Switches OBS back to the profile and scene collection it was on before use_own_setup(). Waits for
        a recording to have stopped; returns True when switched back (or there was nothing to do)."""
        target = self._restore_to or _load_restore()
        client = self._client
        if target is None:
            return True
        if client is None or not self._connected:
            return False
        try:
            if client.call(obs_requests.GetRecordStatus()).getOutputActive():
                return False
            client.call(obs_requests.SetCurrentSceneCollection(sceneCollectionName=target["collection"]))
            client.call(obs_requests.SetCurrentProfile(profileName=target["profile"]))
            print(f"[OBS] Switched OBS back to '{target['profile']}' / '{target['collection']}'.")
            self._restore_to = None
            _save_restore(None)
            return True
        except Exception as e:
            print(f"[OBS] Could not switch OBS back to '{target.get('profile')}': {e}")
            return False

    def disconnect(self) -> None:
        if not self._connected or self._client is None:
            return
        self.restore_user_setup()
        try:
            self._client.disconnect()
        except Exception as e:
            print(f"[OBS] Disconnect error: {e}")
        finally:
            self._connected = False
            self._client    = None

    @property
    def is_connected(self) -> bool:
        return self._connected


    def setup_scenes(self) -> bool:
        """
        Creates/verifies both OBS scenes and their sources.
        Safe to call multiple times — checks existence before creating.

        R6_Comms scene:
        - Application Audio Capture → Discord (track 1)
        - Your own microphone, as a separate source on track 2 (2026-09-11 --
          see MIC_INPUT_NAME comment near the top of this file)
        - Used during sessions for comms recording

        R6_Game scene:
        - Game Capture → Rainbow Six Siege
        - Desktop Audio output capture
        - Used for personal video recording or streaming
        """
        client = self._client
        if client is None:
            return False
        if not self._connected or self._client is None:
            print("[OBS] Not connected — cannot set up scenes.")
            return False

        # In our own collection, as a session does. Put into the user's, these scenes make the next Start take it
        # for a PC already set up for R6 and stay there (2026-12-16: a match recorded nothing).
        self.use_own_setup()

        try:
            # ── Get existing scenes ───────────────────────────────────
            scene_list = self._client.call(obs_requests.GetSceneList())
            existing_scenes = {
                s.get("sceneName", "")
                for s in (scene_list.getScenes() or [])
            }

            # ── Helper: get existing input names in a scene ───────────
            def get_scene_items(scene_name: str) -> set:
                try:
                    items_resp = client.call(
                        obs_requests.GetSceneItemList(sceneName=scene_name)
                    )
                    return {
                        item.get("sourceName", "")
                        for item in (items_resp.getSceneItems() or [])
                    }
                except Exception:
                    return set()
                

            # ── Create R6_Comms scene ─────────────────────────────────
            if SCENE_COMMS not in existing_scenes:
                self._client.call(
                    obs_requests.CreateScene(sceneName=SCENE_COMMS)
                )
                print(f"[OBS] Created scene: {SCENE_COMMS}")
            else:
                print(f"[OBS] Scene exists: {SCENE_COMMS}")

            # Add Discord audio source if not already present
            comms_items = get_scene_items(SCENE_COMMS)
            if "Discord_Audio" not in comms_items:
                try:
                    self._client.call(obs_requests.CreateInput(
                        sceneName=SCENE_COMMS,
                        inputName="Discord_Audio",
                        inputKind="wasapi_process_output_capture",
                        inputSettings={
                            "window": "Discord.exe",
                            "use_device_timing": True,
                        },
                        sceneItemEnabled=True,
                    ))
                    print(f"[OBS] Added Discord_Audio source to {SCENE_COMMS}")
                except Exception as e:
                    print(f"[OBS] Could not add Discord_Audio (may already exist globally): {e}")
                    # Try adding existing input to scene instead
                    try:
                        self._client.call(obs_requests.CreateSceneItem(
                            sceneName=SCENE_COMMS,
                            sourceName="Discord_Audio",
                            sceneItemEnabled=True,
                        ))
                        print(f"[OBS] Added existing Discord_Audio to {SCENE_COMMS}")
                    except Exception:
                        pass
            else:
                print(f"[OBS] Discord_Audio already in {SCENE_COMMS}")

            # Add your own mic as a SEPARATE source from Discord_Audio --
            # see the MIC_INPUT_NAME comment near the top of this file.
            # inputSettings={} defaults to OBS's currently-selected system
            # default microphone, same pattern already used for
            # Desktop_Audio below.
            if MIC_INPUT_NAME not in comms_items:
                try:
                    self._client.call(obs_requests.CreateInput(
                        sceneName=SCENE_COMMS,
                        inputName=MIC_INPUT_NAME,
                        inputKind="wasapi_input_capture",
                        inputSettings={},
                        sceneItemEnabled=True,
                    ))
                    print(f"[OBS] Added {MIC_INPUT_NAME} source to {SCENE_COMMS}")
                except Exception as e:
                    print(f"[OBS] Could not add {MIC_INPUT_NAME} (may already exist globally): {e}")
                    try:
                        self._client.call(obs_requests.CreateSceneItem(
                            sceneName=SCENE_COMMS,
                            sourceName=MIC_INPUT_NAME,
                            sceneItemEnabled=True,
                        ))
                        print(f"[OBS] Added existing {MIC_INPUT_NAME} to {SCENE_COMMS}")
                    except Exception:
                        pass
            else:
                print(f"[OBS] {MIC_INPUT_NAME} already in {SCENE_COMMS}")

            # Route Discord_Audio and My_Mic onto separate mixer tracks so
            # a multi-track recording keeps them as two distinct audio
            # streams in the file instead of blending them back together.
            self._configure_comms_audio_tracks()

            # ── Create R6_Game scene ──────────────────────────────────
            if SCENE_GAME not in existing_scenes:
                self._client.call(
                    obs_requests.CreateScene(sceneName=SCENE_GAME)
                )
                print(f"[OBS] Created scene: {SCENE_GAME}")
            else:
                print(f"[OBS] Scene exists: {SCENE_GAME}")

            game_items = get_scene_items(SCENE_GAME)

            # Add Game Capture source
            if "R6_Game_Capture" not in game_items:
                try:
                    self._client.call(obs_requests.CreateInput(
                        sceneName=SCENE_GAME,
                        inputName="R6_Game_Capture",
                        inputKind="game_capture",
                        inputSettings={**_GAME_CAPTURE_SETTINGS, "allow_transparency": False},
                        sceneItemEnabled=True,
                    ))
                    print(f"[OBS] Added R6_Game_Capture source to {SCENE_GAME}")
                except Exception as e:
                    print(f"[OBS] Could not add R6_Game_Capture: {e}")
            else:
                print(f"[OBS] R6_Game_Capture already in {SCENE_GAME}")

            # Add Desktop Audio source
            if "Desktop_Audio" not in game_items:
                try:
                    self._client.call(obs_requests.CreateInput(
                        sceneName=SCENE_GAME,
                        inputName="Desktop_Audio",
                        inputKind="wasapi_output_capture",
                        inputSettings={},
                        sceneItemEnabled=True,
                    ))
                    print(f"[OBS] Added Desktop_Audio source to {SCENE_GAME}")
                except Exception as e:
                    print(f"[OBS] Could not add Desktop_Audio (may exist globally): {e}")
                    try:
                        self._client.call(obs_requests.CreateSceneItem(
                            sceneName=SCENE_GAME,
                            sourceName="Desktop_Audio",
                            sceneItemEnabled=True,
                        ))
                        print(f"[OBS] Added existing Desktop_Audio to {SCENE_GAME}")
                    except Exception:
                        pass
            else:
                print(f"[OBS] Desktop_Audio already in {SCENE_GAME}")

            return True

        except Exception as e:
            print(f"[OBS] Scene setup error: {e}")
            print("[OBS] Create scenes manually in OBS if auto-setup fails.")
            return False

    

    def _configure_comms_audio_tracks(self) -> None:
        """
        2026-09-11: wires Discord_Audio -> track 1, My_Mic -> track 2, and
        switches the active OBS profile to Advanced output mode with both
        tracks 1+2 enabled for recording. That -- PLUS the recording
        container actually being Matroska (.mkv), which this deliberately
        does NOT set automatically (see below) -- is the full combination
        needed for OBS to mux both tracks into the recorded file as two
        separate audio streams, instead of flattening them back into one
        track on disk.

        IMPORTANT / honest limitation: there is no real OBS install
        reachable from this sandbox, so nothing here has been exercised
        against a live running OBS. Two things were at least checked
        against OBS/obs-websocket's own real source rather than memory:
        - SetInputAudioTracks's `inputAudioTracks` shape (string keys
          "1".."6" -> bool) was confirmed directly against
          obs-websocket's own RequestHandler_Inputs.cpp.
        - Output/Mode ("Simple"/"Advanced") and AdvOut/RecTracks (a plain
          bitmask int, bit0 = track 1) were confirmed directly against
          OBS Studio's own frontend source and have been stable config
          keys for years.

        Deliberately NOT auto-written: AdvOut/RecFormat2 (the recording
        container). Recent OBS versions default to newer "hybrid_mp4" /
        "hybrid_mov" containers, not the classic "mkv" string multi-track
        recording actually needs -- and the exact valid literal values
        genuinely differ across OBS versions. SetProfileParameter has no
        validation at all (it's a raw ini writer), so a wrong guess here
        wouldn't error, it would just silently write a container value
        OBS's recording logic might not handle the way intended -- and
        this setting controls whether your actual match recordings work
        at all. Given that stakes, this reads the current value and logs
        clear manual instructions instead of gambling on a version-specific
        string it can't verify. Everything else here is either read back
        via GetProfileParameter and logged, or (RecFormat2) read-only.

        Never raises -- every step is independently wrapped so a failure
        in one doesn't stop the rest of setup_scenes() from finishing.
        """
        client = self._client
        if client is None:
            return

        # ── Per-input track routing ───────────────────────────────
        def _route(input_name: str, track: int) -> None:
            try:
                tracks = {str(t): (t == track) for t in range(1, 7)}
                client.call(obs_requests.SetInputAudioTracks(
                    inputName=input_name,
                    inputAudioTracks=tracks,
                ))
                print(f"[OBS] Routed '{input_name}' to track {track} only.")
            except Exception as e:
                print(f"[OBS] Could not set audio track routing for "
                      f"'{input_name}': {e}")

        _route("Discord_Audio", DISCORD_TRACK)
        _route(MIC_INPUT_NAME, MIC_TRACK)

        # ── Profile output settings (unverified against real OBS --
        # see docstring above) ────────────────────────────────────
        def _set_and_verify(category: str, name: str, value: str) -> None:
            try:
                client.call(obs_requests.SetProfileParameter(
                    parameterCategory=category,
                    parameterName=name,
                    parameterValue=value,
                ))
                readback = client.call(obs_requests.GetProfileParameter(
                    parameterCategory=category,
                    parameterName=name,
                ))
                actual = None
                try:
                    actual = readback.datain.get("parameterValue")
                except Exception:
                    pass
                if actual == value:
                    print(f"[OBS] Confirmed profile setting {category}/{name} = {value}")
                else:
                    print(f"[OBS] WARNING: set {category}/{name} to {value} but "
                          f"OBS reports it as {actual!r} -- verify manually in "
                          f"Settings -> Output.")
            except Exception as e:
                print(f"[OBS] Could not set profile parameter "
                      f"{category}/{name}: {e} -- verify manually in "
                      f"Settings -> Output that Advanced/mkv with tracks "
                      f"1+2 is selected for recording.")

        # Advanced output mode is required to record more than one audio
        # track into a file at all -- Simple output mode has no per-track
        # selection.
        _set_and_verify("Output", "Mode", "Advanced")
        _set_and_verify("AdvOut", "RecType", "Standard")
        # RecTracks is a bitmask, bit0=track1 .. bit5=track6. Tracks 1+2 ->
        # binary 000011 -> 3. Safe to set even before the container below
        # is switched -- it just won't have a visible effect until then.
        _set_and_verify("AdvOut", "RecTracks", "3")

        # RecFormat2 (the recording container) is intentionally NOT
        # auto-written -- see this method's docstring for why. Read the
        # current value and tell you plainly what to check by hand.
        try:
            current = client.call(obs_requests.GetProfileParameter(
                parameterCategory="AdvOut",
                parameterName="RecFormat2",
            ))
            current_format = current.datain.get("parameterValue")
        except Exception as e:
            current_format = None
            print(f"[OBS] Could not read current recording format: {e}")

        if current_format and "mkv" in current_format.lower():
            print(f"[OBS] Recording format is '{current_format}' -- OK, "
                  f"supports multi-track recording.")
        else:
            print(f"[OBS] ACTION NEEDED: current recording format is "
                  f"'{current_format}'. For My_Mic (track {MIC_TRACK}) and "
                  f"Discord_Audio (track {DISCORD_TRACK}) to actually end up "
                  f"as two separate audio streams in the recorded file, "
                  f"open OBS -> Settings -> Output -> Recording and set "
                  f"'Recording Format' to Matroska (.mkv), then make sure "
                  f"both Track 1 and Track 2 are checked. This wasn't "
                  f"changed automatically because the correct value varies "
                  f"by OBS version and a wrong guess here risks breaking "
                  f"recording entirely -- this is a one-time manual check.")

    def start_comms_recording(self) -> bool:
        """Switch to comms scene and start recording."""
        if not self._connected or self._client is None:
            return False
        try:
            self._client.call(
                obs_requests.SetCurrentProgramScene(sceneName=SCENE_COMMS)
            )
            status = self._client.call(obs_requests.GetRecordStatus())
            if not status.getOutputActive():
                self._client.call(obs_requests.StartRecord())
                print(f"[OBS] Comms recording started (scene: {SCENE_COMMS})")
            return True
        except Exception as e:
            print(f"[OBS] Comms recording error: {e}")
            return False


    def _aim_game_capture(self) -> None:
        """Scenes made before 2026-12-17 name a window that doesn't exist, so correct it each time it is used."""
        try:
            self._client.call(obs_requests.SetInputSettings(inputName=GAME_INPUT_NAME,
                                                            inputSettings=_GAME_CAPTURE_SETTINGS, overlay=True))
        except Exception as e:
            print(f"[OBS] Could not point the game capture at Siege: {e}")

    def _put_game_in_scene(self, scene: str, scene_items: set, existing: dict) -> bool:
        """Puts the game picture in the recording scene, filling the canvas.

        The recording scene used to get only the two voices. The PC's own OBS had the game in that scene, added by
        hand, so recordings had a picture; the stick's OBS runs portable with a collection this app builds, and from
        2026-12-11 every recording it made was black (checked frame by frame on 2026-12-18). The Film Room and the
        Stats tab's moments open the recording at a kill or a death, which needs the picture. Only the picture: the
        game's sound is already in the recording through desktop audio, and capturing it twice would double it."""
        call = self._client.call
        try:
            if GAME_INPUT_NAME not in existing:
                resp = call(obs_requests.CreateInput(sceneName=scene, inputName=GAME_INPUT_NAME, inputKind="game_capture",
                                                     inputSettings={**_GAME_CAPTURE_SETTINGS, "allow_transparency": False},
                                                     sceneItemEnabled=True))
                existing[GAME_INPUT_NAME] = "game_capture"
                print(f"[OBS] Added the game picture to {scene}.")
            elif GAME_INPUT_NAME not in scene_items:
                resp = call(obs_requests.CreateSceneItem(sceneName=scene, sourceName=GAME_INPUT_NAME,
                                                         sceneItemEnabled=True))
                print(f"[OBS] Added the existing game picture to {scene}.")
            else:
                resp = call(obs_requests.GetSceneItemId(sceneName=scene, sourceName=GAME_INPUT_NAME))
            item = (getattr(resp, "datain", None) or {}).get("sceneItemId")
            self._aim_game_capture()
            video = getattr(call(obs_requests.GetVideoSettings()), "datain", None) or {}
            width, height = video.get("baseWidth"), video.get("baseHeight")
            if item is not None and width and height:
                call(obs_requests.SetSceneItemTransform(sceneName=scene, sceneItemId=item, sceneItemTransform={
                    "positionX": 0, "positionY": 0, "alignment": _ALIGN_TOP_LEFT,
                    "boundsType": "OBS_BOUNDS_SCALE_INNER", "boundsWidth": width, "boundsHeight": height,
                    "boundsAlignment": 0}))
            return True
        except Exception as e:
            print(f"[OBS] Could not put the game picture in {scene}: {e}. The recording will have sound but no picture.")
            return False

    def start_game_recording(self) -> bool:
        """Switch to game scene and start recording (for personal/streaming use)."""
        if not self._connected or self._client is None:
            return False
        self._aim_game_capture()
        try:
            self._client.call(
                obs_requests.SetCurrentProgramScene(sceneName=SCENE_GAME)
            )
            status = self._client.call(obs_requests.GetRecordStatus())
            if not status.getOutputActive():
                self._client.call(obs_requests.StartRecord())
                print(f"[OBS] Game recording started (scene: {SCENE_GAME})")
            return True
        except Exception as e:
            print(f"[OBS] Game recording error: {e}")
            return False


    def get_stream_key(self) -> Optional[str]:
        """The Twitch key OBS currently holds ('' if none), or None if it can't be read.
        Lets the app treat OBS's own saved service settings as one source of the key."""
        if not self._connected or self._client is None:
            return None
        try:
            resp = self._client.call(obs_requests.GetStreamServiceSettings())
            svc = (getattr(resp, "datain", None) or {}).get("streamServiceSettings") or {}
            return str(svc.get("key") or "")
        except Exception as e:
            print(f"[OBS] Could not read stream settings: {e}")
            return None

    def set_stream_key(self, key: str, service: str = "Twitch") -> bool:
        """Push a Twitch stream key into OBS (RTMP-common, auto-selected ingest). This is how
        the key gets 'reflected in' — the host enters it in the app, OBS is configured for them,
        so nobody has to open OBS's Settings → Stream page. The key itself is never logged."""
        if not self._connected or self._client is None:
            return False
        try:
            self._client.call(obs_requests.SetStreamServiceSettings(
                streamServiceType="rtmp_common",
                streamServiceSettings={"service": service, "server": "auto",
                                       "key": key, "bwtest": False},
            ))
            print(f"[OBS] Stream service configured ({service}).")
            return True
        except Exception as e:
            print(f"[OBS] Could not set stream key: {e}")
            return False

    def stream_ready(self) -> dict:
        """Can a stream start right now? {'ready', 'have_key', 'msg'}. A key counts whether it's
        saved in the app or already in OBS. The UI uses this to offer a one-time in-app key prompt
        instead of sending the host into OBS to configure the service by hand."""
        if not self._connected or self._client is None:
            return {"ready": False, "have_key": False, "msg": "OBS is not connected."}
        have_key = bool(settings.TWITCH_STREAM_KEY) or bool(self.get_stream_key())
        if not have_key:
            return {"ready": False, "have_key": False,
                    "msg": "No Twitch stream key yet — enter it once and it's saved for next time."}
        return {"ready": True, "have_key": True, "msg": ""}

    def start_streaming(self) -> bool:
        """Start the Twitch stream on the game scene. Reflects the app's saved stream key into OBS
        first (so the key lives with the app, not only in OBS's own settings), then starts."""
        if not self._connected or self._client is None:
            return False
        saved = settings.TWITCH_STREAM_KEY
        if saved:
            current = self.get_stream_key()
            # Only write when OBS is missing it or has a different one, so we don't churn settings.
            if current is not None and current != saved:
                self.set_stream_key(saved)
        self._aim_game_capture()
        try:
            self._client.call(
                obs_requests.SetCurrentProgramScene(sceneName=SCENE_GAME)
            )
            self._client.call(obs_requests.StartStream())
            print("[OBS] Twitch stream started.")
            return True
        except Exception as e:
            print(f"[OBS] Stream start error: {e}")
            return False


    def stop_streaming(self) -> bool:
        if not self._connected or self._client is None:
            return False
        try:
            self._client.call(obs_requests.StopStream())
            print("[OBS] Stream stopped.")
            return True
        except Exception as e:
            print(f"[OBS] Stream stop error: {e}")
            return False

    # =====================================================
    # SESSION SELF-CHECK
    # =====================================================

    def session_preflight(self, scene_name: Optional[str] = None) -> list[dict]:
        """Checks the things that have silently ruined a recording before, so Start can say what's wrong instead
        of the host finding out in the debrief: OBS connected, Discord running (the team track is captured from
        it), both comms sources present and on their own tracks, the recording format multi-track, and the disk
        not nearly full. Returns [{"ok", "level", "msg"}] (level "warn" = recording still works, "error" = comms
        or the recording itself is at risk). Never raises; a check it can't run is reported, not skipped."""
        checks: list[dict] = []

        def add(ok, msg, level="error"):
            checks.append({"ok": bool(ok), "level": "ok" if ok else level, "msg": msg})

        client = self._client
        if not self._connected or client is None:
            add(False, "OBS is not connected — nothing will be recorded.")
            return checks
        add(True, "OBS is connected.")

        add(_discord_running(), "Discord is running (the team's voice is captured from it)." if _discord_running()
            else "Discord does not appear to be running — the team track will be silent. Open Discord before Start.")

        scene = scene_name or settings.OBS_SCENE_NAME
        try:
            items = {i.get("sourceName") for i in
                     (client.call(obs_requests.GetSceneItemList(sceneName=scene)).getSceneItems() or [])}
            for name, what in ((DISCORD_INPUT_NAME, "the team's Discord audio"), (MIC_INPUT_NAME, "your microphone")):
                add(name in items, f"{what} is in the recording scene." if name in items
                    else f"{what} ({name}) is missing from scene '{scene}'.")
            add(GAME_INPUT_NAME in items, "The game picture is in the recording scene." if GAME_INPUT_NAME in items
                else f"The game picture ({GAME_INPUT_NAME}) is missing from scene '{scene}', so the recording will be "
                     "sound only and the Film Room has nothing to show. Start adds it.", level="warn")
        except Exception as e:
            add(False, f"Could not read the recording scene '{scene}': {e}")

        try:
            fmt = client.call(obs_requests.GetProfileParameter(parameterCategory="AdvOut",
                                                               parameterName="RecFormat2")).datain.get("parameterValue")
            fl = str(fmt or "").lower()
            # mkv, hybrid_mp4/mov and fragmented mp4/mov all hold several audio tracks AND can be read while
            # recording (plain mp4/mov only finish their index at stop). 2026-10-19: a real session recorded
            # mic + Discord as separate tracks on hybrid_mp4, so that is fine, not a warning.
            ok_fmt = any(k in fl for k in ("mkv", "matroska", "hybrid", "fragmented", "fmp4"))
            add(ok_fmt,
                f"Recording format ('{fmt}') keeps the separate voice tracks." if ok_fmt
                else f"Recording format is '{fmt}' — set Recording to Matroska or Hybrid MP4 so your mic and Discord stay separate tracks.",
                level="warn")
        except Exception as e:
            add(False, f"Could not read the recording format: {e}", level="warn")

        try:
            import shutil
            free_gb = shutil.disk_usage(str(RECORDINGS_DIR)).free / (1024 ** 3)
            add(free_gb >= 10, f"{free_gb:.0f} GB free for the recording." if free_gb >= 10
                else f"Only {free_gb:.1f} GB free — a long session may not fit.", level="warn")
        except Exception:
            pass

        return checks


    def get_stream_status(self) -> dict:
        if not self._connected or self._client is None:
            return {"streaming": False, "recording": False}
        try:
            rec    = self._client.call(obs_requests.GetRecordStatus())
            stream = self._client.call(obs_requests.GetStreamStatus())
            return {
                "recording":  bool(rec.getOutputActive()),
                "streaming":  bool(stream.getOutputActive()),
            }
        except Exception:
            return {"streaming": False, "recording": False}
    # =====================================================
    # RECORDING
    # =====================================================

    def ensure_comms_tracks(self, scene_name: Optional[str] = None) -> bool:
        """
        Runs before every recording starts, so it never depends on anyone
        pressing "Set up scenes". Makes sure the recording scene has
        Discord's app audio and your own mic as separate sources, then routes
        EVERY audio source in OBS to track 1 (the full mix) AND its own track:
        your mic -> 2, Discord -> 3, everything else (desktop audio, game --
        which carries in-game voice chat -- and OBS's own global devices) -> 4.
        Records tracks 1-4. See MIX_TRACK for why no source is ever alone on
        its track: a single-track recording must still hold everything.

        Before this, OBS's default Desktop Audio and Mic/Aux sat on every
        track -- and Desktop Audio includes Discord's playback -- so the
        2026-09-29 recording's two tracks were both the whole conversation.

        Returns True only when both comms sources ended up alone on their
        tracks; the result is written to TRACK_LAYOUT_FILE either way so
        packaging knows whether to trust the split.
        """
        client = self._client
        if client is None or not self._connected:
            return False
        scene = scene_name or settings.OBS_SCENE_NAME
        started = time.time()
        ok = True

        def call(req):
            return client.call(req)

        # ── Sources in the recording scene ────────────────────────
        try:
            scene_items = {i.get("sourceName") for i in
                           (call(obs_requests.GetSceneItemList(sceneName=scene)).getSceneItems() or [])}
        except Exception:
            try:
                call(obs_requests.CreateScene(sceneName=scene))
                print(f"[OBS] Created scene: {scene}")
            except Exception as e:
                print(f"[OBS] Could not read or create scene '{scene}': {e}")
            scene_items = set()
        try:
            existing = {i.get("inputName"): i.get("inputKind") for i in
                        (call(obs_requests.GetInputList()).getInputs() or [])}
        except Exception as e:
            print(f"[OBS] Could not list inputs: {e}")
            existing = {}

        for name, kind, input_settings in (
            (DISCORD_INPUT_NAME, "wasapi_process_output_capture", _DISCORD_CAPTURE_SETTINGS),
            (MIC_INPUT_NAME, "wasapi_input_capture", {}),
        ):
            try:
                if name not in existing:
                    call(obs_requests.CreateInput(sceneName=scene, inputName=name, inputKind=kind,
                                                  inputSettings=input_settings, sceneItemEnabled=True))
                    existing[name] = kind
                    print(f"[OBS] Added {name} to {scene}.")
                elif name not in scene_items:
                    call(obs_requests.CreateSceneItem(sceneName=scene, sourceName=name, sceneItemEnabled=True))
                    print(f"[OBS] Added existing {name} to {scene}.")
                if name == DISCORD_INPUT_NAME:
                    # Older setups pointed this at the bare "Discord.exe",
                    # which Application Audio Capture doesn't match.
                    call(obs_requests.SetInputSettings(inputName=name, inputSettings=input_settings,
                                                       overlay=True))
            except Exception as e:
                ok = False
                print(f"[OBS] Could not set up {name}: {e}")

        # ── The game picture ──────────────────────────────────────
        # Not part of `ok`: that says whether the voice tracks can be trusted, which the picture doesn't change.
        self._put_game_in_scene(scene, scene_items, existing)

        # ── Track routing for every audio source ──────────────────
        try:
            special = call(obs_requests.GetSpecialInputs()).datain or {}
            for key in ("desktop1", "desktop2", "mic1", "mic2", "mic3", "mic4"):
                if special.get(key):
                    existing.setdefault(special[key], "global")
        except Exception:
            pass
        for name in existing:
            track = {DISCORD_INPUT_NAME: DISCORD_TRACK, MIC_INPUT_NAME: MIC_TRACK}.get(name, OTHER_TRACK)
            # Its own track AND the mix. Never the own track alone: if the live output turns out to
            # record a single track, that single track must still hold this source.
            try:
                call(obs_requests.SetInputAudioTracks(
                    inputName=name,
                    inputAudioTracks={str(t): t in (track, MIX_TRACK) for t in range(1, 7)}))
            except Exception as e:
                if name in (DISCORD_INPUT_NAME, MIC_INPUT_NAME):
                    ok = False
                    print(f"[OBS] Could not route {name} to track {track}: {e}")
                # anything else is most likely a video-only source: no audio to route

        # ── Record tracks 1-4 ─────────────────────────────────────
        # NOTE the read-back below proves only that the PROFILE CONFIG changed. On a fresh profile
        # the live recording output was already built in Simple mode and keeps recording one track
        # until OBS rebuilds it -- which is exactly how 2026-12-11 passed this check and still wrote
        # a single track. That case is now safe because track 1 is a full mix (see MIX_TRACK), and
        # packaging measures the real file rather than trusting this flag.
        try:
            mode = call(obs_requests.GetProfileParameter(parameterCategory="Output",
                                                         parameterName="Mode")).datain.get("parameterValue")
            if mode != "Advanced":
                call(obs_requests.SetProfileParameter(parameterCategory="Output", parameterName="Mode",
                                                      parameterValue="Advanced"))
                print("[OBS] Switched the profile to Advanced output. If this is a fresh profile, THIS "
                      "recording may still be single-track (OBS applies it on the next output rebuild); "
                      "track 1 carries everything either way.")
            call(obs_requests.SetProfileParameter(parameterCategory="AdvOut", parameterName="RecTracks",
                                                  parameterValue=REC_TRACKS_MASK))
            got = call(obs_requests.GetProfileParameter(parameterCategory="AdvOut",
                                                        parameterName="RecTracks")).datain.get("parameterValue")
            if str(got) != REC_TRACKS_MASK:
                ok = False
                print(f"[OBS] Recording tracks setting reads back as {got!r}, not {REC_TRACKS_MASK}.")
        except Exception as e:
            ok = False
            print(f"[OBS] Could not set recording tracks: {e}")

        record_track_layout(started, TRACK_LAYOUT if ok else None)
        print("[OBS] Comms tracks ready: track 1 = everything, 2 = your mic, 3 = Discord, 4 = game "
              "(incl. in-game voice)." if ok
              else "[OBS] Comms track setup incomplete -- this recording will be treated as one mixed track.")
        return ok

    def start_recording(self) -> bool:
        if not self._connected or self._client is None:
            print("[OBS] Not connected.")
            return False
        try:
            status = self._client.call(obs_requests.GetRecordStatus())
            if not status.getOutputActive():
                # A second session in the same run starts from the user's own setup again (switched back at
                # the last stop): move to ours first. The folder is per profile, so set it whichever one is
                # active: 2026-12-16 a profile from another PC kept a folder that didn't exist here.
                self.use_own_setup()
                self._set_record_folder()
                self.ensure_comms_tracks()      # creates the scene on a fresh collection, so before switching to it
            self._client.call(
                obs_requests.SetCurrentProgramScene(
                    sceneName=settings.OBS_SCENE_NAME
                )
            )
            if not status.getOutputActive():
                self._started_at = time.time()
                self._client.call(obs_requests.StartRecord())
                # OBS answers "ok" even when it then can't open the file, so ask it.
                if not self._wait_until_recording():
                    print("[OBS] OBS accepted the start but is not recording. Look for an error window in OBS.")
                    return False
                print(f"[OBS] Recording started.")
            else:
                print("[OBS] Already recording.")
            return True
        except Exception as e:
            print(f"[OBS] Error starting recording: {e}")
            return False

    def _set_record_folder(self) -> None:
        self._client.call(obs_requests.SetRecordDirectory(recordDirectory=str(RECORDINGS_DIR)))

    def _wait_until_recording(self, seconds: float = 5.0) -> bool:
        for _ in range(int(seconds * 2)):
            if self._client.call(obs_requests.GetRecordStatus()).getOutputActive():
                return True
            time.sleep(0.5)
        return False

    def stop_recording(self) -> Optional[str]:
        if not self._connected or self._client is None:
            return None
        try:
            response = self._client.call(obs_requests.StopRecord())

            # Try all known path field names across obs-websocket versions
            save_path = None
            for getter in ["getOutputPath", "getOutputFilePath"]:
                try:
                    fn = getattr(response, getter, None)
                    if fn:
                        result = fn()
                        if result:
                            save_path = result
                            break
                except Exception:
                    pass

            if not save_path:
                try:
                    d = response.datain
                    save_path = (
                        d.get("outputPath")
                        or d.get("outputFilePath")
                        or d.get("output-path")
                    )
                except Exception:
                    pass

            # Back to the user's own OBS setup once the file is closed (OBS won't switch profiles mid-write).
            for _ in range(10):
                if self.restore_user_setup():
                    break
                time.sleep(1)

            if save_path:
                print(f"[OBS] Recording saved → {save_path}")
            else:
                # The newest file, but never one from before this recording started: that is an earlier session.
                save_path = self.get_active_recording_path(since=self._started_at)
                print(f"[OBS] Path not returned — using latest file: {save_path}" if save_path
                      else "[OBS] Warning: this session has no recording file.")

            return save_path
        except Exception as e:
            print(f"[OBS] Error stopping recording: {e}")
            return None

    def get_active_recording_path(self, since: Optional[float] = None) -> Optional[str]:
        """
        Best-effort path of the recording currently being written.

        obs-websocket only reports an output path when recording *stops*, so
        while a session is live the newest file in the recordings folder is
        the only way to identify it. That is enough for slicing each finished
        match's audio out mid-session, which is what lets a match be packaged
        and uploaded before you ever press stop.

        `since` is the epoch the recording started. Pass it. Without it this
        returns whatever file is newest, and called the instant StartRecord
        returns -- before OBS has created the new file -- that is the PREVIOUS
        session's recording. That happened on 2026-12-11: the session logged
        "Recording to: 2026-12-02 16-07-50.mp4", nine days stale, and the two
        matches packaged mid-session were cut from it and came out as pure
        digital silence while the one packaged at stop (by then the right file)
        had real sound. With `since`, a file older than the recording is never
        returned; None means "OBS hasn't created it yet -- ask again later".

        Note this needs OBS set to Matroska (.mkv): an MP4's index is only
        written when recording ends, so an in-progress MP4 generally cannot
        be read back. setup_scenes() already asks for .mkv for the separate
        mic/Discord tracks -- same setting, second reason.
        """
        try:
            files = sorted(
                list(RECORDINGS_DIR.glob("*.mkv")) + list(RECORDINGS_DIR.glob("*.mp4")),
                key=lambda f: f.stat().st_mtime,
                reverse=True,
            )
            if since is not None:
                # A little slack: the file's mtime is set when OBS opens it, a
                # moment after StartRecord. A file from before the recording
                # began can never be the one being written.
                files = [f for f in files if f.stat().st_mtime >= since - 5]
            return str(files[0]) if files else None
        except Exception as e:
            print(f"[OBS] Could not resolve the active recording path: {e}")
            return None

    def recording_info(self) -> Optional[dict]:
        """{"active", "seconds", "mb"} straight from OBS, or None when it can't be asked."""
        if not self._connected or self._client is None:
            return None
        try:
            d = self._client.call(obs_requests.GetRecordStatus()).datain
            return {"active": bool(d.get("outputActive")), "seconds": (d.get("outputDuration") or 0) / 1000,
                    "mb": (d.get("outputBytes") or 0) / 1e6}
        except Exception as e:
            print(f"[OBS] recording status: {e}")
            return None

    def get_recording_status(self) -> bool:
        if not self._connected or self._client is None:
            return False
        try:
            status = self._client.call(obs_requests.GetRecordStatus())
            return bool(status.getOutputActive())
        except Exception:
            return False
        
    def ensure_recording(self) -> bool:
        """
        Checks if OBS is still recording. If it stopped unexpectedly,
        attempts to restart it. Returns True if recording is active after check.
        """
        if not self._connected or self._client is None:
            return False
        try:
            status = self._client.call(obs_requests.GetRecordStatus())
            if status.getOutputActive():
                return True
            # Recording stopped — try to restart
            print("[OBS] Recording stopped unexpectedly — restarting...")
            self._set_record_folder()
            self._client.call(obs_requests.StartRecord())
            if self._wait_until_recording():
                print("[OBS] Recording restarted successfully.")
                return True
            print("[OBS] Could not restart recording.")
            return False
        except Exception as e:
            print(f"[OBS] ensure_recording error: {e}")
            # Try full reconnect
            try:
                self.disconnect()
                time.sleep(2)
                if self.connect():
                    self._client.call(obs_requests.StartRecord())
                    print("[OBS] Reconnected and restarted recording.")
                    return True
            except Exception as e2:
                print(f"[OBS] Reconnect failed: {e2}")
            return False