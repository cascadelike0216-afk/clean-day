#!/usr/bin/env python3
"""Read-only inventory. Previews suggest reading priority, never disposition."""
from __future__ import annotations

import argparse
import codecs
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import sys

sys.dont_write_bytecode = True  # Leave no cache files in the installed skill folder.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # Also found under `python -I`.

from cleanup_common import (Conflict, Invalid, checked_path, console_safe, denied, emit, file_data,
                            is_link, relative, root_path, write_new_json)

# Prose documents only. Data, configuration and code are listed with metadata, never copied.
TEXT_EXTENSIONS = {'.md', '.markdown', '.mdx', '.txt', '.rst', '.adoc', '.org', '.tex', '.html', '.htm'}
PREVIEW_BYTES = 2048


def inventory(target: str) -> dict:
    root = root_path(target, absolute=False)
    result = {'schema_version': 1, 'target_root': str(root),
              'created_at': datetime.now(timezone.utc).isoformat(),
              'files': [], 'duplicate_groups': [], 'skipped': [], 'errors': []}
    duplicates = defaultdict(list)

    def shown(text):  # Names that are not valid UTF-8 cannot be stored in JSON as they are.
        return text.encode('utf-8', 'backslashreplace').decode('utf-8')

    def walk_error(exc):
        result['errors'].append({'path': shown(str(exc.filename)), 'error': shown(str(exc))})

    def unreadable_name(rel):
        if shown(rel) == rel:
            return False
        result['errors'].append({'path': shown(rel), 'error': 'Name is not valid UTF-8; left out of the inventory'})
        return True

    def skip(path, rel, name):
        try:
            if denied(name) or is_link(path.lstat()):
                result['skipped'].append({'path': rel, 'reason': 'protected_or_symlink'})
                return True
        except OSError as exc:
            result['errors'].append({'path': rel, 'error': str(exc)})
            return True
        return False

    for directory, dirs, names in os.walk(root, followlinks=False, onerror=walk_error):
        directory = Path(directory)
        allowed = []
        for name in sorted(dirs):
            path = directory / name
            rel = path.relative_to(root).as_posix()
            if not unreadable_name(rel) and not skip(path, rel, name):
                allowed.append(name)
        dirs[:] = allowed
        for name in sorted(names):
            path = directory / name
            rel = path.relative_to(root).as_posix()
            if unreadable_name(rel) or skip(path, rel, name):
                continue
            item = {'path': rel, 'extension': path.suffix.lower(),
                    'read_status': 'unread', 'priority_hints': []}
            try:
                relative(rel)
                checked_path(root, rel)
                if not stat.S_ISREG(path.lstat().st_mode):
                    result['skipped'].append({'path': rel, 'reason': 'not_regular_file'})
                    continue
                text = path.suffix.lower() in TEXT_EXTENSIONS
                digest, info, prefix = file_data(path, preview_limit=PREVIEW_BYTES if text else 0)
                truncated = text and info.st_size > PREVIEW_BYTES
                item.update(size=info.st_size, mtime_ns=info.st_mtime_ns, sha256=digest,
                            read_status='preview' if text else 'metadata',
                            content_complete=text and not truncated,
                            truncated=truncated, decode_errors=False)
                if text:
                    try:  # A character cut by the preview boundary is not a decoding error.
                        preview = codecs.getincrementaldecoder('utf-8')().decode(prefix, final=not truncated)
                    except UnicodeDecodeError:
                        preview = prefix.decode('utf-8', errors='replace')
                        item['decode_errors'] = True
                        item['content_complete'] = False
                    item['preview'] = preview
                    if any(word in preview.lower() for word in
                           ('as an ai', 'here is a summary', '요약하면', '작업 완료')):
                        item['priority_hints'].append('template_phrase_in_preview')
                if any(word in name.lower() for word in ('plan', 'summary', 'draft', 'report', '초안', '정리')):
                    item['priority_hints'].append('review_named_document')
                item['priority_score'] = len(item['priority_hints'])
                if info.st_size:  # Empty files share one hash without being copies of anything.
                    duplicates[digest].append(rel)
            except (OSError, Invalid) as exc:
                item['error'] = str(exc)
                result['errors'].append({'path': rel, 'error': str(exc)})
            result['files'].append(item)
    result['duplicate_groups'] = [paths for paths in duplicates.values() if len(paths) > 1]
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Invalid(message)


def main(argv=None) -> int:
    parser = Parser(description=__doc__)
    parser.add_argument('target_dir')
    parser.add_argument('--out', required=True, help='New JSON file outside target_dir')
    console_safe()
    try:
        args = parser.parse_args(argv)
        root = root_path(args.target_dir, absolute=False)
        output = Path(os.path.abspath(args.out))
        if output.is_symlink():
            raise Invalid('Output must not be a symlink')
        parent = output.parent.resolve(strict=True)
        output = parent / output.name
        if output == root or root in output.parents:
            raise Invalid('--out must be outside target_dir; source files stay read-only')
        if output.exists():
            raise Conflict(f'Output already exists: {output}')
        data = inventory(str(root))
        write_new_json(output, data)
        emit({'inventory': str(output), 'files': len(data['files']), 'errors': len(data['errors'])})
        if data['errors']:
            print(f"Incomplete inventory: {len(data['errors'])} file or directory errors; see output JSON", file=sys.stderr)
        return 1 if data['errors'] else 0
    except Conflict as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (Invalid, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
