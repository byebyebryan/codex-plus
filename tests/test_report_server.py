"""Actual HTTP and isolated tmux lifecycle acceptance checks."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from dataclasses import replace
from http.client import HTTPConnection
from http.server import HTTPServer
import io
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

from codex_plus.reports.config import Config, load
from codex_plus.reports import cli, hosting, mcp, server
from codex_plus.reports.store import Store


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='report-server-'); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1', 0)); self.port = reservation.getsockname()[1]
        self.options = Config(self.root / 'data', f'http://fixture.invalid:{self.port}/reports/', server_bind='127.0.0.1')
        self.config = self.root / 'report.toml'
        self.config.write_text(f'schema = 1\ndata_root = {json.dumps(str(self.options.data_root))}\n'
                               f'base_url = {json.dumps(self.options.base_url)}\nserver_bind = "127.0.0.1"\n')
        self.opener = build_opener(ProxyHandler({}))
        self.store = Store(self.options)

    def web(self, options=None, *, serialized=False):
        web = server.make_server(options or self.options)
        if serialized:
            web.process_request = HTTPServer.process_request.__get__(web)
        Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close); self.addCleanup(web.shutdown)
        return f'http://127.0.0.1:{self.port}'

    def publish(self):
        source = self.root / 'export'; source.mkdir()
        (source / 'index.html').write_text('<h1>Static report</h1><script src="assets/app.js"></script>')
        (source / 'assets').mkdir(); (source / 'assets/app.js').write_text('document.title="Loaded";')
        (source / 'résumé.html').write_text('<h1>Unicode</h1>')
        (source / 'nested').mkdir(); (source / 'nested/index.html').write_text('<h1>Nested</h1>')
        return self.store.publish(source, 'Static report')

    def test_http_serves_assets_head_unicode_and_correct_nested_index_redirect(self):
        report = self.publish(); url = self.web() + '/reports/' + report['report_id']
        for suffix, text in [('/', b'Static report'), ('/assets/app.js', b'Loaded'),
                             ('/r%C3%A9sum%C3%A9.html', b'Unicode'), ('/nested/index.html', b'Nested'), ('/nested/', b'Nested')]:
            with self.opener.open(url + suffix, timeout=3) as response:
                self.assertEqual(response.status, 200); self.assertIn(text, response.read())
                if 'nested' in suffix: self.assertIn('/nested/', response.geturl())
        with self.opener.open(Request(url + '/', method='HEAD'), timeout=3) as response:
            self.assertEqual(response.status, 200); self.assertEqual(response.read(), b'')
        with self.opener.open(f'http://127.0.0.1:{self.port}/reports/_server-health', timeout=3) as response:
            value = json.load(response)
            self.assertEqual(value['component'], 'codex-report-server'); self.assertNotIn('data_root', value)
            self.assertNotIn('cache_view_tracking', value)

    def test_cache_view_tracking_records_only_successful_registered_entrypoint_gets(self):
        options = replace(self.options, cache_rotation_enabled=True)
        store = Store(options)

        def publish(name, files, entrypoint):
            source = self.root / name; source.mkdir()
            for path, body in files.items():
                target = source / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(body)
            return store.publish(source, name, entrypoint=entrypoint)

        root_entry = publish('root-entry', {'index.html': '<h1>Root</h1>',
                                           'index.htm': '<h1>Unregistered alternative</h1>',
                                           'assets/app.js': 'loaded',
                                           'nested/index.html': '<h1>Nested</h1>'}, 'index.html')
        nested_entry = publish('nested-entry', {'index.html': '<h1>Root</h1>',
                                                 'nested/index.html': '<h1>Nested entry</h1>'},
                               'nested/index.html')
        htm_entry = publish('htm-entry', {'index.htm': '<h1>HTM</h1>'}, 'index.htm')
        unicode_entry = publish('unicode-entry', {'index.html': '<h1>Other</h1>',
                                                   'résumé.html': '<h1>Unicode entry</h1>'},
                                'résumé.html')
        base = self.web(options, serialized=True) + '/reports/'

        class NoRedirect(HTTPRedirectHandler):
            def redirect_request(self, request, fp, code, message, headers, new_url):
                return None

        no_redirect = build_opener(ProxyHandler({}), NoRedirect())
        with patch.object(Store, 'record_view', autospec=True) as record_view:
            with self.opener.open(base + root_entry['report_id'] + '/', timeout=3) as response:
                self.assertEqual(response.status, 200); self.assertIn(b'Root', response.read())
            with self.opener.open(base + root_entry['report_id'] + '/index.html?view=1', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(base + root_entry['report_id'] + '/assets/app.js', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(base + root_entry['report_id'] + '/nested/', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(Request(base + root_entry['report_id'] + '/', method='HEAD'), timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()

            with self.assertRaises(HTTPError) as redirect:
                no_redirect.open(base + nested_entry['report_id'] + '/nested', timeout=3)
            self.assertEqual(redirect.exception.code, 301); redirect.exception.close()
            with self.opener.open(base + nested_entry['report_id'] + '/nested/', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(base + nested_entry['report_id'] + '/nested/index.html', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()

            with self.opener.open(base + htm_entry['report_id'] + '/', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(base + htm_entry['report_id'] + '/index.htm', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(base + unicode_entry['report_id'] + '/r%C3%A9sum%C3%A9.html?x=1', timeout=3) as response:
                self.assertEqual(response.status, 200); self.assertIn(b'Unicode entry', response.read())

            with self.assertRaises(HTTPError) as missing:
                self.opener.open(base + root_entry['report_id'] + '/missing.html', timeout=3)
            self.assertEqual(missing.exception.code, 404); missing.exception.close()
            with self.assertRaises(HTTPError) as redirect:
                no_redirect.open(base + root_entry['report_id'], timeout=3)
            self.assertEqual(redirect.exception.code, 301); redirect.exception.close()
            with self.opener.open(base, timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(base + '_server-health', timeout=3) as response:
                health_value = json.load(response)
                self.assertIs(health_value['cache_view_tracking'], True)
            with self.opener.open(Request(base + root_entry['report_id'] + '/',
                                          headers={'User-Agent': 'codex-plus-report/1'}), timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            with self.opener.open(Request(base + root_entry['report_id'] + '/',
                                          headers={'User-Agent': 'Codex-plus-report/1'}), timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()

            # Health acts as a barrier after the preceding request. A response
            # with Content-Length can arrive before its post-send view is recorded.
            with self.opener.open(base + '_server-health', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            self.assertEqual(
                [(args[1], args[2]) for args, _ in record_view.call_args_list],
                [(root_entry['report_id'], root_entry['created_at']),
                 (root_entry['report_id'], root_entry['created_at']),
                 (nested_entry['report_id'], nested_entry['created_at']),
                 (nested_entry['report_id'], nested_entry['created_at']),
                 (htm_entry['report_id'], htm_entry['created_at']),
                 (htm_entry['report_id'], htm_entry['created_at']),
                 (unicode_entry['report_id'], unicode_entry['created_at']),
                 (root_entry['report_id'], root_entry['created_at'])])

            connection = HTTPConnection('127.0.0.1', self.port, timeout=3)
            self.addCleanup(connection.close)
            target = f'/reports/{root_entry["report_id"]}/index.html'
            connection.request('GET', target)
            initial = connection.getresponse()
            modified = initial.getheader('Last-Modified')
            self.assertIsNotNone(modified)
            self.assertEqual(initial.status, 200); initial.read()
            connection.request('GET', target, headers={'If-Modified-Since': modified})
            cached = connection.getresponse()
            self.assertEqual(cached.status, 304); self.assertEqual(cached.read(), b'')

            with self.opener.open(base + '_server-health', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            self.assertEqual(record_view.call_count, 10)

            record_view.side_effect = OSError('simulated view-recording failure')
            with self.opener.open(base + root_entry['report_id'] + '/', timeout=3) as response:
                self.assertEqual(response.status, 200); self.assertIn(b'Root', response.read())
            with patch.object(Store, 'record', side_effect=ValueError('simulated metadata read failure')):
                with self.opener.open(base + root_entry['report_id'] + '/', timeout=3) as response:
                    self.assertEqual(response.status, 200); self.assertIn(b'Root', response.read())
            with self.opener.open(base + '_server-health', timeout=3) as response:
                self.assertEqual(response.status, 200); response.read()
            self.assertEqual(record_view.call_count, 11)

    def test_http_expiry_removes_temporary_link_and_preserves_durable_bytes(self):
        source = self.root / "report.html"
        original = b"<h1>Fixture report</h1>"
        source.write_bytes(original)
        deadline = "2030-01-02T00:00:00.000000+00:00"
        with patch("codex_plus.reports.store.timestamp", return_value="2030-01-01T00:00:00.000000+00:00"):
            durable = self.store.publish(source, "Result")
            temporary = self.store.publish(source, "Result", expires_at=deadline)
        base = self.web() + "/reports/"
        paths = [base + report["report_id"] + "/report.html" for report in (durable, temporary)]
        for url in paths:
            with self.opener.open(url, timeout=3) as response:
                self.assertEqual(response.read(), original)
        with patch("codex_plus.reports.store.timestamp", return_value=deadline):
            self.assertEqual(self.store.expire(apply=True)["expired"], [temporary["report_id"]])
        with self.opener.open(paths[0], timeout=3) as response:
            self.assertEqual(response.read(), original)
        with self.assertRaises(HTTPError) as failure:
            self.opener.open(paths[1], timeout=3)
        self.assertEqual(failure.exception.code, 404)
        failure.exception.close()
        self.assertEqual(source.read_bytes(), original)

    def test_http_refuses_private_paths_traversal_listing_and_symlinks(self):
        report = self.publish(); url = self.web()
        private = self.root / 'private.txt'; private.write_text('private sentinel')
        (Path(report['snapshot_path']) / 'link.txt').symlink_to(private)
        for path in ['/', '/metadata/store.json', '/reports/../metadata/store.json', '/reports/%2e%2e/private.txt',
                     f'/reports/{report["report_id"]}/assets/', f'/reports/{report["report_id"]}/link.txt',
                     '/reports/%FF', '/reports/.write-partial']:
            with self.assertRaises(HTTPError) as failure:
                self.opener.open(url + path, timeout=3)
            self.assertEqual(failure.exception.code, 404, path)
            failure.exception.close()

    def test_http_serves_write_prefixed_snapshot_files_but_hides_store_temporaries(self):
        source = self.root / 'reserved-export'; source.mkdir()
        (source / '.write-report.html').write_text('<h1>Complete report</h1>')
        (source / '.write-assets').mkdir()
        (source / '.write-assets/data.json').write_text('{"complete":true}')
        report = self.store.publish(source, 'Reserved names', entrypoint='.write-report.html')
        url = self.web() + '/reports/'
        for name, body in [('.write-report.html', b'Complete report'),
                           ('.write-assets/data.json', b'"complete":true')]:
            with self.opener.open(url + report['report_id'] + '/' + name, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(body, response.read())
        (self.store.root / 'public/.write-uncommitted').write_text('private partial index')
        with self.assertRaises(HTTPError) as failure:
            self.opener.open(url + '.write-uncommitted', timeout=3)
        self.assertEqual(failure.exception.code, 404)
        failure.exception.close()

    def test_hosting_check_is_generic_http_without_tailscale_or_tmux(self):
        self.publish(); self.web()
        resolve = socket.getaddrinfo
        def lookup(host, *args, **kwargs):
            return resolve('127.0.0.1' if host == 'fixture.invalid' else host, *args, **kwargs)
        with patch('socket.getaddrinfo', side_effect=lookup), patch('subprocess.run', side_effect=AssertionError('no external command')):
            self.assertEqual(hosting.inspect_hosting(self.options)['state'], 'verified')
        self.assertEqual(server.health(self.options)['fingerprint'], server.fingerprint(self.options))

    def test_foreground_http_rejects_https_and_unowned_store(self):
        with self.assertRaises(ValueError): server.make_server(Config(self.root / 'https', 'https://fixture.invalid/reports/'))
        self.options.data_root.mkdir(); (self.options.data_root / 'other.txt').write_text('untouched')
        with self.assertRaises(ValueError): server.make_server(self.options)
        self.assertEqual((self.options.data_root / 'other.txt').read_text(), 'untouched')

    def automatic_controller(self):
        self.config.write_text(self.config.read_text() + 'server_autostart = true\n')
        options = load(self.config)
        controller = server.Controller(options, self.config, socket_path=self.root / 'tmux.sock')
        self.addCleanup(lambda: controller.tmux('kill-session', '-t', '=' + controller.session, optional=True))
        return options, controller

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_cli_and_mcp_publish_start_reuse_and_restore_hosting_while_reads_do_not(self):
        _, controller = self.automatic_controller()
        source = self.root / 'report.html'; source.write_text('<h1>On-demand report</h1>')
        adapter = mcp.Server(self.config)
        def call(name, arguments):
            return adapter.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                'params': {'name': name, 'arguments': arguments}})['result']
        resolve = socket.getaddrinfo
        def lookup(host, *args, **kwargs):
            return resolve('127.0.0.1' if host == 'fixture.invalid' else host, *args, **kwargs)
        with patch('codex_plus.reports.server.Controller', return_value=controller), patch('socket.getaddrinfo', side_effect=lookup):
            self.assertEqual(call('report_list', {})['structuredContent']['reports'], [])
            self.assertFalse(self.options.data_root.exists())
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(cli.main(['--config', str(self.config), '--json', 'publish',
                    '--source', str(source), '--title', 'On-demand report', '--check-delivery']), 0)
            first = json.loads(output.getvalue())
            self.assertEqual(first['server']['state'], 'running')
            self.assertFalse(first['server']['reused'])
            self.assertEqual(first['delivery']['state'], 'verified')
            second = call('report_publish', {'source': str(source), 'title': 'On-demand report'})['structuredContent']
            self.assertTrue(second['server']['reused'])
            self.assertEqual(second['server']['pid'], first['server']['pid'])
            self.assertEqual(second['report_id'], first['report_id'])
            with controller.locked(): controller.stop_owned()
            self.assertFalse(call('report_get', {'report_id': first['report_id']})['isError'])
            self.assertEqual(controller.status()['state'], 'stopped')
            restored = call('report_publish', {'source': str(source), 'title': 'On-demand report'})['structuredContent']
            self.assertEqual(restored['server']['state'], 'running')
            self.assertFalse(restored['server']['reused'])
            self.assertEqual(restored['delivery']['state'], 'verified')
            self.assertTrue(Path(first['snapshot_path']).is_dir())

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_automatic_hosting_recovers_only_a_dead_owned_pane(self):
        options, controller = self.automatic_controller()
        first = controller.start()
        os.kill(first['pid'], signal.SIGTERM)
        deadline = time.monotonic() + 3
        while not controller.owned()['dead']:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        with patch('codex_plus.reports.server.Controller', return_value=controller):
            restored = hosting.ensure_server(options, self.config)
        self.assertEqual(restored['state'], 'running')
        self.assertNotEqual(first['pid'], restored['pid'])
        controller.tmux('split-window', '-d', '-t', restored['session_id'], 'sleep', '60')
        with patch('codex_plus.reports.server.Controller', return_value=controller):
            refused = hosting.ensure_server(options, self.config)
        self.assertEqual(refused['state'], 'unavailable')
        self.assertEqual(len(controller.tmux('list-panes', '-s', '-t', restored['session_id'], '-F', '#{pane_id}').splitlines()), 2)

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_automatic_startup_failure_retains_publication_and_foreign_session(self):
        options, controller = self.automatic_controller()
        sid = controller.tmux('new-session', '-d', '-P', '-F', '#{session_id}', '-s', controller.session, 'sleep', '60')
        source = self.root / 'report.html'; source.write_text('<h1>Stored despite unavailable hosting</h1>')
        output = io.StringIO()
        with patch('codex_plus.reports.server.Controller', return_value=controller), redirect_stdout(output):
            self.assertEqual(cli.main(['--config', str(self.config), '--json', 'publish',
                '--source', str(source), '--title', 'Stored report']), 0)
        receipt = json.loads(output.getvalue())
        self.assertEqual(receipt['publication'], 'created')
        self.assertEqual(receipt['server']['state'], 'unavailable')
        self.assertTrue(Path(receipt['snapshot_path']).is_dir())
        self.assertEqual(controller.tmux('display-message', '-p', '-t', '=' + controller.session + ':', '#{session_id}'), sid)
        with patch('codex_plus.reports.server.Controller') as constructor:
            self.assertIsNone(hosting.ensure_server(self.options, self.config))
            changed = hosting.ensure_server(replace(options, data_root=self.root / 'different'), self.config)
            self.assertEqual(changed['state'], 'unavailable')
            constructor.assert_not_called()
        with self.assertRaises(ValueError): replace(options, server_autostart='yes')

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_cache_activation_and_deactivation_require_explicit_server_restart(self):
        report = self.publish()
        socket_path = self.root / 'tmux.sock'
        tmux_control = server.Controller(self.options, self.config, socket_path=socket_path)
        self.addCleanup(lambda: tmux_control.tmux('kill-server', optional=True))

        def write_config(cache_enabled):
            self.config.write_text(
                f'schema = 1\ndata_root = {json.dumps(str(self.options.data_root))}\n'
                f'base_url = {json.dumps(self.options.base_url)}\nserver_bind = "127.0.0.1"\n'
                f'server_autostart = true\ncache_rotation_enabled = {str(cache_enabled).lower()}\n')
            return load(self.config)

        def assert_report_served():
            url = f'http://127.0.0.1:{self.port}/reports/{report["report_id"]}/'
            with self.opener.open(url, timeout=3) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(b'Static report', response.read())

        def assert_health_tracking(expected):
            url = f'http://127.0.0.1:{self.port}/reports/_server-health'
            with self.opener.open(url, timeout=3) as response:
                value = json.load(response)
            self.assertEqual(value.get('cache_view_tracking', False), expected)
            return value

        config = write_config(False)
        controller = server.Controller(config, self.config, socket_path=socket_path)
        first = controller.start()
        self.assertTrue(first['serving'])
        self.assertTrue(first['cache_view_tracking_compatible'])
        self.assertFalse(first['cache_view_tracking_configured'])
        self.assertFalse(first['cache_view_tracking_advertised'])
        assert_report_served()
        assert_health_tracking(False)

        # Activate the disposable store while the already-running HTTP process
        # still has its original disabled tracking setting in memory.
        config = write_config(True)
        cache_store = Store(config)
        plan = cache_store.preview_rotation()
        cache_store.activate_rotation(plan['plan_digest'])
        controller = server.Controller(config, self.config, socket_path=socket_path)
        stale = controller.status()
        self.assertEqual(stale['state'], 'running')
        self.assertTrue(stale['serving'])
        self.assertTrue(stale['cache_view_tracking_configured'])
        self.assertFalse(stale['cache_view_tracking_advertised'])
        self.assertFalse(stale['cache_view_tracking_compatible'])
        self.assertIn('Restart explicitly', stale['detail'])
        self.assertEqual(stale['pid'], first['pid'])
        status_output = io.StringIO()
        with redirect_stdout(status_output):
            self.assertEqual(server.main(['--config', str(self.config), '--tmux-socket', str(socket_path), 'status']), 0)
        self.assertIn('Cache view tracking is mismatched', status_output.getvalue())
        self.assertIn('Restart explicitly', status_output.getvalue())
        with self.assertRaisesRegex(ValueError, 'Restart explicitly'):
            controller.start()
        with patch('codex_plus.reports.server.Controller', return_value=controller):
            ensured = hosting.ensure_server(config, self.config)
        self.assertEqual(ensured['state'], 'unavailable')
        self.assertIn('Restart explicitly', ensured['detail'])
        still_stale = controller.status()
        self.assertEqual(still_stale['session_id'], first['session_id'])
        self.assertEqual(still_stale['pid'], first['pid'])
        assert_report_served()
        assert_health_tracking(False)

        active = controller.start(restart=True)
        self.assertNotEqual(active['pid'], first['pid'])
        self.assertTrue(active['serving'])
        self.assertTrue(active['cache_view_tracking_compatible'])
        self.assertTrue(active['cache_view_tracking_configured'])
        self.assertTrue(active['cache_view_tracking_advertised'])
        assert_report_served()
        assert_health_tracking(True)
        deadline = time.monotonic() + 3
        record = cache_store.record(report['report_id'])
        while cache_store._view_time(record) is None and time.monotonic() < deadline:
            assert_report_served()
            time.sleep(0.02)
        self.assertIsNotNone(cache_store._view_time(record))

        # Deactivate the same disposable cache under its compatible legacy
        # config while the tracking-enabled server remains alive.
        config = write_config(False)
        Store(config).deactivate_rotation()
        controller = server.Controller(config, self.config, socket_path=socket_path)
        stale = controller.status()
        self.assertEqual(stale['state'], 'running')
        self.assertTrue(stale['serving'])
        self.assertFalse(stale['cache_view_tracking_configured'])
        self.assertTrue(stale['cache_view_tracking_advertised'])
        self.assertFalse(stale['cache_view_tracking_compatible'])
        self.assertIn('Restart explicitly', stale['detail'])
        with self.assertRaisesRegex(ValueError, 'Restart explicitly'):
            controller.start()
        with patch('codex_plus.reports.server.Controller', return_value=controller):
            ensured = hosting.ensure_server(config, self.config)
        self.assertEqual(ensured['state'], 'unavailable')
        self.assertIn('Restart explicitly', ensured['detail'])
        assert_report_served()
        assert_health_tracking(True)

        legacy = controller.start(restart=True)
        self.assertNotEqual(legacy['pid'], active['pid'])
        self.assertTrue(legacy['serving'])
        self.assertTrue(legacy['cache_view_tracking_compatible'])
        self.assertFalse(legacy['cache_view_tracking_configured'])
        self.assertFalse(legacy['cache_view_tracking_advertised'])
        assert_report_served()
        assert_health_tracking(False)

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_tmux_survives_launcher_exit_reuses_session_and_preserves_other_sessions(self):
        controller = server.Controller(self.options, self.config, socket_path=self.root / 'tmux.sock')
        self.addCleanup(lambda: controller.tmux('kill-session', '-t', '=unrelated-test', optional=True))
        self.addCleanup(lambda: controller.tmux('kill-session', '-t', '=' + controller.session, optional=True))
        controller.tmux('new-session', '-d', '-s', 'unrelated-test', 'sleep', '60')
        command = [sys.executable, '-B', str(Path(__file__).resolve().parents[1] / 'scripts/codex-report-server'),
                   '--config', str(self.config), '--tmux-socket', str(self.root / 'tmux.sock'), '--json', 'start']
        def start():
            result = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        with ThreadPoolExecutor(max_workers=3) as pool:
            receipts = list(pool.map(lambda _: start(), range(3)))
        self.assertEqual(len({x['session_id'] for x in receipts}), 1)
        self.assertEqual(sum(not x['reused'] for x in receipts), 1)
        self.assertEqual(controller.status()['state'], 'running')
        report = self.publish()
        with self.opener.open(f'http://127.0.0.1:{self.port}/reports/{report["report_id"]}/', timeout=3) as response:
            self.assertEqual(response.status, 200)
        original = controller.status()['session_id']
        self.assertNotEqual(controller.start(restart=True)['session_id'], original)
        with controller.locked(): controller.stop_owned()
        self.assertEqual(controller.status()['state'], 'stopped')
        self.assertTrue(controller.tmux('display-message', '-p', '-t', '=unrelated-test:', '#{session_id}').startswith('$'))
        self.assertTrue(Path(report['snapshot_path']).is_dir())

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_default_controller_uses_shared_socket_from_an_alternate_tmux_client(self):
        private_root = self.root / 'tmux-root'; private_root.mkdir(mode=0o700)
        with patch.dict(os.environ, {'TMUX_TMPDIR': str(private_root)}):
            shared = server.Controller(self.options, self.config)
        self.addCleanup(lambda: shared.tmux('kill-server', optional=True))
        first = shared.start()
        alternate_socket = self.root / 'alternate.sock'
        alternate = server.Controller(self.options, self.config, socket_path=alternate_socket)
        self.addCleanup(lambda: alternate.tmux('kill-server', optional=True))
        alternate.tmux('new-session', '-d', '-s', 'unrelated-client', 'sleep', '60')
        alternate_pid = alternate.tmux('display-message', '-p', '-t', '=unrelated-client:', '#{pid}')
        with patch.dict(os.environ, {'TMUX_TMPDIR': str(private_root),
                'TMUX': f'{alternate_socket},{alternate_pid},0', 'TMUX_PANE': '%0'}):
            from_client = server.Controller(self.options, self.config)
            reused = from_client.start()
            self.assertTrue(reused['reused'])
            self.assertEqual(reused['pid'], first['pid'])
            with from_client.locked(): from_client.stop_owned()
        self.assertEqual(shared.status()['state'], 'stopped')
        self.assertTrue(alternate.tmux('display-message', '-p', '-t', '=unrelated-client:', '#{session_id}').startswith('$'))

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_tmux_refuses_foreign_named_session_and_additional_user_panes(self):
        controller = server.Controller(self.options, self.config, socket_path=self.root / 'tmux.sock')
        self.addCleanup(lambda: controller.tmux('kill-session', '-t', '=' + controller.session, optional=True))
        sid = controller.tmux('new-session', '-d', '-P', '-F', '#{session_id}', '-s', controller.session, 'sleep', '60')
        with self.assertRaises(ValueError): controller.start()
        with self.assertRaises(ValueError): controller.stop_owned()
        self.assertEqual(controller.tmux('display-message', '-p', '-t', '=' + controller.session + ':', '#{session_id}'), sid)
        controller.tmux('kill-session', '-t', sid)
        receipt = controller.start()
        controller.tmux('split-window', '-d', '-t', receipt['session_id'], 'sleep', '60')
        with self.assertRaises(ValueError): controller.stop_owned()
        self.assertEqual(len(controller.tmux('list-panes', '-t', receipt['session_id'], '-F', '#{pane_id}').splitlines()), 2)


if __name__ == '__main__': unittest.main()
