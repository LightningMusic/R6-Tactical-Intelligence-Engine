"""
The replay's own clock for the movement stream: an exact time for every packet, from the round header's frame table.

The round header (before the compressed body) ends with a table of `count` entries `[u32 n][f64 seconds]`, n = 0, 1,
2, ..., one about every 6 ms from 0 to the end of the round. The decompressed body's movement part is a chain of
records `[ref u32][00 00 00 00][payload length u32][payload]`, grouped in frame blocks with a 12-byte header
`[u32 n][u32 block length][00 00 00 00]`; the block length lands exactly on the next block, and n is the table's entry
number. So every packet's time is table[n] of the block it sits in.

Checked 2026-12-26 on 15 rounds from December 2025 to December 2026 (docs/RESEARCH_FINDINGS.md, "Round header"):
every block's n is in the table; each death's ragdoll start lands +0.5 to +1.1 s after the kill feed's whole second
(so the table runs on the feed's zero); the interpolated clock in positions.decode_round_timed was off by -1 to -3 s at
the 10th percentile and up to +7.5 s at the 90th in some rounds. The late stream (shots, health, the round clock) sits
after the last block and is not covered: damage.late_clock still times it.
"""
from __future__ import annotations

import bisect
import re
import struct
from pathlib import Path
from typing import Callable, Optional

ZSTD_MAGIC = bytes([0x28, 0xB5, 0x2F, 0xFD])
_FIRST_ENTRIES = b"\x00" * 12 + b"\x01\x00\x00\x00"      # n = 0, t = 0.0, then n = 1
_RECORD_HEAD = re.compile(rb"...\xf0\x00\x00\x00\x00", re.S)
MAX_LEN = 5_000_000


def header_table(raw: bytes) -> dict[int, float]:
    """{n: seconds} from the round header's frame table; {} when the header has none."""
    end = raw.find(ZSTD_MAGIC)
    head = raw[:end] if end > 0 else raw
    i = head.find(_FIRST_ENTRIES)
    while i != -1:
        out: dict[int, float] = {}
        o = i
        while o + 12 <= len(head):
            n = struct.unpack_from("<I", head, o)[0]
            t = struct.unpack_from("<d", head, o + 4)[0]
            if n != len(out) or not (0.0 <= t < 100_000.0) or (out and t < out[n - 1]):
                break
            out[n] = t
            o += 12
        if len(out) >= 100:
            return out
        i = head.find(_FIRST_ENTRIES, i + 1)
    return {}


def _is_record(body: bytes, o: int) -> bool:
    return (o + 12 <= len(body) and body[o + 3] == 0xF0 and body[o + 4:o + 8] == b"\0\0\0\0"
            and 0 < struct.unpack_from("<I", body, o + 8)[0] < 2_000_000)


def frame_blocks(body: bytes, start: int = 0) -> list[tuple[int, int, int]]:
    """[(offset, n, block length)] for every frame block: walk the record chain from `start`; where it breaks, a
    12-byte block header whose length lands on the next break is a block."""
    breaks: list[int] = []
    m = _RECORD_HEAD.search(body, start)
    while m and not _is_record(body, m.start()):
        m = _RECORD_HEAD.search(body, m.start() + 1)
    o = m.start() if m else len(body)
    first = o
    n = len(body)
    while o < n - 12:
        if _is_record(body, o):
            o += 12 + struct.unpack_from("<I", body, o + 8)[0]
            continue
        breaks.append(o)
        m = _RECORD_HEAD.search(body, o)
        while m and not _is_record(body, m.start()):
            m = _RECORD_HEAD.search(body, m.start() + 1)
        if not m:
            break
        o = m.start()
    at = set(breaks)
    breaks = [b for b in range(max(0, first - 64), first)] + breaks   # the first block's header sits before the first record
    out = []
    for b in breaks:
        if b + 12 <= n:
            seq, length, zero = struct.unpack_from("<III", body, b)
            if zero == 0 and 0 < length < MAX_LEN and (b + 12 + length) in at:
                out.append((b, seq, length))
    return out


def clock(raw: bytes, body: bytes) -> Optional[Callable[[int], Optional[float]]]:
    """offset in the body -> seconds since prep began (the kill feed's zero), for any offset inside a frame block;
    None outside the blocks (the late stream). None when the replay has no frame table."""
    table = header_table(raw)
    if not table:
        return None
    blocks = [b for b in frame_blocks(body) if b[1] in table]
    if len(blocks) < 10:
        return None
    offs = [b[0] for b in blocks]

    def t_at(off: int) -> Optional[float]:
        j = bisect.bisect_right(offs, off) - 1
        if j < 0:
            return None
        b, seq, length = blocks[j]
        return table[seq] if off < b + 12 + length else None

    return t_at


def from_file(path: Path | str, body: Optional[bytes] = None) -> Optional[Callable[[int], Optional[float]]]:
    """clock() for a .rec file; reads and decompresses it when `body` isn't given."""
    raw = Path(path).read_bytes()
    if body is None:
        from integration.replay_utility import read_rec
        body = read_rec(Path(path))
    return clock(raw, body)
