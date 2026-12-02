"""Read-only selection of one Codex environment; never starts owners or moves data."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tomllib


class MCPHomeMismatch(ValueError):
    """Configured MCP process selects a different native Codex home."""


def absolute(value):
    path = Path(value).expanduser()
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('an absolute path without parent traversal is required')
    return path


def override(explicit, variable, default):
    if explicit is not None:
        return absolute(explicit)
    value = os.environ.get(variable)
    return absolute(value) if value else default


@dataclass(frozen=True)
class Context:
    home: Path
    key: str
    legacy: bool
    state_base: Path
    config_base: Path
    data_base: Path

    @property
    def socket(self):
        return self.home / 'app-server-control/app-server-control.sock'

    @property
    def default_state_root(self):
        default = self.state_base / 'codex-plus'
        if not self.legacy:
            default = default / 'environments' / self.key
        return default

    def state_root(self, explicit=None):
        return override(explicit, 'CODEX_PLUS_STATE_ROOT', self.default_state_root)

    def report_config(self, explicit=None):
        default = self.config_base / 'codex-plus'
        if not self.legacy:
            default = default / 'environments' / self.key
        return override(explicit, 'CODEX_PLUS_REPORT_CONFIG', default / 'report.toml')

    def report_data(self):
        root = self.data_base / 'codex-plus'
        return root / 'reports' if self.legacy else root / 'environments' / self.key / 'reports'


def resolve():
    default = (Path.home() / '.codex').resolve()
    home = absolute(os.environ.get('CODEX_HOME') or default).resolve()
    return Context(home, hashlib.sha256(str(home).encode()).hexdigest()[:24], home == default,
                   absolute(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state'),
                   absolute(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config'),
                   absolute(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share'))


def routing_ledger_root(context, explicit=None):
    """Select the normal routing-ledger writer root, independent of monitoring config."""
    return absolute(explicit) if explicit is not None else context.state_root() / 'diagnostics'


def read_mcp_servers(context):
    """Read selected MCP configuration without returning other settings."""
    path = context.home / 'config.toml'
    try:
        if not path.exists() and not path.is_symlink():
            return {}, 'missing'
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError('unsafe MCP configuration')
        servers = tomllib.loads(path.read_text()).get('mcp_servers', {})
        if not isinstance(servers, dict) or any(not isinstance(row, dict) for row in servers.values()):
            raise ValueError('invalid MCP server table')
    except (OSError, ValueError, TypeError):
        return {}, 'unreadable_or_invalid'
    return servers, 'read'


def server_path_option(server, flag):
    arguments = server.get('args', [])
    if not isinstance(arguments, list):
        raise ValueError('invalid MCP command arguments')
    value = None
    for index, argument in enumerate(arguments):
        if argument == '--':
            break
        if argument == flag:
            value = arguments[index + 1] if index + 1 < len(arguments) else None
            if not isinstance(value, str) or not value:
                raise ValueError('invalid MCP path option')
        elif isinstance(argument, str) and argument.startswith(flag + '='):
            value = argument.split('=', 1)[1]
            if not value:
                raise ValueError('empty MCP path option')
    return value


def _mcp_path(value, user_home):
    path = Path(value)
    if path.parts[:1] == ('~',):
        path = user_home.joinpath(*path.parts[1:])
    return absolute(path)


def audit_runtime_root(context, explicit=None, *, mcp=None):
    """Select the audit's monitoring root using the managed MCP contract."""
    if explicit is not None:
        return absolute(explicit), 'explicit'
    servers, config_state = mcp if mcp is not None else read_mcp_servers(context)
    if config_state == 'unreadable_or_invalid':
        raise ValueError('cannot resolve runtime state from selected MCP configuration')
    server = servers.get('codex_plus', {})
    environment = server.get('env', {})
    if not isinstance(environment, dict):
        raise ValueError('invalid MCP environment mapping')
    for variable in ('HOME', 'CODEX_HOME', 'XDG_STATE_HOME', 'CODEX_PLUS_STATE_ROOT'):
        if variable in environment and not isinstance(environment[variable], str):
            raise ValueError('invalid MCP path environment value')
    # On POSIX, Path.home() expands an explicitly empty HOME to '/'.
    user_home = Path(environment['HOME'] or '/') if 'HOME' in environment else Path.home()
    if not user_home.is_absolute():
        raise ValueError('MCP HOME must be absolute')
    default_home = (user_home / '.codex').resolve()
    if 'CODEX_HOME' in environment or 'HOME' in environment:
        configured_home = environment.get('CODEX_HOME', os.environ.get('CODEX_HOME'))
        mcp_home = _mcp_path(configured_home, user_home).resolve() if configured_home else default_home
        if mcp_home != context.home:
            raise MCPHomeMismatch('configured MCP Codex home differs from selected home')
    argument = server_path_option(server, '--state-root')
    if argument is not None:
        return _mcp_path(argument, user_home), 'mcp_argument'
    value = environment.get('CODEX_PLUS_STATE_ROOT')
    if value:
        return _mcp_path(value, user_home), 'mcp_environment'
    inherited = os.environ.get('CODEX_PLUS_STATE_ROOT')
    if value is None and inherited:
        return _mcp_path(inherited, user_home), 'environment'
    if 'HOME' in environment or 'XDG_STATE_HOME' in environment:
        state_base = environment.get('XDG_STATE_HOME', os.environ.get('XDG_STATE_HOME'))
        child = replace(context, state_base=_mcp_path(state_base or user_home / '.local/state', user_home),
                        legacy=context.home == default_home)
        return child.default_state_root, 'mcp_home_default'
    if value == '':
        return context.default_state_root, 'mcp_home_default'
    return context.state_root(), 'home_default'


def _audit_path_state(path, *, directory=False):
    try:
        info = path.lstat()
        valid = (stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077 if directory else
                 stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o022)
        if valid and info.st_uid == os.getuid() and path.resolve(strict=True) == path:
            return 'present'
    except FileNotFoundError:
        return 'missing'
    except (OSError, RuntimeError):
        pass
    return 'unsafe_or_unreadable'


def audit_preflight(context, explicit=None, routing_root=None, *, mcp=None):
    """Check evidence paths without opening a journal or requiring a daemon."""
    try:
        runtime, selection = audit_runtime_root(context, explicit, mcp=mcp)
        routing = routing_ledger_root(context, routing_root)
    except MCPHomeMismatch:
        return {'state': 'unavailable', 'scope': 'paths_only', 'reason': 'mcp_home_mismatch'}
    except (OSError, TypeError, ValueError):
        return {'state': 'unavailable', 'scope': 'paths_only', 'reason': 'invalid_source_selection'}
    sources = {
        'native_index': _audit_path_state(context.home / 'state_5.sqlite'),
        'runtime_journals': _audit_path_state(runtime, directory=True),
        'routing_ledgers': _audit_path_state(routing, directory=True),
    }
    if sources['native_index'] != 'present':
        state = 'unavailable'
    elif (sources['runtime_journals'] != 'present'
          or sources['routing_ledgers'] == 'unsafe_or_unreadable'):
        state = 'partial'
    else:
        state = 'ready'
    return {'state': state, 'scope': 'paths_only', 'runtime_selection': selection,
            'routing_selection': 'explicit' if routing_root is not None else 'diagnostics_default',
            'runtime_state_root': str(runtime), 'routing_state_root': str(routing), 'sources': sources}


def socket_path(explicit=None):
    value = explicit or os.environ.get('CODEX_PLUS_SOCKET')
    return absolute(value.removeprefix('unix://')) if value else resolve().socket


def existing_socket(explicit=None, *, run=None):
    if explicit or os.environ.get('CODEX_PLUS_SOCKET'):
        return str(socket_path(explicit))
    # Native discovery selects CODEX_HOME. It is a status-only query, never a start.
    run = run or subprocess.run
    context = resolve()
    environment = {**os.environ, 'CODEX_HOME': str(context.home)}
    status = json.loads(run(['rtk', 'proxy', 'codex', 'app-server', 'daemon', 'version'],
                            capture_output=True, text=True, check=True, timeout=10, env=environment).stdout)
    if status.get('status') != 'running':
        raise ValueError('existing native daemon is unavailable; none was started')
    value = status.get('socketPath')
    if not isinstance(value, str) or not value:
        raise ValueError('existing native Unix endpoint is unavailable')
    return str(absolute(value.removeprefix('unix://')))


def report_session(path):
    context = resolve()
    path = absolute(path).resolve()
    legacy = (context.config_base / 'codex-plus/report.toml').resolve()
    key = hashlib.sha256(str(path).encode()).hexdigest()[:24]
    return 'codex-report-server' if path == legacy else 'codex-report-server-' + key


def describe(*, state_root=None, report_config=None, socket=None):
    context = resolve()
    result = {'schema': 1, 'codex_home': str(context.home), 'environment_key': context.key,
            'legacy_defaults': context.legacy, 'socket': str(socket_path(socket)),
            'socket_override': bool(socket or os.environ.get('CODEX_PLUS_SOCKET')),
            'state_root': str(context.state_root(state_root)),
            'report_config': str(context.report_config(report_config)),
            'default_report_data_root': str(context.report_data()),
            'report_server_session': report_session(context.report_config(report_config)),
            'daemon_checked': False}
    selected = context.report_config(report_config)
    values = {}
    if selected.exists() or selected.is_symlink():
        if selected.is_symlink() or not selected.is_file() or selected.stat().st_size > 65536:
            raise ValueError('report config must be a bounded regular file')
        values = tomllib.loads(selected.read_text())
    result['report_config_exists'] = selected.is_file()
    result['report_data_root'] = str(absolute(values.get('data_root') or context.report_data()))
    result['report_base_url'] = values.get('base_url')
    result['report_server_autostart'] = values.get('server_autostart', False)
    return result


def primary_selection(socket=None):
    """Read this caller's loaded primary selection, never execution telemetry."""
    unknown = {'status': 'unknown', 'source': 'loaded_thread_configuration',
               'execution_verified': False}
    thread_id = os.environ.get('CODEX_THREAD_ID')
    if not thread_id or len(thread_id) > 128:
        return {**unknown, 'reason': 'caller_thread_unavailable'}
    try:
        from .native import Client, RpcError
    except ModuleNotFoundError as error:
        if error.name != __package__ + '.native':
            raise
        return {**unknown, 'reason': 'native_component_unavailable'}
    try:
        # bind verifies listener ownership and positive loaded inventory. Do not
        # resume a thread to obtain metadata or consult another native home.
        with Client(existing_socket(socket), timeout=5) as client:
            client.bind(thread_id, timeout=5)
            response = client.call('thread/read', {'threadId': thread_id}, timeout=5)
            thread = response.get('thread') if isinstance(response, dict) else None
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError, RpcError):
        return {**unknown, 'reason': 'native_selection_unavailable'}
    if not isinstance(thread, dict) or thread.get('id') != thread_id:
        return {**unknown, 'reason': 'thread_identity_unavailable'}
    status = thread.get('status')
    if not isinstance(status, dict) or status.get('type') not in ('idle', 'active'):
        return {**unknown, 'reason': 'primary_not_ready'}
    if 'parentThreadId' not in thread:
        return {**unknown, 'reason': 'primary_ancestry_unavailable'}
    if thread['parentThreadId'] is not None:
        return {**unknown, 'reason': 'caller_is_subagent'}
    model, effort = thread.get('model'), thread.get('reasoningEffort')
    provider = thread.get('modelProvider')
    if not all(isinstance(value, str) and value.strip() for value in (model, effort, provider)):
        return {**unknown, 'reason': 'selection_fields_unavailable'}
    return {'status': 'known', 'source': 'loaded_thread_configuration',
            'model': model, 'model_provider': provider, 'reasoning_effort': effort,
            'execution_verified': False}


def model_catalog(socket=None, model_provider=None):
    """Read the selected existing provider catalogue, without inference or reload."""
    from .native import Client
    if model_provider is not None and (not isinstance(model_provider, str)
            or not model_provider.strip() or len(model_provider) > 128):
        raise ValueError('a bounded configured model provider is required')
    rows, cursor, seen = [], None, set()
    with Client(existing_socket(socket), timeout=5) as client:
        for _ in range(16):
            params = {'limit': 100, 'includeHidden': True}
            if model_provider is not None:
                params['modelProvider'] = model_provider
            if cursor is not None:
                params['cursor'] = cursor
            page = client.call('model/list', params, timeout=5)
            if not isinstance(page, dict) or not isinstance(page.get('data'), list):
                raise ValueError('native model catalogue unavailable')
            rows.extend(page['data'])
            if len(rows) > 1000:
                raise ValueError('native model catalogue exceeds bound')
            cursor = page.get('nextCursor')
            if cursor is None:
                return {'data': rows, 'nextCursor': None, 'execution_verified': False,
                        'model_provider': model_provider or 'daemon_default'}
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                raise ValueError('invalid native model catalogue pagination')
            seen.add(cursor)
    raise ValueError('native model catalogue pagination exceeds bound')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-root', type=Path)
    parser.add_argument('--report-config', type=Path)
    parser.add_argument('--socket')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--primary', action='store_true',
                        help="Read this caller's loaded primary model/effort instead of paths")
    selection.add_argument('--models', action='store_true',
                           help='Read the selected existing native provider catalogue; no execution probe')
    parser.add_argument('--model-provider', help='With --models, select a configured provider instead of the daemon default')
    args = parser.parse_args(argv)
    if args.model_provider is not None and not args.models:
        parser.error('--model-provider requires --models')
    try:
        result = (model_catalog(args.socket, args.model_provider) if args.models else
                  primary_selection(args.socket) if args.primary else
                  describe(state_root=args.state_root, report_config=args.report_config,
                           socket=args.socket))
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, ImportError, subprocess.SubprocessError) as error:
        print(json.dumps({'error': str(error)}))
        return 1
