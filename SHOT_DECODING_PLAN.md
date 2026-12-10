# Shot / Fire-Discipline Decoding — Living Plan

*A multi-session build, tracked here so it survives resets/compaction. Update the checkboxes and the Status
line as we go. Owner intent: go DEEPER in the `.rec` than any public/pro tool — fire discipline is the next
frontier after positions/walls/drones/gadgets. Chosen 2026-12-09.*

**Status:** Phase 0 + Phase 1 DONE (`integration/shots.py`, validated: 403 shots). **Phase 2 SOLVED for the
DEFENDING team — all 5 players, VALIDATED against operator magazine sizes** (2026-12-09, two independent
structural links agree; hypothesis verified across 6 rounds / 2 matches). Attackers remain unattributable and
that now looks like a genuine property of the format, not a missed link (evidence below).
**NEXT: implement defender-side per-player fire discipline (Phase 3) — it is validated and ready; keep the
attacker question open as its own task.**
**Findings + probe scripts:** `D:\R6_Archive\reports\replay_re\SHOT_FINDINGS.md` (durable).
**Why:** fire discipline (shots fired, shots-per-kill, spray, reloads, caught-reloading) is coaching the pro
replay tools can't get from a `.rec`. See the 2026-12-09 competitive-landscape report in `D:\R6_Archive\reports\`.

---

## What we already know (confirmed by probe)

- Ammo is in the raw movement stream (`integration.replay_utility.read_rec` → bytes) as TLVs. Hashes
  (little-endian in-stream), from **wnc-replay/replay-tool** (same source positions.py was built on):
  - mag (current rounds) `0x29C80A40` → bytes `40 0a c8 29`
  - loaded `0x3E6D5B6D` → `6d 5b 6d 3e`
  - reserve `0xAA4BBC34` → `34 bc 4b aa`
- TLV layout: `<hash:4> <type=0x04> <value> ... 0x22` (0x22 = field separator; loaded/reserve sit adjacent in
  a small per-weapon block). Read the u16 right after the type byte as the value (verify vs BINARY_FORMAT.md).
- The mag counter is **per weapon/pawn entity** and tracks shots: one entity's first 40 values stepped down
  `108→107→106→103` (shots) and jumped `103→178` (reload/swap); ~25 single-step decreases in 40 updates.
- Entity association: the nearest `0xF0`-prefixed id in the ~40 bytes before the TLV (`positions._ref_at`
  pattern) tied 308/435 mag TLVs to 34 entities — more than 10, so weapons/gadgets/drones are mixed in and
  need filtering/association to the ~10 real players.

## Reference material
- wnc-replay/replay-tool `BINARY_FORMAT.md` (exact ammo value layout, shot reconstruction) — FETCH before Phase 1.
- SorrowXXX/r6-rec-reverse `docs/FORMAT.md` (second-source spec, V7/V8 container).
- Our own prior art to mirror: `integration/positions.py` (entity refs, body→username linking),
  `integration/drone_owners.py` (controller→pawn→deployable chaining), `integration/walls.py`, `gadgets.py`.

---

## Phased plan (check off as done)

### Phase 0 — Lock the format  *(status: DONE 2026-12-09)*
- [x] Read wnc-replay `docs/BINARY_FORMAT.md` + `analysis/ammo.go`. FORMAT: an event is
      `<weapon_eid:u32 LE, F0-prefixed> <00 00 00 00> 77 CA 96 DE <TLV records>`; each TLV is 10 bytes,
      VALUE-FIRST: `04 <value:u32 LE> <tag:0x22|0x23> <hash:u32 LE>` (my first probe read value-after-hash =
      wrong). Up to 8 records; a record whose hash top-byte >= 0xF0 (an entity id) is skipped.
- [x] mag `0x29C80A40` = current magazine, decrements per shot; `loaded 0x3E6D5B6D` ~= mag size. A swap is a
      DIFFERENT weapon EID (own series); a reload is an increase under the same EID (ignored for shots). ammo.go
      rejects a single drop > 10 as a reset; we use RESET_DROP = 20.
- [x] mag alone is enough for shots; loaded gives the mag size for context.

### Phase 1 — `integration/shots.py`: weapon-level shots  *(status: DONE 2026-12-09)*
- [x] `ammo_events` (77 CA 96 DE anchor, value-first TLVs), `mag_series`, `weapon_fire`, `match_fire`.
- [x] Per weapon entity: shots (step-downs <= RESET_DROP), reloads (jumps up), resets (drops > RESET_DROP),
      updates, mag range, mag_size (from loaded). Pure; unit-tested on synthetic streams (`tests/test_shots.py`).
- [x] Validated on a real round: 403 shots, 14 weapons fired of 30 entities, mag sizes 21-31 (plausible AR/SMG).

### Phase 2 — Player association  *(status: PARTIAL + fully CHARACTERIZED 2026-12-09)*
Tested round: `Match-2026-12-05_22-45-20-52876-R05.rec` (one round, 43 MB; R05 ⇒ not concatenated). 10 players,
30 weapon entities, 403 shots.

**SOLVED — the naming anchor (all 10 players, both teams).** `replay_utility.find_controllers(data, usernames)`
maps every controller id → username from the file HEAD (the same roster scan comms/ready-states use). Two controller
groups, one per team: `0xf00ae718–71c` and `0xf00ae769–76d`. So the ONLY unknown is weapon→controller.

**SOLVED — weapon→owner for the DEFENDING team, all 5 players.** The defenders' prep loadout is written as a
tight keyframe. TWO independent structural links agree (use either; (B) is cleaner):

- (A) **Equip records.** `controller --0xca8dc027--> loadout slot` (exactly 2 slots per player, all 10 players,
  both teams — from the defuser RE). The record is headed by the owner's controller only **9 bytes** before the
  hash, so slot→player is unambiguous. **RULE: a weapon belongs to the NEXT equip record that FOLLOWS it**
  (pair-then-owner). Pair→equip distance varies (−600…−990), so use "next equip after", not a fixed offset.
- (B) **`0xc4dc5441`.** `controller --0xc4dc5441--> per-player entity`, then the weapon **init marker sits at +38**
  and the weapon eid at **+47**. Consistent +38 for all 5 defenders. (This is the `+47` that showed up as exactly
  10 hits in the early offset histogram.)

**DIRECTION IS OWNER-AFTER — my earlier owner-BEFORE reading was WRONG and shifted every player by one.**
Settled by a unique magazine signature: **Ela's Scorpion EVO 3 A1 holds 40 rounds (LOADED 41)** — nerfed 50→40
(rainbowsix.fandom / PC Gamer). The L41 weapon sits *before* the ElderGoose equip record. Full cross-check on
R02 (22:17), defenders = OUR team: Ela L41 ✓, Smoke FMG-9 L31 ✓ + SMG-11 L17 ✓, Castle UMP45 L26 ✓,
Mira Vector L26 ✓, Mute SMG-11 L17 ✓. Pair order is `[primary][secondary]`, eids 3 apart, offsets 305 apart.
**Validation lever to reuse: LOADED == magazine + 1 (chambered round).**

**VERIFIED across 9 of 11 rounds / 2 matches (implementation run): the attributed set is always
`the DEFENDING team MINUS the recording player`.** The recorder was LightningMusic6 in every round, and the
pattern is exact: when he ATTACKS, all 5 defenders resolve; when he DEFENDS, only his 4 teammates resolve and
**he is always the missing one**. So the local player's own loadout is replicated differently from everyone
else's — a concrete, separate lead (see NEXT). Example, R05 (22:45), defenders = opponent, all five:
X4ktrey/Alibi 17 sh, Mars/Thorn 47, Masterian/Doc 11, ohboy/Lesion 14, Huntindeer/Warden 96.
R01 of each match yields nothing at all (no keyframe) → emit nothing. Link (B) covers strictly more than (A):
it resolved R06 and R03 (22:45) where "next equip record" found nothing.

**NOT SOLVED — attacker weapons; a CHARACTERIZED NEGATIVE after nine approaches (see Phase 2 NEXT (c)).**
Attackers are never attributable in any round. Their weapons sit spread across the tail among two
global-manager entities (`0xf00a076e`/`0xf00a0737`), with no keyframe and no equip adjacency. Decisive details:
the per-player `0xc4dc5441` entity appears only twice for an attacker, both in the file HEAD, never in the
weapon region (defenders': 6–13 times, including the keyframe); and an attacker weapon's referenced entities
have ZERO overlap with any player's ~20-entity personal set. Attacker fire is therefore available only as a
TEAM aggregate (`other_side`), which is shipped and exact.

**Dead-ends proven (do NOT re-try without a new idea):**
- the weapon's own container (`1b <ent> 00000000` before the `0x29aa7aa5` field at the end of the init preamble)
  is a weapon TEMPLATE, not an owner — attackers share `0xf00feafc` (primaries) / `0xf00fea2f` (secondaries).
- the entity-valued TLV records that `shots.ammo_events` discards (hash slot top byte >= 0xF0) are neighbouring
  weapon entities, not owners. Checked — nothing lost by discarding them.
- slot→weapon is NOT a property of the slot's record (slot records carry no weapon ref).
- weapon is NOT a property value of a pawn/controller/body, and a weapon's record does NOT reference its owner
  (direction A/B over all hashes: only `0x230be199`/`0xd67fd11e` → weapon, both self-records; subjects are a shared
  intermediate `0xf00fe013`, referenced by everyone).
- bodies (movement entities, `0xf00fxxxx`) ↔ weapons: no property link either way.
- temporal/stream proximity: ALL ammo events + weapon entities live in the last ~500 KB (42.48–42.98 M); body
  position samples live at 0.2–37.7 M. No co-location (median gap ~5 M). Spatial match impossible (weapons have no
  FC position track).
- nearest-controller (whole tail): over-assigns in the spread region (one controller vacuums up 7 weapons) — the
  team-1 controllers recur 30+ times scattered. Head (<2 M): zero weapon entities.
- pawn→X outgoing (like pawn→deployable→drone): pawn→`0xa7e8eb9d`→(pawn−1 avatar), but that entity holds no weapons.

**NEXT (ranked):**
- [x] (a) **Implemented** 2026-12-09: `integration/shot_owners.py` (+ `tests/test_shot_owners.py`, 8 tests).
      `player_fire(data, usernames)` → per-player shots/reloads/weapons via link (B), cross-checked against (A),
      conflicts dropped; plus `total_shots` / `attributed_shots` / `unattributed_shots` so attacker fire stays
      visible as a team number. Reproduces every validated figure on all 11 real replays.
- [x] (b) **The recording player's own loadout — SOLVED by elimination** 2026-12-09
      (`shot_owners.recorder_weapons`). No new link was found; instead the keyframe is a CLOSED set of five
      defenders, so when four resolve and the recorder is not among them, the weapon left unclaimed inside that
      keyframe can only be theirs. Guarded hard: exactly four resolved, recorder not among them, at most one
      pair left over, and conflicted weapons are treated as DISPUTED (excluded from the leftovers, so they
      neither get assigned nor block the recovery). Marked `by_elimination: True` so a caller can treat it as
      weaker evidence than a decoded link.
      Validated by operator self-consistency: Elijah's pair is `L17`+`L7` in all three rounds he played Mute
      (SMG-11 16+1, shotgun) and `L21`+`L16` as Aruni (Mk 14 EBR 20+1) — the same operator gives the same
      magazine pair every time, and it correctly declines in all 5 rounds he attacked.
      Now covers 4 of 4 of his defence rounds that have a keyframe.
- [x] (c) **Attacker per-player attribution — CHARACTERIZED NEGATIVE** 2026-12-10. Attacker weapon records carry
      NO reference to anything player-specific. Shipped instead: `other_side` in `player_fire`, the attacking
      team's fire as a TEAM aggregate (shots/reloads/short_reloads/shots_per_reload). Verified exact — R05's 218
      unattributed shots are precisely the six attacker weapons (55+53+45+34+17+14). Trust it only when
      `players_resolved == 5`; 9 of 11 rounds qualify.
      **Nine distinct approaches, all negative — do not re-grind without a genuinely new idea:**
      1. property links both directions over every hash; 2. all 55 controller-outgoing hashes (15 give one
      entity per player) — none binds an attacker weapon; 3. the `+38` init-marker geometry that works for
      defenders (covers 7/30, all defender primaries); 4. proximity to controller / slot / pawn / body at every
      offset; 5. temporal + stream proximity (ammo is tail-only, 42.4–43.0 M; bodies 0.2–37.7 M); 6. spatial
      (weapons have no position track); 7. intersecting each weapon's referenced entities with each player's
      ~20-entity personal set — **zero** overlap for every attacker weapon; 8. the file head (no weapons there);
      9. elimination (works for the recorder only because the keyframe bounds the set at five — attackers have
      no keyframe, so nothing bounds them).
      Elijah's weapon-type-hash idea WAS partly right and is now resolved: `0xf00feafc` / `0xf00fea2f` are real
      shared TEMPLATE entities reached from the init preamble (`1b <template> 00000000` before `0x29aa7aa5`),
      but they group by weapon KIND and are shared across players (4 attacker primaries share `eafc` while
      their magazines differ), so they cannot identify an owner. Defender weapons get a UNIQUE container each;
      attackers share — the same asymmetry seen everywhere else.
      Attacker weapons use BOTH init variants (Type A `1a/1e`, and Type B `22/b6` — `befe`, `a3bc`, `a403`,
      `a56e`); the Type-B preamble was checked separately and also names no player.
      Likely cause (unproven): defenders' loadouts are in the prep-phase snapshot, while attackers hold drones
      during prep and their weapons are created per-spawn with no persistent owner binding in the property
      stream. If this is ever revisited, the one untried angle is a live-capture cross-reference, not more
      `.rec` archaeology.
- (d) Filter gadget/drone weapon entities (keep real guns); sanity-check odd `loaded` values (R06 Jager read
      L65, which fits no real magazine — likely a reserve value leaking into `loaded` for that weapon).
- (e) The 2 rounds with no keyframe (R01 of each match): find whether the loadout is written elsewhere there.
- (f) Then Phase 4: surface FIRE DISCIPLINE in the debrief, labelled honestly (defence-side, minus the recorder).
- Probes (this session, archived): `weapon_hash_discover.py`, `weapon_chain_bfs.py`, `weapon_cluster_map.py`,
  `weapon_known_dump.py`, `ctrl_forward_scan.py`, `pawn_outgoing.py`, `ctrl_wide_scan.py`, `nearest_ctrl.py`,
  `ammo_body_proximity.py`, `weapon_body_link.py`, `spread_neighborhood.py`, `team1_region_order.py`,
  `ctrl_username_test.py`, `validate_direction.py`, `slot_chain.py`, `slot_all.py`, `head_check.py`.
  Earlier: `weapon_owner_probe*.py`, `weapon_init_probe.py`, `weapon_ctrl_probe*.py`, `weapon_cluster_probe.py`.

### Phase 3 — Metrics  *(status: per-player shots/reloads DONE 2026-12-09 in `integration/shot_owners.py`)*
- [x] Per player: shots fired, reloads, per-weapon rows (eid, shots, reloads, mag_size), defence-side.
- [x] `shots_per_kill(player, kills)` — returns None at zero kills (no sample, not "infinitely wasteful").
- [x] **RELOAD DISCIPLINE** (`shots.mag_runs` / `shots.reload_discipline`, per player in `shot_owners`):
      `reload_after` = shots fired out of each magazine that was then reloaded, `short_reloads`,
      `longest_mag`, `shots_per_reload`, and `shot_owners.tops_off()` for the "reload after every peek"
      habit. Elijah's ask — "are they reloading more than they have to?" — needs no clock, just the ordered
      series. Deliberately uses NO magazine-capacity estimate: `loaded` is unreliable (reads 1, or 65) and the
      reserve pool leaks into the current-mag field as isolated large values, so neither capacity nor a
      "fraction of the mag" is trustworthy. Counting shots per magazine needs neither.
      GOTCHA fixed: a jump up with zero shots spent is the same reload arriving in two updates
      (`0 → 2 → 20`) — merged, or it invents a 0-shot magazine that reads as topping off (it was
      false-flagging a player who actually averaged 21 shots per reload).
      Real output: 3 of 18 players flag as topping off (4.0–7.5 shots per reload) vs 9.7–21.0 for the rest.
- [ ] Longest spray within a magazine (vs `longest_mag`, which is shots per magazine).
- [ ] "Caught reloading" — a reload shortly before the player's death. **NOT POSSIBLE from the ammo stream:**
      ammo events carry no usable timestamp (all in the tail registry, 42.4–43.0 M, far from the position
      stream). Reload HABIT is measurable; reload TIMING is not. Needs a different anchor or stays dropped.
- [ ] Store at import as a `round_N_shots` derived metric, like positions/events.

- [ ] Per player per round: shots fired, reloads, longest spray (consecutive shots), shots-per-kill
      (shots / their kills that round).
- [ ] "Caught reloading": a reload within N s before the player's death (tie to the kill feed's `t`, like
      `comms_timeline`/`round_events` elapsed seconds).
- [ ] Store in `round_N_events` (or a new `round_N_shots` derived metric) at import, like positions/events.

### Phase 4 — Surface it  *(status: debrief section DONE 2026-12-10)*
- [x] Stored at import: `round_obj.positions["shots"]` in `rec_importer._attach_positions`, riding in the
      positions blob exactly like `walls`/`drones`/`gadgets` (no new derived metric, loads wherever positions do).
- [x] **FIRE DISCIPLINE** section in the debrief: `team_facts.fire_discipline()` + `fire_discipline_lines()`,
      wired into `build_match_facts` and `assemble_report` (after MAN ADVANTAGE). Our players by NAME on
      defence; the attack side as a TEAM total with the reason stated in the line itself, so a thin section
      never reads as a thin performance. Side is inferred from whether the named players are ours — no extra
      plumbing. `tests/test_fire_discipline.py` (11 tests); 117 pass across the affected suite.
      Guards that came from looking at real output: shots-per-kill is hidden below `FIRE_MIN_KILLS` = 3
      (one kill gave a true but absurd "153.0 shots per kill"); the whole five-player side is listed rather
      than a top-N (a top-4 cut dropped Elijah's own line, the one reader who matters); habit claims need
      `FIRE_MIN_RELOADS` = 8 magazines; an unlisted player is explicitly called out as not measured.
- [x] **Shots/Kill column on the dashboard leaderboard** 2026-12-10.
      `dashboard_stats._fire_totals()` aggregates across matches (threaded through `build_dashboard` /
      `_players` as `shots_by_match`), rendered as column 8 in `gui/dashboard_view._render_board` with a
      tooltip spelling out the defence-only limit. A player with no measured rounds shows "—", never 0.
      Kills are counted only from the rounds that carry shot data, so both halves of the ratio cover the
      same rounds; raw replay usernames are mapped through `name_aliases` the way KOST's trade component
      does. `tests/test_dashboard_fire.py` (6 tests); 142 pass across every touched suite.
      MEASURED FIRST rather than assumed: the shot data lives inside the positions blob, so reaching it
      means decoding those blobs — on the real client DB (`G:\R6Analyzer\data\matches.db`, found by LABEL)
      that is 267 blobs over 47 matches in **0.42 s**, cheap next to the match load the dashboard already
      does. So it does NOT need its own derived metric; the storage design stands.
- [ ] Server-side: the debrief runs server-side through the same `analysis/` code, so the section comes along
      once a match is re-imported with the shot data. Older matches have no `shots` key → section is omitted.

### Phase 5 — Accuracy (stretch, separate decode)  *(status: not started)*
- [ ] Decode HIT / health-tick TLVs on victims (antigravity report notes "health ticks"). Probe like the ammo
      TLVs. Then accuracy = hits / shots, damage dealt/taken, trade-by-damage.

---

## Sample-size warning (learned the hard way 2026-12-09)
`tops_off()` on Elijah flipped from True to False when ONE more round was added (reload_after went
`[7, 3, 3]` → `[7, 3, 3, 13]`). Reload habit needs many rounds before it means anything — a per-round or
few-round read is noise. Never put a habit claim about a player in a debrief off a handful of reloads; report
the raw `reload_after` and the sample size alongside any verdict. The 11 test replays are also PUG games
(Elijah doesn't recognise any of the other usernames), so they are good for decoder validation but NOT a
source of coaching conclusions about the team.

## Validation (do throughout)
- Shots-per-kill should be plausible: a few to ~10+; a 1-shot headshot kill vs a spray-down should both appear.
- Reload count should fit mag size (e.g., mag ~30 → a reload roughly every ~30 shots on full autos).
- Cross-check against the kill feed we already have (`round_N_events`) — the shooter's shots should bracket
  their kills in time.
- Guard like the other decoders: emit nothing rather than guess when the data can't be read (so "not measured"
  never reads as "didn't shoot").

## Risks / open questions
- Value encoding may be weapon-dependent (packed weapon id + ammo) — Phase 0 resolves this.
- Entity→player association is the hardest part (34 entities → 10 players); lean on the existing chaining code.
- Older imports won't have shots until re-imported (like the other per-round derived metrics).

## Session log (append one line per working session)
- 2026-12-09: feasibility probe — ammo TLVs found, mag steps down = shots confirmed. Plan written. Build not started.
- 2026-12-09 (later): Phase 0 — read wnc-replay BINARY_FORMAT.md + ammo.go; locked the value-first TLV format
  (my first probe had value/hash order backwards). Phase 1 — wrote `integration/shots.py` (+ `tests/test_shots.py`,
  all pass) and validated on a real `.rec`: 403 shots, 14 weapons fired.
- 2026-12-09 (Phase 2 start): identified the weapon→controller→pawn→username chain; ruled out several dead ends;
  mapped the first cluster (4 ctrls / 8 weapons) via the init block's −139 controller, but coverage was partial.
- 2026-12-09 (Phase 2 deep session, 17 probes): CHARACTERIZED the tail fully. Wins: (1) `find_controllers` maps ALL
  10 controllers→usernames both teams — naming anchor solved; (2) the DEFENDING team's prep loadout is a tight
  keyframe giving reliable weapon→owner for 4/5 defenders (owner-BEFORE: −139 controller AND slot=pawn−8 agree).
  Hard limit: attacker weapons are spread with no owner link — ruled out property links (weapon↔pawn/body),
  temporal/stream proximity (ammo is tail-only, 42.48–42.98 M), spatial (no weapon positions), nearest-controller
  (over-assigns), head (no weapons). This round defenders=opponent, attackers=our team, so OUR per-player shots
  aren't here — but the keyframe=defenders pattern means rounds where WE defend should yield our data (NEXT: verify).
  Nothing committed to `integration/` for Phase 2 (would be a guess for 6/10). Plan rewritten with the full map.
- 2026-12-09 (Phase 2 BREAKTHROUGH — Elijah pushed back on "not possible", correctly). He argued the in-game
  replay viewer shows everyone's gun so the link must exist. That push found it: I had overlooked `0xca8dc027`
  (controller→loadout slot) from my OWN defuser RE notes. Chain found, then a second cleaner link `0xc4dc5441`
  (+38 init marker / +47 weapon eid). Also CAUGHT AND FIXED my own off-by-one: direction is owner-AFTER, proved
  by Ela's unique 40-round Scorpion EVO (LOADED 41) — my earlier 4-player numbers were shifted by one player.
  Hypothesis verified: keyframe == DEFENDING team, across 6 rounds / 2 matches; all 5 defenders now attributed
  and operator-mag validated. Attackers: enumerated all 55 controller-outgoing hashes, none binds them; their
  per-player entity never appears in the weapon region (only in the file head) — looks structural.
  **Lesson: when Elijah says a signal must be in the replay because the game shows it, dig harder before
  concluding a negative — and re-check my own prior findings/notes first.**
- 2026-12-09 (Phase 3 landed): built `integration/shot_owners.py` + `tests/test_shot_owners.py` (8 tests, pass;
  11 with test_shots.py). Ran it over all 11 real replays: reproduces the validated figures exactly, and
  revealed the precise rule — **attributed = defending team MINUS the recording player** (Elijah is the missing
  one in every round he defends; all 5 defenders resolve when he attacks). Link (B) covers more rounds than (A).
  Next: the recorder's own loadout (b) — bounded and high value since it's always Elijah — then attackers (c).
- 2026-12-10 (recorder + attackers): recorder SOLVED by elimination inside the closed 5-defender keyframe
  (`shot_owners.recorder_weapons`, guarded; validated by operator self-consistency — Mute L17+L7 all three
  rounds, Aruni L21+L16 — and it declines in all 5 rounds he attacked). Attackers: nine approaches, all
  negative, now a documented negative with `other_side` shipped as the honest team-level substitute (exact:
  218 unattributed = the six attacker weapons). Elijah's weapon-type-hash idea resolved: templates are real
  but group by KIND and are shared, so they can't identify an owner. 24 tests pass.
  **Phases 0–3 complete. Phase 4 (surface it in the debrief) is the remaining work.**
