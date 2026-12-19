"""
integration/bans.py

Operator bans, read from the replay body. r6-dissect doesn't read them and the header doesn't hold them, but every round
replays the ban list as small records (found 2026-12-18):

    DA 69 14 D5 08 <picture id, 8 bytes>  23 <8 bytes>
    18 FF CA 5E 04 <u32: 1 = an attacker was banned, 2 = a defender>
    22 2E 61 A2 A9 04 <u32: the banning team's teamIndex + 1>
    22 60 39 D5 B5 04 <u32: always 3>   22 32 3D DC AA 04 <u32: always 1>

The picture id is the operator's `roleimage` from the replay header. Checked against the stats.cc overlay's own ban list
for a ranked match (Villa, 2026-12-15): all 12 bans, by round and by team, agree.

How the list builds up differs by game (from 234 archived matches):
  * custom games now: two bans a team at the start of each half and one more after its third round, so a 12-round
    scrim's lists run 4, 4, 4, 6, 6, 6, then 4 again; the oldest ones (Y10S3) had four bans in round 1 only;
  * ranked and unranked since Y10S4: each round adds one ban a team, and the list starts again when the sides swap;
  * quick matches: no bans.
A ban is in every round's list until the list starts again.
Each record is written twice or three times in a round (start and end); the reader keeps the first of each.

The map vote hasn't been found in the replay so far: it happens in the lobby before recording starts, the header only
has the map that was played, and stats.cc doesn't save it either. Still open (docs/RESEARCH_FINDINGS.md).
"""
from __future__ import annotations

import re
import struct
from typing import Any, Optional

# roleimage id -> operator (the database's spelling). Built from the headers of 234 archived matches, 2026-12-18; an
# operator can have more than one picture (Dokkaebi has two).
PICTURES: dict[int, str] = {
    104189664325: 'Ace',
    121604587892: 'Alibi',
    104189663542: 'Amaru',
    104189664639: 'Aruni',
    1494825842: 'Ash',
    375628889901: 'Azami',
    1326495671: 'Bandit',
    32822532293: 'Blackbeard',
    2461366787: 'Blitz',
    288200866784: 'Brava',
    32822532297: 'Buck',
    34075810144: 'Capitão',
    1494825824: 'Castle',
    34075810132: 'Caveira',
    104189662215: 'Clash',
    374667786331: 'Deimos',
    374667787928: 'Denari',
    2461366796: 'Doc',
    39149215625: 'Dokkaebi',
    445433447900: 'Dokkaebi',
    39149215373: 'Echo',
    39149215589: 'Ela',
    288200867302: 'Fenrir',
    104189661900: 'Finka',
    328397386995: 'Flores',
    32822532301: 'Frost',
    1326495659: 'Fuze',
    2461366781: 'Glaz',
    104189663633: 'Goyo',
    183220539159: 'Gridlock',
    374667788033: 'Grim',
    39149215337: 'Hibana',
    1326495643: 'IQ',
    104189663973: 'Iana',
    39149215409: 'Jackal',
    1326495639: 'Jäger',
    161289666176: 'Kaid',
    104189663842: 'Kali',
    1326495635: 'Kapkan',
    39149215517: 'Lesion',
    104189661796: 'Lion',
    104189662110: 'Maestro',
    104189662319: 'Maverick',
    104189664208: 'Melusi',
    39149215445: 'Mira',
    1326495663: 'Montagne',
    183220539138: 'Mozzie',
    1494825830: 'Mute',
    161289666188: 'Nomad',
    448296648641: 'Noor',
    104189662959: 'Nøkk',
    104189664090: 'Oryx',
    288200867407: 'Osa',
    2461366790: 'Pulse',
    395943091159: 'Ram',
    386098331848: 'Rauora',
    1494825836: 'Rook',
    385641314448: 'Sens',
    409899350066: 'Sentry',
    386098331638: 'Skopós',
    2461366799: 'Sledge',
    1494825833: 'Smoke',
    438345383457: 'Solid Snake',
    390305247296: 'Solis',
    409899350111: 'Striker',
    291437347566: 'Tachanka',
    428908289116: 'Thatcher',
    1494825845: 'Thermite',
    371820933516: 'Thorn',
    288200867313: 'Thunderbird',
    288200867512: 'Tubarão',
    1326495647: 'Twitch',
    32822532305: 'Valkyrie',
    39149215661: 'Vigil',
    104189663738: 'Wamai',
    104189662842: 'Warden',
    39149215481: 'Ying',
    291191151539: 'Zero',
    39149215553: 'Zofia',
}

_RECORD = re.compile(rb"\xda\x69\x14\xd5\x08(.{8})\x23.{8}\x18\xff\xca\x5e\x04(.{4})\x22\x2e\x61\xa2\xa9\x04(.{4})"
                     rb"\x22\x60\x39\xd5\xb5\x04.{4}\x22\x32\x3d\xdc\xaa\x04.{4}", re.S)
_SIDE = {1: "attack", 2: "defense"}


def picture_names(players: Optional[list]) -> dict[int, str]:
    """roleimage -> operator from a replay's own line-up (r6-dissect's players), for a picture the table lacks."""
    out = {}
    for p in players or []:
        pic, name = p.get("roleImage"), str(p.get("roleName") or "").strip()
        if pic and name:
            out[int(pic)] = name.title()
    return out


def read_bans(data: bytes, our_team: Optional[int] = None, players: Optional[list] = None) -> list[dict[str, Any]]:
    """The round's ban list in the order the game keeps it: [{operator, side, team, by_us}]. `side` is the banned
    operator's side; `team` the banning team's teamIndex; `by_us` compares it with `our_team` (None when that's unknown).
    An operator the table doesn't know keeps its picture id and has operator None."""
    extra = picture_names(players)
    seen, out = set(), []
    for m in _RECORD.finditer(data or b""):
        pic = struct.unpack("<Q", m.group(1))[0]
        side = _SIDE.get(struct.unpack("<I", m.group(2))[0])
        team = struct.unpack("<I", m.group(3))[0] - 1
        if side is None or team not in (0, 1) or (pic, team) in seen:
            continue
        seen.add((pic, team))
        out.append({"operator": PICTURES.get(pic) or extra.get(pic), "picture": pic, "side": side, "team": team,
                    "by_us": None if our_team is None else team == our_team})
    return out


def match_bans(rounds: dict[int, list[dict]]) -> list[dict]:
    """Every distinct ban of one match: {operator, side, by_us, round} with the first round it shows in. A ranked
    ban is in several rounds' lists; it counts once."""
    out, seen = [], set()
    for n in sorted(rounds):
        for b in rounds[n] or []:
            key = (b.get("operator") or b.get("picture"), b.get("by_us"), b.get("team"))
            if key not in seen:
                seen.add(key)
                out.append({"operator": b.get("operator"), "side": b.get("side"), "by_us": b.get("by_us"), "round": n})
    return out
