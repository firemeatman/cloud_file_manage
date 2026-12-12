from __future__ import annotations

import re
from datetime import date
from pathlib import Path

import pytest

from core import idgen
from core.errors import CodeError


class _Entry:
    def __init__(self, seq: str) -> None:
        self.seq = seq


class _Manifest:
    def __init__(self, seqs: list[str] | None = None) -> None:
        self.entries = [_Entry(seq) for seq in seqs or []]


def test_format_and_parse_roundtrip() -> None:
    code = idgen.format_code(("Log", "Gam"), "a1b2c3")
    assert code == "[Log][Gam]a1b2c3"
    assert idgen.parse_code(code) == (("Log", "Gam"), "a1b2c3")

    legacy = idgen.format_code(("Log", "Gam"), 1792)
    assert legacy == "[Log][Gam]1792"
    assert idgen.parse_code(legacy) == (("Log", "Gam"), "1792")


@pytest.mark.parametrize(
    "code",
    [
        "",
        "1792",
        "[Log]",
        "[Log]abc",
        "[Log]0",
        "[]1",
        "[a b]1",
        "[Log]ABCDEF",
        "[Log]a3f9k",
        "[Log]a3f9k2x",
    ],
)
def test_parse_invalid(code: str) -> None:
    with pytest.raises(CodeError):
        idgen.parse_code(code)


def test_validate_tags() -> None:
    idgen.validate_tags(("Log", "游戏", "A_1"))
    with pytest.raises(CodeError):
        idgen.validate_tags(("bad tag",))
    with pytest.raises(CodeError):
        idgen.validate_tags(("x" * 13,))


def test_allocate() -> None:
    manifest = _Manifest(["100", "a1b2c3"])
    ids = idgen.allocate(manifest, 50)
    assert len(ids) == 50
    assert len(set(ids)) == 50
    assert all(re.fullmatch(r"[a-z0-9]{6}", value) for value in ids)
    assert "100" not in ids
    assert "a1b2c3" not in ids


def test_infer_tags_prefers_longest_prefix() -> None:
    mapping = {
        "日志": ("Log",),
        "日志/游戏": ("Log", "Game"),
    }
    assert idgen.infer_tags(Path("日志/游戏/a.mp4"), mapping, ("Misc",)) == ("Log", "Game")
    assert idgen.infer_tags(Path("日志/b.txt"), mapping, ("Misc",)) == ("Log",)
    assert idgen.infer_tags(Path("其它/c.txt"), mapping, ("Misc",)) == ("Misc",)


def test_build_archive_name() -> None:
    packed_on = date(2026, 12, 5)
    assert (
        idgen.build_archive_name(("Gam",), "a3f9k2", packed_on)
        == "[Gam]a3f9k2_20261205.7z"
    )
    assert (
        idgen.build_archive_name(("Gam",), 1437, packed_on)
        == "[Gam]1437_20261205.7z"
    )
    with pytest.raises(CodeError):
        idgen.build_archive_name(("Gam",), "0", packed_on)
