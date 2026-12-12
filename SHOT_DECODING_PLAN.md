# Shot / Fire-Discipline Decoding — Living Plan

*A multi-session build, tracked here so it survives resets/compaction. Update the checkboxes and the Status
line as we go. Owner intent: go DEEPER in the `.rec` than any public/pro tool — fire discipline is the next
frontier after positions/walls/drones/gadgets. Chosen 2026-12-09.*

**Current status (2026-12-11): shots, owners (both teams), health, damage-to-shooter and gun names are
all decoded; only shots are stored at import. Read "Where it stands" under NEXT below — the text that
follows here is the 2026-12-10 research history.**

**Status (historical):** Phase 0 + Phase 1 DONE (`integration/shots.py`, validated: 403 shots). **Attacker selected-loadout
to weapon-init links are now directly observed:** controller `0x39e5d1e8` -> loadout entity -> primary/secondary
item/template refs (`0x2ba12793` / `0x83409903`) -> the same ref in Type A or Type B weapon initialization.
Validated on 11 local rounds and three archived R05 rounds spanning 2025-10, 2026-04, and 2026-09. In
`22-45 R03` and `22-45 R05`, the mapped per-player counts sum to the then-assumed attack-team aggregate
(172 and 218); the archive-scale audit below shows that `other_side` is not guaranteed to be attack-only, so
these sums are not independent validation of total attacker fire. In R05, all five attackers and all six
firing weapon entities are mapped. The older
`0xc4eb30b4` component/EID-offset approach remains
experimental; its archive-wide failures do not test this new direct item-ID match. Other complete-baseline
rounds still have shot-count gaps. A 760-round archive follow-up exposed and fixed an overly narrow Type-B
filter: the actual subtype byte varies, while the selected-slot ref at `-27` and weapon EID at `+16` remain
the useful exact match. Across all 760 archive replays, direct slot/init and item-to-child links assign all
226,997 shots to a unique controller/loadout with no owner conflicts; 226,268 map to named players and 729
to unnamed controller owners. Seven weapon records (61 shots) disagree with the older player attribution and
remain under review. The earlier `other_side` coverage percentages and exact-round comparisons against it are
retracted. This is strong multi-generation evidence, but exact weapon-model labels remain open. No production
code was changed.
**NEXT (2026-12-10, after the chain landed and the archive was re-scanned — see Phase 4c / 4d):**
1. ~~Replace `weapon_owners`' fixed-offset path with the slot-item chain.~~ **DONE** (`0b6c6ab`): both
   sides resolve, 96–98% of shots, 32 of 40 benchmark rounds naming all ten players.
2. ~~Re-scan the archive and regenerate the fire-discipline report.~~ **DONE**: `shots_archive_v2.jsonl`,
   760 rounds, 0 failures, 720 s. Report at `FIRE_DISCIPLINE_ELIJAH_2026-12-10_CORRECTED.md`.
3. ~~Make `tops_off`/`SHORT_MAG` magazine-relative.~~ **DONE** (`0b6c6ab`): `shots.short_mag_for`.
4. ~~Backfill `matches.db`.~~ **DONE 2026-12-11** (`scripts/backfill_shots.py`): **85 of 113 matches,
   446 of 611 rounds** now carry shots, up from zero. The earliest-timestamp join named in the old plan
   text does NOT work — see Phase 6 — so it joins by roster via `analysis/match_identity.py`.
5. **Phase 5 — HEALTH FOUND 2026-12-11: property `0xC9762625`, type tag `0x04`.** Written only when
   health CHANGES, on a contiguous family of ten per-player entities (`0xf013fdf1`…`0xf013fe6f`,
   ~15 apart) that is NEITHER the body `positions.py` tracks NOR the controller — which is why the
   first search missed it. Max values are **100 / 110 / 125**, exactly Siege's armour ratings, and the
   series are textbook damage (`110 -> 68 -> 37 -> 6 -> 0`; `110 -> 0` for a one-shot).
   I first reported this as NOT FOUND; Elijah pushed back on the reasoning (the game's replay viewer
   shows health, and that data is per-game so it cannot be server-side) and he was right.
   Full write-up, the correction, and ~14 probe scripts:
   `D:\R6_Archive\reports\replay_re\phase5\FINDINGS.md`.
   **Remaining before it is a metric:** link entity → player (death order + armour maximum should pin
   it); tighten the reader (some series mix in a decrementing field, and only 4 of 7 end at 0);
   and prefer **damage dealt ÷ shots** over a hit count, because health is written on change so
   several quick bullets collapse into one update. Attribution to a SHOOTER is still open — the write
   names the victim only; correlating drops against ammo-stream shot timing plus facing is the route.
   **Also worth doing regardless:** shot geometry — a shot taken facing a near surface with no enemy in
   the facing cone is a structural shot, reusing the geometry that already validated the position
   decode (killer faces victim within 15° in 95% of kills).
6. ~~Phase 5 follow-through.~~ **DONE 2026-12-11**: `integration/health.py` + 16 tests;
   `scripts/scan_damage.py` scanned all 527 competition rounds (0 failures);
   `scripts/damage_per_shot.py` solves the per-player rate by NNLS regression over 524 rounds
   (R² = 0.75), since the health write names the victim and never the shooter.
   **Result:** team-wide **6.7% of shots touch a person** at ~41 damage a hit. Per player,
   Elijah **2.34** damage/shot sits level with Hector 2.25 and Zander 2.12 (intervals overlap), so
   his 53.3 shots/kill is NOT him missing more — he spends **125 damage per kill** against their 69
   and 85, i.e. his damage does not convert into his own kills. Only Will (4.74) is clearly above
   the rest. **THIS WAS WRONG — SUPERSEDED the same day by item 7.**
7. ~~Shooter attribution.~~ **DONE 2026-12-11** (`integration/damage.py`, `3b036c8`). The blocker
   was a wrong assumption of mine: **shots are NOT in the movement stream.** Ammo events sit at the
   same offsets as the health writes and the clock (~42.2M–42.75M of 42.8M); movement is everything
   below. Timing a shot with `positions.decode_round_timed`'s clock therefore clamped all 256 shots
   in a round to 132.5 s. `damage.late_clock` times both from the late stream's own readings (the
   Nth reading is second N, reproducing the feed's `elapsedSeconds` exactly). A drop goes to
   whichever ENEMY fired most in the window before it: **76% agreement with the feed's named killer
   over 527 rounds, 94% of damage attributed** (`scripts/scan_attribution.py`, 463 s, 0 failures).
   **Result, and it reverses item 6:** `shots/kill = (dmg/kill) / (dmg/shot)`, and the team's
   dmg/kill is nearly constant (109–123, a 1.13× spread — one health bar, as physics demands) while
   dmg/shot spans 1.56×. So the shots-per-kill spread is **how often shots land**, not conversion.
   Elijah is lowest at **2.31** dmg/shot (5.7% of shots hitting) against 2.45–3.62 for the others;
   opponents with ≥400 shots median 2.11. The item-6 regression was **collinear** — he appears in
   447 of 527 rounds, so his shots column absorbed damage dealt by whoever he fired alongside, and
   it produced an impossible 69–147 dmg/kill spread. Prefer direct attribution.
8. ~~Weapon naming.~~ **DONE 2026-12-11** (`b27e229`, `1144dff`, `f509f97`). Each weapon's init
   record carries its STARTING ammo, and `(operator, loaded, reserve)` names the gun
   (`integration/weapons.py`). Names come from the game itself: Elijah recorded every operator's
   loadout in the shooting range, transcribed to `integration/operator_loadouts.json`, and
   `scripts/match_weapon_names.py` matches them to the replays' fingerprints and GENERATES
   `integration/weapon_catalog.py`: **111 of 114 guns, 100% of solid-fingerprint shots.** Limits:
   Jager P12/P-10C read identically ("P-10C or P12"); AUG A2 collides with 552 Commando (IQ) and MP5K
   (Wamai); CSRX 300 and Super 90 never fired by >= 3 players. Operators come from dissect
   `roleName` (`weapons.operator_of`) — `operator.name` is the pre-swap pick in ~10% of rounds.

### Where it stands (2026-12-11, end of day) — the decode is ahead of the app

Everything above is DECODED and validated, but only shots reach the database at import. Damage,
health and gun names run in `scripts/` and the archive reports only — `integration/damage.py`,
`health.py` and `weapons.py` are imported by nothing in `app/`, `analysis/` or `gui/`. So the
debrief and dashboard still show shots-per-kill only. **NEXT, in order:**

1. ~~Store at import~~ **DONE** (`5458251`): `integration/fire_enrich.round_fire` adds gun
   name/slot per weapon row and damage/hits per player and per gun to the round_N_shots record;
   the importer and `scripts/backfill_fire.py` both call it.
2. ~~Surface it~~ **DONE** (`5458251`): debrief lines carry damage per shot + "Guns: …";
   dashboard has a Dmg/Shot column. `scripts/fire_report.py` prints exactly what the app shows.
3. ~~Caught reloading~~ **DONE** (`fe519ef`, `integration/reload_timing.py`): 6.3% of deaths over
   6 matches. **Found on the way — PHANTOM SHOTS:** during a reload the current-mag field holds the
   reserve pool (8 → 157 → 127 → 30) and on any magazine ≤ 20 the 157 → 127 step passed RESET_DROP
   as shots: 12.6% of all counted shots, 31% of Elijah's, 49% of the TCSG12's. Fixed
   (`shots.without_reserve`). **Every shot-derived figure from before fe519ef is invalid**,
   including the 2026-12-11 "lands least often" and "DMR costs more" findings — recompute with
   `fire_report.py` after `backfill_fire.py` rewrites the database. **Recomputed** (client db,
   1,083 rounds): Elijah 3.23 dmg/shot, 4th of 6; his DMR/slug guns are his best.
   **Longest spray: NOT MEASURABLE as specified.** The late-stream clock ticks once per second, so
   a DMR tapped twice a second and a held trigger look the same. Needs a sub-second anchor first.
3b. **Server side DONE 2026-12-12**: the server's matches.db had ZERO fire records (0 of 463
   rounds). `backfill_fire.py` run in the container over the 90 packages, joined exactly via
   server_packages → server_parsed_matches (the roster/time join missed 19 scrims): all 78
   matches, 461 rounds. Debriefs regenerated newest-first by `regen_server_debriefs.py`.
4. **Shot geometry** (structural vs aimed shots): facing a near surface with no enemy in the cone.
5. Per-gun table operator labels: rescan with `round_weapons` instead of the jsonl's operator field.
4. ~~Shot geometry~~ **DONE** (`df185c6`, `integration/shot_geometry.py`): a shot is toward an
   enemy if a living enemy is within 30 degrees of the shooter's facing that second. 96.2% of 818
   killing-second shots pass over 55 rounds; 76.2% of all shots do. Upper bound (no walls).
5. ~~Per-gun operator labels~~ **DONE** by the backfill: every stored weapon row now carries the
   gun name from `round_weapons` (roleName operator), not the jsonl's operator field.
6. ~~McLovin-85 vs LightningMusic6~~ **SETTLED 2026-12-12 for the chain**: weapon 0xf003e125 reads
   31/150, which is Lesion's T-5 SMG, and LightningMusic6 was Lesion. McLovin-85 was Pulse, whose
   pool has no 30-round gun (UMP45 is 25+1). The fingerprint settles owner disputes in general:
   a gun the claimed owner's operator cannot carry is not theirs.

### Phase 6 — the database's own metadata was wrong (2026-12-11)

Found while backfilling, and each one silently broke an analysis:

* **`matches.datetime` is not the match time.** For a run of 2026-09 matches it is the IMPORT time
  (five share a datetime to within six seconds — `_played_at` fell back to `_now()`); three
  2026-09-21 matches are exactly 5 h out from a since-fixed double UTC→local conversion. An
  exact-timestamp join therefore found **5** of the 22 matches we held replays for and called the other
  17 "not in the database". Fixed by joining on the **roster** (`analysis/match_identity.py`): the
  opposing five change between games, so a full ten-player overlap is specific to one match even inside a
  scrim block. Round counts agreed on all 22. Repair: `scripts/fix_match_metadata.py`.
* **Shots-per-kill was divided by the kill FEED**, which is incomplete and incomplete by *different*
  amounts per player (Elijah 22 vs 67 real kills; Hector 18 vs 24), so it REORDERED the dashboard column
  rather than just inflating it — 142.6 vs 43.1 where the truth is 46.8 vs 32.3. Both the dashboard and
  the debrief now take kills from `player_round_stats`. (`32ed019`)
* **No `match_type` column existed on the client**, though the importer always read it, so a pug and a
  competition custom lobby were indistinguishable once stored. Schema **v6** adds it; `build_dashboard`
  filters to competition matches so the recovered pug history can live in the same database without
  polluting team win-rate. 63 of the 107 recovered matches have only ONE roster player in them.
* **Opponent names split by case** (`UNI`/`uni`, `Gators`/`gators`), duplicating teams wherever opponents
  are grouped. `"Imported"` is NOT an opponent — it is the placeholder
  `build_matches_from_import_results` writes on every import.
* **The replays were never missing.** All 90 session packages are on the server in the `r6_data` Docker
  volume (4.5 GB); the 2026-10/11/12 counts match the database's match counts exactly. Local copies now
  under `D:\R6_Archive\server_uploads\` and `D:\R6_Archive\replays\server_2026\`.
  **Check the server volume before ever saying replay data is gone.**
**Findings + probe scripts:** `D:\R6_Archive\reports\replay_re\SHOT_FINDINGS.md` (durable).
**Why:** fire discipline (shots fired, shots-per-kill, spray, reloads, caught-reloading) is coaching the pro
replay tools can't get from a `.rec`. See the 2026-12-09 competitive-landscape report in `D:\R6_Archive\reports\`.

---

## Attacker selected-loadout item/template -> weapon-init link (new research)

This is a different and stronger path than the `0xc4eb30b4` component/EID-offset heuristic:

1. `controller --0x39e5d1e8--> loadout entity` (the established loadout-owner link).
2. The loadout entity's `0x2ba12793` value is its primary-slot item/template EID; `0x83409903` is its
   secondary-slot item/template EID. Both fields were found for all ten players in `22-45 R05`, and all ten
   owners matched a direct controller link (no `handle - 7` fallback).
3. Weapon initialization carries a matching reference:
   - Type A: the template/container entity appears at init offset `-20`, in the bytes
     `[1b][template EID][00 00 00 00][29 aa 7a a5]`. This ID can recur across several weapon instances; it
     groups them and is not, on its own, a player ID.
   - Type B: the selected item EID appears at init offset `-27`, in
     `[23][item EID][00 00 00 00][3b d7 3f c1][01 01][1a][29 aa 7a a5]`; the weapon EID is at +16.

The init EID is joined to the per-weapon ammo series. The owner/slot join is exact ID equality, not proximity
or an inferred EID delta. A repeated Type-A template can map multiple weapon instances to one player's slot;
counting those instances as distinct guns remains unsafe. If multiple loadouts share a template ID, that
match must be treated as ambiguous rather than assigned to whichever player is nearest.

**Exact R05 cross-check (`Match-2026-12-05_22-45-20-52876-R05.rec`):** all five attacking players have direct
loadout records, and the six firing attacker weapon entities map as follows. `Loaded` is the maximum decoded
loaded-ammo value; gun-model names are not yet independently decoded.

| Player / operator | Primary item EID -> weapon entity (shots / loaded) | Secondary item EID -> weapon entity (shots / loaded) |
|---|---|---|
| LightningMusic6 / Twitch | `0xf00fe468` -> `0xf00fa900` (0 / 21) | `0xf00fe444` -> `0xf00fa6fd` (17 / 17) |
| Dutcher_YT / Zofia | `0xf00f0e4e` -> `0xf00fa403` (14 / 31) | `0xf00f0fcf` -> `0xf00fa400` (0 / 16) |
| GRkingTay / Iana | `0xf00feafc` -> `0xf00fa56e`, `0xf00fb4d3`, `0xf00fb2a5`, `0xf00f85bc`, `0xf00f80c7` (0, 0, 45, 0, 34 shots) | `0xf00fea2f` -> `0xf00fa56b`, `0xf00fb4d0`, `0xf00fb2a2`, `0xf00f85b9`, `0xf00f80c4` (all 0 shots) |
| Zyn_fiend69 / Thatcher | `0xf00fd3b7` -> `0xf00fa3bc` (53 / 31) | `0xf00fd398` -> `0xf00fa3b9` (0 / 3; capacity is anomalous) |
| TreyL42 / Ace | `0xf00f1be0` -> `0xf00fbefe` (55 / 31) | `0xf00f1b61` -> `0xf00fbefb` (0 / 17) |

Loaded values on Iana's primary entities are 21, 21, 21, 13 (anomalous), and 21; all five secondary
entities report 14. The six entities with nonzero shots total `17 + 14 + 45 + 34 + 53 + 55 = 218`, exactly matching
`shot_owners.player_fire(...)[\"other_side\"][\"shots\"]` with `players_resolved == 5`. The remaining selected
items resolve to zero-shot entities in this round. Iana has multiple weapon-init instances referencing the
same primary item EID; three primary instances and all five secondary instances had zero decoded shots. That
is evidence of repeated/stale instances, not a reason to count every instance as an extra gun.

The exact item/template-to-init signatures were also found in all 11 local rounds (R01–R06 across two matches) and in
archived R05 samples from 2025-10, 2026-04, and 2026-09. These checks mapped 9–10 attacker weapon entities
per round; the archived samples did not have a complete independent attack-team baseline. For local totals,
`player_fire` was called with the replay recorder resolved from `recordingProfileID`; all nine non-R01 rounds
then had `players_resolved == 5`. The first column below counts only primary/secondary firearm slots. The
operator-gadget column comes from the same init/item match joined to the known `0xc7a0d64c` loadout field.
`Residual` is attack-side ammo not yet joined to any recognized selected item.

| Round | Primary + secondary | Operator gadget | Residual | Attack-side ammo total |
|---|---:|---:|---:|---:|
| `22-17 R02` | 160 | 0 | 5 | 165 |
| `22-17 R03` | 144 | 21 | 0 | 165 |
| `22-17 R04` | 197 | 2 | 5 | 204 |
| `22-17 R05` | 148 | 8 | 5 | 161 |
| `22-17 R06` | 103 | 5 | 0 | 108 |
| `22-45 R02` | 109 | 1 | 0 | 110 |
| `22-45 R03` | **172** | 0 | 0 | **172** |
| `22-45 R04` | 172 | 6 | 16 | 194 |
| `22-45 R05` | **218** | 0 | 0 | **218** |

Five rounds now reconcile exactly after separating operator-gadget ammo from firearm slots:
`22-17 R03`, `22-17 R06`, `22-45 R02`, `22-45 R03`, and `22-45 R05`. The aggregate in the last column
comes from the same ammo decoder, partitioned by the independently resolved defender owners; it is an
independent ownership cross-check, not an independent shot-count parser.

The gadget cross-check is concrete: the 21-count R03 entity `0xf0061182` matches Nomad's operator-gadget
item `0xf0062ced` (its mag trace `[20, 0, 1, 0, 0, 0]` and loaded value 1 are not a credible firearm magazine);
the R06 five-count entity `0xf0099e81` matches Buck's operator-gadget slot; and the R02 entity
`0xf00c174d` matches Ash's operator gadget for one count. Other rounds also link Zofia, Iana, and gadget
ammo to their operator-gadget slot. No nonzero secondary-gadget slot was found in these nine rounds.

The remaining residual entities have no recognized Type A/B init-to-loadout-item link and report low or
inconsistent loaded maxima (1–6); they may be other gadget/ammo state rather than missing firearms. That is
still a hypothesis to verify. Do not equate every `weapon_fire` entity with a firearm.

An additional structural sweep over all **102 archived R05 files** found direct controller-to-loadout links
in 101 files, 1,705 primary/secondary slot references, and 2,025 Type A/B init records matching the strict
signatures above. Of those init records, 1,421 repeated a selected item EID; **no item EID was linked to more
than one loadout owner** in the sweep. This does not mean every file is a complete ten-player replay: six had
fewer than ten item-linked init records, several archived replays exposed only 4–8 player records, and one
file contained no decompressed gameplay state. Treat missing owners/links as unknown, not as evidence against
the mapping.

The owner-to-loadout-item bridge is structurally present across these sampled replay generations. The
archive-scale check below maps nearly all ammo shots across both teams, but does not independently validate
attacker-only totals because `other_side` includes unrecognized defender fire. Complete shot coverage is not
proven. Keep weapon-model labels separate from the stronger owner/slot evidence.

### R05 model-name candidates (inference, not decoded labels)

The 2026-12-05 R05 sample provides a useful second stage: once a primary/secondary slot is attached to an
operator, its `LOADED`/`RESERVE` signature can be compared with that operator's legal weapon pool. This gives
specific candidates, but does **not** reveal a model string or asset ID in the replay. The evidence is from
the same ammo decoder and the operator roster; treat it as a constrained inference, not an independent
validation of the decoder.

| Operator / slot | Observed `LOADED` / `RESERVE` | Candidate | Confidence and caveat |
|---|---:|---|---|
| Twitch primary | 21 / 140 | 417 | High candidate: fits the 417 rather than Twitch's 26-round F2 or 7-round SG-CQB. |
| Twitch secondary | 17 / 96 | P9 | High candidate: fits the 17-round P9. |
| Zofia primary | 31 / 150 | M762 | High candidate: fits a 31-round M762, not the high-capacity LMG-E. |
| Zofia secondary | 16 / 90 | RG15 | High candidate: fits the RG15 signature. |
| Iana primary | usually 21 / 160 | ARX200 | High candidate: the repeated 21-round instances fit ARX200 rather than 31-round G36C; one stale instance reports 13 loaded. |
| Iana secondary | 14 / 91 | MK1 9mm | High candidate: fits its observed 14-round signature. |
| Thatcher primary | 31 / 150 | L85A2 | High candidate: fits the 31-round L85A2 rather than the 26-round AR33. |
| Thatcher secondary | 3 / 43 | P226 Mk 25 | Roster-only candidate: the loaded value is anomalous and cannot identify the model. |
| Ace primary | 31 / 150 | AK-12 | High candidate among Ace's primary options; not yet matched to a replay asset identifier. |
| Ace secondary | 17 / 96 | P9 | High candidate: fits the 17-round P9 signature. |

This makes model identification plausible when the operator's weapon pool plus ammo signature leaves one
candidate. It is not yet a general model decoder: shared magazine signatures, stale/duplicated instances,
operator balance changes, and anomalous loaded values can leave multiple candidates. The safe generalized
result should therefore be `candidate` only when the legal pool and observed signature uniquely agree, and
`unknown/ambiguous` otherwise. Next validation should test alternate weapon choices for the same operators
and expand the candidate table across operators before any production labels are proposed.

### Archive-scale attacker-link check and capacity data

The supplied `D:\R6_Archive\reports\replay_re\shots_archive.jsonl` has 760 round rows across 129 matches,
and matching raw `.rec` files are available for all 760. The archive's `shots.players` stores weapon-level
details for users the old resolver attributed; `shots.other_side` is only an aggregate, not an attacker-only
weapon list. I tested the raw data using controller -> loadout (`0x39e5d1e8`) -> slot item
(`0x2ba12793`, `0x83409903`, `0xc7a0d64c`, or `0xf7b590d8`) and then either exact Type A/Type B init-ref
equality or an item-to-child entity property. No application code was written.

Across all **760** replays there are **226,997 shots in 9,072 firing entities**. Every firing entity maps to
one controller/loadout with **no cross-owner conflicts**. The Type A/Type B slot/init path covers **224,928
shots**; item-to-child properties `0xd67fd11e` and `0x7b6e4c2f` add the remaining **2,069 shots** (1,995 and
74 respectively). In total, **226,268 shots (99.68%)** map to named players; **729 shots** map to raw
controller/loadout owners that have no matching archive username, across 22 rounds. Among named shots,
**104,925 are attacker fire** and **121,343 are defender fire**. This is owner attribution, not decoded
weapon-model naming.

The archive's old player records are a useful but imperfect cross-check: **2,009 of 2,016 weapon records**
agree on owner, covering **38,614 of 38,675 shots**. Seven weapon records disagree (61 shots); four have zero
shots, while three have nonzero counts. Two nonzero cases are recorder weapons assigned by the old
by-elimination fallback (16 and 22 shots), while the direct slot/init path points to another defender. The
remaining 23-shot mismatch is old owner `McLovin-85` versus `LightningMusic6` on
`Match-2026-04-14_15-21-44-20052-R02`: the Type-B weapon init for `0xf003e125` contains exact primary-slot
ref `0xf0033fe8` from LightningMusic6's controller-linked loadout, and its item record points to the same
ammo entity. The direct chain is stronger structural evidence, but preserve this as an unresolved cross-check
disagreement rather than assuming either resolver is infallible.

In the **93** rows with `players_resolved == 5` and `recorder_role == Attack`, there are **31,231 shots in
2,100 ammo-bearing entities**. Exact slot/init joins account for **30,984 shots** (30,851 named: **13,142
attackers** and **17,709 defenders**, plus 133 under two unnamed controller/loadout owners). All **15,864**
shots in the older defender-player records map back to those same defenders. The other **247 shots in 61
entities** have no recognized Type A/Type B init, but the item-to-child links resolve 57 entities / 240 shots
via `0xd67fd11e` and four / seven shots via `0x7b6e4c2f`. Combined, all 31,231 shots map to a unique
controller/loadout; 31,098 are named (**13,324 attackers**, **17,774 defenders**) and 133 remain unnamed.

This subset explains the `other_side` contamination: its 15,367 shots comprise 13,324 named attacker shots,
1,910 additional named defender shots missing from the older player records, and 133 shots whose controller
team is unknown. The earlier 82.2%/85.5% attacker-coverage and 15/23 exact-round claims against this aggregate
are retracted; `other_side` is not attacker ground truth.

An EID +/-3 neighbor appeared for 35 of the 61 no-init entities, but it was not needed for attribution and is
not accepted as an owner rule. Directly linked primary/secondary pairs use different signed EID offsets
across the sampled replay generations, while the residual neighbors do not consistently follow the
same-generation pair direction. Keep exact slot/item references as the guard; do not infer owner from numeric
adjacency. The 760-round result is strong multi-generation evidence, not proof of behavior in every replay.

The archive contains **2,016 player-attributed weapon-capacity observations**. Capacity 32 occurs 20 times
(14 Kaid and 6 Skopos observations), so 32 must remain in the candidate set; it can represent a 31-round
magazine plus chamber. These observations can help construct and test an operator/capacity lookup, but the
archive does not name every weapon and does not expose attacker per-weapon capacities in `other_side`.
Operator + capacity can discriminate candidates only after a weapon-pool table exists; it cannot supply the
missing owner link on its own. The user-provided estimate that the junk rate is about 5% has not been
independently reproduced here; filtering criteria should be made explicit before using it as a benchmark.

### Operator/slot capacity-profile sweep (research only)

Using the exact controller -> loadout -> primary/secondary slot link above, I profiled firing entities only
when the owner and firearm slot were both unique. Across the 760 replays this produced **3,633 attacker
entity observations** in **85 operator/slot groups** covering 44 operators, plus 4,533 defender observations.
This converts the owner breakthrough into operator-constrained weapon evidence without relying on the
contaminated `other_side` aggregate.

The largest observed `LOADED` value (`mag_size` in `weapon_fire`) forms recurring signatures that agree with
several operators' legal weapon pools. For example, Ace primary was 31 in 140/149 observations; Amaru primary
split between 51 (16/40) and 7 (14/40); Deimos primary was 41 in 51/65; and Finka primary was 100 in 83/135
and 31 in 49/135. These are consistent with the relevant current Ubisoft loadout choices: Ace's AK-12 /
M1014, Amaru's G8A1 / SuperNova, Deimos's AK-74M, and Finka's 6P41 / Spear .308. See
[Ubisoft Ace](https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/operators/ace),
[Amaru](https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/operators/amaru),
[Deimos](https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/operators/deimos), and
[Finka](https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/operators/finka).

Other repeated primary signatures worth validating against a time-appropriate weapon pool include Jackal
31/51 (52/73 and 17/73 observations), Lion 21/51 (79/164 and 73/164), Nomad 21/41 (30/83 and 46/83),
Osa 31/51 (38/69 and 24/69), Twitch 21/26 (17/84 and 63/84), and Zero 26/31 (42/62 and 14/62).
These are capacity-family candidates, not decoded weapon names; several observations per operator are
anomalous, and different models can share the same capacity.

**Reliability gate:** this sweep used the maximum `LOADED` value, which is not a trustworthy capacity field
for every entity (the decoder already documents reserve-like and anomalous readings). A second pass using
the per-entity modal `LOADED` value found a mode in at least two samples with >=60% agreement for 3,995 of
8,166 unambiguous owner/slot entities; only 489 met >=80% agreement, leaving 4,171 without a stable mode.
Do not treat the histogram above as a general weapon-name decoder. Before emitting a name, require a
version-appropriate operator weapon pool, a clean ammo/capacity signature, and exactly one compatible model;
otherwise retain an ambiguous/unknown result. The current Ubisoft roster may not match older replay seasons.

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

### Phase 2 — Player association  *(status: defender SOLVED; attacker owner association reproduced, still experimental)*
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

**ATTACKER OWNER ASSOCIATION FOUND — do not confuse it with the earlier direct-link dead ends below.**
The value-first `0xc4eb30b4` field resolves through the established deployable-owner chain, and its subject
entity has a repeatable EID relationship to nearby weapon-init records. A re-scan that parses both init
variants found 23 primary/secondary pair instances across the 9 available R02-R06 rounds. Each pair has
`primary = secondary + 3`; in these observations, the component subject is 8 or 9 EID steps below the primary
and 5 or 6 below the secondary. In `22-45 R03`, this maps five distinct owners to five distinct attackers.
The primary's Type-B init carries its weapon EID at offset +16 after `5f 85 cc 85`, not at the Type-A +9
offset, which explains why the earlier Type-A-only scan missed some primaries. The Type-B preamble does not
name a player/controller, but it does carry the selected loadout item EID; matching that to the player's
loadout record provides the indirect owner link documented above.

**Historical `other_side` comparison (not an independent total test).** In `22-45 R03`, the five linked
attacker primaries are:
X4ktrey69/Twitch 31, Mars5639/Deimos 5, Masterian15210/Finka 0, ohboyimcrxppled/Sledge 23, and
Huntindeer556/Jackal 113 shots. Their sum is **172**, exactly matching the `other_side.shots` value returned
by `shot_owners.player_fire` for that round when all five defenders resolve. The five owners are distinct, the
pair EIDs are distinct, and the paired secondaries report zero shots. A later archive-wide audit found that
`other_side` can also include defender shots missed by the older resolver, so this arithmetic does not
independently validate that the attacker total is exactly 172. The direct loadout-item equality remains
positive owner evidence.

This is not yet a general production rule: other rounds have incomplete owner-linked coverage, some
owner-linked pairs are zero-shot or malformed, Iana has five pair instances in one round, and the R05
Twitch-side candidate includes reserve-like ammo leakage. Treat `other_side` as an unresolved-fire aggregate,
not an exact attack-team total, even when five defenders resolve.

**Historical generalization check (2026-12-10):** scanned one R03 (or middle-round fallback) from each of
130 archived matches spanning `Y10S3` through `Y11S3`; the archive contains 765 rounds total. The signed
EID relationship flips across the replay versions:
- Common `Y10S3`/`Y10S4` sample pairs use `(P - subject, S - subject)` values
  `(-4,-7)`, `(-5,-8)`, `(-6,-9)`, `(-7,-10)`, `(-8,-11)`, or `(-9,-12)`.
- Common `Y11S1`/`Y11S3` sample pairs use `(7,4)`, `(8,5)`, `(9,6)`, or `(10,7)`.
- These are empirical families, not a complete grammar. A few samples also produced distant offsets such as
  `(24,21)`, `(-24,-27)`, and `(39,36)`; they are not accepted as owner links yet because nearby-pair
  coincidences have not been ruled out.

The common signed patterns still preserve a three-EID gap between primary and secondary, and the nearby
`0xc4eb30b4` value resolves to a roster player in a subset of cases. Extending the same common-offset rules
over all 765 archived rounds (not just one representative round per match) yielded 1,400 owner-resolved
primary candidate mappings, 679 with decoded fire, and 16,600 candidate primary shots. These are aggregate
observations across rounds, not 1,400 unique weapons. The earlier comparison against the 93 `other_side`
aggregates (then treated as independent attack totals) is invalidated by the archive-scale audit below; its
zero exact matches are not an attacker-coverage result. Some linked candidates are zero-shot, gadget-like,
duplicated, or have invalid magazine signatures; many firing entities remain unlinked. The EID sign change is
a concrete generalization improvement, not evidence that attribution is complete.

The archive-wide scan had no parsing errors. Per-month results (candidate mappings / firing candidate rows /
candidate primary shots / rounds with five defenders resolved, historically treated as an attack-team total)
were:

| Archive month | Mappings | Firing rows | Candidate shots | Totals available |
|---|---:|---:|---:|---:|
| 2025-10 | 141 | 40 | 386 | 1 |
| 2025-11 | 40 | 8 | 158 | 0 |
| 2025-12 | 241 | 39 | 267 | 3 |
| 2026-01 | 171 | 37 | 300 | 0 |
| 2026-02 | 157 | 101 | 2,893 | 0 |
| 2026-04 | 141 | 99 | 2,814 | 31 |
| 2026-09 | 509 | 355 | 10,128 | 58 |

Most archive rounds lack five resolved defenders, so they cannot provide an independent full attack-total
comparison. The 93 complete-baseline rounds are the measured subset for the zero exact-sum result.

**Earlier direct-link dead ends (the selected-loadout item bridge above is a new exception):**
- the weapon's own container (`1b <ent> 00000000` before the `0x29aa7aa5` field at the end of the Type-A init)
  is a weapon-kind/template reference, not a player/controller ID. By itself it is not an owner link. The
  new result is that selected loadout slots can reference the same template EID; equality with the init
  reference then maps the weapon to a player when that template belongs to a unique loadout owner.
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
- [x] (c) **Attacker per-player attribution — direct weapon-owner links characterized negative; new component
      link found 2026-12-10 (see below).** The earlier search found no owner reference on the weapon entity
      itself. The value-first `0xc4eb30b4` edge below is a genuinely new path through a neighboring init
      component, and supersedes the earlier "attackers remain unattributable" conclusion. At the time,
      `other_side` was believed to be the exact attack-team aggregate when `players_resolved == 5`; the
      archive-scale audit below disproves that assumption. It remains an unresolved-fire aggregate.
      **The previous nine approaches were negative for the direct links they tested; don't re-grind them:**
      1. property links both directions over every hash; 2. all 55 controller-outgoing hashes (15 give one
      entity per player) — none binds an attacker weapon; 3. the `+38` init-marker geometry that works for
      defenders (covers 7/30, all defender primaries); 4. proximity to controller / slot / pawn / body at every
      offset; 5. temporal + stream proximity (ammo is tail-only, 42.4–43.0 M; bodies 0.2–37.7 M); 6. spatial
      (weapons have no position track); 7. the earlier intersection of direct owner/component entities with
      weapon-record references — **zero** direct owner overlap; that did not test the newly discovered equality
      between a loadout slot's item EID and the Type-A/Type-B init field; 8. the file head (no weapons there);
      9. elimination (works for the recorder only because the keyframe bounds the set at five — attackers have
      no keyframe, so nothing bounds them).
      Elijah's weapon-type-hash idea WAS partly right and is now resolved: `0xf00feafc` / `0xf00fea2f` are real
      shared weapon-kind/TEMPLATE entities reached from the init preamble. A template ID alone is not an owner
      and may recur across weapon instances; however, selected primary/secondary loadout records reference
      those item IDs, so a unique owner-to-item match is informative (see the new bridge above). Defender
      weapons also have their own distinct container path.
      Attacker weapons use BOTH init variants (Type A `1a/1e`, and Type B `22/b6` — `befe`, `a3bc`, `a403`,
      `a56e`); the Type-B preamble has no player/controller ID, but it does contain the selected loadout item
      reference used by the new bridge above.
      The earlier prep-snapshot / per-spawn explanation was a hypothesis, not a result; the new component edge
      demonstrates that at least some attacker weapon initialization data retains an indirect player link.
- [x] **Operator-constrained weapon candidates — cross-round signal, not a general owner link (2026-12-10).**
      Scanned all 9 locally available non-R01 rounds with `players_resolved == 5`; among attacker weapons that
      fired, the only entities with a non-sentinel `loaded` value of 51 or 150 were two 50-round candidates
      and one 150-round candidate:
      - `Match-2026-12-05_22-17-48-52876-R02.rec`: all five defenders resolve. The attacker roster includes
        Jackal, and only Jackal among those five can equip the PDW9. Unattributed entity `0xf0053113` has
        `loaded` values 50/51 and a repeated 50-round current-mag trajectory; strong evidence for
        **Monkeyking46551's PDW9**.
      - `Match-2026-12-05_22-45-20-52876-R03.rec`: a different Jackal, Huntindeer556, is on attack. Entity
        `0xf00dfd23` again has `loaded == 51` and a trajectory beginning at 50; strong independent evidence
        for **Huntindeer556's PDW9**. The repeated capacity in two different matches, with different Jackal
        players and no other 50-round-capacity attacker weapon in the scanned rounds, makes this a credible
        operator-constrained identification rule.
      - A `loaded == 26` signature (25-round magazine plus chamber) is consistent with the F2 or AR33,
        but the new owner-field evidence corrects the capacity-only inference: `0xf006116c` (76 shots,
        sw1ng_ova as Twitch, 22-17 R03) and `0xf00de04b` (31 shots, X4ktrey69 as Twitch, 22-45 R03) both
        have an owner-linked pair consistent with Twitch's F2 + P9. `0xf0099c24` (43 shots, 22-17 R06) is
        instead linked to TestyKoals (Ash), despite its 26-round capacity. This is a material mismatch with
        the expected operator loadout; do not identify an F2 by capacity alone, and keep the relationship
        under validation. The separate `0xf0050db4` 26-round entity in 22-17 R02 has no confirmed owner link;
        the earlier Thatcher/AR33 assignment was roster-only and is not established.
      - In `22-45 R03`, entity `0xf00de038` has a 41-round signature and 5 shots. Deimos is the only
        attacker in that roster whose primary options include a 40-round AK-74M, making this a plausible
        **Deimos AK-74M** candidate, but the sample is small.
      - **Shot-count caveat for both PDW9 entities:** the current-mag series also contains reserve-like spikes
        (e.g. values 121/160), so do not treat the current `weapon_fire` shot totals (124 and 113) as clean
        per-player counts until the ammo parser handles these anomalies.
      - `Match-2026-12-05_22-17-48-52876-R05.rec`: all five defenders resolve. Unattributed entity
        `0xf008afeb` has `loaded == 150` throughout, reserve 151, and a clean magazine trajectory
        `150 -> 125` counting exactly 25 shots with no reload. Zofia is the only attacker who can equip the
        LMG-E, whose 150-round magazine matches: **strong evidence this is Zofia Mallikue's LMG-E**.
      - **Important ambiguity checks:** another 26-round firing entity occurs in `22-45 R02`, whose listed
        attacker roster has no obvious F2/AR33 option; a 26-round entity in `22-17 R04` is compatible with
        Flores (AR33) and Twitch (F2), but the new owner field maps it to TestyKoals (Flores) and it fired
        once. A 41-round entity also occurs in `22-45 R02`
        where Deimos is not on attack. These may be unrecognized loadouts, residual non-attacker entities,
        or limits in reading `loaded`; do not auto-assign by capacity alone. The repeat matches above are
        useful only when roster constraints are uniquely discriminating.
      These are inferences from the known operator roster plus distinctive weapon capacities, not reusable
      owner pointers. Isolated 21/31/17 capacities remain ambiguous; the paired signatures below provide
      stronger constraints in a few rounds.
- [x] **Attacker primary/secondary pair signatures — new operator-constrained candidates (2026-12-10).**
      Scanned all 9 non-R01 rounds with resolved defender owners for weapon pairs matching the validated
      defender EID geometry: primary EID `P`, secondary EID `P - 3`. Attacker init offsets are not uniform:
      the initial scan found eight pairs 305 bytes apart and eight more 320 bytes apart (both init variants
      read as Type A). This is structure, not an owner reference. The 305-byte pairs were
      `22-17 R04` 21/17, `22-17 R05` 26/19, `22-17 R06` 21/17, `22-45 R04` 21/17, and four 21/14 pairs in
      `22-45 R05` (this initial both-inits scan missed a fifth 21/14 pair later recovered by the owner path).
      The additional 320-byte pairs are `22-17 R02` 21/1, `22-17 R03` 1/16, `22-17 R04` 16/3,
      `22-17 R05` 6/14, `22-17 R06` 6/14, two in `22-45 R02` (21/1 and 9/160), and `22-45 R04` 16/3.
      Several have implausible loaded values or only one ammo sample; pair geometry by itself does not prove
      that both entities are a player's selected guns. The owner-link scan below now resolves a subset and
      finds a fifth 21/14 pair in `22-45 R05`; some pairs have only one recognized init marker.
      - **Twitch / 417 + P9 candidate:** in `22-17 R06`, `0xf0099f3a` / `0xf0099f37` has loaded 21/17
        (current mags 20/16), the exact pair geometry, and 3/0 shots. The attack roster is Kali, Sledge,
        Buck, Ash, and Twitch. The 20+1 primary and 16+1 P9 secondary combination distinguishes Twitch from
        Buck's 20+1 CAMRS + 13+1 MK1 9mm. This R06 pair remains roster-only. The same 21/17 pair occurs in
        `22-17 R04` (`0xf007e372` / `0xf007e36f`, 56/0 shots) and `22-45 R04` (`0xf00ec90e` /
        `0xf00ec90b`, no shots); both now map to LightningMusic6 (Twitch) via the component-owner field.
        R04's primary trace has two reset-sized drops.
      - **Iana / ARX200 + MK1 9mm candidate:** `22-45 R05` has five separate 21/14 pairs. The attack roster
        includes Iana, whose ARX200 + MK1 9mm is a distinctive 20+1 / 13+1 combination among that roster.
        `0xf00fb2a5` / `0xf00fb2a2` is the cleanest instance: 45/0 shots, loaded 21/14, and current mags
        20/13. A second pair, `0xf00f80c7` / `0xf00f80c4`, has a matching 14-round secondary and 34 decoded
        primary shots, but its mag series `20,12,11,9,8,7,6,125,105` contains a reserve-like spike; the
        final 20-shot drop is suspect, leaving 14 credible decrements before the spike. The other three pairs
        (`0xf00f85bc` / `0xf00f85b9`, `0xf00fb4d3` / `0xf00fb4d0`, and `0xf00fa56e` / `0xf00fa56b`)
        did not fire. The component-owner field maps all five pairs to GRkingTay (Iana); repeated matching
        pairs may be per-spawn or replicated instances, but that is unproven. Do not sum them into Iana's
        per-player total yet.
      - **Negative/control:** the `22-17 R05` 26/19 pair (`0xf008ab54` / `0xf008ab51`) maps to Twitch but
        did not fire and does not match the expected 26/17 F2 + P9 capacity pair. Owner linkage alone does
        not prove weapon identity or that the entity was the selected loadout.
      - **Additional candidates from the 320-byte form:** in `22-17 R03`, `0xf0061182` / `0xf006117f` has
        current-mag values starting 20/15, but the new owner field maps it to PrimeNatexX (Nomad), not
        Twitch; loaded values are 1/16 and the primary series is anomalous, so the weapon identity remains
        unresolved. In `22-17 R06`, `0xf0099e81` / `0xf0099e7e` starts at current-mag 30/13,
        consistent with a 31/14 C8-SFW + MK1 9mm-style pair and Buck is on attack. However, the same
        30/13 signature occurs in `22-17 R05` (`0xf008d393` / `0xf008d390`) when Buck is absent. Both
        traces have large drops/reset anomalies and loaded values 6/14, so this does not establish a Buck
        mapping; treat it as a counterexample to capacity-only uniqueness.
      - **Value-first reference check (now resolved):** the `0xc4eb30b4` entity value in each of the five
        `22-45 R05` pair chains is `0xf00fc133`. Although raw historical pawn links made that entity appear
        shared, the existing `drone_owners` resolver and the username embedded in its record both resolve it
        to GRkingTay (Iana). This became the first concrete clue to the component-owner path below.
      No production attribution or shot totals changed. Continue by explaining why identical pair-shaped
      entities recur, and validate the new component-owner path against more rounds before emitting per-player
      shot counts. Keep candidate counts separate from the unresolved-fire aggregate.
- [x] **Attacker component-to-player owner link — full five-player round recovered (2026-12-10).**
      New path, not covered by the nine earlier negatives: in an init-neighbor component record, the
      value-first field layout is `<entity value:u32><00 00 00 00><hash 0xc4eb30b4><tag 0x22|0x23>`.
      Resolve its entity value using the existing `drone_owners.deployable_owners(data, usernames)` chain
      (controller -> pawn -> deployable; the `drone_owners` resolver is already validated separately). The
      Component-to-pair geometry is replay-version dependent. The 23 local pair observations use the newer
      `(P - subject, S - subject)` values `(8,5)` or `(9,6)`, with `S=P-3`. A stratified scan of one round in
      each of 130 archived matches found older common signed families `(-4,-7)` through `(-9,-12)` in Y10
      and newer variants `(7,4)` through `(10,7)` in Y11. Init distance varies by record layout; roughly
      190–1355 bytes were observed in the sampled matches, so do not bake one byte offset as a universal rule.
      - **Both weapon init variants now parsed:** Type A is
        `5f 85 cc 85 1a 1e d1 7f d6 <eid>` (EID at +9); Type B is
        `5f 85 cc 85 22 b6 69 cb 6a 01 01 1a 1e d1 7f d6 <eid>` (EID at +16). The earlier Type-A-only
        scan therefore missed Type-B primaries. Re-scanning the 9 available R02-R06 rounds with both forms
        finds 23 owner-linked, init-backed primary/secondary pair instances. Eleven use Type-B primaries;
        every pair has the expected `P` / `P-3` EID relation. This is separate from the Type-B preamble
        itself, which still contains no player owner.
      - **Strongest validation: `22-45 R03` maps all five attacking players one-to-one.** Each field is
        exactly 729 bytes before the secondary init; `P = secondary + 3`. The mapped pairs are:
        X4ktrey69/Twitch `0xf00de04b/0xf00de048` (loaded 26/17, 31/0 shots; F2 + P9 signature);
        Mars5639/Deimos `0xf00de038/0xf00de035` (41/6, 5/0; AK-74M-capacity signature);
        Masterian15210/Finka `0xf00dfeaa/0xf00dfea7` (31/19, 0/0; M762 + GSH-18 signature);
        ohboyimcrxppled/Sledge `0xf00dff77/0xf00dff74` (31/34, 23/0; secondary capacity anomalous);
        Huntindeer556/Jackal `0xf00dfd23/0xf00dfd20` (51/5, 113/0; PDW9-capacity signature).
        Two deployable records contain the matching username directly; the other three resolve through the
        existing controller/pawn ownership chain. Five distinct owners map to five distinct pairs and match
        the five attackers in the round. Their primary counts (31 + 5 + 0 + 23 + 113) total 172, matching the
        then-assumed attack-team aggregate; a later audit showed that aggregate can include missed defender
        fire, so this is not an independent total validation. The owner association remains positive evidence,
        not proof of complete attacker-fire coverage.
      - **Independent repeats:** the Jackal/PDW9-capacity weapon in `22-17 R02` (`0xf0053113`, 124 decoded
        shots) is linked to Monkeyking46551; the second Jackal in `22-45 R03` is linked to Huntindeer556.
        The Twitch 26-round primary appears owner-linked in `22-17 R03` and `22-45 R03` (the secondary
        signatures differ, and only the latter is a clean 26/17 pair). The Twitch 21/17 pair in `22-17 R04`
        maps to LightningMusic6 (56 shots, two resets) and recurs with no fire in `22-45 R04`. In
        `22-45 R05`, all five 21/14 pair instances map to GRkingTay; two fired (45 and 34 decoded shots),
        while three are zero-shot instances. Do not sum duplicates until lifecycle semantics are known.
      - **Historical comparison to `other_side` (not attack-team ground truth):** all nine rounds below have
        five defenders resolved, but that does not make `other_side.shots` attack-only; the archive-scale audit
        found missed defender fire in this aggregate. The left column sums the then-owner-linked attacker
        primary candidates only; it is not a claim that every candidate is selected or clean.

        | Round | Linked primary shots | Attack-team shots |
        |---|---:|---:|
        | `22-17 R02` | 124 | 165 |
        | `22-17 R03` | 97* | 165 |
        | `22-17 R04` | 57 | 204 |
        | `22-17 R05` | 0 | 161 |
        | `22-17 R06` | 43 | 108 |
        | `22-45 R02` | 40 | 110 |
        | `22-45 R03` | **172** | **172** |
        | `22-45 R04` | 39 | 194 |
        | `22-45 R05` | 132 | 218 |

        `*` The `22-17 R03` raw sum includes Nomad's anomalous 1-round-loaded primary candidate (21 decoded
        shots); Twitch accounts for 76. `22-45 R03` is an exact arithmetic match to `other_side`, not an
        independently verified attacker total. The other gaps do not quantify attacker-side coverage because
        the aggregate may also contain missed defender fire.
      - **Unresolved R05 attackers:** the 55-shot `0xf00fbefe` (31-round capacity) has a nearby
        `0xc4eb30b4` component subject `0xf00fbef5` at `P-9`, but its value `0xf00fbef4` does not resolve to
        any attacker's deployable. Following its `0x29aa7aa5` parent also did not yield a unique player link.
        The 14-shot `0xf00fa403` (also 31-round capacity) has no component subject at the observed `P-8/P-9`
        offsets. Both remain unassigned; capacity alone cannot distinguish the R05 operators' 31-round guns.
      - **Partial Twitch lead in `22-45 R05` (not a confirmed loadout):** a `0xc4eb30b4` field resolves to
        LightningMusic6 and has subject `0xf00fa6f7`. The nearby 17-round entity `0xf00fa6fd` is subject +6,
        matching the secondary offset observed in other owner-linked pairs. The nearby 21-round entity
        `0xf00fa900` does not match the expected primary offset (+8/+9), so these must not be called a pair.
        More importantly, the 17-round entity's current-mag series is `[16, 16, 15, 110, 94, 16]`; 110 and
        94 exceed its loaded magazine (17), and the decoded 17 shots include a likely reserve leak (110→94).
        Only the 16→15 decrement is plausible as a shot. Keep the owner-linked entity as a lead, but reject
        its raw shot total and do not infer a Twitch loadout from it.
      - **Important mismatch/control:** in `22-17 R06`, `0xf0099c24/0xf0099c21` (26/19, 43/0 shots) maps via
        a username-bearing deployable record to TestyKoals (Ash), not LightningMusic6 (Twitch). Ash's known
        loadout does not explain an F2-like 26-round primary. This disproves capacity-only Twitch naming and
        means the owner association, weapon identity, and selected-vs-stale entity status must be validated
        separately. Keep this pair's owner candidate, but do not label it F2.
      - `22-17 R03` also maps a 1/16 pair to PrimeNatexX (Nomad), and `22-45 R02` maps 21/1 and 9/160
        pairs to Ash and Maverick respectively. Their capacity signatures are poor, illustrating that a
        player link alone does not make every associated pair a selected/fired weapon.
      **Archive generalization update:** after the 130-match stratified test, scanned every one of the 765
      archived rounds using the common signed offset families observed in Y10/Y11. Found 1,400 owner-resolved
      primary candidate mappings, 679 with fire, representing 16,600 candidate shots across rounds. None of
      the 93 rounds with all five defenders resolved matched the then-used `other_side` comparator; that
      aggregate is now known not to be attack-only, so the result is not an attack-coverage measurement. The
      scan completed without parsing errors. Uncommon offsets (including ±24 and +39) remain unresolved and
      must not be accepted by proximity alone. This makes the component route version-aware in principle, not
      complete.
      Next: identify why many fired weapon entities have no resolving component edge, validate candidate
      false-positive rates and weapon-vs-gadget identity, explain duplicate instances, and reject corrupted
      ammo samples before considering production attribution.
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
- [ ] "Caught reloading" — **NOW POSSIBLE (2026-12-11): `damage.late_clock` times ammo events.** Old note: **NOT POSSIBLE from the ammo stream:**
      ammo events carry no usable timestamp (all in the tail registry, 42.4–43.0 M, far from the position
      stream). Reload HABIT is measurable; reload TIMING is not. Needs a different anchor or stays dropped.
- [ ] Store at import as a `round_N_shots` derived metric, like positions/events.

- [ ] Per player per round: shots fired, reloads, longest spray (consecutive shots), shots-per-kill
      (shots / their kills that round).
- [ ] "Caught reloading": a reload within N s before the player's death (tie to the kill feed's `t`, like
      `comms_timeline`/`round_events` elapsed seconds).
- [ ] Store in `round_N_events` (or a new `round_N_shots` derived metric) at import, like positions/events.

### Phase 4 — Surface it  *(status: debrief section DONE 2026-12-10)*
- [x] ~~Stored in the positions blob~~ **MOVED to its own `round_<n>_shots` derived metric** 2026-12-10.
      The positions blob was the wrong home and the measurement says so: the client DB has **267**
      positions blobs but **700+** rounds with events, and the ammo stream decodes on essentially every
      round (**760 of 760** archived rounds, zero failures). Riding in positions threw most of the
      history away, and `_attach_positions` made it worse — the shots block sat after an early `return`
      that fires whenever the movement decode fails, so a failed positions decode silently cost the
      shot data too. Now decoupled end to end: `rec_importer._attach_shots` is its own step,
      `match_builder.save_round_shots`/`load_round_shots`, `team_facts.fire_discipline` takes the shot
      mapping directly, `intel_engine._round_shots` feeds it, and the dashboard column reads the metric.
      No migration was needed: **0 of 267** stored blobs had shot data. `tests/test_shots_storage.py`.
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
      once a match is re-imported with the shot data. Older matches have no `shots` metric → section is omitted.
- [x] **Backfill the 760 scanned rounds into the client DB.** DONE 2026-12-11 (roster join, not the
      timestamp join described next — see Phase 6). The scan exists
      (`D:\R6_Archive\reports\replay_re\shots_archive.jsonl`) and the metric exists, but nothing has been
      written to `matches.db` yet, so the dashboard column and the debrief section are still empty for every
      stored match. Join replay → stored match the way `scripts/backfill_assists.py` does (earliest round
      timestamp == `matches.datetime`), then `save_round_shots`. THIS is the remaining step that turns the
      feature on for real.

### Phase 4b — A false attribution found by running it on real history  *(2026-12-10)*
- [x] **`recorder_weapons` credited the recording player with an opponent's fire.** It inferred "four
      defenders resolved and the recorder is not one of them, so the unclaimed weapon is his". That shape
      ALSO occurs when he **attacked** and one of the five opposing defenders failed to resolve — and then
      the leftover is that defender's gun. Measured on `Match-2026-09-23_15-17-49-31128`: he attacked R07,
      the four resolved owners were all on the other team, and elimination credited him **46 shots that were
      an opponent's**. One of the three elimination firings in that match was wrong this way. It never
      showed on the 2026-12-05 replays because all five defenders always resolved there when he attacked.
      Fixed: the resolved owners ARE the defending side, so `teams` (dissect `players[].teamIndex`) tells the
      two cases apart. `player_fire`/`recorder_weapons` now take `teams` and require the recorder to be on
      the same side as the resolved owners; **without team data no elimination is attempted at all.**
      Nothing stored was corrupted — no match in the DB carried shot data yet. Commit `dc0241e`.
      **Lesson: a guard built from one match's shapes encodes that match's coincidences. Run it over the
      archive before trusting it.**
- [x] **Whole-archive scan + per-player profiling tools** (`scripts/scan_shots.py`,
      `scripts/fire_profile.py`). 760 archived rounds, zero failures, 11 minutes at below-normal priority.
      Coverage found: the ammo stream decodes everywhere, but per-player owners resolve on far fewer
      archived rounds than on the 2026-12-05 replays (often 0 or 4 of 5). The links themselves are fine —
      `linkB`/`linkA` resolve all 10 players — so the gap is downstream of `_weapon_at`'s fixed `+38`
      geometry. **Open lead:** many rounds have 14–19 weapon-init blocks that no loadout entity points at.
      Note `5F 85 CC 85` is a property hash that ALSO heads an empty slot-count record
      (`04 02 00 00 00` then zeros, no entity) — those are not weapon inits, which is why the `+38`
      requirement is load-bearing rather than incidental.
- [x] **Magazine use must never be compared across weapon classes.** Raw shots-per-magazine said Elijah had
      a glaring reload problem: 7.0 shots a magazine, 61% of magazines ended after ≤5 shots, against the
      team's 9.6–11.5 and 21–36%. Artefact. His measured rounds are mostly Kaid and Lesion, whose TCSG12 and
      Q-929 hold **11 rounds**, against the team's **31-round** rifles — and `SHORT_MAG = 5` was calibrated
      for rifles. Restricted to 26–31 round weapons he spends **12.9** shots a magazine, the most on the
      team. `fire_profile.py` now reports magazine use per class, or normalised by the magazine's own size.
      **This applies to the debrief's `tops_off()` too: it uses the same flat `SHORT_MAG`, so it will
      mislabel any shotgun/pistol/DMR player. Not yet fixed — see the open item below.**
- [x] **`shot_owners.tops_off()` / `shots.SHORT_MAG` need to be magazine-relative**, for the reason above.
      DONE `0b6c6ab` (`shots.short_mag_for`).
      A flat 5-shot threshold flags normal 11-round shotgun play as topping off. Use a share of `mag_size`
      (with `mag_size` trusted only in 6–31, since `loaded` reads 80/41/35 on some weapons), or report per
      class. Until then the debrief's habit line is unsafe for anyone not holding a rifle.

### Phase 4c — The shipped resolver was only seeing an eighth of the data  *(2026-12-10)*

Verified Copilot's slot-item chain independently, against our own archive, rather than taking the report at
face value. It holds, and it is a far bigger result than the weapon-name research it was reported under.

**Head-to-head coverage, 40 archived rounds sampled at random (seed 7):**

| role | shots in round | shipped resolver | chain |
|---|---|---|---|
| Attack | 6,025 | 940 (**15.6%**) | 5,868 (**97.4%**) |
| Defence | 5,604 | 630 (**11.2%**) | 5,385 (**96.1%**) |

Elijah over those same 40 rounds: **22 shots → 772**. Attack rounds went 0 → 298 (19 rounds), defence
22 → 474 (21 rounds). He appears in 28 of 40 rounds under the chain. Per player the undercount is **uneven**
— Elijah 35.1x, Hector 10.5x, James 6.6x — which is what makes the old numbers unsafe to compare, not merely
incomplete. On three of four sampled attack rounds the shipped resolver returned *nothing at all*, and on the
fourth it found five defenders and missed all five attackers.

**Why the old path lost so much:** `_weapon_at` requires the init marker at a fixed `+38` from the loadout
reference and reads the EID at `+47`. That geometry matches only some weapon-init records. The chain instead
joins on **exact entity-ref equality** between a loadout slot's item ref and the ref inside the init record,
so it does not care where the record sits. This is the same `0x39e5d1e8` loadout link `replay_utility`
already uses for gadgets/drones — the firearm slots are just two more hashes on the entity we already had.

**Exact geometry (measured, 7 rounds spanning 2025-10 → 2026-09, 328 matched refs).** The slot-item ref sits
at a single unified position: **+276 past the end of the init type prefix** — Type A `init+285` (prefix ends
at `init+9`), Type B `init+292` (prefix ends at `init+16`). The 7-byte difference is exactly Type B's extra
`22 b6 69 cb 6a 01 01`. A second stable cluster sits just BEFORE the marker (A `-20`, B `-27`; the `-27`
Copilot reported). Everything past those two positions is a long tail of coincidental matches — a loose
+/-400 byte window picks up ~17% junk, so **use the exact offsets, not a window**.

> **RETRACTION — `D:\R6_Archive\reports\FIRE_DISCIPLINE_ELIJAH_2026-12-10.md`.** Anything in that report
> derived from attributed shots is built on 11–16% coverage with an uneven per-player sample, and must be
> recomputed: **shots per round** (21.7 vs 29.2/25.7) and **shots per magazine** (12.9 rifle-class). What
> still stands is everything taken from dissect rather than the resolver: the **46% headshot rate over 405
> kills**, kills per round (0.45 vs James 0.70), the operator pool, and the observation that his 374 attack
> rounds were missing — which is exactly the gap this chain closes.

- [x] (DONE `0b6c6ab`) Port the chain into `shot_owners.weapon_owners` using the exact offsets; keep the `+38` path as a
      fallback, and keep `teams` guarding any elimination (Copilot's audit independently found two of the
      three nonzero owner disagreements were recorder-by-elimination calls — see the archive-scale section).
- [ ] One disagreement to settle, not assume: `Match-2026-04-14_15-21-44-20052-R02`, old owner `McLovin-85`
      vs chain `LightningMusic6`, 23 shots. The chain's evidence is structurally stronger (exact primary-slot
      ref `0xf0033fe8` from his controller-linked loadout), but record it as unresolved either way.

### Phase 4d — What the full data actually says, and why Phase 5 now matters  *(2026-12-10)*

Re-scanned all 760 rounds with the chain: **0 failures, 720 s**, nearly every round naming all ten players.
Elijah goes from 55 measured rounds to **745** (371 attack + 374 defence).

**The earlier conclusion reversed.** On shared rounds, same side, he needs about **twice Hector's**
ammunition per kill (45.8 vs 23.2 attacking over 94 rounds; 55.7 vs 30.8 defending over 98) and ~1.6×
Zander's — but is within ~10% of James (44.7 vs 40.6; 47.5 vs 43.4) and beats him on defensive headshot
rate 48% vs 34%. Headshot rate overall 46% / 405 kills, comparable or better than everyone. So: **aim is
fine, ammunition per kill is the weak spot, and his own self-assessment was closer than the earlier report.**

**The role excuse was tested and rejected.** Shots-per-kill ought to punish an anti-gadget role, since
rounds into drones, batteries, jammers and walls produce no kills. Measured inside his own pool, the
gadget-heavy operators are his BETTER ones: Flores/Kaid/Thorn **40.6** shots/kill over 282 rounds against
**46.7** over the other 463; Thorn is his best at 23.6. **Goyo is the outlier — 73.7 shots/kill over 102
rounds** with a 66% headshot rate, i.e. volume without kills, which is shot selection rather than mechanics.

**Why this promotes Phase 5.** Shots-per-kill **cannot distinguish a miss from a shot that was never aimed
at a person** — both are identical in the ammo stream. The gap is established; its cause is not. Hit
decoding is the measurement that separates accuracy from shot selection, and until it exists this analysis
can describe the symptom only.

One methodological note worth keeping: pass B of `fire_profile.py` compares each player over every round
they appear in, and the archive is mostly Elijah's own replays (745 rounds against James's 259). Comparing
his pug fire with their scrim fire is the same class of error as comparing a shotgun magazine with a
rifle's. **Every head-to-head claim must be restricted to shared rounds on the same side.**

### Phase 5 — Accuracy (stretch, separate decode)  *(status: DECODED 2026-12-11 — see NEXT items 5–7; not yet stored at import)*
- [x] Decode HIT / health-tick TLVs on victims (antigravity report notes "health ticks"). Probe like the ammo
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
  negative for those specific direct-link probes; `other_side` was then shipped as the team-level substitute,
  but later archive evidence showed it can include missed defender fire. Elijah's weapon-type-hash idea resolved:
  templates are real
  but group by KIND and are shared, so they can't identify an owner. 24 tests pass.
  **Phases 0–3 complete. Phase 4 (surface it in the debrief) is the remaining work.**
- 2026-12-10 (attacker generalization research): the `0xc4eb30b4` owner-component EID geometry is not
  one-directional across all replay versions. A 130-match stratified archive scan found common Y10 signed
  offsets opposite to Y11, while preserving the `P`/`P-3` pair relation. 215 owner-resolved candidates were
  found in sampled rounds; none of 19 rounds with five defenders resolved matched the independent attack
  total, so broad attribution remains unsolved. No application code changed.
- 2026-12-10 (ran it on real history, for Elijah's own question): he asked for his own fire-discipline
  read — "any replay is data, especially for me" — which turned the pug replays from decoder fixtures into
  the actual dataset. Three things came out of pointing it at 760 archived rounds. (1) The database had
  **zero** shot data, so the whole Phase 4 surface was empty. (2) `recorder_weapons` credited HIM with an
  opponent's 46 shots on a round he attacked — a guard that only held because the 2026-12-05 replays never
  produced the failing shape. Fixed with the team-side check (`dc0241e`). (3) Shot storage moved out of the
  positions blob into its own metric, because positions cover 267 rounds and the ammo stream covers ~all of
  them (`1ac4923`). Plus the artefact that nearly became a coaching conclusion: his "61% topping off" was an
  11-round shotgun being judged by a 31-round rifle's threshold; like-for-like he has the team's best
  trigger discipline. Report in `D:\R6_Archive\reports\FIRE_DISCIPLINE_ELIJAH_2026-12-10.md`.
  **Remaining: backfill the scan into matches.db, and make `tops_off` magazine-relative.**
- 2026-12-10 (archive-wide follow-up): scanned all 765 archived rounds with the common signed-offset families.
  Found 1,400 owner-resolved primary candidate mappings (679 firing; 16,600 candidate primary shots across
  rounds). None of the 93 rounds with five defenders resolved matched the then-used `other_side` comparator;
  that aggregate is now known not to be attack-only. No parse errors. Candidate links remain partial and need
  false-positive/lifecycle validation. No application code changed.
- 2026-12-10 (independent verification of the slot-item chain — Phase 4c): reproduced Copilot's attacker link
  in our own code (`loadout_owners` + `operator_gadget_items` with the two firearm slot hashes, which the
  gadget decoder already had) and ran it head to head against the shipped resolver on 40 random archived
  rounds. Chain 96–97% of shots vs shipped 11–16%; Elijah 22 → 772 shots; undercount uneven per player
  (35.1x / 10.5x / 6.6x). Measured the exact init geometry (+276 past the type prefix) and confirmed a loose
  window is unsafe. Reprioritised NEXT: port the chain FIRST, re-scan, then backfill — and blocked the
  backfill, which would otherwise have written eighth-coverage numbers into every match. Retracted the
  shot-derived figures in the fire-discipline report; the dissect-derived ones (46% headshots, kills/round)
  stand. No application code changed yet.
- 2026-12-11 (one long day): chain ported; one database (sides, match_type, roster join, metadata repair,
  backfill 446 rounds); health found (`0xC9762625`) after a premature NOT FOUND; damage attributed to the
  shooter via the late-stream clock (reversed the NNLS conclusion — his shots land least often); every gun
  identified by its init fingerprint and NAMED from Elijah's shooting-range video (111/114). Server debriefs
  found to be running 12-08 code (no FIRE DISCIPLINE section at all) — redeployed. Next: store
  damage + weapons at import and surface them (Phase 7, NEXT list above).
