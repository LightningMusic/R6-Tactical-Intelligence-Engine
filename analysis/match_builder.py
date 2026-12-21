"""
analysis/match_builder.py

Turns RecImporter's ImportResult objects (rounds parsed straight from
.rec replay files — no manual entry involved) into match/round/player-stat
rows in a Repository's database.

This is the exact logic app/session_manager.py's SessionManager has always
run locally, right after r6-dissect finishes, fully automatically (there is
no manual-entry step in this path — see SessionManager for the local flow's
own docstring). It's factored out here, standalone and Qt-free, so the
server's Milestone 4 phase 2 pipeline (server/services/session_processing.py)
can build an identical match record from a session's bundled .rec files
without duplicating — and risking drifting from — the client's own logic.
SessionManager delegates to this module rather than keeping its own copy.
"""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Callable, List, Optional

from models.round_resources import RoundResources

if TYPE_CHECKING:
    from database.repositories import Repository
    from models.import_result import ImportResult
    from models.round import Round


def _noop_log(msg: str) -> None:
    pass


def build_matches_from_import_results(
    repo: "Repository",
    results: List["ImportResult"],
    recording_path: Optional[str] = None,
    log: Optional[Callable[[str], None]] = None,
    catalog_hints: Optional[dict] = None,
) -> None:
    """
    Creates match records, saves rounds, player stats, and round events for
    every ImportResult that has parsed rounds and doesn't already have a
    match_id. Mutates each ImportResult in place, setting .match_id/.map_id
    once created — callers (e.g. to attach a transcript afterwards) can read
    those back off the same `results` list.

    Every result first goes through the game catalog, which learns any new
    operator or map the replay introduces (database/game_catalog.py).
    catalog_hints carries names the uploading client already knew, when
    this runs on the server.
    """
    from database.game_catalog import learn_from_import

    log = log or _noop_log

    for result in results:
        if not result.rounds:
            log("  Skipping match creation — no rounds parsed.")
            continue
        if result.match_id is not None:
            log(f"  Match {result.match_id} already exists.")
            continue

        try:
            learn_from_import(repo.db, result, hints=catalog_hints, log=log)
        except Exception as cat_err:
            log(f"  [catalog] Could not update the game catalog (non-fatal): {cat_err}")

        map_name = result.map_name or "Unknown"
        if map_name.startswith("Map("):
            map_name = "Unknown"

        existing = _existing_match_id(repo, result)
        if existing is not None:
            result.match_id = existing
            log(f"  Match already recorded as match {existing} (same replay start time and map) — not importing it twice.")
            continue

        try:
            from models.match import Match

            map_id = result.map_id or repo.get_map_id_by_name(map_name)

            match = Match(
                match_id=None,
                datetime_played=_played_at(result.played_at),
                opponent_name="Imported",
                map=map_name,
                result=_match_result(result.score_us, result.score_them),
                recording_path=recording_path,
                rounds=[],
            )
            match_id = repo.insert_match(match)
            result.match_id = match_id
            result.map_id = map_id
            # map_game_id is what lets a match on a not-yet-named map be
            # renamed later, once someone names it (see game_catalog).
            # Never allowed to cost the match itself: on a database that
            # somehow skipped migration v5 the column won't exist yet, and
            # that must not stop the rounds and stats below being saved.
            try:
                with repo.db.get_connection() as conn:
                    conn.execute(
                        "UPDATE matches SET map_id = ?, map_game_id = ? WHERE match_id = ?",
                        (map_id, result.map_game_id, match_id),
                    )
                    conn.commit()
            except Exception as col_err:
                log(f"    (map ID not recorded on match {match_id}: {col_err} -- run migrations)")

            # What kind of match this was (schema v6). Kept separate from the block above so a
            # database that hasn't migrated yet still records the map. Without this a ranked pug
            # and a competition custom lobby are indistinguishable once stored, and pooling them
            # corrupts every team-level number.
            try:
                from analysis.match_type import match_type_name
                name = match_type_name(result.match_type)
                if name:
                    with repo.db.get_connection() as conn:
                        conn.execute("UPDATE matches SET match_type = ? WHERE match_id = ?",
                                     (name, match_id))
                        conn.commit()
                    log(f"    Match type: {name}")
            except Exception as mt_err:
                log(f"    (match type not recorded on match {match_id}: {mt_err} -- run migrations)")

            total_stats_saved = 0
            total_events_saved = 0

            for round_obj in result.rounds:
                round_obj.match_id = match_id

                from analysis.team_usage import reinforcements_used
                reinf = reinforcements_used(round_obj.side, getattr(round_obj, "positions", None))
                resources = RoundResources(
                    resource_id=None,
                    round_id=0,
                    side=round_obj.side,
                    team_drones_start=10,
                    # The replay shows drones being sent out, not destroyed; drone use is worked out from
                    # the positions record instead (analysis/team_usage.py).
                    team_drones_lost=0,
                    team_reinforcements_start=10,
                    team_reinforcements_used=reinf.used if reinf else 0,
                )
                round_id = repo.insert_round(round_obj, match_id)
                repo.insert_round_resources(resources, round_id)

                stats_saved = save_raw_player_stats(repo, round_id, round_obj, log)
                total_stats_saved += stats_saved

                if round_obj.round_events is not None:
                    try:
                        events_json = json.dumps(round_obj.round_events.to_dict())
                        metric_name = f"round_{round_obj.round_number}_events"
                        with repo.db.get_connection() as conn:
                            conn.execute(
                                """INSERT OR REPLACE INTO derived_metrics
                                   (match_id, metric_name, metric_value, is_ai_generated)
                                   VALUES (?, ?, 0, 0)""",
                                (match_id, metric_name),
                            )
                            conn.execute(
                                """UPDATE derived_metrics
                                   SET metric_text = ?
                                   WHERE match_id = ? AND metric_name = ?""",
                                (events_json, match_id, metric_name),
                            )
                            conn.commit()
                        total_events_saved += 1
                    except Exception as ev_err:
                        log(f"    Could not save events for R{round_obj.round_number}: {ev_err}")
                if getattr(round_obj, "positions", None):
                    try:
                        save_round_positions(repo.db, match_id, round_obj.round_number, round_obj.positions)
                    except Exception as pos_err:
                        log(f"    Could not save positions for R{round_obj.round_number}: {pos_err}")
                if getattr(round_obj, "shots", None):
                    try:
                        save_round_shots(repo.db, match_id, round_obj.round_number, round_obj.shots)
                    except Exception as sh_err:
                        log(f"    Could not save shots for R{round_obj.round_number}: {sh_err}")
                if getattr(round_obj, "bans", None) is not None:
                    try:
                        save_round_bans(repo.db, match_id, round_obj.round_number, round_obj.bans)
                    except Exception as ban_err:
                        log(f"    Could not save bans for R{round_obj.round_number}: {ban_err}")

            # Per-round wall-clock starts, so the game VOD can be cued to each round/death later
            # (analysis/vod_index.py). One metric per match: {round_number: local-ISO}.
            round_times = {
                int(ro.round_number): getattr(ro, "timestamp", None)
                for ro in result.rounds if getattr(ro, "timestamp", None)
            }
            if round_times:
                try:
                    with repo.db.get_connection() as conn:
                        conn.execute(
                            "DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = 'round_times'",
                            (match_id,),
                        )
                        conn.execute(
                            """INSERT INTO derived_metrics
                               (match_id, metric_name, metric_value, is_ai_generated, metric_text)
                               VALUES (?, 'round_times', 0, 0, ?)""",
                            (match_id, json.dumps(round_times)),
                        )
                        conn.commit()
                except Exception as rt_err:
                    log(f"    Could not save round times: {rt_err}")

            log(
                f"  ✓ Created match {match_id}: {map_name} "
                f"({len(result.rounds)} rounds, "
                f"{total_stats_saved} player stat rows, "
                f"{total_events_saved} kill feed sets)"
            )

        except Exception as e:
            log(f"  ✗ Failed to create match record: {e}")


def save_round_positions(db, match_id: int, round_number: int, positions: dict) -> None:
    """One round's player paths, compressed, as derived metric round_<n>_positions (about 25 KB a round)."""
    from integration.positions import encode
    positions = dict(positions)
    sens = positions.pop("sens", None)                         # its own small row: read for whole seasons at a time
    if sens is not None:
        save_round_sens(db, match_id, round_number, sens)
    name = f"round_{int(round_number)}_positions"
    with db.get_connection() as conn:
        conn.execute("DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = ?", (match_id, name))
        conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, metric_text) "
                     "VALUES (?, ?, 0, 0, ?)", (match_id, name, encode(positions)))
        conn.commit()


def add_round_times(db, match_id: int, times: dict) -> int:
    """Adds round start times ({round number: local-ISO}, as the importer saves them) to the match's `round_times`,
    keeping every time it already holds. Returns how many it added."""
    new = {int(k): v for k, v in (times or {}).items() if v}
    if not new:
        return 0
    with db.get_connection() as conn:
        row = conn.execute("SELECT metric_text FROM derived_metrics WHERE match_id = ? AND metric_name = 'round_times' "
                           "ORDER BY metric_id DESC LIMIT 1", (match_id,)).fetchone()
        try:
            have = {int(k): v for k, v in json.loads(row[0]).items()} if row and row[0] else {}
        except (ValueError, TypeError, AttributeError):
            have = {}
        added = {k: v for k, v in new.items() if k not in have}
        if not added:
            return 0
        merged = dict(sorted({**have, **added}.items()))
        conn.execute("DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = 'round_times'", (match_id,))
        conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, metric_text) "
                     "VALUES (?, 'round_times', 0, 0, ?)", (match_id, json.dumps({str(k): v for k, v in merged.items()})))
        conn.commit()
    return len(added)


def save_round_bans(db, match_id: int, round_number: int, bans: list) -> None:
    """The round's operator ban list (integration/bans.py) as derived metric round_<n>_bans. An empty list is stored:
    it says the round was read and had no bans, which a missing row does not."""
    name = f"round_{int(round_number)}_bans"
    with db.get_connection() as conn:
        conn.execute("DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = ?", (match_id, name))
        conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, metric_text) "
                     "VALUES (?, ?, 0, 0, ?)", (match_id, name, json.dumps(bans, ensure_ascii=False)))
        conn.commit()


def load_bans(db, match_ids: Optional[list] = None) -> dict[int, dict[int, list]]:
    """{match id: {round number: ban list}} for every match that has them (or just `match_ids`)."""
    out: dict[int, dict[int, list]] = {}
    with db.get_connection() as conn:
        rows = conn.execute("SELECT match_id, metric_name, metric_text FROM derived_metrics "
                            "WHERE metric_name LIKE 'round_%_bans' AND metric_text IS NOT NULL").fetchall()
    keep = set(match_ids) if match_ids is not None else None
    for mid, name, text in rows:
        if keep is not None and int(mid) not in keep:
            continue
        try:
            out.setdefault(int(mid), {})[int(str(name).split("_")[1])] = json.loads(text)
        except (ValueError, IndexError):
            continue
    return out


def save_round_sens(db, match_id: int, round_number: int, sens: dict) -> None:
    """{player: sensitivity} in one round (integration/aim.py), as derived metric round_<n>_sens."""
    name = f"round_{int(round_number)}_sens"
    with db.get_connection() as conn:
        conn.execute("DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = ?", (match_id, name))
        conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, metric_text) "
                     "VALUES (?, ?, 0, 0, ?)", (match_id, name, json.dumps(sens, separators=(",", ":"))))
        conn.commit()


def load_sens(db) -> dict[int, dict[int, dict]]:
    """{match id: {round number: {player: sensitivity}}} for every match that has it."""
    out: dict[int, dict[int, dict]] = {}
    with db.get_connection() as conn:
        rows = conn.execute("SELECT match_id, metric_name, metric_text FROM derived_metrics "
                            "WHERE metric_name LIKE 'round_%_sens' AND metric_text IS NOT NULL").fetchall()
    for mid, name, text in rows:
        out.setdefault(int(mid), {})[int(str(name).split("_")[1])] = json.loads(text)
    return out


def load_round_positions(db, match_id: int) -> dict[int, dict]:
    """{round number: positions} for one match (rounds stored before positions existed are simply absent). An older
    version of a map comes out in the newest version's coordinates (integration/map_frames.py)."""
    from integration.map_frames import to_current
    from integration.positions import decode_blob
    out: dict[int, dict] = {}
    with db.get_connection() as conn:
        rows = conn.execute("SELECT metric_name, metric_text FROM derived_metrics WHERE match_id = ? "
                            "AND metric_name LIKE 'round_%_positions' AND metric_text IS NOT NULL", (match_id,)).fetchall()
        world = conn.execute("SELECT map_game_id FROM matches WHERE match_id = ?", (match_id,)).fetchone() if rows else None
    for name, text in rows:
        try:
            pos = to_current(decode_blob(text), world[0] if world else None)
            if pos:
                out[int(str(name).split("_")[1])] = pos
        except (ValueError, IndexError):
            continue
    return out


def save_round_shots(db, match_id: int, round_number: int, shots: dict) -> None:
    """One round's shots/reloads, compressed, as derived metric round_<n>_shots.

    Its own metric rather than a key in the positions blob: the ammo stream decodes on rounds whose
    movement stream doesn't, and most stored rounds have no positions at all, so riding along would
    silently throw most of the shot history away."""
    from integration.positions import encode
    name = f"round_{int(round_number)}_shots"
    with db.get_connection() as conn:
        conn.execute("DELETE FROM derived_metrics WHERE match_id = ? AND metric_name = ?", (match_id, name))
        conn.execute("INSERT INTO derived_metrics (match_id, metric_name, metric_value, is_ai_generated, metric_text) "
                     "VALUES (?, ?, 0, 0, ?)", (match_id, name, encode(shots)))
        conn.commit()


def load_round_shots(db, match_id: int) -> dict[int, dict]:
    """{round number: shots} for one match. A round that was never decoded is simply absent, which
    means NOT MEASURED -- never read it as "nobody fired"."""
    from integration.positions import decode_blob
    out: dict[int, dict] = {}
    with db.get_connection() as conn:
        rows = conn.execute("SELECT metric_name, metric_text FROM derived_metrics WHERE match_id = ? "
                            "AND metric_name LIKE 'round_%_shots' AND metric_text IS NOT NULL",
                            (match_id,)).fetchall()
    for name, text in rows:
        try:
            blob = decode_blob(text)
            if blob:
                out[int(str(name).split("_")[1])] = blob
        except (ValueError, IndexError):
            continue
    return out


def load_round_times(db) -> dict[int, dict[int, str]]:
    """{match id: {round number: local-ISO start}} for every match whose round times are stored."""
    out: dict[int, dict[int, str]] = {}
    with db.get_connection() as conn:
        rows = conn.execute("SELECT match_id, metric_text FROM derived_metrics WHERE metric_name = 'round_times' "
                            "AND metric_text IS NOT NULL ORDER BY metric_id").fetchall()
    for mid, text in rows:
        try:
            out[mid] = {int(k): v for k, v in json.loads(text).items() if v}
        except (TypeError, ValueError, AttributeError):
            continue
    return out


def load_all_shots(db) -> dict[int, dict[int, dict]]:
    """{match id: {round number: shots}} for every stored match, in one read. As load_round_shots: a missing round was
    never decoded."""
    from integration.positions import decode_blob
    out: dict[int, dict[int, dict]] = {}
    with db.get_connection() as conn:
        rows = conn.execute("SELECT match_id, metric_name, metric_text FROM derived_metrics "
                            "WHERE metric_name LIKE 'round_%_shots' AND metric_text IS NOT NULL").fetchall()
    for mid, name, text in rows:
        try:
            blob = decode_blob(text)
            if blob:
                out.setdefault(mid, {})[int(str(name).split("_")[1])] = blob
        except (ValueError, IndexError):
            continue
    return out


def save_raw_player_stats(
    repo: "Repository",
    round_id: int,
    round_obj: "Round",
    log: Optional[Callable[[str], None]] = None,
) -> int:
    """
    Converts raw_player_stats dicts from the replay into PlayerRoundStats
    records in the database. Returns the number of rows saved.

    For players on our team: match against team_players by Ubisoft username
    OR any known alias (case-insensitive — see database/repositories.py
    resolve_player_by_username() and the Settings > Players "aliases" field,
    Milestone 6). If no match found, still save using username as name,
    creating a new (non-team) "ghost" player — use Settings > Players to
    merge that ghost into the correct team player once you notice it, which
    also remembers the username as an alias so it matches automatically
    next time.
    For opponent players: always saved as non-team-member guests.
    Stats available from replay: kills, deaths, assists, operator name,
    and who planted (or tried to).
    Everything else (engagements, gadget, ability) defaults to 0/None —
    identically on the client and the server, since neither has a manual
    "Match View" entry step to fill those in from replay data alone.
    """
    log = log or _noop_log

    if not round_obj.raw_player_stats:
        return 0

    saved = 0
    from analysis.metrics_engine import plants_by_player
    ev = getattr(round_obj, "round_events", None)
    plants = plants_by_player({"objective_attempts": ev.objective_attempts} if ev is not None else None)

    for raw in round_obj.raw_player_stats:
        username = raw.get("username", "")
        op_name = raw.get("operator", "")
        kills = int(raw.get("kills", 0))
        deaths = int(raw.get("deaths", 0))
        assists = int(raw.get("assists", 0))
        is_our_team = bool(raw.get("is_our_team", False))

        player = repo.resolve_player_by_username(username) if username else None

        if player is None and username:
            from models.player import Player

            new_player = Player(player_id=None, name=username, is_team_member=False)
            try:
                player_id = repo.insert_player(new_player)
                player = Player(player_id=player_id, name=username, is_team_member=False)
            except Exception as e:
                log(f"    Could not create player '{username}': {e}")
                continue

        if player is None or player.player_id is None:
            log("    Skipping stat row — no username in replay data")
            continue

        operator = None
        if raw.get("operator_db_id"):
            operator = repo.get_operator_by_id(int(raw["operator_db_id"]))
        if operator is None and op_name:
            operator = repo.get_operator_by_name(op_name)
            if operator is None:
                operator = repo.get_operator_by_name_fuzzy(op_name)

        if operator is None:
            log(f"    Operator '{op_name}' not found in DB — skipping player '{username}'")
            continue

        from models.player_round_stats import PlayerRoundStats

        stat = PlayerRoundStats(
            stat_id=None,
            round_id=round_id,
            player_id=player.player_id,
            player=player,
            operator=operator,
            kills=kills,
            deaths=deaths,
            assists=assists,
            # Replays don't record gunfights directly. Approximated from what
            # they do record -- each kill a gunfight won, each death one
            # lost -- instead of the 0/0 this used to hardcode, which every
            # AI report then read as "0% engagement win rate" for everyone.
            engagements_taken=kills + deaths,
            engagements_won=kills,
            # Measured from the replay when it could be read (gadget_start/used
            # are then set for everyone in the round, 0 for operators with no
            # countable gadget); otherwise the catalog's count and "unknown".
            ability_start=int(raw["gadget_start"]) if "gadget_start" in raw else operator.ability_max_count,
            ability_used=int(raw.get("gadget_used", 0) or 0),
            secondary_gadget=None,
            secondary_start=0,
            secondary_used=0,
            plant_attempted=username.strip().lower() in plants,
            plant_successful=plants.get(username.strip().lower(), False),
        )

        try:
            repo.insert_player_round_stats(stat, round_id, player.player_id)
            saved += 1
        except Exception as e:
            log(f"    Could not save stats for '{username}': {e}")

    return saved


def _existing_match_id(repo: "Repository", result: "ImportResult") -> Optional[int]:
    """A match already stored for the same replay: same first-round start
    time (to the second) and, when both sides know it, the same map ID. The
    start time comes from the replay itself, so a re-import, a re-upload, or
    a restarted session produce the identical value."""
    if not result.played_at:
        return None
    try:
        stamp = _played_at(result.played_at).isoformat()
        with repo.db.get_connection() as conn:
            row = conn.execute(
                """SELECT match_id FROM matches
                   WHERE datetime = ?
                     AND (? IS NULL OR map_game_id IS NULL OR map_game_id = ?)
                   ORDER BY match_id LIMIT 1""",
                (stamp, result.map_game_id, result.map_game_id),
            ).fetchone()
        return int(row[0]) if row else None
    except Exception:
        return None


def _now():
    from datetime import datetime

    return datetime.now()


def _played_at(stamp: Optional[str]):
    """The replay's own timestamp as local time (matching what _now() has
    always produced), falling back to import time.

    The replay's JSON timestamp carries a "Z" (UTC) suffix it hasn't
    earned -- r6-dissect's own parser (header.go) reads the game's local
    clock with a timezone-less layout, which Go labels UTC by default
    without converting anything. The digits themselves are already local
    wall-clock time, so they're taken as-is; treating them as real UTC
    (converting to local a second time, as an earlier version of this
    function did) shifted every match's recorded time by this machine's
    UTC offset. See analysis/timeline_aligner.py's _extract_timestamps for
    the same fix, needed there for voice alignment."""
    from datetime import datetime

    if stamp:
        try:
            return datetime.fromisoformat(stamp.rstrip("Z"))
        except ValueError:
            pass
    return _now()


def _match_result(score_us: Optional[int], score_them: Optional[int]) -> Optional[str]:
    """Win/loss from the last round's score; None when unknown or level.
    A match abandoned partway still gets whichever side was ahead at the
    time -- the replays alone can't tell a finished match from one cut
    short."""
    if score_us is None or score_them is None or score_us == score_them:
        return None
    return "win" if score_us > score_them else "loss"
