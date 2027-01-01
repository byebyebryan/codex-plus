"""Local portable archives of explicitly selected, immutable snapshots."""

from contextlib import redirect_stdout
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from codex_plus.reports import cli, rotation
from codex_plus.reports.config import Config
from codex_plus.reports.store import Store, canonical


class PortableExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "saved.zip"
        self.config = Config(self.root / "library", base_url="https://example.org/r/", cache_rotation_enabled=True)
        self.store = Store(self.config)

    def publish(self, folder, text, *, name="index.html", extra=None, title=None):
        source = self.root / folder
        source.mkdir()
        for path, value in {name: text.encode(), **(extra or {})}.items():
            f = source / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(value)
        return self.store.publish(source, title or folder, project="Example", entrypoint=name)

    def tree(self):
        return {p.relative_to(self.store.root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.store.root.rglob("*")}

    def test_included_links_open_local_members_and_originals_rebuild(self):
        first = self.publish("Graph", '<img src="../chart.png">', name="charts/a b.html",
                             extra={"chart.png": b"\x89PNG"}, title="<Graph & data>")
        key = first["report_id"]
        source = f"""<!doctype html><html><body>
<a href="{self.config.base_url}#project=Example">Library</a>
<!-- <a href="{first['url']}">Mock</a> -->
<script>const url = '{first['url']}';</script>
<a id="target" href="{first['url']}?x=1&amp;y=2#chart">Graph</a>
<a href="sections/">Page</a><a href="#target">here</a></body></html>"""
        extra = {"sections/index.html": f'<base href="{first["url"]}"><img src="../chart.png">'.encode()}
        main = self.publish("Main", source, extra=extra)
        mid = main["report_id"]
        shutil.rmtree(self.root / "Graph")
        shutil.rmtree(self.root / "Main")
        before = self.tree()
        receipt = self.store.export(mid, self.output, include=[key])
        self.assertEqual(before, self.tree())
        self.assertEqual(receipt["report_ids"], [mid, key])
        self.assertEqual(receipt["sha256"], hashlib.sha256(self.output.read_bytes()).hexdigest())
        self.assertEqual(receipt["bytes"], self.output.stat().st_size)
        self.assertEqual(self.output.stat().st_mode & 0o777, 0o600)
        self.store.delete(mid)
        self.store.delete(key)
        with zipfile.ZipFile(self.output) as archive:
            self.assertIsNone(archive.testzip())
            index = archive.read("index.html").decode()
            self.assertIn("&lt;Graph &amp; data&gt;", index)
            self.assertIn(f'reports/{key}/charts/a%20b.html', index)
            body = archive.read(f"reports/{mid}/index.html").decode()
            self.assertIn(f'href="../{key}/charts/a%20b.html?x=1&amp;y=2#chart"', body)
            self.assertIn('href="sections/index.html"', body)
            self.assertIn('href="../../index.html"', body)
            self.assertIn('href="#target"', body)
            self.assertIn(f"""<script>const url = '{first['url']}';</script>""", body)
            self.assertIn(f"""<!-- <a href="{first['url']}">Mock</a> -->""", body)
            self.assertEqual(archive.read(f"originals/{mid}/index.html"), source.encode())
            nested = archive.read(f"reports/{mid}/sections/index.html").decode()
            self.assertNotIn("base href", nested)
            self.assertIn(f'src="../../{key}/chart.png"', nested)
            manifest = json.loads(archive.read("manifest.json"))
            self.assertNotIn(str(self.root), json.dumps(manifest))
            for row in manifest["reports"]:
                snapshot = row["snapshot"]
                rid = row["report_id"]
                self.assertEqual(hashlib.sha256(canonical(snapshot)).hexdigest(), rid)
                for name, digest in snapshot["files"].items():
                    view = archive.read(f"reports/{rid}/{name}")
                    actual = row["offline_files"].get(name, digest)
                    self.assertEqual(hashlib.sha256(view).hexdigest(), actual["sha256"])
                    raw = archive.read(f"originals/{rid}/{name}") if name in row["offline_files"] else view
                    self.assertEqual(hashlib.sha256(raw).hexdigest(), digest["sha256"])

    def test_only_issued_included_local_shortcuts_relocate_to_the_registered_entrypoint(self):
        self.store = Store(replace(self.config, base_url="http://example.org/reports/"))
        first = self.publish("First", "chart", name="nested/a b/index.html")
        unselected = self.publish("Other", "not included")
        key = first["report_id"]
        local, other = ("/r/" + row["report_id"][:12] for row in (first, unselected))
        with self.store.locked():
            self.store.rebuild(serving=True)
        raw = (f'<a href="{local}?x=3#part">Saved</a><a href="http://other.example{local}">Off-site</a>'
               f'<a href="{local}abcd">Unknown</a><a href="{other}">Online</a>')
        main = self.publish("Main", raw)["report_id"]
        before = self.tree()
        self.store.export(main, self.output, include=[key])
        self.assertEqual(self.tree(), before)
        with zipfile.ZipFile(self.output) as archive:
            page = archive.read(f"reports/{main}/index.html").decode()
            self.assertIn(f'href="../{key}/nested/a%20b/index.html?x=3#part"', page)
            self.assertIn(f'href="http://other.example{local}"', page)
            self.assertIn(f'href="http://example.org{local}abcd"', page)
            self.assertIn(f'href="http://example.org{other}"', page)
            self.assertEqual(archive.read(f"originals/{main}/index.html").decode(), raw)

    def test_only_selected_reports_are_saved_and_unselected_references_stay_online(self):
        first = self.publish("First", "not selected")
        key = first["report_id"]
        last = self.publish("Last", f'<a href="../{key}/">Old</a><a href="https://other.example">More</a>')
        mid = last["report_id"]
        got = self.store.export(mid, self.output)
        self.assertEqual(got["report_ids"], [mid])
        with zipfile.ZipFile(self.output) as archive:
            self.assertFalse(any(key in name for name in archive.namelist()))
            body = archive.read(f"reports/{mid}/index.html").decode()
            self.assertIn(first["url"], body)
            self.assertIn("https://other.example", body)

    def test_root_and_network_relative_links_keep_their_web_origin(self):
        item = self.publish("Here", '<a href="/help#one">Help</a><a href="//other.example/help">More</a>'
                            '<a href="https://EXAMPLE.org:443/r/#project=Example">Library</a>'
                            '<a href="mailto:reader@example.org">Contact</a>')
        key = item["report_id"]
        self.store.export(key, self.output)
        with zipfile.ZipFile(self.output) as archive:
            body = archive.read(f"reports/{key}/index.html").decode()
            self.assertIn('href="https://example.org/help#one"', body)
            self.assertIn('href="https://other.example/help"', body)
            self.assertIn('href="../../index.html"', body)
            self.assertIn('href="mailto:reader@example.org"', body)

    def test_no_overwrite_and_no_store_output(self):
        key = self.publish("Original", "ok")["report_id"]
        self.output.write_bytes(b"existing")
        alias = self.root / "alias"
        alias.symlink_to(self.root, target_is_directory=True)
        for path in (self.output, alias / "other.zip", self.store.root / "public/x.zip",
                     Path("/" + str(self.store.root / "public/x.zip")),
                     self.root / "other.tar", Path("relative.zip")):
            with self.subTest(path=path), self.assertRaises((OSError, ValueError)):
                self.store.export(key, path)
        self.assertEqual(self.output.read_bytes(), b"existing")
        self.assertFalse((self.root / "other.zip").exists())
        self.assertFalse((self.store.root / "public/x.zip").exists())
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.store.export(key, self.root / "unique.zip", include=[key])

    def test_modified_or_disappearing_members_leave_no_partial_output(self):
        for name in ("data.bin", "index.html"):
            with self.subTest(name=name):
                item = self.publish("Case-" + name, "test " + name, extra={"data.bin": b"xyz"})
                member = Path(item["snapshot_path"]) / name
                member.write_bytes(b"x" * member.stat().st_size)
                with self.assertRaisesRegex(ValueError, "differs"):
                    self.store.export(item["report_id"], self.output)
                self.assertFalse(self.output.exists())
        key = self.publish("Gone", "ok")["report_id"]
        write = self.store._write_export

        def remove_after_copy(target, records):
            result = write(target, records)
            self.store.delete(key)
            return result

        with patch.object(self.store, "_write_export", side_effect=remove_after_copy):
            with self.assertRaisesRegex(ValueError, "published"):
                self.store.export(key, self.output)
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.root.glob(".report-export-*")))

    def test_another_writer_wins_without_overwrite(self):
        key = self.publish("First", "complete")["report_id"]
        write = self.store._write_export

        def other_writer(target, records):
            self.output.write_bytes(b"won")
            return write(target, records)

        with patch.object(self.store, "_write_export", side_effect=other_writer):
            with self.assertRaises(FileExistsError):
                self.store.export(key, self.output)
        self.assertEqual(self.output.read_bytes(), b"won")

    def test_cli_local_store_without_hosting_and_no_automatic_selection(self):
        self.config = replace(self.config, base_url=None, cache_rotation_enabled=False)
        self.store = Store(self.config)
        first = self.publish("One", "original")
        second = self.publish("Two", "second")
        output = io.StringIO()
        with patch.object(cli, "load", return_value=self.config), redirect_stdout(output), \
                patch.object(cli, "ensure_server") as host:
            self.assertEqual(cli.main(["--json", "export", first["report_id"], "--include", second["report_id"],
                                       "--output", str(self.output)]), 0)
            host.assert_not_called()
        got = json.loads(output.getvalue())
        self.assertEqual(got["relocated_pages"], 0)
        self.assertEqual(got["report_ids"], [first["report_id"], second["report_id"]])
        self.assertIn("index.html", cli.readable(got))

    def test_invalid_or_oversized_html_fails_cleanly(self):
        key = self.publish("First", "content")["report_id"]
        with patch.object(rotation, "MAX_PAGE_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "limit"):
                self.store.export(key, self.output)
        self.assertFalse(self.output.exists())
        with self.assertRaisesRegex(ValueError, "exact"):
            self.store.export("../outside", self.output)
