#!/usr/bin/env python3
"""Approved-plan moves with immutable manifest and resumable restoration.

Operate only in a quiescent local tree: stop editors, synchronizers, and other
writers first. This is not a sandbox against hostile concurrent processes.
Linux uses renameat2(RENAME_NOREPLACE); Windows uses non-replacing os.rename.
Other systems (macOS included) fail closed, already at dry-run. Files never
cross filesystems, and originals are never overwritten. Empty directories and
audit records deliberately remain.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid

sys.dont_write_bytecode = True  # Leave no cache files in the installed skill folder.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # Also found under `python -I`.

from cleanup_common import (BAGS, Conflict, Invalid, canonical, checked_path, console_safe, emit,
                            ensure_json_readable, file_data, hash_file, is_link, load_json, relative,
                            root_path, sync_directory, write_new_json)

RUN_RE = re.compile(r'\d{8}-\d{6}-[0-9a-f]{12}\Z')
SHA_RE = re.compile(r'[0-9a-f]{64}\Z')


def _now():
    return datetime.now(timezone.utc).isoformat()


def _validate_plan(plan: dict, *, verify_files: bool = True) -> tuple[Path, list]:
    # verify_files=False re-checks a stored manifest: bags written before dot-names were
    # excluded must stay restorable, so only the always-protected names are refused there.
    if set(plan) != {'schema_version', 'target_root', 'entries'} or type(plan['schema_version']) is not int or plan['schema_version'] != 1:
        raise Invalid('Plan requires schema_version=1, target_root, and entries only')
    root = root_path(plan['target_root'])
    if not isinstance(plan['entries'], list) or not plan['entries']:
        raise Invalid('entries must be a nonempty list')
    entries = []
    seen = set()
    for raw in plan['entries']:
        required = {'src', 'bag', 'sha256', 'reason', 'read_status', 'evidence'}
        if not isinstance(raw, dict) or not required <= raw.keys() or raw.keys() - required - {'retained_at', 'retained_sha256'}:
            raise Invalid('Invalid entry fields')
        entry = dict(raw)
        src = relative(entry['src'], hidden=verify_files)
        identity = os.path.normcase(src)
        if identity in seen:
            raise Invalid(f'Duplicate source: {src}')
        seen.add(identity)
        if not isinstance(entry['bag'], str) or entry['bag'] not in BAGS:
            raise Invalid(f'Unknown bag for {src}')
        if not isinstance(entry['sha256'], str) or not SHA_RE.fullmatch(entry['sha256']):
            raise Invalid(f'Invalid sha256 for {src}')
        if not isinstance(entry['reason'], str) or not entry['reason'].strip():
            raise Invalid(f'A reason is required for {src}')
        if entry['read_status'] != 'full':
            raise Invalid(f'Only fully reviewed items may be moved: {src}')
        if not isinstance(entry['evidence'], list) or not entry['evidence'] or not all(isinstance(x, str) and x.strip() for x in entry['evidence']):
            raise Invalid(f'Content evidence is required for {src}')
        if entry['bag'] == 'merge' and not entry.get('retained_at'):
            raise Invalid(f'merge requires retained_at: {src}')
        if ('retained_at' in entry) != ('retained_sha256' in entry):
            raise Invalid('retained_at and retained_sha256 must appear together')
        if 'retained_at' in entry:
            if not isinstance(entry['retained_sha256'], str) or not SHA_RE.fullmatch(entry['retained_sha256']):
                raise Invalid('retained_sha256 must be a lowercase SHA-256 digest')
            if not isinstance(entry['retained_at'], str):
                raise Invalid('retained_at must be a relative path, optionally followed by #anchor')
            relative(entry['retained_at'].split('#', 1)[0], hidden=verify_files)
        if verify_files:
            path = checked_path(root, src)
            digest, info, _ = file_data(path)
            if digest != entry['sha256']:
                raise Invalid(f'Source changed since review: {src}')
            if info.st_dev != root.stat().st_dev:
                raise Invalid(f'Cross-filesystem moves are not supported: {src}')
        entries.append(entry)
    for entry in entries:
        if 'retained_at' in entry:
            retained = entry['retained_at'].split('#', 1)[0]
            if os.path.normcase(retained) in seen:
                raise Invalid(f'Retained content cannot itself be moved: {retained}')
            if verify_files:
                digest, info, _ = file_data(checked_path(root, retained))
                if digest != entry['retained_sha256']:
                    raise Invalid(f'Retained document changed since review: {retained}')
                if not info.st_size:
                    raise Invalid(f'Retained document is empty: {retained}')
    return root, entries


def load_plan(path) -> dict:
    path = Path(os.path.abspath(path))
    plan = load_json(path)
    root, _ = _validate_plan(plan)
    physical = path.resolve(strict=True)
    if physical == root or root in physical.parents:
        raise Invalid('Plan must be stored outside target_root')
    return plan


def _walk_directory(path: Path, *, create: bool = False, mode: int = 0o700) -> int:
    """Anchor traversal to descriptors and refuse symlink directory components."""
    flags = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            if create:
                try:
                    os.mkdir(part, mode=mode, dir_fd=fd)
                    os.fsync(fd)
                except FileExistsError:
                    pass
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _ensure_directory(root: Path, rel: str, *, mode: int = 0o700) -> Path:
    """Bag folders stay private (0700); restored original folders pass the default mode."""
    path = checked_path(root, rel, protected=False, allow_missing=True)
    if os.name == 'nt':
        path.mkdir(parents=True, exist_ok=True)
        checked_path(root, rel, protected=False)
    else:
        os.close(_walk_directory(path, create=True, mode=mode))
    return path


def _check_move_support():
    if os.name == 'nt':
        return
    if not sys.platform.startswith('linux'):
        raise Invalid('Moves are supported only on Linux and Windows (safe no-replace rename); nothing was changed. '
                      'Stop at the reviewed plan and do not move the files by hand')
    if not hasattr(ctypes.CDLL(None, use_errno=True), 'renameat2'):
        raise Invalid('This Linux libc lacks renameat2; no unsafe fallback is allowed')


def _rename_noreplace(src: Path, dst: Path, expected_sha256: str) -> None:
    """Same-filesystem, no-replace rename. Deliberately no copy fallback."""
    _check_move_support()
    if os.name == 'nt':
        if is_link(src.lstat()) or (dst.exists() and is_link(dst.lstat())):
            raise Invalid('Symlink file found before move')
        if hash_file(src) != expected_sha256:
            raise Invalid(f'Source changed immediately before move: {src}')
        try:
            os.rename(src, dst)
        except FileExistsError:
            raise Conflict(f'Destination exists: {dst}') from None
        return
    src_fd = _walk_directory(src.parent)
    dst_fd = None
    try:
        dst_fd = _walk_directory(dst.parent)
        fd = os.open(src.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=src_fd)
        try:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_dev != os.fstat(dst_fd).st_dev:
                raise Invalid('Only regular files on the same filesystem can move')
            digest = hashlib.sha256()
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
            current = os.stat(src.name, dir_fd=src_fd, follow_symlinks=False)
            fields = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
            if digest.hexdigest() != expected_sha256 or fields(before) != fields(os.fstat(fd)) or fields(before) != fields(current):
                raise Invalid(f'Source changed immediately before move: {src}')
        finally:
            os.close(fd)
        libc = ctypes.CDLL(None, use_errno=True)
        rename = libc.renameat2
        rename.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        if rename(src_fd, os.fsencode(src.name), dst_fd, os.fsencode(dst.name), 1):
            error = ctypes.get_errno()
            if error in {errno.EEXIST, errno.ENOTEMPTY}:
                raise Conflict(f'Destination exists: {dst}')
            raise Invalid(f'No-replace rename failed: {os.strerror(error)}')
        os.fsync(src_fd)
        os.fsync(dst_fd)
    finally:
        os.close(src_fd)
        if dst_fd is not None:
            os.close(dst_fd)


@contextmanager
def _lock(root: Path):
    lock_path = checked_path(root, '_cleanup-bags/.lock', protected=False, allow_missing=True)
    if lock_path.exists() and (is_link(lock_path.lstat()) or not stat.S_ISREG(lock_path.lstat().st_mode)):
        raise Invalid('Lock must be a regular non-link file')
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Invalid('Lock path is not a regular file')
        try:
            if os.name == 'nt':
                import msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b'0')
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise Conflict('Another cleanup operation holds the lock') from exc
        yield
    finally:
        os.close(fd)


def _append_event(journal: Path, event: str, src: str | None = None) -> None:
    data = {'at': _now(), 'event': event, 'src': src}
    if journal.exists() and (is_link(journal.lstat()) or not stat.S_ISREG(journal.lstat().st_mode)):
        raise Invalid('Journal must be a regular non-link file')
    fd = os.open(journal, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0), 0o600)
    with os.fdopen(fd, 'a', encoding='utf-8') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise Invalid('Journal is not a regular file')
        stream.write(json.dumps(data, ensure_ascii=False) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(journal.parent)


def execute_plan(plan: dict, apply: bool = False) -> dict:
    _check_move_support()  # Also for dry-run: an unsupported system must surface before approval.
    root, entries = _validate_plan(plan)
    run_id = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:12]
    records = [dict(e, dst=f'_cleanup-bags/{run_id}/{e["bag"]}/{e["src"]}', state='planned') for e in entries]
    manifest = {'schema_version': 1, 'target_root': str(root), 'run_id': run_id,
                'created_at': _now(), 'entries': records}
    manifest['manifest_sha256'] = hashlib.sha256(canonical(manifest)).hexdigest()
    ensure_json_readable(manifest)  # Check the exact persisted format before any directory or file mutation.
    if not apply:
        return {'dry_run': True, 'target_root': str(root), 'count': len(entries), 'entries': entries}
    _ensure_directory(root, '_cleanup-bags')
    manifest_path = None
    try:
        with _lock(root):
            root, entries = _validate_plan(plan)
            bag_root = root / '_cleanup-bags' / run_id
            try:
                bag_root.mkdir(mode=0o700)  # Exclusive; collision never overwrites.
            except FileExistsError:
                raise Conflict(f'Bag directory already exists: {bag_root}') from None
            sync_directory(bag_root.parent)
            manifest_path = bag_root / 'manifest.json'
            write_new_json(manifest_path, manifest)
            journal = bag_root / 'journal.jsonl'
            _append_event(journal, 'planned')
            for entry in records:
                src = checked_path(root, entry['src'])
                dst = checked_path(root, entry['dst'], protected=False, allow_missing=True)
                _ensure_directory(root, dst.parent.relative_to(root).as_posix())
                _append_event(journal, 'moving', entry['src'])
                _rename_noreplace(src, dst, entry['sha256'])
                _append_event(journal, 'moved', entry['src'])
            _append_event(journal, 'complete')
            return {'dry_run': False, 'manifest': str(manifest_path), 'moved': len(records)}
    except (OSError, Invalid, KeyboardInterrupt) as exc:
        if manifest_path is not None:
            message = f'{exc}; recover with --restore {manifest_path}'
            if isinstance(exc, Conflict):
                raise Conflict(message) from exc
            raise Invalid(message) from exc
        raise


def _manifest(path: Path) -> tuple[Path, dict]:
    if not path.is_absolute():
        path = Path(os.path.abspath(path))
    data = load_json(path)
    expected = {'schema_version', 'target_root', 'run_id', 'created_at', 'entries', 'manifest_sha256'}
    if set(data) != expected:
        raise Invalid('Invalid manifest fields')
    checksum = data['manifest_sha256']
    unsigned = {k: v for k, v in data.items() if k != 'manifest_sha256'}
    if not isinstance(checksum, str) or hashlib.sha256(canonical(unsigned)).hexdigest() != checksum:
        raise Invalid('Manifest checksum mismatch; do not edit audit records')
    run_id = data['run_id']
    if not isinstance(run_id, str) or not RUN_RE.fullmatch(run_id):
        raise Invalid('Invalid manifest run_id')
    moved = (f'This manifest was written for {data["target_root"]}. If that folder was renamed or moved, '
             'put it back at that path and run --restore again')
    try:
        root = root_path(data['target_root'])
    except FileNotFoundError:
        raise Invalid(moved) from None
    expected_path = root / '_cleanup-bags' / run_id / 'manifest.json'
    if path != expected_path:
        raise Invalid(f'Manifest location does not match its target_root and run_id. {moved}')
    checked_path(root, path.relative_to(root).as_posix(), protected=False)
    if not isinstance(data['entries'], list):
        raise Invalid('Invalid manifest entries')
    plan_entries = []
    for entry in data['entries']:
        if not isinstance(entry, dict) or entry.get('state') != 'planned':
            raise Invalid('Invalid manifest entry state')
        plan_entry = {k: v for k, v in entry.items() if k not in {'dst', 'state'}}
        if entry.get('dst') != f'_cleanup-bags/{run_id}/{entry.get("bag")}/{entry.get("src")}':
            raise Invalid('Manifest destination does not match original relative path')
        plan_entries.append(plan_entry)
    _validate_plan({'schema_version': data['schema_version'], 'target_root': str(root),
                    'entries': plan_entries}, verify_files=False)
    return root, data


def _restore_preflight(root: Path, data: dict) -> tuple[list, list, list, list]:
    """Refuse anything that could overwrite or return altered bytes; only report what is gone."""
    actions, missing, changed, kept = [], [], [], []
    for entry in data['entries']:
        src = checked_path(root, entry['src'], allow_missing=True, hidden=False)
        dst = checked_path(root, entry['dst'], protected=False, allow_missing=True)
        has_src, has_dst = src.exists(), dst.exists()
        if has_src and has_dst:
            try:  # The recorded bytes are already back (e.g. `git restore`): leave both copies alone.
                same = hash_file(src) == entry['sha256']
            except Invalid:
                same = False
            if not same:
                raise Conflict(f'Original path is occupied; nothing restored: {entry["src"]}')
            kept.append(entry['src'])
        elif has_dst:
            digest, info, _ = file_data(dst)
            if digest != entry['sha256']:
                raise Invalid('Hash mismatch; nothing restored. The copy in the bag was changed after the move: '
                              f'{entry["dst"]}')
            if info.st_dev != root.stat().st_dev:
                raise Invalid('Cross-filesystem restoration is not supported')
            actions.append((entry, src, dst))
        elif not has_src:
            missing.append(entry['src'])  # E.g. the user emptied this bag: nothing left to put back.
        else:
            try:
                same = hash_file(src) == entry['sha256']
            except Invalid:
                same = False
            if not same:
                changed.append(entry['src'])  # Something else is at the original path: leave it.
    return actions, missing, changed, kept


def restore_manifest(path) -> dict:
    manifest_path = Path(os.path.abspath(path))
    root, data = _manifest(manifest_path)
    _restore_preflight(root, data)  # No mutations if any entry fails validation.
    _check_move_support()
    with _lock(root):
        root, data = _manifest(manifest_path)
        actions, missing, changed, kept = _restore_preflight(root, data)
        journal = manifest_path.parent / 'journal.jsonl'
        try:
            for entry, src, dst in actions:
                if src.parent != root:
                    _ensure_directory(root, src.parent.relative_to(root).as_posix(), mode=0o777)
                _append_event(journal, 'restoring', entry['src'])
                _rename_noreplace(dst, src, entry['sha256'])
                _append_event(journal, 'restored', entry['src'])
            if actions:
                _append_event(journal, 'restore_complete')
        except (OSError, Invalid, KeyboardInterrupt) as exc:
            error_type = Conflict if isinstance(exc, Conflict) else Invalid
            raise error_type(f'{exc}; rerun --restore {manifest_path} to resume') from exc
        return {'manifest': str(manifest_path), 'restored': len(actions),
                'already_original': len(data['entries']) - len(actions) - len(missing) - len(changed),
                'missing': missing, 'changed_at_original': changed, 'still_in_bag': kept}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Invalid(message)


def main(argv=None) -> int:
    parser = Parser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--plan')
    group.add_argument('--restore')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--apply', action='store_true')
    console_safe()
    try:
        args = parser.parse_args(argv)
        if args.restore:
            if args.apply or args.dry_run:
                raise Invalid('--restore cannot be combined with --apply or --dry-run')
            result = restore_manifest(args.restore)
            if result['missing'] or result['changed_at_original']:
                print(f"Not restored: {len(result['missing'])} missing, "
                      f"{len(result['changed_at_original'])} changed at the original path; see the JSON output", file=sys.stderr)
        else:
            _check_move_support()  # Before reading the plan, so no plan error can hide an unsupported system.
            result = execute_plan(load_plan(args.plan), apply=args.apply)
        emit(result)
        return 0
    except Conflict as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (Invalid, OSError, ValueError, TypeError, KeyboardInterrupt) as exc:
        print(str(exc) or 'Interrupted', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
