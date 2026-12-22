#!/usr/bin/env python3
"""Validate Library cleanup plans and emit one-file connector move requests.

This helper performs no HTTP calls, authentication, or Library mutations.
Normalized metadata and upload receipts must come from actual connector output.
Checksums detect changed plans; they do not authenticate approval or metadata.
The caller must persist the manifest in Library, confirm the concrete plan,
refresh metadata immediately before each move, and inspect every tool result.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import sys
import unicodedata

sys.dont_write_bytecode = True  # Leave no cache files in the installed skill folder.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # Also found under `python -I`.

from cleanup_common import (Conflict, Invalid, canonical, console_safe, ensure_json_readable,
                            load_json, write_new_json)

BACKEND = 'chatgpt_library'
BAGS = {'merge', 'archive', 'trash'}
ARTIFACTS = {'other', 'report', 'sheet', 'slides', 'image', 'image_gen'}
RUN_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z')
SHA_RE = re.compile(r'[0-9a-f]{64}\Z')
MAX_AGE_SECONDS = 300


def _keys(data, required, optional=()):
    if not isinstance(data, dict) or not set(required) <= data.keys() or data.keys() - set(required) - set(optional):
        raise Invalid('Missing or unsupported object fields')


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 for c in value):
        raise Invalid(f'{label} must be a nonempty string without control characters')
    return value


def _name(value):
    _text(value, 'name')
    if value in {'.', '..'} or '/' in value or '\\' in value:
        raise Invalid('name must be one file-name component')
    return value


def _path(value):
    _text(value, 'Library path')
    if not value.startswith('/') or '\\' in value or (value != '/' and any(x in {'', '.', '..'} for x in value[1:].split('/'))):
        raise Invalid('Library path must be normalized and absolute')
    return value


def _folder(value):
    _keys(value, {'id', 'path'})
    path = _path(value['path'])
    if path == '/':
        if value['id'] is not None:
            raise Invalid('Root folder uses id:null and path:"/"')
    else:
        _text(value['id'], 'folder id')
    return value


def _folder_key(value):
    return value['id'] if value['id'] is not None else 'ROOT:/'


def _ref(value):
    return {'kind': 'folder', 'path': '/'} if value['path'] == '/' else {'kind': 'folder', 'id': value['id']}


def _identity(value):
    _text(value['library_file_id'], 'library_file_id')
    _text(value['file_id'], 'backing file_id')
    if value['version'] is not None and (type(value['version']) is not int or value['version'] < 0):
        raise Invalid('version must be a nonnegative integer or null when unavailable')
    if 'sha256' in value and (not isinstance(value['sha256'], str) or not SHA_RE.fullmatch(value['sha256'])):
        raise Invalid('sha256 must be an actually measured lowercase SHA-256')


def _fold_name(name):
    return unicodedata.normalize('NFC', name).casefold()


def validate_plan(plan):
    _keys(plan, {'schema_version', 'run_id', 'bag_root', 'entries'})
    if type(plan['schema_version']) is not int or plan['schema_version'] != 1:
        raise Invalid('Unsupported Library plan version')
    if not isinstance(plan['run_id'], str) or not RUN_RE.fullmatch(plan['run_id']):
        raise Invalid('Invalid run_id')
    bag_root = _path(plan['bag_root'])
    if not bag_root.endswith('/_cleanup-bags/' + plan['run_id']):
        raise Invalid('bag_root must end in /_cleanup-bags/<run_id>')
    if not isinstance(plan['entries'], list) or not plan['entries']:
        raise Invalid('entries must be a nonempty list')
    seen, destinations, folder_paths = set(), set(), {}
    required = {'library_file_id', 'name', 'version', 'file_id', 'source_folder',
                'destination_folder', 'bag', 'read_status', 'reason', 'evidence'}
    for entry in plan['entries']:
        _keys(entry, required, {'retained', 'sha256'})
        _identity(entry)
        if entry['library_file_id'] in seen:
            raise Invalid('Duplicate Library file ID')
        seen.add(entry['library_file_id'])
        _name(entry['name'])
        source = _folder(entry['source_folder'])
        destination = _folder(entry['destination_folder'])
        if '_cleanup-bags' in PurePosixPath(source['path']).parts:
            raise Invalid('Existing cleanup bags cannot be cleanup sources')
        if not isinstance(entry['bag'], str) or entry['bag'] not in BAGS:
            raise Invalid('Unknown bag')
        expected = bag_root + '/' + entry['bag'] + (source['path'] if source['path'] != '/' else '')
        if destination['path'] != expected or destination['id'] is None or destination['id'] == source['id']:
            raise Invalid('Destination must preserve the original parent path inside the run bag')
        for folder in (source, destination):
            key = _folder_key(folder)
            if key in folder_paths and folder_paths[key] != folder['path']:
                raise Invalid('A folder ID is bound to more than one path')
            folder_paths[key] = folder['path']
        dest_key = (destination['id'], _fold_name(entry['name']))
        if dest_key in destinations:
            raise Conflict('Two entries would collide in one destination folder')
        destinations.add(dest_key)
        if entry['read_status'] != 'full':
            raise Invalid('Only fully reviewed files can enter an executable Library plan')
        _text(entry['reason'], 'reason')
        if not isinstance(entry['evidence'], list) or not entry['evidence']:
            raise Invalid('Content evidence is required')
        for evidence in entry['evidence']:
            _text(evidence, 'evidence')
        if entry['bag'] == 'merge' and 'retained' not in entry:
            raise Invalid('merge requires an existing retained Library file')
        if 'retained' in entry:
            _keys(entry['retained'], {'library_file_id', 'version', 'file_id'}, {'sha256'})
            _identity(entry['retained'])
    for entry in plan['entries']:
        if 'retained' in entry and entry['retained']['library_file_id'] in seen:
            raise Invalid('Retained content cannot itself be moved by this plan')
    return plan


def seal_plan(plan):
    validate_plan(plan)
    # Round-trip to avoid a caller subsequently mutating the sealed plan object.
    import json
    snapshot = json.loads(canonical(plan))
    result = {'schema_version': 1, 'backend': BACKEND, 'plan': snapshot,
              'plan_sha256': hashlib.sha256(canonical(snapshot)).hexdigest()}
    ensure_json_readable(result)
    return result


def validate_manifest(manifest):
    _keys(manifest, {'schema_version', 'backend', 'plan', 'plan_sha256'})
    if type(manifest['schema_version']) is not int or manifest['schema_version'] != 1 or manifest['backend'] != BACKEND:
        raise Invalid('Unsupported Library manifest')
    expected = seal_plan(manifest['plan'])
    if manifest['plan_sha256'] != expected['plan_sha256']:
        raise Invalid('Manifest checksum mismatch')
    return manifest['plan']


def _access(item):
    if item['is_shared'] is not False or item['access_basis'] != 'owned_library_listing':
        raise Invalid('Only ordinary owned Library items are supported')


def _snapshot(snapshot, now):
    _keys(snapshot, {'schema_version', 'captured_at', 'manifest_receipt',
                     'uncertain_file_ids', 'files', 'folders'})
    if type(snapshot['schema_version']) is not int or snapshot['schema_version'] != 1:
        raise Invalid('Unsupported snapshot version')
    try:
        captured = datetime.fromisoformat(snapshot['captured_at'].replace('Z', '+00:00'))
        if captured.tzinfo is None:
            raise ValueError('Timestamp needs a timezone')
        age = (now - captured).total_seconds()
    except (TypeError, ValueError, AttributeError) as exc:
        raise Invalid('captured_at must be an ISO timestamp with timezone') from exc
    if age < -30 or age > MAX_AGE_SECONDS:
        raise Invalid('Snapshot is stale or future-dated; refresh from Library')
    if not isinstance(snapshot['uncertain_file_ids'], list):
        raise Invalid('uncertain_file_ids must be a list')
    for item in snapshot['uncertain_file_ids']:
        _text(item, 'uncertain Library file ID')
    if not isinstance(snapshot['files'], list) or not isinstance(snapshot['folders'], list):
        raise Invalid('files and folders must be lists')
    files, folders, child_locations, path_ids = {}, {}, {}, {}
    for item in snapshot['files']:
        _keys(item, {'library_file_id', 'name', 'version', 'file_id', 'parent',
                     'provider', 'access_basis', 'is_shared', 'provenance', 'artifact_type'}, {'sha256', 'state'})
        _identity(item)
        _name(item['name'])
        _folder(item['parent'])
        _access(item)
        _text(item['provenance'], 'metadata provenance')
        if item['provider'] != 'native' or item['artifact_type'] not in ARTIFACTS or item.get('state', 'active') != 'active':
            raise Invalid('Protected, unknown, mounted, Site, or non-active item')
        key = item['library_file_id']
        if key in files:
            raise Invalid('Duplicate file metadata')
        files[key] = item
    for folder in snapshot['folders']:
        _keys(folder, {'id', 'path', 'access_basis', 'is_shared', 'listing_complete', 'children'})
        _folder({'id': folder['id'], 'path': folder['path']})
        _access(folder)
        if folder['listing_complete'] is not True or not isinstance(folder['children'], list):
            raise Invalid('Complete paginated folder listings are required')
        key = _folder_key(folder)
        if key in folders or folder['path'] in path_ids:
            raise Invalid('Duplicate or inconsistent folder metadata')
        folders[key] = folder
        path_ids[folder['path']] = key
        for child in folder['children']:
            if not isinstance(child, dict) or child.get('kind') not in {'file', 'folder'}:
                raise Invalid('Invalid folder child')
            identity_field = 'library_file_id' if child['kind'] == 'file' else 'id'
            _keys(child, {'kind', 'name', identity_field})
            _name(child['name'])
            _text(child[identity_field], 'child ID')
            identity = (child['kind'], child[identity_field])
            if identity in child_locations:
                raise Invalid('One item appears in multiple folder listings')
            child_locations[identity] = (key, child['name'])
    for item in files.values():
        key = _folder_key(item['parent'])
        if key not in folders or folders[key]['path'] != item['parent']['path']:
            raise Invalid('File parent is missing or rebound in the snapshot')
        if child_locations.get(('file', item['library_file_id'])) != (key, item['name']):
            raise Invalid('File metadata does not agree with complete parent listing')
    return files, folders


def _same_content(expected, current):
    if expected['file_id'] != current['file_id']:
        raise Conflict('Backing file changed since review')
    if expected['version'] is not None and expected['version'] != current['version']:
        raise Conflict('Content version changed or is no longer verifiable')
    if 'sha256' in expected and expected['sha256'] != current.get('sha256'):
        raise Conflict('Measured content hash changed or is unavailable')


def build_operations(manifest, snapshot, direction, now=None):
    plan = validate_manifest(manifest)
    if direction not in {'apply', 'restore'}:
        raise Invalid('direction must be apply or restore')
    now = now or datetime.now(timezone.utc)
    files, folders = _snapshot(snapshot, now)
    receipt = snapshot['manifest_receipt']
    _keys(receipt, {'library_file_id', 'file_id', 'plan_sha256'})
    _text(receipt['library_file_id'], 'persisted manifest Library ID')
    _text(receipt['file_id'], 'persisted manifest backing file ID')
    if receipt['plan_sha256'] != manifest['plan_sha256']:
        raise Invalid('Persisted manifest receipt does not bind this plan')
    moved_ids = {entry['library_file_id'] for entry in plan['entries']}
    if receipt['library_file_id'] in moved_ids:
        raise Invalid('The recovery manifest cannot be moved by its own plan')
    retained_ids = {entry['retained']['library_file_id'] for entry in plan['entries'] if 'retained' in entry}
    if receipt['library_file_id'] in retained_ids:
        raise Invalid('The recovery manifest is not a retained-content document')
    if moved_ids.intersection(snapshot['uncertain_file_ids']):
        raise Conflict('Resolve uncertain connector outcomes read-only before generating more requests')
    requests, skipped = [], []
    for entry in plan['entries']:
        file_id = entry['library_file_id']
        current = files.get(file_id)
        if current is None:
            raise Invalid('Fresh metadata is missing for a planned file')
        _same_content(entry, current)
        if current['name'] != entry['name']:
            raise Conflict('Original file name changed; never rename it back automatically')
        for binding in (entry['source_folder'], entry['destination_folder']):
            folder = folders.get(_folder_key(binding))
            if folder is None or folder['path'] != binding['path']:
                raise Conflict('Bound source/destination folder is missing, renamed, or replaced')
        start = entry['source_folder'] if direction == 'apply' else entry['destination_folder']
        end = entry['destination_folder'] if direction == 'apply' else entry['source_folder']
        if current['parent'] == end:
            skipped.append({'library_file_id': file_id,
                            'reason': 'already_in_bag' if direction == 'apply' else 'already_original'})
            continue
        if current['parent'] != start:
            raise Conflict('File is in an unexpected third location')
        if direction == 'apply':
            # Moving an ID out of an already ambiguous original name would
            # leave an occupied restore name immediately after a successful
            # apply. Refuse before emitting any request, including folders
            # and differently cased/canonically equivalent names.
            original = folders[_folder_key(start)]
            if any(_fold_name(child['name']) == _fold_name(entry['name'])
                   and not (child['kind'] == 'file'
                            and child['library_file_id'] == file_id)
                   for child in original['children']):
                raise Conflict('Original name is ambiguous; moving would leave a restore collision')
        if direction == 'apply' and 'retained' in entry:
            kept = files.get(entry['retained']['library_file_id'])
            if kept is None:
                raise Invalid('Fresh metadata for retained content is missing')
            if '_cleanup-bags' in PurePosixPath(kept['parent']['path']).parts:
                raise Invalid('Retained content must be outside cleanup bags')
            _same_content(entry['retained'], kept)
        destination = folders[_folder_key(end)]
        if any(_fold_name(child['name']) == _fold_name(entry['name']) for child in destination['children']):
            raise Conflict('Destination name is occupied; no overwrite or automatic renaming')
        requests.append({'library_file_id': file_id, 'operations': [{
            'operation': 'move', 'source': {'kind': 'file', 'library_file_id': file_id},
            'destination': _ref(end)}]})
    result = {'schema_version': 1, 'backend': BACKEND, 'direction': direction,
              'plan_sha256': manifest['plan_sha256'],
              'requires_approved_plan': True, 'requests': requests, 'skipped': skipped}
    ensure_json_readable(result)
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Invalid(message)


def main(argv=None):
    parser = Parser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--seal', metavar='PLAN')
    mode.add_argument('--plan', metavar='MANIFEST')
    parser.add_argument('--snapshot')
    parser.add_argument('--direction', choices=['apply', 'restore'])
    parser.add_argument('--out', required=True, help='New output file; never overwritten')
    console_safe()
    try:
        args = parser.parse_args(argv)
        if args.seal:
            if args.snapshot or args.direction:
                raise Invalid('--seal cannot be combined with snapshot or direction')
            result = seal_plan(load_json(Path(args.seal)))
        else:
            if not args.snapshot or not args.direction:
                raise Invalid('--plan requires --snapshot and --direction')
            result = build_operations(load_json(Path(args.plan)),
                                      load_json(Path(args.snapshot)), args.direction)
        output = Path(args.out).absolute()
        if output.is_symlink():
            raise Invalid('Output cannot be a symlink')
        # Source snapshots and manifests can never be replaced by output.
        write_new_json(output, result)
        print(str(output))
        return 0
    except Conflict as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (Invalid, OSError, ValueError, TypeError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
