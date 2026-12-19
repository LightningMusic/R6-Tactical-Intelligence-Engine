from datetime import datetime

import pytest

from scripts.backup_findings import backup


def test_copies_once_and_skips_when_unchanged(tmp_path):
    src = tmp_path / "RESEARCH_FINDINGS.md"
    src.write_text("one", encoding="utf-8")
    dest = tmp_path / "archive" / "research_findings"
    dest.parent.mkdir()
    first = backup(src, dest, datetime(2026, 12, 18, 21, 0, 0))
    assert first.name == "RESEARCH_FINDINGS_2026-12-18_210000.md"
    assert (dest / "RESEARCH_FINDINGS_latest.md").read_text(encoding="utf-8") == "one"
    assert backup(src, dest, datetime(2026, 12, 18, 21, 5, 0)) is None
    src.write_text("two", encoding="utf-8")
    second = backup(src, dest, datetime(2026, 12, 18, 21, 10, 0))
    assert second.read_text(encoding="utf-8") == "two"
    assert first.exists()                       # old copies are kept
    assert (dest / "RESEARCH_FINDINGS_latest.md").read_text(encoding="utf-8") == "two"


def test_refuses_without_the_archive_drive(tmp_path):
    src = tmp_path / "RESEARCH_FINDINGS.md"
    src.write_text("x", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        backup(src, tmp_path / "missing" / "research_findings")
