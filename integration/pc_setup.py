"""
Everything about a PC that changes how Siege aims: its mouse and DPI, Windows' mouse settings, the monitor and the
game's own settings. The app lives on a USB stick, so each PC it is opened on is remembered (data/pc_setups.json) and
the stick can compare them.

Reading is automatic. Writing happens only when the host presses the button (apply): it edits the same
GameSettings.ini the game's menus edit, only while Siege is closed, and keeps a copy so it can be undone. Nothing here
touches the running game.
"""
from __future__ import annotations

import ctypes
import json
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from integration import sensitivity

PAPER_INCHES = 11.0                        # the long side of a sheet of US letter paper, for measuring DPI
USUAL_DPI = (400, 450, 500, 600, 800, 900, 1000, 1200, 1600, 1800, 2000, 2400, 3200, 4000, 6400)
_WINDOWS = sys.platform == "win32"
_reading = threading.Lock()                # the app starts a reading when it opens, the tab when it is shown


# ── Where it is kept ─────────────────────────────────────────────────────────

def _file() -> Path:
    from app.config import DATA_DIR
    return DATA_DIR / "pc_setups.json"


def load() -> dict:
    """{"pcs": {name: snapshot}, "feel": what the host wants to play on, or None}."""
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"pcs": data.get("pcs") or {}, "feel": data.get("feel")}


def _save(data: dict) -> None:
    tmp = _file().with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(_file())


def set_feel(feel: Optional[dict]) -> None:
    data = load()
    data["feel"] = feel
    _save(data)


# ── Reading this PC ──────────────────────────────────────────────────────────

def siege_running() -> bool:
    if not _WINDOWS:
        return False
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, errors="replace",
                         creationflags=0x08000000).stdout.lower()
    return "rainbowsix" in out


def display() -> dict:
    """{"hz": refresh rate now, "max_hz": the highest at this resolution} for the main monitor."""
    if not _WINDOWS:
        return {}

    class Mode(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar * 32), ("v", ctypes.c_ushort * 4), ("fields", ctypes.c_ulong),
                    ("pos", ctypes.c_long * 2), ("orient", ctypes.c_ulong * 2), ("x", ctypes.c_short * 5),
                    ("form", ctypes.c_wchar * 32), ("log", ctypes.c_ushort), ("bits", ctypes.c_ulong),
                    ("width", ctypes.c_ulong), ("height", ctypes.c_ulong), ("flags", ctypes.c_ulong),
                    ("hz", ctypes.c_ulong), ("rest", ctypes.c_ulong * 8)]

    user32, modes, i = ctypes.windll.user32, [], 0
    now = Mode()
    now.v[2] = ctypes.sizeof(Mode)                                          # dmSize
    if not user32.EnumDisplaySettingsW(None, -1, ctypes.byref(now)):
        return {}
    while True:
        m = Mode()
        m.v[2] = ctypes.sizeof(Mode)
        if not user32.EnumDisplaySettingsW(None, i, ctypes.byref(m)):
            break
        modes.append((m.width, m.height, m.hz))
        i += 1
    return {"hz": now.hz, "max_hz": max([h for w, hh, h in modes if (w, hh) == (now.width, now.height)] + [now.hz]),
            "width": now.width, "height": now.height}


class _Hid:
    """Just enough of Windows' HID calls to name the mice and ask a Razer one for its DPI."""

    def __init__(self):
        from ctypes import wintypes as w
        self.w = w
        self.setup, self.hid, self.k32 = (ctypes.WinDLL(n) for n in ("setupapi", "hid", "kernel32"))
        p, d = ctypes.c_void_p, w.DWORD
        self.setup.SetupDiGetClassDevsW.restype = p
        self.setup.SetupDiGetClassDevsW.argtypes = [p, w.LPCWSTR, w.HWND, d]
        self.setup.SetupDiEnumDeviceInterfaces.argtypes = [p, p, p, d, p]
        self.setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [p, p, p, d, p, p]
        self.setup.SetupDiDestroyDeviceInfoList.argtypes = [p]
        self.k32.CreateFileW.restype = p
        self.k32.CreateFileW.argtypes = [w.LPCWSTR, d, d, p, d, d, p]
        self.k32.CloseHandle.argtypes = [p]
        for f in (self.hid.HidD_SetFeature, self.hid.HidD_GetFeature, self.hid.HidD_GetProductString,
                  self.hid.HidD_GetManufacturerString):
            f.argtypes = [p, p, w.ULONG]
        self.hid.HidD_GetPreparsedData.argtypes = [p, p]
        self.hid.HidD_FreePreparsedData.argtypes = [p]
        self.hid.HidP_GetCaps.argtypes = [p, p]

    def paths(self) -> list[str]:
        guid, found = (ctypes.c_ubyte * 16)(), []
        self.hid.HidD_GetHidGuid(ctypes.byref(guid))
        devs = self.setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)      # present, interfaces

        class Iface(ctypes.Structure):
            _fields_ = [("size", self.w.DWORD), ("guid", ctypes.c_ubyte * 16), ("flags", self.w.DWORD),
                        ("reserved", ctypes.c_void_p)]

        i = 0
        while True:
            d = Iface(size=ctypes.sizeof(Iface))
            if not self.setup.SetupDiEnumDeviceInterfaces(devs, None, ctypes.byref(guid), i, ctypes.byref(d)):
                break
            i += 1
            n = self.w.DWORD()
            self.setup.SetupDiGetDeviceInterfaceDetailW(devs, ctypes.byref(d), None, 0, ctypes.byref(n), None)
            buf = ctypes.create_string_buffer(max(n.value, 8))
            ctypes.cast(buf, ctypes.POINTER(self.w.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if self.setup.SetupDiGetDeviceInterfaceDetailW(devs, ctypes.byref(d), buf, n, None, None):
                found.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
        self.setup.SetupDiDestroyDeviceInfoList(devs)
        return found

    def open(self, path: str):
        h = self.k32.CreateFileW(path, 0, 3, None, 3, 0, None)              # no read or write access: name it, ask it
        return None if h in (None, ctypes.c_void_p(-1).value) else h

    def caps(self, h) -> tuple[int, int, int]:
        """(usage page, usage, feature report length)"""
        data, caps = ctypes.c_void_p(), (ctypes.c_ushort * 64)()
        if not self.hid.HidD_GetPreparsedData(h, ctypes.byref(data)):
            return 0, 0, 0
        self.hid.HidP_GetCaps(data, ctypes.byref(caps))
        self.hid.HidD_FreePreparsedData(data)
        return caps[1], caps[0], caps[4]

    def name(self, h) -> str:
        buf, parts = ctypes.create_unicode_buffer(128), []
        for f in (self.hid.HidD_GetManufacturerString, self.hid.HidD_GetProductString):
            buf.value = ""
            if f(h, buf, ctypes.sizeof(buf)) and buf.value.strip():
                parts.append(buf.value.strip())
        return parts[-1] if len(parts) == 2 and parts[1].lower().startswith(parts[0].lower()) else " ".join(parts)


def razer_request(transaction: int) -> bytes:
    """Razer's "what is the current DPI?" message (a question only: command 0x04/0x85), per the OpenRazer project."""
    r = bytearray(90)
    r[1], r[5], r[6], r[7] = transaction, 7, 0x04, 0x85
    for b in r[2:88]:
        r[88] ^= b
    return bytes(r)


def razer_dpi(reply: bytes) -> Optional[int]:
    """The DPI in a reply, or None when the mouse is asleep or doesn't know the question."""
    if len(reply) < 90 or reply[0] != 2 or (reply[6], reply[7]) != (0x04, 0x85):
        return None
    return (reply[9] << 8 | reply[10]) or None


def mice(ask_dpi: bool = True) -> list[dict]:
    """[{"name", "dpi" or None}] for the mice plugged in. Only Razer mice can be asked for their DPI."""
    if not _WINDOWS:
        return []
    hid, out = _Hid(), {}
    for path in hid.paths():
        h = hid.open(path)
        if h is None:
            continue
        try:
            page, usage, feature = hid.caps(h)
            name = hid.name(h)
            if (page, usage) != (1, 2) or "keyboard" in name.lower():
                continue
            m = out.setdefault(name or "Unnamed mouse", {"name": name or "Unnamed mouse", "dpi": None})
            if ask_dpi and feature == 91 and "vid_1532" in path.lower():
                m["dpi"] = m["dpi"] or _ask_razer(hid, h)
        finally:
            hid.k32.CloseHandle(h)
    return list(out.values())


def _ask_razer(hid: _Hid, h) -> Optional[int]:
    for transaction in (0x1F, 0x3F, 0xFF):                                  # newer to older mice
        for _ in range(2):
            ask = ctypes.create_string_buffer(b"\0" + razer_request(transaction), 91)
            if not hid.hid.HidD_SetFeature(h, ask, 91):
                return None
            time.sleep(0.06)
            got = ctypes.create_string_buffer(91)
            if hid.hid.HidD_GetFeature(h, got, 91):
                dpi = razer_dpi(got.raw[1:])
                if dpi:
                    return dpi
    return None


def snapshot() -> Optional[dict]:
    """Reads this PC and remembers it. None when Siege has no settings here (nothing to compare)."""
    with _reading:
        return _snapshot()


def _snapshot() -> Optional[dict]:
    setup = sensitivity.current()
    if setup is None:
        return None
    data = load()
    old = data["pcs"].get(setup["pc"]) or {}
    setup["mice"] = mice(ask_dpi=not siege_running())
    setup["display"] = display()
    setup["seen"] = datetime.now().isoformat(timespec="seconds")
    asked = {m["dpi"] for m in setup["mice"] if m["dpi"]}
    if len(asked) == 1 and sensitivity.tool():
        sensitivity.save_profile(setup, asked.pop())
    elif old and [m["name"] for m in old.get("mice") or []] != [m["name"] for m in setup["mice"]]:
        setup["mouse_changed"] = True                                        # the saved DPI may be another mouse's
    if old.get("mouse_changed") and not asked and "mouse_changed" not in setup:
        setup["mouse_changed"] = True
    setup["dpi"] = None if setup.get("mouse_changed") else sensitivity.get_dpi(setup["pc"])
    data["pcs"][setup["pc"]] = setup
    _save(data)
    return setup


def set_dpi(setup: dict, dpi: float) -> None:
    """A DPI the host typed or measured for this PC. Raises ValueError on a bad one."""
    sensitivity.save_profile(setup, dpi)
    data = load()
    pc = data["pcs"].get(setup["pc"])
    if pc:
        pc.pop("mouse_changed", None)
        pc["dpi"] = sensitivity.get_dpi(setup["pc"])
        _save(data)


def measured_dpi(counts: float, inches: float = PAPER_INCHES) -> int:
    """DPI from a slide of known length, moved to the usual value when it is within 4% of one."""
    dpi = abs(counts) / inches
    near = min(USUAL_DPI, key=lambda u: abs(u - dpi) / u)
    return near if abs(near - dpi) / near <= 0.04 else round(dpi)


# ── Setting a PC up ──────────────────────────────────────────────────────────

def _ini_text(text: str, changes: dict[str, Any]) -> str:
    """GameSettings.ini with just these values changed. Raises ValueError when the file doesn't have one of them."""
    for key, value in changes.items():
        new, n = re.subn(rf"(?m)^({re.escape(key)}=)([^\r\n]*)", lambda m: m[1] + _like(m[2], value), text)
        if n != 1:
            raise ValueError(f"Siege's settings file has no single {key} line, so nothing was changed.")
        text = new
    return text


def _like(old: str, value: float) -> str:
    return f"{value:.6f}" if "." in old else f"{round(value)}"


def _windows_mouse(threshold1: int, threshold2: int, speed: int) -> None:
    values = (ctypes.c_int * 3)(threshold1, threshold2, speed)
    if not ctypes.windll.user32.SystemParametersInfoW(4, 0, values, 3):      # SPI_SETMOUSE, saved and announced
        raise OSError("Windows refused to change the mouse acceleration setting.")


def _read_windows_mouse() -> list[int]:
    values = (ctypes.c_int * 3)()
    ctypes.windll.user32.SystemParametersInfoW(3, 0, values, 0)              # SPI_GETMOUSE
    return list(values)


def _backup_file(pc: str) -> Path:
    from app.config import DATA_DIR
    return DATA_DIR / f"siege_settings_backup_{re.sub(r'[^A-Za-z0-9_-]', '_', pc)}.json"


def apply(changes: dict[str, Any], acceleration_off: bool) -> None:
    """Writes the changes to Siege's settings file on this PC, and turns Windows' mouse acceleration off if asked.
    Raises ValueError or OSError, with nothing changed, when it can't."""
    if siege_running():
        raise ValueError("Close Siege first: it writes its own settings over these when it closes.")
    path = sensitivity.settings_file()
    if path is None:
        raise ValueError("Siege has no saved settings on this PC yet. Open Siege once, then close it.")
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    new = _ini_text(text, changes)
    _backup_file(sensitivity.pc_name()).write_text(json.dumps(
        {"file": str(path), "text": text, "mouse": _read_windows_mouse() if _WINDOWS else None,
         "saved": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")
    path.write_bytes(new.encode("utf-8"))
    if acceleration_off:
        _windows_mouse(0, 0, 0)


def can_undo() -> bool:
    return _backup_file(sensitivity.pc_name()).exists()


def undo() -> None:
    """Puts back what apply() last changed on this PC."""
    if siege_running():
        raise ValueError("Close Siege first.")
    backup = _backup_file(sensitivity.pc_name())
    b = json.loads(backup.read_text(encoding="utf-8"))
    Path(b["file"]).write_bytes(b["text"].encode("utf-8"))
    if b.get("mouse"):
        _windows_mouse(*b["mouse"])
    backup.unlink()
