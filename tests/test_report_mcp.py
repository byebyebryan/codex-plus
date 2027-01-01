import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from codex_plus.reports import cli
from codex_plus.reports.config import Config, load
from codex_plus.reports.mcp import Server, definitions
from codex_plus.reports.store import Store


class ReportMCPTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.store = self.root / "store"
        self.server = Server(self.root / "missing.toml", self.store)

    def call(self, name, arguments=None):
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": name, "arguments": arguments or {}}})["result"]

    def test_discovery_needs_neither_configuration_state_nor_native_context(self):
        with patch("subprocess.run", side_effect=AssertionError("unexpected native command")):
            for method in ("initialize", "tools/list"):
                response = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": method})
                self.assertIn("result", response)
            self.assertEqual(self.call("report_list")["structuredContent"]["reports"], [])
        self.assertFalse(self.store.exists())
        tools = {t["name"]: t for t in definitions()}
        self.assertTrue(tools["report_list"]["annotations"]["readOnlyHint"])
        self.assertTrue(tools["report_delete"]["annotations"]["destructiveHint"])
        self.assertFalse(tools["report_publish"]["annotations"]["idempotentHint"])
        self.assertEqual(set(tools), {"report_publish", "report_get", "report_list", "report_delete"})
        self.assertEqual(tools["report_publish"]["inputSchema"]["properties"]["expires_at"],
                         {"type": "string", "minLength": 1, "maxLength": 64})
        self.assertNotIn("expires_at", tools["report_publish"]["inputSchema"]["required"])
        instructions = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})["result"]["instructions"]
        self.assertIn("durable by default", instructions)
        self.assertIn("owner-scheduled cleanup", instructions)
        self.assertIn("link its exact snapshot URL in the first final answer", instructions)

    def test_cache_config_is_opt_in_and_uses_contextual_limits(self):
        legacy = Config(self.root / "legacy")
        self.assertFalse(legacy.cache_rotation_enabled)
        self.assertEqual(legacy.max_store_bytes, 5 * 1024**3)
        self.assertEqual(legacy.max_store_reports, 1000)

        opted_in = Config(self.root / "cache", cache_rotation_enabled=True)
        self.assertEqual(opted_in.max_report_age_days, 100)
        self.assertEqual(opted_in.max_store_bytes, 10 * 1024**3)
        self.assertEqual(opted_in.max_store_reports, 1000)
        bounded = Config(self.root / "bounded-cache", cache_rotation_enabled=True,
                         max_store_bytes=3 * 1024**3, max_report_age_days=14)
        self.assertEqual(bounded.max_store_bytes, 3 * 1024**3)
        self.assertEqual(bounded.max_report_age_days, 14)

        options = self.root / "cache.toml"
        options.write_text("schema=1\ncache_rotation_enabled=true\n")
        self.assertEqual(load(options, data_root=opted_in.data_root), opted_in)
        options.write_text("schema=1\n")
        self.assertEqual(load(options, data_root=legacy.data_root), legacy)
        for age in (True, 0, 3651, "60"):
            with self.assertRaises(ValueError):
                Config(self.root / "invalid", max_report_age_days=age)
        with self.assertRaises(ValueError):
            Config(self.root / "invalid", cache_rotation_enabled=1)

    def test_cache_limits_can_be_overridden_independently(self):
        options = self.root / "cache.toml"
        for overrides, expected in (
            ("max_store_reports=700", (100, 10 * 1024**3, 700)),
            ("max_report_age_days=60", (60, 10 * 1024**3, 1000)),
            ("max_store_bytes=8589934592", (100, 8 * 1024**3, 1000)),
            ("max_report_age_days=60\nmax_store_bytes=8589934592\nmax_store_reports=800",
             (60, 8 * 1024**3, 800)),
        ):
            with self.subTest(overrides=overrides):
                options.write_text(f"schema=1\ncache_rotation_enabled=true\n{overrides}\n")
                cfg = load(options, data_root=self.store)
                self.assertEqual((cfg.max_report_age_days, cfg.max_store_bytes, cfg.max_store_reports), expected)
        self.assertFalse(self.store.exists())

    def test_cli_cache_lifecycle_commands_forward_exact_plan_and_disabled_config(self):
        enabled = Config(self.store, cache_rotation_enabled=True)
        compatible = Config(self.store, max_store_bytes=4 * 1024**3, max_store_reports=800)
        fake_store = MagicMock()
        fake_store.preview_rotation.return_value = {"plan_digest": "a" * 64, "victims": [],
                                                    "projected_quotas": {"bytes": {"remaining": 1}}}
        fake_store.activate_rotation.return_value = {"status": "activated", "plan_digest": "a" * 64,
                                                     "rotation": {"evicted": []}}
        fake_store.deactivate_rotation.return_value = {"status": "deactivated"}
        output = io.StringIO()
        with redirect_stdout(output), patch("codex_plus.reports.cli.load", side_effect=[enabled, enabled, compatible]), \
                patch("codex_plus.reports.cli.Store", return_value=fake_store) as store_factory:
            self.assertEqual(cli.main(["--json", "cache-preview"]), 0)
            self.assertEqual(json.loads(output.getvalue().splitlines()[-1])["plan_digest"], "a" * 64)
            self.assertEqual(cli.main(["--json", "cache-activate", "--expected-plan", "a" * 64]), 0)
            fake_store.activate_rotation.assert_called_once_with("a" * 64)
            self.assertEqual(cli.main(["--json", "cache-deactivate"]), 0)
            disabled = store_factory.call_args_list[-1].args[0]
            self.assertFalse(disabled.cache_rotation_enabled)
            self.assertIs(disabled, compatible)
            self.assertEqual(disabled.max_store_bytes, 4 * 1024**3)
            self.assertEqual(disabled.max_store_reports, 800)
            fake_store.deactivate_rotation.assert_called_once_with()
        errors = io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as rejected:
            cli.main(["--json", "cache-activate"])
        self.assertEqual(rejected.exception.code, 2)

    def test_mcp_publish_discovery_marks_cache_mode_destructive_only_when_configured(self):
        legacy = {tool["name"]: tool for tool in definitions()}
        enabled = {tool["name"]: tool for tool in definitions(cache_rotation_enabled=True)}
        self.assertFalse(legacy["report_publish"]["annotations"]["destructiveHint"])
        self.assertTrue(enabled["report_publish"]["annotations"]["destructiveHint"])
        self.assertIn("may remove reports", enabled["report_publish"]["description"])
        self.assertEqual(set(enabled), {"report_publish", "report_get", "report_list", "report_delete"})

        options = self.root / "cache.toml"
        options.write_text("schema=1\ncache_rotation_enabled=true\n")
        configured = Server(options, self.store).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        configured_tools = {tool["name"]: tool for tool in configured["result"]["tools"]}
        self.assertTrue(configured_tools["report_publish"]["annotations"]["destructiveHint"])
        options.write_text("not valid TOML =\n")
        malformed = Server(options, self.store).handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        malformed_tools = {tool["name"]: tool for tool in malformed["result"]["tools"]}
        self.assertFalse(malformed_tools["report_publish"]["annotations"]["destructiveHint"])
        self.assertFalse(self.store.exists())

    def test_readable_receipt_clarifies_age_cleanup_and_capacity_evictions(self):
        receipt = {"title": "Current report", "publication": "created", "url": "http://example/report",
                   "delivery": {"state": "verified"}, "catalog": {"state": "updated"},
                   "report_id": "b" * 64, "retention": {"eligible_at": "2030-01-01T00:00:00Z"},
                   "rotation": {"evicted": [{"title": "Old report", "reason": "capacity"}]}}
        rendered = cli.readable(receipt)
        self.assertIn("Eligible for age-based cleanup from 2030-01-01T00:00:00Z. "
                      "Capacity limits may evict this report sooner.", rendered)
        self.assertIn("Cache rotation evicted 1 report(s)", rendered)
        self.assertIn("Old report (capacity)", rendered)
        receipt["rotation"] = {"age": 2, "capacity": 1, "removed_bytes": 100}
        rendered = cli.readable(receipt)
        self.assertIn("Cache rotation evicted 3 report(s) (age: 2, capacity: 1)", rendered)

    def test_mcp_receipt_and_listing_explain_age_cleanup_eligibility(self):
        options = self.root / "cache.toml"
        options.write_text("schema=1\ncache_rotation_enabled=true\n")
        server = Server(options, self.store)
        source = self.root / "cache-report.html"
        source.write_text("<h1>Cache result</h1>")
        deadline = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        with patch("subprocess.run", side_effect=AssertionError("no native process expected")):
            published = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                       "params": {"name": "report_publish", "arguments": {
                                           "source": str(source), "title": "Cache result",
                                           "expires_at": deadline,
                                           "check_delivery": False}}})["result"]
            listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                                    "params": {"name": "report_list", "arguments": {}}})["result"]
            cli_output = io.StringIO()
            with redirect_stdout(cli_output):
                self.assertEqual(cli.main(["--config", str(options), "--data-root", str(self.store), "get",
                                           published["structuredContent"]["report_id"]]), 0)
        eligible_at = published["structuredContent"]["retention"]["eligible_at"]
        self.assertIn(f"Eligible for age-based cleanup from {eligible_at}. "
                      "Capacity limits may evict this report sooner.", published["content"][0]["text"])
        expiry_text = published["content"][0]["text"]
        self.assertIn(f'Temporary report deadline: {published["structuredContent"]["expires_at"]}', expiry_text)
        self.assertNotIn("eligible for owner-scheduled cleanup", expiry_text)
        self.assertIn(f"Eligible for age-based cleanup from {eligible_at}. "
                      "Capacity limits may evict this report sooner.", cli_output.getvalue())
        self.assertIn(f'Temporary report deadline: {published["structuredContent"]["expires_at"]}',
                      cli_output.getvalue())
        self.assertNotIn("eligible for owner-scheduled cleanup", cli_output.getvalue())
        self.assertEqual(listed["structuredContent"]["reports"][0]["retention"]["eligible_at"], eligible_at)
        self.assertIn(f"Eligible for age-based cleanup from {eligible_at}. "
                      "Capacity limits may evict this report sooner.", listed["content"][0]["text"])

    def test_provider_neutral_publish_and_delete_have_structured_truthful_receipts(self):
        source = self.root / "report.html"; source.write_text("<h1>Result</h1>")
        with patch("subprocess.run", side_effect=AssertionError("unexpected native command")):
            response = self.call("report_publish", {"source": str(source), "title": "Result"})
            self.assertFalse(response["isError"])
            value = response["structuredContent"]
            self.assertEqual(value["publication"], "created")
            self.assertIsNone(value["url"])
            self.assertEqual(value["delivery"]["state"], "unavailable")
            removed = self.call("report_delete", {"report_id": value["report_id"]})
        self.assertEqual(removed["structuredContent"]["state"], "deleted")
        self.assertTrue(source.is_file())

    def test_invalid_arguments_do_not_create_state(self):
        for name, arguments in (("report_list", {"limit": True}), ("report_list", {"limit": 201}),
                                ("report_get", {"report_id": "../x"}), ("report_publish", {"source": "/x"}),
                                ("report_publish", {"source": "/x", "title": "x", "expires_at": "x" * 65}),
                                ("report_publish", {"source": "/x", "title": "x",
                                                     "expires_at": "2030-01-01T00:00:00", "check_delivery": False}),
                                ("report_list", {"caller": "spoof"}), ("unknown", {})):
            self.assertTrue(self.call(name, arguments)["isError"])
        self.assertFalse(self.store.exists())

    def test_mcp_deadline_is_explicit_and_durable_publish_stays_durable(self):
        source = self.root / "temporary.html"
        source.write_text("<h1>Temporary result</h1>")
        deadline = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
        with patch("subprocess.run", side_effect=AssertionError("unexpected native command")):
            durable = self.call("report_publish", {"source": str(source), "title": "Shared",
                                                    "check_delivery": False})["structuredContent"]
            temporary = self.call("report_publish", {"source": str(source), "title": "Shared",
                                                      "expires_at": deadline, "check_delivery": False})["structuredContent"]
        self.assertNotIn("expires_at", durable)
        self.assertTrue((Path(durable["snapshot_path"]) / durable["entrypoint"]).is_file())
        self.assertEqual(temporary["expires_at"], datetime.fromisoformat(deadline).astimezone(timezone.utc).isoformat(timespec="microseconds"))
        self.assertTrue((Path(temporary["snapshot_path"]) / temporary["entrypoint"]).is_file())
        self.assertNotEqual(durable["report_id"], temporary["report_id"])

    def test_cli_deadline_flag_and_durable_default_use_isolated_store(self):
        source = self.root / "cli-report.html"
        source.write_text("<h1>CLI result</h1>")
        config = self.root / "legacy-report.toml"
        config.write_text("schema=1\n")
        cli_args = ["--config", str(config), "--data-root", str(self.store), "--json"]
        deadline = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        output = io.StringIO()
        with redirect_stdout(output), patch("subprocess.run", side_effect=AssertionError("unexpected native command")):
            self.assertEqual(cli.main([*cli_args, "publish",
                                       "--source", str(source), "--title", "Shared CLI"]), 0)
            durable = json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual(cli.main([*cli_args, "publish",
                                       "--source", str(source), "--title", "Shared CLI",
                                       "--expires-at", deadline]), 0)
            temporary = json.loads(output.getvalue().splitlines()[-1])
        self.assertNotIn("expires_at", durable)
        self.assertTrue((Path(durable["snapshot_path"]) / durable["entrypoint"]).is_file())
        self.assertEqual(temporary["expires_at"], datetime.fromisoformat(deadline).astimezone(timezone.utc).isoformat(timespec="microseconds"))
        self.assertTrue((Path(temporary["snapshot_path"]) / temporary["entrypoint"]).is_file())
        self.assertNotEqual(durable["report_id"], temporary["report_id"])
        self.assertIn("Temporary report deadline:", cli.readable(temporary))
        self.assertIn("(eligible for owner-scheduled cleanup).", cli.readable(temporary))
        invalid_root = self.root / "invalid-store"
        errors = io.StringIO()
        with redirect_stderr(errors):
            result = cli.main(["--config", str(config), "--data-root", str(invalid_root), "--json",
                               "publish", "--source", str(source),
                               "--title", "Invalid deadline", "--expires-at", "2030-01-01T00:00:00"])
        self.assertEqual(result, 1)
        self.assertIn("explicit timezone offset", errors.getvalue())
        self.assertFalse(invalid_root.exists())

    def test_cli_expiry_dry_run_preserves_durable_snapshot_and_apply_only_removes_due_temporary(self):
        source = self.root / "expiry.html"
        source.write_text("<h1>Expiry result</h1>")
        root = self.root / "expiry-store"
        config = self.root / "legacy-report.toml"
        config.write_text("schema = 1\n")
        cli_args = ["--config", str(config), "--data-root", str(root), "--json"]
        now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        deadline = (now + timedelta(days=1)).isoformat()
        output = io.StringIO()
        with patch("codex_plus.reports.store.timestamp", return_value=now.isoformat(timespec="microseconds")), \
                redirect_stdout(output):
            self.assertEqual(cli.main([*cli_args, "publish", "--source", str(source), "--title", "Shared"]), 0)
            durable = json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual(cli.main([*cli_args, "publish", "--source", str(source), "--title", "Shared",
                                       "--expires-at", deadline]), 0)
            temporary = json.loads(output.getvalue().splitlines()[-1])
        with patch("codex_plus.reports.store.timestamp",
                   return_value=(now + timedelta(days=2)).isoformat(timespec="microseconds")), \
                redirect_stdout(output):
            self.assertEqual(cli.main([*cli_args, "expire"]), 0)
            preview = json.loads(output.getvalue().splitlines()[-1])
        reader = Store(cli.load(config, data_root=root))
        self.assertEqual(preview["applied"], False)
        self.assertEqual(preview["eligible_count"], 1)
        self.assertEqual(reader.get(durable["report_id"])["state"], "published")
        self.assertEqual(reader.get(temporary["report_id"])["state"], "published")
        with patch("codex_plus.reports.store.timestamp",
                   return_value=(now + timedelta(days=2)).isoformat(timespec="microseconds")), \
                redirect_stdout(output):
            self.assertEqual(cli.main([*cli_args, "expire", "--apply"]), 0)
            applied = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual(applied["expired"], [temporary["report_id"]])
        self.assertEqual(reader.get(durable["report_id"])["state"], "published")
        self.assertFalse((root / "public" / temporary["report_id"]).exists())
        self.assertFalse((root / "metadata" / (temporary["report_id"] + ".json")).exists())

    def test_cli_expire_defaults_to_read_only_and_help_exposes_new_controls(self):
        fake_store = MagicMock()
        fake_store.expire.return_value = {"state": "dry_run", "eligible": []}
        output = io.StringIO()
        with redirect_stdout(output), patch("codex_plus.reports.cli.Store", return_value=fake_store):
            self.assertEqual(cli.main(["--data-root", str(self.store), "--json", "expire"]), 0)
            fake_store.expire.assert_called_once_with(apply=False, limit=100)
            fake_store.expire.reset_mock()
            self.assertEqual(cli.main(["--data-root", str(self.store), "--json", "expire",
                                       "--limit", "7", "--apply"]), 0)
            fake_store.expire.assert_called_once_with(apply=True, limit=7)
            fake_store.expire.return_value = {"applied": True, "failures": [{"report_id": "a" * 64}]}
            self.assertEqual(cli.main(["--data-root", str(self.store), "--json", "expire", "--apply"]), 1)
            self.assertIn('"failures"', output.getvalue().splitlines()[-1])
            fake_store.expire.return_value = {"applied": True, "failures": [], "catalog": {"state": "stale"}}
            self.assertEqual(cli.main(["--data-root", str(self.store), "--json", "expire", "--apply"]), 1)
            self.assertIn('"catalog"', output.getvalue().splitlines()[-1])
        errors = io.StringIO()
        with redirect_stderr(errors):
            self.assertEqual(cli.main(["--data-root", str(self.store), "--json", "expire", "--limit", "201"]), 1)
        self.assertIn("between 1 and 200", errors.getvalue())
        script = Path(__file__).resolve().parents[1] / "scripts/codex-plus-report"
        for command, flag in (("publish --help", "--expires-at"), ("expire --help", "--apply")):
            response = subprocess.run([sys.executable, "-B", str(script), "--data-root", str(self.store),
                                       *command.split()], text=True, capture_output=True, check=True, timeout=5,
                                      env={"PATH": "/unavailable", "PYTHONDONTWRITEBYTECODE": "1"}, cwd=self.root)
            self.assertIn(flag, response.stdout)
            self.assertEqual(response.stderr, "")

    def test_new_project_can_request_return_links_before_first_publish(self):
        cfg = self.root / "settings.toml"
        home = "https://example.invalid/library/"
        cfg.write_text(f'schema=1\nbase_url="{home}"\n')
        self.server = Server(cfg, self.store)
        label = 'North & South + 原型'
        first = self.call("report_list", {"project": label, "limit": 1})
        links = first["structuredContent"]
        self.assertEqual(links["reports"], [])
        self.assertEqual(links["catalog_url"], home)
        self.assertEqual(links["project_url"], home + "#project=North%20%26%20South%20%2B%20%E5%8E%9F%E5%9E%8B")
        self.assertIn(links["project_url"], first["content"][0]["text"])
        self.assertIsNone(self.call("report_list")["structuredContent"]["project_url"])
        self.assertFalse(self.store.exists())
        source = self.root / "index.html"
        source.write_text("<p>First export</p>")
        published = self.call("report_publish", {"source": str(source), "project": label,
                                                 "title": "First", "check_delivery": False})
        for field in ("catalog_url", "project_url"):
            self.assertEqual(published["structuredContent"][field], links[field])
        for settings in (f'base_url="{home}"\ncatalog_enabled=false', ''):
            cfg.write_text(f'schema=1\n{settings}\n')
            result = self.call("report_list", {"project": label})["structuredContent"]
            for field in ("catalog_url", "project_url"):
                self.assertIsNone(result[field])
                self.assertIsNone(result["reports"][0][field])

    def test_project_filtered_history_returns_catalog_links_without_native_state(self):
        options = self.root / 'report.toml'
        options.write_text('schema=1\nbase_url="http://starship:8787/reports/"\n')
        server = Server(options, self.store)
        source = self.root / 'report.html'; source.write_text('<h1>Earlier</h1>')
        def invoke(name, arguments):
            return server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                  'params': {'name': name, 'arguments': arguments}})['result']['structuredContent']
        with patch('subprocess.run', side_effect=AssertionError('no native process expected')):
            first = invoke('report_publish', {'source': str(source), 'title': 'Earlier',
                                               'project': 'demo', 'check_delivery': False})
            source.write_text('<h1>Later</h1>')
            later = invoke('report_publish', {'source': str(source), 'title': 'Later',
                                               'project': 'demo', 'check_delivery': False})
            invoke('report_publish', {'source': str(source), 'title': 'Other project',
                                      'project': 'other', 'check_delivery': False})
            inventory = invoke('report_list', {'project': 'demo'})
        self.assertEqual([r['report_id'] for r in inventory['reports']], [later['report_id'], first['report_id']])
        self.assertEqual(inventory['total'], 2)
        self.assertEqual(first['project_url'], 'http://starship:8787/reports/#project=demo')
        self.assertEqual(inventory['reports'][0]['project_url'], first['project_url'])

    def test_cli_stdio_is_protocol_clean_and_keeps_working_without_codex_on_path(self):
        script = Path(__file__).resolve().parents[1] / "scripts/codex-plus-report-mcp"
        requests = [json.dumps({"jsonrpc": "2.0", "id": i, "method": method}) for i, method in enumerate(("initialize", "tools/list"), 1)]
        response = subprocess.run([sys.executable, "-B", str(script), "--data-root", str(self.store)],
                                  input="\n".join(requests) + "\n", text=True, capture_output=True,
                                  env={"PATH": "/unavailable", "PYTHONDONTWRITEBYTECODE": "1"},
                                  cwd=self.root, timeout=5, check=True)
        decoded = [json.loads(line) for line in response.stdout.splitlines()]
        self.assertEqual(len(decoded), 2)
        self.assertEqual(decoded[0]["result"]["serverInfo"]["name"], "html-report")
        self.assertEqual(response.stderr, "")
        self.assertFalse(self.store.exists())

    def test_oversized_request_is_drained_and_next_request_survives(self):
        output = io.StringIO()
        self.server.serve(io.StringIO("x" * (256 * 1024 + 1) + "\n" + json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n"), output)
        responses = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertIn("error", responses[0]); self.assertEqual(responses[1]["id"], 2)


if __name__ == "__main__": unittest.main()
