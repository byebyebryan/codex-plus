"""Read-only selected installations and native version evidence; never starts services."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import uuid

from . import VERSION
from .context import absolute, audit_preflight, describe, read_mcp_servers, resolve, server_path_option


def bounded(path, maximum=65536):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
        raise ValueError('expected a bounded regular file')
    return path.read_bytes()


def inventory(root, expected):
    counts = {'cache_shaped': 0, 'other': 0, 'complete': True}
    present = set()
    directories = [root]
    remaining = 1024
    while directories:
        try:
            with os.scandir(directories.pop()) as entries:
                for entry in entries:
                    if not remaining:
                        return {**counts, 'complete': False}, False
                    remaining -= 1
                    path = Path(entry.path)
                    if entry.is_dir(follow_symlinks=False):
                        directories.append(path)
                        continue
                    relative = path.relative_to(root)
                    name = relative.as_posix()
                    if name in expected:
                        present.add(name)
                    elif (relative.parent.name == '__pycache__' and path.suffix == '.pyc'
                          and entry.is_file(follow_symlinks=False)):
                        counts['cache_shaped'] += 1
                    else:
                        counts['other'] += 1
        except OSError:
            counts['complete'] = False
    return counts, present == expected and counts['complete'] and not (counts['cache_shaped'] or counts['other'])


def selected(prefix, manifest, name):
    prefix = absolute(prefix)
    candidate = prefix / 'current'
    # Legacy workers are a direct managed tree; optional installs may be absent.
    if name == 'codex-plus-workers' and not candidate.exists() and not candidate.is_symlink():
        candidate = prefix
    if not candidate.exists() and not candidate.is_symlink():
        return {'state': 'not_installed', 'prefix': str(prefix)}
    root = candidate.resolve()
    if name == 'codex-plus-workers' and not (root / manifest).exists():
        return {'state': 'legacy_unversioned', 'prefix': str(prefix), 'selected_path': str(root)}
    result = {'state': 'invalid', 'prefix': str(prefix), 'selected_path': str(root), 'tracked_files': 'not_checked'}
    try:
        metadata = json.loads(bounded(root / manifest, 256 * 1024))
        if (not isinstance(metadata, dict) or metadata.get('schema') != 1 or metadata.get('name') != name
                or not isinstance(metadata.get('version'), str)
                or not re.fullmatch('[0-9a-f]{40}', metadata.get('source_revision', ''))
                or not isinstance(metadata.get('files'), dict) or not 1 <= len(metadata['files']) <= 200):
            raise ValueError('invalid installed manifest identity/inventory')
        result.update(declared_version=metadata['version'], declared_source_revision=metadata['source_revision'])
        if name == 'codex-plus-runtime':
            result['daily_audit_declared'] = {
                'codex_plus/daily_audit.py', 'scripts/codex-plus-diagnostics'
            } <= metadata['files'].keys()
        result['tracked_files'] = 'invalid'
        for filename in metadata['files']:
            parts = PurePosixPath(filename)
            if parts.is_absolute() or '..' in parts.parts or str(parts) != filename or not parts.parts:
                raise ValueError('unsafe manifest member path')
        expected = {manifest, *metadata['files']}
        extras, exact = inventory(root, expected)
        result['unexpected_inventory'] = extras
        for filename, receipt in metadata['files'].items():
            member = root / filename
            if any(parent.is_symlink() for parent in (member, *member.parents) if parent != root and parent.is_relative_to(root)):
                raise ValueError('linked manifest member')
            payload = bounded(member, 2 * 1024 * 1024)
            if receipt != {'sha256': hashlib.sha256(payload).hexdigest(), 'mode': stat.S_IMODE(member.stat().st_mode)}:
                raise ValueError('installed content/mode differs: ' + filename)
        result['tracked_files'] = 'verified'
        if not exact:
            raise ValueError('installed inventory differs')
        return {**result, 'state': 'manifest_verified', 'version': metadata['version'],
                'source_revision': metadata['source_revision'], 'compatibility': metadata.get('compatibility', {}),
                'files': len(metadata['files'])}
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {**result, 'detail': str(error)}


def command_version(argv, *, run):
    try:
        result = run(['rtk', 'proxy', 'codex', *argv], capture_output=True, text=True,
                     check=True, timeout=5, env={**os.environ, 'CODEX_HOME': str(resolve().home)})
        return result.stdout
    except (OSError, subprocess.SubprocessError) as error:
        return {'state': 'unavailable', 'detail': type(error).__name__}


def _diagnostic(reason, action):
    """Return fixed-vocabulary guidance without including native exception data."""
    return {'reason': reason, 'action': action}


def _unavailable(error, reason, action, note='No conversation was resumed, server refreshed, or owner started.'):
    return {'state': 'unavailable', 'detail': type(error).__name__,
            'diagnostic': _diagnostic(reason, action), 'note': note}


def _requested_endpoint_missing(requested):
    """Confirm the requested path itself is absent before attributing FileNotFoundError."""
    try:
        Path(requested).resolve(strict=True)
    except FileNotFoundError:
        return True
    except (OSError, TypeError, ValueError):
        return False
    return False


def loaded_mcp(requested, thread, components, *, client_factory=None):
    if not thread:
        return {'state': 'not_checked', 'detail': 'No loaded conversation selected; use CODEX_THREAD_ID or --thread.',
                'diagnostic': _diagnostic('conversation_identity_not_supplied',
                    'Set CODEX_THREAD_ID or pass --thread to inspect one already loaded conversation.')}
    try:
        if not isinstance(thread, str): raise ValueError('expected a native thread identity')
        uuid.UUID(thread)
    except (TypeError, ValueError):
        return {'state': 'unavailable', 'detail': 'ValueError',
                'diagnostic': _diagnostic('invalid_conversation_identity',
                    'Pass a native conversation UUID that is already loaded in the intended daemon.'),
                'note': 'No native endpoint was queried and no conversation was resumed.'}

    try:
        from .native import Client, RpcError
    except ImportError:
        return {'state': 'not_available', 'detail': 'The monitoring component supplies native MCP introspection.',
                'diagnostic': _diagnostic('native_introspection_unavailable',
                    'Use a monitoring installation that includes native MCP introspection.')}
    if client_factory is None:
        client_factory = Client

    # Keep construction separate from RPC inspection so positive endpoint
    # failures can be distinguished from an inconclusive native introspection.
    try:
        native_client = client_factory(requested, experimental=True, timeout=5)
    except FileNotFoundError as error:
        if _requested_endpoint_missing(requested):
            return _unavailable(error, 'native_endpoint_missing',
                'Check the configured native socket path and native launch options; a path or launch/endpoint mismatch is possible. Doctor does not start an owner.')
        return _unavailable(error, 'native_endpoint_unverified',
            'Inspect the configured native endpoint and listener ownership; a separate native proof file may be unavailable.')
    except (ConnectionRefusedError, TimeoutError) as error:
        return _unavailable(error, 'native_endpoint_unresponsive',
            'Check whether the configured endpoint belongs to the intended responsive daemon; inspect native launch options. Doctor does not start or restart an owner.')
    except (OSError, RuntimeError, ValueError) as error:
        return _unavailable(error, 'native_endpoint_unverified',
            'Inspect the configured native endpoint and launch options; this probe could not establish a usable owned RPC connection.')

    servers = {}
    phase = 'loaded_inventory'
    try:
        with native_client as client:
            try:
                client.bind(thread, timeout=5)  # Positive loaded inventory only; never resume.
            except RpcError as error:
                # Client.bind uses this exact refusal only after its bounded,
                # successful inventory scan found no positive match. Other RPC
                # errors can contain private server text and remain unclassified.
                if error.args == ('target not positively present in loaded inventory',):
                    return _unavailable(error, 'requested_conversation_not_positively_loaded',
                        'Check the selected conversation and native CLI/TUI launch and endpoint options; a launch/endpoint mismatch is possible. Inventory absence does not identify embedded mode; doctor does not resume the conversation.',
                        note='This endpoint did not positively list the requested conversation. It may be unloaded or associated with a different native endpoint; no conversation was resumed.')
                return _unavailable(error, 'loaded_inventory_rpc_failed',
                    'Inspect native endpoint and loaded-inventory RPC availability; the conversation was not confirmed loaded.')
            except (OSError, ValueError, RuntimeError, TimeoutError, TypeError) as error:
                return _unavailable(error, 'loaded_inventory_introspection_failed',
                    'Inspect native endpoint and loaded-inventory RPC availability; the conversation was not confirmed loaded.')

            phase = 'mcp_status'
            for name, component in (('codex_plus', 'monitoring'), ('html_report', 'reporting')):
                page = client.call('mcpServerStatus/list', {'threadId': thread, 'serverName': name,
                    'detail': 'toolsAndAuthOnly'}, timeout=5)
                rows = page.get('data', []) if isinstance(page, dict) else None
                if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                        or rows[0].get('name') != name or page.get('nextCursor')):
                    servers[name] = {'state': 'not_reported', 'version_alignment': 'unknown',
                        'diagnostic': _diagnostic('server_metadata_unavailable',
                            'Inspect native MCP status metadata for this conversation; selected files do not establish loaded payload bytes.')}
                    continue

                row = rows[0]
                info = row.get('serverInfo')
                version = info.get('version') if isinstance(info, dict) else None
                if not isinstance(version, str) or not 1 <= len(version) <= 128: version = None
                selected_version = _selected_version(components, component)
                raw_status = row.get('runtimeStatus')
                status = raw_status if isinstance(raw_status, str) and 1 <= len(raw_status) <= 128 else 'unknown'
                alignment = ('same_reported_version' if version == selected_version else 'different_reported_version')
                alignment = alignment if status == 'connected' and version and selected_version else 'unknown'
                entry = {'state': status, 'reported_version': version,
                    'selected_version': selected_version, 'version_alignment': alignment}
                if status != 'connected':
                    reason = 'server_connection_state_unavailable' if status == 'unknown' else 'server_not_connected'
                    entry['diagnostic'] = _diagnostic(reason,
                        'Inspect this conversation’s native MCP configuration and launch options; doctor does not reconnect or refresh the server.')
                elif version is None:
                    entry['diagnostic'] = _diagnostic('reported_server_version_unavailable',
                        'Inspect the native MCP status metadata; selected files do not establish the loaded version.')
                elif selected_version is None:
                    entry['diagnostic'] = _diagnostic('selected_server_version_unavailable',
                        'Inspect selected manifest metadata and native reported metadata separately.')
                elif alignment == 'different_reported_version':
                    entry['diagnostic'] = _diagnostic('reported_version_differs_from_selected',
                        'Inspect native MCP launch options for this conversation; a reported version does not verify loaded payload bytes.')
                servers[name] = entry
        return {'state': 'reported', 'scope': 'one positively loaded conversation', 'servers': servers,
                'note': 'Native metadata supplies reported versions; selected versions come from local manifests. Neither verifies loaded payload bytes or other conversations.'}
    except (OSError, ValueError, RuntimeError, TimeoutError, TypeError, AttributeError, KeyError) as error:
        if phase == 'mcp_status':
            return _unavailable(error, 'mcp_status_rpc_failed',
                'Inspect native MCP status RPC availability for this conversation; doctor did not refresh or reconnect a server.')
        return _unavailable(error, 'native_introspection_failed',
            'Inspect native endpoint and listener ownership; no conversation was resumed.')


def _selected_version(components, component):
    row = components.get(component, {}) if isinstance(components, dict) else {}
    value = row.get('version') if isinstance(row, dict) else None
    return value if isinstance(value, str) else None


def selected_components(context, *, runtime_prefix=None, report_prefix=None, worker_prefix=None):
    return {name: selected(prefix, manifest, identity) for name, prefix, manifest, identity in (
        ('workers', worker_prefix or context.data_base / 'codex-worker-kit', 'workers.json', 'codex-plus-workers'),
        ('monitoring', runtime_prefix or context.data_base / 'codex-plus', 'runtime.json', 'codex-plus-runtime'),
        ('reporting', report_prefix or context.data_base / 'codex-plus-report', 'report.json', 'codex-plus-report'),
    )}


def diagnose(*, runtime_prefix=None, report_prefix=None, worker_prefix=None,
             state_root=None, report_config=None, thread=None, check_native=True,
             run=subprocess.run, client_factory=None):
    context = resolve()
    servers, config_state = mcp = read_mcp_servers(context)
    audit = audit_preflight(context, state_root, mcp=mcp)
    if audit.get('reason') == 'invalid_source_selection':
        config_state = 'unreadable_or_invalid'
    result = {'schema': 1, 'tool_version': VERSION, 'environment': describe(
        state_root=audit.get('runtime_state_root', state_root),
        report_config=report_config or server_path_option(servers.get('html_report', {}), '--config')),
        'config_state': config_state, 'mcp_configuration': {
            name: {'configured': name in servers, 'enabled': servers[name].get('enabled', True) if name in servers else False}
            for name in ('codex_plus', 'html_report')},
        'components': selected_components(context, runtime_prefix=runtime_prefix, report_prefix=report_prefix,
                                          worker_prefix=worker_prefix),
        'loaded_processes_checked': False, 'loaded_mcp': {'state': 'not_checked'},
        'integrity_note': 'Manifest consistency is local integrity evidence; compare release checksums for published provenance.',
        'activation_note': 'Selected files and enabled configuration do not prove which release existing MCP processes loaded.'}
    monitoring = result['components']['monitoring']
    if monitoring['state'] == 'manifest_verified':
        capability = 'installed' if monitoring.get('daily_audit_declared') else 'not_in_selected_release'
    else:
        capability = 'selected_release_unverified' if monitoring['state'] == 'invalid' else 'not_installed'
    result['daily_audit'] = {**audit, 'capability': capability}
    identities = {(row['version'], row['source_revision']) for row in result['components'].values() if row['state'] == 'manifest_verified'}
    result['release_alignment'] = 'mixed' if len(identities) > 1 else 'aligned' if identities else 'unknown'
    result['native'] = {'state': 'not_checked'}
    if check_native:
        client = command_version(['--version'], run=run)
        owner = command_version(['app-server', 'daemon', 'version'], run=run)
        match = re.search(r'\b(\d+\.\d+\.\d+)\b', client) if isinstance(client, str) else None
        qualified = result['components']['monitoring'].get('compatibility', {}).get('codex')
        result['native'] = {'client_version': match.group(1) if match else 'unavailable',
                            'qualified_version': qualified,
                            'qualification': 'version_matches_recorded_baseline' if match and match.group(1) == qualified else 'not_established',
                            'qualification_note': 'A version match alone is not a new native acceptance test.'}
        status = {}
        try:
            status = json.loads(owner) if isinstance(owner, str) else owner
            if not isinstance(status, dict): raise ValueError('invalid native owner status')
            result['native']['owner_status'] = {key: status[key] for key in ('status', 'version', 'cliVersion', 'appServerVersion', 'managedCodexVersion') if key in status}
            owner_version = status.get('appServerVersion')
            result['native']['owner_qualification'] = ('version_matches_recorded_baseline'
                if owner_version and owner_version == qualified else 'not_established')
        except (ValueError, TypeError):
            status = {}
            result['native']['owner_status'] = {'state': 'unavailable'}
        requested = os.environ.get('CODEX_PLUS_SOCKET') or status.get('socketPath') or result['environment']['socket']
        result['loaded_mcp'] = loaded_mcp(str(requested).removeprefix('unix://'),
            thread or os.environ.get('CODEX_THREAD_ID'), result['components'], client_factory=client_factory)
    return result


def human_text(value, maximum=512):
    # Paths, reported metadata and diagnostics stay bounded on one inert line.
    text = str(value)
    if len(text) > maximum:
        text = text[:maximum - 1] + '…'
    return re.sub(r'[\x00-\x1f\x7f-\x9f]', lambda match: '\\x%02x' % ord(match[0]), text)


def _append_diagnostic(lines, diagnostic, prefix):
    if not isinstance(diagnostic, dict):
        return
    reason, action = diagnostic.get('reason'), diagnostic.get('action')
    if reason:
        lines.append(prefix + 'Reason: ' + human_text(reason))
    if action:
        lines.append(prefix + 'Action: ' + human_text(action))


def format_human(result):
    """Present the same diagnostic evidence without adding probes or conclusions."""
    environment = result['environment']
    lines = [f"Codex Plus doctor {human_text(result['tool_version'])}",
             f"Environment: {human_text(environment['environment_key'])}"]
    for label, key in (('Codex home', 'codex_home'), ('State', 'state_root'),
                       ('Report config', 'report_config'), ('Reports', 'report_data_root')):
        lines.append(f"  {label}: {human_text(environment[key])}")
    lines.extend([f"Configuration: {human_text(result['config_state'])}",
                  f"Selected components: {human_text(result['release_alignment'])}"])
    for name, row in result['components'].items():
        state = row['state']
        identity = f"{human_text(row['version'])}; " if state == 'manifest_verified' else ''
        lines.append(f"  {name}: {identity}{human_text(state).replace('_', ' ')}")
        if row.get('source_revision'):
            lines.append('    Source: ' + human_text(row['source_revision']))
        elif row.get('declared_version'):
            lines.append('    Declared version: ' + human_text(row['declared_version']))
        lines.append('    Path: ' + human_text(row.get('selected_path', row['prefix'])))
        if row.get('detail'): lines.append('    Detail: ' + human_text(row['detail']))
        if state == 'invalid':
            lines.append('    Tracked files: ' + human_text(row.get('tracked_files', 'unknown')).replace('_', ' '))
            if (extras := row.get('unexpected_inventory')) is not None:
                lines.append(f"    Unexpected files: {extras['cache_shaped']} Python cache-shaped, "
                             f"{extras['other']} other" + ('' if extras['complete'] else ' (scan limit reached)'))
    if (audit := result.get('daily_audit')) is not None:
        lines.append('Daily audit ' + human_text(audit['capability']).replace('_', ' ')
                     + ' · evidence paths ' + human_text(audit['state']).replace('_', ' '))
        for name, state in audit.get('sources', {}).items():
            lines.append('  ' + human_text(name).replace('_', ' ') + ': ' + human_text(state).replace('_', ' '))
    native = result['native']
    if native.get('state') == 'not_checked':
        lines.append('Native: not checked (--no-native)')
    else:
        owner = native.get('owner_status', {})
        lines.extend([
            'Native client: ' + human_text(native['client_version']),
            'Native owner: ' + human_text(owner.get('appServerVersion', 'unknown'))
                + ' (' + human_text(owner.get('status', owner.get('state', 'unknown'))) + ')',
            '  Recorded qualification baseline: ' + human_text(native.get('qualified_version') or 'unknown'),
            '  Client qualification: ' + human_text(native['qualification']).replace('_', ' '),
            '  Owner qualification: ' + human_text(native.get('owner_qualification', 'not_established')).replace('_', ' '),
            '  ' + human_text(native['qualification_note']),
        ])
    lines.append('MCP configuration:')
    for name, row in result['mcp_configuration'].items():
        enabled = row['enabled']
        state = 'not configured' if not row['configured'] else (
            'enabled' if enabled is True else 'disabled' if enabled is False else 'unknown enabled setting')
        lines.append(f'  {name}: {state}')
    loaded = result['loaded_mcp']
    lines.append('Loaded MCP metadata: ' + human_text(loaded['state']).replace('_', ' '))
    _append_diagnostic(lines, loaded.get('diagnostic'), '  ')
    for name, row in loaded.get('servers', {}).items():
        lines.append(f"  {name}: {human_text(row['state'])}; reported {human_text(row.get('reported_version') or 'unknown')}; "
                     f"selected {human_text(row.get('selected_version') or 'unknown')}; "
                     f"{human_text(row['version_alignment']).replace('_', ' ')}")
        _append_diagnostic(lines, row.get('diagnostic'), '    ')
    if loaded.get('detail'): lines.append('  ' + human_text(loaded['detail']))
    if loaded.get('note'): lines.append('  ' + human_text(loaded['note']))
    lines.extend([human_text(result['integrity_note']), human_text(result['activation_note'])])
    return '\n'.join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('runtime-prefix', 'report-prefix', 'worker-prefix', 'state-root', 'report-config'):
        parser.add_argument('--' + option, type=Path)
    parser.add_argument('--no-native', action='store_true', help='Only inspect selected files and configuration')
    parser.add_argument('--human', action='store_true', help='Readable summary of the same evidence; default output is JSON')
    parser.add_argument('--thread', help='Inspect native MCP version metadata for this positively loaded conversation; defaults to CODEX_THREAD_ID')
    args = vars(parser.parse_args(argv))
    human = args.pop('human')
    args['check_native'] = not args.pop('no_native')
    try:
        result = diagnose(**args)
        print(format_human(result) if human else json.dumps(result, indent=2))
        return 1 if result['config_state'] == 'unreadable_or_invalid' or any(row['state'] == 'invalid' for row in result['components'].values()) else 0
    except (OSError, ValueError, TypeError) as error:
        print('Codex Plus doctor: ERROR: ' + human_text(error) if human else json.dumps({'error': str(error)})); return 1
