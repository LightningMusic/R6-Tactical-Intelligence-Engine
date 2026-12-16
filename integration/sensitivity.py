"""
The host's mouse and Siege sensitivity: what it is now, what it was in each match, and Hector's SensBridge tool.

SensBridge (third_party/sensbridge, not in git) is used exactly as Hector wrote it: its formulas turn settings into
cm/360, its profile file holds the mouse DPI for each PC, and its own pages do conversions and practice. Nothing here
changes a setting, writes to the game's files or touches the running game: Siege's GameSettings.ini is only read.

A replay carries the Ubisoft account that recorded it, and Siege keeps each account's settings in a folder with that
same id, so a match imported on the PC it was played on can be stamped with the settings it was played with.
"""
from __future__ import annotations

import configparser
import importlib.util
import json
import os
import platform
import socket
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

METRIC = "sens_setup"                    # derived_metrics row: the settings a match was played with
STAMP_WITHIN = timedelta(hours=24)       # an older match may have been played on settings changed since
FIRST_PORT = 8765
KEEP = ("MouseYawSensitivity", "MousePitchSensitivity", "MouseSensitivityMultiplierUnit", "AimDownSightsMouse",
        "ADSMouseUseSpecific", "ADSMouseMultiplierUnit", "XFactorAiming", "RawInputMouseKeyboard", "DefaultFOV",
        "ResolutionWidth", "ResolutionHeight", "RefreshRate", "WindowMode", "VSync", "FPSLimit", "AspectRatio", "ADSMouseSensitivityGlobal", "ADSMouseSensitivity1x",
        "ADSMouseSensitivity1xHalf", "ADSMouseSensitivity2x", "ADSMouseSensitivity2xHalf", "ADSMouseSensitivity3x",
        "ADSMouseSensitivity4x", "ADSMouseSensitivity5x", "ADSMouseSensitivity8x", "ADSMouseSensitivity12x")


# ── Hector's tool ────────────────────────────────────────────────────────────

_tool: Any = None


def tool():
    """The SensBridge module, or None when this copy of the app doesn't have it."""
    global _tool
    if _tool is None:
        from app.config import BUNDLE_DIR
        for path in (BUNDLE_DIR / "third_party" / "sensbridge" / "sensbridge.py",                    # in the app
                     BUNDLE_DIR / "third_party" / "sensbridge" / "SensBridge" / "sensbridge.py"):    # in the repo
            if path.exists():
                spec = importlib.util.spec_from_file_location("sensbridge", path)
                module = importlib.util.module_from_spec(spec)
                sys.modules["sensbridge"] = module
                spec.loader.exec_module(module)
                _tool = module
                break
    return _tool


def _store():
    from app.config import DATA_DIR
    return tool().Store(DATA_DIR / "sensbridge.json")


# ── Reading the settings ─────────────────────────────────────────────────────

def pc_name() -> str:
    return platform.node() or "this PC"


def _documents() -> list[Path]:
    found = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
            found.append(Path(os.path.expandvars(winreg.QueryValueEx(k, "Personal")[0])))
    except (ImportError, OSError):
        pass
    found.append(Path.home() / "Documents")
    return list(dict.fromkeys(found))


def settings_file(account: Optional[str] = None, documents: Optional[list[Path]] = None) -> Optional[Path]:
    """Siege's settings file for one Ubisoft account; without an account, the one written most recently."""
    files = [f for d in (documents or _documents())
             for f in (d / "My Games" / "Rainbow Six - Siege").glob("*/GameSettings.ini")]
    if account:
        files = [f for f in files if f.parent.name.lower() == account.lower()]
    return max(files, key=lambda f: f.stat().st_mtime, default=None)


def read_siege(path: Path) -> dict[str, float]:
    """The mouse, zoom and view settings in a GameSettings.ini, as numbers."""
    parser = configparser.ConfigParser(strict=False, interpolation=None, comment_prefixes=(";", "#"))
    parser.optionxform = str
    parser.read_string(path.read_text(encoding="utf-8-sig", errors="replace"))
    out = {}
    for section in parser.sections():
        for key, value in parser.items(section):
            if key in KEEP:
                try:
                    out[key] = float(value)
                except ValueError:
                    pass
    return out


def current(account: Optional[str] = None) -> Optional[dict]:
    """{"pc", "siege", "acceleration", "pointer_speed"} for this PC, or None when Siege has no settings here."""
    path = settings_file(account)
    if path is None:
        return None
    siege = read_siege(path)
    if not siege.get("MouseYawSensitivity"):
        return None
    mouse = tool().read_windows_mouse() if tool() else {}
    return {"pc": pc_name(), "siege": siege, "acceleration": mouse.get("enhance_pointer_precision"),
            "pointer_speed": mouse.get("pointer_speed")}


def ads_value(siege: dict) -> Optional[float]:
    """The aim-down-sights value on the menu's scale, where 50 is neutral. The 1x value when set per scope."""
    per_scope = siege.get("ADSMouseUseSpecific")
    value = siege.get("ADSMouseSensitivity1x") if per_scope else siege.get("AimDownSightsMouse")
    unit = siege.get("ADSMouseMultiplierUnit") or siege.get("XFactorAiming") or 0.02
    return value * unit / 0.02 if value else None


def cm360(sens: Optional[float], multiplier: Optional[float], dpi: Optional[float]) -> Optional[float]:
    """Mouse travel for a full turn, by SensBridge's Siege formula."""
    sb = tool()
    if not (sb and sens and dpi):
        return None
    return sb.cm360(sb.deg_per_count(sb.GAME_INDEX["r6"], sens, multiplier), dpi)


def acceleration_risk(setup: dict) -> bool:
    """Windows acceleration is on and Siege isn't using raw input, so the acceleration may reach the aim."""
    return bool(setup.get("acceleration")) and not setup["siege"].get("RawInputMouseKeyboard")


# ── Mouse DPI (kept in SensBridge's own profile, so a calibration there is picked up here) ───────────────────────

def _profile_name(pc: str) -> str:
    return tool().clean_text(f"Siege on {pc}", 60)


def get_dpi(pc: Optional[str] = None) -> Optional[float]:
    if tool() is None:
        return None
    return (_store().get_profile(_profile_name(pc or pc_name())) or {}).get("dpi")


def save_profile(setup: dict, dpi: float) -> dict:
    """Puts this PC's real Siege settings into SensBridge as its active profile. Raises ValueError on a bad DPI."""
    sb, store, siege = tool(), _store(), setup["siege"]
    try:
        profile = store.put_profile(sb.make_profile(store, {
            "name": _profile_name(setup["pc"]), "game": "r6", "sens": siege["MouseYawSensitivity"],
            "vsens": siege.get("MousePitchSensitivity"), "dpi": dpi,
            "multiplier": siege.get("MouseSensitivityMultiplierUnit"), "winspeed": setup.get("pointer_speed"),
            "ads_style": 0, "ads_value": ads_value(siege), "notes": "Read from Siege by R6Analyzer"}))
        store.set_active(profile["name"])
    except sb.ApiError as e:
        raise ValueError(e.message) from e
    return profile


# ── Opening the tool ─────────────────────────────────────────────────────────

_running: dict = {}


def open_tool(page: str = "", open_browser: bool = True) -> str:
    """Starts SensBridge on this PC only (127.0.0.1) and opens it in the browser. Returns its address."""
    import webbrowser
    if not (_running and _running["thread"].is_alive()):
        port = next(p for p in range(FIRST_PORT, FIRST_PORT + 20) if _free(p))
        thread = threading.Thread(target=tool().serve, name="sensbridge", daemon=True,
                                  args=(_store(), "127.0.0.1", port, None, [], False, False, None, None, True))
        thread.start()
        _running.update(thread=thread, port=port)
        for _ in range(50):                                    # the page is asked for straight away
            if not _free(port):
                break
            threading.Event().wait(0.05)
    url = f"http://127.0.0.1:{_running['port']}/{page}"
    if open_browser:
        webbrowser.open(url)
    return url


def _free(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.2)
        return s.connect_ex(("127.0.0.1", port)) != 0


# ── Stamping matches ─────────────────────────────────────────────────────────

def stamp_matches(db, results: list, log: Callable[[str], None] = lambda _m: None,
                  now: Optional[datetime] = None) -> int:
    """Saves the settings each freshly imported match was played with. A match is left alone when it already has
    them, was played more than a day ago, or was recorded by an account that has no Siege settings on this PC."""
    now, done = now or datetime.now(), 0
    for r in results:
        if not (r.match_id and r.recorder_profile and r.played_at):
            continue
        age = now - datetime.fromisoformat(str(r.played_at).rstrip("Z"))       # local digits: match_builder._played_at
        if not -timedelta(hours=1) <= age <= STAMP_WITHIN:
            continue
        setup = current(r.recorder_profile)
        if setup is None:
            continue
        setup.update(player=r.recorder_name, dpi=get_dpi(setup["pc"]))
        with db.get_connection() as conn:
            if conn.execute("SELECT 1 FROM derived_metrics WHERE match_id = ? AND metric_name = ?",
                            (r.match_id, METRIC)).fetchone():
                continue
            conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, "
                         "metric_text) VALUES (?, ?, 0, 0, ?)", (r.match_id, METRIC, json.dumps(setup)))
            conn.commit()
        done += 1
        log(f"  Saved the sensitivity match {r.match_id} was played on.")
    return done


def stamps(db) -> dict[int, dict]:
    """{match id: the settings it was played with}. A DPI entered later fills in stamps that had none."""
    with db.get_connection() as conn:
        rows = conn.execute("SELECT match_id, metric_text FROM derived_metrics WHERE metric_name = ?",
                            (METRIC,)).fetchall()
    out = {int(m): json.loads(t) for m, t in rows if t}
    for s in out.values():
        s["dpi"] = s.get("dpi") or get_dpi(s["pc"])
    return out
