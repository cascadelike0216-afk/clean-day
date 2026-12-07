"""Behavior checks for deep-clean; operates only in temporary directories.

Run from the exported repository with:
    python3 -m unittest discover -s tests -v
Or set CLEANUP_SKILL_ROOT to an installed deep-clean directory.
"""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


def locate_skill():
    configured = os.environ.get("CLEANUP_SKILL_ROOT")
    if configured:
        return Path(configured).resolve()
    for parent in Path(__file__).resolve().parents:
        for candidate in (parent, parent / "skills" / "deep-clean"):
            if (candidate / "scripts" / "bag.py").is_file():
                return candidate
    raise RuntimeError("Set CLEANUP_SKILL_ROOT to the deep-clean directory")


SKILL = locate_skill()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    """Observe path names, kinds and content without following symlinks."""
    result = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            result[rel] = ("link", os.readlink(path))
        elif path.is_file():
            result[rel] = ("file", path.read_bytes())
        elif path.is_dir():
            result[rel] = ("dir",)
    return result


class DeepCleanScripts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="deep-clean-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "target"
        self.root.mkdir()
        self.work = self.base / "work"
        self.work.mkdir()

    def write(self, relative, data=b"reviewed content\n"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def entry(self, relative, bag="archive", **overrides):
        row = {
            "src": relative,
            "bag": bag,
            "sha256": digest((self.root / relative).read_bytes()),
            "reason": "Full content reviewed; superseded working copy.",
            "read_status": "full",
            "evidence": ["Reviewed the complete file against current.md."],
        }
        row.update(overrides)
        if "retained_at" in row and "retained_sha256" not in row:
            retained = self.root / row["retained_at"].split("#", 1)[0]
            row["retained_sha256"] = digest(retained.read_bytes()) if retained.is_file() else digest(b"")
        return row

    def plan(self, entries, **overrides):
        value = {"schema_version": 1, "target_root": str(self.root), "entries": entries}
        value.update(overrides)
        path = self.work / "plan.json"
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def run_cli(self, script, *args, code=0):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        result = subprocess.run(
            [sys.executable, str(SKILL / "scripts" / script), *map(str, args)],
            cwd=self.work,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        self.assertEqual(
            result.returncode, code,
            f"{script} {args}\nstdout: {result.stdout}\nstderr: {result.stderr}",
        )
        if code:
            self.assertTrue(result.stderr.strip(), "Failures must explain the problem on stderr")
        return result

    def apply(self, entries):
        self.run_cli("bag.py", "--plan", self.plan(entries), "--apply")
        manifests = list((self.root / "_cleanup-bags").glob("*/manifest.json"))
        self.assertEqual(len(manifests), 1)
        return manifests[0]

    def symlink(self, link, target, is_dir=False):
        try:
            link.symlink_to(target, target_is_directory=is_dir)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Symlinks unavailable on this host: {exc}")

    def test_default_and_explicit_dry_run_leave_every_path_unchanged(self):
        self.write("이전/검토.md", "검토한 내용입니다.\n".encode())
        plan = self.plan([self.entry("이전/검토.md")])
        before = snapshot(self.base)
        self.run_cli("bag.py", "--plan", plan)
        self.assertEqual(snapshot(self.base), before)
        self.run_cli("bag.py", "--plan", plan, "--dry-run")
        self.assertEqual(snapshot(self.base), before)

    def test_apply_restore_korean_same_names_and_binary_exact_bytes(self):
        payloads = {
            "자료 A/notes.md": "첫 번째 문서의 고유한 내용\n".encode(),
            "자료 B/notes.md": "두 번째 문서의 다른 내용\n".encode(),
            "자료 B/raw.bin": bytes(range(256)) * 19,
        }
        for path, data in payloads.items():
            self.write(path, data)
        manifest = self.apply([self.entry(path) for path in payloads])
        for path, data in payloads.items():
            self.assertFalse((self.root / path).exists())
            self.assertEqual((manifest.parent / "archive" / path).read_bytes(), data)
        self.run_cli("bag.py", "--restore", manifest)
        for path, data in payloads.items():
            self.assertEqual((self.root / path).read_bytes(), data)
            self.assertEqual(digest((self.root / path).read_bytes()), digest(data))

    def test_stale_content_is_rejected_before_any_move(self):
        self.write("a.md")
        second = self.write("b.md")
        plan = self.plan([self.entry("a.md"), self.entry("b.md")])
        second.write_bytes(b"Changed after approval")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_duplicate_source_is_rejected_before_any_move(self):
        self.write("a.md")
        row = self.entry("a.md")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", self.plan([row, dict(row)]), "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_preview_is_not_accepted_as_full_content_review(self):
        self.write("a.md")
        for status in ("preview", "metadata", "unread", "partial"):
            with self.subTest(status=status):
                before = snapshot(self.root)
                plan = self.plan([self.entry("a.md", read_status=status)])
                self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
                self.assertEqual(snapshot(self.root), before)

    def test_missing_evidence_is_rejected(self):
        self.write("a.md")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", self.plan([self.entry("a.md", evidence=[])]), "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_parent_escape_and_absolute_source_are_rejected(self):
        self.write("a.md")
        outside = self.base / "outside.md"
        outside.write_bytes(b"Do not modify")
        for source in ("../outside.md", str(outside)):
            with self.subTest(source=source):
                row = self.entry("a.md", src=source, sha256=digest(outside.read_bytes()))
                before = snapshot(self.base)
                plan = self.plan([row])
                # Only the test's plan.json rewrite is allowed.
                before = snapshot(self.base)
                self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
                self.assertEqual(snapshot(self.base), before)

    def test_symlink_file_is_rejected(self):
        source = self.write("real.md")
        self.symlink(self.root / "link.md", source)
        row = self.entry("real.md", src="link.md")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", self.plan([row]), "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_symlink_parent_is_rejected(self):
        self.write("real/a.md")
        self.symlink(self.root / "alias", self.root / "real", is_dir=True)
        row = self.entry("real/a.md", src="alias/a.md")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", self.plan([row]), "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_symlink_target_root_is_rejected(self):
        self.write("a.md")
        alias = self.base / "alias-target"
        self.symlink(alias, self.root, is_dir=True)
        plan = self.plan([self.entry("a.md")], target_root=str(alias))
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)
        self.run_cli("scan.py", alias, "--out", self.work / "inventory.json", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_unsupported_plan_version_is_rejected(self):
        self.write("a.md")
        before = snapshot(self.root)
        plan = self.plan([self.entry("a.md")], schema_version=999)
        self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_protected_paths_cannot_be_moved(self):
        paths = (
            ".env", ".env.local", "nested/.env.production",
            ".git/config", "node_modules/a.md", ".venv/a.md", "venv/a.md",
            "nested/__pycache__/a.pyc", "_cleanup-bags/old/a.md",
        )
        for path in paths:
            self.write(path)
        for path in paths:
            with self.subTest(path=path):
                before = snapshot(self.root)
                self.run_cli("bag.py", "--plan", self.plan([self.entry(path)]), "--apply", code=1)
                self.assertEqual(snapshot(self.root), before)

    def test_restore_conflict_leaves_other_files_in_the_bag(self):
        self.write("a.md", b"original a")
        self.write("b.md", b"original b")
        manifest = self.apply([self.entry("a.md"), self.entry("b.md")])
        self.write("b.md", b"new user content")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--restore", manifest, code=2)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual((self.root / "b.md").read_bytes(), b"new user content")

    def test_restore_checks_all_hashes_before_moving_anything(self):
        self.write("a.md", b"a")
        self.write("b.md", b"b")
        manifest = self.apply([self.entry("a.md"), self.entry("b.md")])
        (manifest.parent / "archive" / "b.md").write_bytes(b"bag file was changed")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--restore", manifest, code=1)
        self.assertEqual(snapshot(self.root), before)
        self.assertFalse((self.root / "a.md").exists())

    def test_merge_requires_retained_destination(self):
        self.write("a.md")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", self.plan([self.entry("a.md", bag="merge")]), "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_nonexistent_merge_destination_is_rejected(self):
        self.write("a.md")
        before = snapshot(self.root)
        plan = self.plan([self.entry("a.md", bag="merge", retained_at="missing.md#saved")])
        self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_merge_keeps_the_retained_document_in_place(self):
        self.write("old.md", b"unique useful explanation")
        current = self.write("current.md", b"# Saved\nunique useful explanation\n")
        manifest = self.apply([self.entry("old.md", bag="merge", retained_at="current.md#saved")])
        self.assertEqual(current.read_bytes(), b"# Saved\nunique useful explanation\n")
        self.assertEqual((manifest.parent / "merge" / "old.md").read_bytes(), b"unique useful explanation")
        self.run_cli("bag.py", "--restore", manifest)
        self.assertEqual((self.root / "old.md").read_bytes(), b"unique useful explanation")
        self.assertEqual(current.read_bytes(), b"# Saved\nunique useful explanation\n")

    def test_retained_document_cannot_be_in_the_move_plan(self):
        self.write("old.md", b"unique useful explanation")
        self.write("current.md", b"# Saved\nunique useful explanation\n")
        entries = [self.entry("old.md", bag="merge", retained_at="current.md#saved"), self.entry("current.md")]
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", self.plan(entries), "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_changed_retained_content_is_rejected_before_any_move(self):
        self.write("old.md", b"unique useful explanation")
        current = self.write("current.md", b"# Saved\nunique useful explanation\n")
        plan = self.plan([self.entry("old.md", bag="merge", retained_at="current.md#saved")])
        current.write_bytes(b"# Saved\nSomeone removed the salvaged information.\n")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_retained_location_requires_a_content_hash(self):
        self.write("old.md", b"unique useful explanation")
        self.write("current.md", b"# Saved\nunique useful explanation\n")
        row = self.entry("old.md", bag="merge", retained_at="current.md#saved")
        row.pop("retained_sha256")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", self.plan([row]), "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_scan_cannot_write_inside_target(self):
        self.write("a.md")
        before = snapshot(self.root)
        self.run_cli("scan.py", self.root, "--out", self.root / "inventory.json", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_scan_binary_utf8_errors_duplicates_and_read_boundaries(self):
        binary = bytes(range(256)) * 32
        self.write("사진.bin", binary)
        self.write("invalid.txt", b"valid header\n\xff\xfe\x80\n")
        self.write("copy-one.md", b"same content\n")
        self.write("nested/copy-two.md", b"same content\n")
        self.write("long.txt", b"a" * (2 * 1024 * 1024))
        output = self.work / "inventory.json"
        before = snapshot(self.root)
        self.run_cli("scan.py", self.root, "--out", output)
        self.assertEqual(snapshot(self.root), before)
        inventory = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(inventory["schema_version"], 1)
        rows = {row["path"]: row for row in inventory["files"]}
        self.assertEqual(rows["사진.bin"]["sha256"], digest(binary))
        self.assertEqual(rows["사진.bin"]["read_status"], "metadata")
        self.assertFalse(rows["사진.bin"]["content_complete"])
        self.assertNotIn("preview", rows["사진.bin"])
        self.assertTrue(rows["invalid.txt"]["decode_errors"])
        self.assertFalse(rows["invalid.txt"]["content_complete"])
        self.assertEqual(rows["long.txt"]["read_status"], "preview")
        self.assertFalse(rows["long.txt"]["content_complete"])
        self.assertLess(len(rows["long.txt"]["preview"]), 2 * 1024 * 1024)
        groups = [set(group) for group in inventory["duplicate_groups"]]
        self.assertIn({"copy-one.md", "nested/copy-two.md"}, groups)
        self.assertTrue(all("priority_hints" in row for row in rows.values()))
        self.assertFalse(inventory["errors"])

    def test_scan_protected_files_and_symlinks_do_not_enter_inventory(self):
        self.write("normal.md", b"public")
        protected = (
            ".env", ".env.local", "nested/.env.private", ".git/config",
            "node_modules/a.md", ".venv/a.md", "venv/a.md",
            "nested/__pycache__/a.md", "_cleanup-bags/old/a.md",
        )
        for path in protected:
            self.write(path, b"DO_NOT_SCAN_PRIVATE_SENTINEL")
        self.symlink(self.root / "alias.md", self.root / "normal.md")
        output = self.work / "inventory.json"
        self.run_cli("scan.py", self.root, "--out", output)
        raw = output.read_text(encoding="utf-8")
        inventory = json.loads(raw)
        paths = {row["path"] for row in inventory["files"]}
        self.assertEqual(paths, {"normal.md"})
        self.assertNotIn("DO_NOT_SCAN_PRIVATE_SENTINEL", raw)
        self.assertTrue(inventory["skipped"])

    def test_manifest_tampering_is_rejected_before_restore(self):
        self.write("a.md")
        manifest = self.apply([self.entry("a.md")])
        original = json.loads(manifest.read_text(encoding="utf-8"))
        bad = json.loads(json.dumps(original))
        bad["entries"][0]["dst"] = "../../outside.md"
        manifest.write_text(json.dumps(bad), encoding="utf-8")
        before = snapshot(self.base)
        self.run_cli("bag.py", "--restore", manifest, code=1)
        self.assertEqual(snapshot(self.base), before)

    def test_manifest_root_rebinding_is_rejected(self):
        self.write("a.md")
        manifest = self.apply([self.entry("a.md")])
        other = self.base / "unrelated"
        other.mkdir()
        (other / "a.md").write_bytes(b"unrelated important file")
        value = json.loads(manifest.read_text(encoding="utf-8"))
        value["target_root"] = str(other)
        manifest.write_text(json.dumps(value), encoding="utf-8")
        before = snapshot(self.base)
        self.run_cli("bag.py", "--restore", manifest, code=1)
        self.assertEqual(snapshot(self.base), before)

    def import_bag(self):
        # The script's own stdlib-only sibling imports may use its directory.
        script_dir = str(SKILL / "scripts")
        sys.path.insert(0, script_dir)
        self.addCleanup(lambda: sys.path.remove(script_dir))
        spec = importlib.util.spec_from_file_location("deep_clean_bag_under_test", SKILL / "scripts" / "bag.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_interruption_during_second_move_is_recoverable(self):
        self.write("a.md", b"first")
        self.write("b.md", b"second")
        plan_path = self.plan([self.entry("a.md"), self.entry("b.md")])
        bag = self.import_bag()
        real_rename = bag._rename_noreplace
        calls = 0

        def interrupt_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("Injected interruption before second move")
            return real_rename(*args, **kwargs)

        with mock.patch.object(bag, "_rename_noreplace", side_effect=interrupt_second):
            with self.assertRaises(Exception):
                bag.execute_plan(bag.load_plan(plan_path), apply=True)
        manifests = list((self.root / "_cleanup-bags").glob("*/manifest.json"))
        self.assertEqual(len(manifests), 1, "Manifest must exist before the first move")
        self.assertFalse((self.root / "a.md").exists())
        self.assertTrue((self.root / "b.md").exists())
        self.run_cli("bag.py", "--restore", manifests[0])
        self.assertEqual((self.root / "a.md").read_bytes(), b"first")
        self.assertEqual((self.root / "b.md").read_bytes(), b"second")

    def test_interruption_after_move_before_journal_write_is_recoverable(self):
        self.write("a.md", b"recover this exact content")
        plan_path = self.plan([self.entry("a.md")])
        bag = self.import_bag()
        real_append = bag._append_event

        def fail_when_file_moved(*args, **kwargs):
            if not (self.root / "a.md").exists():
                raise OSError("Injected interruption after move, before journal write")
            return real_append(*args, **kwargs)

        with mock.patch.object(bag, "_append_event", side_effect=fail_when_file_moved):
            with self.assertRaises(Exception):
                bag.execute_plan(bag.load_plan(plan_path), apply=True)
        manifests = list((self.root / "_cleanup-bags").glob("*/manifest.json"))
        self.assertEqual(len(manifests), 1)
        self.assertFalse((self.root / "a.md").exists())
        self.run_cli("bag.py", "--restore", manifests[0])
        self.assertEqual((self.root / "a.md").read_bytes(), b"recover this exact content")

    def test_move_backend_never_overwrites_an_existing_destination(self):
        source = self.write("source.md", b"source value")
        destination = self.write("destination.md", b"different destination value")
        bag = self.import_bag()
        before = snapshot(self.root)
        with self.assertRaises(bag.Conflict):
            bag._rename_noreplace(source, destination, digest(b"source value"))
        self.assertEqual(snapshot(self.root), before)

    @unittest.skipUnless(os.name == "posix", "POSIX lock contention check")
    def test_second_process_cannot_apply_while_operation_lock_is_held(self):
        self.write("a.md")
        plan = self.plan([self.entry("a.md")])
        (self.root / "_cleanup-bags").mkdir()
        bag = self.import_bag()
        with bag._lock(self.root):
            before = snapshot(self.root)
            self.run_cli("bag.py", "--plan", plan, "--apply", code=2)
            self.assertEqual(snapshot(self.root), before)
        # Closing the lock descriptor must release it for the next operation.
        self.run_cli("bag.py", "--plan", plan, "--apply")

    def test_interrupted_restore_can_resume_without_overwriting(self):
        self.write("a.md", b"first")
        self.write("b.md", b"second")
        manifest = self.apply([self.entry("a.md"), self.entry("b.md")])
        bag = self.import_bag()
        real_rename = bag._rename_noreplace
        calls = 0

        def interrupt_second(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("Injected interruption during restore")
            return real_rename(*args, **kwargs)

        with mock.patch.object(bag, "_rename_noreplace", side_effect=interrupt_second):
            with self.assertRaises(bag.Invalid):
                bag.restore_manifest(manifest)
        self.assertEqual((self.root / "a.md").read_bytes(), b"first")
        self.assertFalse((self.root / "b.md").exists())
        self.run_cli("bag.py", "--restore", manifest)
        self.assertEqual((self.root / "a.md").read_bytes(), b"first")
        self.assertEqual((self.root / "b.md").read_bytes(), b"second")

    def test_scan_output_collision_does_not_overwrite(self):
        self.write("a.md")
        output = self.work / "inventory.json"
        output.write_bytes(b"existing important output")
        self.run_cli("scan.py", self.root, "--out", output, code=2)
        self.assertEqual(output.read_bytes(), b"existing important output")

    def test_malformed_plan_fails_without_target_changes(self):
        self.write("a.md")
        plan = self.work / "plan.json"
        plan.write_text("{invalid JSON", encoding="utf-8")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", plan, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_near_limit_plan_cannot_create_an_unreadable_restore_manifest(self):
        self.write("a.md", b"must remain at original path")
        row = self.entry("a.md", reason="")
        plan_value = {"schema_version": 1, "target_root": str(self.root), "entries": [row]}
        size_without_reason = len(json.dumps(plan_value).encode("utf-8"))
        row["reason"] = "x" * (8 * 1024 * 1024 - 1 - size_without_reason)
        raw = json.dumps(plan_value).encode("utf-8")
        self.assertEqual(len(raw), 8 * 1024 * 1024 - 1)
        plan_path = self.work / "near-limit-plan.json"
        plan_path.write_bytes(raw)
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", plan_path, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)

    def test_plan_limit_counts_utf8_bytes_not_characters(self):
        self.write("a.md")
        row = self.entry("a.md", reason="가" * (8 * 1024 * 1024 // 3 + 1))
        value = {"schema_version": 1, "target_root": str(self.root), "entries": [row]}
        text = json.dumps(value, ensure_ascii=False)
        self.assertLess(len(text), 8 * 1024 * 1024)
        self.assertGreater(len(text.encode("utf-8")), 8 * 1024 * 1024)
        plan_path = self.work / "utf8-limit-plan.json"
        plan_path.write_text(text, encoding="utf-8")
        before = snapshot(self.root)
        self.run_cli("bag.py", "--plan", plan_path, "--apply", code=1)
        self.assertEqual(snapshot(self.root), before)


if __name__ == "__main__":
    unittest.main()
