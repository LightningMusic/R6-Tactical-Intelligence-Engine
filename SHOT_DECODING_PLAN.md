# Shot / Fire-Discipline Decoding — Living Plan

*A multi-session build, tracked here so it survives resets/compaction. Update the checkboxes and the Status
line as we go. Owner intent: go DEEPER in the `.rec` than any public/pro tool — fire discipline is the next
frontier after positions/walls/drones/gadgets. Chosen 2026-12-09.*

**Status:** Phase 0 (format) + Phase 1 (`integration/shots.py`, weapon-level shots) DONE + validated on a real
round (403 shots, 14 weapons fired). **NEXT: Phase 2 — tie weapon entity → player.**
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

### Phase 2 — Player association  *(status: not started)*
- [ ] Map weapon/pawn entity → player. Reuse/extend `positions.link_bodies` (body→username) and the
      `drone_owners` chaining idea; the weapon entity should chain to a pawn/body we already name.
- [ ] Filter out gadget/drone/deployable entities (by sample count + whether they chain to a real body).
- [ ] Result keyed by username, aligned to the round. Test the association on a real `.rec` (expect ~10 players).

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
  all pass) and validated on a real `.rec`: 403 shots, 14 weapons fired. NEXT: Phase 2 (weapon EID → player).
