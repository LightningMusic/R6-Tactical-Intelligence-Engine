"""
One aim for every PC. A "feel" is how far the mouse moves for a full turn (cm) plus the zoom and view settings that go
with it; plan() says what each PC has to change to have that feel, using that PC's own mouse DPI.

The advice on raw input, acceleration and refresh rate is the same for everyone: it makes the same hand movement give
the same turn every time, on every PC. The distance is personal. PRO_* come from SensLab's table of 113 Siege pros
(senslab.pro/pro-settings/r6siege, read 2026-12-16): median eDPI 4000, the middle half 3600 to 4800. They are a
sensible place to start, not proof that a number is right for the host.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from analysis.sens_results import MIN_ROUNDS
from integration.sensitivity import ads_value, cm360

PRO_CM = 40.0
PRO_RANGE = (33.0, 44.0)
STEP = 1.4                 # the most to slow down or speed up in one go: a bigger jump mostly measures unfamiliarity
CLOSE = 0.04               # two feels within 4% are the same: closer than a whole-number sensitivity can always get


@dataclass
class Change:
    name: str
    now: str
    want: str
    why: str
    ini: Optional[dict[str, Any]] = None       # what to write in GameSettings.ini; None: Windows, or not ours to change


def effective(siege: dict) -> Optional[float]:
    """The in-game sensitivity as if the multiplier were the default 0.02."""
    sens = siege.get("MouseYawSensitivity")
    return sens * (siege.get("MouseSensitivityMultiplierUnit") or 0.02) / 0.02 if sens else None


def cm_of(pc: dict) -> Optional[float]:
    s = pc["siege"]
    return cm360(s.get("MouseYawSensitivity"), s.get("MouseSensitivityMultiplierUnit"), pc.get("dpi"))


def feel_of(pc: dict) -> Optional[dict]:
    cm = cm_of(pc)
    return None if cm is None else {"cm": round(cm, 2), "ads": ads_value(pc["siege"]), "from": pc["pc"],
                                    "fov": pc["siege"].get("DefaultFOV"), "aspect": pc["siege"].get("AspectRatio")}


def suggest(pcs: dict[str, dict]) -> tuple[Optional[dict], str]:
    """(the feel to use on every PC, why). Keeps one the host already has when it is in the usual range."""
    feels = [f for f in map(feel_of, pcs.values()) if f]
    if not feels:
        return None, "Needs the mouse DPI of at least one PC."
    near = min(feels, key=lambda f: abs(f["cm"] - PRO_CM))
    low, high = PRO_RANGE
    if low <= near["cm"] <= high:
        return near, (f"{near['cm']:.0f} cm per full turn is what you already have on {near['from']}, and it is inside "
                      f"the range most pros use ({low:.0f} to {high:.0f} cm).")
    fast = near["cm"] < low
    cm = round(min(low, near["cm"] * STEP) if fast else max(high, near["cm"] / STEP), 1)
    return {**near, "cm": cm, "from": None}, (
        f"You turn {'faster' if fast else 'slower'} than most pros: a full turn takes you {near['cm']:.0f} cm of mouse "
        f"movement on {near['from']}, and most of them use {low:.0f} to {high:.0f}. This is one step that way"
        + ("" if cm in PRO_RANGE else ", not the whole distance, so your aim can keep up")
        + f". Play about {MIN_ROUNDS} rounds on it before deciding.")


def sensitivity_for(cm: float, dpi: float) -> int:
    """The whole-number sensitivity (multiplier 0.02) closest to a feel on a mouse with this DPI."""
    per_sens_1 = cm360(1, 0.02, dpi)
    return max(1, min(100, round(per_sens_1 / cm)))


def plan(pc: dict, feel: Optional[dict]) -> list[Change]:
    """What to change on this PC. Empty when it is already right."""
    s, out = pc["siege"], []
    now_sens = f"{s.get('MouseYawSensitivity', 0):g} / {s.get('MousePitchSensitivity', 0):g}"
    have = cm_of(pc)
    if feel and have:
        want = sensitivity_for(feel["cm"], pc["dpi"])
        uneven = s.get("MouseYawSensitivity") != s.get("MousePitchSensitivity")
        if uneven or (abs(have - feel["cm"]) / feel["cm"] > CLOSE and effective(s) != want):
            got = cm360(want, 0.02, pc["dpi"])
            out.append(Change("Sensitivity (horizontal / vertical)", now_sens, f"{want} / {want}",
                              f"Gives {got:.1f} cm per full turn here; you have {have:.1f} cm now.",
                              {"MouseYawSensitivity": want, "MousePitchSensitivity": want,
                               # many files don't have this line, and then the game uses 0.02
                               **({"MouseSensitivityMultiplierUnit": 0.02} if "MouseSensitivityMultiplierUnit" in s
                                  else {})}))
    if feel and feel.get("ads") and not s.get("ADSMouseUseSpecific") and ads_value(s) not in (None, feel["ads"]):
        out.append(Change("Aim down sights", f"{ads_value(s):g}", f"{feel['ads']:g}", "The same on every PC.",
                          {"AimDownSightsMouse": feel["ads"]}))
    if not s.get("RawInputMouseKeyboard"):
        out.append(Change("Raw mouse input (Siege)", "Off", "On",
                          "Siege takes the movement from the mouse itself, not Windows' version of it.",
                          {"RawInputMouseKeyboard": 1}))
    if pc.get("acceleration"):
        out.append(Change("Windows \"Enhance pointer precision\"", "On", "Off",
                          "This is mouse acceleration: a fast flick can turn you further than a slow one."))
    hz, top = s.get("RefreshRate"), (pc.get("display") or {}).get("max_hz")
    if s.get("WindowMode") == 0 and hz and top and hz < top - 1:
        out.append(Change("Siege refresh rate", f"{hz:g} Hz", f"{top:g} Hz",
                          "Your monitor can show more than Siege's settings ask for in fullscreen.", {"RefreshRate": top}))
    if s.get("VSync"):
        out.append(Change("VSync", "On", "Off", "It adds a delay between your hand and the screen.", {"VSync": 0}))
    for key, field, name in (("DefaultFOV", "fov", "Field of view"), ("AspectRatio", "aspect", "Aspect ratio")):
        if feel and feel.get(field) is not None and s.get(key) is not None and s[key] != feel[field]:
            out.append(Change(name, f"{s[key]:g}", f"{feel[field]:g}",
                              "The same on every PC, or the same turn looks different.", {key: feel[field]}))
    return out


def differences(a: dict, b: dict) -> list[tuple[str, str, str]]:
    """[(setting, on a, on b)] where two PCs differ in something you can feel."""
    onoff = lambda v: "?" if v is None else "On" if v else "Off"
    num = lambda v, unit="": "?" if v is None else f"{v:g}{unit}"

    def facts(pc):
        s, cm = pc["siege"], cm_of(pc)
        return {"Mouse": ", ".join(m["name"] for m in pc.get("mice") or []) or "?",
                "Mouse DPI": num(pc.get("dpi")),
                "Sensitivity": f"{num(s.get('MouseYawSensitivity'))} / {num(s.get('MousePitchSensitivity'))}",
                "Mouse travel for a full turn": "needs DPI" if cm is None else f"{cm:.1f} cm",
                "Aim down sights": num(ads_value(s)),
                "Raw mouse input": onoff(s.get("RawInputMouseKeyboard")),
                "Windows mouse acceleration": onoff(pc.get("acceleration")),
                "Windows pointer speed": num(pc.get("pointer_speed")),
                "Siege refresh rate": num(s.get("RefreshRate"), " Hz"),
                "Monitor's highest": num((pc.get("display") or {}).get("max_hz"), " Hz"),
                "Field of view": num(s.get("DefaultFOV")),
                "Resolution": f"{num(s.get('ResolutionWidth'))} x {num(s.get('ResolutionHeight'))}",
                "Aspect ratio setting": num(s.get("AspectRatio"))}

    fa, fb = facts(a), facts(b)
    return [(k, fa[k], fb[k]) for k in fa if fa[k] != fb[k] or fa[k] == "needs DPI"]
