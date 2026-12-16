# R6Analyzer roadmap

**Read this at the start of every session.** Work the first unfinished step. Tick boxes as steps finish.
**Never delete or rewrite a step without Elijah's OK. Add a note under it instead.**

Status boxes: `[ ]` not started, `[~]` in progress, `[x]` done (add the date and commit).

**Rule for every step:** work on a new branch, and push when it passes. The C: drive is still under watch, so
push often.

Agreed 2026-12-15, from that day's check of the main code against the December 12 database backups
(`D:\R6_Archive\server_db_backup_2026-12-12` and `D:\R6_Archive\client_matches_2026-12-12.db`).

---

## [x] Step 1. Fix the wrong numbers (2026-12-15, 3ce53f4)

Covers:
- [x] Man-advantage conversion: shows about 5%, really about 71% (average per match).
- [x] Clutch rate: shows about 45%, really about 20% (average per match).
- [x] The importer saves every plant as "no".
- [x] Drone use and reinforcement use are never filled in.
- [x] The debrief's man-advantage section uses only 38 of 461 rounds.

**Done when:** all five are fixed, and each fix has a regression test against the December 12 backups.

Notes:
- 2026-12-15: fixed on branch `roadmap/step-1-fix-wrong-numbers`. Sides now come from the replay itself
  (`analysis/round_sides.py`). Tests: `tests/test_headline_numbers.py` (made-up rounds) and
  `tests/test_backups_2026_12_12.py` (the real backups; skips on any PC without them).
- Results on the server backup: man-advantage 72% a match, clutches 21% a match (39 of 259), drone use 66%,
  reinforcement use 67%, plants saved for the right player. The debrief section reads 429 of 463 rounds. The
  other 34 can't be read: 21 are 2v2 or 3v3 customs, 6 are cut-off replays, 7 have no kills recorded or an
  unclear line-up.
- "Drone efficiency" is now "drones used": the replay shows drones sent out, not drones destroyed.
- Found, not fixed: "engagement win rate" adds up all ten players, so it sits near 50% for every match. The
  per-player version inside TPS is just kills / (kills + deaths). Both fit with step 3.
- Still to do before this is live: merge to main, then rebuild the stick and the server. Saved debriefs keep
  their old text until they are regenerated.

## [~] Step 2. Verify against the stats.cc overlay

Covers: kills, damage and who killed who, compared with what the stats.cc overlay saved, on 3 or 4 of
Elijah's matches.

**Done when:** 3 or 4 matches have been compared, and the agreement on kills, damage and who killed who is
written down here, with any mismatch explained or fixed.

Notes:
- 2026-12-15: needs Elijah to play real matches with the overlay on and keep the replays. The overlay's saved
  file holds one match so far, against AI, with no replay. Only read the file stats.cc saves
  (`%APPDATA%\stats.cc\siege.db`); never copy how it hooks into the game (ban risk).
- 2026-12-15 (later): 2 real matches compared, Yacht (quick match, hostage, 5 rounds) and Villa (ranked, 6
  rounds). 1 or 2 more to go. Copies are in `D:\R6_Archive\replays\2026-12-15_statscc_check`. The overlay also
  saves one file per match in `%APPDATA%\stats.cc\matches`, and that holds more than siege.db, which missed the
  quick match.
  - Who killed who: 78 of 78 kills agree on killer, victim and time.
  - Kill totals: 2 of those 78 are credited to a different player on the overlay's scoreboard. It counts the kill
    for whoever downed the player, the replay's feed for whoever finished them. Explained, not changed.
  - Headshots: 76 of 78 kills agree; the overlay marks 2 more as headshots. Not explained yet.
  - Operators: the replay's roleName agrees 106 of 106 times. The other field, the pick before a swap in prep,
    agrees 100 times. Main stats already used roleName; gadget, wall and plant labels and the solo page did
    not. Fixed.
  - Damage: 26% was credited to the wrong player or missed; now about 10%. Fixed in `integration/damage.py`.
    Single rounds can still be off when two people shoot the same target. Stored matches keep the old numbers
    until they are re-read (`scripts/backfill_fire.py`).
  - The overlay counts 20 more damage a kill than we do, because it includes the health a downed player has.
  - Yacht's new map ID and the quick match hostage mode were unknown to us. Added.
- The player report from 2026-12-14 (damage and hits per gun) was built on the old damage numbers, so re-run it
  after the re-read.

## [ ] Step 3. Replace TPS with a real rating

Covers: a rating that counts entries, trades, clutches, plants and utility. Old scores are marked as the old
formula.

**Done when:** the leaderboard, player detail, reports and debriefs use the new rating, and any old score still
shown is labelled as the old formula.

Notes:
- 2026-12-15: TPS is nearly a copy of K/D (correlation 0.965 over 401 player-matches).

## [ ] Step 4. One stats page with filters

Covers: filters for map, site, side, operator, date, and scrim or solo, plus entry kills, trades, clutches,
headshot % and win rate per site.

**Done when:** one page shows all of those stats, and every filter changes every number on it.

Notes:

## [ ] Step 5. Put it on the map

Covers: link the round replay page; add death and position heatmaps on floor plans.

**Done when:** the replay page opens from the app and the dashboard, and death and position heatmaps draw on
the floor plans.

Notes:
- 2026-12-15: the server already has a working `/replay` page, but nothing links to it.

## [ ] Step 6. Bans and map veto in opponent scouting

Covers: first check whether replays record bans and map veto. If they do, add them to opponent scouting.

**Done when:** the check's answer is written here, and whatever the replays do record shows in opponent
scouting.

Notes:
- 2026-12-15: the stats.cc overlay saves operator bans by round, so its files can check whatever we find in the
  replays.

## [ ] Step 7. Build on what only we have

Covers: voice comms, jumping to a moment in Elijah's own recording, and shot, damage and gun tracking, all tied
into the stats page.

**Done when:** the stats page shows comms and shot, damage and gun numbers, and a stat can be opened at its
moment in the recording.

Notes:
