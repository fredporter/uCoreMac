"""Fixtures for the metadata-only working folder monitor."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from udos_mac.src.file_monitor import (
    FileMonitor,
    bounded,
    configured_roots,
    differences,
    inventory,
    placeholder_target,
)


def entry(identity=(1, 2, 0), *, size=1, modified=1, allocated=512, kind="file"):
    return {
        "identity": list(identity),
        "size": size,
        "modified_ns": modified,
        "allocated_bytes": allocated,
        "type": kind,
    }


class Workspace(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "Docs"
        self.root.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def write(self, relative: str, payload: bytes = b"x") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return path


class ConfiguredRootsTests(Workspace):
    def test_accepts_named_absolute_folders(self) -> None:
        roots = configured_roots(json.dumps({"Docs": str(self.root)}))
        self.assertEqual(roots["Docs"], self.root.resolve())

    def test_rejects_more_than_eight(self) -> None:
        extra = Path(self._tmp.name) / "Other"
        extra.mkdir()
        payload = {f"r{index}": str(self.root if index == 0 else extra) for index in range(9)}
        with self.assertRaises(ValueError):
            configured_roots(json.dumps(payload))

    def test_rejects_overlapping_folders(self) -> None:
        nested = self.root / "nested"
        nested.mkdir()
        with self.assertRaises(ValueError):
            configured_roots(json.dumps({"Docs": str(self.root), "Nested": str(nested)}))

    def test_rejects_home_and_root(self) -> None:
        for candidate in (Path.home(), Path("/")):
            with self.assertRaises(ValueError):
                configured_roots(json.dumps({"Bad": str(candidate)}))

    def test_rejects_a_relative_path(self) -> None:
        with self.assertRaises(ValueError):
            configured_roots(json.dumps({"Docs": "relative/path"}))

    def test_rejects_non_object_json(self) -> None:
        with self.assertRaises(ValueError):
            configured_roots(json.dumps(["not", "a", "map"]))



class InventoryTests(Workspace):
    def test_reads_nested_files_with_metadata_only(self) -> None:
        self.write("a.txt", b"12345")
        self.write("deep/b.md")
        files, placeholders = inventory(self.root)
        self.assertEqual(sorted(files), ["a.txt", "deep/b.md"])
        self.assertEqual(files["a.txt"]["size"], 5)
        self.assertEqual(files["a.txt"]["type"], "file")
        self.assertEqual(placeholders, [])

    def test_skips_hidden_entries_but_records_placeholders(self) -> None:
        self.write("note.txt")
        self.write(".note.txt.icloud", b"")
        self.write(".DS_Store")
        files, placeholders = inventory(self.root)
        self.assertEqual(sorted(files), ["note.txt"])
        self.assertEqual(placeholders, ["note.txt"])

    def test_records_a_bundle_as_a_package_without_descending(self) -> None:
        package = self.root / "Deck.key"
        package.mkdir()
        (package / "index.apxl").write_bytes(b"x" * 10)
        files, _ = inventory(self.root)
        self.assertEqual(files["Deck.key"]["type"], "package")
        self.assertNotIn("Deck.key/index.apxl", files)

    def test_budget_exceeded_is_unavailable_not_partial(self) -> None:
        for name in ("a", "b", "c"):
            self.write(name)
        with self.assertRaises(OSError):
            inventory(self.root, entry_limit=2)

    def test_missing_root_is_unavailable(self) -> None:
        with self.assertRaises(OSError):
            inventory(self.root / "gone")

    def test_placeholder_target_only_matches_icloud_files(self) -> None:
        self.assertEqual(placeholder_target(".note.txt.icloud"), "note.txt")
        self.assertIsNone(placeholder_target(".DS_Store"))
        self.assertIsNone(placeholder_target("note.txt"))
        self.assertIsNone(placeholder_target("..icloud"))


class DifferenceTests(Workspace):
    def test_reports_appeared_changed_and_disappeared(self) -> None:
        before = {"a": entry(), "b": entry(identity=(1, 3, 0))}
        after = {"a": entry(modified=9), "c": entry(identity=(1, 4, 0))}
        kinds = {(event["kind"], event["path"]) for event in differences(before, after)}
        self.assertIn(("changed", "a"), kinds)
        self.assertIn(("disappeared", "b"), kinds)
        self.assertIn(("appeared", "c"), kinds)

    def test_reports_allocation_only_changes(self) -> None:
        before = {"a": entry(allocated=512)}
        after = {"a": entry(allocated=4096)}
        self.assertEqual(differences(before, after), [{"kind": "allocation_changed", "path": "a"}])

    def test_reports_a_unique_same_folder_move(self) -> None:
        before = {"a.bin": entry(identity=(1, 9, 0))}
        after = {"b.bin": entry(identity=(1, 9, 0))}
        events = differences(before, after)
        self.assertEqual(events, [{"kind": "moved", "path": "b.bin", "previous_path": "a.bin"}])

    def test_ambiguous_identities_are_not_reported_as_moves(self) -> None:
        before = {"one/a": entry(identity=(1, 7, 0)), "two/a": entry(identity=(1, 7, 0))}
        after = {"one/b": entry(identity=(1, 7, 0)), "two/b": entry(identity=(1, 7, 0))}
        kinds = {event["kind"] for event in differences(before, after)}
        self.assertNotIn("moved", kinds)

    def test_an_evicted_file_is_not_reported_as_disappeared(self) -> None:
        before = {"note.txt": entry()}
        after: dict = {}
        events = differences(before, after, [], ["note.txt"])
        self.assertEqual(events, [{"kind": "evicted", "path": "note.txt"}])

    def test_a_restored_file_is_reported_as_restored(self) -> None:
        before: dict = {}
        after = {"note.txt": entry()}
        events = differences(before, after, ["note.txt"], [])
        self.assertEqual(events, [{"kind": "restored", "path": "note.txt"}])

    def test_bounded_state_drops_detail_from_the_largest_folder(self) -> None:
        state = {"roots": {"Docs": {"files": {"a": entry()}, "placeholders": []}}, "events": []}
        bounded(state, limit=10)
        self.assertEqual(state["roots"]["Docs"]["state"], "oversized")
        self.assertNotIn("files", state["roots"]["Docs"])



class MonitorTests(Workspace):
    def monitor(self, **kwargs) -> FileMonitor:
        state = Path(self._tmp.name) / "state" / "monitor.json"
        return FileMonitor({"Docs": self.root.resolve()}, state, **kwargs)

    def test_first_scan_establishes_a_baseline_without_events(self) -> None:
        self.write("a.txt")
        monitor = self.monitor()
        monitor.scan()
        folder = monitor.status()["folders"]["Docs"]
        self.assertEqual(folder["state"], "observed")
        self.assertNotIn("files", folder)
        self.assertEqual(monitor.status()["events"], [])

    def test_second_scan_reports_the_change(self) -> None:
        self.write("a.txt")
        monitor = self.monitor()
        monitor.scan()
        self.write("b.txt")
        monitor.scan()
        self.assertIn("appeared", [event["kind"] for event in monitor.status()["events"]])

    def test_failure_preserves_the_baseline_and_marks_it_stale(self) -> None:
        self.write("a.txt")
        monitor = self.monitor()
        monitor.scan()
        moved = self.root.with_name("Docs-moved")
        self.root.rename(moved)
        monitor.scan()
        self.assertEqual(monitor.status()["folders"]["Docs"]["state"], "unavailable")
        state = json.loads(monitor.state_path.read_text(encoding="utf-8"))
        self.assertIn("a.txt", state["roots"]["Docs"]["files"])
        self.assertEqual(state["roots"]["Docs"]["baseline"], "stale")

    def test_recovery_after_an_unavailable_scan_does_not_infer_removals(self) -> None:
        self.write("a.txt")
        self.write("b.txt")
        monitor = self.monitor()
        monitor.scan()
        moved = self.root.with_name("Docs-moved")
        self.root.rename(moved)
        monitor.scan()
        (moved / "b.txt").unlink()
        moved.rename(self.root)
        monitor.scan()
        kinds = [event["kind"] for event in monitor.status()["events"]]
        self.assertNotIn("disappeared", kinds)

    def test_restart_reads_the_previous_baseline(self) -> None:
        self.write("a.txt")
        first = self.monitor()
        first.scan()
        second = self.monitor()
        self.assertEqual(second.status()["folders"]["Docs"]["state"], "observed")
        second.scan()
        self.assertEqual(second.status()["events"], [])

    def test_oversized_state_stays_bounded(self) -> None:
        for index in range(20):
            self.write(f"f{index}.txt", b"x" * 200)
        monitor = self.monitor(limit=600)
        monitor.scan()
        self.assertEqual(monitor.status()["folders"]["Docs"]["state"], "oversized")
        self.assertLessEqual(len(monitor.state_path.read_bytes()), 2000)

    def test_status_caps_review_candidates_at_twenty(self) -> None:
        for index in range(25):
            self.write(f"f{index:02}.txt")
        monitor = self.monitor()
        monitor.scan()
        candidates = monitor.status()["folders"]["Docs"]["review_candidates"]
        self.assertEqual(len(candidates), 20)

    def test_waiting_state_before_the_first_scan(self) -> None:
        self.assertEqual(self.monitor().status()["folders"]["Docs"]["state"], "waiting")

    def test_evicted_count_is_reported(self) -> None:
        self.write("note.txt")
        monitor = self.monitor()
        monitor.scan()
        (self.root / "note.txt").unlink()
        self.write(".note.txt.icloud", b"")
        monitor.scan()
        folders = monitor.status()["folders"]["Docs"]
        self.assertEqual(folders["evicted"], 1)
        self.assertIn("evicted", [event["kind"] for event in monitor.status()["events"]])
