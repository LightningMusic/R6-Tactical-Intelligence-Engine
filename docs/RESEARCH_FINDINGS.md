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
- **Open:** pitch (only yaw is decoded).

Places: `analysis/places.py` learns floors and bomb-site areas from where players stood. Room names exist only where
someone labelled them on `/rooms` (Border, Chalet, Coastline, Kanal). The game itself shows a room name on screen
("B Servers", "EXT Forklift Alley"); finding that label in the replay is **open, untested**.

## Map state and map data

**Partial** (cameras and hatches: 2026-10-21, 524eb7d). **Map data is an open research question, roadmap step 11** (Elijah, 2026-12-18: the replay viewer rebuilds the map as it was,
and things like gas pipes and default cameras seemed identifiable, so the replay should hold map state).

What has been found (2026-10-19 to 10-21, `integration/walls.py`):
- An **object-introduction stream** (`62 73 85 FE` packets) introduces fixed level objects: a stable 8-byte level id,
  position (+16), a rotation quaternion (+28), a type (+57).
  - Breakable surfaces (soft walls, floors, hatches): Border 2F alone has 590, and drawn from the replay they make a
    readable floor plan. `walls.map_objects`.
  - Type `0x725A7F58`: count grows with the map (Border 8, Villa 9, Chalet 8, Nighthaven 11), mounted high (z up to
    7.8 m): read as **security cameras**. Label provisional.
  - Type `0x2959F6D0`: **exactly 8 on every map checked**, floor level, in doorways, with a facing: labelled "hatch",
    **unconfirmed**.
- Destruction updates carry a global resource id per weapon or gadget (Thermite `0x094688197C`, Ace `0x38FD1CF6EE` /
  `0x4186FA2EF1`, ...), so what broke a surface is recorded.
- Reinforcement pool `0xF820DE67` on the defending team (10 down to 0); each reinforced wall decoded.

What hasn't been tried yet (open):
- A full catalogue of every object type in the introduction stream: counts per map, heights, whether each type is
  constant across matches of the same map. Gas pipes (e.g. on maps with breakable gas lines), default cameras and other
  interactive map props should show up as their own types if they are there.
- Whether non-breakable geometry is referenced at all (asset ids, prop ids, strings) beside the map id `worldid`.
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

**When a gadget is used or goes off: open.**
- Tried (2026-11-29, 2026-12-07): the gadget charge counters (primary `0x4FBDD114`) have the right values (how many
  were used), but all their records sit at 99%+ of the stream, and timing them with the movement clock put every one
  at the round end. A counter-drop check on 216 throws found no drop within 2.5 s of a throw.
- **Untested:** timing those counter records with `late_clock`. That clock was only found on 2026-12-11, after these
  tries, and it is the one that correctly times shots and health in the same part of the file. This is the first
  thing to try in roadmap step 9.
- Also untested: detonation or trigger records for Razorbloom Shells, Gu mines, Kapkan traps, Fuze cluster pellets,
  grenades, C4 and Flores's drones (not in the placed-gadget list at all).

## Walls, breaches and charges

**Solved for what is listed.** `integration/walls.py` `decode_walls`: reinforcements (who, where, when), breaches (time,
operator, soft or hard, position, objects broken), placed charges with whether they went off. Fuze's cluster pellets
show as soft breaches by Fuze.

## Operator bans

**Solved** (2026-12-18). Not in the header and not read by r6-dissect; each round repeats its ban list in the body
(record marker `DA 69 14 D5`, picture id = the header's `roleimage`, `0x5ECAFF18` side, `0xA9A2612E` team + 1).
`integration/bans.py`. Checked 12 of 12 against stats.cc.

Map vote: **open.** Tried: the header (names only the map played) and the ban records; stats.cc doesn't save a vote
either. The vote happens in the lobby before recording starts, so it may not be in the file. Untested: a scan of the
body for the other maps' world ids.

## Who carries the defuser

**Partial.**
- Solved when a plant or defuse happens: the active countdown on one attacker's slot item (`DEFUSER_TIMER`
  `22 A9 C8 58 D9`, 187 packets on the planter against 2 on others) marks the carrier, who is the planter.
- Rounds with no plant: tried six ways in 13 probes (2026-12-06/07): position packets, link graph, charge counters,
  timer counts, a dropped defuser after the carrier dies, slot-item records. None separated the carrier in those
  rounds. Full notes `D:\R6_Archive\reports\replay_re\DEFUSER_FINDINGS.md`.
- **Untested:** the defuser pick-up or swap event between attackers, a round-start spawn record naming the first
  carrier, and anything in the late stream (`late_clock` didn't exist then).

## Sensitivity

**Solved** (2026-12-16). Mouse sensitivity is in the replay; `integration/sensitivity.py`, stored as
`round_<n>_sens`.

## Round start times and recordings

**Solved** (2026-12-18). A round's start = the header `datetime`. `analysis/vod_index.py` `spot` places a moment in an
OBS recording (OBS file names are local start times). Checked on video: a stored death lands on the second the round
clock shows it; recordings run about a second off the replay. Recordings from 11–16 December have no picture (the game
capture was missing from the recorded scene; fixed, not yet seen in a real session).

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

---

## Overturned: things once written down as not possible

Kept so the pattern is visible. Each was found after a note said otherwise.

| Once written | What changed | When |
|---|---|---|
| Prep drones can't be tied to an owner | Drone ownership chain decoded | 2026-11-23 |
| Health and downs are not in the replay | Health property `0xC9762625` found | 2026-12-11 |
| Damage attribution impossible (every shot at the round end) | Wrong clock; `late_clock` times the late stream | 2026-12-11 |
| Attackers' weapons can't be linked to players | `chain_owners` reaches both teams, 96–97% (0b6c6ab) | 2026-12-10 |
| "Caught reloading" not possible from the ammo stream | Possible with `late_clock` | 2026-12-11 |
| Gadget use can't be timed | Only tried with the wrong clock; reopened | 2026-12-18 |
