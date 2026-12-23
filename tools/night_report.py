"""
The night report (roadmap step 12). One command after a session:

    py -3.12 tools/night_report.py 2026-12-21                 # games, fights, deaths, and comms if transcribed
    py -3.12 tools/night_report.py 2026-12-21 --transcribe    # transcribe the night's recording first (heavy)

It copies the stats.cc overlay's saved database (only the file it saves, `%APPDATA%\\stats.cc\\siege.db`), reads the
night's games from the copy, finds them in our database on the R6_PROJ stick (found by its label) for map and operator
names, and, when the night's OBS recording has been transcribed, lines up what was said with every death.
Everything goes to D:\\R6_Archive\\reports\\night_<date>: report.md, night.json, by_round.txt, the stats.cc copy and
the transcripts.

Transcribing runs Whisper large-v3 on the CPU (about 90 minutes for a 3.5-hour night). It is the gaming PC, so it
runs only with --transcribe; a track already transcribed is not done again.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from analysis import night_report as nr  # noqa: E402
from analysis import night_comms as nc  # noqa: E402

ARCHIVE = Path(r"D:\R6_Archive\reports")
MODEL = Path(r"D:\R6_Archive\tools\faster-whisper-large-v3")
QUOTE_BEFORE, QUOTE_AFTER = 10, 30      # seconds of his own words around a death


def drive_for(label: str) -> Path | None:
    """The one drive with this volume label, or None when none or several have it (sticks by label, never letter)."""
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "Get-CimInstance -ClassName Win32_LogicalDisk -ErrorAction SilentlyContinue | "
                              f"Where-Object {{ $_.VolumeName -eq '{label}' }} | ForEach-Object {{ $_.DeviceID }}"],
                             capture_output=True, text=True, timeout=20).stdout.split()
        return Path(out[0] + "\\") if len(out) == 1 else None
    except Exception:
        return None


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({100 * a / b:.0f}%)" if b else "-"


def clock(epoch: float) -> str:
    return dt.datetime.fromtimestamp(epoch).strftime("%H:%M")


def op(r: nr.Rnd, rpid) -> str:
    p = r.players.get(rpid)
    return p.op if p else "?"


def name_op(g: nr.Game, r: nr.Rnd, rpid) -> str:
    """Enemies by operator only; our side by name and operator."""
    p = r.players.get(rpid)
    if p is None:
        return "?"
    if rpid == r.me:
        return f"you ({p.op})"
    return f"{g.display.get(p.name, p.name)} ({p.op})" if p.team == r.myteam else p.op


class Report:
    def __init__(self, day, games, night, before, lines, comms_info, segments):
        self.day, self.games, self.s, self.b = day, games, night, before
        self.lines, self.comms_info, self.segments = lines, comms_info, segments
        self.out: list[str] = []

    def w(self, line: str = "") -> None:
        self.out.append(line)

    def gnum(self, g: nr.Game) -> int:
        return self.games.index(g) + 1

    def tag(self, g: nr.Game, r: nr.Rnd) -> str:
        return f"G{self.gnum(g)} {g.map_name} R{r.n}"

    def watch(self, epoch: float) -> str:
        at = nr.recording_at(epoch, self.segments)
        return f"{at[0].name} at {nr.hms(at[1])}" if at else "no recording"

    def build(self) -> str:
        s, b, games = self.s, self.b, self.games
        won = sum(g.won for g in games)
        self.w(f"# Night report: {self.day:%A %d %B %Y}")
        self.w()
        self.w(f"{len(games)} games ({won} won, {len(games) - won} lost), {s.rounds} rounds. Private: it quotes the "
               "raw transcript.")
        self.w()
        self.games_table()
        self.fights_table()
        self.lists()
        self.deaths_with_words()
        self.sources()
        return "\n".join(self.out) + "\n"

    def games_table(self) -> None:
        self.w("## Games")
        self.w()
        self.w("| # | Start | Map | Game | With | Result | You K/D/A | Your damage | Team best |")
        self.w("|---|---|---|---|---|---|---|---|---|")
        for g in self.games:
            me = next(x for x in g.board if x["me"])
            team = [x for x in g.board if x["ours"]]
            notes = []
            if me["kills"] and me["kills"] == max(x["kills"] for x in team):
                notes.append("most kills" if sum(x["kills"] == me["kills"] for x in team) == 1 else "tied most kills")
            if me["damage"] and me["damage"] == max(x["damage"] for x in team):
                notes.append("most damage")
            best = max(team, key=lambda x: (x["damage"], x["kills"]))
            if not notes:
                notes.append(f"{g.display.get(best['name'], best['name'])} {best['kills']}/{best['deaths']}, "
                             f"{best['damage']} dmg")
            self.w(f"| {self.gnum(g)} | {clock(g.start)} | {g.map_name} | {g.kind or g.mode.title()} | "
                   f"{', '.join(g.squad) or 'solo'} | {'W' if g.won else 'L'} {g.us}-{g.them} | "
                   f"{me['kills']}/{me['deaths']}/{me['assists']} | {me['damage']} | {'; '.join(notes)} |")
        self.w()
        self.w("Kills and deaths are stats.cc's scoreboard (a kill goes to whoever downed the player). Damage is to "
               "enemies, every kind.")
        self.w()

    def fights_table(self) -> None:
        s, b = self.s, self.b
        self.w("## Fights")
        self.w()
        self.w(f"Tonight against your {b.games} earlier games with stats.cc ({b.rounds} rounds), and against everyone "
               "else in tonight's lobbies. A fight is the bullets two opponents trade with no gap over 3 s; the one "
               "who downs or kills the other by 2 s after it won.")
        self.w()
        self.w("| | Tonight | Earlier games | Rest of tonight's lobbies |")
        self.w("|---|---|---|---|")
        rows = [
            ("Kills / deaths", f"{s.kills} / {s.deaths}", f"{b.kills} / {b.deaths}", ""),
            ("Survived the round", pct(s.survived, s.rounds), pct(b.survived, b.rounds), ""),
            ("Damage a round", f"{s.damage / max(1, s.rounds):.0f}", f"{b.damage / max(1, b.rounds):.0f}", ""),
            ("Fights a round", f"{(s.me['first_n'] + s.me['second_n']) / max(1, s.rounds):.2f}",
             f"{(b.me['first_n'] + b.me['second_n']) / max(1, b.rounds):.2f}", ""),
            ("Hit first, won", pct(s.me["first_won"], s.me["first_n"]), pct(b.me["first_won"], b.me["first_n"]),
             pct(s.others["first_won"], s.others["first_n"])),
            ("Hit first, lost", pct(s.me["first_lost"], s.me["first_n"]), pct(b.me["first_lost"], b.me["first_n"]),
             pct(s.others["first_lost"], s.others["first_n"])),
            ("Hit second, won", pct(s.me["second_won"], s.me["second_n"]), pct(b.me["second_won"], b.me["second_n"]),
             pct(s.others["second_won"], s.others["second_n"])),
            ("Opening kills", str(s.opening_kills), str(b.opening_kills), ""),
        ]
        for r in rows:
            self.w("| " + " | ".join(r) + " |")
        self.w()
        self.w("Your deaths:")
        self.w()
        self.w("| | Tonight | Earlier games |")
        self.w("|---|---|---|")
        for label, key, neg in (("First to die in the round", "first_of_round", False),
                                ("Died without hitting your killer", "hit_killer", True),
                                ("Died within 25 s of your own kill", "after_own_kill", False),
                                ("Died with the team 2 or more ahead", "ahead2", False),
                                ("Traded within 5 s", "traded", False)):
            def r(x):
                n, d = x.rate(key)
                return pct(d - n if neg else n, d)
            self.w(f"| {label} | {r(s)} | {r(b)} |")
        self.w()

    def lists(self) -> None:
        s = self.s
        hfl = nr.hit_first_and_lost(s)
        self.w(f"## Hit first and lost ({len(hfl)})")
        self.w()
        for f in hfl:
            r, g = f.rnd, f.game
            ours, theirs = r.alive_before(f.t0)
            mine = [h for h in f.hits if h[1] == r.me]
            theirs_h = [h for h in f.hits if h[1] == f.b]
            last = theirs_h[-1] if theirs_h else None
            gap = (last[0] - mine[0][0]) if last else None
            how = (f"your {len(mine)} hit{'s' if len(mine) > 1 else ''} ({', '.join(z.replace('_', ' ') for *_x, z in mine)}), "
                   f"their last hit {last[4].replace('_', ' ')}" + (f" {gap} s later" if gap else " in the same second")
                   if last else f"your {len(mine)} hits")
            self.w(f"- {self.tag(g, r)}: {op(r, r.me)} against {op(r, f.b)}, {ours}v{theirs}. {how}. "
                   f"Watch: {self.watch(f.t0)}")
        self.w()
        late = [d for d in s.death_list if d.ahead and d.theirs == 1]
        self.w(f"## Died with the team ahead, against the last enemy ({len(late)}, "
               f"{sum(d.rnd.won for d in late)} in rounds won anyway)")
        self.w()
        for d in late:
            self.w(f"- {self.tag(d.game, d.rnd)}: {op(d.rnd, d.rnd.me)}, {d.ours}v{d.theirs}, killed by "
                   f"{op(d.rnd, d.killer)}; round {'won' if d.rnd.won else 'lost'}"
                   f"{', traded' if d.traded else ''}. Watch: {self.watch(d.t)}")
        self.w()
        rp = nr.repeeks(s)
        self.w(f"## Re-peeked the same player ({len(rp)})")
        self.w()
        for d in rp:
            self.w(f"- {self.tag(d.game, d.rnd)}: {op(d.rnd, d.rnd.me)} against {op(d.rnd, d.killer)}, "
                   f"{d.earlier_fights + 1} fights with them that round, the last one fatal; {d.ours}v{d.theirs}. "
                   f"Watch: {self.watch(d.t)}")
        self.w()

    def deaths_with_words(self) -> None:
        self.w("## Every death, and what you said")
        self.w()
        if not self.lines:
            self.w("No transcript for this night yet: run again with --transcribe.")
            self.w()
        for d in self.s.death_list:
            r = d.rnd
            flags = [k for k, on in (("first to die", d.first_of_round), ("never hit your killer", not d.hit_killer),
                                     ("traded", d.traded), ("after your own kill", d.after_own_kill),
                                     ("re-peek", d.earlier_fights >= 1)) if on]
            self.w(f"**{self.tag(d.game, r)}** ({r.players[r.me].side}, round {'won' if r.won else 'lost'}): "
                   f"{op(r, r.me)} killed by {name_op(d.game, r, d.killer)} at {d.into_round} s, "
                   f"{d.ours}v{d.theirs}" + (f"; {', '.join(flags)}" if flags else "") +
                   f". Watch: {self.watch(d.t)}")
            said = nc.said_between(self.lines, d.t - QUOTE_BEFORE, d.t + QUOTE_AFTER, {"self", "mix"})
            if said:
                self.w("> " + " / ".join(x.text for x in said))
            self.w()

    def sources(self) -> None:
        self.w("## Sources")
        self.w()
        for g in self.games:
            self.w(f"- Game {self.gnum(g)}: stats.cc match {g.sid}, our match {g.ours if g.ours else 'not found'}")
        for k, v in self.comms_info.items():
            self.w(f"- Transcript {k}: {v}")
        self.w("- Fights count bullets only, from stats.cc; a gadget or explosive kill ends no fight.")
        self.w()


def by_round_text(games: list[nr.Game], lines: list[nc.Line]) -> str:
    """Every round with its deaths and every kept transcript line, in time order (like by_round_all.txt)."""
    out = []
    used = set()
    for gi, g in enumerate(games, 1):
        out.append(f"\n################ Game {gi}: {g.map_name}  ({clock(g.start)}-{clock(g.end)})")
        windows = [("before round 1", g.start - 120, g.rounds[0].start if g.rounds else g.end, None)]
        for i, r in enumerate(g.rounds):
            nxt = g.rounds[i + 1].start if i + 1 < len(g.rounds) else g.end + 60
            windows.append((f"R{r.n} {'WON' if r.won else 'lost'} ({r.players[r.me].op if r.me else '?'})",
                            r.start, nxt, r))
        for label, a, b, r in windows:
            evs = []
            if r is not None:
                for c, ins, vic in r.deaths:
                    side = "US" if vic in r.players and r.players[vic].team == r.myteam else "THEM"
                    evs.append((c, f"   [{c - a:4.0f}s] ** {side} died: {name_op(g, r, vic)} "
                                   f"(killed by {name_op(g, r, ins)})"))
            for x in nc.said_between(lines, a, b):
                if id(x) in used:
                    continue
                used.add(id(x))
                evs.append((x.t, f"   [{x.t - a:4.0f}s] {nc.WHO[x.who]}: {x.text}"))
            out.append(f"--- {label}")
            out += [line for _t, line in sorted(evs, key=lambda e: e[0])]
    return "\n".join(out) + "\n"


def night_json(games, s: nr.Summary) -> dict:
    return {"games": [dict(n=i, statscc=g.sid, ours=g.ours, map=g.map_name, kind=g.kind, start=g.start, us=g.us,
                           them=g.them, squad=g.squad, board=g.board) for i, g in enumerate(games, 1)],
            "fights": dict(s.me), "others": dict(s.others),
            "deaths": [dict(game=games.index(d.game) + 1, round=d.rnd.n, t=d.t, into_round=d.into_round,
                            op=d.rnd.players[d.rnd.me].op, killer=d.rnd.players[d.killer].op if d.killer in d.rnd.players else "?",
                            ours=d.ours, theirs=d.theirs, won=d.rnd.won, first_of_round=d.first_of_round,
                            hit_killer=d.hit_killer, after_own_kill=d.after_own_kill, traded=d.traded,
                            earlier_fights=d.earlier_fights) for d in s.death_list]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("date", help="the night, YYYY-MM-DD (games from 06:00 that day to 06:00 the next)")
    ap.add_argument("--transcribe", action="store_true", help="transcribe the night's recording first (heavy)")
    ap.add_argument("--siege", help="a stats.cc siege.db to read (default: copy the live one into the night folder)")
    ap.add_argument("--db", help="our matches.db (default: the R6_PROJ stick's, read-only)")
    ap.add_argument("--recordings", help="OBS recordings folder (default: the R6_PROJ stick's)")
    ap.add_argument("--out", help=r"night folder (default: D:\R6_Archive\reports\night_<date>)")
    ap.add_argument("--model", default=str(MODEL), help="faster-whisper model folder")
    a = ap.parse_args(argv)
    day = dt.date.fromisoformat(a.date)
    out = Path(a.out) if a.out else ARCHIVE / f"night_{day}"
    out.mkdir(parents=True, exist_ok=True)

    if a.siege:
        siege = Path(a.siege)
    else:
        live = Path(os.environ.get("APPDATA", "")) / "stats.cc" / "siege.db"
        if not live.exists():
            print(f"No stats.cc database at {live}; pass --siege.")
            return 1
        siege = nr.copy_db(live, out / f"siege_{dt.date.today()}.db")
        print(f"stats.cc copied to {siege}")
    stick = drive_for("R6_PROJ") if not (a.db and a.recordings) else None
    db = Path(a.db) if a.db else (stick / "R6Analyzer" / "data" / "matches.db" if stick else None)
    rec_dir = Path(a.recordings) if a.recordings else (stick / "R6Analyzer" / "data" / "recordings" if stick else None)

    conn = nr.ro(siege)
    games, before = nr.load_night(conn, day), nr.load_before(conn, day)
    if not games:
        print(f"stats.cc has no games for the night of {day}.")
        conn.close()
        if not a.siege:                     # leave no folder behind for a night that had no games
            siege.unlink(missing_ok=True)
            if not any(out.iterdir()):
                out.rmdir()
        return 1
    if db and db.exists():
        nr.pair_with_ours(games, nr.ro(db))
    else:
        print("Our database wasn't found (plug in the R6_PROJ stick or pass --db): no map or operator names.")
        for g in games:
            g.map_name = f"map {g.map_id}"

    from analysis.vod_index import recordings_in
    segments = recordings_in(rec_dir) if rec_dir and rec_dir.exists() else []
    a0, a1 = nr.night_window(day)
    tonight = [(s0, s1, Path(p)) for s0, s1, p in segments
               if s1 >= games[0].start and s0 <= games[-1].end and a0 - 6 * 3600 <= s0 < a1]
    comms = out / "comms"
    if a.transcribe:
        if not tonight:
            print("No recording covers tonight's games; nothing to transcribe.")
        for s0, _s1, p in tonight:
            print(f"Transcribing {p.name} (Whisper large-v3 on the CPU; tracks already done are skipped)")
            nc.transcribe_recording(p, s0, comms, Path(a.model))
    lines, info = ([], {})
    if comms.exists():
        lines, info = nc.load_lines(comms, {p.stem: s0 for s0, _s1, p in segments})

    s, b = nr.summarise(games), nr.summarise(before)
    report = Report(day, games, s, b, lines, info, [(s0, s1, p) for s0, s1, p in segments]).build()
    (out / "report.md").write_text(report, encoding="utf-8")
    (out / "night.json").write_text(json.dumps(night_json(games, s), indent=1), encoding="utf-8")
    if lines:
        (out / "by_round.txt").write_text(by_round_text(games, lines), encoding="utf-8")
    print(f"Written: {out / 'report.md'}")
    if not lines:
        print("No transcript yet: run again with --transcribe to add what was said (about 90 minutes of CPU for a "
              "3.5-hour night).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
