"""命令行子命令实现。"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from core import pipeline
from core.config import AppConfig, load_config
from core.errors import (
    CfmError,
    ConfigError,
    CryptoError,
    IntegrityError,
    OperationCancelled,
)
from core.manifest import Manifest
from core.models import PackMode, PackRequest
from core.progress import ProgressEvent


class _ProgressPrinter:
    def __init__(self, stream=None) -> None:
        self.stream = stream or sys.stderr
        self.active = False

    def __call__(self, event: ProgressEvent) -> None:
        if not event.total:
            return
        self.active = True
        name = event.current or ""
        if len(name) > 50:
            name = "..." + name[-47:]
        percent = event.percent
        if event.bytes_total > 0:
            percent = int(
                min(event.bytes_done, event.bytes_total) * 100 / event.bytes_total
            )
        line = f"\r[{event.done}/{event.total}] {percent:3d}% {name}"
        self.stream.write(line.ljust(80))
        self.stream.flush()

    def finish(self) -> None:
        if self.active:
            self.stream.write("\n")
            self.stream.flush()
            self.active = False


def _add_password_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--password", default="", help="主密码（直接写在命令中，会留在命令历史）"
    )
    parser.add_argument(
        "--password-env", default="CFM_PWD", help="未提供 --password 时读取的环境变量名"
    )


def _resolve_password(args: argparse.Namespace) -> str:
    password = _password_from_options(args)
    if not password:
        password = getpass.getpass("主密码: ")
    if not password:
        raise CryptoError("未提供主密码")
    return password


def _password_from_options(args: argparse.Namespace) -> str:
    password = getattr(args, "password", "") or ""
    if not password:
        env_name = getattr(args, "password_env", "CFM_PWD") or "CFM_PWD"
        password = os.environ.get(env_name, "")
    return password


def _parse_tags(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip())


def _config_for(args: argparse.Namespace) -> AppConfig:
    config_path = getattr(args, "config", None)
    return load_config(config_path) if config_path else load_config()


def _resolve_pack_sources(raw_sources: list[str]) -> tuple[Path, tuple[Path, ...], bool]:
    """解析 pack 的源参数，返回 (基准目录, 文件列表, 是否为文件夹模式)。"""
    paths = [Path(item) for item in raw_sources]
    if len(paths) == 1:
        path = paths[0]
        if path.is_dir():
            return path, (), True
        if path.is_file():
            return path.parent, (path.resolve(),), False
        raise ConfigError(f"源路径不存在: {path}")

    missing = [path for path in paths if not path.exists()]
    if missing:
        raise ConfigError(f"源路径不存在: {missing[0]}")
    if all(path.is_file() for path in paths):
        parents = [path.resolve().parent for path in paths]
        try:
            source_dir = Path(os.path.commonpath([str(parent) for parent in parents]))
        except ValueError as exc:
            raise ConfigError("多个文件必须位于同一驱动器") from exc
        return source_dir, tuple(path.resolve() for path in paths), False
    if any(path.is_dir() for path in paths):
        raise ConfigError("不能同时选择多个文件夹；多文件打包请只传文件路径")
    raise ConfigError("源路径类型不支持")


def _print_entries(entries) -> None:
    if not entries:
        print("没有匹配的记录")
        return
    header = (
        f"{'编号':<24} {'归档':<24} {'原文件名':<34} "
        f"{'明文标签':<18} {'状态':<9} {'大小':>12}"
    )
    print(header)
    print("-" * len(header))
    for entry in entries:
        name = entry.original_name
        if len(name) > 32:
            name = name[:29] + "..."
        tags = "|".join(entry.tags)
        if len(tags) > 16:
            tags = tags[:13] + "..."
        print(
            f"{entry.code:<24} {entry.archive_name:<24} {name:<34} "
            f"{tags:<18} {entry.status.value:<9} {entry.size:>12}"
        )


def cmd_pack(args: argparse.Namespace) -> int:
    config = _config_for(args)
    source_dir, source_files, is_folder = _resolve_pack_sources(args.source)
    request = PackRequest(
        source_dir=source_dir,
        output_dir=Path(args.output),
        mode=PackMode(args.mode) if is_folder else PackMode.RECURSIVE,
        source_files=source_files,
        tags=_parse_tags(args.tags),
        password=_resolve_password(args),
        keep_source=config.pack.keep_source and not args.no_keep_source,
        workers=args.workers or config.pack.workers,
        compress_level=config.pack.compress_level,
        encrypt_manifest=config.pack.encrypt_manifest and not args.no_encrypt_manifest,
        batch_id=args.batch_id,
    )
    progress = _ProgressPrinter()
    try:
        result = pipeline.pack(request, config=config, on_progress=progress)
    finally:
        progress.finish()

    print(f"批次: {result.batch_id}")
    print(
        f"成功: {result.succeeded}  失败: {len(result.failed)}  "
        f"跳过(重复): {len(result.skipped)}"
    )
    print(f"耗时: {result.elapsed_seconds:.1f}s")
    print(f"输出目录: {request.output_dir}")
    for entry in result.failed:
        print(f"  失败 {entry.code} {entry.original_rel_path}: {entry.error}", file=sys.stderr)
    return 1 if result.failed else 0


def cmd_resume(args: argparse.Namespace) -> int:
    config = _config_for(args)
    password = _resolve_password(args)
    request = pipeline.load_batch_request(Path(args.catalog), args.batch, password=password)
    progress = _ProgressPrinter()
    try:
        result = pipeline.pack(request, config=config, on_progress=progress)
    finally:
        progress.finish()
    print(f"批次: {result.batch_id}")
    print(f"成功: {result.succeeded}  失败: {len(result.failed)}  跳过: {len(result.skipped)}")
    for entry in result.failed:
        print(f"  失败 {entry.code} {entry.original_rel_path}: {entry.error}", file=sys.stderr)
    return 1 if result.failed else 0


def cmd_list(args: argparse.Namespace) -> int:
    manifest = Manifest.open(
        pipeline.catalog_path(Path(args.catalog)), _resolve_password(args)
    )
    _print_entries(manifest.search(keyword=args.grep or "", tags=tuple(args.tag or ())))
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    manifest = Manifest.open(
        pipeline.catalog_path(Path(args.catalog)), _resolve_password(args)
    )
    _print_entries(manifest.search(keyword=args.keyword, tags=tuple(args.tag or ())))
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    progress = _ProgressPrinter()
    try:
        paths = pipeline.restore(
            Path(args.catalog),
            args.codes,
            Path(args.dest),
            _resolve_password(args),
            on_progress=progress,
        )
    finally:
        progress.finish()
    for path in paths:
        print(path)
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    progress = _ProgressPrinter()
    try:
        report = pipeline.verify_catalog(
            Path(args.catalog),
            _resolve_password(args),
            deep=args.deep,
            on_progress=progress,
        )
    finally:
        progress.finish()
    print(f"共 {report.total} 条，正常 {report.ok} 条")
    for name in report.missing:
        print(f"  缺失: {name}", file=sys.stderr)
    for name in report.corrupted:
        print(f"  损坏: {name}", file=sys.stderr)
    return 0 if report.healthy else 4


def cmd_export(args: argparse.Namespace) -> int:
    path = pipeline.export_csv(
        Path(args.catalog), _resolve_password(args), Path(args.output)
    )
    print(f"已导出: {path}")
    return 0


def cmd_init(args: argparse.Namespace) -> int:
    catalog = Path(args.catalog)
    path = pipeline.catalog_path(catalog)
    if path.exists():
        password = _password_from_options(args)
        if not password and not args.no_encrypt:
            password = _resolve_password(args)
        Manifest.open(path, password or None)
        print(f"清单已存在: {path}")
        return 0
    if args.no_encrypt:
        Manifest.create(encrypt=False).save(path)
    else:
        Manifest.create(_resolve_password(args), encrypt=True).save(path)
    print(f"已创建清单: {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cfm", description="Cloud file manage 命令行")
    sub = parser.add_subparsers(dest="command", required=True)

    pack = sub.add_parser("pack", help="批量压缩加密并生成编号")
    pack.add_argument("source", nargs="+", help="源文件夹，或一个/多个文件路径")
    pack.add_argument("-o", "--output", required=True, help="输出目录（存放归档与清单）")
    pack.add_argument("--tags", default="", help="本次使用的明文标签，逗号分隔，需已在标签库录入")
    pack.add_argument(
        "--mode",
        choices=[mode.value for mode in PackMode],
        default=PackMode.RECURSIVE.value,
        help=(
            "文件夹处理方式：recursive=递归逐个文件打包（默认）；"
            "skip_subdirs=跳过子目录；pack_subdirs=子目录整体打包；"
            "whole=整个文件夹打成一个包"
        ),
    )
    _add_password_options(pack)
    pack.add_argument("--no-keep-source", action="store_true", help="打包成功后删除源文件")
    pack.add_argument("--workers", type=int, default=None)
    pack.add_argument("--batch-id", default="")
    pack.add_argument("--no-encrypt-manifest", action="store_true")
    pack.add_argument("--config", type=Path, default=None, help="配置文件路径")
    pack.set_defaults(func=cmd_pack)

    resume = sub.add_parser("resume", help="继续中断的批次")
    resume.add_argument("catalog", help="输出目录（含 manifest.json）")
    resume.add_argument("--batch", required=True, help="批次 ID")
    _add_password_options(resume)
    resume.add_argument("--config", type=Path, default=None)
    resume.set_defaults(func=cmd_resume)

    list_cmd = sub.add_parser("list", help="列出清单")
    list_cmd.add_argument("catalog")
    list_cmd.add_argument("--tag", action="append", default=[], help="按标签过滤，可重复")
    list_cmd.add_argument("--grep", default="", help="关键词过滤")
    _add_password_options(list_cmd)
    list_cmd.set_defaults(func=cmd_list)

    search = sub.add_parser("search", help="按关键词检索编号")
    search.add_argument("catalog")
    search.add_argument("keyword")
    search.add_argument("--tag", action="append", default=[])
    _add_password_options(search)
    search.set_defaults(func=cmd_search)

    restore = sub.add_parser("restore", help="按编号还原文件")
    restore.add_argument("catalog")
    restore.add_argument("codes", nargs="+", help="编号，如 [Log][Game]1792")
    restore.add_argument("-d", "--dest", required=True, help="还原目标目录")
    _add_password_options(restore)
    restore.set_defaults(func=cmd_restore)

    verify = sub.add_parser("verify", help="校验清单与归档")
    verify.add_argument("catalog")
    verify.add_argument("--deep", action="store_true", help="逐条解压校验 CRC（较慢）")
    _add_password_options(verify)
    verify.set_defaults(func=cmd_verify)

    export = sub.add_parser("export", help="导出明文 CSV 对照表")
    export.add_argument("catalog")
    export.add_argument("-o", "--output", required=True)
    _add_password_options(export)
    export.set_defaults(func=cmd_export)

    init = sub.add_parser("init", help="初始化输出目录与清单")
    init.add_argument("catalog")
    init.add_argument("--no-encrypt", action="store_true", help="创建未加密的 manifest.json")
    _add_password_options(init)
    init.set_defaults(func=cmd_init)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except OperationCancelled as exc:
        print(f"已取消: {exc}", file=sys.stderr)
        return 130
    except CryptoError as exc:
        print(f"密码/密钥错误: {exc}", file=sys.stderr)
        return 3
    except IntegrityError as exc:
        print(f"完整性校验失败: {exc}", file=sys.stderr)
        return 4
    except CfmError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
