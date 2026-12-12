from __future__ import annotations

import re
from pathlib import Path

import pytest

from core import pipeline
from core.config import AppConfig
from core.errors import CryptoError
from core.manifest import Manifest
from core.models import ItemStatus, PackMode, PackRequest


@pytest.fixture
def request_factory(tmp_path: Path, source_tree: Path, password: str):
    output = tmp_path / "output"

    def make(**kwargs) -> PackRequest:
        params = dict(
            source_dir=source_tree,
            output_dir=output,
            tags=("Log", "Game"),
            password=password,
            keep_source=False,
            workers=2,
        )
        params.update(kwargs)
        return PackRequest(**params)

    return make


def test_pack_restore_roundtrip(
    request_factory, source_tree: Path, tmp_path: Path, password: str, app_config: AppConfig
) -> None:
    originals = {
        path.relative_to(source_tree).as_posix(): path.read_bytes()
        for path in source_tree.rglob("*")
        if path.is_file()
    }
    request = request_factory()
    result = pipeline.pack(request, app_config)

    assert result.failed == []
    assert len(result.entries) == len(originals) == 3
    assert all(entry.status is ItemStatus.VERIFIED for entry in result.entries)
    assert all((request.output_dir / entry.archive_name).is_file() for entry in result.entries)

    manifest_file = request.output_dir / "manifest.json"
    manifest = Manifest.open(manifest_file, password)
    assert len(manifest.entries) == 3
    assert all(re.fullmatch(r"[a-z0-9]{6}", entry.seq) for entry in manifest.entries)
    assert len({entry.seq for entry in manifest.entries}) == 3
    assert manifest.entries[0].code.startswith("[Log][Gam]")
    assert all(entry.archive_name.endswith(".7z") for entry in manifest.entries)
    assert all(re.search(r"_\d{8}\.7z$", entry.archive_name) for entry in manifest.entries)
    assert all(entry.inner_name == entry.original_name for entry in manifest.entries)
    assert any(tag.name == "Game" and tag.alias == "Gam" for tag in manifest.tag_defs)
    with pytest.raises(CryptoError):
        Manifest.open(manifest_file, "wrong-password")

    # keep_source=False：源文件已删除
    assert not any(path.is_file() for path in source_tree.rglob("*"))

    target = next(e for e in manifest.entries if e.original_name == "MVP集锦.mp4")
    restore_dir = tmp_path / "restore"
    paths = pipeline.restore(request.output_dir, [target.code], restore_dir, password)
    assert len(paths) == 1
    assert paths[0].name == "[Log][Game]MVP集锦.mp4"
    assert paths[0].read_bytes() == originals[target.original_rel_path]

    # 同名文件不覆盖，自动加 (1)
    again = pipeline.restore(request.output_dir, [target.code], restore_dir, password)
    assert again[0].name == "[Log][Game]MVP集锦 (1).mp4"

    report = pipeline.verify_catalog(request.output_dir, password, deep=True)
    assert report.healthy
    assert report.ok == 3
    assert not (request.output_dir / ".cfm").exists()

    csv_path = tmp_path / "导出.csv"
    pipeline.export_csv(request.output_dir, password, csv_path)
    text = csv_path.read_text(encoding="utf-8-sig")
    assert target.code in text
    assert "MVP集锦.mp4" in text
    assert "Game,Gam" in text


def test_pack_emits_byte_progress(
    request_factory, app_config: AppConfig
) -> None:
    events = []
    result = pipeline.pack(request_factory(), app_config, on_progress=events.append)

    assert result.failed == []
    assert events
    assert events[0].bytes_total > 0
    assert any(0 < event.bytes_done <= event.bytes_total for event in events)
    assert events[-1].done == events[-1].total
    assert events[-1].bytes_done == events[-1].bytes_total


def test_plaintext_manifest(
    request_factory, tmp_path: Path, app_config: AppConfig
) -> None:
    request = request_factory(encrypt_manifest=False)
    result = pipeline.pack(request, app_config)
    assert result.succeeded == 3
    data = (request.output_dir / "manifest.json").read_text(encoding="utf-8")
    assert '"encrypted": false' in data


def test_pack_subdirs_and_restore(
    request_factory, source_tree: Path, tmp_path: Path, password: str, app_config: AppConfig
) -> None:
    originals = {
        path.relative_to(source_tree).as_posix(): path.read_bytes()
        for path in source_tree.rglob("*")
        if path.is_file()
    }
    result = pipeline.pack(request_factory(mode=PackMode.PACK_SUBDIRS), app_config)
    assert not result.failed
    assert sorted(entry.original_name for entry in result.entries) == [
        "readme.txt",
        "日志",
        "资料",
    ]
    directories = {
        entry.original_name: entry for entry in result.entries if entry.is_dir
    }
    assert set(directories) == {"日志", "资料"}

    restore_dir = tmp_path / "restore_dirs"
    paths = pipeline.restore(
        request_factory(mode=PackMode.PACK_SUBDIRS).output_dir,
        [directories["日志"].code, directories["资料"].code],
        restore_dir,
        password,
    )
    assert (paths[0] / "游戏" / "MVP集锦.mp4").read_bytes() == originals[
        "日志/游戏/MVP集锦.mp4"
    ]
    assert (paths[1] / "说明.md").read_bytes() == originals["资料/说明.md"]
    assert paths[0].name == "[Log][Game]日志"
    assert paths[1].name == "[Log][Game]资料"


def test_whole_folder_pack_and_restore(
    request_factory, source_tree: Path, tmp_path: Path, password: str, app_config: AppConfig
) -> None:
    originals = {
        path.relative_to(source_tree).as_posix(): path.read_bytes()
        for path in source_tree.rglob("*")
        if path.is_file()
    }
    request = request_factory(mode=PackMode.WHOLE)
    result = pipeline.pack(request, app_config)
    assert not result.failed
    assert len(result.entries) == 1
    entry = result.entries[0]
    assert entry.is_dir and entry.original_name == "source"

    restored = pipeline.restore(
        request.output_dir, [entry.code], tmp_path / "restore_whole", password
    )[0]
    assert restored.name == "[Log][Game]source"
    for rel_path, content in originals.items():
        assert (restored / rel_path).read_bytes() == content
