"""
analysis/trades.py

Who avenged whom. A trade is two kills: A kills B, then B's teammate kills A within a few seconds. B's death was
"avenged" and the second kill is the "revenge".

The `trade` flag saved with each kill marks BOTH kills of the pair, so anything that counted it doubled the
trades: on the December 12 backups it says 12.4% of deaths were traded when 6.5% were (2026-12-16). Everything
that counts trades works them out here, from the kills themselves, which also corrects matches already stored.
"""
from __future__ import annotations

from typing import Iterable, NamedTuple, Optional

TRADE_WINDOW_SEC = 4.0


class Trades(NamedTuple):
    avenged: set            # positions in the kill list of deaths that were avenged
    revenge: set            # positions of the kills that avenged them


def _name(s) -> str:
    return str(s or "").strip().lower()


def find_trades(kills: Iterable[tuple[Optional[float], str, str]]) -> Trades:
    """`kills`: (seconds, killer, victim) in any order. A kill with no timing is never part of a trade."""
    rows = [(t, i, _name(a), _name(b)) for i, (t, a, b) in enumerate(kills) if t is not None and t >= 0]
    rows.sort(key=lambda r: (r[0], r[1]))
    out = Trades(set(), set())
    for n, (t, i, killer, _v) in enumerate(rows):
        if not killer:
            continue
        for t2, j, killer2, victim2 in rows[n + 1:]:
            if t2 - t > TRADE_WINDOW_SEC:
                break
            if victim2 == killer:
                if killer2 != killer:            # (dying to your own grenade avenges nobody)
                    out.avenged.add(i)
                    out.revenge.add(j)
                break
    return out


def stored_trades(kills: Optional[list]) -> Trades:
    """The same, from a round's saved kill list."""
    return find_trades([(k.get("t"), k.get("killer"), k.get("victim")) for k in kills or []])


def timed(kills: Optional[list]) -> bool:
    """Whether every kill of a round has a time. Without that its trades are unknown, which is not "none"."""
    return bool(kills) and all(k.get("t") is not None for k in kills)


def avenged_players(kills: Optional[list]) -> set[str]:
    """Lowercase names of the players whose death was avenged this round."""
    kills = kills or []
    return {_name(kills[i].get("victim")) for i in stored_trades(kills).avenged}
