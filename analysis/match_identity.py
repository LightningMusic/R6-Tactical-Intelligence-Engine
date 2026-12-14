"""
Which stored match is this replay? One rule, used by everything that has to answer that.

`matches.datetime` cannot answer it on its own. For a run of 2026-09 matches that column holds the
IMPORT time rather than the match time -- five matches imported in one batch share a datetime to
within six seconds, and another three sit exactly five hours out (a UTC/local mix-up). An
exact-timestamp join therefore finds 5 of the 22 matches we actually hold replays for, and silently
calls the other 17 "not in the database".

So identity is the roster, with time only as a coarse window:

    * the stored match's players overlap the replay's by at least `min_overlap` of ten, and
    * its datetime is within `window` seconds, and
    * exactly one stored match qualifies.

The roster is what discriminates: our own five are in every match, but the opposing five change,
so a full ten-player overlap is specific to one game even inside a scrim block. Round-count
equality is checked separately by callers that want it (`same_rounds`) as independent confirmation
rather than as part of the rule -- a package that stored only some of a match's rounds is still
that match.

Map name is deliberately NOT part of the rule: the stored name and the replay's disagree in format
for older matches (the replay says "bordery10" or "map(430788891316)" where the database says
"Border"), so including it would reject good joins.
"""
from __future__ import annotations

import collections
from datetime import datetime
from typing import Iterable, Optional

WINDOW = 6 * 3600        # a replay and its stored match can be hours apart -- see the module note
EXACT_SECONDS = 180       # a stored start this close, with the same round count, is the match itself
EXACT_OVERLAP = 4         # ...even when hidden names leave the rosters overlapping less than MIN_OVERLAP
MIN_OVERLAP = 8          # of ten players; our five plus most of theirs


def rosters(conn) -> dict[int, set[str]]:
    """{match_id: every lowercased name and alias that played in it}.

    Aliases matter: `players.name` holds the display name we gave someone ("Elijah"), while the
    replay only ever says the account name ("LightningMusic6"). Comparing display names against
    usernames scores zero overlap on every match, which looks exactly like "no match found".
    """
    alias: dict[int, set[str]] = collections.defaultdict(set)
    for pid, a in conn.execute("SELECT player_id, alias FROM player_aliases"):
        if a:
            alias[pid].add(str(a).lower())
    for pid, n in conn.execute("SELECT player_id, name FROM players"):
        if n:
            alias[pid].add(str(n).lower())
    out: dict[int, set[str]] = collections.defaultdict(set)
    for mid, pid in conn.execute(
            "SELECT r.match_id, s.player_id FROM rounds r "
            "JOIN player_round_stats s ON s.round_id = r.round_id"):
        out[mid] |= alias.get(pid, set())
    return dict(out)


def round_counts(conn) -> dict[int, int]:
    return dict(conn.execute("SELECT match_id, COUNT(*) FROM rounds GROUP BY match_id"))


def match_times(conn) -> dict[int, datetime]:
    out: dict[int, datetime] = {}
    for mid, d in conn.execute("SELECT match_id, datetime FROM matches"):
        try:
            out[mid] = datetime.fromisoformat(str(d).rstrip("Z"))
        except (TypeError, ValueError):
            continue
    return out


class Index:
    """The stored side of the comparison, read once."""

    def __init__(self, conn):
        self.rosters = rosters(conn)
        self.rounds = round_counts(conn)
        self.times = match_times(conn)

    def candidates(self, when: datetime, users: Iterable[str],
                   window: int = WINDOW, min_overlap: int = MIN_OVERLAP) -> list[tuple[int, int, float]]:
        """[(match_id, roster overlap, seconds apart)] for every stored match that qualifies,
        best overlap first then closest in time."""
        want = {str(u).lower() for u in users if u}
        found = []
        for mid, dt in self.times.items():
            gap = abs((dt - when).total_seconds())
            if gap > window:
                continue
            ov = len(want & self.rosters.get(mid, set()))
            if ov >= min_overlap:
                found.append((mid, ov, gap))
        found.sort(key=lambda t: (-t[1], t[2]))
        return found

    def find(self, when: datetime, users: Iterable[str], window: int = WINDOW,
             min_overlap: int = MIN_OVERLAP, n_rounds: Optional[int] = None) -> Optional[int]:
        """The one stored match this replay belongs to, or None.

        None when nothing qualifies AND when more than one does: an ambiguous join would write one
        game's data onto another, which is worse than leaving the row empty.

        Pass `n_rounds` (the replay's round count) to settle the common ambiguity: two games against
        the same opponents on one scrim night, which roster alone can never separate and which hid 19
        team scrims until 2026-12-14. A stored start within EXACT_SECONDS AND the same round count
        picks between them -- still only when exactly one match fits.
        """
        found = self.candidates(when, users, window, min_overlap)
        if len(found) == 1:
            return found[0][0]
        if n_rounds is None:
            return None
        exact = [mid for mid, _ov, _gap in self.candidates(when, users, EXACT_SECONDS,
                                                           min(min_overlap, EXACT_OVERLAP))
                 if self.rounds.get(mid) == n_rounds]
        return exact[0] if len(exact) == 1 else None

    def same_rounds(self, match_id: int, n: int) -> bool:
        """Independent confirmation, for callers that log it: does the stored match hold exactly as
        many rounds as the replay? True for all 22 real joins measured on 2026-12-11."""
        return self.rounds.get(match_id) == n
