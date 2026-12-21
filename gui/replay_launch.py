"""
Opens the round replay of a stored match in the browser, from the app.

It is the server's /replay page (server/static/replay.html) written out with the match inside it, so it needs neither
the server nor a key, and works for every match the app has, solo games too. The page goes to data/replay_view on the
stick and is overwritten each time, so match data never lands in the PC's own folders. Floor plans are the ones the
Stats tab's map uses (integration/floor_plans.py).
"""
from __future__ import annotations

import base64
import json
import mimetypes
import re
from pathlib import Path
from typing import Optional

PAGE = "replay.html"


def template() -> Path:
    from app.config import BASE_DIR, BUNDLE_DIR
    for root in (BUNDLE_DIR, BASE_DIR, Path(__file__).resolve().parent.parent):
        p = Path(root) / "server" / "static" / PAGE
        if p.exists():
            return p
    raise FileNotFoundError("The replay page is missing from this build (server/static/replay.html).")


def match_page(repo, match_id: int, round_number: Optional[int] = None, t: Optional[float] = None,
               floors: Optional[list] = None, plans_dir: Optional[Path] = None) -> dict:
    """What the page needs for one match: {match, rounds: {n: round}, floors, plans, start}. Raises LookupError when
    the match is missing or has no movement."""
    from analysis.match_builder import load_round_positions
    from analysis.replay_data import events_of, map_floors, match_header, our_usernames, round_data
    from integration import floor_plans

    match = repo.get_match_full(match_id)
    if match is None:
        raise LookupError(f"Match {match_id} isn't in the database.")
    positions = load_round_positions(repo.db, match_id)
    if not positions:
        raise LookupError("This match was stored without the players' movement, so there is nothing to replay. "
                          "Matches imported from a replay folder have it.")
    events = events_of(repo, match_id)
    ours, shown = our_usernames(repo, match_id, events)
    rounds = {}
    for rn in sorted(positions):
        d = round_data(match, rn, positions[rn], ours, events.get(rn, {}))
        for p in d["players"]:
            if p["name"]:
                p["name"] = shown.get(p["name"].strip().lower(), p["name"])     # the roster name, not the handle
        rounds[str(rn)] = d
    if floors is None:
        floors = map_floors(repo, match.map)
    plans = []
    for p in floor_plans.load(match.map, plans_dir).plans:
        kind = mimetypes.guess_type(p.image.name)[0] or "image/png"
        plans.append({"floor": p.floor, "z": p.z, "transform": p.transform,
                      "src": f"data:{kind};base64," + base64.b64encode(p.image.read_bytes()).decode("ascii")})
    start = {"round": round_number if round_number in positions else None,
             "t": None if t is None else round(float(t), 1)}
    return {"match": match_header(match), "rounds": rounds, "floors": [[z, n] for z, n in floors],
            "plans": plans, "start": start}


def write_page(data: dict, out_dir: Optional[Path] = None) -> Path:
    if out_dir is None:
        from app.config import DATA_DIR
        out_dir = DATA_DIR / "replay_view"
    out_dir.mkdir(parents=True, exist_ok=True)
    html = template().read_text(encoding="utf-8")
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    main = re.search(r"<script>\s*\(function\(\)\{", html)
    if not main:
        raise RuntimeError("The replay page has changed shape; it can't take a match inside it.")
    html = html[:main.start()] + f"<script>window.R6_EMBED={blob};</script>\n" + html[main.start():]
    html = html.replace("<title>Replay Room</title>",
                        f"<title>Replay · {data['match'].get('map') or ''} {data['match'].get('date') or ''}</title>", 1)
    out = out_dir / PAGE
    out.write_text(html, encoding="utf-8")
    return out


def open_replay(parent, repo, match_id: int, round_number: Optional[int] = None, t: Optional[float] = None,
                floors: Optional[list] = None) -> Optional[Path]:
    """Writes the page and opens it in the default browser; tells the user if it can't."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox
    try:
        path = write_page(match_page(repo, match_id, round_number, t, floors))
    except LookupError as e:
        QMessageBox.information(parent, "Round replay", str(e))
        return None
    except Exception as e:                                       # noqa: BLE001 - shown to the user
        QMessageBox.warning(parent, "Round replay", f"Couldn't make the replay page: {e}")
        return None
    if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
        QMessageBox.information(parent, "Round replay", f"Open this file in a browser:\n{path}")
    return path
