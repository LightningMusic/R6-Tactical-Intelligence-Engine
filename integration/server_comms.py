"""
The team's comms, copied from the server into this app's database for the Stats tab.

The server builds them (analysis/comms_timeline.py) from the audio this app uploads, so this database never had them.
fetch() asks the server for every match's comms (GET /api/v1/comms/export), finds this database's copy of each match
the same way every re-read does, by who played, when and how many rounds (analysis/match_identity.py), and saves them
as one derived metric per match, "server_comms". A match it can't place surely is left out: putting one game's comms
on another is worse than having none. Fetching again replaces what was saved, so a match the server rebuilt (a
teammate's voice recording arriving late) comes through.
"""
from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any, Optional

METRIC = "server_comms"


def save_comms(db, match_id: int, comms: dict) -> None:
    with db.get_connection() as conn:
        conn.execute("DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = ?", (match_id, METRIC))
        conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, metric_text) "
                     "VALUES (?, ?, 0, 0, ?)", (match_id, METRIC, json.dumps(comms, ensure_ascii=False)))
        conn.commit()


def load_comms(db) -> dict[int, dict]:
    """{match id: comms} for every match that has them."""
    out: dict[int, dict] = {}
    with db.get_connection() as conn:
        rows = conn.execute("SELECT match_id, metric_text FROM derived_metrics WHERE metric_name = ? "
                            "AND metric_text IS NOT NULL ORDER BY metric_id", (METRIC,)).fetchall()
    for mid, text in rows:
        try:
            out[mid] = json.loads(text)
        except (TypeError, ValueError):
            continue
    return out


def place(db, matches: list[dict]) -> tuple[dict[int, dict], int]:
    """({this database's match id: the server's entry}, how many entries found no single match here)."""
    from analysis.match_identity import Index
    with db.get_connection() as conn:
        index = Index(conn)
    found: dict[int, list[dict]] = {}
    lost = 0
    for m in matches:
        try:
            when = datetime.fromisoformat(str(m.get("played_at") or "").rstrip("Z"))
        except ValueError:
            lost += 1
            continue
        mid = index.find(when, m.get("users") or [], n_rounds=m.get("n_rounds") or None)
        if mid is None:
            lost += 1
        else:
            found.setdefault(mid, []).append(m)
    lost += sum(len(v) for v in found.values() if len(v) > 1)          # two of theirs on one of ours: neither
    return {mid: v[0] for mid, v in found.items() if len(v) == 1}, lost


def fetch(db=None, http: Any = None, url: Optional[str] = None, key: Optional[str] = None) -> dict:
    """Copies the comms from the server. Returns {"matches": saved, "not_found": n, "lines": n} or {"error": why};
    what was saved before stays when the server can't be reached."""
    if db is None:
        from database.repositories import Repository
        db = Repository().db
    if url is None or key is None:
        from app.config import settings
        from app.uploader import resolve_api_key
        url, key = url or settings.SERVER_URL, key or resolve_api_key()
    if not url or not key:
        return {"error": "No server is set up in Settings."}
    if http is None:
        import requests as http
    try:
        r = http.get(f"{url.rstrip('/')}/api/v1/comms/export", headers={"Authorization": f"Bearer {key}"}, timeout=120)
        if r.status_code != 200:
            return {"error": f"The server said {r.status_code} (it may need updating to send comms)."}
        data = r.json()
    except Exception as e:                                       # noqa: BLE001 - offline is normal
        return {"error": f"Couldn't reach the server ({e})."}
    placed, lost = place(db, data.get("matches") or [])
    lines = 0
    for mid, m in placed.items():
        comms = {"server_match_id": m.get("match_id"), "fetched": time.time(), "sources": m.get("sources") or [],
                 "rounds": m.get("rounds") or [], "flags": m.get("flags") or [], "openings": m.get("openings") or []}
        lines += sum(len(r.get("lines") or []) for r in comms["rounds"])
        save_comms(db, mid, comms)
    return {"matches": len(placed), "not_found": lost, "lines": lines}
