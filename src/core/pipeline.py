"""批量打包 / 还原 / 校验的编排层，CLI 与 GUI 的唯一入口。"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from core import idgen, packer, scanner
from core.config import AppConfig, load_config, resolve_tags
from core.errors import (
    CfmError,
    ConfigError,
    CryptoError,
    ManifestError,
    OperationCancelled,
    PackError,
)
from core.manifest import Manifest
from core.models import (
    Entry,
    ItemStatus,
    PackRequest,
    PackResult,
    SourceItem,
    VerifyReport,
)
from core.progress import CancellationToken, ProgressEvent

logger = logging.getLogger(__name__)

MANIFEST_NAME = "manifest.json"
STATE_ROOT = ".cfm"
BATCH_ID_RE = re.compile(r"^[0-9A-Za-z._-]+$")
ProgressCallback = Callable[[ProgressEvent], None] | None


def catalog_path(catalog_dir: Path) -> Path:
    return Path(catalog_dir) / MANIFEST_NAME


def entry_archive_path(catalog_dir: Path, entry: Entry) -> Path:
    """归档路径：合并导入的条目可携带来源目录，否则使用库存目录。"""
    if entry.archive_dir:
        return Path(entry.archive_dir) / entry.archive_name
    return Path(catalog_dir) / entry.archive_name


def state_path(output_dir: Path, batch_id: str) -> Path:
    return Path(output_dir) / STATE_ROOT / "work" / batch_id / "state.json"


def _emit(callback: ProgressCallback, event: ProgressEvent) -> None:
    if callback is None:
        return
    try:
        callback(event)
    except Exception:  # UI 回调异常不应中断任务
        logger.exception("进度回调失败")


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.tmp")
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
    except OSError as exc:
        temp.unlink(missing_ok=True)
        raise ManifestError(f"状态写入失败: {exc}") from exc


def _save_state(
    output_dir: Path, request: PackRequest, batch_id: str, entries: list[Entry]
) -> None:
    _write_json_atomic(
        state_path(output_dir, batch_id),
        {
            "batch_id": batch_id,
            "request": request.to_dict(),
            "entries": [entry.to_dict() for entry in entries],
        },
    )


def load_batch_request(output_dir: Path, batch_id: str, password: str = "") -> PackRequest:
    """从断点状态恢复批次请求（密码不落盘，由调用方提供）。"""
    path = state_path(output_dir, batch_id)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ManifestError(f"找不到批次状态: {batch_id}") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ManifestError(f"批次状态读取失败: {exc}") from exc
    try:
        return PackRequest.from_dict(raw["request"], password=password, batch_id=batch_id)
    except (KeyError, TypeError, ValueError) as exc:
        raise ManifestError(f"批次状态损坏: {exc}") from exc


def _load_batch_entries(output_dir: Path, batch_id: str) -> list[Entry] | None:
    path = state_path(output_dir, batch_id)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [Entry.from_dict(item) for item in raw.get("entries", [])]
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ManifestError(f"批次状态损坏: {exc}") from exc


def _allocate_entries(
    items: Sequence[SourceItem],
    manifest: Manifest,
    request: PackRequest,
    config: AppConfig,
) -> list[Entry]:
    seqs = idgen.allocate(manifest, len(items))
    packed_on = datetime.now().astimezone().date()
    entries: list[Entry] = []
    for item, seq in zip(items, seqs, strict=True):
        wanted = request.tags or idgen.infer_tags(
            item.rel_path, config.dir_tag_map, config.default_tags
        )
        tag_names, aliases = resolve_tags(wanted, config.tag_library)
        idgen.validate_tags(aliases)
        entries.append(
            Entry(
                seq=seq,
                tags=tag_names,
                aliases=aliases,
                archive_name=idgen.build_archive_name(aliases, seq, packed_on),
                original_name=item.path.name,
                original_rel_path=item.rel_posix,
                inner_name=item.path.name,
                size=item.size,
                is_dir=item.is_dir,
            )
        )
    for entry in entries:
        manifest.add(entry)
    return entries


def _unique_dest(dest_dir: Path, name: str) -> Path:
    candidate = dest_dir / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    index = 1
    while True:
        candidate = dest_dir / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
        index += 1


_UNSAFE_FILENAME_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _safe_tag_component(text: str) -> str:
    cleaned = _UNSAFE_FILENAME_RE.sub("_", text).strip().rstrip(".")
    return cleaned or "_"


def _restored_name(entry: Entry) -> str:
    """还原后的名称：明文标签前缀 + 原文件名/目录名。"""
    if not entry.tags:
        return entry.original_name
    prefix = "".join(f"[{_safe_tag_component(tag)}]" for tag in entry.tags)
    return prefix + entry.original_name


def _sync_manifest(manifest: Manifest, batch_entries: Sequence[Entry]) -> None:
    """把本批次的最新条目对象同步进清单，避免恢复时读到旧状态。"""
    by_seq = {entry.seq: entry for entry in batch_entries}
    manifest.entries = [by_seq.get(entry.seq, entry) for entry in manifest.entries]
    existing = {entry.seq for entry in manifest.entries}
    for entry in batch_entries:
        if entry.seq not in existing:
            manifest.entries.append(entry)
            existing.add(entry.seq)


def _remove_state(output_dir: Path, batch_id: str) -> None:
    root = Path(output_dir) / STATE_ROOT / "work" / batch_id
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    work_dir = Path(output_dir) / STATE_ROOT / "work"
    state_root = Path(output_dir) / STATE_ROOT
    for directory in (work_dir, state_root):
        try:
            directory.rmdir()
        except OSError:
            break


def pack(
    request: PackRequest,
    config: AppConfig | None = None,
    cancel: CancellationToken | None = None,
    on_progress: ProgressCallback = None,
) -> PackResult:
    started = time.monotonic()
    config = config or load_config()
    source_dir = Path(request.source_dir).resolve()
    output_dir = Path(request.output_dir).resolve()
    source_files = tuple(Path(path).resolve() for path in request.source_files)

    if source_files:
        missing = [path for path in source_files if not path.is_file()]
        if missing:
            raise ConfigError(f"源文件不存在: {missing[0]}")
    else:
        if not source_dir.is_dir():
            raise ConfigError(f"源目录不存在: {source_dir}")
        if source_dir == output_dir:
            raise ConfigError("输出目录不能与源目录相同")
    if not request.password:
        raise CryptoError("主密码不能为空")

    batch_id = request.batch_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    if not BATCH_ID_RE.match(batch_id):
        raise ConfigError(f"非法批次 ID: {batch_id!r}")

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = catalog_path(output_dir)
    if manifest_file.is_file():
        manifest = Manifest.open(manifest_file, request.password)
    else:
        manifest = Manifest.create(request.password, encrypt=request.encrypt_manifest)
    manifest.merge_tags(config.tag_library)

    batch_entries = _load_batch_entries(output_dir, batch_id)
    resumed = batch_entries is not None
    if resumed:
        known = {entry.seq for entry in manifest.entries}
        for entry in batch_entries or []:
            if entry.seq not in known:
                manifest.add(entry)
        for entry in batch_entries or []:
            if entry.status in (ItemStatus.VERIFIED, ItemStatus.SKIPPED):
                continue
            source = source_dir / Path(entry.original_rel_path)
            if entry.is_dir:
                if not source.is_dir():
                    entry.status = ItemStatus.FAILED
                    entry.error = "源目录不存在"
                elif scanner.directory_size(source, exclude_dirs=[output_dir]) != entry.size:
                    entry.status = ItemStatus.FAILED
                    entry.error = "源目录内容已变化，请重新打包"
            elif not source.is_file():
                entry.status = ItemStatus.FAILED
                entry.error = "源文件不存在"
            elif source.stat().st_size != entry.size:
                entry.status = ItemStatus.FAILED
                entry.error = "源文件大小已变化，请重新打包"
    else:
        try:
            if source_files:
                items = scanner.scan_files(source_files, source_dir)
            else:
                items = scanner.scan_folder(
                    source_dir, request.mode, exclude_dirs=[output_dir]
                )
        except (FileNotFoundError, ValueError, NotADirectoryError) as exc:
            raise ConfigError(str(exc)) from exc
        if not items:
            raise ConfigError("没有可打包的文件")
        batch_entries = _allocate_entries(items, manifest, request, config)

    assert batch_entries is not None
    required = sum(
        entry.size
        for entry in batch_entries
        if entry.status not in (ItemStatus.VERIFIED, ItemStatus.SKIPPED)
    )
    try:
        free = shutil.disk_usage(output_dir).free
    except OSError:
        free = None
    if free is not None and required > free:
        raise ConfigError(
            f"输出目录可用空间不足：需要约 {required // 1024 // 1024} MB，"
            f"可用 {free // 1024 // 1024} MB"
        )
    if not resumed:
        _save_state(output_dir, request, batch_id, batch_entries)

    total = len(batch_entries)
    bytes_total = sum(entry.size for entry in batch_entries)
    done = sum(
        1 for entry in batch_entries
        if entry.status in (ItemStatus.VERIFIED, ItemStatus.SKIPPED, ItemStatus.FAILED)
    )
    bytes_done = sum(
        entry.size for entry in batch_entries
        if entry.status in (ItemStatus.VERIFIED, ItemStatus.SKIPPED, ItemStatus.FAILED)
    )
    _emit(
        on_progress,
        ProgressEvent(
            total=total, done=done, bytes_done=bytes_done, bytes_total=bytes_total
        ),
    )

    pending: list[Entry] = []
    for entry in batch_entries:
        if entry.status in (ItemStatus.PENDING, ItemStatus.PACKED):
            pending.append(entry)
            continue
        if entry.status is not ItemStatus.FAILED:
            continue
        path = source_dir / Path(entry.original_rel_path)
        if entry.is_dir:
            if (
                path.is_dir()
                and scanner.directory_size(path, exclude_dirs=[output_dir]) == entry.size
            ):
                pending.append(entry)
        elif path.is_file() and path.stat().st_size == entry.size:
            pending.append(entry)
    for entry in pending:
        entry.status = ItemStatus.PENDING
        entry.error = ""
    cancelled = False
    processed_since_save = 0
    content_hashes: dict[str, str] = {}
    progress_lock = threading.Lock()
    active_reads: dict[str, int] = {}

    def work(entry: Entry) -> packer.PackOutcome:
        item = SourceItem(
            path=source_dir / Path(entry.original_rel_path),
            rel_path=Path(entry.original_rel_path),
            size=entry.size,
            is_dir=entry.is_dir,
        )
        archive = output_dir / entry.archive_name
        last_error: Exception | None = None
        throttle = {"last": 0.0}

        def report_bytes(count: int) -> None:
            with progress_lock:
                active_reads[entry.seq] = count
                in_flight = sum(active_reads.values())
            now = time.monotonic()
            if now - throttle["last"] < 0.1:
                return
            throttle["last"] = now
            _emit(
                on_progress,
                ProgressEvent(
                    total=total,
                    done=done,
                    current=entry.original_rel_path,
                    bytes_done=min(bytes_total, bytes_done + in_flight),
                    bytes_total=bytes_total,
                ),
            )

        for _ in range(2):
            if cancel is not None and cancel.cancelled:
                raise OperationCancelled("用户已取消")
            with progress_lock:
                active_reads[entry.seq] = 0
            try:
                outcome = packer.pack_one(
                    item,
                    archive,
                    request.password,
                    compress_level=request.compress_level,
                    chunk_size=config.pack.chunk_size,
                    cancel=cancel,
                    on_bytes=report_bytes,
                    exclude_dirs=(output_dir,),
                )
                packer.verify_archive(archive, request.password, deep=False, digest=False)
                return outcome
            except OperationCancelled:
                raise
            except Exception as exc:  # 单文件失败重试一次
                last_error = exc
        raise PackError(str(last_error or "未知错误"))

    if pending:
        workers = max(1, min(16, request.workers or config.pack.workers))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {executor.submit(work, entry): entry for entry in pending}
            for future in as_completed(futures):
                entry = futures[future]
                try:
                    outcome = future.result()
                except OperationCancelled:
                    entry.status = ItemStatus.PENDING
                    cancelled = True
                    with progress_lock:
                        active_reads.clear()
                    for other in futures:
                        other.cancel()
                    break
                except CfmError as exc:
                    entry.status = ItemStatus.FAILED
                    entry.error = str(exc)
                except Exception as exc:  # 兜底，避免线程异常外泄
                    entry.status = ItemStatus.FAILED
                    entry.error = str(exc)
                else:
                    duplicate_of = content_hashes.get(outcome.source_sha256)
                    if duplicate_of is not None and duplicate_of != entry.seq:
                        (output_dir / entry.archive_name).unlink(missing_ok=True)
                        entry.status = ItemStatus.SKIPPED
                        entry.duplicate_of = duplicate_of
                        entry.archive_size = 0
                        entry.sha256 = ""
                    else:
                        content_hashes[outcome.source_sha256] = entry.seq
                        entry.status = ItemStatus.VERIFIED
                        entry.archive_size = outcome.archive_size
                        entry.sha256 = outcome.sha256
                        entry.packed_at = datetime.now().astimezone()
                        entry.error = ""

                with progress_lock:
                    active_reads.pop(entry.seq, None)

                done += 1
                bytes_done += entry.size
                processed_since_save += 1
                _emit(
                    on_progress,
                    ProgressEvent(
                        total=total,
                        done=done,
                        current=entry.original_rel_path,
                        bytes_done=bytes_done,
                        bytes_total=bytes_total,
                    ),
                )
                if processed_since_save >= 10:
                    _save_state(output_dir, request, batch_id, batch_entries)
                    processed_since_save = 0

    if cancelled:
        _save_state(output_dir, request, batch_id, batch_entries)
        raise OperationCancelled("打包已取消，可使用 resume 继续")

    _sync_manifest(manifest, batch_entries)
    manifest.save(manifest_file)

    if not request.keep_source:
        for entry in batch_entries:
            if entry.status is not ItemStatus.VERIFIED:
                continue
            source = source_dir / Path(entry.original_rel_path)
            try:
                if entry.is_dir:
                    if output_dir == source or output_dir.is_relative_to(source):
                        logger.warning(
                            "输出目录位于待删除的源目录内，跳过删除 %s",
                            entry.original_rel_path,
                        )
                        continue
                    shutil.rmtree(source)
                else:
                    source.unlink()
            except OSError as exc:
                logger.warning("删除源文件失败 %s: %s", entry.original_rel_path, exc)

    failed = [entry for entry in batch_entries if entry.status is ItemStatus.FAILED]
    skipped = [entry for entry in batch_entries if entry.status is ItemStatus.SKIPPED]
    if not failed:
        _remove_state(output_dir, batch_id)
    else:
        _save_state(output_dir, request, batch_id, batch_entries)

    return PackResult(
        batch_id=batch_id,
        entries=list(batch_entries),
        failed=failed,
        skipped=skipped,
        elapsed_seconds=time.monotonic() - started,
    )


def restore(
    catalog_dir: Path,
    codes: Sequence[str],
    dest_dir: Path,
    password: str,
    cancel: CancellationToken | None = None,
    on_progress: ProgressCallback = None,
) -> list[Path]:
    catalog_dir = Path(catalog_dir).resolve()
    dest_dir = Path(dest_dir).resolve()
    manifest = Manifest.open(catalog_path(catalog_dir), password)
    dest_dir.mkdir(parents=True, exist_ok=True)

    restored: list[Path] = []
    total = len(codes)
    bytes_done = 0
    bytes_total = sum(
        entry.size for entry in (manifest.find_by_code(code) for code in codes) if entry
    )
    for index, code in enumerate(codes, start=1):
        if cancel is not None and cancel.cancelled:
            raise OperationCancelled("还原已取消")
        entry = manifest.find_by_code(code)
        if entry is None:
            raise ManifestError(f"编号不存在: {code}")
        archive = entry_archive_path(catalog_dir, entry)
        if not archive.is_file():
            raise PackError(f"归档不存在: {entry.archive_name}")
        if entry.sha256:
            actual = packer.sha256_file(archive)
            if actual != entry.sha256:
                raise PackError(f"归档 SHA256 不一致，可能已损坏: {entry.archive_name}")

        target = _unique_dest(dest_dir, _restored_name(entry))
        restored.append(
            packer.unpack_one(
                archive, password, target, as_dir=entry.is_dir
            )
        )
        bytes_done += entry.size
        _emit(
            on_progress,
            ProgressEvent(
                total=total,
                done=index,
                current=entry.original_name,
                bytes_done=bytes_done,
                bytes_total=bytes_total,
                stage="restoring",
            ),
        )
    return restored


def verify_catalog(
    catalog_dir: Path,
    password: str,
    deep: bool = False,
    on_progress: ProgressCallback = None,
) -> VerifyReport:
    catalog_dir = Path(catalog_dir).resolve()
    manifest = Manifest.open(catalog_path(catalog_dir), password)
    report = VerifyReport(total=len(manifest.entries))
    for index, entry in enumerate(manifest.entries, start=1):
        archive = entry_archive_path(catalog_dir, entry)
        if entry.status is ItemStatus.SKIPPED:
            report.ok += 1
        elif not archive.is_file():
            report.missing.append(entry.archive_name)
        else:
            try:
                actual = packer.verify_archive(archive, password, deep=deep)
                if entry.sha256 and actual != entry.sha256:
                    report.corrupted.append(entry.archive_name)
                else:
                    report.ok += 1
            except CfmError:
                report.corrupted.append(entry.archive_name)
        _emit(
            on_progress,
            ProgressEvent(
                total=report.total,
                done=index,
                current=entry.archive_name,
                stage="verifying",
            ),
        )
    return report


def export_csv(catalog_dir: Path, password: str, dest: Path) -> Path:
    catalog_dir = Path(catalog_dir).resolve()
    manifest = Manifest.open(catalog_path(catalog_dir), password)
    dest = Path(dest)
    manifest.export_csv(dest)
    return dest
