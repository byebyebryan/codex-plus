"""Owner-only impact analysis for a running report cache."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import fcntl
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from codex_plus.reports import cli, rotation
from codex_plus.reports.config import Config
from codex_plus.reports.store import Store


def instant(day):
    return (datetime(2030, 1, 1, tzinfo=timezone.utc) + timedelta(days=day)).isoformat(timespec="microseconds")


class ActivePreviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = Config(self.root / "cache", base_url="https://example.org/library/",
                             cache_rotation_enabled=True, max_store_reports=5, max_report_age_days=10)
        self.store = Store(self.config)
        self.clock = patch("codex_plus.reports.store.timestamp", return_value=instant(5))
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def publish(self, name, day, body="", *, extra=None, entry="index.html", **kwargs):
        folder = self.root / name
        folder.mkdir()
        for key, value in {entry: body, **(extra or {})}.items():
            path = folder / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(value)
        with patch("codex_plus.reports.store.timestamp", return_value=instant(day)):
            return self.store.publish(folder, name, entrypoint=entry, **kwargs)

    def tree(self):
        return {p.relative_to(self.root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.root.rglob("*")}

    def test_age_preview_walks_only_reachable_pages_and_never_changes_the_store(self):
        older = self.publish("Archive", 0, entry="a b/read.html")
        report = older["report_id"]
        removed = self.publish("Aging", 1, f'<a href="{older["url"]}">go</a>')
        (self.root / "Aging/index.html").unlink()
        links = (f'<a href="../../{report}/a%20b/read.html?q=1#part">earlier</a>'
                 f'<a href="{older["url"]}">duplicate</a><a href="../">cycle</a>')
        current = self.publish("Notes", 4, '<a href="pages/">next</a>',
                               extra={"pages/index.html": links})
        self.publish("Other", 5, f'<a href="https://other.example/library/{report}/a%20b/read.html">offsite</a>'
                     f'<a href="/different/{report}/a%20b/read.html">another root</a>'
                     f'<a href="/library/{report}/missing.html">already absent</a>',
                     extra={"unused.html": f'<a href="{older["url"]}">unreachable</a>'})
        self.store.record_view(report, older["created_at"])
        before = self.tree()
        self.assertFalse(self.store.preview_rotation()["victims"])
        result = self.store.preview_rotation(as_of=instant(11))
        self.assertEqual(self.tree(), before)
        self.assertNotIn("plan_digest", result)
        self.assertEqual(result["mode"], "active")
        self.assertIsNone(result["incoming_bytes"])
        self.assertEqual(result["projected"]["reports"], 2)
        first, second = result["victims"]
        self.assertEqual((first["report_id"], first["reason"], first["source_status"]),
                         (report, "age", "present"))
        self.assertEqual((second["report_id"], second["source_status"]), (removed["report_id"], "missing"))
        self.assertEqual(second["referenced_by"], [])
        self.assertEqual(first["referenced_by"], [{"report_id": current["report_id"], "title": "Notes",
                                                   "page": "pages/index.html", "kind": "link"}])
        self.assertEqual(result["impact"]["state"], "complete")
        self.assertEqual(result["impact"]["affected_reports"], 1)
        self.assertNotIn(str(self.root), json.dumps(result))
        self.assertNotIn("other.example", json.dumps(result))

    def test_preview_follows_issued_local_shortcuts_without_guessing_or_writing(self):
        self.store = Store(replace(self.config, base_url="http://example.org/library/"))
        first = self.publish("Earlier", 0, entry="part/first.html")
        with self.store.locked():
            self.store.rebuild(serving=True)
        short = "/r/" + first["report_id"][:12]
        linked = self.publish("Reference", 4, f'<a href="{short}?print=1#text">Read</a>')
        self.publish("Other", 5, f'<a href="http://other.example{short}">Foreign</a>'
                     f'<a href="{short}0000">Unissued</a>')
        before = self.tree()
        preview = self.store.preview_rotation(as_of=instant(11))
        self.assertEqual(self.tree(), before)
        self.assertEqual(preview["impact"]["affected_pairs"], 1)
        self.assertEqual(preview["victims"][0]["referenced_by"][0]["report_id"], linked["report_id"])
        (self.store.short_links / (first["report_id"][0] + ".json")).unlink()
        incomplete = self.store.preview_rotation(as_of=instant(11))
        self.assertEqual(incomplete["impact"]["state"], "partial")
        self.assertEqual(incomplete["impact"]["gaps"], {"short_links_unavailable": 1})

    def test_capacity_matches_next_publication_and_does_not_touch_recency(self):
        first = self.publish("Keep", 0)
        second = self.publish("Old", 1, extra={"chart.png": "image"})
        self.publish("Older", 2)
        self.publish("Recent", 3)
        user = self.publish("Reference", 4,
                            f'<base href="{second["url"]}"><img src="chart.png">')
        self.store.record_view(first["report_id"], first["created_at"])
        before = self.tree()
        self.assertEqual(self.store.preview_rotation()["victims"], [])
        preview = self.store.preview_rotation(incoming_bytes=0)
        self.assertEqual(self.tree(), before)
        self.assertEqual([v["title"] for v in preview["victims"]], ["Old", "Older"])
        link, = preview["victims"][0]["referenced_by"]
        self.assertEqual((link["report_id"], link["kind"]), (user["report_id"], "resource"))
        actual = self.publish("Added", 5)
        self.assertEqual(actual["rotation"]["capacity"], 2)
        self.assertEqual(preview["projected"]["reports"], self.store.list()["total"])
        self.assertEqual(preview["projected"]["bytes"], self.store.doctor()["capacity"]["bytes"]["used"])
        self.assertEqual({r["title"] for r in self.store.list()["reports"]},
                         {"Keep", "Reference", "Recent", "Added"})

    def test_base_can_send_fragment_links_to_an_outgoing_page(self):
        old = self.publish("Old", 0, '<h1 id="chart">Data</h1>')
        current = self.publish("Current", 5, f'<base href="{old["url"]}"><a href="#chart">Data</a>')
        self.publish("Local", 5, '<a href="#chart">Local</a>')
        result = self.store.preview_rotation(as_of=instant(10))
        victim, = result["victims"]
        self.assertEqual([r["report_id"] for r in victim["referenced_by"]], [current["report_id"]])
        self.assertIn(victim["eligible_at"], cli.readable(result))

    def test_byte_pressure_after_age_and_explicit_expiry(self):
        self.store = Store(replace(self.config, max_bundle_bytes=100, max_store_bytes=100))
        self.publish("Age", 0, "a" * 15, expires_at=instant(6))
        self.publish("Capacity", 1, "b" * 40)
        self.publish("Survivor", 2, "c" * 20)
        result = self.store.preview_rotation(incoming_bytes=41, as_of="2030-01-07T02:00:00+02:00")
        self.assertEqual(result["as_of"], instant(6))
        self.assertEqual([row["reason"] for row in result["victims"]], ["age", "capacity"])
        self.assertEqual(result["projected"], {"bytes": 61, "reports": 2})
        self.assertEqual(self.publish("New", 6, "d" * 41)["rotation"],
                         {"age": 1, "capacity": 1, "removed_bytes": 55})

    def test_no_creation_legacy_compatibility_and_pending_operation_fence(self):
        with self.assertRaisesRegex(ValueError, "absent"):
            self.store.preview_rotation()
        self.assertFalse(self.store.root.exists())
        legacy = Store(replace(self.config, cache_rotation_enabled=False))
        source = self.root / "report.html"
        source.write_text("Report")
        legacy.publish(source, "First")
        plan = self.store.preview_rotation()
        for args in ({"incoming_bytes": 0}, {"as_of": instant(6)}):
            with self.assertRaisesRegex(ValueError, "active"):
                self.store.preview_rotation(**args)
        self.store.activate_rotation(plan["plan_digest"])
        with self.assertRaisesRegex(ValueError, "ownership differ"):
            legacy.preview_rotation()
        self.store.cache_operation.write_text("{}")
        with self.assertRaisesRegex(ValueError, "repair"):
            self.store.preview_rotation()

    def test_invalid_inputs_do_not_produce_a_plan(self):
        self.publish("First", 0)
        for size in (-1, True, "1", self.config.max_bundle_bytes + 1):
            with self.subTest(size=size), self.assertRaises(ValueError):
                self.store.preview_rotation(incoming_bytes=size)
        for when in (instant(4), "2030-01-07", "invalid"):
            with self.subTest(when=when), self.assertRaises(ValueError):
                self.store.preview_rotation(as_of=when)
        with patch("codex_plus.reports.store.MAX_IDENTITIES", 1), self.assertRaisesRegex(ValueError, "history"):
            self.store.preview_rotation(incoming_bytes=1)

    def test_active_cli_uses_distinct_output_and_never_runs_hosting(self):
        old = self.publish("Earlier", 0)
        self.publish("Later", 5, f'<a href="{old["url"]}">open</a>')
        output = io.StringIO()
        with patch.object(cli, "load", return_value=self.config), patch.object(cli, "ensure_server") as host, \
                redirect_stdout(output), redirect_stderr(io.StringIO()):
            args = ["cache-preview", "--incoming-bytes", "10", "--as-of", instant(10)]
            self.assertEqual(cli.main(["--json", *args]), 0)
            self.assertEqual(json.loads(output.getvalue())["impact"]["affected_reports"], 1)
            output.seek(0)
            output.truncate()
            self.assertEqual(cli.main(args), 0)
            for term in ("Earlier", "Later", "age", "present", "10", "read-only"):
                self.assertIn(term, output.getvalue())
            self.assertEqual(cli.main(["cache-preview", "--incoming-bytes", "-1"]), 1)
            host.assert_not_called()

    def test_unconfigured_host_and_unreadable_sources_do_not_claim_a_clear_scan(self):
        old = self.publish("Past", 0, "original")
        self.publish("Survivor", 5, f'<a href="{old["url"]}">past</a>')
        path = self.root / "Past/index.html"
        path.unlink()
        path.symlink_to(self.root / "Survivor/index.html")
        local = Store(replace(self.config, base_url=None))
        preview = local.preview_rotation(as_of=instant(10))
        self.assertEqual(preview["victims"][0]["source_status"], "unknown")
        self.assertEqual(preview["impact"]["state"], "partial")
        self.assertEqual(preview["impact"]["gaps"], {"no_base_url": 1})
        with patch("codex_plus.reports.store.socket.gethostname", return_value="elsewhere"):
            path.unlink()
            row, = self.store.preview_rotation(as_of=instant(10))["victims"]
            self.assertEqual(row["source_status"], "unknown")
            self.assertEqual(len(row["referenced_by"]), 1)

    def test_untrusted_or_changed_page_never_supplies_links(self):
        old = self.publish("Past", 0)
        href = f'<a href="{old["url"]}">past</a>'
        newer = self.publish("Current", 5, "x" * len(href))
        page = Path(newer["snapshot_path"]) / "index.html"
        page.write_text(href)
        for case in ("changed bytes", "symlink", "unavailable"):
            with self.subTest(case=case):
                if case == "symlink":
                    page.symlink_to(self.root / "Current/index.html")
                got = self.store.preview_rotation(as_of=instant(10))
                self.assertEqual(got["impact"]["gaps"], {"unreadable_page": 1})
                self.assertEqual(got["impact"]["affected_reports"], 0)
                if case != "unavailable":
                    page.unlink()

    def test_replaced_bundle_directory_is_not_a_present_entrypoint(self):
        self.publish("Bundle", 0)
        source = self.root / "Bundle"
        (source / "index.html").unlink()
        source.rmdir()
        source.write_text("unrelated file")
        html = self.root / "Single.html"
        html.write_text("Standalone")
        self.store.publish(html, "Standalone")
        victims = self.store.preview_rotation(as_of=instant(15))["victims"]
        self.assertEqual([(r["title"], r["source_status"]) for r in victims],
                         [("Bundle", "unknown"), ("Standalone", "present")])

    def test_scan_bounds_leave_impact_explicitly_partial(self):
        old = self.publish("Old", 0)
        self.publish("Current", 1, f'<a href="{old["url"]}">link</a>')
        for limit, reason in [("MAX_PAGES", "pages_limit"), ("MAX_SCAN_BYTES", "bytes_limit"),
                              ("MAX_PAGE_BYTES", "large_page"), ("MAX_PAIRS", "pairs_limit"),
                              ("MAX_REFERENCES", "references_limit")]:
            with self.subTest(limit=limit), patch.object(rotation, limit, 0):
                result = self.store.preview_rotation(as_of=instant(10))
                self.assertEqual(result["impact"]["state"], "partial")
                self.assertEqual(result["impact"]["gaps"], {reason: 1})
                self.assertIn("Partial scan", cli.readable(result))

    def test_html_scan_releases_reader_lock_and_rejects_changed_ranking(self):
        oldest = self.publish("Oldest", 0)
        for i in range(1, 5):
            self.publish(f"Later {i}", i)
        read = self.store._preview_html

        def read_after_view(*args):
            with (self.store.root / "publish.lock").open("rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.store.record_view(oldest["report_id"], oldest["created_at"])
            return read(*args)

        with patch.object(self.store, "_preview_html", side_effect=read_after_view):
            with self.assertRaisesRegex(ValueError, "changed during preview"):
                self.store.preview_rotation(incoming_bytes=1)
        plan = self.store.preview_rotation(incoming_bytes=1)
        self.assertEqual([v["title"] for v in plan["victims"]], ["Later 1", "Later 2"])

    def test_expired_survivor_is_never_counted_as_affected(self):
        a = self.publish("Oldest", 0)
        b = self.publish("Old", 1, f'<a href="{a["url"]}">earlier</a>')
        self.publish("New", 4, f'<a href="{b["url"]}">old</a><img src="{a["url"]}">')
        result = self.store.preview_rotation(as_of=instant(11))
        self.assertEqual(result["impact"]["affected_reports"], 1)
        self.assertEqual(result["impact"]["affected_pairs"], 2)
        for victim in result["victims"]:
            self.assertEqual([r["title"] for r in victim["referenced_by"]], ["New"])
