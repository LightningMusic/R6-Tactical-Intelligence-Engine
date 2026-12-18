"""
Every match's comms for the client app's Stats tab (GET /api/v1/comms/export).

The comms are built here, on the server (analysis/comms_timeline.py, analysis/callout_coverage.py), from the audio the
host's app uploads; the host's own database never gets them. This hands them back, one entry per match, with what the
app needs to find its own copy of the match: when it was played, who played in it and how many rounds it had
(analysis/match_identity.py). Only the speech is sent, not the kill feed the app already has, and not the talk-over
flags, which are most of the flags and say little on their own.
"""
from __future__ import annotations

import json
from typing import Any

from server.match_db import get_match_repo

VERSION = 1
FLAGS = {"callout_then_death", "no_death_callout", "quiet_fight"}
LINE_KEYS = ("t", "end", "speaker", "text", "alert")


def _metric(conn, name: str) -> dict[int, Any]:
    out: dict[int, Any] = {}
    for mid, text in conn.execute("SELECT match_id, metric_text FROM derived_metrics WHERE metric_name = ? "
                                  "AND metric_text IS NOT NULL ORDER BY metric_id", (name,)):
        try:
            out[mid] = json.loads(text)
        except (TypeError, ValueError):
            continue
    return out


def export(repo=None) -> dict:
    repo = repo or get_match_repo()
    with repo.db.get_connection() as conn:
        timelines = _metric(conn, "comms_timeline")
        coverage = _metric(conn, "callout_coverage")
        names: dict[int, set[str]] = {}
        for pid, n in conn.execute("SELECT player_id, name FROM players"):
            names.setdefault(pid, set()).add(str(n))
        for pid, a in conn.execute("SELECT player_id, alias FROM player_aliases"):
            if a:
                names.setdefault(pid, set()).add(str(a))
        users: dict[int, set[str]] = {}
        for mid, pid in conn.execute("SELECT r.match_id, s.player_id FROM rounds r "
                                     "JOIN player_round_stats s ON s.round_id = r.round_id"):
            users.setdefault(mid, set()).update(names.get(pid, ()))
        rounds = dict(conn.execute("SELECT match_id, COUNT(*) FROM rounds GROUP BY match_id"))
        played = dict(conn.execute("SELECT match_id, datetime FROM matches"))
    matches = []
    for mid, tl in sorted(timelines.items()):
        if mid not in played:
            continue
        cov = coverage.get(mid) or {}
        matches.append({
            "match_id": mid,
            "played_at": played[mid],
            "users": sorted(users.get(mid, ())),
            "n_rounds": rounds.get(mid, 0),
            "rounds": [{"round_number": r.get("round_number"), "ours": r.get("ours") or [],
                        "lines": [{k: it.get(k) for k in LINE_KEYS} for it in r.get("items") or []
                                  if it.get("kind") == "speech" and (it.get("text") or "").strip()]}
                       for r in tl.get("rounds") or [] if r.get("round_number") is not None],
            "flags": [{k: f.get(k) for k in ("kind", "round", "t", "players", "text")}
                      for f in tl.get("flags") or [] if f.get("kind") in FLAGS],
            "openings": [{k: f.get(k) for k in ("round", "operator", "victim", "called", "caller", "secs_before")}
                         for f in cov.get("findings") or []],
            "sources": tl.get("sources") or [],
        })
    return {"version": VERSION, "matches": matches}
