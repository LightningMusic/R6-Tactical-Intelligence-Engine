"""
Everything the dashboard shows, computed from full Match objects with no Qt
involved, so it can run on a worker thread and be tested directly.
"""
from __future__ import annotations

import statistics
from typing import Optional

from analysis.metrics_engine import MetricsEngine

# Shots-per-kill off one or two kills is a meaningless ratio, not a stat. Same threshold the
# debrief uses (analysis/team_facts.FIRE_MIN_KILLS), kept here so the dashboard doesn't import
# the debrief module just for a number.
FIRE_MIN_SPK_KILLS = 3


def effective_result(match) -> tuple[Optional[str], bool]:
    """(result, derived). Older imports never stored a win/loss; for those
    the result is taken from the round tally, and flagged as derived."""
    if match.result in ("win", "loss"):
        return match.result, False
    wins = sum(1 for r in match.rounds if r.outcome == "win")
    losses = sum(1 for r in match.rounds if r.outcome == "loss")
    if wins == losses:
        return None, False
    return ("win" if wins > losses else "loss"), True


def _rate(won: int, total: int) -> Optional[float]:
    return won / total if total else None


def load_events_by_match(repo, match_ids: list) -> dict:
    """{match_id: {round_number: events}} for all matches in one query — feeds the KOST Trade component."""
    import json
    out: dict = {}
    if not match_ids:
        return out
    try:
        marks = ",".join("?" * len(match_ids))
        with repo.db.get_connection() as conn:
            rows = conn.execute(
                f"SELECT match_id, metric_name, metric_text FROM derived_metrics "
                f"WHERE match_id IN ({marks}) AND metric_name LIKE 'round_%_events' "
                f"AND metric_text IS NOT NULL", list(match_ids)).fetchall()
        for r in rows:
            try:
                rn = int(str(r["metric_name"]).split("_")[1])
                out.setdefault(r["match_id"], {})[rn] = json.loads(r["metric_text"])
            except (ValueError, IndexError, TypeError):
                continue
    except Exception:
        pass
    return out


def load_shots_by_match(repo, match_ids: list) -> dict:
    """{match_id: {round_number: shot payload}} for the Shots/Kill and Dmg/Shot columns.

    Reads the round_<n>_shots metrics -- one small blob a round, decoded in one query for every
    match on the board. Rounds that were never decoded are simply absent, which the columns render
    as "not measured" rather than zero.
    """
    out: dict = {}
    if not match_ids:
        return out
    try:
        from integration.positions import decode_blob
        marks = ",".join("?" * len(match_ids))
        with repo.db.get_connection() as conn:
            rows = conn.execute(
                f"SELECT match_id, metric_name, metric_text FROM derived_metrics "
                f"WHERE match_id IN ({marks}) AND metric_name LIKE 'round_%_shots' "
                f"AND metric_text IS NOT NULL", list(match_ids)).fetchall()
        for r in rows:
            try:
                shots = decode_blob(r["metric_text"]) or {}
                if not shots:
                    continue
                rn = int(str(r["metric_name"]).split("_")[1])
                out.setdefault(r["match_id"], {})[rn] = shots
            except (ValueError, IndexError, TypeError):
                continue
    except Exception:
        pass
    return out


def load_sides_by_match(repo, match_ids: list) -> dict:
    """{match_id: {round_number: {"def_team", "players": {name: {"team"}}}}}: the part of the position records
    that says who was on which team, which is what the rating needs. The movement itself is dropped."""
    from analysis.match_builder import load_round_positions
    out: dict = {}
    for mid in match_ids:
        try:
            rounds = load_round_positions(repo.db, mid)
        except Exception:
            continue
        out[mid] = {rn: {"def_team": p.get("def_team"),
                         "players": {n: {"team": v.get("team")} for n, v in (p.get("players") or {}).items()}}
                    for rn, p in rounds.items()}
    return out


def team_name_aliases(repo) -> dict:
    """{canonical-name-lower: {raw-username-lower}} so KOST's trade component can match the kill feed's
    usernames to a linked player's display name."""
    out: dict = {}
    try:
        for p in repo.get_team_players_with_aliases():
            out[str(p["name"]).strip().lower()] = {str(a).strip().lower() for a in (p.get("aliases") or [])}
    except Exception:
        pass
    return out


def shots_per_kill(shots: Optional[int], kills: Optional[int]) -> Optional[float]:
    """Shots per kill, or None when there is no sample to divide by.

    Withheld below FIRE_MIN_SPK_KILLS for the same reason the debrief withholds it: measured data
    put "136.0 shots per kill" on the board off a SINGLE kill, which a reader takes as a damning
    stat rather than as no sample.
    """
    if shots is None or (kills or 0) < FIRE_MIN_SPK_KILLS:
        return None
    return shots / kills


MIN_ROSTER_FOR_TEAM = 3      # fewer linked roster players than this is a pug, not one of our games


def roster_players(match, team_ids: set) -> int:
    """How many of our linked roster played in this match."""
    seen = set()
    for r in (getattr(match, "rounds", None) or ()):
        for s in (getattr(r, "player_stats", None) or ()):
            pid = getattr(getattr(s, "player", None), "player_id", None)
            if pid in team_ids:
                seen.add(pid)
    return len(seen)


def competition_matches(matches: list, team_ids: Optional[set] = None) -> list:
    """The matches that count as the team's own games.

    The project's whole replay history belongs in one database, which means the database also holds
    pug and ranked games. Counting those towards team win-rate, KOST or the leaderboard would be
    nonsense, so everything team-level filters here first while the rows stay available for
    per-player work.

    Two signals, because neither is sufficient on its own:

    * **The game's own matchType** (analysis/match_type.py, shared with the server's gate) rules
      out anything explicitly Ranked or QuickMatch.
    * **Roster participation**, for matches whose type is UNKNOWN. Unknown has to be kept by
      default -- every match stored before schema v6 has no type, and dropping those would empty
      the dashboard -- but measured on the real database that default was wrong for a lot of rows:
      `MatchType(7)` covers 30 matches of which 22 have a single roster player, and even the
      pre-v6 rows include 9 matches with NOBODY from the roster in them. A match with fewer than
      MIN_ROSTER_FOR_TEAM of our players cannot say anything about the team, whatever its label.

    An explicit custom lobby is kept, since that is the game telling us directly; real
    customs sometimes show only 2 linked roster players when the others were never linked.
    The one exception is a custom game with a single player in it (match_type.is_solo_custom).
    """
    from analysis.match_type import is_custom, is_solo_custom, players_in

    out = []
    for m in matches:
        kind = getattr(m, "match_type", None)
        known = is_custom(kind)
        if known is True:
            if not is_solo_custom(kind, players_in(m)):   # a custom game alone (a map walk) is no competition
                out.append(m)
        elif known is False:
            continue                                  # Ranked / QuickMatch: never one of ours
        elif team_ids is None or roster_players(m, team_ids) >= MIN_ROSTER_FOR_TEAM:
            out.append(m)                             # unknown type, but enough of our players
    return out


def build_dashboard(matches: list, team_ids: set[int], roster: list[tuple[int, str]],
                    events_by_match: Optional[dict] = None, name_aliases: Optional[dict] = None,
                    shots_by_match: Optional[dict] = None,
                    competitions_only: bool = True,
                    positions_by_match: Optional[dict] = None, bans_by_match: Optional[dict] = None) -> dict:
    if competitions_only:
        matches = competition_matches(matches, team_ids)
    decided = []
    for m in matches:
        res, derived = effective_result(m)
        if res:
            decided.append((m, res, derived))

    wins = sum(1 for _, r, _ in decided if r == "win")
    losses = len(decided) - wins

    side = {"attack": [0, 0], "defense": [0, 0]}
    for m, _, _ in decided:
        for r in m.rounds:
            if r.side in side and r.outcome in ("win", "loss"):
                side[r.side][0] += r.outcome == "win"
                side[r.side][1] += 1

    streak_kind, streak = None, 0
    for _, res, _ in reversed(decided):
        if streak_kind is None:
            streak_kind, streak = res, 1
        elif res == streak_kind:
            streak += 1
        else:
            break

    players_data = _players(decided, team_ids, roster, events_by_match, name_aliases, shots_by_match,
                            positions_by_match)
    result = {
        "matches": len(matches),
        "decided": len(decided),
        "wins": wins,
        "losses": losses,
        "win_rate": _rate(wins, len(decided)),
        "atk": (side["attack"][0], side["attack"][1]),
        "def": (side["defense"][0], side["defense"][1]),
        "rounds_won": side["attack"][0] + side["defense"][0],
        "rounds_total": side["attack"][1] + side["defense"][1],
        "streak": (streak_kind, streak),
        "form": [res for _, res, _ in decided[-10:]],
        "last_played": matches[-1].datetime_played if matches else None,
        "recent": _recent(matches[-12:][::-1]),
        "maps": _maps(decided),
        "operators": _operators(decided),
        "trends": _trends(decided),
        "opponents": _opponents(decided),
        "opponent_scout": _opponent_scouts(matches, bans_by_match),
        **players_data,
    }
    result["coaching"] = _coaching(players_data.get("player_detail", {}), roster)
    return result


def _coaching(player_detail: dict, roster: list[tuple[int, str]]) -> list[dict]:
    """Coaching cues and whether the number each targeted has moved (analysis.coaching)."""
    try:
        from analysis.coaching import load_cues, coaching_report
        series = {pid: (d.get("rows") or []) for pid, d in (player_detail or {}).items()}
        name_to_pid = {str(name).strip().lower(): pid for pid, name in roster}
        return coaching_report(series, load_cues(), name_to_pid)
    except Exception:
        return []


def _recent(matches: list) -> list[dict]:
    out = []
    for m in matches:
        res, derived = effective_result(m)
        atk = [r for r in m.rounds if r.side == "attack"]
        dfn = [r for r in m.rounds if r.side == "defense"]
        out.append({
            "id": m.match_id,
            "date": m.datetime_played,
            "map": m.map or "Unknown",
            "opponent": m.opponent_name or "—",
            "rounds_won": sum(1 for r in m.rounds if r.outcome == "win"),
            "rounds_lost": sum(1 for r in m.rounds if r.outcome == "loss"),
            "atk": (sum(1 for r in atk if r.outcome == "win"), len(atk)),
            "def": (sum(1 for r in dfn if r.outcome == "win"), len(dfn)),
            "result": res,
            "derived": derived,
        })
    return out


def _maps(decided: list) -> list[dict]:
    data: dict[str, dict] = {}
    for m, res, _ in decided:
        d = data.setdefault(m.map or "Unknown", {"played": 0, "wins": 0, "atk": [0, 0], "def": [0, 0]})
        d["played"] += 1
        d["wins"] += res == "win"
        for r in m.rounds:
            key = "atk" if r.side == "attack" else "def"
            if r.outcome in ("win", "loss"):
                d[key][0] += r.outcome == "win"
                d[key][1] += 1
    return sorted(
        ({
            "map": name, "played": d["played"], "wins": d["wins"], "losses": d["played"] - d["wins"],
            "win_rate": _rate(d["wins"], d["played"]),
            "atk_rate": _rate(*d["atk"]), "def_rate": _rate(*d["def"]),
        } for name, d in data.items()),
        key=lambda x: (-x["played"], x["map"]),
    )


def _side_breakdown(group: list) -> dict:
    """Win rate overall / per round / per side for a group of (match, result, derived)."""
    w = sum(1 for _, r, _ in group if r == "win")
    rw = rt = aw = at_ = dw = dt = 0
    for m, _, _ in group:
        for r in m.rounds:
            if r.outcome not in ("win", "loss"):
                continue
            rt += 1; rw += r.outcome == "win"
            if r.side == "attack":
                at_ += 1; aw += r.outcome == "win"
            elif r.side == "defense":
                dt += 1; dw += r.outcome == "win"
    return {"matches": len(group), "win_rate": _rate(w, len(group)), "round_rate": _rate(rw, rt),
            "atk_rate": _rate(aw, at_), "def_rate": _rate(dw, dt)}


def _trends(decided: list) -> Optional[dict]:
    """How the team is trending: the most recent third of decided matches vs everything before it, on win
    rate, round win rate, and each side. None until there are enough matches to split meaningfully, so a
    thin history doesn't read as a 'trend'. The caller shows the deltas ('attack win rate is sliding')."""
    if len(decided) < 6:
        return None
    ordered = sorted(decided, key=lambda t: (t[0].datetime_played or "", t[0].match_id or 0))
    split = max(2, len(ordered) // 3)
    earlier, recent = ordered[:-split], ordered[-split:]
    e, r = _side_breakdown(earlier), _side_breakdown(recent)

    def delta(a: Optional[float], b: Optional[float]) -> Optional[float]:
        return (b - a) if (a is not None and b is not None) else None

    return {
        "earlier": e, "recent": r,
        "delta_win": delta(e["win_rate"], r["win_rate"]),
        "delta_round": delta(e["round_rate"], r["round_rate"]),
        "delta_atk": delta(e["atk_rate"], r["atk_rate"]),
        "delta_def": delta(e["def_rate"], r["def_rate"]),
    }


def _opponents(decided: list) -> list[dict]:
    """Our record against each opponent (by the name stored on the match). Recurring opponents (played 2+)
    are the real scrim teams; 'Imported'/'—' is the pub/unknown bucket. Sorted by games played."""
    data: dict[str, dict] = {}
    for m, res, _ in decided:
        name = (getattr(m, "opponent_name", None) or "—").strip() or "—"
        d = data.setdefault(name, {"played": 0, "wins": 0, "rw": 0, "rl": 0})
        d["played"] += 1
        d["wins"] += res == "win"
        for r in m.rounds:
            if r.outcome == "win":
                d["rw"] += 1
            elif r.outcome == "loss":
                d["rl"] += 1
    out = [{"opponent": name, "played": d["played"], "wins": d["wins"], "losses": d["played"] - d["wins"],
            "win_rate": _rate(d["wins"], d["played"]), "rounds_won": d["rw"], "rounds_lost": d["rl"]}
           for name, d in data.items()]
    out.sort(key=lambda x: (-x["played"], x["opponent"]))
    return out


def _opponent_scouts(matches: list, bans_by_match: Optional[dict] = None) -> dict:
    """A scouting prep-sheet per RECURRING opponent (played 2+ times — a one-off isn't worth scouting).
    Keyed by opponent name. Pure; see analysis.opponent_scout."""
    from analysis.opponent_scout import scout_opponent
    # "Imported" is match_builder's default name for an un-renamed import, so it's the pub/unknown
    # bucket (many unrelated games), not one team — scouting it is meaningless. Skip it and "—".
    junk = {"", "—", "imported", "unknown"}
    groups: dict[str, list] = {}
    for m in matches:
        name = (getattr(m, "opponent_name", None) or "").strip()
        if name.lower() not in junk:
            groups.setdefault(name, []).append(m)
    return {name: scout_opponent(ms, bans=bans_by_match) for name, ms in groups.items() if len(ms) >= 2}


def _operators(decided: list) -> dict[str, list[dict]]:
    """Your team's picks only. Operators are locked to one side, so a pick
    whose side matches the side you played that round is yours; the other
    team's picks would otherwise be credited with your round results."""
    data: dict[tuple[str, str], list[int]] = {}
    for m, _, _ in decided:
        for r in m.rounds:
            if r.outcome not in ("win", "loss"):
                continue
            for ps in r.player_stats:
                if ps.operator.side != r.side:
                    continue
                d = data.setdefault((ps.operator.name, r.side), [0, 0])
                d[0] += r.outcome == "win"
                d[1] += 1
    out: dict[str, list[dict]] = {"attack": [], "defense": []}
    for (name, sd), (w, n) in data.items():
        out[sd].append({"operator": name, "rounds": n, "wins": w, "win_rate": _rate(w, n)})
    for sd in out:
        out[sd].sort(key=lambda x: (-x["rounds"], x["operator"]))
    return out


def _round_kills(match, alias: dict) -> dict[int, dict[str, int]]:
    """{round number: {canonical name: kills}} from the STORED STAT ROWS.

    Not from the kill feed. r6-dissect's matchFeedback is incomplete and incomplete by DIFFERENT
    amounts per player -- measured over the 22 backfilled matches (117 rounds) on 2026-12-11 the
    feed had 22 kills for Elijah against 67 in player_round_stats, 18 against 24 for Hector and 14
    against 31 for Zander. Dividing shots by the feed therefore inflated shots-per-kill about
    threefold for one player and by a third for another, which is worse than inflating it evenly:
    it reorders the column. The authoritative kills are the replay's top-level `stats` array, which
    is what save_raw_player_stats persists.
    """
    out: dict[int, dict[str, int]] = {}
    for r in (getattr(match, "rounds", None) or ()):
        # Read defensively: a round that carries no stat rows contributes no entry at all, which is
        # what makes _fire_totals fall back to the feed rather than read 0 kills as the truth.
        stats = getattr(r, "player_stats", None)
        try:
            rnd = int(getattr(r, "round_number"))
        except (AttributeError, TypeError, ValueError):
            continue
        if not stats:
            continue
        per = out.setdefault(rnd, {})
        for s in stats:
            canon = alias.get(str(getattr(getattr(s, "player", None), "name", "")).strip().lower())
            if canon:
                per[canon] = per.get(canon, 0) + int(getattr(s, "kills", 0) or 0)
    return out


def _fire_totals(decided: list, shots_by_match: Optional[dict], events_by_match: Optional[dict],
                 name_aliases: Optional[dict]) -> dict:
    """{canonical-name-lower: {"shots", "kills", "rounds"}} for shots-per-kill.

    Only rounds that actually carry shot data count, and the KILLS come from those same rounds --
    otherwise rounds we never measured would divide the shots we did measure. Both teams resolve
    since the slot-item chain (2026-12-10), so this is no longer a defence-only figure. A player
    with no measured rounds is absent, never 0.

    `events_by_match` is only a fallback for a round with no stored stat rows -- see _round_kills
    for why the kill feed cannot be the primary source.
    """
    alias = {}
    for canon, raws in (name_aliases or {}).items():
        alias[canon] = canon
        for r in raws or ():
            alias[str(r).strip().lower()] = canon
    out: dict[str, dict] = {}
    for m, _res, _ in decided:
        rounds = (shots_by_match or {}).get(m.match_id) or {}
        if not rounds:
            continue
        events = (events_by_match or {}).get(m.match_id) or {}
        stat_kills = _round_kills(m, alias)
        for rnd, payload in rounds.items():
            named = ((payload or {}).get("players")) or {}
            if not named:
                continue
            kills = stat_kills.get(rnd)
            if kills is None:
                kills = {}
                for k in ((events.get(rnd) or {}).get("kills") or []):
                    who = alias.get(str(k.get("killer") or "").strip().lower())
                    if who:
                        kills[who] = kills.get(who, 0) + 1
            for raw, p in named.items():
                canon = alias.get(str(raw).strip().lower())
                if not canon:
                    continue                       # an opponent or an unlinked player: not ours
                acc = out.setdefault(canon, {"shots": 0, "kills": 0, "rounds": 0,
                                             "damage": 0, "damage_shots": 0})
                acc["shots"] += (p or {}).get("shots") or 0
                acc["rounds"] += 1
                acc["kills"] += kills.get(canon, 0)
                if (p or {}).get("damage_shots"):           # rounds stored before damage: skip
                    acc["damage"] += p.get("damage") or 0
                    acc["damage_shots"] += p["damage_shots"]
    return out


DMG_MIN_SHOTS = 50     # damage per shot below this many shots is one headshot's worth of noise


def damage_per_shot(damage: Optional[int], shots: Optional[int]) -> Optional[float]:
    """Damage dealt per shot fired, or None when there are too few attributed shots to mean it."""
    if not shots or shots < DMG_MIN_SHOTS:
        return None
    return (damage or 0) / shots


def _players(decided: list, team_ids: set[int], roster: list[tuple[int, str]],
             events_by_match: Optional[dict] = None, name_aliases: Optional[dict] = None,
             shots_by_match: Optional[dict] = None, positions_by_match: Optional[dict] = None) -> dict:
    from analysis.rating import MIN_ROUNDS, PARTS, SCALE, score
    totals: dict[int, dict] = {}
    series: dict[int, list[dict]] = {}
    for m, res, _ in decided:
        if not m.rounds:
            continue
        ev = (events_by_match or {}).get(m.match_id)
        engine = MetricsEngine(m, events=ev, positions=(positions_by_match or {}).get(m.match_id), aliases=name_aliases)
        summary = engine.player_summary(ev, name_aliases)
        ratings = engine.ratings()
        tps = engine.tactical_performance_score()         # old formula: only for coaching notes written on it
        for pid, d in summary.items():
            if pid not in team_ids:
                continue
            t = totals.setdefault(pid, {
                "name": d["player"].name, "matches": 0, "kills": 0, "deaths": 0, "assists": 0,
                "rounds": 0, "survived": 0, "kost_rounds": 0,
                "points": 0.0, "rated_rounds": 0, "parts": dict.fromkeys(PARTS, 0.0),
            })
            t["matches"] += 1
            t["kills"] += d["kills"]
            t["deaths"] += d["deaths"]
            t["assists"] += d["assists"]
            t["rounds"] += d["rounds_played"]
            t["survived"] += d["rounds_survived"]
            t["kost_rounds"] += d.get("kost_rounds", 0)
            got = ratings.get(pid)
            if got:
                t["points"] += got.points
                t["rated_rounds"] += got.rounds
                for k, v in got.parts.items():
                    t["parts"][k] += v
            series.setdefault(pid, []).append({
                "date": m.datetime_played, "map": m.map or "Unknown", "result": res,
                "k": d["kills"], "d": d["deaths"], "a": d["assists"],
                "kd": d["kd_ratio"], "survival": d["survival_rate"], "kost": d.get("kost"),
                "rating": score(got.points, got.rounds, MIN_ROUNDS) if got else None,
                "points": got.points if got else 0.0, "rated_rounds": got.rounds if got else 0,
                "tps": tps.get(pid, 0.0),
            })

    fire = _fire_totals(decided, shots_by_match, events_by_match, name_aliases)
    board = []
    for pid, t in totals.items():
        f = fire.get(str(t["name"]).strip().lower()) or {}
        board.append({
            "id": pid, "name": t["name"], "matches": t["matches"],
            "kills": t["kills"], "deaths": t["deaths"], "assists": t["assists"],
            "kd": t["kills"] / t["deaths"] if t["deaths"] else float(t["kills"]),
            "kost": _rate(t["kost_rounds"], t["rounds"]),
            "survival": _rate(t["survived"], t["rounds"]),
            # Every round counts the same, so a three-round match can't swing it like a nine-round one.
            "rating": score(t["points"], t["rated_rounds"]), "rated_rounds": t["rated_rounds"],
            "rating_parts": ({k: SCALE * v / t["rated_rounds"] for k, v in t["parts"].items()}
                             if t["rated_rounds"] else {}),
            # Both sides since the slot-item chain; None rather than 0 when it can't be
            # measured -- see _fire_totals and shots_per_kill.
            "shots": f.get("shots"),
            "spk": shots_per_kill(f.get("shots"), f.get("kills")),
            "dps": damage_per_shot(f.get("damage"), f.get("damage_shots")),
        })
    board.sort(key=lambda x: (x["rating"] is None, -(x["rating"] or 0.0), x["name"]))

    detail = {}
    for pid, _name in roster:
        rows = series.get(pid, [])
        rated = [r for r in rows if r["rating"] is not None]
        vals = [r["rating"] for r in rated]

        def pooled(some: list[dict]) -> Optional[float]:
            return score(sum(r["points"] for r in some), sum(r["rated_rounds"] for r in some))

        trend = None
        if len(rated) >= 4:
            split = max(1, len(rated) // 3)
            trend = pooled(rated[-split:]) - pooled(rated[:-split])
        detail[pid] = {
            "rows": rows,
            "rating": pooled(rows), "rated_matches": len(rated),
            "trend": trend,
            "consistency": statistics.stdev(vals) if len(vals) > 1 else None,
        }
    return {"leaderboard": board, "player_detail": detail}
