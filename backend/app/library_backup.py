"""Portable file backups for an offline FateLoom uploads directory."""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
import zlib
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile


_FORMAT = 'fateloom-library'
_VERSION = 1
_MANIFEST = 'manifest.json'
_ROOTS = {'novel_projects', 'novel_chapters', 'local_graphs', 'task_states'}
_PRIVATE = re.compile(
    r'^(settings|auth|secrets?|cache|tmp|temp)([.-]|$)'
    r'|(^|[._-])(configs?|credentials?|tokens?|logs?|id_rsa|id_ed25519)([.-]|$)'
    r'|(^|[._-])(api|secret|private)[_-]?keys?([.-]|$)'
    r'|\.(env|db|sqlite3?|log)([.-]|$)'
    r'|\.(ini|cfg|conf|toml|ya?ml|pem|key|pfx|p12|bak|sw[op]|lock|part|pyc|tmp|jsonl)$'
)


def _excluded(part: str) -> bool:
    return (part.startswith(('.', '~')) or part.endswith('~')
            or part.casefold() in {'__pycache__', 'thumbs.db', 'desktop.ini'}
            or bool(_PRIVATE.search(part.casefold())))


def _checked_stat(path: Path):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f'不能使用符号链接或目录联接 {path}')
    return info


def _check_parents(path: Path):
    for parent in reversed(path.absolute().parents):
        _checked_stat(parent)


def _new_path(path: Path):
    _check_parents(path)
    if os.path.lexists(path):
        raise FileExistsError(f'目标已存在 {path}')


def _publish(staging: Path, destination: Path):
    # POSIX rename can silently replace an existing empty directory. Use the OS
    # exclusive rename where available, including for archives on FAT volumes.
    _new_path(destination)
    if sys.platform in ('linux', 'darwin'):
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        src, dst = os.fsencode(staging), os.fsencode(destination)
        if sys.platform == 'linux':
            result = libc.renameat2(-100, src, -100, dst, 1)  # AT_FDCWD, RENAME_NOREPLACE
        else:
            result = libc.renamex_np(src, dst, 4)  # RENAME_EXCL
        if result:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error), destination)
    else:
        staging.rename(destination)  # Windows refuses an existing destination.


def _stamp(info):
    # Windows Python 3.12+ may report creation time for lstat().st_ctime
    # and change time for fstat().st_ctime after an atomic rename.
    stamp = info.st_ctime_ns
    if sys.platform == 'win32':
        stamp = getattr(info, 'st_birthtime_ns', stamp)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, stamp


@contextmanager
def _read_unchanged(path: Path, expected):
    def check(info):
        if _stamp(info) != expected:
            raise ValueError(f'读取时文件发生变化 {path}')

    try:
        check(_checked_stat(path))
    except FileNotFoundError as exc:
        raise ValueError(f'读取时文件发生变化 {path}') from exc
    with path.open('rb') as file:
        opened = os.fstat(file.fileno())
        check(opened)
        yield file
        finished = os.fstat(file.fileno())
        check(finished)
        if finished.st_ctime_ns != opened.st_ctime_ns:
            raise ValueError(f'读取时文件发生变化 {path}')
    check(_checked_stat(path))


def _files(folder: Path, *, root=False):
    for path in sorted(folder.iterdir()):
        if (root and path.name not in _ROOTS) or _excluded(path.name):
            continue
        info = _checked_stat(path)
        if stat.S_ISDIR(info.st_mode):
            yield from _files(path)
        elif stat.S_ISREG(info.st_mode) and not root:
            yield path, _stamp(info)
        else:
            raise ValueError(f'不支持的文件类型 {path}')


def _snapshot(uploads: Path) -> dict:
    _checked_stat(uploads)
    return {p.relative_to(uploads).as_posix(): stamp for p, stamp in _files(uploads, root=True)}


def _transfer(source, target, name: str = '') -> dict:
    # Only structured JSON requires buffering, never raw uploaded materials.
    raw = name.startswith('novel_projects/') and 'files' in name.split('/')[2:-1]
    metadata = bytearray() if name.endswith('.json') and not raw else None
    digest = hashlib.sha256()
    size = 0
    while block := source.read(1024 * 1024):
        if metadata is not None:
            metadata.extend(block)
        digest.update(block)
        size += len(block)
        if target is not None:
            target.write(block)
    if metadata is not None:
        _validate_json(name, metadata)
    return {'size': size, 'sha256': digest.hexdigest()}


def create_backup(uploads: Path, archive: Path) -> dict:
    """Archive an offline uploads tree or materialized SQL export, returning its manifest."""
    _check_parents(uploads)
    if not stat.S_ISDIR(_checked_stat(uploads).st_mode):
        raise NotADirectoryError(uploads)
    _new_path(archive)
    if archive.resolve().is_relative_to(uploads.resolve()):
        raise ValueError('备份文件必须放在 uploads 目录外')
    manifest = {'format': _FORMAT, 'version': _VERSION, 'files': {}}
    before = _snapshot(uploads)
    _check_names(before)
    with TemporaryDirectory(dir=archive.parent) as temp:
        pending = Path(temp) / 'backup.zip'
        with ZipFile(pending, 'x', compression=ZIP_DEFLATED) as z:
            for name, stamp in before.items():
                with (_read_unchanged(uploads / name, stamp) as source,
                      z.open(name, 'w', force_zip64=True) as target):
                    manifest['files'][name] = _transfer(source, target)
            z.writestr(_MANIFEST, json.dumps(manifest, ensure_ascii=False))
        if os.name == 'posix':
            pending.chmod(0o600)
        if verify_backup(pending) != manifest:
            raise ValueError('校验时备份发生变化')
        # Check content again even on filesystems with coarse or reset timestamps.
        for name, stamp in before.items():
            with _read_unchanged(uploads / name, stamp) as source:
                if _transfer(source, None) != manifest['files'][name]:
                    raise ValueError(f'备份时文件发生变化 {name}')
        if before != _snapshot(uploads):
            raise ValueError('备份时源目录发生变化')
        _publish(pending, archive)
    return manifest


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('重复字段')
    return obj


def _invalid_number(value):
    raise ValueError('JSON 数值无效')


def _load_json(data: bytes | bytearray, name: str):
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=_unique_object,
                          parse_constant=_invalid_number)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f'JSON 无效 {name}') from exc


def _validate_json(name: str, data: bytearray):
    obj = _load_json(data, name)
    match name.split('/'):
        case ['novel_projects', pid, 'novel_project.json']:
            valid = isinstance(obj, dict) and obj.get('project_id') == pid
        case ['novel_chapters', cid, 'chapter.json']:
            valid = (isinstance(obj, dict) and obj.get('chapter_id') == cid
                     and isinstance(obj.get('project_id'), str) and _portable(obj['project_id'])
                     and isinstance(obj.get('draft_text', ''), str))
        case ['novel_projects', _, 'memory', 'longform', 'timeline_db.json']:
            valid = isinstance(obj, list)
        case _:
            return
    if not valid:
        raise ValueError(f'JSON 内容与文件不符 {name}')


def _portable(part: str) -> bool:
    # Apply Windows path restrictions on every host, including device names with suffixes.
    device = part.partition('.')[0].rstrip().upper()
    return (bool(part) and not part.endswith((' ', '.'))
            and not re.search(r'[\x00-\x1f<>:"/\\|?*]', part)
            and not re.fullmatch(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]', device))


def _check_names(names):
    # A file must never shadow a directory. Check the spelling of shared parents too.
    seen = {}
    for name in names:
        parts = name.split('/')
        if len(parts) < 2 or parts[0] not in _ROOTS:
            raise ValueError(f'备份路径不合法 {name!r}')
        for index, part in enumerate(parts, 1):
            if not _portable(part) or _excluded(part):
                raise ValueError(f'备份路径不合法 {name!r}')
            path = '/'.join(parts[:index])
            key = unicodedata.normalize('NFC', path.casefold())
            item = (path, index == len(parts))
            if seen.setdefault(key, item) != item:
                raise ValueError(f'备份路径冲突 {name!r}')


def _read_manifest(z: ZipFile) -> dict:
    names = z.namelist()
    if len(names) != len(set(names)):
        raise ValueError('ZIP 中有重名文件')
    unsafe_attrs = stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY
    for info in z.infolist():
        if (info.filename != info.orig_filename or info.is_dir()
                or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
                or info.external_attr & unsafe_attrs
                or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or info.flag_bits & 1):
            raise ValueError(f'不支持的 ZIP 条目 {info.filename!r}')
    if _MANIFEST not in names:
        raise ValueError('缺少备份清单')
    manifest = _load_json(z.read(_MANIFEST), _MANIFEST)
    if (not isinstance(manifest, dict) or manifest.get('format') != _FORMAT
            or type(manifest.get('version')) is not int or manifest['version'] != _VERSION
            or not isinstance(manifest.get('files'), dict)):
        raise ValueError('备份格式或版本不受支持')
    files = manifest['files']
    if set(names) != {_MANIFEST, *files} or _MANIFEST in files:
        raise ValueError('文件与清单不符')
    _check_names(files)
    for name, record in files.items():
        if (not isinstance(record, dict) or type(record.get('size')) is not int
                or record['size'] != z.getinfo(name).file_size):
            raise ValueError(f'文件大小与清单不符 {name}')
    return manifest


def _read_backup(archive: Path, directory: Path | None) -> dict:
    _check_parents(archive)
    info = _checked_stat(archive)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f'需要普通 ZIP 文件 {archive}')
    try:
        with _read_unchanged(archive, _stamp(info)) as file, ZipFile(file) as z:
            manifest = _read_manifest(z)
            for name, expected in manifest['files'].items():
                output = nullcontext()
                if directory is not None:
                    path = directory / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    output = path.open('xb')
                with output as target, z.open(name) as source:
                    if _transfer(source, target, name) != expected:
                        raise ValueError(f'文件校验失败 {name}')
            return manifest
    except (BadZipFile, EOFError, zlib.error, RuntimeError) as exc:
        raise ValueError('ZIP 损坏或不受支持') from exc


def verify_backup(archive: Path) -> dict:
    """Return the verified manifest or raise ValueError for invalid backup data."""
    return _read_backup(archive, None)


def restore_backup(archive: Path, destination: Path) -> dict:
    """Publish a verified new uploads directory, without merging with an existing one."""
    _new_path(destination)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staging = Path(temp) / 'uploads'
        staging.mkdir(mode=0o700)
        manifest = _read_backup(archive, staging)
        _publish(staging, destination)
    return manifest


def main(argv=None) -> int:
    sql_hint = 'SQL 数据请使用 python library.py backup <new.zip>'
    parser = argparse.ArgumentParser(description=f'仅供旧版文件库离线使用，请先退出 FateLoom。{sql_hint}')
    commands = parser.add_subparsers(dest='command', required=True)
    create = commands.add_parser('create', help='从旧版 uploads 目录创建新备份')
    create.add_argument('uploads', type=Path)
    create.add_argument('archive', type=Path)
    verify = commands.add_parser('verify', help='只读校验备份')
    verify.add_argument('archive', type=Path)
    restore = commands.add_parser('restore', help='恢复到新的 uploads 目录')
    restore.add_argument('archive', type=Path)
    restore.add_argument('destination', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'create':
            _check_parents(args.uploads)
            _checked_stat(args.uploads)
            if any(os.path.lexists(args.uploads / item) for item in ('fateloom.sqlite3', '.fateloom-library')):
                raise ValueError(f'检测到数据库书库，停止文件备份。{sql_hint}')
            manifest = create_backup(args.uploads, args.archive)
        elif args.command == 'verify':
            manifest = verify_backup(args.archive)
        else:
            manifest = restore_backup(args.archive, args.destination)
    except (OSError, ValueError) as exc:
        parser.exit(1, f'失败：{exc}\n')
    print(f"完成，已校验 {len(manifest['files'])} 个文件。")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
