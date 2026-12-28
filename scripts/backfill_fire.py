"""
Re-decodes every archived replay round into the full fire record -- shots, the gun behind each
weapon, damage dealt -- and writes it onto the stored match, replacing the round's shots metric.

scripts/backfill_shots.py filled matches.db from a saved scan, so stored rounds carry shots and
reloads only. Gun names and damage need the replay itself (integration/fire_enrich.py), so this
reads the .rec files again. The record is built by `fire_enrich.round_fire` -- the same function the
importer calls -- so a backfilled round and a freshly imported one are identical.

  python scripts/backfill_fire.py --db G:\\R6Analyzer\\data\\matches.db D:\\R6_Archive\\replays [...]

A source may hold match folders of .rec files, or the server's .r6session packages (ZIPs with
replays/*.rec inside, app/packaging.py), so the same script fills the server's own database:

  docker exec r6-server-1 python scripts/backfill_fire.py --db /data/matches.db /data/uploads

A replay is matched to a stored match by analysis/match_identity.py (roster + a coarse time window;
matches.datetime alone is unreliable). Only rounds that already exist in the database are written,
and round numbers are shifted +1 (dissect counts from zero, the importer from one). Re-running is
safe: each round's metric is replaced. Runs below normal priority -- this is also the gaming PC.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
# Self-contained on purpose: the server image has no scripts/ package, so this file is staged into
# the data volume and run with the image's working directory (the app root) on the path.
sys.path.insert(0, os.getcwd())

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def be_polite() -> None:
    """Below-normal priority: on Windows this is the gaming PC; in the container, nice."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
        except Exception:                                            # noqa: BLE001
            pass
    else:
        try:
            os.nice(10)
        except OSError:
            pass


def match_folders(sources: list[Path]):
    for src in sources:
        if not src.is_dir():
            continue
        if any(src.glob("*.rec")):
            yield src
        else:
            for child in sorted(p for p in src.iterdir() if p.is_dir()):
                yield from match_folders([child])


def dissect(rec: Path) -> dict:
    # The platform's own build: integration/bin/r6-dissect.exe here, the Linux binary in the server
    # image (server.config resolves the right name per platform; app.config always says .exe).
    if sys.platform == "win32":
        from app.config import R6_DISSECT_PATH as path
    else:
        from server.config import server_settings
        path = server_settings.R6_DISSECT_PATH
    p = subprocess.run([str(path), str(rec), "--format", "json"], capture_output=True,
                       text=True, encoding="utf-8", timeout=300, creationflags=NO_WINDOW)
    return json.loads(p.stdout)


def rec_groups(sources: list[Path]):
    """Yield (label, [.rec paths]) per match: a folder of replays, or one .r6session package
    unpacked into a temporary directory that is removed after its match is processed."""
    import tempfile
    import zipfile
    for src in sources:
        packages = sorted(src.glob("*.r6session")) if src.is_dir() else []
        for pkg in packages:
            with tempfile.TemporaryDirectory(prefix="r6fire_") as tmp:
                try:
                    with zipfile.ZipFile(pkg) as z:
                        names = [n for n in z.namelist()
                                 if n.lower().endswith(".rec") and "/" in n and ".." not in n]
                        for n in names:
                            target = Path(tmp) / Path(n).name
                            with z.open(n) as fin, open(target, "wb") as fout:
                                shutil.copyfileobj(fin, fout)
                except (zipfile.BadZipFile, OSError) as e:
                    print(f"  {pkg.name}: unreadable package: {e}")
                    continue
                yield pkg.name, sorted(Path(tmp).glob("*.rec"))
    for folder in match_folders([s for s in sources if not any(s.glob("*.r6session"))]):
        yield folder.name, sorted(folder.glob("*.rec"))


def stored_operators(conn: sqlite3.Connection, match_id: int, round_number: int) -> dict[str, str]:
    """{lowercased name or alias: operator} saved for one stored round."""
    out: dict[str, str] = {}
    for pid, op in conn.execute(
            "SELECT s.player_id, o.name FROM rounds r JOIN player_round_stats s ON s.round_id = r.round_id "
            "JOIN operators o ON o.operator_id = s.operator_id WHERE r.match_id = ? AND r.round_number = ?",
            (match_id, round_number)):
        for (n,) in conn.execute("SELECT name FROM players WHERE player_id = ? UNION "
                                 "SELECT alias FROM player_aliases WHERE player_id = ?", (pid, pid)):
            if n:
                out[n.lower()] = op
    return out


SAME_ROUND_MIN = 3          # players compared before a verdict
SAME_ROUND_SHARE = 0.5      # share of them on the operator the database has


def same_round(raw: dict, stored: dict[str, str]) -> bool | None:
    """Is this replay round the stored round? The operators each player was on (the header's roleName) against the
    ones saved for that round: True / False, None when too few players can be compared. A roster + time join can put
    two games of one night on the same stored match (2026-12-28: spring custom-game nights, matches 147, 154, 174 and
    179 each got a second game's fire records over their own); the operators tell them apart."""
    from integration.gadgets import _norm
    pairs = [(_norm(p.get("roleName") or ""), _norm(stored[p["username"].lower()]))
             for p in raw.get("players") or [] if p.get("username") and p["username"].lower() in stored
             and p.get("roleName")]
    if len(pairs) < SAME_ROUND_MIN:
        return None
    return sum(a == b for a, b in pairs) / len(pairs) >= SAME_ROUND_SHARE


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--server-db", type=Path,
                    help="the server's server_matches.db: join a package to its match EXACTLY "
                         "(server_packages -> server_parsed_matches) instead of by roster + time")
    ap.add_argument("sources", nargs="+", type=Path)
    args = ap.parse_args()

    exact: dict[str, int] = {}
    if args.server_db:
        s = sqlite3.connect(f"file:{args.server_db}?mode=ro", uri=True)
        for h, mid in s.execute("SELECT p.package_hash, m.match_id FROM server_packages p "
                                "JOIN server_parsed_matches m ON m.session_id = p.session_id "
                                "WHERE m.match_id IS NOT NULL"):
            exact[f"{h}.r6session"] = int(mid)
        s.close()
        print(f"{len(exact)} packages with a recorded match")

    from analysis.match_builder import save_round_shots
    from analysis.match_identity import Index
    from integration.damage import round_evidence
    from integration.fire_enrich import refine_match, round_fire
    from integration.positions import decode_blob
    from integration.replay_utility import read_rec

    be_polite()
    if not args.dry_run:
        backup = args.db.with_name(args.db.name + ".bak-fire")
        shutil.copy2(args.db, backup)
        print(f"backup: {backup}")
    path = str(args.db)
    db = SimpleNamespace(get_connection=lambda: sqlite3.connect(path))
    conn = sqlite3.connect(path)
    index = Index(conn)

    t0 = time.time()
    joined = unjoined = written = no_round = failed = rounds_seen = other_game = 0
    for fi, (label, recs) in enumerate(rec_groups(args.sources), 1):
        raws: list[tuple[Path, dict]] = []
        for rec in recs:
            try:
                raws.append((rec, dissect(rec)))
            except Exception as e:                                     # noqa: BLE001
                failed += 1
                print(f"  {rec.name}: dissect failed: {type(e).__name__}: {e}")
        stamps = [r.get("timestamp") for _p, r in raws if r.get("timestamp")]
        if not stamps:
            continue
        start = datetime.fromisoformat(min(stamps).rstrip("Z"))
        users = {p.get("username") for _p, r in raws for p in (r.get("players") or [])
                 if p.get("username")}
        # The server's own record of which package became which match beats any heuristic: a
        # roster + time join missed 19 of 78 server scrims whose stored times are off.
        match_id = exact.get(label) or index.find(start, users, n_rounds=len(raws))
        if match_id is None:
            unjoined += 1
            continue
        joined += 1
        here = 0
        fire: list[tuple[int, dict, dict]] = []
        for rec, raw in raws:
            rounds_seen += 1
            rn = raw.get("roundNumber")
            if not isinstance(rn, int):
                continue
            stored = max(1, rn + 1)
            if not conn.execute("SELECT 1 FROM rounds WHERE match_id = ? AND round_number = ?",
                                (match_id, stored)).fetchone():
                no_round += 1
                continue
            if same_round(raw, stored_operators(conn, match_id, stored)) is False:
                other_game += 1
                print(f"  {rec.name}: the operators aren't the ones stored for match {match_id} round {stored} "
                      "(another game that night?): not written")
                continue
            try:
                data = read_rec(rec)
                try:                                                   # the replay's own clock for positions
                    from integration.frame_clock import from_file as _frame_clock
                    frames = _frame_clock(rec, data)
                except Exception:                                      # noqa: BLE001 - the old clock then
                    frames = None
                shots = round_fire(data, raw, frames=frames)
                # the stored positions carry step 8's gadget list, which gadget damage credit needs
                pos_row = conn.execute("SELECT metric_text FROM derived_metrics WHERE match_id = ? AND metric_name = ? "
                                       "ORDER BY metric_id DESC LIMIT 1", (match_id, f"round_{stored}_positions")).fetchone()
                positions = decode_blob(pos_row[0]) if pos_row and pos_row[0] else None
                evidence = round_evidence(data, raw, positions) if shots.get("total_shots") else None
            except Exception as e:                                     # noqa: BLE001
                failed += 1
                print(f"  {rec.name}: decode failed: {type(e).__name__}: {e}")
                continue
            if evidence is not None:
                fire.append((stored, shots, evidence))
        refine_match([(shots, evidence) for _n, shots, evidence in fire])
        for stored, shots, _evidence in fire:
            if not args.dry_run:
                save_round_shots(db, match_id, stored, shots)
            written += 1
            here += 1
        print(f"  [{fi}] {label[:40]} -> match {match_id}: {here} rounds "
              f"({time.time() - t0:.0f}s elapsed)", flush=True)
    conn.close()
    print(f"\nmatches joined {joined}, folders with no stored match {unjoined}, rounds seen "
          f"{rounds_seen}, written {written}, not in the database {no_round}, another game's {other_game}, "
          f"failed {failed}, "
          f"{time.time() - t0:.0f}s" + ("  (dry run -- nothing written)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
