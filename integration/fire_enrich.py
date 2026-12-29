"""
One round's complete fire record -- shots, the gun behind every weapon row, and damage dealt --
built the same way at import time and by the backfill.

`shot_owners.player_fire` gives shots and reloads per player and per weapon entity. Two decodes that
landed on 2026-12-11 add what that record could not say:

  * WHICH GUN each weapon row is (`weapons.round_weapons`: the init-record fingerprint plus the
    operator names it from the game's own loadouts; integration/weapon_catalog.py), and
  * HOW MUCH DAMAGE each player dealt, attributed to the shooter by time and split per gun
    (`damage.attribute`), which separates "shots that land" from "shots per kill".

Everything here is enrichment: a step that fails leaves the record it was given exactly as it was,
so a damage-decode problem can never cost a round its shot data. The record stays JSON-safe --
per-gun damage is written onto the existing weapon rows rather than keyed by entity id.
"""
from __future__ import annotations

import logging
from typing import Optional

log = logging.getLogger(__name__)

# Recorded on the round so a stored record says which decoder wrote it.
# 2: shots counted without the reserve-pool readings (shots.without_reserve) + caught reloading.
# 3: shot direction -- toward an enemy or not (integration/shot_geometry.py).
# 4: damage credited with the whole match's health entities named, the feed's killer for the last hit, and
#    damage with no shot behind it kept apart as other_damage (integration/damage.py).
# 5: a team kill, and the killer's hits on that teammate in the 10 s before, credited as the killer's
#    friendly_damage (never damage dealt) -- step 10, 22 of 23 right against stats.cc.
# 6: every credited health drop and every burst of fire, timed, as "hit_log" and "shot_log" -- the fights in the
#    Stats tab are built from them (roadmap step 13, analysis/replay_fights.py).
# 7: the dying player's last hit on their killer, which has no shot behind it in the replay, credited to them as gun
#    damage (damage.DYING_SHOT; 19 of 22 right against stats.cc).
# 8: friendly fire that isn't a team kill: a drop no enemy explains goes to the one teammate firing and facing the victim,
#    the facing read at the shot's own moment (damage.FRIENDLY, gadget_damage.LATE_LAG; 9 of 9 right against stats.cc);
#    shot direction read at the shot's own moment too (shot_geometry.LAG: shots toward an enemy 76.9% -> 82.6%).
# 9: who carried the defuser (integration/defuser_carrier.py): "defuser" = {"first", "how", "drops"} on the round;
#    40 of 42 first carriers right against stats.cc's saved defuser events, 43 of 48 drops.
# 10: positions timed by the replay's own frame clock (integration/frame_clock.py) and the late-stream lag re-measured on it
#     (positions.LATE_STREAM_LAG 0.6, gadget_damage.TRAP_LAG on): friendly fire 18 of 18 right against stats.cc (was 9 of 9).
# 11: secondary gadgets thrown or set down (integration/secondary_items.py): "items" = [{t, x, y, z, t_rest, x_rest, ...,
#     who, op, gadget, type_id}] on the round, named by each item's own id (integration/item_ids.py).
# 12: a secondary gadget's damage goes to the item that did it (gadget_damage.ITEM_REACH: its resting spot at the victim,
#     at the right moment), and a wire tick to the wire even while someone shoots (ITEM_OVER_SHOT): on stats.cc's labelled
#     secondary hits 47 -> 75 of 88 right, 19 -> 8 wrong; gun credit unchanged.
# 13: one test decides gun or gadget for every drop: an item takes a drop from a shooter only when the drop is not tied
#     to a shot in the stream (gadget_damage.SHOT_TIE_BYTES); kills by the killer's own item ("gadget_kills" per player,
#     gadget_damage.item_kill); a player's own side's Nitro or grenade (OWN_ITEMS) as friendly damage, their own as
#     "self_damage"; items carry "opened" (walls, floors, barricades broken) and "t_opened". stats.cc's labelled
#     secondary hits 75 -> 81 of 88, own-side 3 -> 5 of 7; gun credit unchanged; item kills 18 of 19 right.
# 14: operators' abilities read from their own item ids (integration/ability_ids.py, 39 confirmed ids for 35 operators,
#     Bandit's batteries among them): "abilities" = [{t, x, y, z, t_rest, ..., who, op, gadget, type_id, opened}] on the
#     round, the same records as "items"; and the stored rounds re-read for "t_destroyed" (version 13 left them unread).
# 15: the ids checked against each operator's gadget-charge counter (2026-12-28): Lesion's Gu, Kali's lance and Fenrir's
#     Dread Mine confirmed, Thorn's second id withdrawn, one object written twice counted once (secondary_items.merge_twins);
#     and "ability_charges" = {username: [t, ...]}, every player's counter drops, for the abilities that leave no item
#     (secondary_items.COUNTER_ABILITIES: Blitz, Finka, Lion, Jackal, Dokkaebi, Deimos, Oryx, ...).
# 16: "ability_meters" = {username: [[on, off], ...]} for the abilities switched on rather than spent (Vigil, Caveira,
#     Nokk, Iana, Solis, Solid Snake, Clash): each drain of the ability item's meter 0x9B814FCB (secondary_items.meter_spans;
#     Vigil's 15 s full drain matches Ubisoft's Y11S1.3 number). Never live as 15: both came in one re-read.
# 17: an ability's damage goes to the ability object at the victim (gadget_damage.ABILITY_REACH: Razorbloom, gas, Gu,
#     Kapkan's device, Denari, Frost's mat, Aruni, Ash's round, Zofia's lifeline; the usual amount a hit first): on
#     stats.cc's labelled ability hits 63 -> 98 of 145 right, to nobody 37 -> 15; gun credit 1,760 -> 1,759. Goyo's
#     canister fire to whoever set it off (gadget_damage.fire_by; 16 of 19 fire hits): ability hits 102 of 145, friendly
#     fire 38 -> 41 of 73 right.
# 18: a blast's mark in the late stream (gadget_damage.BLAST_TIE: 0xFEBFF314 = 1 just before the health writes it causes)
#     lets a Razorbloom that bloomed, or a grenade / Nitro that went off, within 1 s take a drop tied to a shot: stats.cc's
#     labelled ability hits 104 -> 110 of 145, secondaries 81 -> 82 of 88, gun credit 1,759 -> 1,758.
# 19: an ability its owner picked up again carries "picked_up" (secondary_items.picked_up: packets stop on its resting
#     flag beside them as their counter goes back up; Razorbloom 15, Electroclaw 8, Grzmot 7 on the 18 stats.cc matches),
#     is not a use in the Stats tab and takes no damage after it (gadget_damage.PICKED_UP_ENDS); every item and ability
#     whose packets stop before the round ends carries "t_end" and "end_flags" (its last three flags). Labelled hits
#     unchanged.
ENRICH_VERSION = 19


def logs(trace: list[dict], evidence: dict) -> dict:
    """{"hit_log", "shot_log"} for one round, small enough to store.

    hit_log: [second, who, victim, health lost, health left, 1 if a bullet], one per health drop, in the order they
    happened (the stream's order breaks ties inside a second; the last hit the replay never wrote goes last in its
    second). who is null when nobody was credited.
    shot_log: [second, who, shots], one per player per second they fired."""
    big = float("inf")
    rows = sorted(trace, key=lambda x: (x["t"], big if x.get("place") is None else x["place"]))
    hits = [[int(x["t"]), x.get("who"), x.get("victim"), int(x["drop"]), int(x["left"]), int(bool(x.get("gun")))]
            for x in rows]
    fired: dict[tuple[int, str], int] = {}
    for t, who, n, *_rest in evidence.get("bursts") or []:
        fired[(int(t), who)] = fired.get((int(t), who), 0) + int(n)
    return {"hit_log": hits, "shot_log": [[t, who, n] for (t, who), n in sorted(fired.items())]}


def recorder_of(raw: dict) -> Optional[str]:
    """The username whose client recorded the replay (dissect's recordingProfileID)."""
    rp = str(raw.get("recordingProfileID") or "")
    return next((p.get("username") for p in (raw.get("players") or [])
                 if rp and str(p.get("profileID")) == rp), None)


def round_fire(data: bytes, raw: dict, usernames: Optional[list[str]] = None,
               positions: Optional[dict] = None, frames=None) -> dict:
    """The full fire record for one round: player_fire, then enrich(). {} if no shots decoded.

    `positions`: the round's decoded movement (positions.decode_round, 4 Hz) if the caller already
    has it -- the importer does. Without it the shot-direction step decodes its own. rames: the replay's frame
    clock (integration/frame_clock.from_file) when the caller has the .rec file; positions decoded here use it.
    """
    from integration import shot_owners
    users = usernames or [p.get("username") for p in (raw.get("players") or []) if p.get("username")]
    # teamIndex keeps the recorder's own-weapon recovery honest (see shot_owners.recorder_weapons)
    teams = {p.get("username"): p.get("teamIndex") for p in (raw.get("players") or [])
             if p.get("username") and p.get("teamIndex") is not None}
    shots = shot_owners.player_fire(data, users, recorder=recorder_of(raw), teams=teams,
                                    sides=shot_owners.sides_from_raw(raw))
    if not shots.get("total_shots"):
        return {}
    return enrich(shots, data, raw, positions=positions, frames=frames)


def apply_damage(shots: dict, dmg: dict) -> None:
    """Writes one round's damage.attribute result onto its fire record, replacing any earlier one."""
    players = shots.get("players") or {}
    for user, row in (dmg.get("players") or {}).items():
        p = players.get(user)
        if p is None:
            continue
        if row.get("other_damage"):
            p["other_damage"] = row["other_damage"]
        else:
            p.pop("other_damage", None)
        if row.get("friendly_damage"):                       # damage they did to their own side (step 10)
            p["friendly_damage"] = row["friendly_damage"]
        else:
            p.pop("friendly_damage", None)
        if row.get("self_damage"):                           # their own Nitro or grenade hurting them (version 13)
            p["self_damage"] = row["self_damage"]
        else:
            p.pop("self_damage", None)
        if row.get("gadget_kills"):                          # kills their own gadget made (version 13)
            p["gadget_kills"] = dict(row["gadget_kills"])
        else:
            p.pop("gadget_kills", None)
        if row.get("gadget_damage"):                         # damage their gadgets did (integration/gadget_damage.py)
            p.update(gadget_damage=row["gadget_damage"], gadget_hits=row.get("gadget_hits", 0),
                     by_gadget=dict(row.get("by_gadget") or {}))
        else:
            for k in ("gadget_damage", "gadget_hits", "by_gadget"):
                p.pop(k, None)
        if not row.get("shots"):
            continue
        p.update(damage=row["damage"], hits=row["hits"], damage_shots=row["shots"],
                 damage_per_shot=row.get("damage_per_shot"))
        by_eid = row.get("weapons") or {}
        for w in p.get("weapons") or []:
            wd = by_eid.get(w.get("eid"))
            if wd and wd.get("shots"):
                w.update(damage=wd["damage"], hits=wd["hits"], damage_shots=wd["shots"])
    shots["damage"] = {k: dmg.get(k) for k in
                       ("damage_total", "damage_attributed", "damage_gadget", "damage_late", "damage_friendly",
                        "damage_dying", "shots_total",
                        "victims_identified", "checked", "correct")}


def refine_match(rounds: list[tuple[dict, dict]]) -> None:
    """Re-credits a match's damage once every round is read: [(fire record, damage.round_evidence)].

    A player keeps one health entity all match, so a death in any round names them in all of them. One
    round read alone (what enrich does) cannot name anybody who survived it."""
    from integration.damage import attribute_evidence, name_slots
    slots = name_slots([ev for _s, ev in rounds])
    for shots, ev in rounds:
        if shots.get("items") is not None:
            ev.setdefault("items", shots["items"])   # the round's secondary gadgets credit their own damage (gadget_damage)
        if shots.get("abilities") is not None:
            ev.setdefault("abilities", shots["abilities"])   # and the operators' ability objects (version 17)
        if shots.get("players"):
            trace: list[dict] = []
            apply_damage(shots, attribute_evidence(ev, slots, trace=trace))
            shots.update(logs(trace, ev))


def enrich(shots: dict, data: bytes, raw: dict, positions: Optional[dict] = None, frames=None) -> dict:
    """Adds gun identity and damage to a player_fire record, in place, and returns it.

    Per player: "operator", "damage", "hits", "damage_shots" (the shot count the damage figure is
    measured over -- the attribution's own, so the ratio never mixes two counts) and
    "damage_per_shot"; "other_damage" for damage with no shot behind it. Per weapon row: "name", "slot", "magazine", "loaded", "reserve" and, where
    damage was attributed, "damage" / "hits" / "damage_shots". For a player the feed shows dying:
    "died_at" and "caught_reloading" (integration/reload_timing.py). Where movement decodes:
    "shots_toward_enemy" / "shots_away" per player and per weapon row (integration/shot_geometry.py).
    Round level: "damage" totals and the self-check against the kill feed.
    """
    players = shots.get("players") or {}
    if not players:
        return shots
    t_at = None                                                  # the movement clock, when this decodes movement

    try:
        from integration.weapons import round_weapons
        owners = {w["eid"]: user for user, p in players.items() for w in (p.get("weapons") or [])
                  if w.get("eid") is not None}
        guns = round_weapons(data, raw, owners=owners)
        for user, p in players.items():
            for w in p.get("weapons") or []:
                g = guns.get(w.get("eid"))
                if not g or g.get("user") != user:
                    continue
                w.update(name=g["name"], slot=g["slot"], magazine=g["magazine"],
                         loaded=g["loaded"], reserve=g["reserve"])
                if g.get("operator"):
                    p.setdefault("operator", g["operator"])
    except Exception as e:                                       # noqa: BLE001 - enrichment only
        log.warning("weapon identification failed: %s", e)

    try:
        from integration.damage import attribute
        apply_damage(shots, attribute(data, raw))       # the hit and shot logs are written by refine_match
    except Exception as e:                                       # noqa: BLE001 - enrichment only
        log.warning("damage attribution failed: %s", e)

    try:
        from integration.reload_timing import caught_reloading
        owners = {w["eid"]: user for user, p in players.items() for w in (p.get("weapons") or [])
                  if w.get("eid") is not None}
        for user, d in caught_reloading(data, raw, owners).items():
            if user in players:
                players[user].update(died_at=d["died_at"], caught_reloading=d["caught"])
    except Exception as e:                                       # noqa: BLE001 - enrichment only
        log.warning("reload timing failed: %s", e)

    try:
        from integration import positions as _positions
        from integration.damage import _bursts
        from integration.shot_geometry import aimed_shots
        if positions is None:
            positions, t_at = _positions.decode_round_timed(data, raw, hz=4.0, frames=frames)
        if positions and positions.get("players"):
            teams = {p.get("username"): p.get("teamIndex") for p in (raw.get("players") or [])
                     if p.get("username")}
            geo = aimed_shots(_bursts(data, list(teams)), positions, teams)
            for user, g in geo.items():
                p = players.get(user)
                if p is None or not (g["toward_enemy"] + g["away"]):
                    continue
                p.update(shots_toward_enemy=g["toward_enemy"], shots_away=g["away"])
                for w in p.get("weapons") or []:
                    wg = g["weapons"].get(w.get("eid"))
                    if wg:
                        w.update(shots_toward_enemy=wg["toward_enemy"], shots_away=wg["away"])
    except Exception as e:                                       # noqa: BLE001 - enrichment only
        log.warning("shot direction failed: %s", e)

    try:
        from integration.defuser_carrier import round_carriers
        if t_at is None and frames is not None:
            _p, t_at = _positions.decode_round_timed(data, raw, hz=4.0, frames=frames)
            positions = positions or _p
        carried = round_carriers(data, raw, positions=positions, t_at=t_at)
        if carried is not None:
            shots["defuser"] = carried
        else:
            shots.pop("defuser", None)
    except Exception as e:                                       # noqa: BLE001 - enrichment only
        log.warning("defuser carrier failed: %s", e)

    try:
        from integration import positions as _positions
        from integration.secondary_items import (METER_ABILITIES, ability_ids, broken_by, counter_rises, counter_uses,
                                                 decode_items, item_entities, merge_twins, meter_spans)
        from integration.damage import late_clock
        if t_at is None and frames is not None:
            _p, t_at = _positions.decode_round_timed(data, raw, hz=4.0, frames=frames)
            positions = positions or _p
        op_of = {p.get("username"): (p.get("roleName") or p.get("operator") or "")
                 for p in (raw.get("players") or []) if p.get("username")}
        ents = item_entities(data) if t_at is not None else None
        broke = broken_by(data) if t_at is not None else None
        items = decode_items(data, positions, t_at, op_of, broke=broke, ents=ents) if t_at is not None else None
        if items is not None:
            shots["items"] = items
            # operators' abilities, read the same way from their own item ids (integration/ability_ids.py); kept
            # apart from "items" so the secondaries' counts and damage credit stay as they were. One its owner picked
            # up again carries "picked_up" (version 19: the counter rose as its packets stopped beside them)
            clock = late_clock(data)[0]
            shots["abilities"] = merge_twins(decode_items(data, positions, t_at, op_of, ids=ability_ids(), broke=broke,
                                                          ents=ents, rises=counter_rises(data, list(op_of), clock)) or [])
            # every player's ability-charge drops, timed (secondary_items.counter_uses): the uses of abilities that
            # leave no item of their own (COUNTER_ABILITIES: Blitz's flashes, Finka's surges, Lion's scans...)
            from integration import replay_utility as _ru
            from integration.gadgets import _norm
            shots["ability_charges"] = counter_uses(data, list(op_of), clock)
            # and the abilities switched on rather than spent: each time their item's meter drained, [on, off]
            # (secondary_items.METER_ABILITIES: Vigil, Caveira, Nokk, Iana, Solis, Solid Snake, Clash)
            metered = {_norm(o) for o in METER_ABILITIES}
            owners = {u: refs for u, refs in _ru.operator_gadget_items(
                data, _ru.loadout_owners(data, list(op_of)), _ru.OWNER_ITEM_HASH).items()
                if _norm(op_of.get(u) or "") in metered}
            shots["ability_meters"] = {u: meter_spans(data, owners, clock).get(u, []) for u in owners}
            # the secondary each player took, from the replay's own loadout values (integration/loadouts.py, without
            # the operators' options: 850 of 889 named right on the stats.cc games); None where it can't say. Tells a
            # round where they used nothing from one whose gadget has no known id yet.
            from integration.loadouts import secondaries
            shots["secondaries"] = {u: v[0] for u, v in secondaries(data, list(op_of)).items()}
        else:
            shots.pop("items", None)
            shots.pop("abilities", None)
            shots.pop("ability_charges", None)
            shots.pop("ability_meters", None)
            shots.pop("secondaries", None)
    except Exception as e:                                       # noqa: BLE001 - enrichment only
        log.warning("secondary gadgets failed: %s", e)

    shots["enrich_version"] = ENRICH_VERSION
    return shots
