"""Environment separation across CLI/MCP, daemon discovery and real private tmux."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from codex_plus import context
from codex_plus.model_server import default_state_root, existing_socket
from codex_plus.reports import cli, config, mcp, server


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='codex-environments-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / 'home'
        self.home.mkdir()
        env = {k: v for k, v in os.environ.items() if not k.startswith(('CODEX_', 'XDG_'))}
        env.update(HOME=str(self.home), XDG_CONFIG_HOME=str(self.root / 'config'),
                   XDG_DATA_HOME=str(self.root / 'data'), XDG_STATE_HOME=str(self.root / 'state'))
        self.environ = patch.dict(os.environ, env, clear=True)
        self.environ.start(); self.addCleanup(self.environ.stop)

    def select(self, suffix):
        os.environ['CODEX_HOME'] = str(self.home / suffix)
        return context.resolve()

    def test_legacy_defaults_and_canonical_home_identity_are_readonly(self):
        legacy = context.resolve()
        self.assertTrue(legacy.legacy)
        self.assertEqual(legacy.state_root(), self.root / 'state/codex-plus')
        self.assertEqual(config.config_path(), self.root / 'config/codex-plus/report.toml')
        self.assertEqual(config.load().data_root, self.root / 'data/codex-plus/reports')
        self.assertEqual(context.report_session(config.config_path()), server.SESSION)
        other = self.select('other')
        self.assertNotEqual(other.state_root(), legacy.state_root())
        self.assertNotEqual(other.report_config(), legacy.report_config())
        self.assertNotEqual(other.report_data(), legacy.report_data())
        self.assertFalse(other.state_root().exists())
        self.assertFalse(other.report_config().exists())
        self.assertFalse(other.report_data().exists())
        other.home.mkdir()
        alias = self.home / 'alias'; alias.symlink_to(other.home)
        os.environ['CODEX_HOME'] = str(alias)
        self.assertEqual(context.resolve(), other)
        self.assertEqual(context.socket_path(), other.socket)

    def test_explicit_overrides_win_and_diagnostics_report_effective_storage(self):
        ctx = self.select('other')
        chosen = self.root / 'private.toml'
        chosen.write_text('schema=1\ndata_root=' + json.dumps(str(self.root / 'preserved-store')) + '\n')
        os.environ.update(CODEX_PLUS_REPORT_CONFIG=str(chosen),
                          CODEX_PLUS_STATE_ROOT=str(self.root / 'preserved-state'),
                          CODEX_PLUS_SOCKET='unix://' + str(self.root / 'selected.sock'))
        self.assertEqual(default_state_root(), self.root / 'preserved-state')
        self.assertEqual(config.config_path(), chosen)
        self.assertEqual(config.load().data_root, self.root / 'preserved-store')
        self.assertEqual(existing_socket(), str(self.root / 'selected.sock'))
        self.assertEqual(str(context.socket_path()), existing_socket())
        explicit = self.root / 'explicit.toml'
        self.assertEqual(ctx.report_config(explicit), explicit)
        self.assertEqual(ctx.state_root(self.root / 'explicit-state'), self.root / 'explicit-state')
        self.assertEqual(existing_socket(str(self.root / 'explicit.sock')), str(self.root / 'explicit.sock'))
        info = context.describe()
        self.assertEqual(info['report_data_root'], str(self.root / 'preserved-store'))
        self.assertFalse(info['daemon_checked'])
        for key in ('CODEX_HOME', 'CODEX_PLUS_REPORT_CONFIG', 'CODEX_PLUS_STATE_ROOT', 'CODEX_PLUS_SOCKET'):
            with patch.dict(os.environ, {key: 'relative/path'}):
                with self.assertRaises(ValueError): context.describe()

    def test_install_snippets_can_pin_home_without_host_specific_profile_names(self):
        from codex_plus import package as runtime_package
        from codex_plus.reports import package as report_package
        home = self.home / 'other'
        runtime = runtime_package.mcp_config(self.root / 'runtime', enabled=False, codex_home=home)
        report = report_package.mcp_config(self.root / 'reports', enabled=False, codex_home=home)
        self.assertEqual(runtime['env'], {'CODEX_HOME': str(home), 'CODEX_PLUS_SOCKET': '', 'CODEX_PLUS_STATE_ROOT': ''})
        self.assertEqual(report['env'], {'CODEX_HOME': str(home), 'CODEX_PLUS_REPORT_CONFIG': ''})
        for module in (runtime_package, report_package):
            with self.assertRaises(ValueError): module.mcp_config(self.root / 'missing', enabled=False, codex_home='relative')

    def test_missing_explicit_report_config_refuses_shared_store_fallback(self):
        self.select('.codex')
        with patch.dict(os.environ, {'CODEX_PLUS_REPORT_CONFIG': str(self.root / 'missing.toml')}):
            with self.assertRaises(ValueError): config.load()
        with self.assertRaises(ValueError): config.load(self.root / 'missing.toml')
        self.assertFalse(context.resolve().report_data().exists())

    def test_missing_daemon_never_discovers_the_other_home_or_starts_one(self):
        selected = self.select('other')
        calls = []
        def status(argv, **kwargs):
            calls.append((argv, os.environ['CODEX_HOME']))
            return subprocess.CompletedProcess(argv, 0, json.dumps({'status': 'stopped'}))
        with self.assertRaises(ValueError): context.existing_socket(run=status)
        self.assertEqual(calls, [(['rtk', 'proxy', 'codex', 'app-server', 'daemon', 'version'], str(selected.home))])

    def test_model_catalog_collects_pages_without_binding_resuming_or_starting_inference(self):
        client = MagicMock()
        client.__enter__.return_value = client
        client.call.side_effect = [
            {'data': [{'model': 'gpt-6.1-sol'}], 'nextCursor': 'page-two'},
            {'data': [{'model': 'gpt-6.2-sol'}], 'nextCursor': None}]
        with patch('codex_plus.native.Client', return_value=client), \
                patch.object(context, 'existing_socket', return_value='/fixture/socket'):
            result = context.model_catalog()
        self.assertEqual([r['model'] for r in result['data']], ['gpt-6.1-sol', 'gpt-6.2-sol'])
        self.assertFalse(result['execution_verified'])
        self.assertEqual([c.args[0] for c in client.call.call_args_list], ['model/list', 'model/list'])
        self.assertEqual(client.call.call_args_list[1].args[1]['cursor'], 'page-two')
        client.bind.assert_not_called()

    def test_model_catalog_refuses_incomplete_or_cyclic_results(self):
        for pages in ([{'data': None}], [{'data': [], 'nextCursor': ''}],
                      [{'data': [], 'nextCursor': 'repeat'}] * 2):
            client = MagicMock()
            client.__enter__.return_value = client
            client.call.side_effect = pages
            with self.subTest(pages=pages), patch('codex_plus.native.Client', return_value=client), \
                    patch.object(context, 'existing_socket', return_value='/fixture/socket'):
                with self.assertRaises(ValueError):
                    context.model_catalog()
            client.bind.assert_not_called()

    def test_model_catalog_can_target_a_configured_provider_without_fallback(self):
        client = MagicMock()
        client.__enter__.return_value = client
        client.call.return_value = {'data': [], 'nextCursor': None}
        with patch('codex_plus.native.Client', return_value=client), \
                patch.object(context, 'existing_socket', return_value='/fixture/socket'):
            result = context.model_catalog(model_provider='configured-provider')
        self.assertEqual(result['model_provider'], 'configured-provider')
        self.assertEqual(client.call.call_args.args[1]['modelProvider'], 'configured-provider')
        client.bind.assert_not_called()

    def primary_client(self, **changes):
        thread_id = '01a00000-0000-7000-8000-000000000001'
        os.environ['CODEX_THREAD_ID'] = thread_id
        client = MagicMock()
        client.__enter__.return_value = client
        thread = {'id': thread_id, 'status': {'type': 'active'},
                  'parentThreadId': None, 'model': 'gpt-6.1-sol',
                  'modelProvider': 'openai', 'reasoningEffort': 'xhigh', **changes}
        client.call.return_value = {'thread': thread}
        factory = patch('codex_plus.native.Client', return_value=client)
        factory.start(); self.addCleanup(factory.stop)
        return client, thread

    def test_primary_selection_requires_caller_and_never_starts_discovery_without_it(self):
        with patch('codex_plus.native.Client') as client, patch.object(context, 'existing_socket') as discover:
            for value in ('', 'x' * 129):
                with self.subTest(value=value), patch.dict(os.environ, CODEX_THREAD_ID=value):
                    self.assertEqual(context.primary_selection()['reason'], 'caller_thread_unavailable')
            client.assert_not_called(); discover.assert_not_called()

    def test_primary_selection_uses_only_verified_loaded_thread_reads_and_is_not_execution_proof(self):
        client, thread = self.primary_client()
        result = context.primary_selection(str(self.root / 'native.sock'))
        self.assertEqual(result, {'status': 'known', 'source': 'loaded_thread_configuration',
                                 'model': 'gpt-6.1-sol', 'model_provider': 'openai',
                                 'reasoning_effort': 'xhigh',
                                 'execution_verified': False})
        client.bind.assert_called_once_with(thread['id'], timeout=5)
        client.call.assert_called_once_with('thread/read', {'threadId': thread['id']}, timeout=5)
        client.__exit__.assert_called_once()

    def test_persistent_astra_is_loaded_selection_only_and_does_not_probe_goals(self):
        client, thread = self.primary_client(model='gpt-6.3-astra', reasoningEffort='persistent')
        with (patch.object(context, 'existing_socket', return_value=str(self.root / 'native.sock')),
              redirect_stdout(io.StringIO()) as output):
            self.assertEqual(context.main(['--primary']), 0)
        self.assertEqual(json.loads(output.getvalue()), {
            'status': 'known', 'source': 'loaded_thread_configuration', 'model': 'gpt-6.3-astra',
            'model_provider': 'openai', 'reasoning_effort': 'persistent', 'execution_verified': False})
        client.call.assert_called_once_with('thread/read', {'threadId': thread['id']}, timeout=5)

    def test_primary_selection_refuses_stale_child_partial_and_mismatched_metadata(self):
        client, thread = self.primary_client()
        cases = [
            ({'status': {'type': 'notLoaded'}}, 'primary_not_ready'),
            ({'status': {'type': 'systemError'}}, 'primary_not_ready'),
            ({'status': None}, 'primary_not_ready'),
            ({'parentThreadId': 'parent'}, 'caller_is_subagent'),
            ({'id': 'another-thread'}, 'thread_identity_unavailable'),
            ({'model': None}, 'selection_fields_unavailable'),
            ({'model': []}, 'selection_fields_unavailable'),
            ({'modelProvider': None}, 'selection_fields_unavailable'),
            ({'reasoningEffort': None}, 'selection_fields_unavailable'),
        ]
        for changes, reason in cases:
            with self.subTest(changes=changes):
                client.call.return_value = {'thread': {**thread, **changes}}
                result = context.primary_selection(str(self.root / 'native.sock'))
                self.assertEqual(result['status'], 'unknown')
                self.assertEqual(result['reason'], reason)
                self.assertNotIn('model', result)
        del thread['parentThreadId']
        client.call.return_value = {'thread': thread}
        self.assertEqual(context.primary_selection(str(self.root / 'native.sock'))['reason'],
                         'primary_ancestry_unavailable')
        for malformed in ({}, {'thread': None}, []):
            client.call.return_value = malformed
            self.assertEqual(context.primary_selection(str(self.root / 'native.sock'))['reason'],
                             'thread_identity_unavailable')

    def test_primary_selection_is_fresh_after_model_change_and_honors_the_selected_environment(self):
        client, thread = self.primary_client()
        endpoint = str(self.root / 'other.sock')
        with patch.object(context, 'existing_socket', return_value=endpoint) as discover, \
                patch('codex_plus.native.Client', return_value=client) as factory:
            first = context.primary_selection()
            client.call.return_value = {'thread': {**thread, 'model': 'gpt-6-luna', 'reasoningEffort': 'max'}}
            second = context.primary_selection()
            self.assertEqual(factory.call_count, 2)
            factory.assert_called_with(endpoint, timeout=5)
        self.assertEqual((first['model'], first['reasoning_effort']), ('gpt-6.1-sol', 'xhigh'))
        self.assertEqual((second['model'], second['reasoning_effort']), ('gpt-6-luna', 'max'))
        self.assertEqual(discover.call_count, 2)

    def test_primary_selection_handles_missing_owner_failed_binding_and_deadline_without_fallback(self):
        from codex_plus.native import RpcError
        client, _ = self.primary_client()
        with patch.object(context, 'existing_socket', side_effect=ValueError('stopped')) as discover:
            self.assertEqual(context.primary_selection()['reason'], 'native_selection_unavailable')
            discover.assert_called_once_with(None)
        client.bind.side_effect = RpcError('not loaded')
        self.assertEqual(context.primary_selection(str(self.root / 'native.sock'))['status'], 'unknown')
        client.call.assert_not_called()
        client.bind.side_effect = None
        client.call.side_effect = TimeoutError('deadline')
        self.assertEqual(context.primary_selection(str(self.root / 'native.sock'))['status'], 'unknown')

    def test_primary_cli_is_opt_in_and_does_not_read_report_configuration(self):
        with patch.object(context, 'primary_selection') as selection:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(context.main([]), 0)
            selection.assert_not_called()
        with patch.object(context, 'describe') as paths:
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(context.main(['--primary']), 0)
            self.assertEqual(json.loads(output.getvalue())['status'], 'unknown')
            paths.assert_not_called()

    def test_same_thread_id_in_two_native_homes_has_independent_monitoring_state(self):
        from test_model import Backend, A, TURN_A
        from codex_plus.model import ModelAPI
        paths = []
        for index, suffix in enumerate(('.codex', 'other')):
            ctx = self.select(suffix)
            backend = Backend()
            backend.identity = {**backend.identity, 'requested_socket': str(ctx.socket), 'pid': 1000 + index}
            backend.bind = lambda thread, timeout=None, b=backend: {**b.identity, 'thread_id': thread}
            with patch('codex_plus.peers.listener_identity', return_value=backend.identity):
                with ModelAPI(default_state_root(), str(ctx.socket), {'thread_id': A, 'turn_id': TURN_A},
                              client_factory=lambda *a, b=backend, **kw: b) as api:
                    paths.append(api.state)
                    self.assertEqual(api.frozen['requested_socket'], str(ctx.socket))
                    self.assertEqual(api.store.jobs(), [])
        self.assertNotEqual(paths[0], paths[1])
        self.assertTrue(all((p / 'binding.json').is_file() for p in paths))
        self.assertNotEqual((paths[0] / 'binding.json').read_text(), (paths[1] / 'binding.json').read_text())

    def test_cli_and_mcp_defaults_publish_to_the_same_separate_stores(self):
        ids = {}
        for suffix in ('.codex', 'other'):
            ctx = self.select(suffix)
            source = self.root / (suffix + '.html')
            source.write_text('<h1>' + suffix + '</h1>')
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(['--json', 'publish', '--source', str(source), '--title', suffix]), 0)
            ids[suffix] = json.loads(out.getvalue())['report_id']
            response = mcp.Server().handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                        'params': {'name': 'report_list', 'arguments': {}}})['result']
            self.assertFalse(response['isError'])
            self.assertEqual([r['report_id'] for r in response['structuredContent']['reports']], [ids[suffix]])
            self.assertTrue(ctx.report_data().is_dir())
        self.assertNotEqual(ids['.codex'], ids['other'])
        self.select('.codex')
        response = mcp.Server().handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                    'params': {'name': 'report_get', 'arguments': {'report_id': ids['other']}}})['result']
        self.assertTrue(response['isError'])

    def test_cli_and_mcp_subprocesses_inherit_the_same_report_override(self):
        self.select('other')
        chosen = self.root / 'private.toml'
        chosen.write_text('schema=1\ndata_root=' + json.dumps(str(self.root / 'explicit-store')) + '\n')
        os.environ['CODEX_PLUS_REPORT_CONFIG'] = str(chosen)
        root = Path(__file__).resolve().parents[1]
        output = subprocess.check_output([sys.executable, '-B', root / 'scripts/codex-plus-report', '--json', 'doctor'], text=True)
        self.assertEqual(json.loads(output)['data_root'], str(self.root / 'explicit-store'))
        info = json.loads(subprocess.check_output([sys.executable, '-B', root / 'scripts/codex-plus-context'], text=True))
        self.assertEqual(info['report_data_root'], str(self.root / 'explicit-store'))
        self.assertFalse((self.root / 'explicit-store').exists())
        self.assertFalse(context.resolve().report_data().exists())

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_two_live_servers_restart_and_stop_independently_on_one_private_socket(self):
        controllers = []
        for suffix in ('.codex', 'other'):
            ctx = self.select(suffix)
            with socket.socket() as reservation:
                reservation.bind(('127.0.0.1', 0)); port = reservation.getsockname()[1]
            path = ctx.report_config(); path.parent.mkdir(parents=True)
            path.write_text('schema=1\ndata_root=' + json.dumps(str(ctx.report_data())) +
                            '\nbase_url="http://fixture.invalid:' + str(port) + '/reports/"\nserver_bind="127.0.0.1"\n')
            controller = server.Controller(config.load(), path, socket_path=self.root / 'tmux.sock')
            controllers.append(controller)
            self.addCleanup(lambda c=controller: c.tmux('kill-session', '-t', '=' + c.session, optional=True))
            self.assertEqual(controller.start()['state'], 'running')
        first, second = controllers
        self.assertNotEqual(first.session, second.session)
        second_pid = second.status()['pid']
        self.assertEqual(first.start(restart=True)['state'], 'running')
        self.assertEqual(second.status()['pid'], second_pid)
        with first.locked(): first.stop_owned()
        self.assertEqual(first.status()['state'], 'stopped')
        self.assertEqual(second.status()['state'], 'running')
        self.assertEqual(second.status()['pid'], second_pid)

    @unittest.skipUnless(shutil.which('tmux'), 'tmux control is optional')
    def test_existing_matching_legacy_report_server_is_adopted_without_restart(self):
        ctx = self.select('other')
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1', 0)); port = reservation.getsockname()[1]
        path = ctx.report_config(); path.parent.mkdir(parents=True)
        path.write_text('schema=1\ndata_root=' + json.dumps(str(ctx.report_data())) +
                        '\nbase_url="http://fixture.invalid:' + str(port) + '/reports/"\nserver_bind="127.0.0.1"\n')
        old = server.Controller(config.load(), path, socket_path=self.root / 'tmux.sock')
        old.session = server.SESSION  # Emulate the old release's fixed session name.
        self.addCleanup(lambda: old.tmux('kill-session', '-t', '=' + server.SESSION, optional=True))
        receipt = old.start()
        new = server.Controller(config.load(), path, socket_path=self.root / 'tmux.sock')
        adopted = new.start()
        self.assertTrue(adopted['reused'])
        self.assertEqual(adopted['pid'], receipt['pid'])
        self.assertEqual(adopted['session'], server.SESSION)


if __name__ == '__main__':
    unittest.main()
