from __future__ import annotations

from pathlib import Path

import pytest

from core import pipeline
from core.config import AppConfig
from core.errors import CryptoError
from core.manifest import Manifest
from core.models import ItemStatus, PackRequest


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
    assert manifest.entries[0].code.startswith("[Log][Gam]")
    assert all(entry.archive_name.endswith(".zip") for entry in manifest.entries)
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
    assert paths[0].name == "MVP集锦.mp4"
    assert paths[0].read_bytes() == originals[target.original_rel_path]

    # 同名文件不覆盖，自动加 (1)
    again = pipeline.restore(request.output_dir, [target.code], restore_dir, password)
    assert again[0].name == "MVP集锦 (1).mp4"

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


def test_plaintext_manifest(
    request_factory, tmp_path: Path, app_config: AppConfig
) -> None:
    request = request_factory(encrypt_manifest=False)
    result = pipeline.pack(request, app_config)
    assert result.succeeded == 3
    data = (request.output_dir / "manifest.json").read_text(encoding="utf-8")
    assert '"encrypted": false' in data
