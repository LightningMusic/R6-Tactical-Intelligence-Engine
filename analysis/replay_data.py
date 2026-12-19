"""
analysis/replay_data.py

What the round replay page draws, built from a stored match: every player's (time, x, y, z, facing) trace, the
deaths, drones and placed gadgets, and the map's floors. The server's /replay page and the app's own copy of it
(gui/replay_launch.py) both use this, so a round looks the same in either.

Naming rule: our side carries names, the enemy side is blank and shown by operator, and drone and gadget owners
are dropped, so enemy handles never leave the database.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional


def _norm(s: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def round_data(match: Any, rn: int, pos_round: dict, ours: set, ev: dict) -> dict:
    """One round for the page. `ours` holds our players' usernames (any spelling; compared without case or symbols)."""
    ours = {_norm(n) for n in ours or ()}
    players = pos_round.get("players") or {}
    died = {_norm(k): v for k, v in (pos_round.get("died") or {}).items()}
    op_by = {_norm(s.player.name): (getattr(getattr(s, "operator", None), "name", "") or "")
             for r in match.rounds if int(r.round_number) == rn for s in r.player_stats}

    tally: dict = {}
    for name, v in players.items():
        if _norm(name) in ours:
            tally[v.get("team")] = tally.get(v.get("team"), 0) + 1
    our_team = max(tally, key=tally.get) if tally else pos_round.get("def_team")

    out_players = []
    for name, v in players.items():
        team = v.get("team")
        enemy = team != our_team
        pts = [[round(t, 1), round(x, 1), round(y, 1), round(z, 1), (round(yaw) if yaw is not None else None)]
               for (t, x, y, z, yaw) in (v.get("pts") or [])]
        out_players.append({
            "name": "" if enemy else name,                 # enemies are shown by operator only
            "team": team, "ours": _norm(name) in ours,
            "op": op_by.get(_norm(name), ""),
            "died": died.get(_norm(name)), "pts": pts,
        })
    drones = [{"t": round(d["t"], 1), "prep": bool(d.get("prep"))} for d in (pos_round.get("drones") or [])]
    linked = sum(1 for d in (pos_round.get("drones") or []) if d.get("who"))
    gadgets = [{"t": g.get("t"), "x": g.get("x"), "y": g.get("y"), "z": g.get("z"),
                "type": g.get("type") or "gadget", "ours": _norm(g.get("who")) in ours}
               for g in (pos_round.get("gadgets") or [])]          # owner handle dropped; type is the object's own (integration/gadget_types.py)
    rnd = next((r for r in match.rounds if int(r.round_number) == rn), None)
    return {"map": match.map, "round": rn, "site": getattr(rnd, "site", "") or "",
            "outcome": getattr(rnd, "outcome", None), "def_team": pos_round.get("def_team"),
            "our_team": our_team, "players": out_players, "drones": drones, "drones_linked": linked,
            "gadgets": gadgets,
            "plant_clock": ev.get("plant_clock"), "planted_by_us": ev.get("planted_by_us")}


def match_header(match: Any) -> dict:
    return {"match_id": match.match_id, "map": match.map, "opponent": match.opponent_name,
            "result": match.result, "score": match.match_score(),
            "date": str(getattr(match, "datetime_played", "") or "")[:10]}


def events_of(repo, match_id: int) -> dict[int, dict]:
    """{round number: stored kill feed and round facts}."""
    out: dict[int, dict] = {}
    with repo.db.get_connection() as conn:
        rows = conn.execute("SELECT metric_name, metric_text FROM derived_metrics WHERE match_id = ? "
                            "AND metric_name LIKE 'round_%_events' AND metric_text IS NOT NULL", (match_id,)).fetchall()
    for name, text in rows:
        m = re.match(r"round_(\d+)_events", name)
        if m:
            try:
                out[int(m.group(1))] = json.loads(text)
            except ValueError:
                pass
    return out


def our_usernames(repo, match_id: int, events: dict) -> tuple[set[str], dict[str, str]]:
    """(our usernames, lower-cased; username -> roster name) for one match: the stored our_players list where there
    is one, then every name in the kill feed that resolves to a roster player, so a match that never had a debrief
    still knows who we were."""
    ours: set[str] = set()
    shown: dict[str, str] = {}
    try:
        with repo.db.get_connection() as conn:
            row = conn.execute("SELECT metric_text FROM derived_metrics WHERE match_id = ? "
                               "AND metric_name = 'our_players'", (match_id,)).fetchone()
        if row and row[0]:
            ours |= {str(u).strip().lower() for u in json.loads(row[0])}
    except Exception:
        pass
    names: set[str] = set()
    for ev in events.values():
        for k in (ev or {}).get("kills") or []:
            names |= {str(w) for w in (k.get("killer"), k.get("victim")) if w}
        names |= {str(w) for w in ((ev or {}).get("player_derived") or {})}
    for u in names:
        try:
            p = repo.resolve_player_by_username(u)
        except Exception:
            p = None
        if p is not None and getattr(p, "is_team_member", False):
            ours.add(u.strip().lower())
            shown[u.strip().lower()] = p.name
    return ours, shown


def map_floors(repo, map_name: str) -> list[tuple[float, str]]:
    """The map's floors as analysis.places names them, learned from every stored round on it; [] when too few."""
    from analysis import places
    from analysis.match_builder import load_round_positions
    with repo.db.get_connection() as conn:
        ids = [r[0] for r in conn.execute("SELECT match_id FROM matches WHERE map = ?", (map_name,))]
        sites = {(r[0], int(r[1])): r[2] for r in conn.execute(
            f"SELECT match_id, round_number, site FROM rounds WHERE match_id IN ({','.join('?' * len(ids))})", ids)} \
            if ids else {}
    rounds = [{"site": sites.get((mid, rn)) or "", "positions": pos}
              for mid in ids for rn, pos in load_round_positions(repo.db, mid).items()]
    if sum(1 for r in rounds if r["site"]) < 3:
        return []
    return [(float(z), str(n)) for z, n in places.floors(rounds)]
