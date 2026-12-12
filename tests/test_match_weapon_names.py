"""Tests for scripts/match_weapon_names.py -- naming guns by joining loadouts to fingerprints.

Each test pins a bug that actually happened on 2026-12-11:
  * the SMG-12's two season fingerprints were split, and the stray one was stolen by another gun;
  * one collision on one operator blocked a gun on EVERY operator;
  * widening a whole weapon class let a 64-round SMG claim a pistol's 16/90;
  * a too-loose marksman range let the SR-25 steal an assault rifle's 26/150.
"""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "match_weapon_names.py"


def _load():
    spec = importlib.util.spec_from_file_location("match_weapon_names", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(tmp_path, monkeypatch, loadouts, fingerprints):
    """fingerprints: [(operator, loaded, reserve, carriers)]. Returns {(op, loaded, res): name}."""
    mod = _load()
    (tmp_path / "integration").mkdir()
    (tmp_path / "integration" / "operator_loadouts.json").write_text(
        json.dumps({"_source": "test", **loadouts}), encoding="utf-8")
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps([
        {"operator": op, "loaded": l, "reserve": r, "magazine": l - 1,
         "distinct_players": c, "shots": c * 10, "rounds": c}
        for op, l, r, c in fingerprints]), encoding="utf-8")
    monkeypatch.setattr(mod, "REPO", tmp_path)
    monkeypatch.setattr("sys.argv", ["x", str(raw)])
    mod.main()
    out = json.loads((tmp_path / "weapon_name_matches.json").read_text(encoding="utf-8"))
    return {tuple(int(x) if x.isdigit() else x for x in k.split("|")): v[0] for k, v in out.items()}


def test_a_shared_gun_is_pinned_by_the_fingerprint_its_operators_share(tmp_path, monkeypatch):
    lo = {"A": {"primary": [["Rifle", "assault rifle"]], "secondary": [["P9", "handgun"]]},
          "B": {"primary": [["Smg", "submachine gun"]], "secondary": [["P9", "handgun"]]}}
    got = _run(tmp_path, monkeypatch, lo, [("A", 31, 150, 9), ("A", 17, 96, 9),
                                           ("B", 26, 150, 9), ("B", 17, 96, 9)])
    assert got[("A", 17, 96)] == "P9" and got[("B", 17, 96)] == "P9"
    assert got[("A", 31, 150)] == "Rifle", "the last gun takes the last fingerprint"
    assert got[("B", 26, 150)] == "Smg"


def test_a_season_change_gives_one_gun_two_fingerprints(tmp_path, monkeypatch):
    """The SMG-12 went from 32 rounds to 22 in Split Fire: 33/96 in older replays, 23/88 in newer.
    Both are the SMG-12, on exactly its three operators. One-fingerprint-per-gun left 33/96 loose
    and the brand-new MBZ-19 grabbed it."""
    smg12 = ["SMG-12", "machine pistol"]
    lo = {"Dokkaebi": {"primary": [], "secondary": [smg12]},
          "Vigil": {"primary": [], "secondary": [smg12]},
          "Warden": {"primary": [["MBZ-19", "submachine gun"]], "secondary": [smg12]}}
    fps = [(op, 23, 88, 9) for op in lo] + [(op, 33, 96, 9) for op in lo] + [("Warden", 65, 127, 4)]
    got = _run(tmp_path, monkeypatch, lo, fps)
    for op in lo:
        assert got[(op, 23, 88)] == "SMG-12"
        assert got[(op, 33, 96)] == "SMG-12", "the older SMG-12 must not become another gun"
    assert got[("Warden", 65, 127)] == "MBZ-19", "the 64-round gun gets its own fingerprint"


def test_a_collision_on_one_operator_does_not_block_the_gun_elsewhere(tmp_path, monkeypatch):
    """On Jager the P12 and P-10C both read 16/90, and the P12 claimed it first. That used to fail
    the P-10C on EVERY operator -- including Warden, where 16/90 can only be the P-10C."""
    lo = {"Jager": {"primary": [], "secondary": [["P-10C", "handgun"], ["P12", "handgun"]]},
          "Iq": {"primary": [], "secondary": [["P12", "handgun"]]},
          "Warden": {"primary": [], "secondary": [["P-10C", "handgun"]]}}
    got = _run(tmp_path, monkeypatch, lo, [("Jager", 16, 90, 9), ("Iq", 16, 90, 9),
                                           ("Warden", 16, 90, 9)])
    assert got[("Warden", 16, 90)] == "P-10C"
    assert got[("Iq", 16, 90)] == "P12"
    assert got[("Jager", 16, 90)] == "P-10C or P12", "a true collision keeps both names"


def test_widening_one_gun_does_not_widen_its_class(tmp_path, monkeypatch):
    """Lowering the whole SMG floor for the 15-round P10 RONI let the 64-round MBZ-19 claim a
    pistol's 16/90. The RONI gets its own range; the class stays tight."""
    lo = {"Mozzie": {"primary": [["P10 RONI", "submachine gun"]], "secondary": []},
          "Aruni": {"primary": [["P10 RONI", "submachine gun"]], "secondary": [["PRB92", "handgun"]]},
          "Jager": {"primary": [["MBZ-19", "submachine gun"]], "secondary": [["P12", "handgun"]]}}
    got = _run(tmp_path, monkeypatch, lo, [("Mozzie", 16, 165, 9), ("Aruni", 16, 165, 9),
                                           ("Aruni", 16, 90, 9), ("Jager", 16, 90, 9)])
    assert got[("Mozzie", 16, 165)] == "P10 RONI"
    assert got.get(("Jager", 16, 90)) != "MBZ-19", "a 64-round SMG can never be 16/90"


def test_a_marksman_rifle_cannot_take_an_assault_rifle_magazine(tmp_path, monkeypatch):
    """Allowing marksman rifles up to loaded 27 let the SR-25 steal the AR33's 26/150 on Flores."""
    lo = {"Flores": {"primary": [["AR33", "assault rifle"], ["SR-25", "marksman rifle"]],
                     "secondary": []}}
    got = _run(tmp_path, monkeypatch, lo, [("Flores", 26, 150, 9), ("Flores", 21, 120, 9)])
    assert got[("Flores", 26, 150)] == "AR33"
    assert got[("Flores", 21, 120)] == "SR-25"


def test_an_unobserved_gun_is_reported_not_forced(tmp_path, monkeypatch, capsys):
    """Kali's CSRX 300 is never fired by enough players to count. It must stay unmatched rather
    than be pinned to whatever fingerprint is left."""
    lo = {"Kali": {"primary": [["CSRX 300", "sniper rifle"]],
                   "secondary": [["SPSMG9", "machine pistol"]]},
          "Clash": {"primary": [], "secondary": [["SPSMG9", "machine pistol"]]}}
    got = _run(tmp_path, monkeypatch, lo, [("Kali", 21, 100, 9), ("Clash", 21, 100, 9)])
    assert got[("Kali", 21, 100)] == "SPSMG9"
    assert "CSRX 300" not in got.values()
    assert "CSRX 300" in capsys.readouterr().out, "reported as unmatched"
