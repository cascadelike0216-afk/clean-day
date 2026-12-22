"""Library planning checks using synthetic metadata; no connector calls or live data."""

import copy
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


def locate_skill():
    configured = os.environ.get('CLEANUP_SKILL_ROOT')
    if configured:
        return Path(configured).resolve()
    for parent in Path(__file__).resolve().parents:
        for candidate in (parent, parent / 'skills' / 'clean-day'):
            if (candidate / 'scripts' / 'library_plan.py').is_file():
                return candidate
    raise RuntimeError('Set CLEANUP_SKILL_ROOT to the clean-day directory')


SKILL = locate_skill()
spec = importlib.util.spec_from_file_location('tested_library_plan', SKILL / 'scripts' / 'library_plan.py')
helper = importlib.util.module_from_spec(spec)
sys.path.insert(0, str(SKILL / 'scripts'))
try:
    spec.loader.exec_module(helper)
finally:
    sys.path.pop(0)


def operations(value):
    """Collect emitted mutation objects independently of display summary fields."""
    found = []
    if isinstance(value, dict):
        if 'operation' in value:
            found.append(value)
        else:
            for child in value.values():
                found.extend(operations(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(operations(child))
    return found


class LibraryPlanTests(unittest.TestCase):
    def setUp(self):
        self.run = '20261207-120000-abc123'
        self.bag_root = '/_cleanup-bags/' + self.run
        self.source = {'id': 'folder-source', 'path': '/Projects/Notes'}
        self.destination = {'id': 'folder-bag', 'path': self.bag_root + '/archive/Projects/Notes'}
        self.item = {
            'library_file_id': 'libfile-test-a', 'name': '분석.md', 'version': 0,
            'file_id': 'file-content-a', 'parent': copy.deepcopy(self.source),
            'is_shared': False, 'provider': 'native',
            'access_basis': 'owned_library_listing',
            'provenance': 'Observed in owned Library listing and native read.',
            'artifact_type': 'other',
        }
        self.entry = {
            'library_file_id': self.item['library_file_id'], 'name': self.item['name'],
            'version': self.item['version'], 'file_id': self.item['file_id'],
            'source_folder': copy.deepcopy(self.source),
            'destination_folder': copy.deepcopy(self.destination),
            'bag': 'archive', 'read_status': 'full',
            'reason': 'Reviewed content retains historical value.',
            'evidence': ['Read all sections and checked current document references.'],
        }
        self.plan = {'schema_version': 1, 'run_id': self.run, 'bag_root': self.bag_root,
                     'entries': [copy.deepcopy(self.entry)]}
        self.snapshot = {
            'schema_version': 1,
            'captured_at': datetime.now(timezone.utc).isoformat(),
            'files': [copy.deepcopy(self.item)],
            'folders': [
                self.folder(self.source, [self.item]),
                self.folder(self.destination, []),
            ],
            'uncertain_file_ids': [],
        }

    @staticmethod
    def folder(parent, items):
        return dict(parent, listing_complete=True, access_basis='owned_library_listing', is_shared=False,
                    children=[{'kind': 'file', 'name': row['name'],
                               'library_file_id': row['library_file_id']} for row in items])

    def sealed(self):
        return helper.seal_plan(copy.deepcopy(self.plan))

    def build(self, direction='apply', manifest=None):
        manifest = manifest or self.sealed()
        snapshot = copy.deepcopy(self.snapshot)
        snapshot.setdefault('manifest_receipt', self.receipt(manifest))
        return helper.build_operations(manifest, snapshot, direction)

    @staticmethod
    def receipt(manifest):
        return {'library_file_id': 'libfile-persisted-manifest',
                'file_id': 'file-manifest-content', 'plan_sha256': manifest['plan_sha256']}

    def assert_rejected(self, direction='apply', manifest=None):
        with self.assertRaises((ValueError, TypeError)):
            self.build(direction, manifest)

    def relocate(self, index=0, target=None):
        item = self.snapshot['files'][index]
        target = target or self.destination
        for folder in self.snapshot['folders']:
            folder['children'] = [row for row in folder['children']
                                  if row.get('library_file_id') != item['library_file_id']]
            if folder['id'] == target['id'] and folder['path'] == target['path']:
                folder['children'].append({'kind': 'file', 'name': item['name'],
                                           'library_file_id': item['library_file_id']})
        item['parent'] = copy.deepcopy(target)

    def add_second(self):
        second = copy.deepcopy(self.item)
        second.update(library_file_id='libfile-test-b', name='other.md', file_id='file-content-b')
        entry = copy.deepcopy(self.entry)
        entry.update(library_file_id=second['library_file_id'], name=second['name'], file_id=second['file_id'])
        self.plan['entries'].append(entry)
        self.snapshot['files'].append(second)
        self.snapshot['folders'][0]['children'].append({
            'kind': 'file', 'name': second['name'], 'library_file_id': second['library_file_id']})

    def test_version_zero_emits_only_a_stable_id_move(self):
        original = copy.deepcopy(self.snapshot)
        ops = operations(self.build())
        self.assertEqual(ops, [{'operation': 'move',
                              'source': {'kind': 'file', 'library_file_id': 'libfile-test-a'},
                              'destination': {'kind': 'folder', 'id': 'folder-bag'}}])
        self.assertEqual(self.snapshot, original)

    def test_unknown_version_uses_actual_backing_content_id(self):
        self.plan['entries'][0]['version'] = None
        self.snapshot['files'][0]['version'] = None
        self.assertEqual(len(operations(self.build())), 1)

    def test_unknown_version_without_backing_id_is_rejected(self):
        self.plan['entries'][0].update(version=None, file_id=None)
        with self.assertRaises((ValueError, TypeError)):
            self.sealed()

    def test_persisted_manifest_receipt_is_required_before_emitting_moves(self):
        self.snapshot['manifest_receipt'] = None
        self.assert_rejected()

    def test_unrelated_manifest_digest_receipt_cannot_authorize_moves(self):
        self.snapshot['manifest_receipt'] = self.receipt(self.sealed())
        self.snapshot['manifest_receipt']['plan_sha256'] = '0' * 64
        self.assert_rejected()

    def test_root_restore_uses_explicit_root_folder_reference(self):
        source = {'id': None, 'path': '/'}
        destination = {'id': 'folder-bag', 'path': self.bag_root + '/archive'}
        self.plan['entries'][0].update(source_folder=source, destination_folder=destination)
        self.snapshot['folders'] = [self.folder(source, []), self.folder(destination, [self.item])]
        self.snapshot['files'][0]['parent'] = destination
        ops = operations(self.build('restore'))
        self.assertEqual(ops[0]['destination'], {'kind': 'folder', 'path': '/'})

    def test_restore_at_original_location_is_a_noop(self):
        self.assertEqual(operations(self.build('restore')), [])

    def test_already_moved_item_is_not_moved_again(self):
        self.add_second()
        self.relocate(0)
        ops = operations(self.build())
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0]['source']['library_file_id'], 'libfile-test-b')

    def test_uncertain_previous_result_blocks_repeating_any_mutation(self):
        self.add_second()
        self.snapshot['uncertain_file_ids'] = ['libfile-test-a']
        self.assert_rejected()
        self.assert_rejected('restore')

    def test_duplicate_stable_id_is_rejected(self):
        self.plan['entries'].append(copy.deepcopy(self.entry))
        with self.assertRaises((ValueError, TypeError)):
            self.sealed()

    def test_duplicate_snapshot_file_ids_are_rejected(self):
        self.snapshot['files'].append(copy.deepcopy(self.snapshot['files'][0]))
        self.assert_rejected()

    def test_missing_current_file_is_not_replaced_by_same_name(self):
        self.snapshot['files'][0]['library_file_id'] = 'libfile-different-same-name'
        self.assert_rejected()

    def test_recreated_original_folder_with_new_id_is_not_silent_restore(self):
        self.relocate()
        self.snapshot['folders'][0]['id'] = 'folder-recreated-with-same-path'
        self.assert_rejected('restore')

    def test_shared_destination_is_rejected_before_exposing_content(self):
        self.snapshot['folders'][1]['is_shared'] = True
        self.assert_rejected()

    def test_manifest_file_itself_cannot_be_a_cleanup_source(self):
        receipt = self.receipt(self.sealed())
        receipt['library_file_id'] = self.item['library_file_id']
        self.snapshot['manifest_receipt'] = receipt
        self.assert_rejected()

    def test_same_name_collision_with_distinct_file_id_is_rejected(self):
        self.snapshot['folders'][1]['children'] = [
            {'kind': 'file', 'name': self.item['name'], 'library_file_id': 'libfile-unrelated'}]
        self.assert_rejected()

    def test_existing_same_name_original_file_blocks_apply_before_move(self):
        self.snapshot['folders'][0]['children'].append({
            'kind': 'file', 'name': self.item['name'],
            'library_file_id': 'libfile-unmoved-same-name'})
        before = copy.deepcopy(self.snapshot)
        self.assert_rejected()
        self.assertEqual(self.snapshot, before)

    def test_existing_same_name_original_folder_blocks_apply_before_move(self):
        self.snapshot['folders'][0]['children'].append({
            'kind': 'folder', 'name': self.item['name'], 'id': 'folder-conflicting-name'})
        self.assert_rejected()

    def test_original_name_casefold_and_unicode_aliases_block_apply(self):
        original = copy.deepcopy(self.snapshot)
        for source_name, conflicting_name in (
                ('Report.md', 'REPORT.MD'),
                ('Résumé.md', 'Re\u0301sume\u0301.md')):
            with self.subTest(source_name=source_name):
                self.snapshot = copy.deepcopy(original)
                self.snapshot['files'][0]['name'] = source_name
                self.snapshot['folders'][0]['children'][0]['name'] = source_name
                self.plan['entries'][0]['name'] = source_name
                self.snapshot['folders'][0]['children'].append({
                    'kind': 'file', 'name': conflicting_name,
                    'library_file_id': 'libfile-normalized-name-collision'})
                self.assert_rejected()

    def test_two_same_name_originals_cannot_bypass_guard_using_different_bags(self):
        self.add_second()
        self.snapshot['files'][1]['name'] = self.item['name']
        self.snapshot['folders'][0]['children'][1]['name'] = self.item['name']
        self.plan['entries'][1]['name'] = self.item['name']
        second_bag = {'id': 'folder-trash',
                      'path': self.bag_root + '/trash/Projects/Notes'}
        self.plan['entries'][1].update(bag='trash', destination_folder=second_bag)
        self.snapshot['folders'].append(self.folder(second_bag, []))
        self.assert_rejected()

    def test_restore_collision_does_not_emit_partial_operations(self):
        self.add_second()
        self.relocate(0)
        self.relocate(1)
        self.snapshot['folders'][0]['children'] = [
            {'kind': 'file', 'name': 'other.md', 'library_file_id': 'libfile-new-user-file'}]
        self.assert_rejected('restore')

    def test_version_change_blocks_apply_and_restore(self):
        self.snapshot['files'][0]['version'] = 1
        self.assert_rejected()
        self.relocate()
        self.assert_rejected('restore')

    def test_changed_content_file_id_blocks_move_even_if_version_unchanged(self):
        self.snapshot['files'][0]['file_id'] = 'file-different-content'
        self.assert_rejected()

    def test_renamed_source_is_not_silently_restored_under_new_name(self):
        self.snapshot['files'][0]['name'] = 'renamed.md'
        self.assert_rejected()
        self.relocate()
        self.assert_rejected('restore')

    def test_third_location_is_not_treated_as_a_failed_move_to_retry(self):
        self.snapshot['files'][0]['parent'] = {'id': 'folder-third', 'path': '/Elsewhere'}
        self.assert_rejected()
        self.assert_rejected('restore')

    def test_source_and_destination_listings_must_be_complete(self):
        for index in (0, 1):
            with self.subTest(folder=index):
                original = self.snapshot['folders'][index]['listing_complete']
                self.snapshot['folders'][index]['listing_complete'] = False
                self.assert_rejected()
                self.snapshot['folders'][index]['listing_complete'] = original

    def test_missing_original_parent_blocks_restore(self):
        self.relocate()
        self.snapshot['folders'] = self.snapshot['folders'][1:]
        self.assert_rejected('restore')

    def test_protected_and_unclassified_artifact_types_are_rejected(self):
        for kind in ('deep_research_report', 'site', 'mounted', None):
            with self.subTest(kind=kind):
                self.snapshot['files'][0]['artifact_type'] = kind
                self.assert_rejected()

    def test_shared_file_is_not_moved_with_owned_file_permissions(self):
        self.snapshot['files'][0]['is_shared'] = True
        self.assert_rejected()

    def test_missing_or_negative_permission_is_not_assumed_authorized(self):
        for key, value in (('access_basis', None), ('access_basis', 'shared_listing'),
                           ('provenance', ''), ('is_shared', None)):
            with self.subTest(key=key, value=value):
                original = self.snapshot['files'][0].get(key)
                self.snapshot['files'][0][key] = value
                self.assert_rejected()
                self.snapshot['files'][0][key] = original

    def test_non_native_file_cannot_enter_native_cleanup(self):
        for provider in ('google_drive', 'mounted', None):
            with self.subTest(provider=provider):
                self.snapshot['files'][0]['provider'] = provider
                self.assert_rejected()

    def test_stale_snapshot_is_not_accepted_for_apply_or_restore(self):
        self.snapshot['captured_at'] = (datetime.now(timezone.utc) - timedelta(minutes=6)).isoformat()
        self.assert_rejected()
        self.assert_rejected('restore')

    def test_manifest_plan_tampering_is_detected(self):
        manifest = self.sealed()
        manifest['plan']['entries'][0]['library_file_id'] = 'libfile-not-approved'
        self.assert_rejected(manifest=manifest)

    def test_bag_destination_cannot_escape_run_or_change_original_subpath(self):
        for path in ('/outside', self.bag_root + '/archive/../escape',
                     self.bag_root + '/archive/Other'):
            with self.subTest(path=path):
                self.plan['entries'][0]['destination_folder']['path'] = path
                with self.assertRaises((ValueError, TypeError)):
                    self.sealed()

    def test_unread_or_preview_items_are_not_accepted(self):
        for status in ('preview', 'metadata', 'partial', 'unread'):
            with self.subTest(status=status):
                self.plan['entries'][0]['read_status'] = status
                with self.assertRaises((ValueError, TypeError)):
                    self.sealed()

    def add_retained(self):
        retained = copy.deepcopy(self.item)
        retained.update(library_file_id='libfile-retained', name='retained.md', version=2,
                        file_id='file-retained-content')
        self.snapshot['files'].append(retained)
        self.snapshot['folders'][0]['children'].append({
            'kind': 'file', 'name': retained['name'], 'library_file_id': retained['library_file_id']})
        entry = self.plan['entries'][0]
        entry['bag'] = 'merge'
        entry['destination_folder']['path'] = self.bag_root + '/merge/Projects/Notes'
        self.snapshot['folders'][1]['path'] = entry['destination_folder']['path']
        entry['retained'] = {'library_file_id': retained['library_file_id'],
                             'version': retained['version'], 'file_id': retained['file_id']}
        return retained

    def test_merge_requires_persisted_retained_item(self):
        self.plan['entries'][0]['bag'] = 'merge'
        self.plan['entries'][0]['destination_folder']['path'] = self.bag_root + '/merge/Projects/Notes'
        with self.assertRaises((ValueError, TypeError)):
            self.sealed()

    def test_verified_retained_item_permits_merge_move_only(self):
        self.add_retained()
        ops = operations(self.build())
        self.assertEqual(len(ops), 1)
        self.assertEqual(ops[0]['operation'], 'move')
        self.assertEqual(ops[0]['source']['library_file_id'], 'libfile-test-a')

    def test_changed_or_missing_retained_item_blocks_merge(self):
        retained = self.add_retained()
        retained['version'] = 3
        self.assert_rejected()
        self.snapshot['files'].pop()
        self.assert_rejected()

    def test_retained_content_inside_a_cleanup_bag_blocks_apply(self):
        retained = self.add_retained()
        self.assertEqual(len(operations(self.build())), 1)
        old_bag = {'id': 'folder-old-bag', 'path': '/_cleanup-bags/earlier-run/trash'}
        retained['parent'] = old_bag
        self.snapshot['folders'][0]['children'].pop()
        self.snapshot['folders'].append(self.folder(old_bag, [retained]))
        with self.assertRaisesRegex(ValueError, 'outside cleanup bags'):
            self.build()

    def test_retained_content_cannot_itself_be_a_cleanup_source(self):
        retained = self.add_retained()
        second = copy.deepcopy(self.entry)
        second.update(library_file_id=retained['library_file_id'], name=retained['name'],
                      version=retained['version'], file_id=retained['file_id'])
        self.plan['entries'].append(second)
        with self.assertRaises((ValueError, TypeError)):
            self.sealed()

    def test_cli_emits_json_without_mutating_inputs_and_refuses_output_overwrite(self):
        with tempfile.TemporaryDirectory(prefix='library-plan-test-') as temp:
            base = Path(temp)
            manifest, snapshot, out = (base / name for name in ('manifest.json', 'snapshot.json', 'request.json'))
            manifest.write_text(json.dumps(self.sealed()), encoding='utf-8')
            current = copy.deepcopy(self.snapshot)
            current['manifest_receipt'] = self.receipt(self.sealed())
            snapshot.write_text(json.dumps(current), encoding='utf-8')
            before = (manifest.read_bytes(), snapshot.read_bytes())
            command = [sys.executable, '-B', str(SKILL / 'scripts' / 'library_plan.py'),
                       '--plan', str(manifest), '--snapshot', str(snapshot),
                       '--direction', 'apply', '--out', str(out)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(operations(json.loads(out.read_text()))), 1)
            self.assertEqual((manifest.read_bytes(), snapshot.read_bytes()), before)
            saved = out.read_bytes()
            collision = subprocess.run(command, capture_output=True, text=True, timeout=15)
            self.assertNotEqual(collision.returncode, 0)
            self.assertEqual(out.read_bytes(), saved)


if __name__ == '__main__':
    unittest.main()
