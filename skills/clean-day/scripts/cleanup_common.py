"""Shared, standard-library-only validation for the cleanup utilities."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import unicodedata
from pathlib import Path, PurePosixPath

PROTECTED = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', '_cleanup-bags'}
BAGS = {'merge', 'archive', 'trash'}
JSON_MAX_BYTES = 8 * 1024 * 1024


class Invalid(ValueError):
    """Invalid input or unsafe operation; CLI exit 1."""


class Conflict(Invalid):
    """An existing path or another execution prevents the operation; CLI exit 2."""


def is_link(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400))


def denied(part: str, *, hidden: bool = True) -> bool:
    """Names never scanned or moved. Inside a target, every dot-prefixed name is excluded too."""
    normalized = part.rstrip(' .').casefold()
    if normalized in PROTECTED or normalized.startswith('.env'):
        return True
    return hidden and normalized.startswith('.')


def relative(value: str, *, protected: bool = True, hidden: bool = True) -> str:
    if not isinstance(value, str) or not value or '\\' in value:
        raise Invalid(f'Invalid relative path: {value!r}')
    if any(ord(c) < 32 for c in value):
        raise Invalid('Control characters are not supported in paths')
    p = PurePosixPath(value)
    if p.is_absolute() or any(x in {'', '.', '..'} for x in value.split('/')):
        raise Invalid(f'Path must be a normalized relative file path: {value!r}')
    if os.name == 'nt':  # Names Windows cannot hold; other systems store them as ordinary files.
        reserved = {'con', 'prn', 'aux', 'nul'} | {f'{prefix}{i}' for prefix in ('com', 'lpt') for i in range(1, 10)}
        if ':' in value or any(x.endswith((' ', '.')) or x.split('.', 1)[0].casefold() in reserved for x in p.parts):
            raise Invalid(f'Path cannot be used on Windows: {value!r}')
    if protected and any(denied(x, hidden=hidden) for x in p.parts):
        raise Invalid(f'Protected path: {value}')
    return value


def root_path(value: str, *, absolute: bool = True) -> Path:
    if not isinstance(value, str) or not value:
        raise Invalid('target_root must be a nonempty path')
    if absolute and not Path(value).is_absolute():
        raise Invalid('target_root must be absolute')
    p = Path(os.path.abspath(value))
    if any(denied(x, hidden=False) for x in p.parts[1:]):
        raise Invalid('The target is inside a protected path')
    cursor = Path(p.anchor)
    for part in p.parts[1:]:
        cursor /= part
        st = cursor.lstat()
        if is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise Invalid(f'Not a real directory (link or file): {cursor}; pass the real path of the target instead')
    return p


def _lookalike(path: Path) -> str:
    """A retyped name can look identical yet differ in Unicode form (decomposed Hangul from macOS)."""
    try:
        wanted = unicodedata.normalize('NFC', path.name)
        twin = any(unicodedata.normalize('NFC', name) == wanted for name in os.listdir(path.parent))
    except OSError:
        twin = False
    return ('; a name that looks the same exists in another Unicode form: '
            'take the path string from the inventory instead of retyping it') if twin else ''


def checked_path(root: Path, rel: str, *, protected: bool = True,
                 allow_missing: bool = False, hidden: bool = True) -> Path:
    relative(rel, protected=protected, hidden=hidden)
    current = root
    for i, part in enumerate(PurePosixPath(rel).parts):
        current /= part
        try:
            st = current.lstat()
        except FileNotFoundError:
            if allow_missing:
                continue
            raise Invalid(f'Missing path: {rel}{_lookalike(current)}') from None
        if is_link(st):
            raise Invalid(f'Symlinks are not supported: {rel}')
        if i < len(PurePosixPath(rel).parts) - 1 and not stat.S_ISDIR(st.st_mode):
            raise Conflict(f'Parent is not a directory: {rel}')
    return current


def file_data(path: Path, *, preview_limit: int = 0) -> tuple[str, os.stat_result, bytes]:
    """Hash a regular file through one descriptor and reject observed edits."""
    first = path.lstat()
    if is_link(first) or not stat.S_ISREG(first.st_mode):
        raise Invalid(f'Not a regular, non-link file: {path}')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise Invalid(f'Not a regular file: {path}')
        h = hashlib.sha256()
        preview = bytearray()
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
            if len(preview) < preview_limit:
                preview.extend(chunk[:preview_limit - len(preview)])
        after = os.fstat(fd)
        identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if identity(before) != identity(after):
            raise Invalid(f'File changed while being read: {path}')
        return h.hexdigest(), after, bytes(preview)
    finally:
        os.close(fd)


def hash_file(path: Path) -> str:
    return file_data(path)[0]


def canonical(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def json_document(data: dict) -> bytes:
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n').encode('utf-8')


def ensure_json_readable(data: dict) -> None:
    if len(json_document(data)) > JSON_MAX_BYTES:
        raise Invalid(f'Generated manifest exceeds the {JSON_MAX_BYTES}-byte restore limit; split the plan into smaller batches')


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def load_json(path: Path) -> dict:
    first = path.lstat()
    if is_link(first) or not stat.S_ISREG(first.st_mode):
        raise Invalid('JSON input must be a regular non-link file')
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Invalid('JSON input must be a regular file')
        raw = stream.read(JSON_MAX_BYTES + 1)
    if len(raw) > JSON_MAX_BYTES:
        raise Invalid(f'JSON input exceeds the {JSON_MAX_BYTES}-byte UTF-8 limit')
    result = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique,
                        parse_constant=lambda s: (_ for _ in ()).throw(Invalid(f'Invalid number: {s}')))
    if not isinstance(result, dict):
        raise Invalid('JSON input must be an object')
    return result


def console_safe() -> None:
    """A console that cannot encode a path must not turn a finished operation into a failure."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(errors='backslashreplace')


def emit(data: dict) -> None:
    """Print one JSON result, as ASCII escapes when the console encoding cannot carry it."""
    text = json.dumps(data, ensure_ascii=False)
    try:
        text.encode(sys.stdout.encoding or 'utf-8')
    except (UnicodeError, LookupError):
        text = json.dumps(data)
    print(text)


def sync_directory(path: Path) -> None:
    if os.name == 'nt':
        return  # Windows directory fsync is not exposed by Python.
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_new_json(path: Path, data: dict) -> None:
    """Create only. An existing artifact is never silently replaced."""
    payload = json_document(data)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
    except FileExistsError:
        raise Conflict(f'Output already exists: {path}') from None
    with os.fdopen(fd, 'wb') as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(path.parent)
