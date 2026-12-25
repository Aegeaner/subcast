"""Writing cache files atomically."""

from __future__ import annotations

from pathlib import Path

import pytest

from subcast import storage


def test_a_failed_replace_keeps_the_old_file_and_no_temporary(
    tmp_path: Path,
    monkeypatch,
):
    target = tmp_path / "item.srt"
    target.write_text("old\n", encoding="utf-8")

    def break_replace(source, destination):
        raise OSError("disk full")

    monkeypatch.setattr(storage.os, "replace", break_replace)

    with pytest.raises(OSError):
        storage.write_text(target, "new\n")

    assert target.read_text(encoding="utf-8") == "old\n"
    assert list(tmp_path.iterdir()) == [target]


def test_a_write_leaves_the_complete_file_and_no_temporary(tmp_path: Path):
    target = tmp_path / "item.srt"

    storage.write_text(target, "hello\n")

    assert target.read_text(encoding="utf-8") == "hello\n"
    assert list(tmp_path.iterdir()) == [target]
