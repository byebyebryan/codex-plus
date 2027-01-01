"""Cache admission, view ranking, generation safety and forward recovery."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from codex_plus.reports import store as store_module
from codex_plus.reports.config import Config
from codex_plus.reports.store import CACHE_OWNER, OWNER, Store, read_json


START = datetime(2030, 1, 1, tzinfo=timezone.utc)


def date(day):
    return (START + timedelta(days=day)).isoformat(timespec="microseconds")


class RotationTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.config = Config(self.root / "library", cache_rotation_enabled=True, max_report_age_days=60,
                             max_store_reports=3, max_store_bytes=50, max_bundle_bytes=50)
        self.store = Store(self.config)
        self.source = self.root / "index.html"
        self.source.write_text("<p>test</p>")

    def publish(self, title, day=0, *, publisher=None, **options):
        with patch.object(store_module, "timestamp", return_value=date(day)):
            return (publisher or self.store).publish(self.source, title, **options)

    def view(self, report, day):
        with patch.object(store_module, "timestamp", return_value=date(day)):
            self.store.record_view(report["report_id"], report["created_at"])

    def ids(self):
        return {r["report_id"] for r in self.store.list()["reports"]}

    def test_default_cache_keeps_reports_until_day_100_then_rotates_on_publish(self):
        self.store = Store(Config(self.root / "library", cache_rotation_enabled=True))
        first = self.publish("First")
        self.assertEqual(first["retention"]["eligible_at"], date(100))
        self.assertIn("after 100 days", (self.store.root / "public/index.html").read_text())
        second = self.publish("Second", 61)
        self.assertEqual(second["rotation"]["age"], 0)
        with patch.object(store_module, "timestamp", return_value=date(99)):
            preview = self.store.preview_rotation()
            self.assertEqual(preview["limits"], {"max_age_days": 100, "bytes": 10 * 1024**3, "reports": 1000})
            self.assertEqual(preview["victims"], [])
            due = self.store.preview_rotation(as_of=date(100))
            self.assertEqual([v["report_id"] for v in due["victims"]], [first["report_id"]])
            self.assertEqual(self.ids(), {first["report_id"], second["report_id"]})
        third = self.publish("Third", 100)
        self.assertEqual(third["rotation"], {"age": 1, "capacity": 0, "removed_bytes": first["byte_count"]})
        self.assertEqual(self.ids(), {second["report_id"], third["report_id"]})

    def test_exact_fit_then_pressure_makes_space_and_keeps_most_recent_view(self):
        first = self.publish("First", 0)
        middle = self.publish("Middle", 1)
        last = self.publish("Last", 2)
        self.assertEqual(self.store.list()["total"], 3)
        self.view(first, 3)
        new = self.publish("New", 4)
        self.assertEqual(new["rotation"], {"age": 0, "capacity": 2, "removed_bytes": 22})
        self.assertEqual(self.ids(), {new["report_id"], first["report_id"]})
        self.assertEqual(self.store.doctor()["capacity"]["identities"]["used"], 2)
        for evicted in (middle, last):
            self.assertFalse(Path(evicted["snapshot_path"]).exists())

    def test_corrupt_view_uses_publication_time_when_rotation_needs_capacity(self):
        first = self.publish("First", 0)
        middle = self.publish("Middle", 1)
        last = self.publish("Last", 2)
        self.view(first, 3)
        self.view(middle, 4)
        first_view = self.store._view_path(first["report_id"])
        corrupt = b'{"created_at":'
        first_view.write_bytes(corrupt)

        self.assertEqual(self.store.doctor()["gaps"], [
            {"report_id": first["report_id"], "state": "invalid_view_record"},
        ])
        self.assertEqual(first_view.read_bytes(), corrupt)
        added = self.publish("Added", 5)
        self.assertEqual(added["rotation"], {"age": 0, "capacity": 2, "removed_bytes": 22})
        self.assertEqual(self.ids(), {middle["report_id"], added["report_id"]})
        self.assertFalse(Path(first["snapshot_path"]).exists())
        self.assertFalse(Path(last["snapshot_path"]).exists())
        self.assertFalse(first_view.exists())
        self.assertEqual(self.store.doctor()["gaps"], [])

    def test_a_new_view_replaces_bad_owned_records(self):
        report = self.publish("Report")
        self.view(report, 1)
        path = self.store._view_path(report["report_id"])
        gap = {"report_id": report["report_id"], "state": "invalid_view_record"}
        bad_timestamp = store_module.canonical({"created_at": date(0), "viewed_at": "invalid"})
        for day, corrupt in enumerate((b"\xff", b"[]", bad_timestamp,
                                       b"x" * (store_module.MAX_VIEW_RECORD + 1)), 2):
            with self.subTest(day=day):
                path.write_bytes(corrupt)
                self.assertEqual(self.store.doctor()["gaps"], [gap])
                self.assertEqual(path.read_bytes(), corrupt)
                self.view(report, day)
                self.assertEqual(read_json(path), {"created_at": date(0), "viewed_at": date(day)})
                self.assertEqual(self.store.doctor()["gaps"], [])

    def test_an_unsafe_view_record_is_diagnosed_and_remains_protected(self):
        first = self.publish("First")
        self.publish("Middle", 1)
        self.publish("Last", 2)
        self.view(first, 3)
        path = self.store._view_path(first["report_id"])
        external_view = self.root / "outside-view.json"
        path.rename(external_view)
        before = external_view.read_bytes()
        path.symlink_to(external_view)

        self.assertEqual(self.store.doctor()["gaps"], [
            {"report_id": first["report_id"], "state": "unavailable_view_record"},
        ])
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.view(first, 4)
        added = self.publish("Added", 5)
        self.assertEqual(added["rotation"], {"age": 0, "capacity": 2, "removed_bytes": 22})
        self.assertEqual(self.store.list()["total"], 2)
        self.assertFalse(Path(first["snapshot_path"]).exists())
        self.assertFalse(self.store.cache_operation.exists())
        self.assertTrue(path.is_symlink())
        self.assertEqual(external_view.read_bytes(), before)
        self.assertEqual(self.store.doctor()["gaps"], [
            {"report_id": first["report_id"], "state": "orphaned_view_record"},
        ])

    def test_age_rotation_repair_reports_committed_report_and_exact_effects(self):
        first = self.publish("Old", 0)
        retained = self.publish("Current", 50)
        sidecar = self.store._view_path(first["report_id"])
        sidecar.mkdir(parents=True)
        with patch.object(self.store, "rebuild", side_effect=OSError("simulated catalog failure")):
            with self.assertRaisesRegex(OSError, "catalog failure"):
                self.publish("New", 61)

        self.assertFalse(Path(first["snapshot_path"]).exists())
        candidate = next(row for row in self.store.list()["reports"] if row["title"] == "New")
        self.assertTrue(self.store.doctor()["cache_rotation"]["pending"])
        result = self.store.repair(apply=True)
        self.assertEqual(result["cache_recovery"], {
            "state": "cache-rotation-completed",
            "committed_report_id": candidate["report_id"],
            "rotation": {"age": 1, "capacity": 0, "removed_bytes": 11},
        })
        self.assertIn("cache-rotation-completed", result["repaired"])
        self.assertEqual(result["remaining"]["catalog"], "current")
        self.assertFalse(result["remaining"]["cache_rotation"]["pending"])
        self.assertEqual(self.ids(), {retained["report_id"], candidate["report_id"]})
        self.assertTrue(sidecar.is_dir())
        self.assertEqual(self.publish("Another", 62)["publication"], "created")
        self.assertNotIn("cache_recovery", self.store.repair(apply=True))

    def test_manual_delete_finishes_with_an_unavailable_view_entry(self):
        report = self.publish("Report")
        path = self.store._view_path(report["report_id"])
        path.mkdir(parents=True)
        sentinel = path / "sentinel"
        sentinel.write_text("keep")
        result = self.store.delete(report["report_id"])
        self.assertEqual(result["state"], "deleted")
        self.assertEqual(self.store.doctor()["catalog"], "current")
        self.assertEqual(self.store.doctor()["gaps"], [
            {"report_id": report["report_id"], "state": "orphaned_view_record"},
        ])
        self.assertFalse(Path(report["snapshot_path"]).exists())
        self.assertEqual(sentinel.read_text(), "keep")

    def test_unsafe_view_directory_is_advisory_for_publishing(self):
        first = self.publish("First")
        self.publish("Second", 1)
        self.publish("Third", 2)
        access = self.store.root / "access"
        outside = self.root / "outside"
        outside.mkdir()
        access.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.store.doctor()["gaps"], [{"state": "unavailable_view_directory"}])
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.view(first, 3)
        self.assertEqual(self.publish("Fourth", 4)["rotation"]["capacity"], 2)
        self.assertFalse(self.store.doctor()["cache_rotation"]["pending"])
        self.assertTrue(access.is_symlink())
        self.assertEqual(list(outside.iterdir()), [])

    def test_unsuitable_metadata_paths_and_wrap_errors_do_not_leak_descriptors(self):
        report = self.publish("Report")
        path = self.store._view_path(report["report_id"])
        path.mkdir(parents=True)
        descriptors = Path("/proc/self/fd")
        before = len(list(descriptors.iterdir()))
        for day in range(1, 6):
            with self.assertRaisesRegex(ValueError, "unsafe report metadata"):
                self.view(report, day)
            self.assertEqual(self.store.doctor()["gaps"], [
                {"report_id": report["report_id"], "state": "unavailable_view_record"},
            ])
        self.assertEqual(len(list(descriptors.iterdir())), before)

        with patch.object(store_module.os, "fdopen", side_effect=OSError("simulated wrap failure")):
            with self.assertRaisesRegex(OSError, "wrap failure"):
                read_json(self.store.marker)
        self.assertEqual(len(list(descriptors.iterdir())), before)

    def test_byte_pressure_and_headroom_even_at_low_count(self):
        self.store = Store(replace(self.config, max_store_reports=100))
        self.source.write_text("A" * 20)
        first = self.publish("First", 0)
        self.source.write_text("B" * 30)
        second = self.publish("Second", 1)
        self.assertEqual(self.store.doctor()["capacity"]["bytes"]["used"], 50)
        self.source.write_text("C" * 25)
        third = self.publish("Third", 2)
        self.assertEqual(self.ids(), {third["report_id"]})
        self.assertEqual(third["rotation"], {"age": 0, "capacity": 2, "removed_bytes": 50})
        self.assertFalse(Path(first["snapshot_path"]).exists())
        self.assertFalse(Path(second["snapshot_path"]).exists())

    def test_headroom_is_best_effort_when_an_incoming_bundle_needs_the_full_cap(self):
        self.publish("First", 0)
        self.source.write_text("A" * 50)
        new = self.publish("New", 1)
        self.assertEqual(new["byte_count"], 50)
        self.assertEqual(self.ids(), {new["report_id"]})

    def test_passive_expiry_uses_age_and_earlier_deadline_even_when_recently_viewed(self):
        age = self.publish("Age", 0)
        due = self.publish("Deadline", 3, expires_at=date(55))
        self.assertEqual(due["retention"]["eligible_at"], date(55))
        self.view(age, 58)
        self.view(due, 59)
        with patch.object(store_module, "timestamp", return_value=date(60)):
            self.assertEqual(self.store.doctor()["expiry"]["eligible"], 2)
            self.assertEqual(self.ids(), {age["report_id"], due["report_id"]})
        with self.assertRaisesRegex(ValueError, "due for rotation"):
            self.publish("Age", 60)
        self.assertEqual(self.store.list()["total"], 2)
        new = self.publish("New", 60)
        self.assertEqual(new["rotation"], {"age": 2, "capacity": 0, "removed_bytes": 22})
        self.assertEqual(self.ids(), {new["report_id"]})
        again = self.publish("Age", 61)
        self.assertEqual(again["report_id"], age["report_id"])
        self.assertNotEqual(again["created_at"], age["created_at"])
        self.view(age, 62)  # A delayed request for a prior generation.
        self.assertFalse(self.store._view_path(age["report_id"]).exists())
        self.assertEqual(again["retention"]["eligible_at"], date(121))

    def test_reuse_is_non_mutating_even_if_an_unrelated_report_is_due(self):
        due = self.publish("Due", 0)
        retained = self.publish("Retained", 30)
        catalog = self.config.data_root / "public/index.html"
        original = catalog.stat().st_mtime_ns
        receipt = self.publish("Retained", 61)
        self.assertEqual(receipt["publication"], "reused")
        self.assertEqual(receipt["created_at"], retained["created_at"])
        self.assertEqual(catalog.stat().st_mtime_ns, original)
        self.assertEqual(self.ids(), {due["report_id"], retained["report_id"]})

    def test_invalid_disk_full_and_copy_failure_never_evict(self):
        first = self.publish("First", 0)
        with self.assertRaisesRegex(ValueError, "in the future"):
            self.publish("Expired", 61, expires_at=date(60))
        with patch.object(shutil, "disk_usage", return_value=shutil._ntuple_diskusage(64, 64, 0)):
            with self.assertRaisesRegex(ValueError, "disk space"):
                self.publish("Disk full", 61)
        with patch.object(self.store, "_copy_bundle", side_effect=OSError("simulated copy error")):
            with self.assertRaisesRegex(OSError, "copy error"):
                self.publish("Copy failed", 61)
        self.assertEqual(self.ids(), {first["report_id"]})
        self.assertFalse(self.store.cache_operation.exists())
        self.assertEqual(self.store.reservations(), [])

    def test_repair_recovers_a_crash_during_first_stage_reservation(self):
        first = self.publish("Resident")
        stage = self.store.root / "staging" / ("a" * 32)
        stage.mkdir(mode=0o700)
        (stage / (".write-" + "b" * 32)).write_text("partial")
        self.assertTrue(self.store.repair(apply=True)["applied"])
        self.assertFalse(stage.exists())
        self.assertEqual(self.ids(), {first["report_id"]})
        self.assertEqual(self.publish("Next", 1)["publication"], "created")

    def test_stage_readback_detects_damage_before_publication(self):
        first = self.publish("Resident")
        copy = self.store._copy_bundle

        def damaged_copy(stage, *args):
            copy(stage, *args)
            (stage / "bundle/index.html").write_text("x" * 11)

        with patch.object(self.store, "_copy_bundle", damaged_copy):
            with self.assertRaisesRegex(ValueError, "integrity"):
                self.publish("Candidate", 61)
        self.assertEqual(self.ids(), {first["report_id"]})
        self.assertFalse(self.store.cache_operation.exists())

    def test_append_before_rename_aborts_without_touching_victims(self):
        first = self.publish("First", 0)
        original = Path.rename

        def fail_before_rename(source, target):
            if source.name == "bundle":
                raise OSError("simulated failure before rename")
            return original(source, target)

        with patch.object(Path, "rename", fail_before_rename):
            with self.assertRaisesRegex(OSError, "before rename"):
                self.publish("Never visible", 61)
        self.assertTrue(self.store.doctor()["cache_rotation"]["pending"])
        with self.assertRaisesRegex(ValueError, "repair --apply"):
            self.publish("Other", 62)
        result = self.store.repair(apply=True)
        self.assertIn("unpublished-cache-candidate", result["repaired"])
        self.assertEqual(result["cache_recovery"], {"state": "unpublished-cache-candidate"})
        self.assertEqual(self.ids(), {first["report_id"]})
        self.assertFalse(self.store.cache_operation.exists())
        self.assertEqual(self.store.reservations(), [])

    def test_failure_after_rename_before_metadata_recovers_and_finishes_rotation(self):
        first = self.publish("First", 0)
        save = self.store.save

        def fail_metadata(record):
            if record["snapshot"]["title"] == "Candidate":
                raise OSError("simulated candidate commit failure")
            save(record)

        with patch.object(self.store, "save", fail_metadata):
            with self.assertRaisesRegex(OSError, "commit failure"):
                self.publish("Candidate", 61)
        self.assertEqual(self.ids(), {first["report_id"]})
        self.assertTrue(self.store.cache_operation.exists())
        self.store.repair(apply=True)
        self.assertEqual([r["title"] for r in self.store.list()["reports"]], ["Candidate"])
        self.assertFalse(Path(first["snapshot_path"]).exists())

    def test_interrupted_victim_cleanup_resumes_exact_plan(self):
        first = self.publish("First", 0)
        second = self.publish("Second", 1)
        last = self.publish("Last", 2)
        remove = self.store._reap_removed

        def fail_one_victim(record, reason):
            if record["report_id"] == second["report_id"]:
                raise OSError("simulated metadata reap failure")
            remove(record, reason)

        with patch.object(self.store, "_reap_removed", fail_one_victim):
            with self.assertRaisesRegex(OSError, "reap failure"):
                self.publish("Candidate", 3)
        self.assertFalse(Path(first["snapshot_path"]).exists())
        self.assertEqual(self.store.record(second["report_id"])["state"], "deleted")
        self.view(last, 4)  # Pending mutation is fenced.
        self.assertFalse(self.store._view_path(last["report_id"]).exists())
        candidate = next(row for row in self.store.list()["reports"] if row["title"] == "Candidate")
        result = self.store.repair(apply=True)
        self.assertEqual(result["cache_recovery"], {
            "state": "cache-rotation-completed",
            "committed_report_id": candidate["report_id"],
            "rotation": {"age": 0, "capacity": 2, "removed_bytes": 22},
        })
        self.assertEqual({r["title"] for r in self.store.list()["reports"]}, {"Last", "Candidate"})
        self.assertFalse(self.store.cache_operation.exists())

    def test_exact_activation_owner_fence_and_deactivation_preserve_survivors(self):
        legacy = Store(replace(self.config, cache_rotation_enabled=False, max_store_reports=5, max_store_bytes=60))
        reports = [self.publish(str(i), i, publisher=legacy) for i in range(4)]
        with patch.object(store_module, "timestamp", return_value=date(4)):
            preview = self.store.preview_rotation()
            self.assertEqual(preview["projected"]["reports"], 2)
            fourth = self.publish("Another", 4, publisher=legacy)
            with self.assertRaisesRegex(ValueError, "plan changed"):
                self.store.activate_rotation(preview["plan_digest"])
            self.assertEqual(read_json(legacy.marker), OWNER)
            self.assertEqual(legacy.list()["total"], 5)
            preview = self.store.preview_rotation()
            chosen = {v["report_id"] for v in preview["victims"]}
            result = self.store.activate_rotation(preview["plan_digest"])
        self.assertEqual(result["rotation"]["capacity"], 3)
        self.assertEqual(chosen, {r["report_id"] for r in reports[:3]})
        self.assertEqual(self.ids(), {reports[3]["report_id"], fourth["report_id"]})
        self.assertEqual(read_json(legacy.marker), CACHE_OWNER)
        with self.assertRaisesRegex(ValueError, "ownership differ"):
            self.publish("Old writer", 4, publisher=legacy)
        self.view(fourth, 6)
        self.assertTrue(self.store._view_path(fourth["report_id"]).exists())
        legacy.deactivate_rotation()
        self.assertEqual(read_json(legacy.marker), OWNER)
        self.assertEqual(self.ids(), {reports[3]["report_id"], fourth["report_id"]})
        self.assertFalse((legacy.root / "access").exists())
        self.assertEqual(self.publish("Old writer", 7, publisher=legacy)["publication"], "created")

    def test_missing_survivor_blocks_activation_before_any_loss(self):
        legacy = Store(replace(self.config, cache_rotation_enabled=False))
        first = self.publish("First", 0, publisher=legacy)
        last = self.publish("Missing", 1, publisher=legacy)
        shutil.rmtree(last["snapshot_path"])
        with self.assertRaisesRegex(ValueError, "inventory differs"):
            self.store.preview_rotation()
        self.assertTrue(Path(first["snapshot_path"]).is_dir())
        self.assertEqual(read_json(legacy.marker), OWNER)

    def test_activation_requires_finishing_interrupted_legacy_expiry(self):
        legacy = Store(replace(self.config, cache_rotation_enabled=False))
        first = self.publish("Explicit deadline", 0, expires_at=date(1), publisher=legacy)
        self.assertNotIn("retention", self.store.get(first["report_id"]))
        with patch.object(store_module, "timestamp", return_value=date(2)):
            with patch.object(legacy, "_reap_removed", side_effect=OSError("simulated interrupted expiry")):
                self.assertEqual(len(legacy.expire(apply=True)["failures"]), 1)
            with self.assertRaisesRegex(ValueError, "finish legacy expiry"):
                self.store.preview_rotation()
            self.assertEqual(read_json(legacy.marker), OWNER)
            self.assertEqual(legacy.expire(apply=True)["expired"], [first["report_id"]])
            plan = self.store.preview_rotation()
            self.store.activate_rotation(plan["plan_digest"])
        self.assertEqual(self.store.doctor()["capacity"]["identities"]["used"], 0)

    def test_activation_failure_after_fence_repairs_without_reranking(self):
        legacy = Store(replace(self.config, cache_rotation_enabled=False))
        first = self.publish("First", 0, publisher=legacy)
        with patch.object(store_module, "timestamp", return_value=date(61)):
            plan = self.store.preview_rotation()
            with patch.object(self.store, "_delete_locked", side_effect=OSError("simulated trim failure")):
                with self.assertRaisesRegex(OSError, "trim failure"):
                    self.store.activate_rotation(plan["plan_digest"])
        with self.assertRaisesRegex(ValueError, "ownership differ"):
            self.publish("Old writer", 61, publisher=legacy)
        self.assertTrue(Path(first["snapshot_path"]).exists())
        self.store.repair(apply=True)
        self.assertEqual(read_json(self.store.marker), CACHE_OWNER)
        self.assertEqual(self.ids(), set())

    def test_concurrent_publishes_respect_quota_and_preserve_manual_tombstones(self):
        first = self.publish("Manually deleted")
        self.store.delete(first["report_id"])
        with patch.object(store_module, "timestamp", return_value=date(1)):
            with ThreadPoolExecutor(max_workers=4) as workers:
                receipts = list(workers.map(lambda i: self.store.publish(self.source, str(i)), range(8)))
        self.assertEqual(len(receipts), 8)
        capacity = self.store.doctor()["capacity"]
        self.assertLessEqual(capacity["reports"]["used"], 3)
        self.assertEqual(capacity["identities"]["used"], capacity["reports"]["used"] + 1)
        self.assertEqual(self.store.record(first["report_id"])["state"], "deleted")

    def test_metadata_limit_rejects_before_eviction(self):
        first = self.publish("First")
        with patch.object(store_module, "MAX_IDENTITIES", 1):
            with self.assertRaisesRegex(ValueError, "metadata history is full"):
                self.publish("Second", 61)
        self.assertEqual(self.ids(), {first["report_id"]})


if __name__ == "__main__":
    unittest.main()
