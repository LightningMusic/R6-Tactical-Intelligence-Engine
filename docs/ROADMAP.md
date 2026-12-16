# R6Analyzer roadmap

**Read this at the start of every session.** Work the first unfinished step. Tick boxes as steps finish.
**Never delete or rewrite a step without Elijah's OK. Add a note under it instead.**

Status boxes: `[ ]` not started, `[~]` in progress, `[x]` done (add the date and commit).

**Rule for every step:** work on a new branch, and push when it passes. The C: drive is still under watch, so
push often.

Agreed 2026-12-15, from that day's check of the main code against the December 12 database backups
(`D:\R6_Archive\server_db_backup_2026-12-12` and `D:\R6_Archive\client_matches_2026-12-12.db`).

---

## [ ] Step 1. Fix the wrong numbers

Covers:
- [ ] Man-advantage conversion: shows about 5%, really about 71% (average per match).
- [ ] Clutch rate: shows about 45%, really about 20% (average per match).
- [ ] The importer saves every plant as "no".
- [ ] Drone use and reinforcement use are never filled in.
- [ ] The debrief's man-advantage section uses only 38 of 461 rounds.

**Done when:** all five are fixed, and each fix has a regression test against the December 12 backups.

Notes:

## [ ] Step 2. Verify against the stats.cc overlay

Covers: kills, damage and who killed who, compared with what the stats.cc overlay saved, on 3 or 4 of
Elijah's matches.

**Done when:** 3 or 4 matches have been compared, and the agreement on kills, damage and who killed who is
written down here, with any mismatch explained or fixed.

Notes:
- 2026-12-15: needs Elijah to play real matches with the overlay on and keep the replays. The overlay's saved
  file holds one match so far, against AI, with no replay. Only read the file stats.cc saves
  (`%APPDATA%\stats.cc\siege.db`); never copy how it hooks into the game (ban risk).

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

## [ ] Step 7. Build on what only we have

Covers: voice comms, jumping to a moment in Elijah's own recording, and shot, damage and gun tracking, all tied
into the stats page.

**Done when:** the stats page shows comms and shot, damage and gun numbers, and a stat can be opened at its
moment in the recording.

Notes:
