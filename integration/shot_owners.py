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

IMPORTANT -- this resolves the DEFENDING team only. The defenders' prep loadout is written as a
keyframe carrying these links. Attacker weapons are declared spread through the stream with no such
link: verified over 6 rounds / 2 matches, and an attacker's loadout entity never appears in the
weapon region at all (only in the file head). So per-player fire discipline is defence-side, and
attacker fire is available only as a team total. A player who is absent from the result was NOT
MEASURED -- that must never be read as "didn't shoot". Some rounds carry no keyframe at all and
yield nothing, which is also "not measured".

The recorder's own weapons come back by elimination, which needs `teams` to be safe -- see
recorder_weapons. Without it no elimination is attempted at all.
"""
from __future__ import annotations

import collections
import struct
from typing import Iterable, Optional

from integration import shots as _shots

LOADOUT_ENTITY = 0xC4DC5441      # controller -> its loadout entity (the primary link)
LOADOUT_SLOT = 0xCA8DC027        # controller -> a loadout slot (two per player; the cross-check)
INIT_MARK = bytes([0x5F, 0x85, 0xCC, 0x85])

INIT_AT = 38                     # weapon init marker, measured from the loadout-entity reference
EID_AT = INIT_AT + 9             # the weapon entity id inside that init block
PAIR_STEP = 3                    # secondary weapon id = primary id - 3
RECORD_MARKERS = (0x1A, 0x1B, 0x22, 0x23)
HEADER_BACK = 260                # a property can sit this far into its record
SLOT_MAX_DIST = 1500             # a weapon further than this before a slot record isn't in its block
KEYFRAME_MARGIN = 2000           # how far either side of the resolved weapons the keyframe reaches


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


def weapon_owners(data: bytes, usernames: Iterable[str],
                  weapons: Optional[set[int]] = None) -> dict[int, str]:
    """{weapon entity: username} for the defending team, via controller -> loadout entity -> weapon.
    The secondary (primary - 3) is included when it is a real weapon entity. A weapon claimed by two
    players is dropped rather than guessed."""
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
                teams: Optional[dict[str, object]] = None) -> dict:
    """Per-player fire discipline for the round, plus the team totals.

    {"players": {username: {"shots", "reloads", "short_reloads", "reload_after", "longest_mag",
                            "shots_per_reload", "by_elimination", "weapons": [...]}},
     "total_shots": every shot in the round (both teams, all weapons),
     "attributed_shots": the part we could tie to a named player,
     "unattributed_shots": the rest -- the attacking side and anything unresolved,
     "conflicts": weapons the two links disagreed about (dropped, not guessed),
     "players_resolved": how many players got named,
     "other_side": the same figures aggregated over every weapon we could NOT name
                   {shots, reloads, short_reloads, reload_after, shots_per_reload, weapons}}

    `other_side` is the attacking team's fire when `players_resolved == 5` (all defenders named);
    with fewer it also mixes in whichever defender went unresolved, so check that first. It is a
    TEAM figure and can never be split per attacker -- that information is not in the replay.

    Only the defending side appears in "players" (see the module docstring). An absent player was
    not measured.

    `recorder` is the username whose client recorded the replay (dissect's recordingProfileID).
    Pass it to recover that player's own weapons by elimination -- they are the one the direct links
    never cover. Their entry is marked `by_elimination: True`, which is weaker evidence than a
    decoded link; everyone else's is False.

    `teams` is {username: team index} (dissect's players[].teamIndex). It is REQUIRED for the
    elimination step, which silently misattributes an opponent's fire without it -- see
    recorder_weapons. Pass it whenever `recorder` is passed.
    """
    usernames = list(usernames)
    fire = _shots.weapon_fire(data)
    weapons = set(fire)
    owners = weapon_owners(data, usernames, weapons)

    conflicts: list[int] = []
    if cross_check and owners:
        other = slot_owners(data, usernames, weapons)
        for eid, who in list(owners.items()):
            if eid in other and other[eid] != who:
                conflicts.append(eid)
                del owners[eid]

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

    # Everything we couldn't name, aggregated. When all five defenders resolved this IS the
    # attacking side's fire -- checked exactly on a real round (218 unattributed = the six attacker
    # weapons' 55+53+45+34+17+14). It is the only attack-side fire discipline available, because
    # attacker weapons carry no owner link at all (see the module docstring).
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

    return {"players": players, "total_shots": total, "attributed_shots": attributed,
            "unattributed_shots": total - attributed, "conflicts": sorted(conflicts),
            "players_resolved": len(players), "other_side": other}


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


def tops_off(player: dict, short_mag: int = _shots.SHORT_MAG,
             min_reloads: int = 3) -> Optional[bool]:
    """True when MOST of this player's reloads came after only a few shots -- the habit of
    topping the magazine up after every peek instead of fighting with what's in it. None when
    they didn't reload often enough in the round to tell, which is not the same as False.

    Note this is about reload HABIT, not timing: the ammo stream carries no usable clock, so we
    can say a reload followed a 3-shot magazine but never when in the round it happened.
    """
    after = (player or {}).get("reload_after") or []
    if len(after) < min_reloads:
        return None
    return sum(1 for n in after if n <= short_mag) * 2 > len(after)


def shots_per_kill(player: dict, kills: int) -> Optional[float]:
    """Shots the player fired per kill they got, or None when they got none (dividing by zero kills
    would read as infinitely wasteful rather than 'no sample')."""
    if not kills or not player:
        return None
    return round(player.get("shots", 0) / kills, 1)
