# Shot / Fire-Discipline Decoding — Living Plan

*A multi-session build, tracked here so it survives resets/compaction. Update the checkboxes and the Status
line as we go. Owner intent: go DEEPER in the `.rec` than any public/pro tool — fire discipline is the next
frontier after positions/walls/drones/gadgets. Chosen 2026-12-09.*

**Status:** Phase 0 + Phase 1 DONE (`integration/shots.py`, validated: 403 shots). Phase 2 PARTIAL + CHARACTERIZED
(2026-12-09 deep session): **naming anchor fully solved** (`find_controllers` maps ALL 10 controllers→usernames,
both teams); **weapon→owner reliably solved for the DEFENDING team's 4–5 players** via the prep-loadout keyframe;
**attacker weapons are not attributable** from this `.rec`'s tail (characterized below, many approaches ruled out).
**NEXT: test the "defender keyframe" hypothesis on a round where OUR team defends; then ship team-level +
defender-side fire discipline (don't block on attacker attribution).**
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

**SOLVED — weapon→owner for the DEFENDING team (keyframe).** The round-start loadout is written as a tight
"keyframe" (~4.5 KB at ~42.48 M) for the DEFENDERS only: `[primary][secondary]` pairs (eids 305 bytes apart) each
preceded by its owner **controller at −139** (primary) / −444 (secondary). Direction is **owner-BEFORE**, confirmed
by TWO agreeing signals: (1) the −139 controller, and (2) a per-player "slot" entity ~−56 before the weapon's
`0x230be199` self-record where **slot = owner's pawn − 8** (`c107`→`0xf00ae756`=pawn `75e`−8 = X4ktrey). This cleanly
and redundantly attributes **4 of 5 defenders**; the 5th pair (`def8/def5`) is left UNRESOLVED on purpose — its
slot (`765`→ctrl+8) and elimination (→Huntindeer) DISAGREE, so we don't guess (honesty rule).
Example result (this round, defenders = the OPPONENT): X4ktrey/Alibi 47 sh, Mars/Thorn 11, Masterian/Doc 14,
ohboy/Lesion 96; Huntindeer/Warden ~17 (ambiguous).

**NOT SOLVED — attacker weapons (this round, OUR team).** Attacker weapons are declared spread across the tail
(42.6–42.98 M) during the round, embedded in a sea of two global-manager entities (`0xf00a076e`/`0xf00a0737`), with
NO keyframe, NO owner property, and controllers only incidentally nearby at variable distances. No structural link
found despite a wide sweep.

**Dead-ends proven this session (do NOT re-try without a new idea):**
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
- (a) **Highest value:** test the "defenders get the clean keyframe" hypothesis on a round where OUR team DEFENDS
      (any R## where LightningMusic6's team role = Defense). If it holds, we get our players' per-weapon shots on
      defense for free — ship that.
- (b) Resolve `def8/def5` (5th defender) — reconcile slot(ctrl+8) vs elimination; may need another round to learn
      the rule for the "boundary" pair.
- (c) Attacker attribution: likely needs a genuinely different source (e.g. the kill feed's weapon per kill, if
      dissect exposes it per-kill, to anchor shooter→weapon by time), or accept attacker shots as team-level only.
- (d) Filter gadget/drone weapon entities (keep real guns) once a team is attributed.
- Probes (this session, archived): `weapon_hash_discover.py`, `weapon_chain_bfs.py`, `weapon_cluster_map.py`,
  `weapon_known_dump.py`, `ctrl_forward_scan.py`, `pawn_outgoing.py`, `ctrl_wide_scan.py`, `nearest_ctrl.py`,
  `ammo_body_proximity.py`, `weapon_body_link.py`, `spread_neighborhood.py`, `team1_region_order.py`,
  `ctrl_username_test.py`, `validate_direction.py`, `slot_chain.py`, `slot_all.py`, `head_check.py`.
  Earlier: `weapon_owner_probe*.py`, `weapon_init_probe.py`, `weapon_ctrl_probe*.py`, `weapon_cluster_probe.py`.

### Phase 3 — Metrics  *(status: not started)*
- [ ] Per player per round: shots fired, reloads, longest spray (consecutive shots), shots-per-kill
      (shots / their kills that round).
- [ ] "Caught reloading": a reload within N s before the player's death (tie to the kill feed's `t`, like
      `comms_timeline`/`round_events` elapsed seconds).
- [ ] Store in `round_N_events` (or a new `round_N_shots` derived metric) at import, like positions/events.

### Phase 4 — Surface it  *(status: not started)*
- [ ] A **FIRE DISCIPLINE** section in the debrief (`analysis/team_facts.py`, fixed-order `assemble_report`),
      team-level + per-player shots-per-kill. Keep framing per the naming/role memories.
- [ ] Shots-per-kill / accuracy on the dashboard leaderboard where it fits.
- [ ] Server-side too (he wants server-first) — the debrief runs server-side via the shared `analysis/` code.

### Phase 5 — Accuracy (stretch, separate decode)  *(status: not started)*
- [ ] Decode HIT / health-tick TLVs on victims (antigravity report notes "health ticks"). Probe like the ammo
      TLVs. Then accuracy = hits / shots, damage dealt/taken, trade-by-damage.

---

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
  **When a team is reliably attributed, add the metric (Phase 3) + update the Status line.**
