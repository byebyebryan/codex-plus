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
        deadline = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
        output = io.StringIO()
        with redirect_stdout(output), patch("subprocess.run", side_effect=AssertionError("unexpected native command")):
            self.assertEqual(cli.main(["--data-root", str(self.store), "--json", "publish",
                                       "--source", str(source), "--title", "Shared CLI"]), 0)
            durable = json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual(cli.main(["--data-root", str(self.store), "--json", "publish",
                                       "--source", str(source), "--title", "Shared CLI",
                                       "--expires-at", deadline]), 0)
            temporary = json.loads(output.getvalue().splitlines()[-1])
        self.assertNotIn("expires_at", durable)
        self.assertTrue((Path(durable["snapshot_path"]) / durable["entrypoint"]).is_file())
        self.assertEqual(temporary["expires_at"], datetime.fromisoformat(deadline).astimezone(timezone.utc).isoformat(timespec="microseconds"))
        self.assertTrue((Path(temporary["snapshot_path"]) / temporary["entrypoint"]).is_file())
        self.assertNotEqual(durable["report_id"], temporary["report_id"])
        self.assertIn("Temporary report deadline:", cli.readable(temporary))
        invalid_root = self.root / "invalid-store"
        errors = io.StringIO()
        with redirect_stderr(errors):
            result = cli.main(["--data-root", str(invalid_root), "--json", "publish", "--source", str(source),
                               "--title", "Invalid deadline", "--expires-at", "2030-01-01T00:00:00"])
        self.assertEqual(result, 1)
        self.assertIn("explicit timezone offset", errors.getvalue())
        self.assertFalse(invalid_root.exists())

    def test_cli_expiry_dry_run_preserves_durable_snapshot_and_apply_only_removes_due_temporary(self):
        source = self.root / "expiry.html"
        source.write_text("<h1>Expiry result</h1>")
        root = self.root / "expiry-store"
        now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        deadline = (now + timedelta(days=1)).isoformat()
        output = io.StringIO()
        with patch("codex_plus.reports.store.timestamp", return_value=now.isoformat(timespec="microseconds")), \
                redirect_stdout(output):
            self.assertEqual(cli.main(["--data-root", str(root), "--json", "publish", "--source", str(source),
                                       "--title", "Shared"]), 0)
            durable = json.loads(output.getvalue().splitlines()[-1])
            self.assertEqual(cli.main(["--data-root", str(root), "--json", "publish", "--source", str(source),
                                       "--title", "Shared", "--expires-at", deadline]), 0)
            temporary = json.loads(output.getvalue().splitlines()[-1])
        with patch("codex_plus.reports.store.timestamp",
                   return_value=(now + timedelta(days=2)).isoformat(timespec="microseconds")), \
                redirect_stdout(output):
            self.assertEqual(cli.main(["--data-root", str(root), "--json", "expire"]), 0)
            preview = json.loads(output.getvalue().splitlines()[-1])
        reader = Store(cli.load(data_root=root))
        self.assertEqual(preview["applied"], False)
        self.assertEqual(preview["eligible_count"], 1)
        self.assertEqual(reader.get(durable["report_id"])["state"], "published")
        self.assertEqual(reader.get(temporary["report_id"])["state"], "published")
        with patch("codex_plus.reports.store.timestamp",
                   return_value=(now + timedelta(days=2)).isoformat(timespec="microseconds")), \
                redirect_stdout(output):
            self.assertEqual(cli.main(["--data-root", str(root), "--json", "expire", "--apply"]), 0)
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
