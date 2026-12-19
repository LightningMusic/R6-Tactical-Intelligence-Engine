"""
Re-reads archived replays and refreshes what the stored rounds hold: the kill feed with times, who planted,
gadget use, every player's positions, shots, and the operator bans. For rounds stored by an older import, or read
while a decoder was broken. The record is built by the importer itself, so a re-read round and a fresh import are
identical.

  python scripts/reread_replays.py --db COPY_OF\\matches.db D:\\R6_Archive\\replays\\server_2026 [...] [--jobs 2]
  ... --types-only        only save the game type (ranked, custom, ...) of matches stored without one; a minute or two
  ... --bans-only         only save each round's operator bans (integration/bans.py), and any missing game type
  ... --times-only        only save when each round started (integration/rec_header.py), which places it in the
                          recording; a few minutes for the whole archive
  ... --gadgets-only      only replace each stored round's gadget list (integration/gadgets.py) inside its stored
                          positions; rounds without stored positions are left alone

Point it at a COPY of the database and put the copy back afterwards; it refuses to add matches or rounds.

A replay folder is matched to a stored match by roster and time (analysis/match_identity.py). A round is then only
written when it is provably the same one: same side, same result, and the same kills and deaths for every player
both sides know. Nothing good is replaced by something worse: a kill feed is kept if the new one is shorter or has
no times, and positions are kept if the new ones follow fewer players. Results are never changed, and kills and deaths
only for a player stored with 0 and 0 because the kill feed used another name for them (integration/feed_names.py).
Runs at low priority: this is also the gaming PC.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))


def match_folders(sources):
    """Every folder of .rec files under the sources, each match once even if it is archived twice."""
    best: dict[str, Path] = {}
    for src in sources:
        for folder in {p.parent for p in Path(src).rglob("*.rec")}:
            n = len(list(folder.glob("*.rec")))
            if folder.name not in best or n > len(list(best[folder.name].glob("*.rec"))):
                best[folder.name] = folder
    return [best[k] for k in sorted(best)]


def low_priority() -> None:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00000040)   # idle


def read_folder(folder: str) -> dict:
    """One match through the importer, as plain data that can cross a process boundary."""
    from integration.rec_importer import RecImporter
    res = RecImporter(log_callback=lambda _m: None).import_match_folder(Path(folder))
    rounds = [{"n": r.round_number, "side": r.side, "outcome": r.outcome, "stats": r.raw_player_stats,
               "events": r.round_events.to_dict() if r.round_events else None,
               "positions": getattr(r, "positions", None), "shots": getattr(r, "shots", None),
               "bans": getattr(r, "bans", None),
               "timestamp": getattr(r, "timestamp", None)} for r in res.rounds or []]
    return {"folder": Path(folder).name, "played_at": res.played_at, "rounds": rounds, "error": res.error_message,
            "n_rounds": len(rounds), "match_type": res.match_type,
            "users": {p.get("username") for r in rounds for p in r["stats"] if p.get("username")}}


def read_type(folder: str) -> dict:
    """Just the first round's header: who played, when, and what kind of game."""
    from integration.rec_importer import RecImporter
    recs = sorted(Path(folder).glob("*.rec"))
    raw, err = RecImporter(log_callback=lambda _m: None)._run_dissect_with_retry(recs[0])
    raw = raw or {}
    return {"folder": Path(folder).name, "played_at": raw.get("timestamp"), "n_rounds": len(recs), "rounds": [],
            "users": [p.get("username") for p in raw.get("players") or []], "match_type": raw.get("matchType"), "error": err}


def read_bans_folder(folder: str) -> dict:
    """Just the operator bans of every round, plus what finding the stored match takes."""
    import re as _re
    from integration.bans import read_bans
    from integration.rec_importer import RecImporter
    from integration.replay_utility import read_rec
    imp = RecImporter(log_callback=lambda _m: None)
    recs = sorted(Path(folder).glob("*.rec"))
    raw, err = imp._run_dissect_with_retry(recs[0])
    raw = raw or {}
    team = (imp.find_recorder(raw) or {}).get("teamIndex")
    rounds = []
    for i, rec in enumerate(recs, 1):
        m = _re.search(r"-R(\d+)\.rec$", rec.name, _re.I)
        try:
            rounds.append({"n": int(m.group(1)) if m else i, "bans": read_bans(read_rec(rec), team, raw.get("players"))})
        except Exception:                                              # noqa: BLE001 - that round just stays unread
            continue
    return {"folder": Path(folder).name, "played_at": raw.get("timestamp"), "n_rounds": len(recs), "rounds": rounds,
            "users": [p.get("username") for p in raw.get("players") or []], "match_type": raw.get("matchType"),
            "error": err, "bans_only": True}


def read_times_folder(folder: str) -> dict:
    """Just when each round started, from the rounds' own headers, plus what finding the stored match takes."""
    import re as _re
    from integration.rec_header import round_timestamp
    from integration.rec_importer import RecImporter
    recs = sorted(Path(folder).glob("*.rec"))
    raw, err = RecImporter(log_callback=lambda _m: None)._run_dissect_with_retry(recs[0])
    raw = raw or {}
    rounds = []
    for i, rec in enumerate(recs, 1):
        m = _re.search(r"-R(\d+)\.rec$", rec.name, _re.I)
        rounds.append({"n": int(m.group(1)) if m else i, "timestamp": round_timestamp(rec)})
    return {"folder": Path(folder).name, "played_at": raw.get("timestamp"), "n_rounds": len(recs), "rounds": rounds,
            "users": [p.get("username") for p in raw.get("players") or []], "match_type": raw.get("matchType"),
            "error": err}


def read_gadgets_folder(folder: str) -> dict:
    """Just every round's placed gadgets (integration/gadgets.py), plus what finding the stored match takes."""
    from integration.gadgets import decode_gadgets
    from integration.positions import decode_round_timed
    from integration.rec_importer import RecImporter
    imp = RecImporter(log_callback=lambda _m: None)
    recs = sorted(Path(folder).glob("*.rec"))
    first, err, rounds = None, None, []
    for rec in recs:
        raw, e = imp._run_dissect_with_retry(rec)
        if not raw:
            err = err or e
            continue
        first = first or raw
        try:
            data = imp._read_rec_body(rec)
            pos, t_at = decode_round_timed(data, raw, hz=4.0)
            op_of = {}
            for p in raw.get("players") or []:
                op = p.get("roleName") or p.get("operator") or ""
                op_of[p.get("username")] = op.get("name", "") if isinstance(op, dict) else op
            gadgets = decode_gadgets(data, pos, t_at, op_of)
        except Exception:                                              # noqa: BLE001 - that round just stays unread
            continue
        if gadgets is not None:
            rounds.append({"n": int(raw.get("roundNumber", -1)) + 1, "gadgets": gadgets})
    first = first or {}
    return {"folder": Path(folder).name, "played_at": first.get("timestamp"), "n_rounds": len(recs), "rounds": rounds,
            "users": [p.get("username") for p in first.get("players") or []], "match_type": first.get("matchType"),
            "error": err}


def timed(events) -> bool:
    kills = (events or {}).get("kills") or []
    return bool(kills) and all(k.get("t") is not None for k in kills)


def better_events(old, new) -> bool:
    if not new:
        return False
    n_old, n_new = len((old or {}).get("kills") or []), len(new.get("kills") or [])
    return n_new >= n_old and (timed(new) or not timed(old))


def better_positions(old, new) -> bool:
    return bool(new) and len(new.get("players") or {}) >= len((old or {}).get("players") or {})


def two_names(row, p: dict) -> bool:
    """A row saved as 0 and 0 only because the kill feed calls this player something else."""
    return bool(p.get("feed_name")) and (row["kills"], row["deaths"]) == (0, 0)


def same_round(stored: dict, rows: dict, r: dict, names) -> str:
    """'' when the replay's round is the stored one, else why not. `names` maps a replay name to player ids."""
    if (stored["side"], stored["outcome"]) != (r["side"], r["outcome"]):
        return "side or result differs"
    if not rows:
        return ""                                   # stored without a scoreboard: side and result are all there is
    both = 0
    for p in r["stats"]:
        row = next((rows[i] for i in names(p.get("username")) if i in rows), None)
        if row is None:
            continue
        both += 1
        if two_names(row, p):
            continue
        if (row["kills"], row["deaths"]) != (int(p.get("kills") or 0), int(p.get("deaths") or 0)):
            return "a player's kills or deaths differ"
    return "" if both >= min(3, len(rows)) else "too few players in common"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0, help="stop after this many replay folders (a trial run)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--types-only", action="store_true")
    ap.add_argument("--bans-only", action="store_true", help="only save each round's operator bans (and missing types)")
    ap.add_argument("--times-only", action="store_true", help="only save when each round started (and missing types)")
    ap.add_argument("--gadgets-only", action="store_true", help="only replace each stored round's gadget list")
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()

    from analysis.match_builder import add_round_times, save_round_bans, save_round_positions, save_round_shots
    from analysis.match_identity import Index
    from analysis.match_type import match_type_name
    from integration.positions import decode_blob

    low_priority()
    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    db = SimpleNamespace(get_connection=lambda: sqlite3.connect(args.db, timeout=60))
    index = Index(conn)
    ids = collections.defaultdict(set)
    for pid, name in [*conn.execute("SELECT player_id, name FROM players"),
                      *conn.execute("SELECT player_id, alias FROM player_aliases")]:
        ids[str(name).strip().lower()].add(pid)
    names = lambda u: ids.get(str(u or "").strip().lower(), ())

    def metric(mid: int, name: str):
        row = conn.execute("SELECT metric_text FROM derived_metrics WHERE match_id = ? AND metric_name = ? "
                           "ORDER BY metric_id DESC LIMIT 1", (mid, name)).fetchone()
        return row[0] if row else None

    count: collections.Counter = collections.Counter()
    used: dict[int, str] = {}
    t0 = time.time()
    folders = match_folders(args.sources)
    folders = folders[:args.limit] if args.limit else folders
    print(f"{len(folders)} replay folders", flush=True)

    def store(res: dict) -> str:
        if not res["n_rounds"] or not res["played_at"]:
            count["folders unreadable"] += 1
            return f"unreadable: {res['error']}"
        when = datetime.fromisoformat(str(res["played_at"]).rstrip("Z"))
        mid = index.find(when, res["users"], n_rounds=res["n_rounds"])
        if mid is None:
            count["folders with no stored match"] += 1
            return "no stored match"
        if mid in used:
            count["folders with no stored match"] += 1
            return f"match {mid} was already refreshed from {used[mid]}: left alone"
        kind = match_type_name(res["match_type"])
        if kind and conn.execute("SELECT 1 FROM matches WHERE match_id = ? AND match_type IS NULL", (mid,)).fetchone():
            count["game types saved"] += 1
            if not args.dry_run:
                conn.execute("UPDATE matches SET match_type = ? WHERE match_id = ?", (kind, mid))
                conn.commit()
        if args.types_only:
            used[mid] = res["folder"]
            return f"match {mid}: {kind}"
        if args.times_only:
            used[mid] = res["folder"]
            stored = {n for (n,) in conn.execute("SELECT round_number FROM rounds WHERE match_id = ?", (mid,))}
            times = {r["n"]: r["timestamp"] for r in res["rounds"] if r["timestamp"] and r["n"] in stored}
            added = 0 if args.dry_run else add_round_times(db, mid, times)
            count["round times added"] += added
            count["matches given round times"] += bool(added)
            return f"match {mid}: {added} of {len(times)} round times added"
        if args.gadgets_only:
            used[mid] = res["folder"]
            saved = 0
            for r in res["rounds"]:
                text = metric(mid, f"round_{r['n']}_positions")
                pos = decode_blob(text) if text else None
                if not pos:
                    count["rounds without stored positions"] += 1
                    continue
                old = pos.get("gadgets") or []
                pos["gadgets"] = r["gadgets"]
                saved += 1
                count["gadget lists replaced"] += 1
                count["gadgets before"] += len(old)
                count["gadgets after"] += len(r["gadgets"])
                count["gadgets named"] += sum(1 for g in r["gadgets"] if g.get("type") != "unidentified")
                if not args.dry_run:
                    save_round_positions(db, mid, r["n"], pos)
            return f"match {mid}: {saved} rounds' gadgets replaced"
        if args.bans_only:
            used[mid] = res["folder"]
            saved = 0
            for r in res["rounds"]:
                if conn.execute("SELECT 1 FROM rounds WHERE match_id = ? AND round_number = ?", (mid, r["n"])).fetchone():
                    saved += 1
                    count["ban lists saved"] += 1
                    count["rounds with bans"] += bool(r["bans"])
                    if not args.dry_run:
                        save_round_bans(db, mid, r["n"], r["bans"])
            n_bans = len({(b["operator"], b["team"]) for r in res["rounds"] for b in r["bans"]})
            return f"match {mid}: {saved} rounds, {n_bans} bans"
        done, why = 0, collections.Counter()
        for r in res["rounds"]:
            stored = conn.execute("SELECT round_id, side, outcome FROM rounds WHERE match_id = ? AND round_number = ?",
                                  (mid, r["n"])).fetchone()
            if stored is None:
                why["round not stored"] += 1
                continue
            rows = {x["player_id"]: x for x in conn.execute(
                "SELECT stat_id, player_id, kills, deaths, ability_start FROM player_round_stats WHERE round_id = ?",
                (stored["round_id"],))}
            bad = same_round(stored, rows, r, names)
            if bad:
                why[bad] += 1
                continue
            for p in r["stats"]:
                row = next((rows[i] for i in names(p.get("username")) if i in rows), None)
                if row is not None and two_names(row, p):
                    k, d = int(p.get("kills") or 0), int(p.get("deaths") or 0)
                    count["players given their kills and deaths back"] += 1
                    if not args.dry_run:
                        conn.execute("UPDATE player_round_stats SET kills = ?, deaths = ?, engagements_taken = ?, "
                                     "engagements_won = ? WHERE stat_id = ?", (k, d, k + d, k, row["stat_id"]))
                        conn.commit()
            old_text = metric(mid, f"round_{r['n']}_events")
            old = json.loads(old_text) if old_text else None
            if better_events(old, r["events"]):
                count["kill feeds refreshed"] += 1
                count["kill feeds that gained times"] += timed(r["events"]) and not timed(old)
                if not args.dry_run:
                    conn.execute("DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = ?",
                                 (mid, f"round_{r['n']}_events"))
                    conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, "
                                 "metric_text) VALUES (?, ?, 0, 0, ?)",
                                 (mid, f"round_{r['n']}_events", json.dumps(r["events"])))
                    if r["events"].get("utility_tracked"):
                        for p in r["stats"]:
                            row = next((rows[i] for i in names(p.get("username")) if i in rows), None)
                            if row is not None and p.get("gadget_start") is not None:
                                conn.execute("UPDATE player_round_stats SET ability_start = ?, ability_used = ? "
                                             "WHERE stat_id = ?",
                                             (int(p["gadget_start"] or 0), int(p.get("gadget_used") or 0), row["stat_id"]))
                    conn.commit()
            old_pos = decode_blob(metric(mid, f"round_{r['n']}_positions") or "") or {}
            if better_positions(old_pos, r["positions"]):
                a, b = len(old_pos.get("players") or {}), len(r["positions"]["players"])
                count["position records refreshed"] += 1
                count["player tracks before"] += a
                count["player tracks after"] += b
                if not args.dry_run:
                    save_round_positions(db, mid, r["n"], r["positions"])
            if r["shots"]:
                count["shot records refreshed"] += 1
                if not args.dry_run:
                    save_round_shots(db, mid, r["n"], r["shots"])
            if r.get("bans") is not None:
                count["ban lists saved"] += 1
                count["rounds with bans"] += bool(r["bans"])
                if not args.dry_run:
                    save_round_bans(db, mid, r["n"], r["bans"])
            done += 1
        if done and not args.dry_run:
            stored = {n for (n,) in conn.execute("SELECT round_number FROM rounds WHERE match_id = ?", (mid,))}
            count["round times added"] += add_round_times(
                db, mid, {r["n"]: r["timestamp"] for r in res["rounds"] if r.get("timestamp") and r["n"] in stored})
        count["rounds refreshed"] += done
        for k, n in why.items():
            count[f"rounds skipped: {k}"] += n
        if done:
            used[mid] = res["folder"]
            count["matches refreshed"] += 1
        return f"match {mid}: {done} of {len(res['rounds'])} rounds" + (f"  skipped {dict(why)}" if why else "")

    with cf.ProcessPoolExecutor(args.jobs, initializer=low_priority) as pool:
        reader = (read_type if args.types_only else read_bans_folder if args.bans_only else
                  read_times_folder if args.times_only else read_gadgets_folder if args.gadgets_only else read_folder)
        jobs = {pool.submit(reader, str(f)): f for f in folders}
        for i, job in enumerate(cf.as_completed(jobs), 1):
            try:
                said = store(job.result())
            except Exception as e:                                     # noqa: BLE001 - one bad match must not stop the rest
                count["folders failed"] += 1
                said = f"failed: {type(e).__name__}: {e}"
            print(f"[{i}/{len(folders)} {time.time() - t0:.0f}s] {jobs[job].name}: {said}", flush=True)
    conn.close()
    print("\n" + "\n".join(f"{k}: {v}" for k, v in sorted(count.items())) + ("\n(dry run)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
