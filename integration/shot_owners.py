"""
Whose gun is it -- per-player shots, from the replay's own loadout links.

The round's shots are decoded per WEAPON entity by integration/shots.py. This module ties those
weapon entities to players. Reverse-engineered 2026-12-09 and validated against operator magazine
sizes; see SHOT_DECODING_PLAN.md and D:/R6_Archive/reports/replay_re.

Two independent links, both ending at a username via replay_utility.find_controllers:

    controller --0xC4DC5441--> loadout entity
        the weapon's init marker (5F 85 CC 85) sits at +38 from that entity ref,
        and the weapon's own entity id at +47.                      <- the primary link
    controller --0xCA8DC027--> loadout slot
        a weapon belongs to the NEXT slot record that FOLLOWS it.   <- the cross-check

A player's pair is [primary][secondary]: ids three apart, written 305 bytes apart. The id at +47 is
the primary, so the secondary is primary - 3 (kept only if it really is a weapon entity).

Direction matters and is easy to get backwards -- it is owner-AFTER (the weapon pair precedes its
owner's slot record). That was settled by a magazine signature no other gun shares: Ela's
Scorpion EVO 3 A1 holds 40 rounds, so its `loaded` reads 41. The useful invariant that came out of
it: **loaded == magazine + 1** (the chambered round), which is how any future mapping should be
checked -- Smoke's FMG-9 31, Castle's UMP45 26, Mira's Vector 26, Doc's MP5 31, Mute's SMG-11 17.

SUPERSEDED 2026-12-10 by a third link, which is now the primary one and covers BOTH teams:

    controller --0x39E5D1E8--> loadout entity --0x2BA12793/0x83409903--> firearm slot item
        that item's entity ref appears inside the weapon's own init record.   <- the chain

The chain works where the two links above fail because it joins on exact entity-ref EQUALITY rather
than on a byte offset from the controller. That is the whole difference: attacker weapons are
declared spread through the stream, so nothing sits at a fixed distance from anything, but the ref
is still there. Measured over 40 archived rounds, the chain attributes 96-97% of a round's shots
against the legacy path's 11-16%, and reaches attackers the legacy path never saw at all.

The earlier conclusion that attackers were unreachable was wrong, and wrong in a specific way worth
remembering: it was drawn from the absence of *proximity* links, having ruled out weapon<->pawn/body
properties, stream and spatial nearness and nearest-controller. Equality was never tested. The
0x39E5D1E8 loadout entity had meanwhile been sitting in replay_utility since the drone/gadget work
of 2026-11-23 -- the firearm slots are two more hashes on an entity we already had.

A player who is absent from the result was still NOT MEASURED -- that must never be read as
"didn't shoot".

The recorder's own weapons come back by elimination, which needs `teams` to be safe -- see
recorder_weapons. Without it no elimination is attempted at all.
"""
from __future__ import annotations

import collections
import struct
from typing import Iterable, Optional

from integration import shots as _shots

LOADOUT_ENTITY = 0xC4DC5441      # controller -> its loadout entity (the legacy link)
LOADOUT_SLOT = 0xCA8DC027        # controller -> a loadout slot (two per player; the cross-check)
INIT_MARK = bytes([0x5F, 0x85, 0xCC, 0x85])

# The slot-item chain (primary, since 2026-12-10). replay_utility already walks
# controller --0x39E5D1E8--> loadout entity for gadgets and drones; these are the same entity's
# FIREARM slots. The weapon is then joined by exact entity-ref equality, not by a byte offset from
# the controller -- which is what makes it work for attackers too.
FIREARM_SLOTS = (0x2BA12793, 0x83409903)   # loadout entity -> primary / secondary firearm item

# A weapon-init record comes in two shapes. Per shape: the byte prefix that follows INIT_MARK, the
# weapon entity id's offset from the marker, and the two exact positions the slot-item ref occupies.
# Measured over 7 rounds spanning 2025-10..2026-09 (328 matched refs); see Phase 4c in the plan.
# The "after" position unifies at +276 past the end of the prefix in both shapes; the "before" one
# does not, so both are kept per shape rather than unified into something tidier than the data.
# These must stay EXACT: a loose +/-400 byte window matches ~17% junk.
TYPE_A = bytes([0x1A, 0x1E, 0xD1, 0x7F, 0xD6])
TYPE_B = bytes([0x22, 0xB6, 0x69, 0xCB, 0x6A, 0x01, 0x01, 0x1A, 0x1E, 0xD1, 0x7F, 0xD6])
INIT_TYPES = ((TYPE_A, 9, (285, -20)), (TYPE_B, 16, (292, -27)))

INIT_AT = 38                     # weapon init marker, measured from the loadout-entity reference
EID_AT = INIT_AT + 9             # the weapon entity id inside that init block
PAIR_STEP = 3                    # secondary weapon id = primary id - 3
RECORD_MARKERS = (0x1A, 0x1B, 0x22, 0x23)
HEADER_BACK = 260                # a property can sit this far into its record
SLOT_MAX_DIST = 1500             # a weapon further than this before a slot record isn't in its block
KEYFRAME_MARGIN = 2000           # how far either side of the resolved weapons the keyframe reaches


ATTACK, DEFENCE = "Attack", "Defence"


def norm_role(value: object) -> Optional[str]:
    """dissect writes "Defense"; everything we display writes "Defence". Both spellings are accepted
    here so the two never have to agree anywhere else.

    This is the one place that conversion lives, because getting it wrong fails SILENTLY -- a
    mismatched spelling just yields no rows, which reads as "no data" rather than as a bug.
    """
    text = str(value or "").strip().lower()
    if text.startswith("att"):
        return ATTACK
    if text.startswith("def"):
        return DEFENCE
    return None


def sides_from_raw(raw: dict) -> dict[str, str]:
    """{username: "Attack"|"Defence"} from one round of r6-dissect JSON.

    Each player's side is their team's role: `players[].teamIndex` into `teams[].role`. A player
    whose side can't be determined is left out rather than guessed, since a wrong side is worse
    than a missing one -- it would move a round's fire to the other half of the profile.
    """
    roles = {i: norm_role((t or {}).get("role")) for i, t in enumerate(raw.get("teams") or [])}
    out: dict[str, str] = {}
    for p in raw.get("players") or []:
        user, idx = p.get("username"), p.get("teamIndex")
        if user and idx is not None and roles.get(idx):
            out[str(user)] = roles[idx]
    return out


def _u32(data: bytes, o: int) -> int:
    return struct.unpack_from("<I", data, o)[0] if 0 <= o and o + 4 <= len(data) else -1


def _occurrences(data: bytes, needle: bytes):
    i = data.find(needle)
    while i != -1:
        yield i
        i = data.find(needle, i + 1)


def _header_entity(data: bytes, p: int, back: int = HEADER_BACK) -> Optional[int]:
    """The entity whose record the byte at p belongs to: the nearest
    [marker][entity ref (high byte >= 0xF0)][00 00 00 00] before p."""
    for q in range(p - 1, max(0, p - back), -1):
        if data[q] in RECORD_MARKERS and (_u32(data, q + 1) >> 24) >= 0xF0 \
                and data[q + 5:q + 9] == b"\0\0\0\0":
            return _u32(data, q + 1)
    return None


def controller_links(data: bytes, controllers: Iterable[int], prop: int) -> dict[int, set[int]]:
    """controller -> the entity values it points at through one property hash. Only links whose
    record really is headed by one of `controllers` are kept, so a stray nearby record is skipped
    rather than guessed at."""
    known = set(controllers)
    out: dict[int, set[int]] = collections.defaultdict(set)
    needle = struct.pack("<I", prop)
    for p in _occurrences(data, needle):
        value = _u32(data, p + 4)
        if (value >> 24) < 0xF0:
            continue
        owner = _header_entity(data, p)
        if owner in known and value != owner:
            out[owner].add(value)
    return dict(out)


def _weapon_at(data: bytes, off: int) -> Optional[int]:
    """The weapon entity a loadout-entity reference at `off` points at: its init marker must sit at
    +38, and the id is then at +47. None when this occurrence isn't a loadout entry."""
    if data[off + INIT_AT:off + INIT_AT + 4] != INIT_MARK:
        return None
    eid = _u32(data, off + EID_AT)
    return eid if (eid >> 24) >= 0xF0 else None


def firearm_items(data: bytes, usernames: Iterable[str]) -> dict[int, str]:
    """{firearm item/template entity: username}, via the loadout entity's two firearm slots.

    An item two players both claim is dropped rather than guessed -- the same rule the rest of this
    module uses. Reuses replay_utility's gadget walk, which already resolves all ten players.
    """
    try:
        from integration.replay_utility import loadout_owners, operator_gadget_items
    except Exception:
        return {}
    names = list(usernames)
    owners = loadout_owners(data, names)
    if not owners:
        return {}
    claims: dict[int, set[str]] = collections.defaultdict(set)
    for slot in FIREARM_SLOTS:
        try:
            found = operator_gadget_items(data, owners, slot_hash=struct.pack("<I", slot))
        except Exception:
            continue
        for user, items in found.items():
            for item in items:
                claims[item].add(user)
    return {item: next(iter(who)) for item, who in claims.items() if len(who) == 1}


def weapon_inits(data: bytes):
    """[(weapon entity id, [offsets the slot-item ref may sit at])] for every weapon-init record."""
    out = []
    i = data.find(INIT_MARK)
    while i != -1:
        for prefix, eid_off, item_offs in INIT_TYPES:
            if data[i + 4:i + 4 + len(prefix)] != prefix:
                continue
            eid = _u32(data, i + eid_off)
            if eid >> 24 >= 0xF0:
                out.append((eid, [i + off for off in item_offs]))
            break
        i = data.find(INIT_MARK, i + 4)
    return out


def chain_owners(data: bytes, usernames: Iterable[str],
                 weapons: Optional[set[int]] = None) -> dict[int, str]:
    """{weapon entity: username} for BOTH teams, via loadout slot item -> weapon-init ref equality.

    This is the primary resolver. Unlike the legacy path it never asks where a record sits, only
    that the init record carries the exact item ref the player's loadout slot points at -- so it
    reaches attackers, whose weapons are declared spread through the stream.

    Measured against the legacy path over 40 archived rounds: 96-97% of a round's shots attributed
    versus 11-16%. A weapon two players both claim is dropped.
    """
    items = firearm_items(data, usernames)
    if not items:
        return {}
    if weapons is None:
        weapons = set(_shots.weapon_fire(data))
    needles = {struct.pack("<I", item): user for item, user in items.items()}

    claims: dict[int, set[str]] = collections.defaultdict(set)
    for eid, offsets in weapon_inits(data):
        if eid not in weapons:
            continue
        for off in offsets:
            if off < 0 or off + 4 > len(data):
                continue
            user = needles.get(data[off:off + 4])
            if user is not None:
                claims[eid].add(user)
    return {eid: next(iter(who)) for eid, who in claims.items() if len(who) == 1}


def weapon_owners(data: bytes, usernames: Iterable[str],
                  weapons: Optional[set[int]] = None) -> dict[int, str]:
    """{weapon entity: username} for the defending team, via controller -> loadout entity -> weapon.
    The secondary (primary - 3) is included when it is a real weapon entity. A weapon claimed by two
    players is dropped rather than guessed.

    LEGACY. Kept as a fallback for weapons `chain_owners` leaves unclaimed, because it requires the
    init marker at a fixed +38 from the loadout reference and most records do not satisfy that --
    which is why it only ever saw the defending side, and only part of it."""
    try:
        from integration.replay_utility import find_controllers
        ctrl_user = find_controllers(data, list(usernames))
    except Exception:
        return {}
    if not ctrl_user:
        return {}
    if weapons is None:
        weapons = set(_shots.weapon_fire(data))

    claims: dict[int, set[str]] = collections.defaultdict(set)
    for controller, entities in controller_links(data, ctrl_user, LOADOUT_ENTITY).items():
        user = ctrl_user[controller]
        for entity in entities:
            for off in _occurrences(data, struct.pack("<I", entity)):
                primary = _weapon_at(data, off)
                if primary is None or primary not in weapons:
                    continue
                claims[primary].add(user)
                secondary = primary - PAIR_STEP
                if secondary in weapons:
                    claims[secondary].add(user)
    return {w: next(iter(who)) for w, who in claims.items() if len(who) == 1}


def slot_owners(data: bytes, usernames: Iterable[str],
                weapons: Optional[set[int]] = None) -> dict[int, str]:
    """{weapon entity: username} via the independent slot link: each weapon belongs to the NEXT
    loadout-slot record that follows it. Used to cross-check weapon_owners."""
    try:
        from integration.replay_utility import find_controllers
        ctrl_user = find_controllers(data, list(usernames))
    except Exception:
        return {}
    if not ctrl_user:
        return {}
    if weapons is None:
        weapons = set(_shots.weapon_fire(data))

    slots: list[tuple[int, str]] = []
    for p in _occurrences(data, struct.pack("<I", LOADOUT_SLOT)):
        if (_u32(data, p + 4) >> 24) < 0xF0:
            continue
        owner = _header_entity(data, p)
        if owner in ctrl_user:
            slots.append((p, ctrl_user[owner]))
    if not slots:
        return {}
    slots.sort()
    offsets = [o for o, _ in slots]

    import bisect
    out: dict[int, str] = {}
    for off in _occurrences(data, INIT_MARK):
        eid = _u32(data, off + 9)
        if eid not in weapons:
            continue
        k = bisect.bisect_right(offsets, off)
        if k < len(slots) and slots[k][0] - off <= SLOT_MAX_DIST:
            out.setdefault(eid, slots[k][1])
    return out


def player_fire(data: bytes, usernames: Iterable[str], cross_check: bool = True,
                recorder: Optional[str] = None,
                teams: Optional[dict[str, object]] = None,
                sides: Optional[dict[str, str]] = None) -> dict:
    """Per-player fire discipline for the round, plus the team totals.

    {"players": {username: {"shots", "reloads", "short_reloads", "reload_after", "longest_mag",
                            "shots_per_reload", "by_elimination", "weapons": [...]}},
     "total_shots": every shot in the round (both teams, all weapons),
     "attributed_shots": the part we could tie to a named player,
     "unattributed_shots": the rest -- the attacking side and anything unresolved,
     "conflicts": weapons the two links disagreed about (dropped, not guessed),
     "players_resolved": how many players got named,
     "sides": {username: "Attack"|"Defence"} for the players that resolved, when `sides` was given,
     "other_side": the same figures aggregated over every weapon we could NOT name
                   {shots, reloads, short_reloads, reload_after, shots_per_reload, weapons}}

    `other_side` is now just the residue the chain could not name -- a few percent of a round, and
    usually both sides' leftovers mixed together. Historically, when only the five defenders
    resolved, it stood in for the whole attacking team; code that still reads it that way must check
    `players_resolved == 5` first, and should prefer the per-player figures now that both teams
    resolve. It was never splittable per attacker; that is no longer a limitation worth working
    around, because attackers resolve directly.

    Both sides now appear in "players" (see the module docstring). An absent player was not
    measured.

    `recorder` is the username whose client recorded the replay (dissect's recordingProfileID).
    Pass it to recover that player's own weapons by elimination -- they are the one the direct links
    never cover. Their entry is marked `by_elimination: True`, which is weaker evidence than a
    decoded link; everyone else's is False.

    `teams` is {username: team index} (dissect's players[].teamIndex). It is REQUIRED for the
    elimination step, which silently misattributes an opponent's fire without it -- see
    recorder_weapons. Pass it whenever `recorder` is passed.

    `sides` is {username: "Attack"|"Defence"} (sides_from_raw). Pass it so the stored round knows
    which half of each player's profile its fire belongs in: now that both teams resolve, a round
    with no side recorded cannot be told apart from a defence round downstream, and attack fire
    would be reported under a defence heading.
    """
    usernames = list(usernames)
    fire = _shots.weapon_fire(data)
    weapons = set(fire)

    # The chain joins on exact entity-ref equality, so it is taken as-is. The legacy path only fills
    # in weapons the chain left unclaimed, and keeps the slot cross-check its proximity rule needs.
    owners = chain_owners(data, usernames, weapons)
    legacy = {e: w for e, w in weapon_owners(data, usernames, weapons).items() if e not in owners}

    conflicts: list[int] = []
    if cross_check and legacy:
        other = slot_owners(data, usernames, weapons)
        for eid, who in list(legacy.items()):
            if eid in other and other[eid] != who:
                conflicts.append(eid)
                del legacy[eid]
    owners.update(legacy)

    by_elimination: set[int] = set()
    if recorder:
        by_elimination = recorder_weapons(data, owners, weapons, recorder,
                                          exclude=conflicts, teams=teams)
        for eid in by_elimination:
            owners[eid] = recorder

    players: dict[str, dict] = {}
    for eid, who in sorted(owners.items()):
        row = fire[eid]
        p = players.setdefault(who, {"shots": 0, "reloads": 0, "short_reloads": 0,
                                     "reload_after": [], "longest_mag": 0, "weapons": []})
        p["shots"] += row["shots"]
        p["reloads"] += row["reloads"]
        p["short_reloads"] += row["short_reloads"]
        p["reload_after"] += row["reload_after"]
        p["longest_mag"] = max(p["longest_mag"], row["longest_mag"])
        p["weapons"].append({"eid": eid, "shots": row["shots"], "reloads": row["reloads"],
                             "mag_size": row["mag_size"], "reload_after": row["reload_after"]})
    for p in players.values():
        p["weapons"].sort(key=lambda w: -w["mag_size"])
        after = p["reload_after"]
        p["shots_per_reload"] = round(sum(after) / len(after), 1) if after else None
        p["by_elimination"] = False
    if by_elimination and recorder in players:
        # flagged so a caller can treat it as weaker evidence than a decoded link
        players[recorder]["by_elimination"] = True

    total = sum(r["shots"] for r in fire.values())
    attributed = sum(fire[e]["shots"] for e in owners)

    # Everything we couldn't name, aggregated. Under the legacy resolver this was the whole
    # attacking side whenever five defenders resolved; under the chain it is a small residue, so
    # treat it as "not measured" rather than as any one team's fire.
    rest = [e for e in fire if e not in owners]
    other: dict = {"shots": 0, "reloads": 0, "short_reloads": 0, "reload_after": [],
                   "weapons": len(rest)}
    for eid in rest:
        row = fire[eid]
        other["shots"] += row["shots"]
        other["reloads"] += row["reloads"]
        other["short_reloads"] += row["short_reloads"]
        other["reload_after"] += row["reload_after"]
    after = other["reload_after"]
    other["shots_per_reload"] = round(sum(after) / len(after), 1) if after else None

    out = {"players": players, "total_shots": total, "attributed_shots": attributed,
           "unattributed_shots": total - attributed, "conflicts": sorted(conflicts),
           "players_resolved": len(players), "other_side": other}
    if sides:
        # Only for players that actually resolved, so the blob never implies a side for fire it
        # doesn't hold. Absent entirely when unknown -- see the `sides` note above.
        named = {u: s for u, s in sides.items() if u in players}
        if named:
            out["sides"] = named
    return out


def recorder_weapons(data: bytes, owners: dict[int, str], weapons: set[int], recorder: str,
                     exclude: Iterable[int] = (), margin: int = KEYFRAME_MARGIN,
                     teams: Optional[dict[str, object]] = None) -> set[int]:
    """The RECORDING player's own weapons, recovered by elimination.

    The local player is the one the direct links never cover (their loadout is replicated
    differently), so they are missing from `owners` in every round they defend. The keyframe holds
    exactly five defenders, so when four are resolved and the recorder is not among them, a weapon
    left unclaimed inside that keyframe can only be theirs.

    Guarded hard, because this is elimination rather than a decoded link:
      * `teams` says the recorder is on the SAME side as the resolved owners, and
      * exactly four players resolved (the keyframe's defenders minus one), and
      * the recorder is not one of them, and
      * at most one pair is left unclaimed in the region.
    Anything else returns nothing. The +/-3 partner is pulled in even when its init block wasn't
    found, since its ammo events still carry its shots.

    The side check is not belt-and-braces, it is load-bearing. "Four resolved and the recorder
    missing" ALSO happens when the recorder ATTACKED and one of the five opposing defenders failed
    to resolve -- and then the unclaimed weapon is that defender's, not his. Measured on
    `Match-2026-09-23_15-17-49-31128` R07: he attacked, the four resolved owners were all on the
    other team, and elimination credited him 46 shots that were an opponent's. One of the three
    firings in that match was wrong this way. `teams` is what tells the two cases apart, so
    WITHOUT IT NO ELIMINATION IS ATTEMPTED -- better unmeasured than quietly wrong.

    `exclude` is the weapons the two links disagreed about. Those are DISPUTED, not unclaimed, so
    they neither get assigned here nor count against the leftover limit.
    """
    exclude = set(exclude)
    if not recorder or not owners or len(set(owners.values())) != 4 or recorder in owners.values():
        return set()
    # The resolved owners ARE the defending side. If the recorder sits on the other team he was
    # attacking, his guns were never in this keyframe, and the leftover belongs to the defender
    # who went unresolved.
    if not teams:
        return set()
    mine = teams.get(recorder)
    sides = {teams.get(u) for u in set(owners.values())}
    if mine is None or sides != {mine}:
        return set()
    init_of: dict[int, int] = {}
    for off in _occurrences(data, INIT_MARK):
        eid = _u32(data, off + 9)
        if eid in weapons:
            init_of.setdefault(eid, off)
    resolved = [init_of[e] for e in owners if e in init_of]
    if not resolved:
        return set()
    lo, hi = min(resolved) - margin, max(resolved) + margin
    leftovers = {e for e, off in init_of.items()
                 if lo <= off <= hi and e not in owners and e not in exclude}
    if not leftovers or len(leftovers) > 2:
        return set()
    claim = set(leftovers)
    for eid in leftovers:
        for partner in (eid + PAIR_STEP, eid - PAIR_STEP):
            if partner in weapons and partner not in owners and partner not in exclude:
                claim.add(partner)
    return claim if len(claim) <= 2 else set()


def tops_off(player: dict, short_mag: Optional[int] = None,
             min_reloads: int = 3) -> Optional[bool]:
    """True when MOST of this player's reloads came after only a few shots -- the habit of
    topping the magazine up after every peek instead of fighting with what's in it. None when
    they didn't reload often enough in the round to tell, which is not the same as False.

    "A few" is measured against each weapon's own magazine when the player's `weapons` detail is
    present, so a shotgun is not judged by a rifle's threshold. Pass `short_mag` to force a flat
    one. See _shots.short_mag_for for why this matters.

    Note this is about reload HABIT, not timing: the ammo stream carries no usable clock, so we
    can say a reload followed a 3-shot magazine but never when in the round it happened.
    """
    player = player or {}
    weapons = player.get("weapons") or []
    if short_mag is None and weapons:
        # Judge each magazine against the gun it came out of. A flat threshold calls normal
        # 11-round shotgun play "topping off" -- see _shots.short_mag_for.
        short = total = 0
        for w in weapons:
            limit = _shots.short_mag_for(w.get("mag_size"))
            runs = list(w.get("reload_after") or ())
            total += len(runs)
            short += sum(1 for n in runs if n <= limit)
        if total < min_reloads:
            return None
        return short * 2 > total

    after = player.get("reload_after") or []
    if len(after) < min_reloads:
        return None
    limit = _shots.SHORT_MAG if short_mag is None else short_mag
    return sum(1 for n in after if n <= limit) * 2 > len(after)


def shots_per_kill(player: dict, kills: int) -> Optional[float]:
    """Shots the player fired per kill they got, or None when they got none (dividing by zero kills
    would read as infinitely wasteful rather than 'no sample')."""
    if not kills or not player:
        return None
    return round(player.get("shots", 0) / kills, 1)
