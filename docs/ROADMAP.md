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

## [x] Step 2. Verify against the stats.cc overlay (2026-12-17)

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
- 2026-12-17: 11 real matches compared (67 rounds: the 2 above, 3 from December 16, 6 from that night), on branch
  `roadmap/step-2-finish`. Replays and overlay files are in `D:\R6_Archive\replays`; `tests/test_statscc_check.py` reads
  four of them, or all eleven with `R6_ALL_STATSCC=1`.
  - Who killed who: 457 kills agree. The only 3 differences are the very last death of a round, which the overlay
    missed twice and the replay once. Explained: either can stop writing just before it.
  - Operators: 648 of 648 for players in the round. The overlay also keeps listing players who have left.
  - Headshots: 450 of 457 agree. In 3 the replay says headshot and the last hit was the neck (the overlay itself counts
    most neck kills). In 4 only the overlay says headshot, though the last hit was the body. Not explained; the replay's
    flag is kept.
  - Health lost: what the replay records is within 3% of the overlay.
  - Damage credited to the wrong player: 7% in a round, 5% over a match (10% and 6% before today). Fixed in
    `integration/damage.py`: when two people shoot the same target, the hit now goes to the shot closest to it, not to
    whoever fired most that second. What is left is mostly two people shooting the same target at once, and gadgets.
  - Found and fixed (`integration/feed_names.py`): some players have one name in the line-up and another in the kill
    feed, so they showed 0 kills and 0 deaths and their kills belonged to nobody. It touches 33 of the 1,267 stored
    rounds, in 15 matches. A few can't be told apart and stay as they are.
- Still to do before this is live: merge to main, rebuild the stick and the server, and re-read the stored matches
  (`scripts/reread_replays.py`). The player report above should wait for that re-read.
- 2026-12-17 (later): merged to main, the stick rebuilt, and its database re-read: 1,259 of 1,281 rounds in 216 of 226
  matches. 31 players with two names (30 rounds, 14 matches) got their kills and deaths back, and the damage credit moved
  in 1,934 of 11,983 player-rounds. Before and after are in `D:\R6_Archive\reread_2026-12-17`; the old one is also on
  the stick as `matches.db.bak-reread-20261217`. Still to do: the server (rebuild and re-read), and the player report.
- 2026-12-18 (server updated): the server has this code, and its copy was re-read: 455 rounds in 77 matches, 19
  players got their kills and deaths back. Before and after are in `D:\R6_Archive\server_update_2026-12-18`; the
  server keeps the old one as `matches.db.bak-update-20261218`. Still to do: the player report.

## [x] Step 3. Replace TPS with a real rating (2026-12-16)

Covers: a rating that counts entries, trades, clutches, plants and utility. Old scores are marked as the old
formula.

**Done when:** the leaderboard, player detail, reports and debriefs use the new rating, and any old score still
shown is labelled as the old formula.

Notes:
- 2026-12-15: TPS is nearly a copy of K/D (correlation 0.965 over 401 player-matches).
- 2026-12-16: built in `analysis/rating.py` on branch `roadmap/step-3-rating`. Each kill, death, trade, clutch and
  plant is worth how much it moved the team's chance of winning the round, by how many players were alive on each
  side. The chances are counted from over 700 real rounds in the December 12 client backup; the server backup gives
  nearly the same ones. 1.00 is the average player on that side; a typical match is 0.70 to 1.30.
  - Fixed values per kind of kill were tried first. They rebuild K/D, because an opening kill is worth barely more
    than any other kill on average (17 points of win chance against 16). The situation is what matters.
  - Correlation with K/D over 1,294 player-matches: 0.72. TPS on the same ones: 0.98.
  - Three numbers are choices, not measurements: an assist is a quarter of a kill, an avenged death costs half, and
    utility counts at about half of what the rounds suggest (players who live longer get to use more).
  - It cannot see droning, callouts, angles or what a gadget achieved, so it underrates support play. The app says so.
    Nobody loses points for not trading a teammate.
- It shows on the leaderboard, player detail, exported reports, debrief text and new coaching notes. A coaching note
  already written on TPS, or a saved debrief that quotes one, now says "TPS (old formula)".
- Also fixed: trades were counted twice. The saved flag marks both kills of a trade, so 12.4% of deaths looked
  traded when 6.5% were. KOST, the debrief's trade lines, the film room and the solo page now count them once.
- "Not rated" means fewer than 3 of the match's rounds can be followed kill by kill. In the client database 124
  team rounds have no kill times; re-reading their replays should fix those.
- "Engagement win rate" (see step 1) is still shown as it was; it no longer feeds any score.
- Still to do before this is live: rebuild the stick and the server.
- 2026-12-16 (later): merged to main. The stick's database was re-read from the archived replays
  (`scripts/reread_replays.py`): 1,203 rounds, and 1,183 kill feeds now have times (926 before). That also covers the
  damage re-read step 2 asked for on the stick; the server's copy has not been re-read. The old database is kept as
  `matches.db.bak-reread-20261216` next to it and in `D:\R6_Archive\reread_2026-12-16`.
- The same re-read brought back positions. A game update changed the bytes that link an attacker to their body, so
  whole attacking teams were missing (120 rounds before, 3 now). Replays from before September 2026 use an older
  layout that still leaves some names guessed.
- 2026-12-16 (stick rebuilt): the app on the stick now has steps 1 to 3 and the position fix. The server does not yet.
- Correction: the leaderboard and player detail are in `gui/dashboard_view.py`, and that tab was removed from the app
  on 2026-10-26 at Elijah's request, so no screen shows them. In the app the rating is in exported reports and, as raw
  text, in Analysis > Metrics. The stats page in step 4 is where it should get a proper home.
- 2026-12-16 (server updated): the server now has steps 1 to 3 and the position fix, and 455 of its 463 rounds were
  re-read. Its positions and kill times were already complete, so the gain there is the corrected damage and hits.
  Debriefs already saved on the server keep their old text until they are regenerated.

## [x] Step 4. One stats page with filters (2026-12-17)

Covers: filters for map, site, side, operator, date, and scrim or solo, plus entry kills, trades, clutches,
headshot % and win rate per site.

**Done when:** one page shows all of those stats, and every filter changes every number on it.

Notes:
- 2026-12-17: a new Stats tab, on branch `roadmap/step-4-stats-page` (`analysis/stats_page.py`, `gui/stats_view.py`). Filters:
  player, games, map, site, side, operator and dates. It shows rounds won, rating, kills and deaths, opening fights,
  trades, clutches and headshots, per player and per site. Reading every match takes about 5 seconds once; a filter
  takes about 10 ms.
- `tests/test_stats_page.py` has a case per filter in which every number has to change, and counts the December 12
  backup again with separate code: rounds, wins, kills, deaths and headshots agree exactly.
- Scrim or solo comes from the game type in the replay, not from how many of us played: 27 ranked and unranked games
  with 3 or more of us would have passed for scrims. 106 stored matches had no type; `scripts/reread_replays.py --types-only` reads it
  from the archive. 10 have no replay and only count under "All games".
- Found on the way:
  - The saved side is wrong in 12 of 1,281 rounds (11 matches), where the teams swap and in cut-off recordings. The result is
    right. The page takes the side from the ten operators instead. The importer still saves the wrong side, so debriefs
    and the Rounds tab still show it. Not fixed there yet.
  - In 4 custom games the roster was split over both teams. The page gives everyone their own team's side and result,
    so those rounds count once for each team.
  - Matches 26 and 211 are the same game, stored twice. The page counts it once; the copy is still in the database.
- `competition_matches` in `analysis/dashboard_stats.py` still guesses from how many of us played when a type is
  missing. After the types are filled in, that only touches the 10 matches without a replay.
- 2026-12-17 (later): merged to main, the stick rebuilt, and the 106 game types saved in its database (nothing else in it
  changed; the old one is beside it as `matches.db.bak-types-20261217`). Still to do: the server, once, with steps 2 and 4.
- 2026-12-18 (server updated): the server has this code, and its 77 matches without a game type got one.

## [x] Step 5. Put it on the map (2026-12-17)

Covers: link the round replay page; add death and position heatmaps on floor plans.

**Done when:** the replay page opens from the app and the dashboard, and death and position heatmaps draw on
the floor plans.

Notes:
- 2026-12-15: the server already has a working `/replay` page, but nothing links to it.
- 2026-12-17: built on branch `roadmap/step-5-heatmaps`.
  - The replay opens from the app: Analysis > Rounds > Watch round replay (or double-click a round), and from a dot on
    the new map. The app writes the replay page with the match inside it, so it works offline and for solo games too.
  - From the dashboard: both dashboards link `/replay`, and a match's page links its own rounds. That part is live only
    once the server is updated.
  - Heatmaps: a Map section in the Stats tab follows the filters (player, games, site, side, operator, dates) on the map
    chosen: where we died, where we got kills, or where we spent the round, by floor and by phase. Hover a death or kill
    to see whose it was; double-click it to watch that round from 5 seconds before.
  - Floor plans: the 8 lined up on the server (Chalet B/1F/2F, Border 1F/2F, Coastline 1F/2F, Kanal 2F). The replay draws
    them too. Other maps are drawn over everywhere anyone walked, which shows the rooms. Kanal's other plans were saved
    under floor names the server no longer uses, so they don't load; lining up more maps is work on `/rooms`.
  - Checked: of the deaths and kills the Stats numbers count in rounds that have movement, the map places at least 97 in
    100 on Chalet and Border and never more (it follows the scoreboard when the movement disagrees).
- 2026-12-17: merged into main and on the R6_PROJ stick (app rebuilt, all 3,181 files checked), with the 8 floor plans
  in its data\floor_plans. The server is not updated yet, so the dashboard links wait for that.
- 2026-12-18 (server updated): the server has this code; both dashboards link the round replay, and the replay draws
  the floor plans.

## [x] Step 6. Bans and map veto in opponent scouting (2026-12-18)

Covers: first check whether replays record bans and map veto. If they do, add them to opponent scouting.

**Done when:** the check's answer is written here, and whatever the replays do record shows in opponent
scouting.

Notes:
- 2026-12-15: the stats.cc overlay saves operator bans by round, so its files can check whatever we find in the
  replays.
- 2026-12-18, the answer: **operator bans are in the replay; the map vote is not.**
  - Bans: not in the header and not read by r6-dissect, but every round repeats its ban list as small records in the
    replay body (operator picture, banned side, banning team). Read by `integration/bans.py`. Checked against the
    stats.cc overlay's ban list for the ranked Villa match of 2026-12-15: all 12 bans agree, by round and by team.
    Every archived custom game (31) and ranked or unranked game has them; quick matches have none, as in the game.
  - How they build up: ranked adds one ban a team each round; custom games ban two a team at the start of each half
    and one more after its third round; the list starts again when the sides swap.
  - The map vote happens in the lobby, before the recording starts. The header only names the map that was played, and
    stats.cc doesn't save the vote either. Nothing to show.
- Built on branch `roadmap/step-6-bans`: the importer saves each round's bans, `scripts/reread_replays.py --bans-only`
  fills them in for stored matches (5 minutes for the whole archive), the Stats tab has a Bans table that follows the
  filters (who banned what, in how many games, and the rounds won while it was banned), and the opponent scouting sheet
  (`analysis/opponent_scout.py`) lists their bans and ours.
- Opponent scouting itself is only drawn in the old Dashboard tab, which was taken out of the app on 2026-10-26, and
  every imported opponent is called "Imported", so a sheet per opponent never forms. The Stats tab is where bans show.
- On a copy of the stick's database: 1,260 of 1,281 rounds read. In the 23 scrims the other team banned Mira in 19,
  Ace in 18, Thermite in 15 and Kaid in 11; we banned Mira in 21, Kaid in 16, Ace in 12 and Thermite in 9.
- Still to do before this is live: merge to main, rebuild the stick and run the bans re-read on its database. The
  server stores bans for new uploads once it has this code.
- 2026-12-18 (merged): on main. The stick (rebuild, copy, bans re-read on its database) is on hold until Elijah is
  home and says go. The server hasn't been updated with it yet.
- 2026-12-18 (on the stick): rebuilt and copied to the R6_PROJ stick (3,181 files, all hash-checked); its matches.db
  and settings.json untouched. New imports on the stick save bans. Its stored matches still have none until the
  bans re-read copy (1,260 rows added, nothing else changed) is swapped in. Server still to do.
- 2026-12-18 (live): the stick's matches.db now has the bans (old one beside it as `matches.db.bak-bans-20261218`;
  before/after copies in D:\R6_Archive\stick_bans_2026-12-18). The server runs this code, so new uploads save
  bans. The server's 77 stored matches have none yet; a `--bans-only` re-read of a copy plus the usual row merge
  would add them.
- 2026-12-18 (server backfilled): done. 455 round ban lists (430 with bans) added to the 77 server matches that
  have replays; nothing else changed. The server keeps the old database as `matches.db.bak-bans-20261218`;
  before/after copies in D:\R6_Archive\server_bans_2026-12-18.

## [x] Step 7. Build on what only we have (2026-12-18)

Covers: voice comms, jumping to a moment in Elijah's own recording, and shot, damage and gun tracking, all tied
into the stats page.

**Done when:** the stats page shows comms and shot, damage and gun numbers, and a stat can be opened at its
moment in the recording.

Notes:
- 2026-12-18 (built, on branch `roadmap/step-7-comms-video-guns`):
  - **Found on the way: every recording from 11 to 16 December is black** (sound only). The recording scene held only the
    mic and Discord; the game capture was in a scene nothing records. Fixed: each Start puts the game picture in the
    recorded scene. Needs one real session to confirm. Recordings up to 2 December have the picture.
  - Shots, damage and guns: a Shooting table (shots a round, shots that hit, damage a shot and a round) and a Guns table
    that puts each player's gun next to everyone else who fired the same gun in the same rounds. Read for 1,242 of
    1,260 of Elijah's rounds.
  - Comms: copied from the server (new `comms/export`), placed on the app's own matches (60 of 60). Comms table: lines
    and words a round, share of the talking, enemy callouts, and how often the enemy's opening pick was called first
    (scrims: 5 of 66).
  - Moments: kills, deaths, openings, trades, clutches, enemy callouts and uncalled opening picks, each with Watch
    (opens the recording in the app's own player, 5 s before) and Replay. Checked on video: the stored time of a
    death lands on the second the round clock shows it.
  - Round start times are what place a moment; only 14 of the 84 recorded matches had them. `--times-only` re-read
    fills them (103 matches, 590 rounds, 46 s); new imports save them.
  - Still to do: merge; the server (comms export); the stick (rebuild, and its database's round times); one real
    session to confirm the picture is recorded.
  - Same day: the server runs this branch (the comms export answers through the public address: 60 matches, 22,442
    lines, 7 s), and the app was rebuilt and copied to the stick (3,220 files, all hash-checked; its database
    untouched). Left: merge, the stick database's round times (a checked copy is ready), one real session.
  - 2026-12-18 (live): merged to main; the stick's database has the round times (old one beside it as
    `matches.db.bak-times-20261218`; copies in D:\R6_Archive\stick_times_2026-12-18). The companion stick build is
    fixed (it looked for OBS on F:) and H: was updated. Still to see: one real session recording the game picture.
  - 2026-12-18 (checked over the database, before step 8 goes on): all 1,260 stored round starts in the 216 matches
    with a replay equal the replay header. On video, 67 matches (30% of the database, every recorded match that has
    a picture) were checked by reading the round timer in the frame the app opens for each kill: 495 of 558 kills
    (88.7%) within 1 second of the kill's clock, and 58 of 67 matches entirely within 1 second. The other 9 matches
    sit 1–3 seconds early because of a steady offset in their recordings (20 and 22 October worst); the 5-second
    lead still puts the kill on screen. Details in `docs/RESEARCH_FINDINGS.md`. Not checkable until the next
    session: the fix for the black recordings.

## [x] Step 8. Link every gadget to its operator and owner (2026-12-18)

Agreed 2026-12-18 (first as one three-part step, split into steps 8 to 11 the same evening at Elijah's OK). Steps 8,
9 and 10 build on each other and go in that order; step 11 stands alone and can run any time. Every finding from all
four goes into `docs/RESEARCH_FINDINGS.md` as it is found.

Why: over the 1,239 stored rounds with damage, 88.2% of the health lost is credited to a gun, 3.9% goes to the killer
with no shot behind it, and 7.9% is credited to nobody. Steps 8 to 10 close that, research first.

Covers: every gadget and ability in a round named by type and tied to the player who owns it. Abilities are unique
to one operator, and each operator can only carry certain secondary gadgets, so the operator rules out most wrong
answers. The list of which secondary gadgets each operator can carry (`database/seed_operators.py`) is checked against
the current game first.

**Done when:** no gadget sits on an operator who can't carry it (like the Kanal "Doc" record below), the share of
gadget records with a known type and owner is measured and written here, and a sample is checked against Elijah's
recordings.

Notes:
- 2026-12-18 (started, branch `roadmap/step-8-gadget-owners`; details in `docs/RESEARCH_FINDINGS.md`, Gadgets):
  - Every object has an introduction packet with resource ids that name its type. Over 240 archived rounds, 75
    operator abilities each have their own ids. That covers placed gadgets (Razorbloom, Dread Mine, Shock Wire, Gu,
    Kapkan's trap, Signal Disruptor, Cluster and Exothermic charges and more), drones and cameras. The type comes from
    the gadget itself, not from whoever stood nearest.
  - The Kanal "Doc" record was not a gadget: objects appear in pairs within half a second of every death, next to the
    body (47 of 49 checked), and the old decoder named them after the dead player. They look like the dropped guns.
  - Elijah's barbed-wire idea for that Kanal damage: no wire or any other object was near him, each hit was a single
    drop, and the only gun firing then was his own. The cause is still open.
  - (later the same day, after the step 7 check) Built: `integration/gadget_types.py` names 55 object types (40
    operators' gadgets) that both scans agree on and lists 143 death-drop types; `integration/gadgets.py` types every
    object by its own id, gives a named type to the player on that operator, leaves death drops out, and marks
    anything else "unidentified" with its nearest player as owner instead of guessing from their operator. The
    username lookup now works with `_`, `-` and accents. `tests/test_gadgets.py` (10 tests).
  - Measured on 58 rounds neither scan used: 1,539 placed objects, 659 death drops (the old decoder kept all of them as
    gadgets), 582 gadget records: 249 named (43%), and in all 249 the operator who carries it was in the round. No
    gadget is put on an operator who can't carry it: a named type always goes to its carrier, an unnamed one is never
    named.
  - Checked on Elijah's recordings: 11 of his named placements at the moment each appeared. 6 show that gadget in his
    hands (Rtila claw twice, Shock Drone twice, Talon-8, Welcome Mat), 5 don't show the gadget in that frame (three
    thrown Gu mines, a claw, an RCE drone), none show anything else.
  - Still open (written up in the findings): the secondary gadgets (Barbed Wire, Bulletproof Camera, shields, alarms,
    claymores, C4, breach charges, grenades) are among the 57% unidentified; too few of them have an owner close by to
    name them yet.
  - Still to do before this is live: merge to main, rebuild the stick and the server, and re-read the stored rounds'
    gadget lists (stored matches keep the old list until then). Full test suite: the same 13 known failures as before.
  - 2026-12-19 (live): merged to main. The app was rebuilt and copied to the R6_PROJ stick (3,220 files; the packaged
    app checked for the new decoder), and the server runs it (healthy, public address answering). Stored gadget lists
    re-read with the new `scripts/reread_replays.py --gadgets-only`: on the stick 1,233 rounds (23,620 old records,
    death drops included, became 11,301; 5,219 named), on the server 453 rounds (8,880 became 3,892; 1,868 named).
    Only the positions rows changed on either. Old databases kept as `matches.db.bak-gadgets-20261219` beside each;
    copies in D:\R6_Archive\stick_gadgets_2026-12-19 and D:\R6_Archive\server_gadgets_2026-12-19.
  - Note 2026-12-26 (utility tracking, Elijah's priority): secondary gadgets are now named and owned from each charge's
    own item entity (`integration/secondary_items.py`, ids in `integration/item_ids.py`): 561 of 562 right against
    stats.cc's loadouts on the 18 matches, owners 77 of 78 on its damage hits. Several of this step's "ability" ids were
    really that operator's secondary (Thorn's wire as Razorbloom, Castle's alarm as Armor Panel, Kaid's Nitro as the
    claw); `gadgets.py` now checks the item ids first. Coverage: 87% of defense rounds, 35% of attack. Shown in the Stats
    tab's Utility table. Open: attack coverage, and what each use achieved. RESEARCH_FINDINGS, Gadgets.
  - Note 2026-12-27 (what each use achieved): secondary damage goes to the item that did it, and one test decides gun or
    gadget for every drop (an item takes a drop from a shooter only when the drop isn't tied to a shot in the stream);
    kills by the killer's own item; own-side Nitro/grenades as friendly or self damage; walls and floors each item
    opened, from the destruction stream naming the item. stats.cc's labelled secondary hits 47 → 81 of 88 over the two
    days, bullets unchanged; item kills 18 of 19. Fire record 13; Utility table columns. Open: denial (no ground truth),
    hatch versus wall, attack coverage.
  - Note 2026-12-27 (denial, Elijah's definition): a placed wire, shield or alarm's destruction is decoded (flag bit
    0x800; 6/6 after blasts, 0 of 39 stats.cc wire hits after it) and items carry `t_destroyed` in new imports; mat
    catches checked 44/46. First counts in CHECKLIST_ELIJAH.md with five candidate rounds for him to confirm. Not in the
    app or the stored databases yet: waiting on his answers (turned-back and intel aren't at the bar). RESEARCH_FINDINGS,
    Gadgets, "denial".
  - Note 2026-12-27 later (his answers): rounds 1–3 confirmed; Bank wire was the gas pipe (prop's own 0x0880 on the
    wire's tick); Fortress stays "possible". Thermite charges killed without blowing decoded (second 0x0480 packet;
    281/281 opened without it, 43/43 with it unopened); claw-killed 7, Bandit rounds 21 (batteries not decoded). A walls
    test from walked cells failed the bar (1 in 5 real gun lines read blocked); bullet impacts next. Camera/alarm intel
    only when a teammate called it (needs the comms timeline). Two more questions (D, E) in CHECKLIST_ELIJAH.md. Still
    not in the app.
  - Note 2026-12-27 evening (D, E answered; mechanics now looked up online first): Bandit's battery decoded
    (0x5917D2F8F3, 314/316 owner); Bandit charge kills proven by timing (kill 0.04–0.07 s after a battery switches on, or
    on arming at a live wall): 12; claw credit withdrawn to "possible" (claw within 2 m: 7 killed vs 13 opened); jammer 3
    possible, blast 1, unknown 16. Still not in the app; next: battery into gadget_types + the fire record, then the
    denial measure into Stats with the "possible" tier shown apart.
  - Note 2026-12-29 (correction, his message): the five candidate rounds are NOT confirmed ("rounds 1–3 confirmed"
    above was wrong); kept unconfirmed, with recording file and time each in CHECKLIST_ELIJAH.md. His answer C checked:
    all 6 charges that opened beside his claws had the claw EMP'd (0x08C0, back on ~15 s later) or destroyed (0x04E0)
    first; claw kills only on live claws. Claymores: 19 hit, 18 killed (the Stats tab's 18 is right). For the denial
    measure in Stats: A turned-back = "possible" only, shown apart; B camera/alarm intel only when a teammate called it;
    "hurt" from the stored gadget credit, not distance. RESEARCH_FINDINGS, Gadgets, "denial".
  - Gate 2026-12-29 (his instruction): the denial measure stays OUT of the Stats tab until Elijah has watched the three
    21 Dec recording spots (Nighthaven Labs round 4, Bank round 2, Fortress round 2: "Watch the five denial rounds" in
    CHECKLIST_ELIJAH.md, file and times unchanged) and confirmed them.
  - Note 2026-12-28 (Elijah: "every unique ability should have some kind of unique ID"): the battery is in, and so is
    every ability that is an object in the replay — `integration/ability_ids.py`, generated from the archive item
    table, 39 confirmed ids for 35 operators (15 probable, not read yet); fire record version 14 carries them as
    "abilities"; Stats tab Abilities table + moments (05c45e4). Batteries get their EMP switch-offs ("emp_off": 9 s
    Impact EMP, 15 s Thatcher); cameras out of the destroyed check (their bit repeats). The two "same tick" kills were
    EMPs (one Elijah's): Bandit by timing 14. Montagne's Impact EMP id added. Live on the stick and the server the same
    day (both databases re-read: 17,192 / 6,389 abilities, damage unchanged). Next: check the damaging abilities
    against stats.cc's damage labels, the probable tier, then the denial measure into Stats.
  - Note 2026-12-28 later (the checks): stats.cc's labelled gadget hits put the instigator's own decoded ability by the
    victim (Razorbloom 27/29, gas 20/20, Gu 13/13, Denari 5/5, mat 4/4). Each operator's charge counter and the ability
    objects agree in 90–98% of player-rounds for 24 operators; that test confirmed Gu, Kali's lance and Fenrir's mine,
    withdrew Thorn's second id, and found Kaid's claw written twice (merged: 41% → 90%). Abilities that leave no object
    (Blitz, Finka, Lion, Jackal, Dokkaebi, Deimos, Oryx and 8 more) are counted from the counter: 53 operators in the
    Stats tab (fire record version 15, 9b92e5e). Switched-on abilities (Vigil, Caveira, Nøkk, Solis, Iana, Snake,
    Clash) are read from the meter that drains on their item (fire record version 16, 02e4393): 60 operators read.
    Warden's meter did not drain in 3 rounds (open). Found on the way: the fire backfill had put a second game's
    records on 4 spring matches (147, 154, 174, 179); fixed (e6efbf6). The stick and the server were re-read on v16
    on 2026-12-28; the 31 rounds from other games were skipped. RESEARCH_FINDINGS, Gadgets.
  - Note 2026-12-28 evening (fire record version 17): abilities' damage now goes to the ability object at the victim
    (Razorbloom, gas, Gu, Kapkan's device, Denari, Frost's mat, Aruni, Ash's round, Zofia's lifeline, Flores's drone),
    and Goyo's fire to whoever set his canister off: stats.cc's labelled ability hits 63 → 104 of 145 right (to nobody
    37 → 15), friendly fire 37 → 41 of 73, gun credit unchanged within 1 hit. Flores's drone and Zero's Argus camera
    got their ids (61 operators). The Stats tab's Abilities table shows damage done and kills. Live 2026-12-28 on the
    stick and the server, both re-read (only shot records changed; stick gadget damage 39.6k → 60.4k, server 12.3k →
    20.2k).
  - Note 2026-12-28 night (fire record version 18, 99d0529): a blast leaves a mark in the replay just before the damage
    it causes; with it, a Razorbloom that bloomed (or a grenade / Nitro that went off) in the same instant as someone's
    shot gets the damage: stats.cc's labelled ability hits 104 → 110 of 145, secondaries 81 → 82, gun credit within 1
    hit. Live 2026-12-29 on the stick and the server, both re-read (only shot records changed; stick gadget damage
    60.4k → 61.8k, server 20.2k → 20.7k).
  - Note 2026-12-29 (fire record version 19, 626b760): a Razorbloom, Kaid's claw, Ela's mine, Valkyrie's camera or
    Fenrir's mine that its owner picked up again is now marked (its packets stop beside them as their charge counter
    goes back up: 16 of 20 vs 1 of 81) and is no longer counted as a use in the Stats tab (the re-throw is); about 1 in
    11 Razorblooms and claws. Every gadget also stores when and how its packets ended. Labelled hits unchanged. Live
    2026-12-29 on the stick and the server, both re-read (only shot records changed; 43 damage and 1 kill on the stick,
    8 and 1 on the server, moved from a taken-back gadget to the gun).

## [x] Step 9. Explosions and gadget damage (2026-12-20)

Covers: when each gadget actually goes off, not only when it was placed, trying the newer clock (`damage.late_clock`)
first, and crediting the health it took to its owner: breach charges, cluster charges, frag and impact grenades, C4,
Razorbloom Shells, Gu mines, Kapkan traps, Flores's drones, Goyo, Smoke and the rest. A gadget only gets credit for
damage it can actually do.

**Done when:** the share of damage credited to nobody (7.9% today) and to a killer with no shot behind it (3.9%) are
measured again and written here, with how often the credit is right, checked against recordings and the stats.cc
files.

Notes:
- 2026-12-20 (branch `roadmap/step-9-gadget-damage`; details in `docs/RESEARCH_FINDINGS.md`):
  - When a gadget is used is in the replay after all: each player's gadget-charge counters, timed with the late-stream
    clock, drop at the moment a charge is used (Kaid's claws, Fuze's cluster charges and others line up to the
    second). The old note that this couldn't be timed came from using the wrong clock.
  - The stats.cc overlay's saved database labels every hit with its type (bullet, explosive, barbed wire, laser, gas,
    toxic, fire...), who caused it and the item, so gadget credit can be checked hit by hit: 10 matches with replays,
    161 labelled non-bullet hits lined up with the replay.
  - `integration/gadget_damage.py`: a hit no shot explains goes to the enemy whose damaging trap is at the victim, or
    whose damaging charge was used just before, when the amount fits that gadget. It is stored as each player's
    `gadget_damage` (with a per-gadget breakdown), apart from gun damage, so damage a shot stays a measure of shooting.
  - Against stats.cc: labelled gadget hits credited to the right player 41 → 85 of 161, to nobody 78 → 28; bullet
    credit unchanged (1,061 → 1,062 right). Of the hits it moves from nobody to a player, 80% go to the right one.
    Damage credited to the wrong player over the 11 checked matches: 7.3% → 6.5% (`tests/test_statscc_check.py`).
  - Measured again over the stick's 1,239 stored rounds (a re-read copy): gun 88.2% → 88.2%, gadget 0% → 3.0%, killer
    with no shot behind it 3.9% → 2.7%, nobody 7.9% → 6.2%.
  - Checked on Elijah's recordings: a cluster charge going off fills the frame at the hit credited to Fuze; 5-point
    hits once given to Smoke's gas are wire (gas ticks 15), now labelled so. Most gadget hits don't show in one frame.
  - Still open: gadget damage that lands while someone is shooting the same player stays with the shooter (taking it
    away cost 79 good bullet credits for 9 gadget ones), and when a placed trap goes off isn't read yet (the trap at the
    victim stands in for it). Damage from your own side is step 10.
  - Still to do before this is live: merge to main, rebuild the stick and the server, and re-credit the stored rounds
    (`scripts/backfill_fire.py`, about 45 minutes for the stick's archive). Full test suite: the same 13 known
    failures as before.
  - 2026-12-21 (live): merged to main; the app rebuilt and copied to the R6_PROJ stick (3,220 files, packaged app
    checked for the new code); the server runs it (healthy). Stored rounds re-credited: stick 1,331 rounds (gadget
    3.0%, nobody 6.2% of health lost), server 453 rounds (gadget 2.3%, nobody 7.2% → 5.9%). Only the shots rows
    changed. Old databases kept as `matches.db.bak-damage-20261221` beside each; copies in
    D:\R6_Archive\stick_damage_2026-12-21 and D:\R6_Archive\server_damage_2026-12-21.

## [~] Step 10. Friendly fire and late hits

Covers: damage from teammates (today it is never credited to anyone), and shots that land a few seconds before the
health change shows up (today only shots within a second count). Then re-read the stick's and the server's databases,
and rebuild the player report.

**Done when:** both are credited, and the share of wrongly credited damage against the stats.cc matches stays at or
under today's 7% a round. The stick, the server and the report use it.

Notes:
- 2026-12-21 (started, branch `roadmap/step-10-friendly-fire`; details in `docs/RESEARCH_FINDINGS.md`): built and
  scored against stats.cc's labelled hits, but none of it is right often enough to show, so it is switched off and
  the stored numbers stay step 9's. A teammate firing when a drop lands is the right one about half the time, even
  when facing the victim (7 right, 7 wrong); an enemy shot up to 3 s early, 4 right and 5 wrong; the victim's own
  side's gadgets, 6 right of 11. Kept for later: a per-drop trace of how each hit was credited, and a facing check
  from the stored yaw. Next: more labelled matches (only 47 friendly-fire hits so far), aim at the moment of each
  shot, and what stats.cc's hit zones and source points show about friendly hits.
- 2026-12-22: rescored with Elijah's 8 Ranked games of 2026-12-21 added (18 matches, 2,713 labelled hits, 78
  friendly-fire hits matched to a replay drop). Still about half: the teammate rule credits the right player 12 of 22
  times, the own-side gadget rule 12 of 20, a shot up to 3 s early 4 of 7. Stays off.
- 2026-12-22: team kills (Elijah's idea: that night had many). The feed names a teammate killer, so the kill and that
  teammate's hits in the 10 s before it are their friendly fire: right 22 of 23 against stats.cc; damage credited to
  nobody 6.2% → 4.4%. On in the branch's code, not live. Left: show friendly damage somewhere, non-fatal friendly
  fire, late hits.
- 2026-12-22 (team kills live, Elijah's go): merged to main with the other friendly-fire rules still off. The Stats
  tab shows it: "Team kills" in the Players table (from the kill feed) and "Damage to teammates" in the Shooting table
  (from the fire record, never added to damage dealt), plus a "Team kills" list under Moments to watch each one.
  Fire records are now enrich version 5. The stick rebuilt (packaged app checked for the new code) and the server
  redeployed. Stored rounds re-credited: stick 1,375 rounds (7,933 damage to teammates, 0.7% of health lost), server
  453 rounds (1,921, 0.5%); only the shots rows changed. Old databases kept as `matches.db.bak-teamkills-20261222`
  beside each; copies in D:\R6_Archive\stick_teamkills_2026-12-22 and server_teamkills_2026-12-22. On the stick the
  roster has 8 team kills (Elijah 6, James 1, Hector 1); the rest are randoms' and enemies', which the Stats tab
  never counts as player numbers. Left: non-fatal friendly fire that doesn't end in a team kill, late hits.
- 2026-12-22 (later): two of Elijah's 6 were enemies in a respawn game on Lair (both teams can pick any operator), and
  the Stats tab judged teammates by operator side. It now goes by the replay's teams (326670f): the roster has 6 team
  kills (Elijah 4). The app only; the server doesn't show the Stats tab. Stick rebuilt with it the same day.
- 2026-12-23 (branch `roadmap/step-10-dying-shot`): a late-hit case found and credited. In a trade that ends in a
  kill, the dying player's last shots are missing from the ammo stream, so the hit they landed on their killer went to
  nobody. Now it goes to them (`damage.DYING_SHOT`): 19 of 22 right against stats.cc, bullet hits credited to nobody
  31 -> 12, step 2's wrong-player share 6.5% -> 6.2%. Fire records are enrich version 7. Non-fatal friendly fire: a
  rule using one teammate firing + facing + "not a gadget tick" scored 12 right, 1 wrong, but only 2 of 3 on the Dec 21
  night and on the games it was found on, so it stays off. Distance from the shooter doesn't separate friendly hits.
  Details in `docs/RESEARCH_FINDINGS.md`.
  - Live the same day: stick rebuilt (packaged code checked) and its database re-read (1,375 rounds, 0 failed; roster
    damage +1.0%, nothing else changed; `D:\R6_Archive\stick_dyingshot_2026-12-23`). Server (Elijah's go): busy check
    IDLE, redeployed (healthy, the container runs the rule), its database re-read on a copy (453 rounds, 0 failed;
    only fire records changed; damage +1.1%) and merged back with the server stopped: 453 updated, integrity ok, backup
    `matches.db.bak-dyingshot-20261223` beside it. Files in `D:\R6_Archive\server_dyingshot_2026-12-23`.
- Correction (2026-12-24): the "8 Ranked games of 2026-12-21" above are 6 Unranked (`MatchType(7)`) and 2 of the
  unnamed playlist `MatchType(22)`; the night report's own table says so. stats.cc can't name 22: its files call every
  game of the night, and the ranked one of 12-15, "BOMB / ESSENTIALS".
- 2026-12-24, the player report rebuilt on the corrected damage (the step's last "use it"): Elijah's report page
  (`D:\R6_Archive\reports\player_report_2026-12-24`, the same claude.ai page as 12-18, updated). From a copy of the
  stick's database, comms fetched into the copy as the Stats tab's button does: 224 matches, 1,304 rounds (12-18:
  216, 1,260). His damage a shot 3.31 -> 3.35, hit rate 8.6% -> 8.7%, same-gun lead 1.32x either way: the fixes moved
  his numbers very little. The nine moment cards were re-read with the app's own crediting: 18 hits that had no
  source now have one (11 gadgets, 7 dying shots, each checked against the kill feed and the operator's kit), and
  no hit that was credited moved. Every number in the page's text is now computed from the data, and it has a Fights
  section from step 13 (1.61 fights a round against 1.93 for everyone else in his rounds; first hit in 44% of his
  fights against 51%). Left open in this step: non-fatal friendly fire (no new stats.cc games since 12-21).

2026-12-24, friendly fire that isn't a team kill: **on** (branch `roadmap/step-10-clock-lag`). The facing rule had been
reading the teammate's facing about 1.3 s after the shot: the late stream (shots, health) is written behind the movement
clock, measured on stats.cc's 2,102 labelled bullet hits (the same −1.8 s in all 18 matches; there the replay's yaw is
within 1.6 degrees of the shot direction). Read at the shot's own moment, the rule (one teammate firing and facing the
victim within 45 degrees, no tick-sized drops) credits 9 drops on the 18 matches, all 9 right, on both nights; friendly
fire credited right 22 → 31 of 80, gun and gadget credit unchanged. Fire record version 8. The own side's gadget rule
stays off. Late hits beyond the dying shot stay open (the enemy-shot rule is still 1 right, 9 wrong with the lag).
The same lag made "shots toward an enemy" (fire discipline) look later than the shot: with it, 98.5% of shots stats.cc
says hit a person count as toward an enemy (82.6% before), and the share of all shots toward an enemy is 82.6% (76.9%
before); fixed in `shot_geometry` (branch `roadmap/step-10-shot-lag`).
- Live the same day (Dec 18 rule, no ask): both merged to main (ecf3d09, d2341d2); the stick rebuilt twice (the
  packaged app checked: lag 1.3, friendly fire on at 45 degrees, version 8) and its database re-read on a copy (1,375
  rounds, 0 failed; only fire records changed; damage dealt and hits unchanged; damage to teammates 7,933 -> 11,216;
  shots toward an enemy 77.1% -> 82.3%), written back with `matches.db.bak-ffv8-20261224` beside it. Roster: Elijah
  338 -> 436 to teammates, 76.8% -> 80.6% toward an enemy; James 110 -> 311, 77.3% -> 81.4%; Hector 100 -> 250, 79.4%
  -> 87.3%. Server: busy check IDLE, redeployed (healthy, the container runs the new code), its copy re-read (453
  rounds, 0 failed, damage unchanged, to teammates 1,921 -> 3,515, toward an enemy 78.9% -> 83.7%) and merged with the
  server stopped (453 updated, integrity ok), backup `matches.db.bak-ffv8-20261224`. Files in
  `D:\R6_Archive\stick_ffv8_2026-12-24` and `D:\R6_Archive\server_ffv8_2026-12-24`. Not checked on video: the new
  friendly credits (stats.cc's labels are the check). Step 10 stays [~] for late hits beyond the dying shot and
  friendly fire from gadgets and fire.

## [~] Step 11. Map data

Covers: catalogue every object type the replays hold, per map. Confirm the cameras, the unconfirmed type that sits in
doorways (8 on every map), and things like gas pipes. Then draw real floor plans under the heatmaps.

**Done when:** each map has a checked object list in `docs/RESEARCH_FINDINGS.md`, and the floor plans drawn from it
show under the Stats tab's heatmaps.

Progress (2026-12-21, branch `roadmap/step-11-map-data`): both parts of "done when" are met; it stays open for the gas
pipes.
- The object list is in `docs/RESEARCH_FINDINGS.md` ("Map state and map data"): 22 maps, 30 versions. The cameras are
  confirmed (one per map was a marker, not a camera). The type in the doorways is the **bomb spots**, two to a site.
- 80 floor plans drawn from the replays ship with the app and show under the heatmaps and in the round replay. They come
  before the pictures lined up by hand, because Chalet 1F's was found to sit about 6 m off. Those pictures are kept and
  still used for any floor without a drawn plan.
- Old Villa matches (300 m away in the replay's coordinates) now land on the new Villa.
- Left: gas pipes and other props (what was tried is in the findings; a replay where someone shoots a known pipe at a known
  time would settle it). Maps with few rounds (House, Tower, Favela, Plane, Yacht) need more matches for real rooms:
  rerun `scripts/draw_floor_plans.py`. The server's own `/replay` page still uses the lined-up pictures.
- 2026-12-21 (live): reviewed and merged to main; the stick rebuilt (3,301 files, 80 drawn plans on it) and the server
  redeployed (healthy, map frames and object types checked inside the container). Stick matches 13 and 18 renamed
  Calypso Casino and 16 Coastline (fits and site names agree; backup `matches.db.bak-maprename-20261221`). The server
  holds none of the three.
- 2026-12-23, gas pipes: the known-pipe test was possible after all. stats.cc's gas-pipe-fire damage on Fortress gives
  a pipe's point and two times; the replay has a fixed object exactly there (of the generic breakable-surface type),
  a change packet on it at 84.4 s and 215.4 s (stats.cc 85 and 216), and a record with resource `0x5F2C1B6D64`. That
  resource names 44 objects on 17 maps over the whole archive: props that are set off when shot. Which of them are gas
  pipes and not some other prop is open; pictures sent to Elijah to mark
  (`D:\R6_Archive\reports\replay_re\step11_map_data_2026-12-21\props_2026-12-23`). Nothing in the app yet.

## [x] Step 12. Night report (2026-12-23, 5c3b23f)

Agreed 2026-12-22. Covers: one command after a session that writes the report done by hand for 2026-12-21
(`D:\R6_Archive\reports\night_2026-12-21`, scripts in its `scripts` folder): a table of each game (map, result, Elijah's
kills, deaths and damage), his fights (hit first and won or lost, died without hitting his killer, deaths while the
team was ahead, re-peeks of the same player), and his own comms lines lined up with each death. It reads the stats.cc
overlay's saved `siege.db` for that night by itself (only the file it saves, never how it hooks into the game), the
replays, and the night's OBS recording: mic, Discord and the game track, with the game track's copies of the mic and
Discord taken out (`D:\R6_Archive\comms_2026-12-21\dedupe_game.py`). Transcription is heavy: it asks before running on
the gaming PC.

**Done when:** run on the 2026-12-21 night, it gives the same games, fight numbers and death quotes as the hand-made
report, and it runs on a new night with nothing typed in by hand except the night's date.

Notes:
- 2026-12-23 (branch `roadmap/step-12-night-report`): `py -3.12 tools/night_report.py <date>` (add `--transcribe`
  to transcribe first). It copies stats.cc's file into `D:\R6_Archive\reports\night_<date>`, pairs each game with
  ours on the R6_PROJ stick (found by label) for maps and operators, finds the night's recording, and writes
  report.md (games, fights against his earlier games and the lobby, hit first and lost, died ahead against the last
  enemy, re-peeks, every death with what he said and where to watch it), night.json and by_round.txt.
  - On 12-21: the same 8 games and scores, the same fight numbers (all of fights.txt, night and Dec 15-17), the six
    hit-first-and-lost fights, and 9 of 9 hand-picked death quotes. It also finds a fifth re-peek the hand report
    missed. Details in `docs/RESEARCH_FINDINGS.md`.
  - Run with only the date: it found the stick and the recording, skipped the three tracks already transcribed, and
    on a night with no games (12-22) it says so and leaves no folder behind. Transcription from scratch checked on a
    2-minute cut (silent Discord track skipped, game-track copies of the mic dropped).
  - `tests/test_night_report.py`: 9 tests on made-up rounds, 4 on the real night (skip without the archive). Full
    suite: the same 13 known failures as before.
  - Not in it yet: games stats.cc missed (no file, no report), and names for games we don't hold.

## [x] Step 13. Fights in the Stats tab (2026-12-23, branch `roadmap/step-13-fights`)

Agreed 2026-12-22. Covers: the fight numbers from step 12 as a Fights section in the Stats tab, over all stored games and
following its filters: fights a round, hit first and won or lost, died without hitting the killer, died within 25 s of
his own kill, deaths while the team was 2 or more ahead, traded within 5 s, re-peeks of the same player. Scrims have no
stats.cc file, so it has to come from the replay's own health drops and shots; stats.cc checks it where both exist.

**Done when:** the section shows those numbers for any filter, they agree with stats.cc's on the 18 matches that have
its file (written down here, with any gap explained), and each fight can be opened at its moment.

Notes:
- 2026-12-22: the stored fire record has no shot times, so a full miss can't be told from being caught unaware. That is
  the first thing to look at.
- 2026-12-23, done. The fire record (version 6) now keeps each credited health drop and each second's shots with their
  times (`hit_log`, `shot_log`). `analysis/replay_fights.py` runs the night report's own rules on them, so a fight
  means the same in both. The Stats tab has a Fights table (with "everyone else in these rounds"), a How they died
  table, and three moment lists (hit first and lost, re-peeks, died to the last enemy with the team ahead), each with
  Watch and Replay.
  - Against stats.cc on its 18 games (106 rounds, matches 219-236): 90% of its fights found, 97% of those with the
    same first hitter, 96% the same winner. Two replay faults in trades that end in a kill were found and corrected for
    fights (the dying player's last hit credited to nobody or written after the death); before that the replay showed
    59 "hit first and lost" over everyone against stats.cc's 91, after it 84. Details in `docs/RESEARCH_FINDINGS.md`.
  - Elijah's Dec 21 night in the Stats tab, against stats.cc: 1.41 fights a round (1.41), hit first 25, won 12, lost 6
    (the same), 35 deaths (35), hadn't hit the killer 25 (24), team 2+ ahead 2 (3), last enemy 5 (5), traded 3 (3),
    re-peeks 5 (5).
  - Gaps: the 10% of stats.cc fights the replay misses are mostly one-sided ones whose hits went to someone else or
    nobody; a fight where every bullet missed isn't seen at all (shots alone don't say who they were aimed at).
  - Live on the stick: rebuilt (packaged code checked), its database re-read (1,375 rounds, 0 failed; 99% of roster
    player rounds have fights; every other Stats number unchanged). Before/after databases, logs and checks:
    `D:\R6_Archive\stick_fights_2026-12-23`. The server isn't redeployed: it doesn't show the Stats tab; its new
    imports will carry the logs once it next is.
  - 2026-12-24: the server has been since (the step 10 dying-shot deploy of 12-23), and its re-read wrote hit and
    shot logs on 452 of its fire records. Elijah's player report now has a Fights section built on them (step 10 note).
  - Tests: `tests/test_replay_fights.py` (14). Full suite: the same 13 known failures as before.

Notes (steps 8 to 10):
- 2026-12-18, first look at the 25 uncredited hits in the nine player-report rounds (scripts and data in
  D:\R6_Archive\reports\replay_re\uncredited_damage_2026-12-18):
  - Villa (match 208, round 3): Fuze's cluster-charge pellets show as breach records 1 to 3 seconds before, 2 to 5 m
    from Thorn, Kaid and Castle, who all lost health with nobody shooting.
  - Calypso (match 224, round 4): Thorn placed a Razorbloom Shell 1.3 s before Elijah lost 27 and 36, 7 m away.
  - Kanal (match 104, round 6): a gadget the replay gives to Doc went down in the second the Ash and Elijah each lost
    about 30. Doc's secondaries are Bulletproof Camera and Barbed Wire, which do no damage, so that record's owner or
    type is wrong. A case for step 8.
  - Four times an enemy was shooting 2 to 4 seconds before a large single drop: health updates seem to lag (step 10).
  - Skyscraper (match 164, round 4): Doc lost 31 three times in the second his teammate Castle fired 4 shots,
    probably friendly fire (step 10).
  - What we store today is when a gadget was placed, not when it went off. Elijah's own Razorbloom killed Brava on
    Outback long after he placed it, and Flores's drones aren't in the gadget list at all. That is the research in step 9.

## [ ] Later: our own replay viewer (long-term goal; not now)

Covers: Elijah's long-term goal is a replay viewer of our own. The game's viewer rebuilds each round accurately, so as
much as possible should be decoded from the .rec. Part of this item, for later: find out which pieces the game's viewer
takes from the replay and which from the game's installed files or servers (map geometry, for example), so each piece's
source is known. Elijah, 2026-12-26: "it can stay on the list but it's for later"; gadgets come first.
