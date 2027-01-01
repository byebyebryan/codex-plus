"""Observable publication, concurrency, recovery and delivery invariants."""

from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from codex_plus.reports import catalog, config, hosting, store as store_module
from codex_plus.reports.store import Store, canonical


BEFORE = "2030-01-01T00:00:00.000000+00:00"
DEADLINE = "2030-01-02T00:00:00.000000+00:00"


class CatalogPage(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.groups = {}; self.options = {}; self.group = None; self.row = None
        self.option = None; self.scripts = 0; self.tags = []; self.select = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs); self.tags.append(tag)
        if tag == 'script': self.scripts += 1
        if tag == 'section' and 'data-project' in attrs:
            self.group = {'rows': [], 'view': None, 'tone': attrs.get('data-tone')}
            self.groups[attrs['data-project']] = self.group
        elif tag == 'select': self.select = attrs.get('id')
        elif tag == 'option' and self.select == 'project':
            self.option = attrs['value']; self.options[self.option] = ''
        elif tag == 'li' and self.group is not None:
            self.row = {'href': None, 'rank': int(attrs['data-rank'])}
            self.group['rows'].append(self.row)
        elif tag == 'a' and self.group is not None:
            if self.row is not None: self.row['href'] = attrs['href']
            else: self.group['view'] = attrs['href']
        elif tag == 'time' and self.row is not None:
            self.row['datetime'] = attrs.get('datetime')

    def handle_endtag(self, tag):
        if tag == 'section': self.group = None
        if tag == 'li': self.row = None
        if tag == 'option': self.option = None
        if tag == 'select': self.select = None

    def handle_data(self, value):
        if self.option is not None: self.options[self.option] += value


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bundle = self.root / "source"; self.bundle.mkdir()
        (self.bundle / "index.html").write_text('<link rel="stylesheet" href="assets/theme.css"><h1>Result</h1>')
        (self.bundle / "assets").mkdir(); (self.bundle / "assets/theme.css").write_text("h1{color:teal}")
        self.options = config.Config(self.root / "store", "http://starship:8787/reports/")
        self.store = Store(self.options)

    def publish(self, **options):
        return self.store.publish(self.bundle, "Result", **options)

    def test_snapshot_survives_source_edits_and_unchanged_retry_reuses_url(self):
        first = self.publish(project="demo"); second = self.publish(project="demo")
        self.assertTrue(first["url"].endswith(first["report_id"] + "/"))
        self.assertEqual(first["report_id"], second["report_id"])
        self.assertEqual(second["publication"], "reused")
        self.assertEqual(self.store.list()["total"], 1)
        (self.bundle / "index.html").write_text("<h1>Revised</h1>")
        newer = self.publish(project="demo")
        self.assertNotEqual(first["report_id"], newer["report_id"])
        self.assertIn("Result", (Path(first["snapshot_path"]) / "index.html").read_text())
        shutil.rmtree(self.bundle)
        self.assertTrue((Path(first["snapshot_path"]) / "assets/theme.css").exists())

    def test_source_paths_do_not_change_identity_and_catalog_does_not_leak_provenance(self):
        first = self.publish(project="demo")
        moved = self.root / "elsewhere"; shutil.copytree(self.bundle, moved)
        again = self.store.publish(moved, "Result", project="demo")
        self.assertEqual(first["report_id"], again["report_id"])
        page = (self.options.data_root / "public/index.html").read_text()
        self.assertNotIn(str(self.bundle), page)
        self.assertIn("demo", page)
        self.assertFalse((Path(first["snapshot_path"]) / "metadata.json").exists())

    def test_utf8_entrypoint_url_and_catalog_text_are_safe(self):
        source = self.root / "résult summary.html"; source.write_text("<h1>Unicode</h1>")
        report = self.store.publish(source, '<script>alert("bad")</script>')
        self.assertIn("r%C3%A9sult%20summary.html", report["url"])
        page = (self.options.data_root / "public/index.html").read_text()
        self.assertNotIn('<script>alert("bad")</script>', page)
        self.assertIn("&lt;script&gt;", page)

    def test_disabled_catalog_preserves_direct_links(self):
        disabled = Store(config.Config(self.root / "disabled", self.options.base_url, catalog_enabled=False))
        report = disabled.publish(self.bundle, "Result")
        page = (disabled.root / "public/index.html").read_text()
        self.assertNotIn(report["report_id"], page)
        self.assertEqual(report["catalog"]["state"], "disabled")
        self.assertTrue((Path(report["snapshot_path"]) / "index.html").is_file())
        self.assertIsNone(report['catalog_url']); self.assertIsNone(report['project_url'])

    def test_project_catalog_retains_older_links_and_groups_by_recent_activity(self):
        older = self.publish(project='demo')
        record = self.store.record(older['report_id']); record['created_at'] = '2026-01-01T00:00:00+00:00'
        self.store.save(record)
        (self.bundle / 'index.html').write_text('<h1>Updated result</h1>')
        newer = self.publish(project='demo')
        unlabeled = self.store.publish(self.bundle, 'Without a project')
        named = self.store.publish(self.bundle, 'Named project', project='Uncategorized')
        page = CatalogPage((self.store.root / 'public/index.html').read_text())
        self.assertEqual(list(page.groups), ['p:Uncategorized', 'u:', 'p:demo'])
        self.assertEqual(page.options[''], 'All projects (4)')
        self.assertEqual(page.options['p:demo'], 'demo (2)')
        self.assertEqual(page.options['u:'], 'Uncategorized (no project) (1)')
        self.assertEqual([r['href'] for r in page.groups['p:demo']['rows']],
                         [newer['report_id'] + '/', older['report_id'] + '/'])
        self.assertEqual(page.groups['p:demo']['rows'][-1]['datetime'], record['created_at'])
        self.assertEqual(page.groups['u:']['view'], '#uncategorized=1')
        self.assertEqual(page.groups['p:Uncategorized']['view'], '#project=Uncategorized')
        self.assertNotEqual(unlabeled['project_url'], named['project_url'])
        self.assertTrue((Path(older['snapshot_path']) / 'index.html').is_file())

    def test_project_labels_and_fragment_links_escape_unicode_and_html(self):
        project = 'réview + & ?/#"><img src=x>'
        report = self.store.publish(self.bundle, '<script>title</script>', project=project)
        html = (self.store.root / 'public/index.html').read_text()
        page = CatalogPage(html)
        self.assertEqual(page.options['p:' + project], project + ' (1)')
        self.assertEqual(page.scripts, 1)
        self.assertNotIn('img', page.tags)
        self.assertEqual(parse_qs(page.groups['p:' + project]['view'][1:]), {'project': [project]})
        self.assertEqual(parse_qs(urlsplit(report['project_url']).fragment), {'project': [project]})
        self.assertEqual(report['catalog_url'], self.options.base_url)
        self.assertEqual(self.store.list(project=project)['reports'][0]['project_url'], report['project_url'])
        self.assertNotIn(str(self.bundle), html)

    def test_directory_and_fallback_share_all_entries_in_publisher_order(self):
        records = [
            {"project": project, "entrypoint": "pages/report #1.html", "report_id": str(i) * 64,
             "title": "Draft & revision " + str(i), "created_at": f"2030-01-01T00:00:00.00000{tick}+00:00"}
            for i, (project, tick) in enumerate([("zeta", 2), ("Alpha", 3), ("zeta", 3), (None, 1)])
        ]
        page = catalog.render(records).decode()
        parsed = CatalogPage(page)
        self.assertEqual(list(parsed.options), ["", "p:Alpha", "p:zeta", "u:"])
        self.assertEqual([r["rank"] for r in parsed.groups["p:zeta"]["rows"]], [0, 2])
        self.assertEqual(parsed.groups["p:Alpha"]["rows"][0]["rank"], 1)
        self.assertEqual(parsed.groups["u:"]["rows"][0]["rank"], 3)
        self.assertIn('data-key="p:zeta" href="#group-0"', page)
        self.assertIn('id="group-0"', page)
        self.assertIn("Draft &amp; revision 1", page)
        for record in records:
            self.assertEqual(page.count(record["report_id"] + "/pages/report%20%231.html"), 1)
        self.assertEqual(catalog.render(list(reversed(records))).decode(), page)
        self.assertNotIn("fetch(", page)
        self.assertNotIn("innerHTML", page)
        self.assertNotIn("eligible for removal", page)

    def test_project_accents_survive_publication_and_removal(self):
        def row(i, project):
            return {"project": project, "entrypoint": "index.html", "report_id": f"{i:064x}",
                    "title": "Example", "created_at": f"2030-03-{i:02d}T00:00:00+00:00"}

        records = [row(1, "Atlas"), row(2, "garden"), row(3, "日本語"), row(4, None)]
        first = CatalogPage(catalog.render(records).decode()).groups
        second = CatalogPage(catalog.render(records[1:] + [row(5, "garden"), row(6, "Books")]).decode()).groups
        self.assertEqual(first["u:"]["tone"], "neutral")
        self.assertGreater(len({first["p:" + r["project"]]["tone"] for r in records[:3]}), 1)
        for key in first.keys() & second.keys():
            self.assertEqual(first[key]["tone"], second[key]["tone"])

    def test_cache_message_and_verified_index_use_the_actual_policy(self):
        cache = Store(config.Config(self.root / "cache", self.options.base_url,
                                    cache_rotation_enabled=True, max_report_age_days=14))
        report = cache.publish(self.bundle, "Example", project="demo")
        index = (cache.root / "public/index.html").read_text()
        self.assertIn("eligible for removal after 14 days", index)
        self.assertEqual(cache.doctor()["catalog"], "current")
        self.assertEqual((Path(report["snapshot_path"]) / "index.html").read_bytes(),
                         (self.bundle / "index.html").read_bytes())
        disabled = catalog.render([report], False, max_age_days=14).decode()
        for private in ("14 days", "demo", "Example", "<script", 'id="projects"'):
            self.assertNotIn(private, disabled)

    def test_library_usage_counts_published_bytes_and_uses_configured_limits(self):
        cache = Store(config.Config(self.root / "usage", self.options.base_url,
                                    cache_rotation_enabled=True, max_store_reports=2,
                                    max_store_bytes=3 * 1024**3, max_bundle_bytes=1024))
        index = cache.root / "public/index.html"
        with cache.locked():
            cache.rebuild()
        empty = index.read_text()
        self.assertIn("0 B / 3 GiB", empty)
        self.assertIn("0 / 2", empty)
        first, second = [cache.publish(self.bundle, title) for title in ("First", "Second")]
        full = index.read_text()
        size = first["byte_count"] + second["byte_count"]
        self.assertIn(f'max="{3 * 1024**3}" value="{size}"', full)
        self.assertIn('max="2" value="2"', full)
        self.assertIn(f'aria-label="Storage" aria-valuetext="{size} B / 3 GiB"', full)
        cache.delete(first["report_id"])
        reduced = index.read_text()
        self.assertIn(f'{second["byte_count"]} B / 3 GiB', reduced)
        self.assertIn('aria-label="Reports" aria-valuetext="1 / 2"', reduced)
        self.assertNotIn('Published report usage', catalog.render([], False, usage=(0, 100, 4)).decode())
        example = catalog.render([], usage=(int(7.625 * 1024**3), 10 * 1024**3, 1000)).decode()
        self.assertIn("7.63 GiB / 10 GiB", example)
        self.assertIn("0 / 1,000", example)

    def test_project_views_are_stable_across_snapshots_and_disabled_when_unconfigured(self):
        first = self.publish(project='demo')
        (self.bundle / 'index.html').write_text('<h1>Later result</h1>')
        later = self.publish(project='demo')
        self.assertNotEqual(first['url'], later['url'])
        self.assertEqual(first['project_url'], later['project_url'])
        self.assertEqual(self.store.get(first['report_id'])['url'], first['url'])
        self.assertEqual(self.store.get(first['report_id'])['project_url'], first['project_url'])
        unconfigured = Store(config.Config(self.root / 'unconfigured'))
        report = unconfigured.publish(self.bundle, 'Retained locally', project='demo')
        self.assertIsNone(report['catalog_url']); self.assertIsNone(report['project_url'])

    def test_empty_and_disabled_catalogs_reveal_no_project_inventory(self):
        page = catalog.render([]).decode()
        self.assertIn("This library has no reports yet.", page)
        empty = CatalogPage(page)
        self.assertEqual(empty.options, {'': 'All projects (0)'})
        self.assertEqual(empty.groups, {})
        report = self.publish(project='private-label')
        disabled = CatalogPage(catalog.render(self.store.list()['reports'], False).decode())
        self.assertEqual(disabled.options, {}); self.assertEqual(disabled.groups, {})
        self.assertNotIn(report['report_id'], catalog.render(self.store.list()['reports'], False).decode())

    def test_new_store_concurrent_publications_keep_every_snapshot_and_index_entry(self):
        def publish(number):
            return Store(self.options).publish(self.bundle, f"Result {number}")
        with ThreadPoolExecutor(max_workers=8) as pool:
            reports = list(pool.map(publish, range(12)))
        self.assertEqual(self.store.list()["total"], 12)
        page = (self.options.data_root / "public/index.html").read_text()
        for report in reports:
            self.assertIn(report["report_id"], page)
        self.assertEqual(self.store.doctor()["staging"], [])

    def test_post_rename_crash_is_inspectable_and_exact_retry_finishes_commit(self):
        real_save = self.store.save
        def crash(record):
            if record["state"] == "published": raise RuntimeError("simulated process loss")
            real_save(record)
        with patch.object(self.store, "save", side_effect=crash):
            with self.assertRaisesRegex(RuntimeError, "process loss"): self.publish()
        self.assertEqual(self.store.list()["total"], 0)
        self.assertEqual(self.store.doctor()["gaps"][0]["state"], "prepared")
        preview = self.store.repair()
        self.assertFalse(preview["applied"])
        recovered = self.publish()
        self.assertEqual(recovered["publication"], "reused")
        self.assertEqual(self.store.list()["total"], 1)
        self.assertEqual(self.store.doctor()["gaps"], [])

    def test_catalog_failure_retains_snapshot_and_rebuild_repairs_it(self):
        with patch.object(self.store, "rebuild", side_effect=OSError("index unavailable")):
            report = self.publish()
        self.assertEqual(report["catalog"]["state"], "stale")
        self.assertTrue(Path(report["snapshot_path"]).is_dir())
        self.assertEqual(self.store.doctor()["catalog"], "stale")
        self.store.repair(apply=True)
        self.assertEqual(self.store.doctor()["catalog"], "current")

    def test_delete_crash_preserves_source_other_report_and_resumes_exact_cleanup(self):
        first = self.publish(); other = self.store.publish(self.bundle, "Other")
        real_save = self.store.save
        def crash(record):
            if record["state"] == "deleted": raise RuntimeError("simulated deletion loss")
            real_save(record)
        with patch.object(self.store, "save", side_effect=crash):
            with self.assertRaises(RuntimeError): self.store.delete(first["report_id"])
        self.assertFalse(Path(first["snapshot_path"]).exists())
        self.assertTrue(self.bundle.exists()); self.assertTrue(Path(other["snapshot_path"]).exists())
        self.assertEqual(self.store.doctor()["gaps"][0]["state"], "deleting")
        self.store.repair(apply=True)
        self.assertEqual(self.store.doctor()["trash"], [])
        self.assertEqual(self.store.list()["total"], 1)
        self.assertNotIn(first["report_id"], (self.store.root / "public/index.html").read_text())

    def interrupted_trash_removal(self):
        report = self.publish()
        with patch('codex_plus.reports.store.shutil.rmtree', side_effect=OSError('interrupted trash removal')):
            with self.assertRaises(OSError): self.store.delete(report['report_id'])
        record = self.store.record(report['report_id'])
        self.assertEqual(record['state'], 'deleted')
        self.assertTrue((self.store.root / 'trash' / record['trash_id']).is_dir())
        return report, record

    def test_republication_preserves_pending_trash_identity_until_explicit_repair(self):
        report, deleted = self.interrupted_trash_removal()
        other = self.store.publish(self.bundle, 'Other retained report')
        with self.assertRaisesRegex(ValueError, 'trash cleanup'):
            self.publish()
        self.assertEqual(self.store.record(report['report_id']), deleted)
        self.assertTrue(Path(other['snapshot_path']).is_dir())
        self.assertTrue(self.bundle.is_dir())
        repaired = self.store.repair(apply=True)
        self.assertEqual(repaired['remaining']['trash'], [])
        restored = self.publish()
        self.assertEqual(restored['report_id'], report['report_id'])
        self.assertTrue(Path(restored['snapshot_path']).is_dir())

    def test_repeated_delete_finishes_trash_cleanup_without_changing_other_reports(self):
        report, deleted = self.interrupted_trash_removal()
        other = self.store.publish(self.bundle, 'Other retained report')
        result = self.store.delete(report['report_id'])
        self.assertEqual(result['state'], 'deleted')
        self.assertFalse((self.store.root / 'trash' / deleted['trash_id']).exists())
        self.assertTrue(Path(other['snapshot_path']).is_dir())
        self.assertTrue(self.bundle.is_dir())
        self.assertEqual(self.publish()['report_id'], report['report_id'])

    def test_unfinished_deletion_keeps_payload_capacity_reserved_until_cleanup(self):
        bounded = Store(config.Config(self.root / 'bounded-trash', max_bundle_bytes=1000,
                                     max_store_bytes=1000, max_store_reports=1))
        report = bounded.publish(self.bundle, 'First')
        with patch('codex_plus.reports.store.shutil.rmtree', side_effect=OSError('interrupted trash removal')):
            with self.assertRaises(OSError): bounded.delete(report['report_id'])
        with self.assertRaisesRegex(ValueError, 'capacity'):
            bounded.publish(self.bundle, 'Second')
        self.assertEqual(bounded.repair(apply=True)['remaining']['trash'], [])
        self.assertEqual(bounded.publish(self.bundle, 'Second')['publication'], 'created')

    def test_commit_rechecks_deletion_that_completed_while_another_copy_was_active(self):
        from codex_plus.reports import store as module
        real_read = module.read_file
        injected = {}
        def race(path, maximum, destination=None):
            result = real_read(path, maximum, destination)
            if destination is not None and not injected:
                injected['started'] = True
                report = self.publish()
                with patch('codex_plus.reports.store.shutil.rmtree', side_effect=OSError('interrupted trash removal')):
                    with self.assertRaises(OSError): self.store.delete(report['report_id'])
                injected['deleted'] = self.store.record(report['report_id'])
            return result
        with patch.object(module, 'read_file', side_effect=race):
            with self.assertRaisesRegex(ValueError, 'trash cleanup'):
                self.publish()
        deleted = injected['deleted']
        self.assertEqual(self.store.record(deleted['report_id']), deleted)
        self.assertEqual(self.store.doctor()['staging'], [])
        self.assertEqual(self.store.repair(apply=True)['remaining']['trash'], [])
        self.assertEqual(self.publish()['report_id'], deleted['report_id'])

    def test_mutated_existing_snapshot_is_never_overwritten(self):
        report = self.publish(); target = Path(report["snapshot_path"]) / "index.html"
        target.write_text("changed outside the publisher")
        with self.assertRaisesRegex(ValueError, "integrity"): self.publish()
        self.assertEqual(target.read_text(), "changed outside the publisher")

    def test_capacity_refuses_new_reports_but_reuses_existing_without_eviction(self):
        bounded = Store(config.Config(self.root / "bounded", max_bundle_bytes=1000,
                                     max_store_bytes=1000, max_store_reports=1))
        report = bounded.publish(self.bundle, "First")
        self.assertEqual(bounded.publish(self.bundle, "First")["publication"], "reused")
        with self.assertRaisesRegex(ValueError, "capacity"): bounded.publish(self.bundle, "Second")
        self.assertTrue(Path(report["snapshot_path"]).exists())

    def test_doctor_quota_reports_absent_store_and_warns_before_admission_fails(self):
        bounded = Store(config.Config(self.root / "bounded", max_bundle_bytes=200,
                                     max_store_bytes=200, max_store_reports=5))
        absent = bounded.doctor()
        self.assertEqual(absent["capacity"]["reports"], {"used": 0, "reserved": 0, "limit": 5, "remaining": 5})
        self.assertFalse(bounded.root.exists())
        report = bounded.publish(self.bundle, "First")
        with bounded.locked():
            for i in range(3):
                path = bounded.root / "staging" / f"{i:032x}"
                path.mkdir()
                (path / "operation.json").write_bytes(canonical({
                    "schema": 1, "report_id": f"{i:064x}", "reserved_bytes": 36,
                }))
        status = bounded.doctor()["capacity"]
        self.assertEqual(status["reports"], {"used": 1, "reserved": 3, "limit": 5, "remaining": 1})
        self.assertEqual(status["bytes"], {"used": report["byte_count"], "reserved": 108, "limit": 200,
                                           "remaining": 92 - report["byte_count"]})
        self.assertEqual(status["warnings"], ["reports", "bytes"])
        with self.assertRaisesRegex(ValueError, "capacity"):
            bounded.publish(self.bundle, "Second")

    def test_temporary_deadline_is_normalized_and_durable_identity_stays_distinct(self):
        with patch.object(store_module, "timestamp", return_value=BEFORE):
            durable = self.publish()
            temporary = self.publish(expires_at="2030-01-02T01:00:00+01:00")
            same = self.publish(expires_at="2030-01-02T00:00:00Z")
            again = self.publish()
        self.assertEqual(temporary["expires_at"], DEADLINE)
        self.assertEqual(temporary["url"], same["url"])
        self.assertEqual(same["publication"], "reused")
        self.assertEqual(durable["url"], again["url"])
        self.assertNotEqual(durable["url"], temporary["url"])
        self.assertNotIn("expires_at", durable)
        self.assertNotIn("expires_at", self.store.record(durable["report_id"])["snapshot"])
        dates = [row["expires_at"] for row in self.store.list()["reports"] if "expires_at" in row]
        self.assertEqual(dates, [DEADLINE])
        self.assertIn("Temporary through 2030-01-02 00:00:00 UTC", (self.store.root / "public/index.html").read_text())

    def test_expiry_preview_and_apply_release_quota_for_only_the_selected_temporary_report(self):
        bounded = Store(config.Config(self.root / "bounded", self.options.base_url, max_store_reports=2))
        self.assertEqual(bounded.expire()["eligible_count"], 0)
        self.assertFalse(bounded.root.exists())
        with patch.object(store_module, "timestamp", return_value=BEFORE):
            durable = bounded.publish(self.bundle, "Durable")
            temporary = bounded.publish(self.bundle, "Temporary", expires_at=DEADLINE)
            self.assertEqual(bounded.expire()["eligible"], [])
        durable_file = Path(durable["snapshot_path"]) / "index.html"
        before_bytes = durable_file.read_bytes()
        with patch.object(store_module, "timestamp", return_value=DEADLINE):
            preview = bounded.expire()
            self.assertEqual([item["report_id"] for item in preview["eligible"]], [temporary["report_id"]])
            self.assertEqual(bounded.doctor()["expiry"], {"eligible": 1, "deferred": 0})
            self.assertTrue(Path(temporary["snapshot_path"]).exists())
            with self.assertRaisesRegex(ValueError, "capacity"):
                bounded.publish(self.bundle, "Another")
            self.assertEqual(bounded.expire(apply=True)["expired"], [temporary["report_id"]])
            self.assertEqual(bounded.expire(apply=True)["expired"], [])
            with self.assertRaisesRegex(ValueError, "future"):
                bounded.publish(self.bundle, "Temporary", expires_at=DEADLINE)
            self.assertEqual(bounded.publish(self.bundle, "Another")["publication"], "created")
        self.assertEqual(durable_file.read_bytes(), before_bytes)
        self.assertTrue(self.bundle.is_dir())
        self.assertFalse(Path(temporary["snapshot_path"]).exists())
        self.assertEqual(hosting.check_delivery(bounded, temporary)["state"], "unavailable")
        with self.assertRaises(FileNotFoundError):
            bounded.get(temporary["report_id"])

    def test_expiry_resumes_persisted_intent_after_trash_cleanup_failure(self):
        with patch.object(store_module, "timestamp", return_value=BEFORE):
            temporary = self.publish(expires_at=DEADLINE)
            manual = self.store.publish(self.bundle, "Manual", expires_at=DEADLINE)
            self.store.delete(manual["report_id"])
        with patch.object(store_module, "timestamp", return_value=DEADLINE):
            with patch.object(self.store, "remove_trash", side_effect=OSError("injected cleanup interruption")):
                result = self.store.expire(apply=True)
            self.assertEqual(result["failures"][0]["report_id"], temporary["report_id"])
            record = self.store.record(temporary["report_id"])
            self.assertEqual(record["deletion_reason"], "expired")
            quota = self.store.doctor()["capacity"]
            self.assertEqual(quota["reports"]["used"], 1)
            self.assertEqual(quota["bytes"]["used"], temporary["byte_count"])
            self.assertEqual(quota["identities"]["used"], 2)
        with patch.object(store_module, "timestamp", return_value=BEFORE):
            self.assertEqual(self.store.expire(apply=True)["expired"], [temporary["report_id"]])
        self.assertEqual(self.store.get(manual["report_id"])["state"], "deleted")
        self.assertEqual(self.store.doctor()["capacity"]["identities"]["used"], 1)

    def test_expiry_preserves_ambiguous_recovery_state(self):
        with patch.object(store_module, "timestamp", return_value=BEFORE):
            first = self.publish(expires_at=DEADLINE)
            second = self.store.publish(self.bundle, "Other", expires_at=DEADLINE)
        first_public = Path(first["snapshot_path"])
        second_public = Path(second["snapshot_path"])
        second_trash = self.store.root / "trash" / ("2" * 32)
        shutil.rmtree(first_public)
        shutil.copytree(second_public, second_trash)
        with self.store.locked():
            for report, state, trash_id in ((first, "deleting", "1" * 32), (second, "deleted", "2" * 32)):
                record = self.store.record(report["report_id"])
                record.update(state=state, trash_id=trash_id, deletion_reason="expired")
                self.store.save(record)
        outcome = self.store.expire(apply=True)
        self.assertEqual(outcome["expired"], [])
        self.assertEqual({failure["report_id"] for failure in outcome["failures"]},
                         {first["report_id"], second["report_id"]})
        self.assertEqual(self.store.record(first["report_id"])["state"], "deleting")
        self.assertEqual(self.store.record(second["report_id"])["state"], "deleted")
        self.assertTrue(second_public.is_dir())
        self.assertTrue(second_trash.is_dir())

    def test_expiry_defers_an_identity_while_another_copy_reserves_it(self):
        with patch.object(store_module, "timestamp", return_value=BEFORE):
            report = self.publish(expires_at=DEADLINE)
        with self.store.locked():
            stage = self.store.root / "staging" / ("1" * 32)
            stage.mkdir()
            (stage / "operation.json").write_bytes(canonical({
                "schema": 1, "report_id": report["report_id"], "reserved_bytes": report["byte_count"],
            }))
        with patch.object(store_module, "timestamp", return_value=DEADLINE):
            status = self.store.expire(apply=True)
            self.assertEqual(status["deferred"], 1)
            self.assertFalse(status["expired"])
            self.assertEqual(self.store.doctor()["expiry"], {"eligible": 0, "deferred": 1})
        self.assertTrue(Path(report["snapshot_path"]).is_dir())

    def test_cutoff_during_copy_discards_the_unpublished_reservation(self):
        read_file = store_module.read_file
        with patch.object(store_module, "timestamp", return_value=BEFORE) as clock:
            def crossing_cutoff(path, maximum, destination=None):
                if destination is not None:
                    clock.return_value = DEADLINE
                return read_file(path, maximum, destination)
            with patch.object(store_module, "read_file", side_effect=crossing_cutoff):
                with self.assertRaisesRegex(ValueError, "future"):
                    self.publish(expires_at=DEADLINE)
        self.assertEqual(self.store.list()["total"], 0)
        self.assertEqual(self.store.doctor()["staging"], [])

    def test_metadata_limit_accounts_for_other_active_identity_reservations(self):
        self.publish()
        started = Event(); resume = Event(); read_file = store_module.read_file
        with patch.object(store_module, "MAX_IDENTITIES", 2):
            def delayed_copy(path, maximum, destination=None):
                if destination is not None:
                    started.set()
                    if not resume.wait(5):
                        raise AssertionError("fixture publisher failed to release its pause")
                return read_file(path, maximum, destination)
            with patch.object(store_module, "read_file", side_effect=delayed_copy), ThreadPoolExecutor(1) as pool:
                pending = pool.submit(self.store.publish, self.bundle, "Pending identity")
                try:
                    self.assertTrue(started.wait(5))
                    capacity = self.store.doctor()["capacity"]
                    self.assertEqual(capacity["identities"], {"used": 1, "reserved": 1, "limit": 2, "remaining": 0})
                    with self.assertRaisesRegex(ValueError, "history is full"):
                        self.store.publish(self.bundle, "Different pending identity")
                finally:
                    resume.set()
                self.assertEqual(pending.result(5)["publication"], "created")
        self.assertEqual(self.store.list()["total"], 2)

    def test_reader_locks_before_inspecting_first_publication_marker(self):
        writing_marker = Event(); reader_opening = Event(); resume = Event()
        original_atomic, original_open = store_module.atomic_bytes, os.open

        def delayed_marker(path, data):
            if path.name == "store.json":
                partial = path.parent / ".write-fixture"
                partial.touch()
                try:
                    writing_marker.set()
                    if not resume.wait(5):
                        raise AssertionError("fixture reader did not reach the store lock")
                finally:
                    partial.unlink()
            return original_atomic(path, data)

        def observed_open(path, flags, *args, **kwargs):
            if str(path).endswith("publish.lock") and flags & os.O_ACCMODE == os.O_RDONLY:
                reader_opening.set()
            return original_open(path, flags, *args, **kwargs)

        with (patch.object(store_module, "atomic_bytes", side_effect=delayed_marker),
              patch.object(os, "open", side_effect=observed_open), ThreadPoolExecutor(2) as pool):
            writer = pool.submit(self.publish)
            try:
                self.assertTrue(writing_marker.wait(5))
                reader = pool.submit(self.store.list)
                self.assertTrue(reader_opening.wait(5))
            finally:
                resume.set()
            self.assertEqual(writer.result(5)["publication"], "created")
            self.assertIn(reader.result(5)["total"], (0, 1))

    def test_smaller_new_limits_do_not_make_old_reports_unreadable(self):
        report = self.publish()
        smaller = Store(config.Config(self.store.root, max_bundle_bytes=1, max_store_bytes=1000,
                                     max_bundle_files=1))
        self.assertEqual(smaller.get(report["report_id"])["report_id"], report["report_id"])
        smaller.delete(report["report_id"])
        self.assertTrue(self.bundle.is_dir())

    def test_path_symlink_and_size_failures_do_not_publish_or_damage_sources(self):
        outside = self.root / "private"; outside.write_text("private")
        (self.bundle / "escape").symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "symlink"): self.publish()
        (self.bundle / "escape").unlink()
        with self.assertRaises(ValueError): self.publish(entrypoint="../private.html")
        tiny = Store(config.Config(self.root / "tiny", max_bundle_bytes=1, max_store_bytes=1000))
        with self.assertRaises(ValueError): tiny.publish(self.bundle, "Result")
        self.assertFalse(tiny.root.exists())
        self.assertEqual(outside.read_text(), "private")

    def test_failed_copy_leaves_no_committed_snapshot_or_capacity_reservation(self):
        from codex_plus.reports import store as module
        real_read = module.read_file
        def changed(path, maximum, destination=None):
            result = real_read(path, maximum, destination)
            if destination is not None: result["sha256"] = "0" * 64
            return result
        with patch.object(module, "read_file", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "source changed"): self.publish()
        self.assertEqual(self.store.list()["total"], 0)
        self.assertEqual(self.store.doctor()["staging"], [])

    def test_readonly_calls_create_no_store_and_unknown_roots_are_preserved(self):
        self.assertEqual(self.store.list()["total"], 0)
        self.assertEqual(self.store.doctor()["store"], "absent")
        self.assertFalse(self.store.root.exists())
        self.store.root.mkdir(); (self.store.root / "existing").write_text("keep")
        with self.assertRaisesRegex(ValueError, "ownership marker"): self.publish()
        self.assertEqual((self.store.root / "existing").read_text(), "keep")

    def test_delivery_verifies_actual_bytes_and_reports_wrong_or_missing_endpoints(self):
        class Handler(SimpleHTTPRequestHandler):
            def __init__(self, *args, **kwargs): super().__init__(*args, directory=str(self.root_dir), **kwargs)
            root_dir = self.root / "web"
            def log_message(self, *args): pass
        web = self.root / "web"; web.mkdir()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        report = self.publish(); record = self.store.record(report["report_id"])
        shutil.copytree(Path(report["snapshot_path"]), web / report["report_id"])
        # A transport fixture may use loopback; deployed configuration cannot.
        report["url"] = f'http://127.0.0.1:{server.server_port}/{report["report_id"]}/index.html'
        result = hosting.check_delivery(self.store, report)
        self.assertEqual(result["state"], "verified")
        (web / report["report_id"] / "index.html").write_text("different body")
        self.assertEqual(hosting.check_delivery(self.store, report)["state"], "unavailable")
        report["url"] = None
        self.assertIn("unconfigured", hosting.check_delivery(self.store, report)["detail"])

    def test_config_checks_and_missing_configuration_are_readonly(self):
        missing = self.root / "missing.toml"
        self.assertIsNone(config.load(missing, data_root=self.root / "unused").base_url)
        self.assertFalse(missing.exists())
        for url in ("http://localhost:8787/", "http://127.0.0.1/", "http://0.0.0.0/",
                    "http://user:password@starship/", "http://starship/../private/", "file:///tmp/"):
            with self.assertRaises(ValueError): config.Config(self.root / "unused", url)
        for content in ('schema = true', 'schema = 2', 'schema = 1\nunknown = "x"'):
            path = self.root / "config.toml"; path.write_text(content)
            with self.assertRaises(ValueError): config.load(path)

    def test_delivery_accepts_only_same_origin_static_index_canonicalization(self):
        from urllib.request import Request
        handler = hosting.NoRedirect()
        request = Request('http://starship:8787/reports/abc/index.html')
        allowed = handler.redirect_request(request, None, 301, 'Moved', {}, 'http://starship:8787/reports/abc/')
        self.assertEqual(allowed.full_url, 'http://starship:8787/reports/abc/')
        for target in ['http://other-host/reports/abc/', 'http://starship:8787/private/',
                       'https://starship:8787/reports/abc/']:
            with self.assertRaises(ValueError): handler.redirect_request(request, None, 301, 'Moved', {}, target)

    def test_hosting_inspection_of_absent_store_is_readonly_without_external_commands(self):
        with patch('subprocess.run', side_effect=AssertionError('no hosting subprocess expected')):
            self.assertEqual(hosting.inspect_hosting(self.options)['state'], 'store_absent')
        self.assertFalse(self.options.data_root.exists())

    def test_metadata_bounds_refuse_unreadable_new_state(self):
        with self.assertRaises(ValueError):
            config.Config(self.root / 'other', max_bundle_files=10001)
        with self.assertRaises(ValueError):
            config.Config(self.root / 'other', max_store_reports=10001)
        with patch('codex_plus.reports.store.MAX_RECORD', 16385):
            with self.assertRaisesRegex(ValueError, 'metadata'):
                self.publish()
        self.assertFalse(self.options.data_root.exists())
        report = self.publish()
        record = self.store.record(report['report_id'])
        with patch.object(self.store, 'records', return_value=[record] * 10000):
            with self.assertRaisesRegex(ValueError, 'history is full'):
                self.store.capacity(1, 'f' * 64)
        self.assertEqual(self.store.get(report['report_id'])['state'], 'published')

    def test_repair_releases_prepared_capacity_when_no_snapshot_became_public(self):
        rename = Path.rename
        def fail_commit(path, target):
            if path.name == 'bundle':
                raise OSError('injected failure before public rename')
            return rename(path, target)
        with patch.object(Path, 'rename', fail_commit):
            with self.assertRaises(OSError):
                self.publish()
        report_id = self.store.doctor()['gaps'][0]['report_id']
        self.assertEqual(self.store.record(report_id)['state'], 'prepared')
        self.assertFalse(self.store.repair()['applied'])
        result = self.store.repair(apply=True)
        self.assertIn('unpublished:' + report_id, result['repaired'])
        self.assertFalse(result['remaining']['gaps'])
        self.assertEqual(self.publish()['publication'], 'created')

    def test_later_host_configuration_exposes_retained_snapshot_without_rewriting_old_links(self):
        unconfigured = Store(config.Config(self.root / "retained"))
        report = unconfigured.publish(self.bundle, "Result")
        self.assertIsNone(report["url"])
        configured = Store(config.Config(unconfigured.root, "http://snap:8787/reports/"))
        self.assertTrue(configured.get(report["report_id"])["url"].startswith("http://snap:"))
        self.assertEqual(configured.record(report["report_id"])["url"], None)
        self.assertEqual(configured.publish(self.bundle, "Result")["publication"], "reused")

    def test_explicit_repair_cleans_only_abandoned_owned_staging_and_keeps_active_copy(self):
        self.publish()
        from codex_plus.reports.store import process_birth
        import os
        def stage(name, pid, birth):
            directory = self.store.root / "staging" / name; directory.mkdir()
            (directory / "bundle").mkdir()
            (directory / "operation.json").write_bytes(canonical({"schema": 1, "operation_id": name,
                "report_id": "0" * 64, "reserved_bytes": 0, "pid": pid, "process_birth": birth}))
            return directory
        active = stage("1" * 32, os.getpid(), process_birth(os.getpid()))
        abandoned = stage("2" * 32, 999999999, "old-birth")
        self.store.repair()
        self.assertTrue(abandoned.exists())
        self.store.repair(apply=True)
        self.assertFalse(abandoned.exists()); self.assertTrue(active.exists())


if __name__ == "__main__": unittest.main()
