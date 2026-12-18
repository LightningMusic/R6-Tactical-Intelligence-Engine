"""
The plain header at the start of a round's .rec file, read without r6-dissect.

A chunked .rec starts with the word "dissect", two runs of seven zero bytes, and then key/value strings, each written
as [length byte][seven zero bytes][the bytes], up to "teamscore1". That is the same walk r6-dissect's readHeaderMagic
and readHeader do (dissect/header.go). Reading it takes milliseconds, where running r6-dissect over a round takes
seconds, so a job that only needs the header (when a round was played) reads it here.

"datetime" is the recording PC's LOCAL clock when the round's recording started, a moment before the first prep tick
(analysis/comms_timeline.py). The importer stores it as "YYYY-MM-DDTHH:MM:SSZ"; that "Z" is not UTC (see
analysis/timeline_aligner.py), and round_timestamp() gives it in the same form so both can be compared.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

_SEP = b"\x00" * 7
_READ = 256 * 1024                      # the header is a few KB; the rest of the file is the round itself
_STAMP = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})$")


def read_header(path: Path | str) -> Optional[dict[str, str]]:
    """{key: value} from a round's header, or None when the file doesn't start with one."""
    with open(path, "rb") as f:
        b = f.read(_READ)
    i = b.find(b"dissect")
    if i < 0:
        return None
    i += len("dissect")
    zeros = runs = 0
    try:
        while runs != 2:                                    # the two runs of seven zeros readHeaderMagic skips
            if b[i] == 0:
                if zeros != 6:
                    zeros += 1
                else:
                    zeros, runs = 0, runs + 1
            elif zeros:
                zeros = 0
            i += 1
        out: dict[str, str] = {}
        while True:
            pair = []
            for _ in range(2):
                n = b[i]
                if b[i + 1:i + 8] != _SEP or i + 8 + n > len(b):
                    return out or None
                pair.append(b[i + 8:i + 8 + n].decode("utf-8", "replace"))
                i += 8 + n
            out[pair[0]] = pair[1]
            if pair[0] == "teamscore1":
                return out
    except IndexError:
        return None


def round_timestamp(path: Path | str) -> Optional[str]:
    """When the round started, in the form the importer stores ("2026-12-16T22:28:41Z", local time); None if unknown."""
    try:
        head = read_header(path)
    except OSError:
        return None
    m = _STAMP.match((head or {}).get("datetime", ""))
    return None if not m else "{}-{}-{}T{}:{}:{}Z".format(*m.groups())
