# R6Analyzer research findings

**Read this before any replay or data research.** It is the one written record of what has been found in the replay
files (`.rec`) and the data around them, how it was checked, and what is still open. Add to it every time something is
found, tried or overturned, then run `py -3.12 scripts/backup_findings.py`, which copies it to
`D:\R6_Archive\research_findings` with the date and time.

## The rule for writing here

Never write that something is impossible, can't be found, or not in the replay. Write instead:

- **Tried:** what was done, on which replays or matches.
- **Showed:** what came out, with the evidence (byte markers, hashes, counts, matches checked).
- **Untested:** what hasn't been tried yet, so the question stays **open**.

Every topic carries a status: **Solved** (decoded, checked against something independent, in the code), **Partial**
(works for some cases), or **Open** (being looked at, or tried without an answer yet).

Why this rule exists: several notes in this project once said "not in the replay" or "stop trying", and later work
found the thing after all. See "Overturned" at the end. Elijah's reasoning has been right each time: if the game's
replay viewer can show something about that match, the data for it is somewhere in the file.

Private things stay out of this file (the repo is public): no comms transcripts, no player handles beyond what the
code already holds, no coaching notes about people. Refer to matches by their match id and round.

Where things live:
- Replays: `D:\R6_Archive\replays` (school_2025, server_2026, and dated folders). Server packages are in the r6_data
  Docker volume.
- Probe scripts and outputs: `D:\R6_Archive\reports\replay_re` (and dated sub-folders).
- The older running logs this file summarises: `SHOT_DECODING_PLAN.md` (repo root), `docs/ROADMAP.md`,
  `D:\R6_Archive\reports\replay_re\SHOT_FINDINGS.md`, `...\DEFUSER_FINDINGS.md`, `...\phase5\FINDINGS.md`, and
  `C:\Coding\Python Projects\R6PosDecode-experiment\FINDINGS.md` (positions and walls, the full format spec).
- Outside references used: wnc-replay/replay-tool (`docs/BINARY_FORMAT.md`, `analysis/ammo.go`), r6-dissect's Go
  source (in the repo as `r6-dissect/`), r6-rec-reverse (SorrowXXX) FORMAT.md.

---

## How a replay is laid out

**Solved.** A round is one `.rec`: a plain header, then a compressed body. After decompression the body is ~40 MB a
round. Records look like `[marker 1A/1B/22/23][entity ref u32, high byte >= 0xF0][00 00 00 00] <properties>`, and a
property is `[hash u32][value]`; a value whose high byte is >= 0xF0 is a link to another entity. Scalars carry a size
byte; links don't, and their type depends on the hash (r6-dissect `reader.go`), so there is no general tokenizer
without a schema yet.

- Movement (positions) fills most of the body. Shots, health and the round clock sit together in a **late stream**
  near the end (about 42.2–42.75 MB of a 42.8 MB round). Anything in the late stream must be timed with
  `integration/damage.py` `late_clock` (the Nth clock reading is second N, which matches the kill feed exactly). The
  movement clock (`positions.decode_round_timed`) clamps late-stream offsets to the round end.
- Reading: `integration/replay_utility.read_rec`; r6-dissect (our fork, `r6-dissect/`) for header + kill feed.

### Two clocks: the late stream is written behind the movement clock

**Solved** (2026-12-24). The movement clock (`positions.decode_round_timed`, pinned to the kill feed's
`elapsedSeconds` at every death) and the late stream's clock (`damage.late_clock`, the Nth clock reading = second N)
do not describe the same instant: **a late-stream second t happened at about t − 1.3 s on the movement clock.**
Scripts and outputs: `D:\R6_Archive\reports\replay_re\pitch_2026-12-24` (`p7_align.py`, `p8_offsets.py` →
`p8_offsets.json`, `p9_kills.py`, `p10_shots.py`).
- Against stats.cc's labelled bullet hits on its 18 matches (2,102 hits, shot origin and hit point in the replay's own
  frame): the shooter's replay position is nearest the shot origin at late second + 0.5 − 1.8 s (median; IQR −2.2 to
  −1.2), the same in every one of the 18 matches (medians −1.65 to −1.9) and all through the round (−1.8 in every 40 s
  bin). 1,903 hits land within 1 m.
- At that moment the replay's yaw is within **1.6 degrees** (median) of the shot's direction, 94% within 15. That is
  also an independent check of the yaw decoding; without the shift the median error is 14 degrees.
- Killing hits: the victim's last live movement sample sits 1.08 s (median, IQR 1.03–1.13) before the late second of
  the hit that killed them. The killer's last shot is stamped at the feed's second +1 or +2 in 190 of 216 kills, and a
  shot can't come after the death, so it is the late stream that is late, not the movement clock.
- What it touches: anything that reads a position or a facing at a late-stream time. `gadget_damage.LATE_LAG = 1.3`
  now moves the facing check (`gadget_damage.facing`) back by that much. The trap check (where the victim stood when
  hit) keeps the old timing: with the lag, gadget credit went 52 right / 8 wrong → 49 / 5 on the 18 matches, fewer
  wrong but fewer right, because the trap distances were measured on the old timing (`TRAP_LAG`, off). Fights
  (`analysis/replay_fights.py`) already move a hit written after a death back before it (`LATE_WRITE`), so they were
  not changed.
- **Shot direction ("toward an enemy", `integration/shot_geometry.py`) was read too late** (`p11_aimed.py`): it looked
  at the facing samples of the burst's late-stream second, about 1.3 s after the shot. On stats.cc's labelled bullet
  hits (shots that certainly hit a person) the victim was in the 30-degree cone for 82.6% of them (1,195 of 1,447);
  with the lag 98.5% (1,684 of 1,709, and more hits measurable). All shots toward an enemy: 76.9% → 82.6%. So about one
  shot in six goes where no enemy stood, not one in four. `shot_geometry.LAG` (= `positions.LATE_STREAM_LAG`), fire
  record version 8.
- Same kind of comparison, not changed: `integration/reload_timing.py` (caught reloading) compares reload start and
  end (late stream) with the kill feed's second, so a reload that ended just before a death can look as if it was still
  going. Untested: nothing labels reloads; a check would need recordings at the deaths it flags.
- Trap distances re-measured with the lag (`step10_friendly_fire_2026-12-21/g14_traps.py` → `g14_traps.txt`, labelled
  non-bullet hits whose instigator owned a trap): Surya gates closer (3.4–4.6 m → 1.9–4.0 m), T.R.I.P. and Welcome Mat
  further, Gu mixed. Scores: lag off 52 right / 8 wrong; lag on 49 / 5; lag on with limits x1.25 50 / 8, x1.5 48 / 12;
  lag off x1.25 50 / 12. No setting is better on both counts, so the trap check keeps the old timing. A trap's damage
  may be written on a different schedule from a gun's; untested.

## Round header

**Solved** (2026-12-16 to 12-18). `integration/rec_header.py` walks the header without r6-dissect (milliseconds a
round). Pairs are `[length byte][7 zero bytes][bytes]`, up to `teamscore1`.

- Per player: `playerid, profileid, playername, team, heroname, alliance, roleimage, rolename, roleportrait`.
  **`rolename` is the operator actually played.** r6-dissect's `operator` field is the pick before an attacker swaps in
  prep (r6-dissect `player.go`), so it is wrong whenever someone swapped.
- Also: `datetime` (the recording PC's local clock when the round started), `roundnumber` (0-based), `matchtype`,
  `worldid` (map), starting scores, `id` (match id), `starttime`.
- r6-dissect never committed the last header player (the last attacker); fixed in our fork 2026-11-11
  (`r6-dissect/dissect/header.go`).
- Note: `read_header` returns a dict, so repeated keys (the ten players) overwrite each other. To read every player,
  walk the pairs as a list (`D:\R6_Archive\stick_opfix_2026-12-18\hdrpairs.py`).
- **The header's bulk is a time table: partial** (2026-12-24, `D:\R6_Archive\reports\replay_re\header_index_2026-12-24`,
  `h1_table.py`–`h4_marker.py`). After `teamscore1` come the playlist keys, then a count and that many 12-byte entries
  `[u32 n][f64 seconds]`: n counts 0, 1, 2, ...; the seconds rise monotonically from 0 to the round's whole length
  (214.9, 227.6, 225.4 s in three Nighthaven rounds), median step 6.3 ms, 32,000–34,000 entries, about 380 KB, almost
  all of the 290–410 KB header. Just before the count sit two more u32 (6,328,047 and 2,593,068 in one round), meaning
  untested. Looks like the replay's own seek index (entry → time). Tried linking it to the body: n written as a u32
  with a fixed prefix (no); a byte pattern that occurs once per entry (`00 80 3f 07`, 32,335 times for 32,337 entries,
  turned out to be one entity's recurring record, not a frame mark). **Open:** what each entry indexes (a packet, a
  zstd chunk, a byte range). If it can be tied to the body it gives every packet an exact time, which would replace
  the interpolated movement clock and the late stream's whole seconds.
- **2026-12-26: solved for the movement stream.** (`h5_times.py`–`h17_many.py`, same folder.)
  - The body (up to about 86% of it) is a chain of records `[ref u32][00 00 00 00][payload length u32][payload]` (every
    `60/61/62 73 85 FE` packet is one), grouped in **frame blocks** with a 12-byte header `[u32 seq][u32 block length]
    [00 00 00 00]`; the block length lands exactly on the next block. **seq is the header table's entry number**: it
    rises through the body (5 to about 32,000 in a 215 s round), about 6 entries a block (~38 ms).
  - So **table[seq] is the exact time of every packet in the block** (6 ms steps). Checked on 15 rounds (Dec 2025 school
    pugs to 2026-12-21; one more round had a 1-entry table): every block's seq is in the table; each death's ragdoll
    start sits +0.5 to +1.1 s after the kill feed's whole second (median of the per-round medians about +0.75, so the
    table runs on the feed's zero); the app's interpolated movement clock is off by −1 to −3 s at the 10th percentile and
    up to +7.5 s at the 90th in some rounds.
  - Tried first (`h5`–`h8`): the table's times as f64/f32 in the body (none); the entry number as a u32 with a fixed
    prefix (none); the 4 bytes before each FC packet (it is the payload length, not a counter); a first chain walk was
    off by one byte.
  - **The late stream is not in the blocks.** Its clock readings, ammo events and health writes sit at 87–89% of the
    body, after the last block; health and ammo appear nowhere in the blocks (apart from the starting values). From 89%
    to the end is a third stream of 42-byte records (entity ref, a repeated resource-id-like value, a 5-byte value of
    about 11.37e9, a small rising counter); what it holds is **open** (the 5-byte value was not near any clock reading
    to test as a timestamp).
  - 2026-12-28 (`header_index_2026-12-24/h18`–`h20`, outputs `h18_third_run.txt`, `h19_third_seq.txt`,
    `h20_third_counts.txt`): the records are per player body. The "5-byte value" is one constant per player (an id of
    the player, not a time); the other 5-byte value is resource-id shaped (0x61AC2Axxxx mostly, 373 kinds in 282
    player-rounds), several in exact pairs with identical totals (…30D/…30F, …20F/…211, …159/…15D) and in fixed runs
    (…20B then …20F then …211). The last u16 is a counter shared by all players across the stream (order, not seconds);
    no time field found. Per player-round (40 rounds of 2026-12-21): no id's count equals shots, reloads, kills, ability
    or secondary charges; most rise with movement packets (r 0.5–0.7), so they look like movement / animation state
    changes; 0x2EC67F3E tracks deaths (equal 66%, r 0.50). **Open:** naming them needs labelled actions — asked Elijah
    for a scripted test replay (CHECKLIST_ELIJAH.md); timing them needs the record's place against the clock (untested:
    the counter against the main stream's records).
  - **Built (2026-12-26): `integration/frame_clock.py`**; `positions.decode_round_timed(..., frames=)` uses it for every
    packet inside a block (1.5% of movement packets in a test round fall outside and keep the interpolated time); the
    importer, the re-read and `scripts/backfill_fire.py` pass it from the .rec file; stored positions say
    `"clock": "frames"`. Fire record version 10.
  - **Re-measured on it** (scripts in `pitch_2026-12-24`, `step10_friendly_fire_2026-12-21`, `defuser_2026-12-24`):
    - Late-stream lag (`p13_offsets_frames.py`): shooter position nearest stats.cc's shot origin at late second + 0.5 −
      1.1 s (median; middle half −1.5 to −0.7; per-match medians −1.3 to −0.9), so `LATE_STREAM_LAG` 1.3 → **0.6**. Yaw
      at that moment within 1.6 degrees of the shot direction (unchanged). Most of the old 1.3 s was the interpolated
      clock's own error.
    - Damage credit (`g15_cache.py`, `g15_score.py` → `g15_score.txt`): the teammate friendly-fire rule credits **18
      drops, all 18 right** (10 on Dec 15-17, 8 on Dec 21; it was 9 of 9); friendly fire credited right 22 → 40 of 80,
      to nobody 34 → 16; gun credit unchanged; gadget credit 49 right / 6 wrong with the lag on the trap check (off:
      49 / 7; the old clock had 52 / 8), so `TRAP_LAG` is now on.
    - Shots toward an enemy (`p14_aimed_frames.py`): labelled hits in the cone 98.5% at the 0.6 s lag (same as before);
      all shots toward an enemy 84.9%.
    - Defuser carrier through the app (`d9_enrich_frames.py`): first carrier 40 right, 2 wrong, 5 unknown of 47 (was
      41 / 2 / 4). The round that became unknown is Elijah's 12-21 23:21 R4: on the frame clock his body reaches the drop
      spot 0.6 s after the defuser's burst starts (he was probably downed first and crawled). Tried windows around the
      burst (`d10_windows.py`): none found more drops and each added a wrong first carrier, so the rule stays.
  - **Live 2026-12-26** (bbec40b, 851b3fc): stick rebuilt and its database re-read on a copy (positions through the
    importer, then the fire backfill): all 1,286 stored positions on the frame clock; damage dealt and hits unchanged
    (+16 of 1,029,617); damage to teammates 11,216 → 11,455; shots toward an enemy 82.3% → 83.0%; first carriers
    1,073 → 1,070; tables unchanged; backup `matches.db.bak-frameclock-20261226`, files
    `D:\R6_Archive\stick_frameclock_2026-12-26`. Server: busy check IDLE, redeployed (runs the new code), copy re-read
    the same way (453 of 461 positions on the frame clock; damage unchanged; damage to teammates 3,515 → 3,200, i.e.
    some drops the late-read facing had credited now go to nobody; gadget damage +2.5%), then swapped in whole with the
    server stopped after checking the live database had not changed (`merge_replace.py`; integrity ok; backup
    `matches.db.bak-frameclock-20261226`), files `D:\R6_Archive\server_frameclock_2026-12-26`.
  - Found on the way: `decode_round_timed` raised StopIteration on rounds whose attackers' spawn anchor was dropped
    (the 2025-10-07 school folders, none stored); fixed to fall back (851b3fc).

**2026-12-18, operator audit:** every replay header in the archive compared with the stick's database: 456
attacker player-rounds in matches 7–108 had the pre-swap pick stored. Checked against the guns each player fired
(magazine + reserve fingerprints, `integration/weapon_catalog.py`): 303 fit only the role name, 142 fit both, 0 really
fit the old name (2 apparent ones were Nøkk, an "ø" folding slip in the check). Fixed on the stick; scripts and
before/after databases in `D:\R6_Archive\stick_opfix_2026-12-18`. The server was fixed 2026-11-11. Matching checks:
the replay's role name agreed 648 of 648 times with the stats.cc overlay (roadmap step 2).

## Kill feed, plants and defuses

**Solved.** From r6-dissect `matchFeedback`: kills (killer, victim, headshot, `elapsedSeconds` since prep start, the
clock as shown), `DefuserPlantComplete`, `DefuserDisableComplete`; team win condition in `teams[]`.

- Checked against stats.cc on 11 matches (457 kills): who killed who agrees on all but the very last death of a round
  in 3 cases; headshots 450 of 457.
- After a plant, the clock string counts the defuser down from 0:45.
- The planter is read from the controller's weapon-ready flag (`A4 DC 8D D4 01`).

## Positions and facing

**Solved** (2026-10-08). `integration/positions.py`. Movement packets `60 73 85 FE` + flags u16 (0x0100 position,
0x0200 rotation; low byte B0/B8 alive, 90/98/10/18/D0 ragdoll). Yaw from the rotation quaternion. Body to player via
`<player id LE> 39 ... <body>` / `<id> 21 04 FF <body>`.

- Checked: in 126 of 135 kills the killer faces the victim within 15 degrees.
- A defender standing still sends nothing until he moves; a still body = fewer samples.
- 2026-12-16: a game update changed the bytes that link an attacker to their body; fixed, re-read.
- **Open:** pitch (only yaw is decoded). 2026-12-24 (`D:\R6_Archive\reports\replay_re\pitch_2026-12-24`, `p1`–`p6`):
  - Tried the body quaternion of the movement packet: its x and y are exactly 0 on every body (20,000 packets in a
    round), so it holds yaw only.
  - Found what follows the packet: a block `[u32][u8 count]` then entries of `[u8][u32 hash][vec3][1.0][quaternion
    xyzw][1.0]`, always two entries with hashes `0x58988870` and `0x9B14362C`, offsets 0.07–0.4 m: two bone or
    hand transforms relative to the body.
  - Tested them against the true shot elevation from stats.cc's shot origin and hit point (1,797 hits, read at the
    corrected time, see "Two clocks"): no component, Euler angle or rotated axis correlates (|r| ≤ 0.11). Not pitch.
  - Untested: other per-player properties (a controller or camera entity's float property), and the weapon's own
    transform.

Places: `analysis/places.py` learns floors and bomb-site areas from where players stood. Room names exist only where
someone labelled them on `/rooms` (Border, Chalet, Coastline, Kanal). The game itself shows a room name on screen
("B Servers", "EXT Forklift Alley"); the stats.cc overlay's file has those names with coordinates (see "Map state and map
data"). Finding the label in the replay is **open**. 2026-12-24 (`D:\R6_Archive\reports\replay_re\rooms_2026-12-24`,
`r1_strings.py`, `r2_labels.py`): one Nighthaven Labs round's body (73 MB) searched for room names as ASCII and UTF-16,
and for any place-shaped label ("B Servers", "1F Bar", "EXT ..."). Only the round's bomb site is there as text: `B
Assembly<br/>B Tank` near the start, and `B Assembly`, `B Tank` near the end (r6-dissect already reads the site).
No room names in either encoding. Untested: other maps, and room names held as ids (the HUD label may come from the
game's own map data by position).

## Map state and map data

**Partial.** Solved: the three fixed object types, checked on 30 map versions (22 maps, 1,320 rounds), and floor plans
drawn from them (2026-12-21, roadmap step 11). Open: gas pipes and other props, solid walls as objects. (Elijah,
2026-12-18: the replay viewer rebuilds the map as it was, so the replay should hold map state.)

**The fixed objects** (`integration/walls.py`). An **object-introduction stream** (`62 73 85 FE` packets) introduces
them: a stable 8-byte level id, position (+16), a rotation quaternion (+28), a type (+57). Three types came out, on
every map version. `61 73 85 FE` packets have the same layout and introduce the round's own objects (drones, gadgets).

| Map | World id | Matches / rounds | Cameras | Map marker | Bomb spots | Breakable surfaces seen |
|---|---|---|---|---|---|---|
| Bank | 413779563590 | 13 / 75 | 7 | 60572F71C2 | 8 | 2,452 |
| Border | 407987100456 | 26 / 158 | 7 | 5EFDED56BF | 8 | 1,868 |
| Calypso Casino | 419965653950 | 4 / 21 | 9 | 62033D9A44 | 8 | 432 (partial) |
| Chalet | 407558616688 | 35 / 221 | 7 | 5EE463488D | 8 | 1,815 |
| Clubhouse | 407193663917 | 18 / 102 | 7 | 5ECEA254C5 | 8 | 1,956 |
| Coastline | 42090092951 | 2 / 13 | 7 | 9EA2DF6E1 | 8 | 2,582 |
| Coastline | 436375283234 | 13 / 62 | 7 | 6599FE6650 | 8 | 935 |
| Consulate | 418126004176 | 14 / 99 | 10 | 615A40A43A | 8 | 2,249 |
| Favela | 453996545976 | 2 / 7 | 7 | 69B44DA3A8 | 8 (7 places) | 290 (partial) |
| Fortress | 398899676157 | 8 / 48 | 10 | 5CE0464834 | 8 | 1,707 |
| House | 237873412352 | 1 / 4 | 7 | 37625C561E | 8 (7 places) | 2,083 |
| Kafe Dostoyevsky | 413845419788 | 8 / 46 | 6 | 605B9032A4 | 8 (7 places) | 2,135 |
| Kanal | 1460220617 | 3 / 12 | 7 | 4F1EDCEE | 8 | 1,538 |
| Kanal | 441408792952 | 3 / 16 | 7 | 66DEB00C4E | 8 | 392 (partial) |
| Lair | 417890697769 | 13 / 68 | 10 | 614C3A52F7 | 8 | 1,474 |
| Nighthaven Labs | 418119057546 | 17 / 108 | 10 | 6159D6C12D | 8 | 1,293 |
| Oregon | 231702797556 | 2 / 10 | 8 | 35F290328F | 8 (7 places) | 2,061 |
| Oregon | 434715462383 | 5 / 34 | 8 | 65370FC852 | 8 (7 places) | 691 |
| Outback | 362605108559 | 4 / 21 | 7 | 546CF2EC97 | 8 | 1,463 |
| Outback | 441825219764 | 2 / 10 | 7 | 66DED5DD27 | 8 | 327 (partial) |
| Plane | 2609218856 | 1 / 5 | 5 | 4F1EDCCE | 6 | 1,034 |
| Plane | 459939189294 | 1 / 4 | 5 | 6B16832C4E | 0 | 109 (partial) |
| Skyscraper | 276279025182 | 1 / 5 | 7 | 4053837549 | 8 | 1,827 |
| Skyscraper | 423767322185 | 3 / 21 | 7 | 62AA806693 | 8 | 1,779 |
| Theme Park | 430788891316 | 5 / 28 | 7 | 644D051A37 | 8 | 1,287 |
| Tower | 53627213396 | 1 / 4 | 7 | 107A112561 | 8 | 2,688 |
| Villa | 88107330328 | 2 / 14 | 8 | 18E07B4AE7 | 8 | 2,552 |
| Villa | 409325881472 | 16 / 96 | 8 | 5F4DB9960B | 8 | 1,053 |
| Yacht | 408127340483 | 1 / 5 | 8 | 5F06490340 | 1 | 216 (partial) |
| Yacht | 454336658645 | 1 / 3 | 8 | 69C89345DA | 8 | 158 (partial) |

How each was checked:
- **Same every match:** ids and positions agree within 5 cm across all matches of a version, except four Villa bomb
  spots in one match of 2026-04-22 and one Oregon spot that moved 13 cm.
- **`0x725A7F58`, security cameras: confirmed.** The effect `6734E411DC` starts only on objects of this type, and on
  every one but one per map, in the 20 versions where effects could be read. That one is a **map marker**, not a camera: round coordinates,
  no rotation (except Kafe and Nighthaven). Real cameras = the count minus one. On House, Skyscraper, Tower and the
  older versions effects weren't readable, so the marker there is picked by its place alone.
- **`0x2959F6D0`, bomb spots: confirmed. Not hatches or doorways.** Two to a site, so 8 a map (6 on the old Plane, which has
  three sites). All 1,304 complete bomb-mode rounds have the full set. A quick-match mode without bombs
  (400321939999) had none in 8 rounds and one unexplained object in one Yacht round. 123 of 126 plants have a spot on
  the planter's floor, median 5.6 m away. Where the game names the room, 27 of 34 spots are in a room their site is
  named after. On Favela, House, Kafe and Oregon two sites share one place, so 8 spots make 7 places.
- **`0x351CA56E`, breakable surfaces:** soft walls, barricades, furniture, some tilted. Replays before Y11 introduce all
  of them (1,034 to 2,688 a map); Y11 rounds only about 11 to 190 each, so "partial" lists fill in as rounds are added.

**Versions of a map** (`integration/map_frames.py`). A re-released map gets a new world id and new object ids. Coastline,
Kanal, Outback, Oregon, Skyscraper, Plane and Yacht kept their coordinates. **Villa moved: old + (0, 300, 10) m = new**
(8 of 9 camera-type objects and 958 of 1,053 surfaces land on each other). The app used to mix both; stored old-Villa rounds are now
moved when read.

**Floor plans** (`scripts/draw_floor_plans.py`, `resources/floor_plans`, 80 floors on 22 maps). Floor = where players
walked, darker where under 3% of the rounds went; walls = where nobody walked; plus the three object types. Checked:
- Against the game's own room names (below): of 2,998 named places on 7 maps, 95 to 100% a map lie on the plan's
  floor, against 48 to 76% when moved 6 m. This tests that floors and names line up; it isn't independent of the
  drawing, since many of those rounds were also used to draw the floor.
- Against matches that weren't used to draw them (14 stored without a world id): 11 fit the map they are stored as best.
  The other three look mislabelled, not misdrawn: match 16 is stored as Villa and is 94% on Coastline (next best 2%);
  matches 13 and 18 are stored as Unknown and are 78% and 83% on Calypso Casino.
  **Renamed on the stick 2026-12-21** (Elijah: "Rename all three"), after a second check that doesn't use the plans: the
  stored bomb sites. 13 and 18 have exactly Calypso Casino's three (2F Cigar Room/Pool, B CCTV/Vault Checkpoint, 1F
  Bar/Betting); 16 has two of Coastline's (Hookah Lounge/Billiards Room, Penthouse/Theater), which no other Villa match
  has. Only `matches.map` changed (3 rows; `map_game_id` stays empty, since Coastline has two versions). Backup
  `G:\R6Analyzer\data\matches.db.bak-maprename-20261221`; before/after in `D:\R6_Archive\stick_maprename_2026-12-21`.
  The server holds none of the three (its matches start 2026-09-21).
- **The pictures lined up by hand on `/rooms` are off:** Chalet 1F by about 6 m (the game's "1F Bar Stock" falls outside
  the building). Border 2F looks too wide by eye. Coastline, Kanal, Chalet B and 2F, and Border 1F weren't checked.
- **Weak spots:** maps with few rounds (House and Tower 4, Favela 7, Plane and Yacht 8) show walked paths more than
  rooms. A solid wall and a place nobody goes look the same. Floor names with a "?" are guesses.

**Room names: Partial.** The stats.cc overlay's saved file has the game's room name and coordinates at both ends of 1,687
hits, in the replay's own frame; 62 of 67 of its rounds were matched to replays by start time. That names rooms on Villa, Lair,
Chalet, Consulate, Calypso, Plane and Nighthaven. Reading them from the replay itself is **untested**.

**Gas pipes and other props: Partial** (2026-12-23). The pipe tested below is found; which of the other props
are gas pipes is open. Scripts and outputs: `g11_pipe*.py` / `.txt` in
`D:\R6_Archive\reports\replay_re\step11_map_data_2026-12-21`, pictures in its `props_2026-12-23`.
- **Known pipe, known time:** stats.cc labels gas-pipe-fire damage twice, both on Fortress, with one source point
  (-56.30, 72.30, 27.00) and who shot it: match 234 round 2 (about 85 s) and match 236 round 5 (216 s).
- **The pipe is a fixed object:** introduced (`62 73 85 FE`) exactly at that point, level id `0x630157B535`, of type
  `351CA56E`, the generic "breakable surface" type, so pipes were hiding among the walls and furniture (`g11_pipe.py`).
- **What shooting it writes** (`g11_pipe2.py`): in rounds where nobody shot it, its id appears 3 times (introduction and
  one change packet at the start); in the two shot rounds 40 and 22 times. A mid-round change packet (`60 73 85 FE`,
  flag `40 01`) lands at **84.4 s and 215.4 s** by the movement clock (stats.cc: 85 s, 216 s). A record naming resource
  **`0x5F2C1B6D64`** with the pipe's id (twice), a counter, hashes `e6b1a3cd` and `e0fa36d4` (`e0fa9e06` on Dec 16,
  so it changes with the patch), what looks like an entity reference, and a point 1.2 m above the pipe. That record
  isn't the ignition time (216.0 s in one round, 128.5 s near the round end in the other). Rows near the round end
  give the pipe two flags set to 1.0.
- **Every object that resource names, over the archive** (`g11_pipe3.py scan`, 1,418 rounds; `g11_pipe5.txt`): 44
  objects on 17 maps, all of type `351CA56E` at fixed places seen in every match of their map, 1 to 34 rounds each,
  at most two a round: Clubhouse 8, Consulate 4, Lair 4, Bank 3, Border 3, Calypso 3, Fortress 2 (the confirmed pipe,
  and one more at the same height), Chalet, Coastline, Kafe, Kanal, Nighthaven, Oregon, Theme Park and Villa 2 each,
  Outback 1. None on the map versions recorded before a re-release (old Villa, old Oregon, old Skyscraper, Tower,
  House, Plane), which fits props that came with a later season. Every record has the same shape
  (`g11_pipe6.py`), so the record can't tell a gas pipe from another prop that reacts to being shot (fire
  extinguishers, if the game has them, untested).
- **Elijah walked the maps in game (2026-12-30, still going).** His counts against the list: Bank B 2 + 1F 1 (= ours;
  his first look at 1F found only the fire extinguisher, then the pipe), Border 2F 2 + 1F 1 (= ours; he also saw 2
  extinguishers on each of 2F and 1F, none on our list), Chalet B 2 (= ours), Calypso Casino 2F 1–2 + 1F 2 (ours 2F 2 +
  1F 1; one far from our drawn spot; which floor that one is on: 2F, read from his recording, next bullet), Clubhouse 2F 2 + 1F 3 with two on stair flights
  (ours: #3 z 1.9 and #8 z -2.7 sit between floors) + B 1 so far (ours B 3), Coastline 1 (ours 2, 1F, 11.7 m apart:
  open). The list only holds props someone shot in our 1,418 rounds, so unlisted pipes are expected; the drawn spots
  come from our own plan alignment and are off in places. Extinguisher vs pipe still untested.
- **Recording times for the six that went off on 21 Dec** (`g11_pipe8_rectimes.py` → `g11_pipe8_rectimes.txt`, 14 events,
  `analysis.vod_index.spot` on the stick's recordings). A prop's first hit is its change packet with flag **0x0140**; the
  confirmed Fortress pipe's is at 84.94 s (stats.cc gas-fire damage at 85 s). Then either **0x08C0 13.1–15.1 s later**
  after one or two hits (6 events: reads as fire burning out after ~15 s, untested) or **0x0880** (7: 0.0 s after the hit
  in 2, then 5.0, 7.1, 13.1, 15.1 and 77 s; Bank r2's on the tick Elijah's wire went); 1 hit at 216 s had neither before
  the round ended. Meaning of the two endings: open.
  Elijah was alive at 11 of the 14 hits but 7.9–55 m from the prop, so his recording may not show it; best moment per
  prop is in CHECKLIST_ELIJAH.md.
- **His walk read back from his own recording (2026-12-30, `D:\R6_Archive\reports\night_2026-12-30\`).** The walk was
  Map Training > Clear House (saves no replay), on six maps; the loading screens' top-right label names each (Border
  10:51, Bank 15:48, Calypso Casino 21:25, Chalet 27:23, Clubhouse 32:50, Coastline 38:35 into the recording).
  - **Tried:** his mic track (track 2) transcribed with Whisper large-v3 (`transcribe_mic.py` → `comms/…/self.json`, 26
    lines; word times for 16–42 min with `word_times.py` → `casino_words.txt`, because segment starts drift across
    long pauses). The ping feed is cropped once a second (`feed/`, ffmpeg `crop=440:50:840:488` on the 1280×720
    video) and template-matched on the "[TEAM] LightningMusic6" text (OpenCV, score > 0.6). That found 17 pings, each
    with the game's room label. A colour threshold on the blue text was tried first: it caught blue scenery and missed
    pings on light walls.
  - **Showed:** he pinged pipes with a plain spot (flag icon) and extinguishers show a bottle icon, so the feed tells
    the two apart. **Casino:** the second pipe is on **2F** (2F South Mezzanine, pinged 0:22:52 right after "a second
    one not anywhere close to what the map was saying"). Casino has four by his walk: 2F Kitchen, 2F South
    Mezzanine, a 1F one seen from 1F Janitor (no ping), and 1F Bathroom. Ours has three: two at z 35.6 and one at
    z 31.2. Bank: 1F Electrical Room on his second look. Full table: `pipe_walk_pings.md`.
  - The one replay of the evening, the solo Bank custom game (18:03, stick match 237), has no prop hit packets and no
    fire resource: he shot nothing (`g11_pipe9_bank1230.py` → `.txt`, `g11_pipe3_1230.txt`; the Kafe game after it
    shows none either).
  - **Open:** matching each ping's room to our object ids (needs room labels on the plans); whether a ping shows up
    in a replay (with a position), which would locate a pipe exactly. Untested: the only replay of the evening has
    three pings (1F Office Hallway on the extinguisher, B Secure Hallway, B Server Room) to look for.
- **Open:** which of the 44 are gas pipes (Elijah, from the pictures; or a recording at a set-off time); whether the
  entity reference in the record is the shooter; reading the flags at the round end as "burning" or "used".
- Earlier tries, kept:
- **Tried:** looked for `61` objects that recur at one spot across matches; for objects that effects start on but nothing
  introduces; and at impact records, which name the object that was hit.
- **Showed:** no `61` object recurs except weapons at spawns. Some fixed ids that are never introduced start map-specific
  effects (Bank 9, Consulate 4, Kafe 18, and others), all at one instant a round and unrelated to players: ambient effects,
  position not found. Impact records do name solid geometry: 90 objects are hit at one spot across matches, 356 within 3 m,
  341 wander (long walls), 3,968 were seen in one match only.
- **Untested:** the surface codes `XX5F7F4D` in impact records as material names; building solid walls from
  impacts; the item ids of the overlay's fire hits. (What changes when a pipe is shot: tested 2026-12-23, above.)

Scripts and outputs: `D:\R6_Archive\reports\replay_re\step11_map_data_2026-12-21` (`m11_fixed.json` is the whole
object list with ids and positions).

Also known (2026-10-19 to 10-21):
- Destruction updates carry a global resource id per weapon or gadget (Thermite `0x094688197C`, Ace `0x38FD1CF6EE` /
  `0x4186FA2EF1`, ...), so what broke a surface is recorded.
- Reinforcement pool `0xF820DE67` on the defending team (10 down to 0); each reinforced wall decoded.

Still open:
- Whether non-breakable geometry is referenced beside the impact records above (asset ids, prop ids, strings).
  An earlier note said the static map mesh lives in the game's installed assets and not in the replay. That was
  reasoning, not a test. It would also explain why old replays stop opening after big updates, but it is unproven.
- Comparing two replays of the same map byte-for-byte in the introduction stream, and scanning for the in-game room
  labels' strings.

## Health and damage

**Solved** (2026-12-11). Health is property `0xC9762625` (type tag `0x04`) on ten per-player entities a round, written
only when health changes. `integration/health.py`.

- Maxima 100/110/125 (armour). Doc's overheal decays by 1 a tick, so only drops of 2 or more count. **A 0 is a down as
  well as a death**; the series continues after a revive (the revived player comes back on 20).
- Mean damage per health update 41 (about one rifle bullet); 6.7% of shots produce a health update.
- Checked against stats.cc (11 matches): health lost within 3%.

Who dealt it: `integration/damage.py`. Shots and health share the late stream; a drop goes to the enemy whose shot sits
closest to it in the stream within a second, a killing drop to the feed's killer. A player keeps one health entity all
match (`name_slots`). Wrong player credited: 7% in a round, 5% over a match (stats.cc check, 2026-12-17).

## Shots, reloads and weapons

**Solved.**
- Ammo events: `<weapon eid> 00 00 00 00 77 CA 96 DE <TLVs>`, each TLV `04 <value u32> <tag 0x22/0x23> <hash u32>`;
  current magazine `0x29C80A40` steps down per shot. `integration/shots.py`. Loaded = magazine + 1 (chambered).
- Owners: `integration/shot_owners.py` `chain_owners` follows controller to weapon, both teams: 96–97% of a round's
  shots over 40 archived rounds (2026-12-10, 0b6c6ab).
- Which gun: `(operator, loaded, reserve)` from the weapon's init record identifies the gun; catalogue
  `integration/weapon_catalog.py`, named from Elijah's range video (111 of 114 guns). Never group guns by capacity.
- Slot (primary/secondary) is read from the catalogue, not the stream (the stream's "after" item ref belongs to the
  next weapon).

## Drones

**Solved** (2026-11-23). Chain: controller `--0x69E42CFB-->` pawn `--0xDB2E1510-->` deployable `--0x080AD3AA-->` drone.
`integration/drone_owners.py`; about 87% of prep drones get an owner, all distinct per round.

## Gadgets

**Partial.** `integration/gadgets.py` (2026-11-27) finds placed gadgets (static entities with position packets) and
gives each to the nearest player at the moment it appears; the type is taken from that player's operator.

- Works for most placed gadgets (on-site, 0.2–2 m from the owner).
- Limits seen: a gadget thrown far from its owner doesn't match; an effect entity near an operator without a placeable
  gadget gets that operator's name. **Known wrong case:** Kanal, match 104 round 6, a "Doc" gadget appears in the
  second the Ash and Elijah each lose about 30 health; Doc's secondaries (Bulletproof Camera, Barbed Wire) can't do
  that, so the owner or the type is wrong.
- The type of a thrown gadget isn't read yet. Thrower = whoever the projectile appears next to (0–0.7 m), which is
  reliable.
- **Open (roadmap step 8):** name every gadget by its own record, not by its owner's operator; use the rule that
  abilities belong to one operator and each operator carries only certain secondaries (`database/seed_operators.py`,
  to be checked against the current game).

**2026-12-18, roadmap step 8 (in progress). Every object has an introduction packet that names its type.**
Scripts and outputs: `D:\R6_Archive\reports\replay_re\step8_gadgets_2026-12-18` (g8_*.py, g8_scan*.jsonl).
- Each object (gadget, drone, map object, death drop) is introduced once by a `61 73 85 FE` packet: `[00][ref u32]
  [00 00 00 00][packet length u32]` then `61 73 85 FE [ref]`, a transform block ending in float 1.0 (`00 00 80 3F`),
  a flag byte, the parent ref, 4 zero bytes, then **a count and a list of 4-byte component ids**, then more fields.
  These sit near the start of the file even for things placed later; the object's first position packet gives the
  time it appears.
- Tried: the component-id list as the type, over 240 random archived rounds (`g8_scan.py`, `g8_gadget_assoc.py`):
  for each list, which gadget's carriers (abilities and the Ubisoft-synced secondary options in the database) are
  present in every round it appears. **Showed: 21 unique abilities named with no ambiguity**, e.g. Twitch's Shock
  Drone list appears in 78 of the 79 rounds with a Twitch and never without one; Black Eye 32/32, Kludge Drone 30/30,
  RCE-Ratero 18/18, Argus 14/14, Yokai 9/9, Kiba Barrier 45/45, Surya Gate 21/21, plus Evil Eye, Black Mirror, Candela,
  Talon-8, Breaching Torch, E.G.S. Disruptor, ERC-7, Cardiac Sensor, Electronics Detector, Eyenox, HEL, SPEC-IO,
  Soliton Radar. Counts per round fit (about 4 cameras for Valkyrie and Zero, 4.4 drones for Flores, 5 barriers for
  Azami); x1.0 ones are the carried ability item itself.
- Component `0x725A7F58` is in every camera-type object: Valkyrie and Zero cameras, Maestro's turret, the Twitch,
  Brava, Echo and Flores drones. It is also the id `walls.py` reads as the map's fixed security cameras.
- The component list alone does not separate many other gadgets (Kapkan, Mute, Bandit, Kaid, Lesion, Thorn, the
  secondaries...): several kinds share one list.
- **The 8-byte values shaped like resource ids (top 3 bytes zero) inside the packet do separate them** (`g8_assets.py`):
  all three Surya gates on Kanal 104/6 carry `0x41BDCE5F3C`, both Dread mines `0x5BA42DDF84`.
- **Showed (rescan of the same 240 rounds keeping the first resource id, `g8_scan2.py`, `g8_asset_assoc.py`): 75
  operator abilities each have their own resource-id types**, matched with carriers in fewer than half of rounds, so
  not by chance (`g8_asset_assoc.json`; list in `g8_specific.py`'s output). Each operator has a family: a carried item
  (x1.0 a round, 94-byte intro, ids `0x6973xxxxxx`), and for placed gadgets the deployable itself, several a round.
  Examples: Razorbloom Shell `0x55192E34C1` (x7.5), Dread Mine `0x5BA42DDF84` (x8.5), Shock Wire `0x5917D2F8F3`
  (x7.5), Gu `0x512B6EFE33` (x10.9), Kapkan's Entry Denial Device `0x5580BC9622` (x8.2), Signal Disruptor
  `0x37802D1E3A` (x7.4), Cluster Charge `0x37802D1AE8` (x6.2), Exothermic Charge `0x37802D20B9` (x5.6), Kiba Barrier
  `0x56EC57FCA8`, Black Eye `0x37802D213D`, Mag-NET `0x37802D1719`. Counts are about twice the charges; why is open.
  A family can also hold something only that operator carries that isn't the ability (e.g. `0x5CDEC87CB3`, in
  Fenrir's family, is one of his death drops), so each member still needs checking before use.
- Secondary gadgets (Barbed Wire, Bulletproof Camera, Deployable Shield, grenades, C4...) are carried by many
  operators, so round co-occurrence can't name them: their best matches sit at 82–96% by chance. (**Solved for most
  operators 2026-12-26**, see below: each operator's version of a secondary has its own id.) Next to try:
  the owner (the intro's parent ref, or the nearest player when it appears) plus the carry rules, i.e. which gadget's
  carriers cover every owner of a type.
- Weapons and attachments are objects too (`0x37802C...` ids, 94/98-byte intros, in most rounds on both sides).

**2026-12-18, step 8 built** (branch `roadmap/step-8-gadget-owners`; scans `g8_owner_scan.py`, `g8_owner_assoc.py`,
`g8_catalog.py`, `g8_measure.py`, `g8_video.py` in the same archive folder):
- Second scan, 160 rounds with positions: for every object that settles, its type, who stood at it when it appeared,
  and whether it appeared at a death. Owners agree with the round co-occurrence names: Razorbloom 48/48 Thorn, Surya
  gate 33/33 Aruni, Dread Mine 15/15 Fenrir, Kiba Barrier 21/21 Azami, Pest 24/24 Mozzie, Prisma 19/19 Alibi, Gu 38/39
  Lesion, Rtila claw 26/29 Kaid, Black Eye 11/11, Black Mirror 11/11, Grzmot 10/10, T.R.I.P. 13/13.
- `integration/gadget_types.py` (generated by `g8_catalog.py`): 55 types named with both kinds of evidence and 3+
  sightings, covering 40 operators' gadgets; 143 types marked as death drops (70%+ of 5+ sightings at a death).
- `integration/gadgets.py` now types every object by its resource id; a named type belongs to the player on that
  operator; an unnamed type keeps its nearest player as owner but is "unidentified" (never typed from that player's
  operator); death drops are left out; the username lookup works with `_`, `-` and accents.
- Measured on 58 rounds neither scan used (the 2025–2026 school archive): 1,539 placed objects, 659 of them death drops
  (all of which the old decoder kept as gadgets), 582 gadget records left: **249 named (43%)**, and in 249 of 249 the
  operator who carries it was in the round. 333 stay unidentified with a nearest-player owner.
- Checked on video: 11 of Elijah's named placements, frame at the moment each appeared. 6 show that gadget in his hands
  (Rtila claw launcher twice, Shock Drone twice with the Deploy prompt, Talon-8 shield, Welcome Mat), 5 don't show the
  gadget at that frame (three thrown Gu mines, one claw, one RCE drone), none show something else.
- Live 2026-12-19 on the stick and the server. Over all stored rounds: stick 5,219 of 11,301 gadget records named
  (46%), server 1,868 of 3,892 (48%); the old lists had 23,620 and 8,880 records, death drops included.
- **Open:** secondary gadgets (Barbed Wire, Bulletproof Camera, Deployable Shield, Proximity Alarm, Claymore, C4,
  breach charges, grenades) are in the 57% unidentified; few have an owner close by when they appear (one type placed by
  Valkyrie and Warden fits C4, one by Valkyrie and Azami fits Impact Grenade; too few to name). Untested next: the
  intro's parent ref as the owner link, and more rounds for the owner tally. Also untested: why the type counts per
  round are about twice the charges; what the dropped objects at a death are (they look like the dead player's guns).
- 2026-12-24, owner links for secondaries (`D:\R6_Archive\reports\replay_re\secondary_2026-12-24`, `s1`–`s9`):
  - **The intro's "parent ref" is not the owner.** It is an entity numbered right next to the object itself (Kiba
    Barrier 0xF00129F1 → 0xF00129F4, Elijah's claw 0xF00FD28B → 0xF00FD28E, a Breaching Torch −9), or 0. It is never a
    controller, loadout holder, pawn, body, ability or secondary item, deployable, map object (`62 73 85 FE`) or another
    introduced object (`s1_parent.py`, `s5_mapparent.py`). Its flag byte varies (0, 1, 3).
  - **No property link from a placed object to a player.** Its ref appears only as the header of object-stream packets
    (`[ref][00 00 00 00][length][60 73 85 FE ...]`), never as a property value in a player's records; a two-step link
    search from the object and from every entity numbered ±16 from it reached player entities only by coincidence
    (`s2_graph.py`, `s3_sanity.py`, `s7_sibling.py`; the link index itself finds all 10 controller → pawn links).
  - The secondary item entity (`SECONDARY_ITEM_HASH`) has no introduction packet, so its resource id can't name the
    secondary the player took (`s8_uses.py`).
  - **Charge counters against placements** (`s9_counterlag.py`, named gadgets on 12-17 and 12-21): the owner's counter
    drops +1 to +5 s after the object appears on the movement clock (abilities median +2.5 s, n = 222; e.g. Black Mirror
    +1.2, Razorbloom +2.6, Kóna Station +5.1), the late-stream lag plus the time the placement takes. Too spread to pick
    one owner when several players use gadgets together.
  - **Carry rules can't name them** (`s8_uses.py` over 638 archived rounds → `s8_all.jsonl`, `s10_name.py` →
    `s10_name.txt`): candidates = players whose secondary counter dropped −1..+6 s around the object, plus the nearest
    player; a secondary "covers" a sighting when a candidate's operator can carry it. Most sightings have one candidate
    operator, who carries two secondaries, so the top two tie at 100%; the few types one rule names, the other names
    differently (e.g. `0x37802cc903` Impact Grenade by counters, Deployable Shield with the nearest player). Many of the
    types are `0x37802C...` (gun-family) ids. Nothing named.
  - **stats.cc's saved loadouts** (`round_players.secondary_gadget_id` / `primary_gadget_id` → `loadout_items.name`,
    every player every round): `s11_truth.py` → `s11_truth.txt`, 106 rounds of the 18 matches matched by the header's
    `id` = `matches.match_id` and round index.
    - **Step 8's named types confirmed:** for every named placement the owner's primary gadget in stats.cc is that
      gadget, about 540 of 540 (Razorbloom 42/42, Black Mirror 40/40, Rtila 34/34, Surya 28/28, T.R.I.P. 28/28,
      Grzmot 27/27, X-KAIROS 27/27, ...). "Extra Secondary Gadget" (1) was a Barbed Wire carrier.
    - Unidentified types against the nearest player's secondary that round: mostly mixed (the nearest player is often
      not the owner); a few consistent, too few to name yet: `0x37802d1eb4` Nitro Cell 6/6, `0x3b075fd9f5` Impact EMP
      5/5, `0x69f5830250` Bulletproof Camera 5/5, `0x6588e0e4f4` Bulletproof Camera 7/8, `0x37802cce42` Nitro Cell 4/4.
  - **stats.cc's damage items for secondaries** (`s12_items.py` → `s12_items.txt`): Barbed Wire `0x37802d1205` (41 of
    41 hits by a wire carrier), Nitro Cell `0x37802d1233` (31/31), Impact Grenade `0x37802d122c` (18/19), Frag
    `0x37802d1224` (16/16), Claymore `0x37802d1211` (5/5), Smoke's gas `0x54160a8450`, fire `0x4f0ff3f201`. None of these
    ids is in any introduction packet (41,243 packets, 111 rounds, `s13_itemids.py`) or anywhere in two round bodies
    as 5 bytes (`s14_where.py`); only placed objects' own ids are (Razorbloom's object `0x55192e34c1` 8 times). So the
    game names the damage source with a different id from the object.
  - **Open:** a better owner for unidentified objects (the nearest player is too often someone else); then the loadout
    tally above names them.
  - 2026-12-26, on the frame clock (`s15_counterlag_frames.py` → `s15.txt`): the owner's charge counter now drops a
    **fixed, type-specific delay** after the object appears: Black Mirror 0.0–0.6 s (n = 26), Surya Gate 0.0–2.4 s,
    Prisma 1.1–2.3 s, Grzmot 1.1–4.9 s, Entry Denial Device 2.4–3.2 s, Active Defense 3.5–5.2 s, Kóna Station 3.3–5.2 s
    (on the old clock the same spread was −3.7 to +5.9 s overall). It is the placement animation. Untested next: learn
    each unidentified type's delay from its sightings, then the player whose secondary counter drops at that delay is
    its owner, and stats.cc's loadouts name it. Untested: whose secondary counter drops within the s9 window AND whose loadout has a
    matching secondary, on the 106 labelled rounds.

**2026-12-26: secondary gadgets solved for most operators. Each charge is its own item entity, and its id names the
gadget and the operator.** Scripts and outputs: `D:\R6_Archive\reports\replay_re\utility_2026-12-26` (u1–u30).
- **The replay's own loadouts** (`integration/loadouts.py`, u5–u7): each player's secondary item records carry a value
  that names the gadget. On the 1,037 labelled player-rounds: named from the value 839 right / 18 wrong (97.9%), by
  elimination over the operator's options 71 / 21, unknown 88 (Smoke Grenade, Impact EMP and Breach Charge have no
  value yet; Stun Grenade's is weak). Without the options (what the importer has): 850 right / 39 wrong, 148 unknown (u29).
- Tried first, and not enough: naming the unidentified placed objects by vote of the nearest player's secondary (u12: 76
  families, 50% of 6,549 objects). Against stats.cc's damage hits only 3 of 61 had such an object within 4 m (u10, u13),
  and that is how the real answer showed up:
- **Every item a player carries is created at round start, parked at (0, 0, −100)** (u16, u17): each gadget charge, the
  guns, the defuser. In the hand it gets offsets under 1 m (flag 0x0280); thrown or set down it gets world packets
  (0x0380: position + rotation quaternion): the flight and where it rests. A Nitro Cell's track ended at (76.95, −1.26,
  6.02); stats.cc's source point for its hit was (76.95, −1.26, 6.27). stats.cc's damage "source" is the gadget, 5–10 m
  from the thrower (u14).
- **Owner = the player at the item's first world packet** (u18): on stats.cc's 80 secondary-gadget hits (wire, Nitro,
  Impact, Frag, Claymore) the item at the hit was found for 78, and its owner by that rule was stats.cc's instigator for
  77 (98.7%; median 1.06 m from the release point).
- **The intro packet:** after the transform, `00 01 00 00`, a class hash (0x16F69084 thrown: Frag, Nitro, Impact and some
  abilities; 0x9A86604C placed: wire, claymore, ...), then the resource id. **The id is that operator's own version of the
  item**: Smoke's wire 0x37802D1FFA, Doc's 0x37802D199B, Thunderbird's 0x5BC519D25B, Sledge's Frag 0x37802D1FB9,
  Deimos's 0x5DCA74F230, Ela's Impact 0x5FA0D3BC7D, Azami's 0x5845D29481. So one id gives the gadget and whose it is.
- **The table** (`integration/item_ids.py`, generated by u23 from the whole archive, 79,777 item sightings with an owner,
  leaving out the 18 stats.cc games): an id is named when its items' owners are one operator (≥ 85%), that operator's
  loadout is one secondary (≥ 85%, rounds the loadout reader can't name counted against it), and an always-carried item
  (an ability) would show that secondary in that many of the operator's rounds by chance under 1% (binomial over distinct
  player-rounds at the operator's own share of it), in ≥ 5 rounds. 93 ids named.
- **Test on the 18 stats.cc games** (u24, which the table never saw; but the rules were adjusted after seeing its errors,
  so it is no longer blind): gadget = the owner's stats.cc secondary for **561 of 562 decoded items (99.8%)**; of the 80
  damage hits, 57 found with the right gadget and owner, 1 wrong owner (a Sentry Nitro thrown at the same spot as a Kaid
  Nitro, a second apart), 22 not found (no id yet for that operator's gadget). Earlier versions on the same test: strict
  95% shares 455/461 (98.7%) with 46/80 hits found; 85% shares without counting the loadout reader's unknowns 678/696
  (97.4%), 64/80 hits — the errors were systematic (Fuze's Cluster Charge as "Hard Breach Charge", Kali's lance as
  "Claymore": their other options have no loadout value, so only one kind of round was labelled at all).
- **Step 8's ability table was wrong for several ids**: they are that operator's secondary, with strong contrast. Thorn
  0x55A4F06DF2 "Razorbloom" = Barbed Wire 473/473 (she takes wire 69% of rounds); Castle 0x406AB189D0 "Armor Panel" =
  Proximity Alarm 209/209 (54%); Kaid 0x5B0C40BA39 "Rtila" = Nitro Cell 131/131 (stats.cc Nitro hits came from it);
  Rook 0x406AB189D6 "Armor Pack" = Proximity Alarm; Azami 0x5845D29481 "Kiba Barrier" = Impact Grenade 173/173; Aruni
  0x41BDCE53D1 "Surya Gate" = Barbed Wire; Mozzie 0x37802D1E1F "Pest Launcher" = Nitro Cell; Doc 0x37802D199B "E-HEAL"
  = Barbed Wire 217/217; Twitch 0x4E1C8846F0 "Shock Drone" = Claymore. 358 of decode_gadgets' records in the u8 run
  carried these ids. Step 8 named ids by which operator was in the round, which an operator's own secondary also passes.
  `integration/gadgets.py` now checks `item_ids` first. Gadget damage credit unchanged on the 18 matches (118 right / 65
  wrong player / 50 nobody, u30; trap credit is protected by each trap's damage range).
- **Uses per round fit the charges**: wire mostly 2 (67 of 78 player-rounds), Frag 1–2, Proximity Alarm 2, Impact 1–2.
- **Coverage** (u27, u28, labelled player-rounds): the gadget the player took has a known id in 87% of defense rounds and
  35% of attack rounds; every option known for 29 operators (77% of defense rounds, 13% of attack).
- Built: `integration/secondary_items.py` (`decode_items`), fire record version 11 ("items", "secondaries"), Stats tab
  Utility table and "Secondary gadgets" moments; a round counts only where the gadget taken has a known id.
- **Live 2026-12-26** (307dadb). Stick: copy refreshed (backfill 1,375 rounds, 0 failed; gadget lists 1,286), 1,286 rounds
  with 6,783 items (6,745 with an owner); damage, hits, friendly fire, gadget damage, first carriers and every table
  unchanged (`D:\R6_Archive\stick_utility_2026-12-26\check.txt`); written back with `matches.db.bak-utility-20261226`;
  stick app rebuilt with the new modules. Server: deployed, copy refreshed (453 rounds), checked the same way, swapped
  in (backup `matches.db.bak-utility-20261226`, integrity ok, 78 matches / 463 rounds), 452 rounds with items.
- **2026-12-27, what they did: secondary damage credited to the item** (`u36_cache.py`, `u37_item_probe.py`,
  `u38_score.py`). On stats.cc's labelled hits the true item sits close: wire within 2.6 m of the victim (any time after
  it was set), Nitro within 4.6 m, Frag 3.3, Impact 5.1 (the hit −2 to +2.4 s from the throw ending), claymores within
  2 m. Of 152 hits from abilities, gas and fire, 4 had an enemy item that close. `gadget_damage.credit` now tries the
  round's items first (`ITEM_REACH`), and a wire tick goes to the wire even while someone shoots (`ITEM_OVER_SHOT`):
  labelled secondary hits **47 → 75 of 88 right** (wrong 19 → 8, nobody 22 → 5); gun credit unchanged (1,760); other
  gadgets unchanged. Letting Nitro (or every item) beat a shooter took 10 (16) real bullet hits wrongly: not used. The 5
  left uncredited are operators without a known item id. Fire record version 12. **Open:** abilities' damage (46 wrong
  of 145) and the remaining 8.
- **Live 2026-12-27** (4bdd2a9): server (453 rounds; gun damage −458, gadget damage 9,497 → 11,365; tables unchanged;
  backup `matches.db.bak-itemcredit-20261227`) and stick (1,375 rounds, 0 failed; gun damage −917 (0.09%), gadget
  33,707 → 37,559; friendly damage 11,455 → 11,402, drops now given to an enemy item at the victim; written back with
  the same backup name; app rebuilt). Checks in `D:\R6_Archive\{stick,server}_itemcredit_2026-12-27\check.txt`.
- First outcome numbers (`u40_outcome.txt`, stick): Elijah's claymores 444 used, 2,262 damage credited (5 a use); his
  Nitro 71 used, 453 (6 a use); wire 102 used, 72. Damage only: kills go to the feed's killer, impacts that open hatches
  and wire or Nitro that deny a space score 0, so this is not yet "what it achieved". Open: kills by gadget, breaches by
  impact (walls.py), and denial.
- **2026-12-27, gun or gadget: one test for every drop** (Elijah: an item that can take a drop from a shooter at the same
  moment is an inconsistency he won't live with). Scripts and outputs in
  `D:\R6_Archive\reports\replay_re\utility_2026-12-26\` (u41–u49).
  - Tried: does the health write say what did the damage? (`u42_hp_record.py` → `u42_hp_record.txt`, all 2,012 labelled
    hits with a place.) **Showed: no.** The record holding the health property carries the same five properties for
    bullets, explosions, fire, gas, wire, falls and melee (health, `0xFBBF9D08` float, `0xA5F688E7` state 2–4 when
    dead, `0xC9527BDD` float, `0xD961FC99` flag), and no u32 in the 200 bytes after it is typical of bullets or of
    explosions. Open: a type field elsewhere (the late stream around the write, a separate damage event).
  - Tried: stream distance from the closest enemy shot to the drop (`u41_conflict.py` → `u41_conflict.txt`).
    **Showed:** a bullet's health write sits beside its shot (bullets: median 180 bytes, 90% within 554, 95% within
    953), a secondary gadget's far from any (median 2,538; abilities 1,299). On the 25 non-fatal drops where an enemy shot
    and a *different* enemy's item both fit (`u44_features.py` → `u44_features.txt`): "item when the shot is over 600
    bytes away" 23 right (the shooter always, the live rule: 15; the item always: 10). The two it misses: an Impact whose
    health write is 128 bytes from a real shot (same moment, still open), and a 5-point hit stats.cc files as another
    gadget. A gun-amount check (the shooter's gun's amounts learned from its clean hits in the match) told nothing: too
    few clean hits per gun.
  - Tried: when an item goes off (`u45_item_refs.py`, `u46_went_off.py` → `.txt`). **Showed:** a Nitro keeps getting
    world packets until ~0.6 s before it goes off (thrown at 39.8 s, still at 66.6 s, stats.cc hit at 66 s), a Frag or
    Impact gets its last at the blast, so the item's last world packet (`t_rest`) is its blast time for these three; a
    labelled hit lands 0.1–1.6 s after on the late clock. After the last world packet a movement-stream record names
    the item's ref after `[X][00 ×6][Y][00]`: for Nitro / Frag / Impact the first with Y ≠ 0 comes 0.02–0.6 s after
    (median); claymores get one at the trigger (placed 93.9 s, record 129.18 s, stats.cc hit 129 s). The pattern also
    matches other records (several per item, and Y = 0 ones), so it is not used yet — open: the exact record layout.
    A tighter time window from this (blast −1 to +2 s instead of −2.5 to +3) changed nothing and cost one hit (u47).
  - **Built** (fire record version 13, `9f06bde`): `gadget_damage.SHOT_TIE_BYTES = 600` — an item takes a drop from a
    shooter only when the drop is not tied to a shot (wire ticks still always go to the wire); `item_kill` — a killing drop
    goes to the killer's own item, counted in `gadget_kills`, when it fits and the drop isn't tied to a shot of theirs (a
    hit the replay never wrote counts as tied when they fired in the window); `own_item` / `OWN_ITEMS` — a drop the
    victim's own side's Nitro, Frag or Impact explains (not wire or claymores: they don't hurt their own side) is
    friendly damage, the victim's own is `self_damage`. Full attribution on the 18 matches (`u47_score.py` →
    `u47_score.txt`): labelled secondary hits 75 → **81 of 88**, own-side secondary hits 3 → 5 of 7, other gadgets
    71 → 74 of 145, bullets unchanged (1,760 right, 69 wrong, 11 nobody); 400 to 1000 bytes all score the same.
  - **Kills by gadget** (`u48_kill_kind.py` → `u48_kill_kind.txt`): killing hits booked to the killer's decoded item:
    19, 18 right (17 explosives, 1 wire; the wrong one a 2-point finishing tick stats.cc calls a bullet); the older
    trap/use guesses: 15, 13 really gadgets. 28 of the 34 labelled explosive kills are booked as gadget kills; the other
    6 have no evidence and stay unknown (never counted as a gun kill). 13 killing bullets have no shot of the killer's in
    the replay at all and are booked as unknown, not as gadgets.
  - **Breaches by secondary items** (`u43_item_blasts.py`, `u43b_blast_stream.py`, `u49_broken_kind.py`): the destruction
    stream (`walls.object_updates`) names the item's own entity as the cause of every surface it broke: on 60 rounds
    35 of 47 Impact Grenades, 15 of 26 Frags, 10 of 34 Nitro Cells, 4 of 4 Breach Charges, 1 Observation Blocker. Their
    resource ids are generic per explosion (Frag 0x7F1A5C26E, Impact 0xA75A5C2FE, Nitro 0x7F1A5C256, Breach Charge
    0x7F1A5C257). The first update comes 0.07–0.1 s after the blast; about half sit outside a frame block, so they are
    timed by the movement clock's fallback. `secondary_items.broken_by` / items' `"opened"`, `"t_opened"`. **Open:**
    hatch or floor versus wall — every destructible object's rotation is a yaw only (one local axis vertical), so the
    record can't tell them apart; untested: the object's height against the floor levels, or its size.
  - Stats tab Utility table: damage done, kills, walls and floors opened, from the secondaries of the rounds that can be
    read. **Open:** denial (wire, shields, claymores keeping a space shut) is not measured: it needs each placed item's
    lifetime (when it was destroyed or picked up), which is not decoded, and stats.cc's siege.db has no gadget
    destruction or pickup table (its tables: damage, death, down, defuser, bans, loadouts), so there is no ground truth.
    Untested: the post-rest Y = 0 record as "destroyed"; enemy positions within a radius of a live item.
  - **Live 2026-12-27** (9f06bde). Server: deployed (container ENRICH_VERSION 13), copy re-read (453 rounds, 0 failed),
    only fire records changed, tables and player_round_stats unchanged; gun damage −1,153 (0.3%), gadget 11,365 →
    12,338, friendly 3,200 → 3,380, self 107, 65 gadget kills, 551 items opened 1,803 surfaces; swapped in (backup
    `matches.db.bak-v13-20261227`, integrity ok, 78 matches / 463 rounds, healthy). Stick: 1,375 rounds, 0 failed, same
    checks; gun damage −3,045 (0.3%), gadget 37,559 → 39,855, friendly 11,402 → 11,901, self 1,291, 196 gadget kills,
    1,468 items opened 4,807 surfaces; written back with the same backup name. Checks:
    `D:\R6_Archive\{stick,server}_v13_2026-12-27\check.txt`.
  - Elijah's outcomes (`u50_outcome_v13.py` → `u50_outcome_v13.txt`, stick): claymores 444 used, 6.0 damage a use, 18
    kills (everyone else in these rounds 5.8 a use, 3.3 kills per 100); Nitro 71, 7.6 a use, 5 kills, 34 surfaces opened
    in 13 uses (everyone else 20.4 a use, 14.8 kills per 100 — mostly enemies and pug players, so not a like-for-like
    comparison); Frag 36, 7.2 a use, 3 kills, 22 opened something; wire 102, 75 damage, 2 kills; self damage 51.
- **2026-12-27, denial** (Elijah's definition, his message 2026-12-27: (1) an enemy turns back or reroutes at the gadget,
  (2) any delay, even one second, (3) a utility or time cost to clear it, (4) damage, slowing or a kill from it,
  including setting up a teammate's kill, (5) an entry left unused while it stood; intel counts too; every defensive
  gadget, electricity included; 95–100% or flag it). Scripts and outputs: `D:\R6_Archive\reports\replay_re\denial_2026-12-27\`.
  - **A placed gadget's destruction is in the replay** (`d1_lifetime.py`, `d2_flags.py`, `d3_destroyer.py`,
    `d5_alive_check.py`, the four stats.cc nights, ~200 rounds). About a second after it is set down an item gets an
    "armed" packet (flag 0x4C0, or 0x480 then 0x440: `01 04 <8-byte id> <ref>`). When it is destroyed it gets one
    packet with flag bit **0x800** (wire 0x880 `00 40 <ref> 00000000 <n>`, alarm 0x840, shield 0x8A0, camera 0x890).
    Flags with any of the top four bits set (0x1FC0, 0xFF60...) are round-start state dumps, not events. Checks: an
    enemy Frag, Impact or Nitro going off within 3 m of a wire, shield or alarm is followed by its 0x800 packet 0.1–0.3 s
    later in 6 of 6 cases; **none of stats.cc's 39 wire hits came from a wire after its 0x800 packet** (20 before it,
    19 from wires never flagged; 5 hits had no item at the source point). Flagged on those nights: wire 47 of 165,
    alarm 8 of 40, shield 5 of 44, camera 11 of 37. A wire whose packet came with an enemy within ~2 m (most of them)
    fits being meleed. Built: `secondary_items.destroyed_at`, items' `"t_destroyed"` for `DESTROYABLE` kinds (wire,
    shield, alarm, camera). Not yet re-read into the stored databases.
  - **Not the same meaning everywhere:** claymores never get the bit (0 of 58; their trigger is the u46 record). For
    thrown abilities the item entity is only the projectile: every Gu gets the bit the moment it lands (15 of 15),
    Hibana's pellets when they go. Frost's Welcome Mat gets it when it catches someone (below). Camera destruction is
    not checked against anything yet (no blast on a camera in the labelled set), so cameras are not counted.
  - The entity named in the 0x800 packet is not the destroyer's gun (0 of 74 resolve through `shot_owners`), not a
    player in all but 3 cases; who destroyed it comes from positions and blasts instead (`d4_destroyer_gun.py`). Open:
    what that entity is.
  - **Mat catches checked** (`d8_mat_check.py` → `d8_mat_check.txt`, every Frost in the cache): a mat's 0x800 packet at
    its rest time with an enemy within 1.5 m = caught. 44 of 46 such enemies lost health at that moment or died within
    15 s (95.7%). 14 mat packets had no enemy near (mat shot or meleed, untested).
  - **The measure** (`d6_cache.py` → `d6_cache.jsonl`: every archived round with LightningMusic6, 1,397 read, 1,310
    after de-duplication, 655 attack / 655 defense; `d7_denial.py` → `d7_denial.txt` / `.json`, `d7_summary.txt`,
    `d9_followup.py` → `d9_followup.txt`):
    - counted (meets the bar): **hurt** = a non-bullet hit credited to the owner with the enemy within the gadget's
      reach, given to the owner's nearest gadget only; wire only for wire-sized ticks (≤ 15; one 95-point "wire kill"
      was a bullet with no shot in the replay); **caught** (mats, above); **cleared** = the 0x800 packet with an enemy
      within 3 m on its floor, or an enemy explosive going off within 4 m inside 1 s; wire, shield and alarm only.
    - flagged, not counted: **cleared from range** (an enemy within 20 m on its floor who fired that second facing it
      within 25°); **destroyed, by whom unclear**; **turned back** = an enemy closed from 6 m+ to within 2.5 m, was not
      hurt and did not clear it, and was 6 m+ away again within 8 s on the side they came from (entry and exit within
      60°), alive, while it stood — positions can't say why, and walls are not known, so a gadget behind a wall looks
      the same; **Kaid claws**: a hard breach (Exothermic Charge, S.E.L.M.A.) within 2.5 m of his claw that never opened
      a wall.
    - not measured: (5) unused entries (no entry map); intel (alarm and camera alerts not decoded); Gu, Volcán and other
      ability damage (no non-bullet hit sits near his Gu at all; fire credit is 74/145 right, below the bar); delay as a
      number (the time an enemy stood at a wire before clearing it is in the output, but nothing says how long they
      would have taken without it).
  - **Elijah's numbers** (stick copy, all archived rounds): wire 98 placed: 16 cleared by an enemy at it, 1 by an enemy
    Frag, 5 hurt an enemy (2 finished one), 11 destroyed by someone unclear, 1 shot from range (flagged; it was the gas pipe, see Elijah's answers below); 6 of the 17
    enemies who cleared one (at it or by Frag) died within 15 s (3 to him, 3 to teammates). Welcome Mat 325: 22 catches; 9 of the caught died
    within 15 s (5 to him, 4 to teammates). Claymore 446: 18 enemies hurt, 17 killed by it, 1 more killed by a teammate
    within 15 s. Thorn's Razorbloom 149: 1 kill. Turned-back candidates (not counted): Gu 94 enemies, Volcán 47, mat 31,
    claymore 31, alarm 19, Razorbloom 13, wire 10, camera 3. Claws 445: no failed breach found next to one; 9 hard
    breaches opened beside his claws. Cameras 178: 104 got the 0x800 packet, 8 with an enemy at or facing it — not
    counted until the camera flag is checked.
  - **Candidate rounds sent to Elijah to confirm** (`d7_candidates.txt`): 2026-12-21 Nighthaven Labs r4 (Flores
    claymore kills the enemy Warden), 2026-12-16 Chalet r4 (Thunderbird: one wire cleared by the enemy Montagne at it,
    another hurts the enemy Sledge to 18), 2026-12-16 Consulate r8 (Frost mat catches the enemy Ying), 2026-12-21 Bank r2
    (Tachanka wire: the enemy Blitz near it 11 s, then shoots it from 6 m), 2026-12-21 Fortress r2 (Thunderbird wire: the
    enemy Jackal comes within ~2 m three times and backs off; turned-back candidate). His answers are the ground truth the
    turned-back measure doesn't have.
  - **Open:** what the 0x800 packet's entity ref is; the camera flag; claymore lifetime; Gu triggers (the landed mine
    isn't a tracked entity: find it); claw state and why no breach beside a claw failed; alarm and camera alerts (intel);
    entries (needs door and window positions per map); a check of "turned back" against Elijah's answers or video.
  - **Elijah's answers, 2026-12-27 (later the same day).** Round 1 (claymore kill on a flank: "exactly what it was
    supposed to"; a claymore is partly intel, mainly a kill), round 2 (the wire broken is intel too: "you can hear
    that"; the Sledge damage counts) and round 3 (mat catch) confirmed. Round 4: "you can't shoot barbed wire", probably
    the gas pipe. Round 5: check the walls. A: look at walls, teammates and other gadgets first, show as possible (b).
    B: (c), camera or alarm intel only when a teammate called it. C: his claws go on walls that matter; attackers EMP
    them, or a teammate or a Twitch drone gets in; judge a claw by "is it placed, and in a logical-looking position".
    Hard breaches: Ace's and Hibana's are thrown and can be intercepted, destroyed by electricity, or shot; a Thermite
    charge on an electrified wall is destroyed as soon as the placing animation ends. Turned back: the map data should
    say where walls are; an educated guess from the raw data is fine.
  - **Bank round 2 (match 231): the gas pipe, confirmed** (`d14_props.py`; packets dumped inline). The prop
    `61E910A0E8` (one of Bank's three on the g11 list, at (-38.8, 19.0, -3.8)) sits 1.5 m from his wire. It takes hit
    packets (`60 73 85 FE`, flag `0x0140`) at 61.47–61.83 s and 68.46–68.50 s, which line up with the enemy Blitz's
    bursts (late stream 62 s and 69 s; at 69 s nobody else fired), then a **`0x0880` packet at 68.54 s: the same tick as
    the wire's own 0x880**. A teammate's alarm 2.6 m away went at 68.58 s. So the set-off of a prop is the 0x800 bit on
    the prop's own change packet, and "shot from 6 m" was the Blitz shooting the pipe, not the wire. Over every
    destroyed gadget of his (148 in 140 rounds: wire 32, camera 109, alarm 7) a fixed object set off within 4 m and
    0.3 s explains exactly this one. Bank's other prop `61E910A0E2` sets off the same way (0x0880 at 98.03 s, same
    round). Fixes to the measure: "shot from range" is dropped for wire and cameras (Elijah; bulletproof); the Bank wire
    counts as cleared by an enemy (the pipe). Wire cleared by an enemy is now 18 (16 at it, 1 Frag, 1 gas pipe).
  - **Fortress round 2 (match 236): not credited, stays possible** (`d13_fortress_pic.py` → `d13_fortress_r2.png`,
    walls decode inline). The Jackal paces one corridor (x -56 to -65, y 99–101) and turns at its west end three times,
    2.3 m from the wire. Elijah reinforced the wall right there in prep (38–50 s, three reinforcements along x -64.3,
    y 93–96); the attackers' Ace blew that wall from 184 s (0:41). On the drawn plan the wire is past a line of breakable
    surfaces from where the Jackal turned. The Bandit killed him from behind at 1:00. "Held by the reinforced wall plus
    wire" and "holding an angle" fit equally; positions can't decide.
  - **A wall test from where players walked: not at the bar** (`d10_walls.py`, `d10b_walls.py` → `d10_walls.txt`,
    `d10b_walls.txt`). Every 4 Hz track in the cache marks the 0.25 m cells it crosses, per map version; a straight line
    is "blocked" if it crosses a run of never-walked cells. Checked on 15,472 real gun hits (which need a clear line,
    wallbangs aside) against random same-floor pairs at the same distances, built on one half of the matches and tested
    on the other: walked cells alone call 57–61% of real hit lines blocked (random pairs 81%); widened one cell plus the
    lines of the other half's hits, 15–17% (random 43–46%); widened two cells, 5–7%, but then random pairs drop to
    19–21%, i.e. real walls are being erased. An unwalked spot is not a wall (furniture, open floor nobody crosses). Not
    used to judge turned-back. **Next for walls:** bullet impact records (they name solid geometry, see "Map state and
    map data"; a position per impact would trace walls directly) — untested.
  - **Thermite charges killed without blowing: found** (`d11_charge_flags.py` → `d11_charge_flags.txt` on 7 rounds,
    `d12_charge_kills.py` → `d12_charge_kills.txt` / `.json` on all 347 charges in 270 rounds). After the charge's
    placed packet (0x03C0) comes an armed packet about 2.3 s later (0x0480 with first byte 01, or 0x0680); a charge that
    dies without going off then gets **a second 0x0480 packet whose first byte is 00**. Over all 347: the 281 that opened
    a wall never got it; the 43 that got it never opened one (23 had neither). Seconds from armed to killed: 0–5 for 39
    of 43. The packet's entity ref is not the claw (0 of 7), so the cause is read around it: a Kaid claw standing within
    2 m (placed before, not destroyed before: 7, all enemy claws, 0.5–1.9 m); the Thermite dying within 3 s before (2);
    unknown 34, of which 21 had Bandit on defense (his batteries aren't decoded as gadgets yet) and 12 had no
    electricity at all (a defender's grenade or C4 on the charge, or something else: untested). Border 2026-10-26 r1
    shows Elijah's sequence exactly: the claw kills the first charge (61.2 s), the claw gets its own destroyed packet
    (0x8C0, 66.6 s), the second charge opens the wall (72.8 s). Claws get the 0x800 bit too (0x8C0): 25 of his 436.
    **None of the 43 killed charges was next to one of Elijah's claws.** Not checked: Ace's S.E.L.M.A. (75 in the
    cache; its walls are credited by another resource, so `opened` is unreliable there) and Hibana's pellets.
  - **Claw spots, first look** (`d15_claw_spots.py` → `d15_claw_spots.txt`): the nearest wall or hatch reinforced that
    round (stored walls decode; a reinforcement's spot is the reinforcer + 0.8 m along their facing, ~0.5 m out). His
    claws: 64% within 2 m of one (278 of 436: hatch 181, wall 97), 27% with none on or near their floor. Everyone
    else's: 79% within 2 m, 9% none. His "none" claws bunch on Coastline (27) and Sept–Oct matches, which points at the
    reinforcement reading there as much as at placement. Not a verdict; not shown to anyone as one.
  - **Elijah's answers D and E (2026-12-27, later), plus a web check of the base mechanics** (his ask: look base
    mechanics up first, ask him only when sources disagree or the data doesn't fit). Wire up close: melee is the usual
    way (explosives are limited and hurt the user). Wiki ([tomclancy.wiki.gg Barbed Wire](https://tomclancy.wiki.gg/wiki/Rainbow_Six:Barbed_Wire),
    siege.gg): wire is immune to bullets, two melee hits or an explosive. Charges: electricity (Bandit, Kaid) is the
    normal way; Mute's jammer stops one being set off (Y10S4 designer notes: radius 2.475 m; Ace's S.E.L.M.A. is not
    affected); Tubarão's Zoto freezes one for ~10 s (Ubisoft Deep Freeze guide); a stopped or frozen charge can then be
    shot, meleed or blown up; a single shot or explosion ruins a charge before it goes off (2015 Ubisoft spotlight); its
    own team can shoot it by accident. One battery powers only the reinforced section it is plugged into, not the next
    one (Rainbow Six fandom wiki); Thatcher's EMP turns batteries off for ~10 s.
  - **Bandit's battery: found** (`d17_bandit_battery.py`, `d18_bandit_search.py`, `d19_battery_test.py` → `.txt`/`.json`).
    d17's first candidates (0x37802D17CF/D1, 0x6588E0E4FF, from step 8's g8_asset_assoc.txt) were already listed as
    **his death drops** (gadget_types.DEATH_DROPS: they fall at his death spot) — check DEATH_DROPS first. d18 searched
    every unnamed object in 40 Bandit rounds vs 40 without: **0x5917D2F8F3** is in 38/40 Bandit rounds and 0/40 others,
    Bandit within 1.5 m of it in 114/115 sightings. On 96 Bandit + 40 control rounds (d19): 316 placements in 88 Bandit
    rounds, 0 in control; Bandit within 2 m at 314/316. It sits on the floor at the wall's foot: ~1.4 m below and
    0.67–0.8 m across from a charge on the same wall. Its packets follow the charge's pattern (`d21_battery_flags.py`):
    intro 0x1FC0, set down 0x03C0, on ~2.3 s later as 0x04C0/01, 0x06C0/00 or 0x0440/xx, 0x0380 (looks like picked up),
    0x0880 destroyed. Not in gadget_types yet.
  - **Electricity kills on charges, by timing** (`d22_battery_state.py`, `d23_electric_timing.py` → `.txt`/`.json`,
    165 rounds). A charge killed by a battery gets its kill packet **0.035–0.074 s after the battery's switch-on packet**
    (Bandit puts it down after the charge goes on: 10 charges in 8 rounds), or **0.03–0.04 s after the charge's own
    armed packet** while a battery within 2.5 m is already on (2 more). No charge that opened a wall has a battery
    switch-on in the 0.1 s before its armed packet (1 at 0.10 s was a placement 0x03C0). So **12 of the 34 "unknown"
    are Bandit, proven by timing**. Two more died 0.07–0.12 s after a battery's own 0x0880 (one blast took both? open).
    A battery "on" beside a charge does not stop it opening: 24 charges opened with a battery on within 2.5 m and no
    0x0880, so on/off for a wall is not read yet (adjacent section, Thatcher EMP, or pickup: open). **Claws: the
    distance credit is withdrawn to "possible".** Claws send 0x0440/0D status packets every few hundredths of a second
    (29 opened charges had one within 0.1 s of arming), and charges with a standing claw within 2 m split 7 killed /
    13 opened, so distance proves nothing; the 7 "claw" kills above are possible, not credited. (2 of the killed had
    0x0420/0D instead of 0x0440/0D: open.)
  - **Other causes of the 34 + the 23 with neither** (`d16_charge_causes.py` → `d16_charge_causes.txt`): a defender
    Impact Grenade came to rest 0.5 m away 0.1 s before one kill (Dec 10, match 126 r2: credited as a blast); 3 killed
    charges had a Mute jammer standing within 1.5–1.7 m and died 6–33 s after arming (jammed, then destroyed: possible;
    one was Elijah's jammer, match 99 r6, 1.5 m); defenders fired 19 shots in the kill second of one (match 93 r13:
    possible shot). Tubarão's canister is not decoded (2 Bandit+Tubarão rounds and 2 "neither" Tubarão rounds wait on it).
    Tally of the 43 kills now: Bandit by timing 12, claw possible 7, jammer possible 3, blast 1, battery-destroyed-same-tick
    2, Thermite died 2, unknown 16. The 23 "neither": 6 never armed and 2 more lost their Thermite within 10 s (not read as
    denial); 3 had a jammer within 2.5 m (jammed: possible); 12 open (across all 23, Kaid was on defence in 7 rounds and
    Tubarão in 3).
  - **The two "battery destroyed on the same tick" were EMPs, not blasts** (2026-12-27/28, `d24_battery_blast.py` →
    `d24_battery_blast.txt`; Elijah guessed Kali or a frag). In both rounds item 0x59EF4B63B5 came to rest 0.7–2.2 m from
    the batteries ~0.1 s before their 0x0880, and the batteries got a second 0x0880 9.0 s (match 151 r5) and 8.5 s
    (match 110 r1) later; the charge died 0.07–0.12 s after that second one. So 0x0880 there is the battery switching
    **off**, and the second one is it coming back **on** (the Impact EMP lasts 9 s within 2 m, siege.gg / Ubisoft;
    Thatcher's 15 s). Both charges are Bandit kills by timing: **14 of the 34, not 12**. Match 151 r5 (Chalet): Elijah
    (Montagne) EMP'd two batteries at 96.3 s; Thermite's charge armed at 103.9 s, the batteries came back at 105.4 s and
    killed it; his second EMP at 109.6 s covered the next charge, which opened the wall (4 surfaces) — the first one was
    placed ~7.6 s into the 9 s, the second ~3.3 s in. Match 110 r1 (Nighthaven): an enemy Montagne EMP'd Elijah's (Bandit)
    battery at 67.9 s; it came back at 76.4 s and killed the charge armed at 74.1 s. Ubisoft's Shifting Tides guide names
    batteries and jammers as "prime targets" for Kali's lance: not seen in these two.
  - **0x59EF4B63B5 = Montagne's Impact EMP Grenade** (`d25_emp.py` → `d25_emp.txt/.json`, 114 Montagne-attack rounds +
    60 without): thrown in 9 Montagne rounds (17 throws), 0 control rounds; Montagne nearest at release 13/17. The replay's
    loadout value doesn't name it (integration/loadouts gives None for 8 of the 9), so it came in by hand:
    `item_ids.py` (u23_build_ids.py's new HAND list, with its evidence).
  - **The 0x0880 bit by kind** (d25, 617 placed items in 174 rounds): wire 68 with it, all once; shields 8, once;
    alarms 5, once; **batteries 26: 12 twice, 9 s apart (6) or 15 s (6)**, 9 with an Impact EMP within 3 m at the first;
    **cameras 29: 17 got it again 1–66 s later**, never near an Impact EMP. So for wire, shields and alarms it still
    reads as destroyed; for batteries it is off (EMP) and on again; for cameras it is something else (the camera's own EMP
    pulse? open) — **cameras are out of `secondary_items.DESTROYABLE`**, and the "camera 109 destroyed" in Elijah's
    earlier denial numbers is not a destroyed count. Built: batteries get `"emp_off"` = [[off, on], ...] and `"t_off"`
    for a last switch-off with no partner when the round ran ≥ 16.5 s on (destroyed, or its wall opened: in 151 r5 a
    battery went off for good at 109.7 s next to the charge that opened the wall at 112.9 s; the replay doesn't say
    which). Open: what a camera's 0x0880 is; whether a battery's lone 0x0880 is destroyed or wall-gone.
  - **Elijah's answers A, B, C again (2026-12-29), and a correction.** A: an enemy who walks up to a gadget and backs off
    is "possible" only, shown apart, never denial (as the measure already flags turned-back). B: a camera or alarm shot
    out is intel only when a teammate called it. C: his claws have destroyed hard breach charges a few times, so a
    breach that went off next to a claw most likely means the claw was destroyed or EMP'd first. **Correction:** the
    five candidate rounds are NOT confirmed (the 2026-12-27 "rounds 1–3 confirmed" above was wrong; he doesn't remember
    rounds that precisely): unconfirmed, nothing credited from them; CHECKLIST_ELIJAH.md lists each with its recording
    file and time (via `analysis.vod_index.spot` on the stick's recordings, 5 s lead): three in
    `2026-12-21 20-46-26.mkv` (45:31; 1:13:47/1:13:59; 3:08:25/34/45), the two 16 Dec games (matches 223, 225) have no
    recording (the 16 Dec file ends ~20:40), so in-game replay only.
  - **Claw packets read, answer C checked** (`d26_claw_breaches.py` → `d26_claw_breaches.txt/.json`, `d27_claw_packets.py`
    → `d27_claw_packets.txt`, `d28_claw_hibana.py` → `d28_claw_hibana.txt/.json`, all in `denial_2026-12-27\`; every
    Exothermic/S.E.L.M.A. within 2.5 m of a Kaid claw on its floor in the d6 cache, 1,310 rounds). A live claw sends
    0x0440/0D (0x0420/0D in 2025) about 28 times a second. **0x08C0 = switched off by an EMP, not destroyed:** status
    packets go on after it, and a pair of 0x08C0 follows 13.4–15.0 s later (back on; m167 r6, m177 r3, m53 r8), Thatcher's
    E.G.S. fired 0.8–3 s before in most (the beam entity sits at the firing spot, 3.4–8 m away). **0x04E0 = destroyed**
    (likely): its packets stop exactly 5.0 s later in 11 of 11 (a second witness for the Razorbloom `0440-0440-04e0`
    ends, a36, still open there). Elijah's 6 charges that opened beside his claws (9 pairs: one claw shows as a thrown
    entity plus the live one): EMP'd 2.6–4.5 s before arming in 4 (Kafe 22 Sep r2, Outback 19 Oct r4, Chalet 10 Nov r4,
    Consulate 16 Dec r2; in the last an unnamed object 0x5EB564EDB1 came to rest 1.8 m away at the 0x08C0), destroyed
    before in 2 (Kafe r3 04E0 30 s before, Fortress 21 Dec r1 17 s before). **None armed on a live claw.** Other Kaids:
    every charge killed by a claw armed on a live un-EMP'd claw (m118 r3, m168 r4 on a claw thrown 3 s before, m180 r2,
    m201 r5 a claw thrown 0.4 s after arming); of their 19 opened pairs, 17 had the claw EMP'd or destroyed first (m173
    r3: claw silent 50 s, no mark, maybe picked up; m180 r2: status ran to +1 s with a Kali lance 5.6 s before: open).
    So "opened beside a claw" is explained, as he said. **His own claw kills: not found.** In his 139 Kaid rounds there
    are 17 enemy Thermite charges (none killed), 4 S.E.L.M.A., 73 X-KAIROS. Pellets sat 0.35–2.6 m from his live claw
    (Nighthaven 17 Sep r2: 6; Border 2 Dec r5: 6, r4: 3), but **a pellet's 0x800-bit packet is its landing** (802/802 at
    t_rest), and no pellet is ever credited with a wall (0/957), so pellet fates aren't read: the landed pellet isn't a
    tracked entity (as for Gu). Open: the landed pellet and Gu entities; whether his remembered kills are pellets or
    pre-archive rounds.
  - **Claymore count, explained** (2026-12-29; stick copy v19 vs `d7_denial.json`). The Stats tab's 18 claymore kills
    (stored gadget_kills "Claymore", one a round) and the denial count's "18 hurt, 17 killed" are different measures.
    17 kills are in both. The denial count missed match 196 r7 (3 Sep, Chalet): the 110-damage kill landed with the
    enemy 3.4 m from his claymore, past the measure's 2.0 + 1.0 m reach (positions at 4 Hz, lag 0.6 s). It counted
    196 r2, an enemy hit twice (31 + 32 damage) who lived and was killed by a teammate. So **19 enemies hit, 18 killed**.
    The Stats tab's 18 is right. Match 228 r4 (17 Dec, attack, no claymore of his read that round) is stored as
    "Claymore or Frag Grenade" and is counted as neither. Fix when denial goes into the app: take "hurt" from the stored
    gadget credit (gadget_damage) rather than a distance test.
  - **Gu pickups (2026-12-29, his answer: Lesion can pick his Gu back up).** The pickup rule (fire record 19) can't
    see it: the Gu entity is the needle in flight and ends on landing. Lesion's counter 0x4FBDD114 refills on a fixed
    25 s clock (rises at 24/49/74/99/124/149/174 s, phase 19–24 s per round), 10 Lesion rounds on the 4 stats.cc nights
    (dumped inline). One rise off that clock: match 2026-12-16 22:27, 59 s (scheduled 48, 73) = a pickup. Not built: tie
    an off-clock rise to the landed Gu nearest Lesion and mark it, once the landed mine's position is trusted.
  - **Open, seen on the way:** an item's first world packet is not always its release (Elijah's EMP in 151 r5: first
    packet 84.1 s, came to rest 96.3 s, 12 packets) — "t" for thrown items may be early; untested how often.
- **2026-12-27/28, every ability with an object in the replay has its own id** (`D:\R6_Archive\reports\replay_re\
  abilities_2026-12-27`: `a1_ability_candidates.py`, `a2_ability_table.py`, `a3_gun_drops.py`, `a4_build_ability_ids.py`
  → `.txt`/`.json`). Elijah: "every unique ability should have some kind of unique ID". The battery is an item entity
  (parked at (0, 0, −100) at the start, class 0x9A86604C like wire), so abilities are found the way secondaries were,
  from the archive item table (`utility_2026-12-26/u21_all.jsonl`, 89,736 items let go): an id is an **ability** when
  its owners (within 2.5 m at release) are one operator in ≥ 90% of ≥ 20 sightings, **and its owners' secondaries match
  that operator's usual mix** (a secondary's id sits on one secondary; an ability follows the operator whatever they
  took: e.g. the battery 85% Nitro vs Bandit's 84%; Thermite's 0x37802D20BC is 88% Stun vs his 34% → his Stun Grenade,
  not an ability), **and it is not let go at the owner's death** (a3: ids at ~1 a round with class 0x0/0x24A9CE56 are
  let go within 1.5 s of the owner dying 76–100% of the time = their guns; abilities 0–5%). It finds the ids already
  known independently: Kaid's claw, Mute's jammer, Valkyrie's Black Eye, Thermite's charge, Thatcher's E.G.S., Fuze's
  cluster. `integration/ability_ids.py` (generated): **39 CONFIRMED ids for 35 operators** (≥ 50 sightings, the mix test
  can tell — the operator's top secondary ≤ 80% of their rounds — or confirmed separately: claw, jammer, cluster,
  battery), **15 PROBABLE** (the mix test can't tell: Alibi, Fenrir, Gridlock, Kali, Lesion, Mira, Tubarão, ...; or < 50
  sightings: Noor, 2nd ids), **1 PART** (Aruni's gate makes two entities at one spot 88% of the time). Castle's three
  panel ids never share a spot (0%): separate uses. Names from database/seed_operators.py, except Denari (seed says
  "B.O.L.T. Micro-Pylon"; Ubisoft's page: T.R.I.P. Connector — the seed list is out of date there). Also found: a
  **drone id per attacker** (0x5EFC174xxx, thrown, ~1 a round, 18 operators; not used yet: drone_owners.py has drones).
  No object ability found for Capitão, Flores, Osa, Rauora, Sens, Ying, Zero (no id passes); not objects at all:
  Montagne, Glaz, Vigil, Caveira, Pulse, IQ, Nøkk, Warden, Solis, Solid Snake, Finka, Blitz, Clash, Oryx, Deimos,
  Dokkaebi, Iana, Lion, Jackal, Amaru, Maverick, Sledge, Buck, Blackbeard, Doc, Striker, Sentry, Skopós (their abilities
  are worn, held, or player states: open, untested). Candidates the mix test can't place for those (Buck 0x37802D1884,
  Glaz 0x37802D1B2C, Pulse 0x37802D1EB2, Blackbeard 0x645B092B1D, ...) are most likely their main secondaries: open.
  **Built** (fire record version 14): the round's `"abilities"` = the same records as `"items"` for the confirmed ids,
  kept apart so the secondaries' counts and damage credit don't change; Stats tab Abilities table (rounds read, uses a
  round, rounds with one used, prep share, used most, walls opened) and "Abilities" moments; a round on an operator
  without a confirmed id is left out, not shown as none. Checked on matches 110 r1 and 151 r5 (16 and 14 abilities: Mute's
  jammers, Thunderbird's stations, Kapkan's EDDs, Elijah's 4 batteries with the EMP span, Ash's round and the
  Thermite/Zofia breaches with their walls). **Not checked against an outside source yet**: stats.cc saves no ability
  uses; its `damage_events.damage_item_id` labels gadget damage, which can check the damaging abilities (Kapkan, Lesion,
  Ela, Goyo, Smoke, Thorn, Fenrir) next.
  - **Live 2026-12-28** (05c45e4; `D:\R6_Archive\v14_2026-12-28`: run/check logs, before/after copies). Stick: rebuilt
    and copied (H: = R6_PROJ by label), copy re-read (238 matches, 1,375 rounds, 0 failed), only fire records changed,
    tables and player_round_stats unchanged, every damage/kill total identical; 17,192 abilities (99.5% with an owner,
    1,803 opened something), 17 more items (Montagne's EMP), 665 wire/shield/alarm destroyed, batteries 16 EMP spans +
    112 off for good; written back (stick db unchanged since the copy, old file `matches.db.bak-v14-20261228`, integrity
    ok, 234 matches / 1,325 rounds). Server: busy check IDLE, deployed (container ENRICH_VERSION 14), copy re-read (77
    matches, 453 rounds, 0 failed), same checks (6,389 abilities, damage identical), swapped in (backup
    `matches.db.bak-v14-20261228`, integrity ok, 78 / 463, health 200). Checks: `stick_check.txt`, `server_check.txt`.
  - **2026-12-28, the outside check: stats.cc's damage labels** (`D:\R6_Archive\reports\replay_re\abilities_2026-12-28\
    a5_cache.py` → `a5_evidence.pkl`: the 18 stats.cc matches decoded with every tier of id; `a6_damage_check.py` →
    `.txt`). For each labelled non-bullet hit: the instigator's own decoded abilities, nearest to the victim at the hit.
    Thorn's Razorbloom 27/29 within 6 m (17 within 3), Smoke's gas 20/20 within 6, Lesion's Gu 13/13 (12 within 3, Gu was
    PROBABLE), Kapkan's EDD 6/7, Denari's T.R.I.P. 5/5, Frost's mat 4/4 (stats.cc "paralyzed"), Aruni 2/2, Gridlock 1/1,
    Zofia 1/1, Goyo's fire 7 (plus Ash/Ace/Ram as instigators of fire within 3 m of their own breaching ability: they
    set off a Volcán). Not near: Twitch's laser (the drone moves; median 8.5 m), Ram's BU-GI (median 8.4 m, 3 hits),
    Fuze's cluster (median 4.4 m: the pellets fly). The owner matched in every one (only the instigator's own objects
    were searched). **stats.cc's damage item ids are in the same id families as ours** (Razorbloom 0x55192E3449 vs our
    0x55192E34C1, Gu 0x512B6EFDDE vs 0x512B6EFE33, Denari 0x62BFAA46B3, Ram 0x5C9F2F26B7, Aruni 0x41BDCE5E7F; Zofia's
    0x4897532D75 is exactly ours); secondaries use one generic id each (wire 0x37802D1205, Nitro 0x37802D1233, impact
    0x37802D122C, frag 0x37802D1224, claymore 0x37802D1211). Leads for operators with no object id yet: Flores's
    damage is 0x4A684B138B (8 hits; our Flores claymore is 0x4A684B1350), Zero's laser 0x5B38C9928C, Oryx's wall break
    0x3D42206846, Fuze's pellets 0x580377EAA5 (already seen as part of his ability, u-series). stats.cc's `items` table
    holds only these object ids, no names; `round_players.primary_gadget_id` names the ability (loadout_items).
  - **The gadget-charge counter agrees with the objects** (`a7_counter_check.py` → `.txt`, stick copy, 6,936
    player-rounds): for 24 operators with a confirmed id, the counter's uses (player_round_stats.ability_used,
    replay_utility) equal the objects counted exactly in 90–98% of player-rounds (Mute 97%, Kapkan 97%, Twitch 96%, Fuze
    97%, Ela 98%, Thunderbird 98%, Bandit 92%, ...) — two separate readings of the replay. Exceptions: the counter isn't
    found for Ash, Thatcher, Mozzie, Hibana, Zofia, Grim, Tachanka (0; their objects stand alone); Kaid 68%, Thorn 71%,
    Castle 60% (objects higher).
    - **Kaid: one claw written as two entities.** 115 of 1,064 claws (and 24 of 1,995 Razorblooms) have a twin: same id,
      same owner, resting spot within 5 cm, coming to rest within 2 s (median 0.5 s) though the twin's first packet is
      later (median 6 s). Merged: Kaid's agreement 41% → 90% on the 18 stats.cc matches. Re-placed gadgets on the same
      spot (Bandit's battery, Castle's panel) come to rest seconds apart (median 47 s / 10 s) and stay separate. Neither
      copy's time is nearer the counter drop (2.3 s vs 2.7 s median; all claws/shells median 2.0 s: the counter drops ~2 s
      from the item's first packet, why is open). Built: `secondary_items.merge_twins`.
    - **Thorn's second id 0x53D5D2C065 is not a Razorbloom use**: class 0x0 (the guns' class), in 114 of the 115 stored
      rounds holding it Thorn's objects outnumber her charges; counter test 1/10 with it, 8/10 without. Withdrawn. What it
      is: open. Thorn's shells can be picked up (guide, not checked).
    - **The probable tier on the counter** (`a8_probable_counter.py` → `.txt`, 18 stats.cc matches): with the id counted,
      objects = counter uses: Lesion's Gu 9/9 (0/9 without), Kali's lance 0x5B52EDC335 6/6 (0/6), Fenrir's Dread Mine
      8/9 (0/9) → **confirmed** (ability_ids regenerated by `a9_build_ability_ids.py`, 41 confirmed). Not counts of uses:
      Gridlock (one Trax deploy lays many stingers: 0/4), Mira (her two ids are one mirror's two entities: 11/16 and
      10/16 counting either alone), Alibi 4/7, Tubarão 1/1 + 0/2 — those four are counted from the counter instead.
    - Castle 60%: open (both directions; panels can be destroyed and set again, untested how that shows).
    - Seen on the way: 14 Denari T.R.I.P. objects sit with a player the stick's player_round_stats says was Thorn (the
      fire record took the operator from the replay header): a wrong stored operator? Open, to check against the replay.
  - **Abilities that leave no object, from the counter** (built, fire record v15): Blitz, Finka, Lion, Jackal,
    Dokkaebi, Deimos, Oryx, Osa, Ying, Sens, Flores, Gridlock, Alibi, Mira, Tubarão (`secondary_items.COUNTER_ABILITIES`):
    each counter drop is one use, timed on the late clock (second + 0.5 − LATE_STREAM_LAG). Corroborated by a separate
    property: on Blitz, Finka and Lion each drop starts the ability item's rising value 0xB5F44CC8 from 0 to 1 (Lion
    ~14 s, Blitz ~7 s, Finka ~18 s) = the recharge (`t2_timeline.txt`). Checked on rounds: Elijah's Lesion 7 Gu / 7
    drops and 6 / 6, Kaid 2 claws / 2 drops, Elijah's Finka one surge at 120.9 s (Match-2026-02-02 R08).
  - **Switched-on abilities have state on their ability item** (`t1_toggle.py`, `t2_timeline.py` → `.txt`, 80 + ~57
    archive rounds; records [marker][ref][0000] then [hash u32][len u8][value]): for Vigil, Caveira, Nøkk, Warden, Iana,
    Solis, Solid Snake and Clash, a float **0x9B814FCB drains from ~1.0 while the ability is on and refills after**
    (Vigil 0.995 → 0.65 in 5 s then back in 6 s; Iana to 0.005 in 10 s; Clash's shield meter), with a state **0x104B8E5C
    (0–3)** and a flag **0x831A1DF8** changing at the same seconds (Vigil: state 3 while cloaked, 0 after). Every ability
    item also has a flag **0xC13FD73B** that flips constantly (likely "in hand"); 0xD55F88F8 flips on launcher abilities
    (Ash, Doc, Mozzie, Zero, Thatcher, Noor, Maverick). All of it sits in the late stream (time with late_clock). Not
    built: the meaning of each state value. **Outside check on the drain rate (Vigil):** Ubisoft's Y11S1.3 patch notes
    (May 2026) raised the ERC-7's maximum from 12 to 15 s; in the replays a full drain took 15 s on 2026-10-22 (0.995 at
    19 s → 0.001 at 34 s), the rate was 1/12 per second on 2026-02-11 (before the patch: 0.994 → 0.516 in 6 s) and 1/14.5
    on 2026-11-09. So 0x9B814FCB is the ability's remaining resource (1 = full), and a drain is the ability in use.
    Nøkk's HEL is 20 s (designer notes; not checked here). Still no recording checked.
    **Built (fire record v16, 02e4393):** `secondary_items.meter_spans` — each run of the meter falling (≥ 0.02,
    pieces within 1 s joined, starting at the first falling value: the meter is only written when it changes, so the
    last full value can be a minute older) is one use, [on, off]; stored as "ability_meters" for Vigil, Caveira, Nøkk,
    Iana, Solis, Solid Snake, Clash (`t3_meter_spans.py` → `.txt` on the t2 rounds: Vigil's uses 4–15 s, Iana's Gemini
    10 s, Caveira's 1–15 s). Open: one Nøkk use lasted 41 s (HEL said to be 20 s; slower drain when not sprinting?),
    Warden's item has the meter but none of 3 rounds drained it (left out), Clash's meter unchecked. Glaz, IQ, Pulse, Montagne, Warden (most rounds) and Osa showed no meter: open.
    **Live 2026-12-28 (v16, both databases re-read, `D:\R6_Archive\v15_2026-12-28`, check_v15.py):** stick 1,286
    rounds: abilities 17,192 → 19,298 (Gu +1,683, Dread Mine +569, Lance +152; twins merged: Razorbloom −98, Electroclaw
    −109), 20,362 charge drops, 1,959 meter uses; 31 rounds from another game skipped (147, 154, 174, 179), and damage
    moved only in those 4 matches; tables and player_round_stats unchanged. Server 452 rounds: abilities 6,389 → 7,270,
    7,571 charge drops, 809 meter uses, damage identical (363,713), no cross-game rounds. Backups
    `matches.db.bak-v15-20261228` on both; server health 200, container ENRICH_VERSION 16.
- **2026-12-28 later, abilities' damage credited to their own object** (fire record v17, 7ae26e7 + 4383356; scripts and
  outputs `D:\R6_Archive\reports\replay_re\abilities_2026-12-28\a10`–`a17`, on the a5 cache of the 18 stats.cc
  matches). Before: of stats.cc's 145 labelled ability hits (non-bullet, not a secondary, not friendly), 63 right, 45
  wrong, 37 to nobody; step 8's placed-gadget list and the charge-counter timing were the only evidence.
  - a10 (distance from the instigator's own decoded ability's resting spot to the victim): Gu median 1.5 m, Kapkan's
    device 1.3, Denari 1.6, Frost's mat 2.0, Razorbloom 3.0, gas 3.3, Ash's round 3.3, Aruni 3.2. Moving or
    remote abilities are far (Twitch's drone 8.5, BU-GI 6.6, Fuze's cluster 5.0) and were left out. Amounts: gas 15 (or
    5), Gu 3 / 12, Razorbloom mostly 20, Kapkan 60–62, Denari 20–22, Frost's mat 110.
  - a11 (abilities offered as secondary items): 63 → 88 right but 7 bullet hits lost (no amount check; they beat a live
    shot and the dying shot). a12 (only where no shot explains the drop, amount checked): 85 right, gas going to a
    nearer Gu / Razorbloom / Kapkan device. a13: the usual amount first (SIG), dying shots kept (DYING), and an ability
    takes a drop from a shooter only when the drop is not tied to a shot (the secondaries' SHOT_TIE_BYTES test):
    **98 right / 32 wrong / 15 nobody**, both nights better (Dec 15–17 37 → 64, Dec 21 26 → 34); bullets 1,760 →
    1,759; secondaries 81 either way. a14 = the app's own code: the same numbers.
  - **Goyo's canister** (a15, a16): stats.cc credits its fire (item 0x4F0FF3F201, always 14 a tick) to whoever set the
    canister off — Ash's breaching round 0.1 m from it (Ash burned himself), Ace's S.E.L.M.A. 0.3 m (burned his own
    team), Goyo's own impact grenade 2 m (burned himself); Ubisoft's Goyo page and PC Gamer: anyone sets it off by
    shooting or blowing it up. Rule: a 14 tick within 6 m of a canister goes to the latest explosive that came to rest
    within 3 m of it in the 10 s before, else the Goyo: **16 of 19** (6 events only). Missed: Elijah's Twitch drone
    zapping it from afar (no object at the canister), a BU-GI that drove off. With it (a17): ability hits 102 / 28 / 15,
    friendly fire 38 → 41 right of 73 (nobody 12 → 7). The canister's `t_opened` is NOT its detonation time (only set
    when its blast broke a surface).
  - Built: `gadget_damage.ABILITY_REACH`, `ABILITY_SIG`, `OWN_SIDE_ABILITIES` (gas, breaching round, lifeline),
    `fire_by`; `fire_enrich.refine_match` hands the round's "abilities" to the crediting; Stats tab Abilities table
    shows damage done and kills.
  - **Flores's drone and Zero's Argus camera** (a19, a20, 7a8437e): both ids sit in the archive item table
    (utility_2026-12-26/u21_all_table.txt) beside stats.cc's own ids and missed the 90% owner bar (88%, 82%: others stand
    by them). Flores 0x4A684B14E2 (430 sightings, whatever secondary he took): objects = his charge counter **12 of 12**
    player-rounds; 6 of stats.cc's 8 drone hits have one 1.9–4.2 m from the victim 2–11 s after it parked (stats.cc's
    own id for the blast, 0x4A684B138B, is the same family). Zero 0x5B38C9928C: stats.cc labels Zero's laser damage
    with this exact id; his counter never moves (no counter test); 0–3 a round. 0x4A684B1350 is Flores's Claymore
    (already in item_ids). Generated by `a20_build_ability_ids.py` (OUTSIDE_CONFIRMED). Flores left COUNTER_ABILITIES;
    his drone is in ABILITY_REACH (4.5 m, 0–12 s): ability hits **104 / 26 / 15** (a22, on the a21 cache).
  - **Live 2026-12-28 (fire record 17, both databases re-read, `D:\R6_Archive\v17_2026-12-28`, check_v15.py):** only
    shot records changed (stick 1,288 rounds, server 453), matches/rounds/players and player_round_stats identical.
    Stick: gadget damage 39,562 → 60,355, gadget kills 197 → 256, gun damage 1,025,943 → 1,016,128 (moved to abilities),
    friendly 11,731 → 10,954, self 1,320 → 1,548 (fire a player set off himself); abilities 19,298 → 19,925 (Argus 224,
    Ratero 403 new). Server: gadget damage 12,338 → 20,210, kills 65 → 85. Stick backup matches.db.bak-v16-20261228;
    server swapped by merge_replace (backup matches.db.bak-v16-20261228, integrity ok, 78 matches / 463 rounds,
    container ENRICH_VERSION 17).
  - **A Razorbloom's bloom, and a blast mark in the late stream (2026-12-28 evening, a23–a30, fire record 18, 99d0529).**
    Scripts and outputs in `D:\R6_Archive\reports\replay_re\abilities_2026-12-28\`.
    - a23/a24 (one razor's every packet, then every razor's packet flags in runs): a resting Razorbloom writes a 0x0440
      position packet every frame for its whole life (thrown 0x0380/0x0280, lands 0x07E0/0x07A0, settles 0x03C0). Its
      packets stop when it goes: usually its world position once more (0x05C0 / 0x07C0 / 0x06C0 / 0x04C0) and then 0x0820
      (the destroyed bit), 0x0560 or 0x03E0. So the record's `t_rest` (last world packet) is the bloom time when it bloomed.
    - a25 (razor end vs stats.cc's 29 labelled Razorbloom hits): 25 within 0.9 s of a razor's last packet (the late clock
      is whole seconds). Ends `0440-0440-0440-04E0` (16) and `0440 x4` with no world packet (16) never had a hit 0–1.5 s
      after: likely shells shot or meleed before they bloomed (untested; Ubisoft/guides: shooting or meleeing it is a
      counter). Web check (games.gg Thorn guide, Ubisoft's Thorn page): proximity trap, short countdown, blades all
      round; up to 125 within 1 m, less further — matches stats.cc's 100–117 and 20 amounts.
    - a26 (every u32 in the 600 bytes before / 120 after each labelled health write, by label): `14 F3 BF FE 01 01` =
      property **0xFEBFF314**, 1-byte value 1, sits ~410 bytes before **89%** of Razorbloom hits and **1%** of bullet
      hits; also before 34% of explosive and 2 of 3 projectile hits. Other groups have their own markers (gas, fire,
      gas-pipe fire, laser, toxic: listed in a26_before_health.txt; not followed up).
    - a27/a28: the flag is never on a gadget's record; it is on per-player component entities (the health entity's ref
      + 9 for most; 9 of them in one tick in the case looked at) — set for several players at once after a blast
      (impact, frag, Grzmot, S.E.L.M.A., Razorbloom). Who gets it is **not a radius** (flagged median 12.5 m from the
      blast, not flagged 12.9 m); many flag ticks have no decoded blast within 1.5 s. Meaning open (values: 5,991 x 1,
      162 x 0, 2,633 with another type tag).
    - Built (a30, the app's own code on the a29 cache = a21 + `ev["blasts"]`): `gadget_damage.BLAST_TIE` — a drop tied
      to a shot (SHOT_TIE_BYTES) with a blast mark within 600 bytes before its health write goes to an enemy Razorbloom
      whose last packet is within 1 s and that is within reach, or a Nitro / Frag / Impact that went off within 1 s
      (BLAST_ITEMS); the same for the killer's own on a fatal drop. **Ability hits 104 → 110 of 145 (wrong 26 → 20),
      secondaries 81 → 82 of 88, bullets 1,759 → 1,758** (lost: a bloom 1 s after a real shot on the same player); the
      same at 0.7–1.5 s, 600–1000 bytes, and with every ability allowed; claymores add nothing. Tests 311 passed.
    - Still wrong (8 Razorbloom hits): 5 to a shooter with no mark near, 2 to nobody, 1 dying shot. Open: what the
      flag means and who gets it; the other groups' markers (a26) as their own blast/tick marks.
    - **Live 2026-12-29 (fire record 18, `D:\R6_Archive\v18_2026-12-28`, check_v15.py):** only shot records changed
      (stick 1,288 rounds, server 453), tables and player_round_stats identical. Stick gadget damage 60,355 → 61,825,
      gadget kills 256 → 259, gun damage 1,016,128 → 1,014,658; server gadget damage 20,210 → 20,742, gun 360,455 →
      359,923. Stick backup matches.db.bak-v17-20261228 (new sha 3BCB7E00…); server swapped by merge_replace (backup
      matches.db.bak-v17-20261228, integrity ok, 78 matches / 463 rounds, container ENRICH_VERSION 18, `/` 200).
  - **Does the stream name the damage source next to a health write? (a31, 2026-12-29 night, not found.)** For each of
    stats.cc's labelled hits, every u32 in the 600 bytes before / 120 after its health write: (1) the ref of the parked
    entity with the label's own item id (item_entities) was never there for any gadget group, and no other parked
    entity's ref was either (share 0.000): the late stream around health writes doesn't name item entities by ref. (2)
    The attacker's health-entity ref + k (k = −30..30, refs named over the whole match) against another player's: best
    gaps bullet k+0 9% vs 1%, explosive k+1 18% vs 1%, fire k+17 33% vs 3% (n 12) — nothing near the ~90% a "damaged
    by" field would give. Tried: values only, ±600/120 bytes. Untested: wider windows, other id spaces (a player index,
    the controller ref), the health record's own other properties. Open. `a31_source_ref.py/.txt`.
    - a37/a38 (the record just before each health write's record): nearly always an 18-byte record (one u32 property)
      of an entity that is not an item, not a player's health entity ±20 and has no position; commonest properties
      0xA374F4B6 (small values 0x0B–0xC2) and 0x6C463718 (rising values), one ref (0xF009BD75) recurring across
      matches. Its value equals the attacker's controller, loadout owner, handle or health ref in **0 of 1,768** bullet
      hits and 0 in every gadget group (another player's: 0 too). It is whatever else updated in the same tick, not a
      damage-source field. `a37_record_before.py/.txt`, `a38_small_record.py/.txt`. Untested: the health record's own
      other properties; what 0xA374F4B6 / 0x6C463718 are.
    - a36 (Razorbloom ends ending 0x04E0, 16): an enemy explosive came to rest within 1 m of it at that moment in 3 (Ash's
      breaching round 0.6 m, Flores's drone 1.0 m, a Kludge drone 4.4 m with an enemy beside it) against 1 of 63 blooms;
      an enemy firing within 30° of facing it within 2.5 s in 4 of 16, no more than at blooms (15 of 63) — the facing
      test can't tell; 9 with nothing seen. Destroyed stays the guess, **open**. `a36_razor_04e0.py/.txt`.
  - **What happens to each placed gadget: picked up, bloomed, still there (a32–a35, 2026-12-29 night, fire record 19,
    626b760).** Scripts and outputs in `abilities_2026-12-28\`.
    - a32 (every Razorbloom whose packets stop mid-round, 18 stats.cc matches): when the packets stop on the resting flag
      (0x0440 to the last), the Thorn stood within 3 m of it in **17 of 18** (life 1.4–30 s, mostly prep): picked up.
      Ending `0440-0440-04e0` (16): Thorn 13–42 m away, no hit after; an enemy firing within 15° of facing it within 1.6 s
      in only 2 of them — destroyed (shot, blown, EMP) is the guess, **not confirmed** (stats.cc keeps no gadget-destroyed
      events: its tables checked, `siege_2026-12-23.db`). Guides (dotesports, games.gg, Ubisoft High Calibre): a placed
      shell can be picked up again, shot, blown up or EMP'd.
    - a33 (every item/ability, by gadget, the last three flags and the owner's distance): the same resting-to-the-end
      pattern with the owner beside it shows for Electroclaw, Grzmot, Pest, Gu, Black Eye...; for launched or wall-set
      ones (Kiba, Cluster Charge, E.G.S., X-KAIROS) the owner is always near, so it means nothing there.
    - a34 (the owner's ability counter 0x4FBDD114 at those ends): it **goes back up** within 1.5 s at **16 of 20**
      Razorbloom pickups, against **1 of 81** other Razorbloom ends; Grzmot 7 of 8, Electroclaw 7 of 7, Prisma 3 of 3,
      Black Eye 2 of 2, Dread Mine 2 of 2; Pest 0 of 4 (launched). So a shell taken back gives its charge back, and the
      re-throw is a new object: counting objects (or counter drops) counted it twice.
    - Built (a35, the app's code on the 18 matches): `secondary_items.picked_up` (last three packets one non-world flag,
      owner within 3 m, a counter rise within 1.5 s, not at the round's end), for PICKUP_ABILITIES only (Razorbloom,
      Grzmot, Electroclaw, Prisma, Black Eye, Dread Mine: the a35 run also marked 2 S.E.L.M.A., 1 Kiba, 1 Cluster Charge
      and 1 Gu, which aren't taken back — Lesion's counter refills by itself). Marked: Razorbloom 15 of 159 objects,
      Electroclaw 8 of 92, Grzmot 7 of 91, Dread Mine 2 of 49, Black Eye 2 of 44. The Stats tab doesn't count them as
      uses; `gadget_damage.PICKED_UP_ENDS` drops them as damage candidates after it. Labelled hits **unchanged** (bullet
      1,758, secondary 82, ability 110). Every item and ability that stops before the round's end also stores "t_end"
      and "end_flags", so ends can be studied later without the replay. Tests 215 passed.
    - **Live 2026-12-29 (fire record 19, `D:\R6_Archive\v19_2026-12-29`, check_v15.py):** only shot records changed
      (stick 1,288, server 453); abilities, items, tables and player_round_stats identical. Gadget damage stick
      61,825 → 61,782 and gadget kills 259 → 258; server 20,742 → 20,734, kills 85 → 84 (a picked-up gadget no longer
      takes damage after it was taken back; the gun gets it). Stick backup `matches.db.bak-v18-20261229`, new sha
      B6A7D1D4…, integrity ok, 234 matches; server swapped (integrity ok, 78 matches, ENRICH_VERSION 19, healthy, HTTP 200).
    - Open: what `04e0` ends are (destroyed? by whom); Black Eye and Dread Mine being retrievable rests on 2 cases each
      (data, not game knowledge: Elijah can confirm); the 4 Razorbloom pickups with no counter rise (3 in prep).
  - (Followed up the same evening: the "refresh" is the bloom, and a blast mark in the late stream separates them —
    the a23–a30 bullet above, fire record 18.) **Open:** the 26 still wrong are mostly Razorbloom blasts going to a shooter (a18: 9; their health write sits
    46–211 bytes from that shooter's shot, so the shot-tie test can't separate them). Lead, not built: in 5 of the 9 the
    Razorbloom's resting time was refreshed within 0.6 s of the hit (its bloom?) and the shooter was not facing the
    victim; "refreshed within 1 s and the shooter not facing" takes 4 of them and no labelled bullet hit — too few to
    trust yet. Also Twitch's drone (4), fire set off by a shot (untested: shooter facing the canister at the first
    tick), Oryx's dash (stats.cc id 0x3D42206846, no object found).
- 2026-12-27, attack coverage tried with stats.cc's exact loadouts as labels (`u39_statscc_ids.py`, held out one match at
  a time): only 2 more ids qualify on 18 matches (Ace 0x663DE4CFC9 Stun Grenade 6/6 rounds, Lion 0x5D54962046 Frag 7/7),
  8 of 8 right held out. Not added yet: too few rounds; more stats.cc nights are the lever. Elijah's unread attack rounds
  (`u32`-era stick copy): Fuze 67, Brava 31, Thermite 27, Blackbeard 26, Montagne 24, Finka 16, Lion 16. Fuze: his two
  commonest item ids (0x37802D1AE8 = step 8's Cluster Charge, 0x580377EAA5) appear whatever secondary he took (stats.cc:
  26 Hard Breach / 5 Breach / 1 Smoke rounds for the second), so they are his ability's parts; 0x37802D1AEB looks like
  his Smoke Grenade (3/3 labelled, 11 archive sightings, all unlabelled) — open, too few.
- First numbers (stick, `u31_stick.txt`, `u32_elijah.txt`): Elijah on defense 0.75 secondaries a round (teammates 1.08),
  on attack 1.18 (0.85); in scrims defense 0.96 / 0.99 and attack 1.41 / 0.78. Added to his player review.
- **Open:** (1) attack coverage: Stun Grenade (its loadout value is weak, so no id is named Stun yet), Hard Breach Charge
  for Fuze/Ying/Zofia, Frags of Maverick/Lion/Blackbeard, Ace/Brava claymores, Iana's EMP, Blitz/Glaz smokes; operators
  who take one secondary nearly always (Pulse, Tubarão, Mira Nitro) can't be told from an ability by contrast — untested:
  the count per round against the charges, and stats.cc labels from more games. (2) Sentry carries two secondaries, so
  his ids are left out. (3) What each use achieved: damage from it (the item rests where it went off: untested as gadget
  credit, which is still counter-based), wire/shield placement value, impact grenades opening hatches (walls.py). (4)
  The class 0x351CA56E objects (0x614D70xxxx, 0x5E8C09xxxx) with mixed owners are not identified.

**Who carries the defuser: ground truth exists** (2026-12-24): stats.cc's saved `defuser_pickup_events` (round player,
`is_initial`, time; 69 in the 12-22 copy), `defuser_drop_events` (50) and `defuser_plant_events` (22). Not used yet;
see "Who carries the defuser".

**Elijah's barbed-wire lead for Kanal 104/6** (the Ash lost 30 at 193 s and Elijah 31 at 195 s, `g8_kanal_wire.py`,
`g8_kanal_fire.py`):
- Each was one drop (the Ash 62 to 32; Elijah 110 to 79), not a run of small ones.
- No object at all was placed within 5 m of Elijah; near the Ash only a Fenrir-family object at exactly 5.0 m
  (`0x5CDEC87CB3`, seen at the start of the round). No unnamed object that could be wire was near either of them.
- Every gun that fired from 186 to 198 s, owned or not: only Elijah's 417, 4 shots at 194 s (the Doc kill).
- So neither wire nor a shot the attribution missed explains it. **Still open.** Untested: fall damage, damage from a
  teammate's gun the stream credits late, an explosion that leaves no placed object.
- **The Kanal "Doc gadget" was not a gadget.** The 250-byte-intro objects appear 0.0–0.5 s after a death, 0.1–1.5 m
  from the body: 47 of 49 on three rounds (`g8_deaths.py`), two per death, one when the dead player was a Blackbeard.
  The old decoder (`integration/gadgets.py`) kept them as gadgets named after the nearest operator: the dead one.
  Their resource ids match the dead player's guns (Doc and Lion both carried a P9 and share ids; Fenrir and Ash both
  carried a 5.7 USG and share ids), so they look like dropped weapons. That part is still a lead, untested.
- Old decoder problems found on the way: the owner is the nearest player when the object appears, which gave one of
  Aruni's Surya gates to Thorn on Kanal; and its operator lookup keys on the lowercased username but looks up with
  every non-letter stripped, so players with `_` or `-` in their name get no operator and their gadgets are typed
  "gadget".
- Loadout check: the database's gadget options were synced from Ubisoft's operator pages on 2026-12-17 (no errors).
  The seed table in `database/seed_operators.py` is out of date for Dokkaebi, Jackal, Skopós, Smoke and Wamai. Doc's
  official secondaries are Barbed Wire and Bulletproof Camera.

**When a gadget is used: solved (2026-12-20, roadmap step 9). When it goes off: partial.**
- Tried (2026-11-29, 2026-12-07): the gadget charge counters (primary `0x4FBDD114`) have the right values (how many
  were used), but all their records sit at 99%+ of the stream, and timing them with the movement clock put every one
  at the round end. A counter-drop check on 216 throws found no drop within 2.5 s of a throw.
- **Showed (2026-12-20, `g9_counters.py`): timed with `late_clock` instead, every counter drop lands where the charge
  was used.** Kaid's claw counter dropped at 44 s and 46 s and his claws appear at 44.3 s and 46.2 s; Fuze's dropped at
  138 s and 153 s and his cluster pellets appear at 138.8–139.9 s and 152.6–153.5 s; Villa 208/3: Fuze's drops at 96 s
  and 112 s are 5 and 3 s before Thorn (101 s) and Castle (115 s) took the damage nobody was credited with. The ability
  item and the secondary item each have their own counter (`replay_utility.OWNER_ITEM_HASH`, `SECONDARY_ITEM_HASH`).
  Read by `integration/gadget_damage.gadget_uses`.
- When a placed gadget goes off is still **open**: no detonation record found yet. Tried: entity refs and resource-id
  shaped values in the 400 bytes before each health drop in the late stream (`g9_adj.py`, `g9_adj2.py`): typed objects
  are almost never written there, and the "ids" found were property hashes read at the wrong offset. Step 9 instead
  uses the trap sitting at the victim when the hit lands. Untested: the object's last position packet as its trigger
  time, and the destruction stream (`62 73 85 FE` updates carry a resource id per weapon or gadget).
- Also untested: the type of a thrown gadget from its own record (step 9 names thrown explosives from the owner's
  carry options: "Impact Grenade or Nitro Cell").

## Walls, breaches and charges

**Solved for what is listed.** `integration/walls.py` `decode_walls`: reinforcements (who, where, when), breaches (time,
operator, soft or hard, position, objects broken), placed charges with whether they went off. Fuze's cluster pellets
show as soft breaches by Fuze.

## Operator bans

**Solved** (2026-12-18). Not in the header and not read by r6-dissect; each round repeats its ban list in the body
(record marker `DA 69 14 D5`, picture id = the header's `roleimage`, `0x5ECAFF18` side, `0xA9A2612E` team + 1).
`integration/bans.py`. Checked 12 of 12 against stats.cc.

Map vote: **open.** Tried: the header (names only the map played) and the ban records; stats.cc doesn't save a vote
either. The vote happens in the lobby before recording starts, so it may not be in the file.
- 2026-12-24 (`D:\R6_Archive\reports\replay_re\mapvote_2026-12-24`, `v1_worldids.py`): searched three first rounds
  (12-21), header and decompressed body, for every known world id as u64, its low u32 and decimal text. Only the
  played map's own id appears, once, as decimal text in the header. No other map's id in any of those forms.
- The round header is 290–390 KB, not just the player list (`v3_keys.py`): after the known keys come `gamemodeid`,
  `additionaltags`, `gmsetting` (repeated), `maxnbplayersperteam`, `playlistcategory`, `siblueg`, `endtime`, then about
  380 KB of mixed binary with short text runs all through it. What that bulk is: **untested** (a vote or map pool would
  have to be there, under ids we don't know yet).

**Game type from the header's playlist fields: solved enough to name MatchType(22)** (2026-12-24, `v4_playlist.py`,
`v5_census.py` → `v5_census.txt`, every archived match's first round).
- Each header carries `playlistcategory`, `gamemodeid` and three `gmsetting` ids. Census of 242 matches:
  - type 2 (Ranked): 126 matches 2025-12-17..2026-11-09, playlist 245225348570, game settings
    `245225394751, 245225394752, 245225394901`, 6 rounds. One more type 2 on 2026-12-15 has the new playlist
    **459529061869**.
  - type 22: 9 matches 2026-12-02..12-21, playlist **459529061869**, the same three game settings as Ranked, 6 rounds.
  - type 7 (Unranked): 51 matches, playlist 416350367764, first game setting 429317052691 (the only one that differs
    from Ranked).
  - type 1 (Quick match): 4 rounds, its own playlist. Type 4 (custom): 12 rounds, no playlist or 371329209537.
  - One type 22 on 2026-09-02 and one type 23 the same day: 4 rounds, quick-match mode, their own playlists (an event
    playlist).
- So the December type 22 games are Ranked in everything the header says except the number: the Ranked game
  settings, and the same new playlist as the one type-2 Ranked game of 12-15. Likely Ranked renumbered with the season
  that started early December. The 2 September type 22 shows the number alone can't be trusted. **Open:** Elijah's
  word on what he queued; the app still shows type 22 as "Other" (it stores the type name, not the playlist).

## Who carries the defuser

**Partial.**
- Solved when a plant or defuse happens: the active countdown on one attacker's slot item (`DEFUSER_TIMER`
  `22 A9 C8 58 D9`, 187 packets on the planter against 2 on others) marks the carrier, who is the planter.
- Rounds with no plant: tried six ways in 13 probes (2026-12-06/07): position packets, link graph, charge counters,
  timer counts, a dropped defuser after the carrier dies, slot-item records. None separated the carrier in those
  rounds. Full notes `D:\R6_Archive\reports\replay_re\DEFUSER_FINDINGS.md`.
- **Untested:** the defuser pick-up or swap event between attackers, a round-start spawn record naming the first
  carrier, and anything in the late stream (`late_clock` didn't exist then).
- **2026-12-24: the carrier from the dropped defuser: solved for drops, mostly solved for the first carrier.** Scripts
  and outputs `D:\R6_Archive\reports\replay_re\defuser_2026-12-24` (`d1_drops.py`–`d7_module.py`, frames in `frames\`).
  Ground truth: stats.cc's saved `defuser_drop_events` / `defuser_pickup_events` (with `is_initial`) /
  `defuser_plant_events`, the 18 games, aligned per round on the deaths both record.
  - **The defuser is a world object of type `0x489933C177`.** Objects with a position packet within 3 m of the dropper
    in −2..+4 s: that type at 44 of 48 labelled drops, at 47 of 327 attacker deaths with no drop (`d1_drops.py`).
    (A first try looked only at each object's first position packet and found nothing anywhere: a dropped item existed
    before it fell.)
  - Each round has one real defuser entity (created early: a packet at 0 s, one at the hand-out about 45–47 s, then a
    burst of about 15 packets over half a second each time it is dropped) and five more entities of the same type that
    send one packet each at 42–45 s (one per attacker; the old controller slot link `0xca8dc027` no longer reaches them).
    While carried it sends nothing (`d2_chain.py`, `d3_refs.py`).
  - A drop burst starts at the dropper's feet (0.0–1.2 m). **Dropper = the attacker at the burst's first packet**
    (within 2 m, counting a carrier who died up to 2 s before): 43 of 48 labelled drops right, 3 wrong, 2 not found.
    Pickups can't be read the same way: the object sends a lone packet far from everyone (`d4_carrier.py`).
  - **First carrier = the first burst's dropper; with no burst, the planter; otherwise unknown** (`d5_combined.py`,
    `d7_module.py` on the module): of 47 labelled rounds, 40 right, 2 wrong, 5 unknown (the carrier neither died
    with it nor planted). It also answers 43 of the 59 rounds stats.cc saved no pickups for.
  - Checked on video (`d6_video.py`, 12-21 recording): at 80 s of two rounds it names Elijah, his screen shows the
    defuser icon and the "X DROP" prompt; a third frame, a round it gives to Tanner, shows Elijah on a drone, no prompt.
  - Built: `integration/defuser_carrier.py` (`bursts`, `dropper`, `carriers`, `round_carriers`) with tests.
  - **In the app** (Elijah's go, 2026-12-24, 79b524e): fire record version 9 keeps `"defuser"` = {first, how, drops};
    the Stats tab shows "Carried the defuser" (share of the attack rounds where the replay names the first carrier) and
    a "Defuser drops" moment; the debrief's objective section lists our first carriers and drops. Checked through the
    app's own `round_fire` on the 106 labelled rounds, the planter fallback taken from the replay
    (`objective_attempts`): first carrier 41 right, 2 wrong, 4 unknown of 47 (`d8_enrich_check.py` →
    `d8_enrich_check.txt`). **Open:** the 4 unknown rounds' carrier (a pickup or hand-out record; the five one-packet
    entities at 45 s are the lead).
  - Live the same day: stick rebuilt (packaged app checked: version 9) and its database re-read on a copy (1,375
    rounds, 0 failed; only fire records changed, every other total identical; 1,285 rounds with a carrier record, 1,073
    naming the first carrier), written back with `matches.db.bak-defuser-20261224` beside it. Server: busy check IDLE,
    redeployed (healthy, runs version 9), copy re-read (453 rounds, 0 failed; 452 records, 387 with a first carrier),
    merged with the server stopped (453 updated, integrity ok), backup `matches.db.bak-defuser-20261224`. Roster, all
    games, carried first: Elijah 112 of 547 attack rounds read (20%), James 38/222, Hector 16/180, Carter 11/58, Will
    14/42; 237 defuser-drop moments. Files `D:\R6_Archive\stick_defuser_2026-12-24`, `server_defuser_2026-12-24`.

## Sensitivity

**Solved** (2026-12-16). Mouse sensitivity is in the replay; `integration/sensitivity.py`, stored as
`round_<n>_sens`.

## Round start times and recordings

**Solved** (2026-12-18). A round's start = the header `datetime`. `analysis/vod_index.py` `spot` places a moment in an
OBS recording (OBS file names are local start times). Checked on video: a stored death lands on the second the round
clock shows it; recordings run about a second off the replay. Recordings from 11–16 December have no picture (the game
capture was missing from the recorded scene; fixed, not yet seen in a real session).

**2026-12-18, step 7 check over the stick's database (226 matches).** Scripts, readings and pictures in
`D:\R6_Archive\reports\step7_check_2026-12-18`.
- Stored round starts against the replay files: 216 matches (96%) have a replay; all 1,260 of their stored round
  starts equal the header's `datetime` exactly (`s7_collect.py`).
- Moments against the recordings (`s7_frames3.py`, `s7_ocr3.py`, `s7_final.py`): every kill before a plant with 11 s
  or more on the clock was placed the way the app places it (`spot`, no lead), the frame at that second was taken, and
  the round timer read from it. The timer was read by cutting out its digits and matching them against examples
  labelled by eye (no OCR library is installed); a digit that matched nothing clearly made the frame "unreadable",
  never a guess. The kill feed's own clock string is the expected value.
  - 74 matches (33%) fall inside a recording; 7 of those are in the four no-picture recordings (11, 15 and 16
    December), so 67 matches (30% of the database, every recorded match with a picture) were checked.
  - Up to two kills a round: 842 frames, 558 read. **495 of 558 (88.7%) within 1 second of the kill's clock, 309
    exact.** 58 of 67 matches (87%) had every reading within 1 second.
  - The rest are a steady offset per recording, not scatter: the 20 and 22 October recordings (matches 72–77) show
    the clock 2–3 s ahead of the kill (the frame lands 2–3 s early); 6 October (match 54) and 3 November (matches 92,
    93) 1–2 s. Inside one match the readings vary by at most 1 s in 62 of 66 matches with 3 or more reads. The app
    opens a moment 5 s early, so the kill is on screen in every case checked. Why those recordings are offset is open:
    untested ideas are the gap between the time OBS names the file and its first frame, and clock drift on the PC.
  - Unread frames: 77 in the no-picture recordings; the others either had no HUD bar on screen (9 of a sample of 16)
    or the reader missed a visible timer (7 of 16, all agreeing by eye: 2:11/2:08 in the 22 October recording,
    otherwise within 1 s).
  - Found on the way: the recorded game picture is not always in the same place. In the 12 November and 2 December
    recordings the HUD is drawn about 210 px right and a little larger, in 5 October slightly left; the reader looks
    along the whole top strip for "d:dd".
- **Not checkable yet: the fix for the black recordings.** It only affects recordings made after it (2026-12-18), so it
  needs one real session.

**Which replay belongs to which stored match: the fire backfill joined two games to one (found 2026-12-28).** While
checking abilities against each player's stored operator, 4 stick matches disagreed on almost every row (147: 70 of 70,
154: 58/100, 174: 80/80, 179: 60/100; every other match 0–3 rows). `scripts/backfill_fire.py` joins a replay folder to a
stored match by roster + a coarse time window (`analysis/match_identity.Index.find`), and on spring custom-game nights a
second game with the same roster fell in the window: 147 (Bank, 2026-02-10 18:11) also got the Border game of 18:44 and a
one-round game of 19:21; 154, 174, 179 got the night's second game. Each later folder wrote over the earlier one's
`round_N_shots`, so those matches' fire records (damage, guns, items, abilities) have been the other game's since the
first backfill (the v14 log shows "-> match 147" three times; also in the 12-21, 12-26 logs). The header operators settle
it: folder 18:11's rounds have the stored operators (Elijah on Finka), 18:44's do not (Frost, Goyo). Fixed (e6efbf6): a
round is written only when ≥ half the players compared are on the stored operator; otherwise "another game's: not
written" (`tests/test_backfill_fire_join.py`). `reread_replays.py` was not affected (first folder to refresh a match wins,
and it checks kills/deaths), and the server's 77 matches had no collision (it has one folder per match). Matches 11 and
198 differ on 1 and 3 rows, both on the fire record's side: 198's Noor is an operator id the gun table has no name for;
in 11 round 7 the header lost the player's roleName (the dissect last-player bug) and its `operator` field says Fuze, but
his only gun is a 16-round pistol with 96 in reserve, which is Montagne's P9 (named in round 9): the stored Montagne is
right, no correction.

## Damage nobody is credited for (roadmap steps 8 to 10)

**Open** (started 2026-12-18). Over 1,239 stored rounds: 88.2% of health lost is credited to a gun, 3.9% to a killer
with no shot behind it, 7.9% to nobody. First look at the 25 uncredited drops in the nine player-report rounds
(`D:\R6_Archive\reports\replay_re\uncredited_damage_2026-12-18`):

- Villa (208/3): Fuze cluster-charge breach records 1–3 s before and 2–5 m from Thorn, Kaid and Castle as they lost
  health with nobody shooting.
- Calypso (224/4): Thorn placed a Razorbloom Shell 1.3 s before and 7 m from Elijah's 27 + 36.
- Kanal (104/6): the wrong-looking "Doc" gadget above.
- Four large drops had an enemy shooting 2–4 s before, outside the 1 s window: health updates may lag shots.
- Skyscraper (164/4): Doc lost 31 three times in the second his teammate Castle fired 4 shots. Damage from a teammate
  is never credited today.
- The stored gadget time is when it was placed, not when it went off.

**2026-12-20, roadmap step 9 (branch `roadmap/step-9-gadget-damage`; scripts `g9_*.py` in
`D:\R6_Archive\reports\replay_re\step9_gadget_damage_2026-12-20`).**
- **Ground truth found: the stats.cc overlay's `siege.db` labels every hit.** `damage_events` has the victim, the
  instigator, a damage type (bullet, explosive, barbed_wire, laser, fire, gas, toxic, melee, projectile, paralyzed,
  ...), an item, the amount, health before and after, friendly fire, and where it came from and landed; `items.object_id`
  uses the same resource ids as the replay (e.g. T.R.I.P. `0x62BFAA46B3`, Razorbloom `0x55192E3449`). Times are whole
  seconds. Only its saved file is read, never how it gets the data. 12 matches, 1,687 hits; 10 have their replays
  archived (`g9_truth.py` lines each hit up with the replay's health drop, time-aligned per round on the deaths both
  record): 1,153 of 1,418 bullet hits and 161 of 199 other hits line up.
- Barbed wire does hurt: 5 a tick (Elijah, 2026-12-18). Other typical amounts: Kapkan's device 62, Surya gate 30,
  T.R.I.P. 22, Razorbloom 20 or more, Smoke's gas 15 a tick, Gu 3 or 12, Twitch's drone laser 5.
- Before step 9, of the 161 labelled non-bullet hits: 41 credited to the right player, 42 to someone who happened to be
  shooting, 78 to nobody.
- What the replay shows at those hits (`g9_features.py`): thrown and fused explosives come 0–3 s after the thrower's
  secondary (or ability) counter drops; Fuze's cluster charge 5–15 s, Flores's drone 6–13 s, Smoke's gas for several
  seconds after his ability counter; traps sit at the victim: Frost's mat 0 m, Gu 1–2 m, T.R.I.P. 2 m, Surya gate
  2–3 m, Razorbloom 2–7 m.
- Built `integration/gadget_damage.py`: a drop no shot explains goes to the enemy whose damaging trap is at the victim
  or whose damaging charge was used just before, when the amount fits that gadget. Scored on the 10 matches
  (`g9_rules2.py`): labelled non-bullet hits credited right 41 → 85 of 161, to nobody 78 → 28; bullet hits right
  1,061 → 1,062, wrongly credited 52 → 57. Of the labelled hits it moves from nobody to a player, 80% go to the right
  one. Health lost credited to nobody in those matches: 7.3% → 4.0%. The step 2 test over all 11 checked matches
  (`tests/test_statscc_check.py`, `R6_ALL_STATSCC=1`): damage credited to the wrong player 7.3% → 6.5%.
- Tried and dropped: also taking a hit away from a shooter when gadget evidence is strong (variant B): 9 more gadget
  hits right but 79 bullet hits lost. Gadget damage that lands while someone shoots the same player stays the
  shooter's. Still **open**: separating those.
- Checked on Elijah's recordings (`g9_video.py`, 12 hits on him the rules give to a gadget): Fuze's cluster charge
  going off fills the frame at the credited hit; two 5-point hits credited to Smoke's gas showed blood but no gas, and
  wire ticks 5 where gas ticks 15, so a 5-point use-credit for a wire carrier is now labelled Barbed Wire; the rest
  don't show the gadget in a single frame.

---

**2026-12-21, roadmap step 10: friendly fire and late hits. Open** (branch `roadmap/step-10-friendly-fire`; script
`g10_eval.py` in `D:\R6_Archive\reports\replay_re\step10_friendly_fire_2026-12-21`; `damage.attribute_evidence`
now takes a `trace` list that says how each drop was credited).
- Scored against stats.cc's labelled hits on the 10 matches with replays (47 friendly-fire hits, `is_friendly_fire`):
  - A teammate firing when an otherwise unexplained drop lands: 16 right, 18 wrong (they're usually shooting an enemy
    near the victim). Adding "and facing the victim within 25°" (`gadget_damage.facing`, from the stored yaw): 7 right,
    7 wrong.
  - An enemy shot up to 3 s before such a drop (the health write lagging): 5 bullet hits right but 14 other hits
    taken wrongly; with the facing check 4 right, 5 wrong.
  - A gadget of the victim's own side (their own included) at the drop: 6 right of 8, then 6 of 11.
- None of these is right often enough to show, so all are **off** (`damage.LATE_WINDOW = 0`, `damage.FRIENDLY =
  False`); the stored numbers are step 9's.
- Untested next: aim at the moment of each shot rather than the nearest yaw sample (the positions' 4 Hz yaw is coarse,
  and pitch isn't decoded); stats.cc's `hit_zone`, `source_x/y/z` for each friendly hit, to see what separates them; more
  labelled matches (only 47 friendly-fire hits so far: Elijah playing with the overlay running adds more).
- **2026-12-22, more labelled matches.** Elijah's 8 Ranked games of 2026-12-21 (overlay running): replays archived in
  `D:\R6_Archive\replays\2026-12-21_ranked_night`, the overlay's file in `...\step10_friendly_fire_2026-12-21\statscc_2026-12-22`.
  `g10_truth.py` (g9_truth on the step 10 code) lined up 1,096 more hits (44 friendly fire, 33 of them on a replay
  drop); `g10_merge.py` joins them to the first 1,617 (`g10_truth_all.json`); `g10_eval3.py` scores with friendly fire
  on (`g10_eval3.txt`). Over 18 matches:
  - Teammate firing and facing the victim: 22 credits, the right player 12 (11 with the late rule on). Of the 10 wrong,
    7 were an enemy's gadget the gadget rule missed and 2 an enemy's bullet.
  - Own side's gadget at the drop: 20 credits, the right player 12 (6 friendly fire, 6 the victim's own gadget, which
    stats.cc doesn't flag as friendly fire); 8 wrong.
  - Enemy shot up to 3 s early: 7 credits, 4 right.
  - Bullet hits: 1,740 right, 72 wrong player, 28 nobody (late off). The share stays where the first 10 matches had it,
    so more matches don't change the verdict: **still off, still open.** Untested: aim at the moment of each shot, and
    stats.cc's source point and hit zone per friendly hit (both in `g10_truth_all.json`'s rows).
- **2026-12-22, team kills: solved.** Elijah pointed out the 12-21 games had many players killing teammates (stats.cc:
  45 friendly hits in 6 of the 8, 18 of them kills; most in the Kanal game at 22:16 and the Fortress game at 23:07,
  listed by `g10_tonight.py`). The kill feed names the killer, and until now a killing drop by a teammate went to
  nobody. New rule (`damage.TEAM_KILLS`, on): that drop is the teammate killer's friendly fire, and so is any drop no
  enemy explains in the 10 s before the death while that teammate was firing (`TEAM_KILL_LEAD`). Scored with
  `g10_eval4.py` (`g10_eval4.txt`) over the 18 matches: 23 credits, the right player 22 (19 kills + 3 hits before them;
  the one wrong was a bullet stats.cc gives an enemy). Bullet hits unchanged (1,740 right). Health lost credited to
  nobody 6.2% → 4.4%. Friendly damage is stored per player (`friendly_damage`), never added to damage dealt. Nothing
  shows it yet. Non-fatal friendly fire that isn't followed by a team kill stays open (the rules above).
- 2026-12-22, live: the team-kill rule re-credited the stick's 1,375 stored rounds and the server's 453. Stick: 7,933
  damage to teammates (0.7% of all health lost), moved mostly out of "nobody"; gun credit 93.7% → 93.6% and gadget
  3.0% → 2.9% (a teammate's gadget that kills a teammate is now friendly). Server: 1,921 (0.5%). Roster team kills in
  the stick's feed: 8 (Elijah 6, James 1, Hector 1); most friendly damage is randoms' and enemies'. Untested: whether
  two team kills by Elijah (Thatcher) in one round on Lair, 2026-11-09, are real or a mislabelled side. The Stats tab
  shows the roster's numbers ("Team kills", "Damage to teammates", and a Team kills moments list). Scripts and the
  before/after databases: D:\R6_Archive\stick_teamkills_2026-12-22 and server_teamkills_2026-12-22 (g10_sum.py,
  g10_diff.py, merge_shots_g10.py).
- 2026-12-22, the two Lair team kills were wrong. Match 100 (Lair, 2026-11-09) is a one-round respawn game (47 kills,
  everyone dies 4-5 times) where both teams pick any operator; the feed's own stamps put Elijah's victims (Buck, Ash)
  on the other team. The Stats tab called a kill a team kill when the victim played the killer's operator side. Now it
  uses the teams (`match_sides`) first and the operator side only when a team is unknown. Roster team kills 8 → 6,
  and Elijah gets the 2 kills back. The fire record was never fooled (that round's friendly damage was 0). Test:
  `test_in_a_respawn_mode_an_enemy_on_an_operator_of_our_side_is_not_a_teammate`; the independent count in
  test_stats_page now leaves out rounds where more than five played one side's operators (the Dec 12 backup's feed
  has no team stamps).
- **2026-12-23, the dying player's last hit: solved, on.** Found while checking step 13's fights (below): in a trade
  that ends in a kill, the loser's hit on the killer is written, but their last shots are missing from the ammo stream,
  so nothing explained the drop. Rule `damage.DYING_SHOT`: a drop no enemy shot explains, on a player who killed an
  enemy 1 s before to 1 s after it, goes to the player they killed, as gun damage on the gun they fired last. Scored
  against stats.cc's labelled hits on the 18 matches (`g13_dying.py` -> `g13_dying.txt` in
  `D:\R6_Archive\reports\replay_re\step10_friendly_fire_2026-12-21`): 22 credits, 19 right (all bullet hits), the 3
  wrong were gadget hits. Bullet hits credited to nobody 31 -> 12; health credited to nobody 4.4% -> 3.5%. Windows
  tried: 2 s / 1 s (one more wrong bullet), 3 s / 1 s (the same), 2 s / 0 s (only 6 found), before the gadget rule
  (one gadget hit more right, otherwise the same). Step 2's test over all its matches: wrong-player share 6.5% (rule
  off, the same as the last number on record) -> 6.2%. Fire records are enrich version 7.
- **2026-12-23, non-fatal friendly fire: still open.** New leads tried on the same labelled hits (`g13_cache.py` keeps
  the decoded evidence in `g13_evidence.pkl`; `g13_friendly_look.py`, `g13_ff.py`, `g13_ff2.py`, `g13_ff3.py`):
  - stats.cc's friendly bullets come from closer than enemy ones (source to impact median 4.7 m against 8.9 m; 42%
    under 3 m against 4%). But among drops credited to nobody, the replay puts the right teammate a median 11.2 m from
    the victim and the wrong one 13.0 m: distance doesn't separate them. (The replay's distances are trustworthy: for
    correctly credited enemy bullets they match stats.cc's to a median 0.1 m.)
  - What the wrong candidates really were: 15 gadget or environment hits (barbed wire 5, gas 15, gas pipe 2 and 12,
    explosives) and 7 enemy bullets.
  - Best rule: exactly one teammate firing within 1 s, facing the victim within 45 degrees, and the drop not a
    gadget-sized tick (5, 15, under 8): 12 right, 1 wrong. But by night: Dec 15-17 10 right 0 wrong, Dec 21 2 right 1
    wrong, though Dec 21 has as many friendly drops credited to nobody (17 each). Found by trying several knobs on
    these same games, 13 credits in all. **Kept off**: a wrong credit blames a real teammate in the Stats tab. Needs
    more labelled matches to test on games it wasn't found on.
- 2026-12-22, stats.cc's siege.db used for a player review (last night, its matches 13-20 = our 229-236, all 8 games
  complete). Fights built from its damage events (bullet exchanges between two opponents, gaps ≤ 3 s; won = the other
  went down or died by you within 2 s). It records every player's damage, not only the overlay user's, so a lobby
  baseline exists. Last night Elijah won 48% and lost 24% of the fights where he hit first (his Dec 15-17 games: 68% /
  6%; everyone else in the same lobbies: 65% / 9%), with fewer fights per round (1.41 v 1.73). Head/neck share of hits
  unchanged (18% v 17%; lobbies 16%). Distance to the nearest living teammate at death, from stored positions: median
  8.2 m (his earlier non-scrim games 10.4 m). Untested: shot times are not in the stored fire record, so a full miss
  before a death can't be told from being caught; that needs the raw .rec. Comms for these games were not transcribed
  (competition gate); the packages hold self.m4a and team.m4a, randoms' in-game voice is only in the OBS game track.
  Outputs and scripts: D:\R6_Archive\reports\night_2026-12-21 (timeline.txt, fights.txt, scoreboards.txt).
- 2026-12-22, last night's comms transcribed on Windows (faster-whisper large-v3, int8, VAD; ~13x realtime). The OBS
  file's four tracks were extracted to 16 kHz wav: mix, mic (631 lines, 48 min of speech), Discord (Tanner, 382
  lines), "game" (922 lines). The game track is desktop audio: 744 of its lines repeat the mic or Discord within 6 s
  (`dedupe_game.py`), leaving 178 that are randoms' voice and the game's own announcer lines. Placed into rounds with
  stats.cc's round times and the recording start (1797907586, same PC clock); checked against his deaths: "I didn't
  know he was in sight" lands on the second Maverick killed him. Randoms spoke usefully only in game 1 (positions
  with pings, the 4-0 win). Open: whether randoms could hear his mic in every game (in game 1 one said "turn off your
  mic" right after his recording test); the transcripts don't say which voice channel he was on. Files:
  D:\R6_Archive\comms_2026-12-21 (by_round_all.txt, self/team/game_full/game_only.json, transcribe.py, by_round.py).
- 2026-12-23, the night report (roadmap step 12) rebuilds the 12-21 review from code (`analysis/night_report.py`,
  `analysis/night_comms.py`, `tools/night_report.py`). Every fight number in fights.txt comes out the same, for the
  night and for Dec 15-17 (`tests/test_night_report.py`). Differences from the hand report, all the hand report's:
  - a fifth re-peek it missed: Nighthaven #1 R1, Lesion against Blitz, three fights with them, the last fatal;
  - its alive counts were mixed: some taken just after his death ("2v5"), some before. The code always takes them
    just before the fight or death (Kanal R1 is 3v5 when he swung on Thorn);
  - "died while ahead" only means something against the last enemy (11 of 35 deaths had the team ahead, mostly early
    5v4s). Against the last enemy: 5, 4 of them in rounds won anyway (the hand report's four); the fifth, Nighthaven
    #2 R8 (2v1 to Warden), lost the round.
  - His words at a death: 8 of the 9 hand-picked quotes fall in death -5 s..+30 s; the DMR and mirror lines were said
    6 s before the death (mid-fight), so the window starts 10 s before.
  - Matching each game: stats.cc's games pair with ours through `match_identity` (roster plus round count), 8 of 8.
    stats.cc's own map and operator ids have no names in its file, so a game we don't hold shows "?" operators. Open:
    a name table could be built from paired games (its operators.name_id against our operator).
  - Transcription checked on a 2-minute cut: the Discord track at that time was digital silence (-120 dBFS) and was
    skipped instead of handed to Whisper; 7 of 10 game-track lines were copies of the mic and dropped.
- 2026-12-23, fights from the replay (roadmap step 13, branch `roadmap/step-13-fights`). Scripts and outputs:
  `D:\R6_Archive\reports\step13_fights_2026-12-23` (`s13_decode.py` -> `records.json`, `s13_compare.py` ->
  `compare_*.txt`, `s13_diag.py` -> `diag.txt`, `s13_missing.py`).
  - The fire record had only totals, no times. It now keeps each credited health drop (`hit_log`: second, shooter,
    victim, amount, health left, bullet or not, in stream order) and each second's shots (`shot_log`); fire_enrich
    version 6. `analysis/replay_fights.py` runs the night report's fight rules on them.
  - Against stats.cc on its 18 games (106 rounds, matches 219-236; the two clocks aligned per round on the deaths both
    record): 828 of its 925 fights found in the replay (90%); 144 replay fights it doesn't have. Of the matched: same
    first hitter 97%, same winner 96%, both 93%. Elijah's deaths: 70 of 71 paired, flags agree on 68-70 of 70.
  - **Found: in a trade that ends in a kill, the replay hands "hit first" to the winner** (`diag.txt`). Before any fix,
    stats.cc's "hit first and lost" was 91 over everyone and the replay's 59; 31 of the misses had the other player
    first. Two causes, both on the dying player's side:
    - their hit on the killer is written but credited to **nobody**, because their last shots are missing from the
      ammo stream (222/2: ToofsCrusade's 30 on the killer at 99 s, no shot of his after 97 s; 224/8, 227/4 the same).
      Looks like the magazine update of the tick a player dies in is never written. Untested beyond these rounds.
    - or it is written up to 2 s **after** their own death (222/2 Anthxxy67 hits at 131 s, died at 130 s).
    Rules in `replay_fights` (fights only, not the stored damage): an uncredited drop on a killer from 2 s before to
    1 s after their kill goes to the player they killed (`DYING_SHOT`); a bullet hit up to 2 s after the shooter's or
    victim's death moves to just before it (`LATE_WRITE`). Everyone's "hit first and lost" 59 -> 84 (stats.cc 91), same
    first hitter 95% -> 97%, "hadn't hit the killer" agreeing on Elijah's deaths 65 -> 68 of 70. Caveat: found and
    scored on the same 18 games; the windows were set from the samples, not tuned.
  - Elijah, replay against stats.cc: Dec 21 hit first 25 (won 12, lost 6) in both, hit second 37 (won 1; lost 26 v 27);
    Dec 15-17 hit first 59 v 50 (won 36 v 34, lost 5 v 3), hit second 53 v 57.
  - Still open: the 97 stats.cc fights the replay misses (most one-sided: the hits went to someone else or nobody) and
    the 144 replay fights stats.cc doesn't have (untested: whether those are wrong-shooter credits); whether the
    dying-shot rule should also credit the stored damage (it would move step 2's numbers, so it needs the g10 truth
    rows scored first).
  - Live on the stick the same day: database re-read (1,375 rounds, 0 failed), 2,747 of 2,776 roster player rounds have
    fights; the Stats tab's Dec 21 numbers for Elijah equal stats.cc's except "hadn't hit the killer" 25 v 24 and "team
    2+ ahead" 2 v 3 (`D:\R6_Archive\stick_fights_2026-12-23\verify.txt`).
- 2026-12-24, the player report rebuilt on the step 9-10 damage (roadmap step 10). Everything in
  `D:\R6_Archive\reports\player_report_2026-12-24`: `rep1.py` -> `report_data.json` (from `stick_matches.db`, a copy of
  the stick's database with the server's comms fetched in by `comms_fetch.py`), `rep_fights.py` / `rep_team.py` /
  `rep_deaths.py` add fights, scrim teammates and teammates' deaths, `rep_diff.py` -> `diff.txt` (12-18 against now),
  `deep_read.py` -> `deep.json`, `deep_diff.py` -> `deep_diff.txt`, `deep_check.py`, `make_page3.py` -> `rep_page3.py`
  -> `index.html`.
  - The damage fixes since 12-18 moved Elijah's own numbers little: damage a shot 3.31 -> 3.35, hit rate 8.6% -> 8.7%,
    same-gun hit ratio 1.32x either way, the per-gun ratios mostly within 0.05. Scrims moved most (damage a shot 2.53 ->
    2.70): gadget damage and dying shots land more often in fights against organised teams. Untested: whether that holds
    for the rest of the roster.
  - The nine moment rounds, re-read with `damage.attribute_evidence`'s trace instead of the step 2 copy the 12-18 script
    carried: 18 hits that had no source now have one (11 gadget: a teammate Fuze's Cluster Charges, James's
    Razorbloom, Elijah's own RCE-Ratero Charge x2, Claymore and Shock Drone, a Lion's Claymore or Frag; 7 dying shots,
    each within a second of that shooter's death in the feed and from a gun their operator carries). No hit that was
    credited moved. Not checked on video: these rounds have no recording with a picture.
  - Fights over all his stored rounds (1,286 with hit logs): 1.61 fights a round against 1.93 for everyone else in the
    same rounds; first hit in 44% of his fights against 51%; won 55% of those he hit first (59%), 7% of those he was hit
    first in (9%). In October to mid November (Twitch, Thatcher) 1.44 against 1.98. In scrims 1.46 against James 1.91,
    Hector 1.99, Carter 2.08. His deaths before hitting the killer: 77%, his teammates in the same rounds 74%.
    Untested: what share of the gap is the anti-gadget role (shots at gadgets count as shots, not fights).
  - The stick's database has never held comms: the Stats tab's "get comms" button fetches them, and nobody has pressed
    it on the stick. The server still has the same 60 matches as on 12-18 (22,442 lines).
  - Game types: `MatchType(7)` is Unranked, as already in `analysis/match_type.py`. `MatchType(22)` (12-11 x3,
    12-16 x2, 12-21 x2; the 12-21 pair were solo games on Nighthaven Labs) is still unnamed. stats.cc can't settle it: its saved files
    call every game of 12-15 to 12-21, the one Ranked game included, "BOMB / ESSENTIALS". Open: Elijah knows what he
    queued; the in-game playlist screen of a 22 game in a recording would also show it.

**2026-12-24, non-fatal friendly fire: partial, the teammate rule is on** (branch `roadmap/step-10-clock-lag`;
scripts `g14_ff_shift.py`, `g14_ff_misses.py`, `g14_score.py` and their `.txt` in
`D:\R6_Archive\reports\replay_re\step10_friendly_fire_2026-12-21`).
- Why the facing rule scored badly before: it read the teammate's facing at the late-stream second, about 1.3 s after
  the shot (see "Two clocks"). No new games were needed; the same labelled hits were re-scored.
- Per drop (`g14_ff_shift.py`, 90 labelled drops credited to nobody, 34 of them friendly fire): exactly one teammate
  fired within 1 s, faced the victim within 45 degrees, and the drop isn't tick-sized (5, 15, under 8). Facing read at
  the late second: 8 right, 1 wrong. Read 0.5 s earlier: 12 right, 1 wrong. Read at late second + 0.5 − 1.3 s: **11
  right, 0 wrong (Dec 15-17 6/0, Dec 21 5/0)**. The lag was measured on bullet hits, not tuned on these labels.
- In the app's own order (team kill, gadget, dying shot, then the teammate rule; `g14_score.py`, all labelled hits on
  18 matches): 9 credits, **9 right** (4 and 5 by night); friendly fire credited right 22 → 31 of 80, to nobody 34 → 25;
  bullet hits (1,760 right, 69 wrong, 11 nobody) and gadget hits (121 / 67 / 45) unchanged. The same rule without the
  lag: 9 right, 1 wrong (Dec 21 1/1).
- The 25 friendly-fire hits still credited to nobody (`g14_ff_misses.txt`): 11 are fire, gas or explosives (the own
  side's gadget rule stays off, 6 of 11 before); 9 have no facing sample near the moment (the stored tracks keep one
  sample a second); the rest faced the victim at more than 45 degrees or had no shot in the window. Untested: finer
  tracks (the 4 Hz positions) for the facing, and the own-side gadget rule with the lag.
- Built: `damage.FRIENDLY = True` with `FRIENDLY_FACING = 45`, one teammate only, tick sizes left out;
  `FRIENDLY_GADGET = False`; fire_enrich version 8. Shown as friendly damage in the Stats tab, never as damage dealt,
  and fights already skip damage between teammates.

## Overturned: things once written down as not possible

Kept so the pattern is visible. Each was found after a note said otherwise.

| Once written | What changed | When |
|---|---|---|
| Prep drones can't be tied to an owner | Drone ownership chain decoded | 2026-11-23 |
| Health and downs are not in the replay | Health property `0xC9762625` found | 2026-12-11 |
| Damage attribution impossible (every shot at the round end) | Wrong clock; `late_clock` times the late stream | 2026-12-11 |
| Attackers' weapons can't be linked to players | `chain_owners` reaches both teams, 96–97% (0b6c6ab) | 2026-12-10 |
| "Caught reloading" not possible from the ammo stream | Possible with `late_clock` | 2026-12-11 |
| Gadget use can't be timed | `late_clock` times the charge counters: each drop lands where the charge was used | 2026-12-20 |
| The no-plant defuser carrier "cannot be decoded from the .rec" | The dropped defuser is object `0x489933C177`; its drop bursts name the carrier (40 of 42 first carriers right vs stats.cc) | 2026-12-24 |
| The friendly-fire facing rule "about half right" (taken as the rule's fault) | The facing was read 1.3 s after the shot; at the right moment 9 of 9 | 2026-12-24 |
