"""
analysis/coaching.py

Coaching-lift tracking — R6 Insights' best idea, adapted: write down a coaching focus for a player on a date
("Elijah: get into site faster"), then measure whether the number it targets actually moved afterwards. Each
cue names a player, a metric, and the date it was given; the lift is that player's average of the metric over
the matches AFTER the cue minus the matches BEFORE, with the sample sizes so a thin before/after is obvious.

Cues live in data/coaching_cues.json (gitignored user data, like settings). The metrics are the ones already
on each match in the dashboard's per-player series: kd, survival, kost, rating. Pure + file-backed; no DB.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

METRICS = ("kd", "survival", "kost", "rating")          # what a new note can target
# "tps" is the formula the rating replaced: notes already written against it still measure, and say so.
METRIC_LABEL = {"kd": "K/D", "survival": "Survival", "kost": "KOST", "rating": "Rating", "tps": "TPS (old formula)"}


def _cues_path() -> Path:
    from app.config import DATA_DIR
    return DATA_DIR / "coaching_cues.json"


def load_cues(path: Optional[Path] = None) -> list[dict]:
    path = path or _cues_path()
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_cues(cues: list[dict], path: Optional[Path] = None) -> None:
    path = path or _cues_path()
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(cues, indent=2), encoding="utf-8")
    except Exception as e:
        print(f"[Coaching] could not save cues: {e}")


def add_cue(player: str, metric: str, note: str, when: Optional[str] = None,
            path: Optional[Path] = None) -> dict:
    cue = {"id": uuid.uuid4().hex[:8], "player": player, "metric": metric,
           "note": note, "date": when or date.today().isoformat()}
    cues = load_cues(path)
    cues.append(cue)
    save_cues(cues, path)
    return cue


def remove_cue(cue_id: str, path: Optional[Path] = None) -> None:
    save_cues([c for c in load_cues(path) if c.get("id") != cue_id], path)


def _as_date(s: Any) -> Optional[date]:
    try:
        return datetime.fromisoformat(str(s).rstrip("Z")).date()
    except Exception:
        try:
            return date.fromisoformat(str(s)[:10])
        except Exception:
            return None


def lift(series: list[dict], metric: str, cue_date: str) -> dict:
    """Split one player's match series (each row has `date` + the metric) at `cue_date`, and compare the
    metric's mean before vs after. Returns {before, after, delta, n_before, n_after, meaningful}."""
    cd = _as_date(cue_date)
    before: list[float] = []
    after: list[float] = []
    for row in series or []:
        v = row.get(metric)
        d = _as_date(row.get("date"))
        if v is None or d is None or cd is None:
            continue
        (after if d >= cd else before).append(float(v))

    def mean(xs):
        return sum(xs) / len(xs) if xs else None

    b, a = mean(before), mean(after)
    delta = (a - b) if (a is not None and b is not None) else None
    # "meaningful" is a conservative gate for the UI: a real before/after and a non-trivial move.
    least = 0.10 if metric == "rating" else 0.03         # one match's rating is about 0.30 either way
    meaningful = bool(delta is not None and len(before) >= 3 and len(after) >= 3 and abs(delta) >= least)
    return {"before": b, "after": a, "delta": delta,
            "n_before": len(before), "n_after": len(after), "meaningful": meaningful}


def coaching_report(player_series: dict, cues: list[dict], name_to_pid: dict) -> list[dict]:
    """For each cue, the lift of its metric for its player. `player_series` is {pid: [rows]} (dashboard
    player_detail series); `name_to_pid` maps a cue's player name (lower) to a player id."""
    out = []
    for c in cues or []:
        pid = name_to_pid.get(str(c.get("player", "")).strip().lower())
        series = player_series.get(pid, []) if pid is not None else []
        res = lift(series, c.get("metric", "tps"), c.get("date", "")) if series else {
            "before": None, "after": None, "delta": None, "n_before": 0, "n_after": 0, "meaningful": False}
        out.append({**c, "lift": res, "metric_label": METRIC_LABEL.get(c.get("metric", ""), c.get("metric", ""))})
    out.sort(key=lambda x: x.get("date", ""), reverse=True)
    return out
