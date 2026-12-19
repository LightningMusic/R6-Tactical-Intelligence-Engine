"""Back up docs/RESEARCH_FINDINGS.md to the archive drive, one dated copy per change.

    py -3.12 scripts/backup_findings.py [--dest D:\\R6_Archive\\research_findings]

Writes RESEARCH_FINDINGS_<date>_<time>.md and RESEARCH_FINDINGS_latest.md. Does nothing when the file is unchanged since
the last copy. Old copies are never deleted.
"""
from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from datetime import datetime
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "docs" / "RESEARCH_FINDINGS.md"
DEST = Path(r"D:\R6_Archive\research_findings")


def backup(src: Path = SRC, dest: Path = DEST, now: datetime | None = None) -> Path | None:
    """The dated copy written, or None when nothing changed."""
    if not src.exists():
        raise FileNotFoundError(src)
    if not dest.parent.exists():
        raise FileNotFoundError(f"archive drive not found: {dest.parent}")
    dest.mkdir(exist_ok=True)
    latest = dest / "RESEARCH_FINDINGS_latest.md"
    if latest.exists() and filecmp.cmp(src, latest, shallow=False):
        return None
    stamp = (now or datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    dated = dest / f"RESEARCH_FINDINGS_{stamp}.md"
    shutil.copy2(src, dated)
    shutil.copy2(src, latest)
    return dated


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dest", type=Path, default=DEST)
    args = ap.parse_args()
    try:
        out = backup(dest=args.dest)
    except FileNotFoundError as e:
        print(f"not backed up: {e}", file=sys.stderr)
        return 1
    print(f"backed up to {out}" if out else "unchanged since the last backup")
    return 0


if __name__ == "__main__":
    sys.exit(main())
