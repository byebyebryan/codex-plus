"""Plain HTTP hosting with explicit, owned tmux session controls."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import shlex
import socket
import stat
import subprocess
import sys
import time
from urllib.parse import quote, unquote, urlsplit, urlunsplit
from urllib.request import build_opener, ProxyHandler
import uuid

from ..context import report_session
from . import VERSION, catalog
from .config import absolute_path, config_path, load
from .store import SHORT_CODE, Store, canonical, no_links, owned_directory, process_birth

SESSION = "codex-report-server"
OWNER_OPTION = "@codex_report_server_owner"


def settings(config):
    if not config.base_url or urlsplit(config.base_url).scheme != "http":
        raise ValueError("the built-in server needs a configured HTTP base_url; HTTPS can use an external server")
    url = urlsplit(config.base_url)
    prefix = unquote(url.path).rstrip('/') + '/'
    if prefix.startswith('//'):
        raise ValueError("the built-in server needs a single leading slash in the URL prefix")
    return config.server_bind or url.hostname, url.port or 80, prefix


def fingerprint(config):
    return hashlib.sha256(canonical({'data_root': str(config.data_root), 'base_url': config.base_url,
                                     'server_bind': config.server_bind})).hexdigest()


def probe_url(config):
    bind, port, prefix = settings(config)
    host = '127.0.0.1' if bind == '0.0.0.0' else '::1' if bind == '::' else bind
    authority = f'[{host}]:{port}' if ':' in host else f'{host}:{port}'
    return urlunsplit(('http', authority, quote(prefix, safe='/') + '_server-health', '', ''))


def health(config):
    with build_opener(ProxyHandler({})).open(probe_url(config), timeout=1) as response:
        data = response.read(4097)
        if response.status != 200 or len(data) > 4096:
            raise ValueError('unexpected report server health response')
    value = json.loads(data)
    if not isinstance(value, dict) or value.get('component') != SESSION or value.get('fingerprint') != fingerprint(config):
        raise ValueError('the endpoint does not identify this report server configuration')
    return value


def make_server(config, *, port=None, instance=None):
    bind, configured_port, prefix = settings(config)
    home = quote(prefix, safe='/')
    root = config.data_root / 'public'
    store = Store(config)
    cache_view_tracking = bool(getattr(config, 'cache_rotation_enabled', False))
    token = instance or uuid.uuid4().hex
    if not re.fullmatch('[0-9a-f]{32}', token):
        raise ValueError('invalid report server instance')

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)
            self._report_response_status = None
            self._pending_view = None

        def setup(self):
            super().setup()
            self.connection.settimeout(15)

        def translate_path(self, path):
            decoded = unquote(urlsplit(path).path, errors='strict')
            if not decoded.startswith(prefix) or '\\' in decoded:
                raise ValueError('outside report URL prefix')
            parts = decoded[len(prefix):].rstrip('/').split('/') if decoded != prefix else []
            if (any(not p or p in ('.', '..') or any(ord(c) < 32 for c in p) for p in parts)
                    or (parts and parts[0].startswith('.write-'))):
                raise ValueError('invalid report path')
            target = root.joinpath(*parts)
            no_links(target)
            return str(target)

        def send_response(self, code, message=None):
            self._report_response_status = code
            super().send_response(code, message)

        def send_error(self, code, message=None, explain=None):
            # Keep invalid paths, other routes and non-listing hosts generic.
            # A missing snapshot carries no trusted title, project or removal cause.
            if (code != 404 or not config.catalog_enabled or self.command not in ('GET', 'HEAD')
                    or (self._entrypoint_route() is None and self._short_route() is None)):
                return super().send_error(code, message, explain)
            detail = ("It may have left the cache, or the link may be incomplete."
                      if cache_view_tracking else "Check the link or look for another version.")
            body = catalog.message("Report unavailable", "This report or file is missing. " + detail, home)
            self.send_response(404)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)

        def _short_route(self):
            if not config.catalog_enabled or not self.path.startswith('/r/'):
                return None
            code = self.path.partition('?')[0][3:]
            return code if SHORT_CODE.fullmatch(code) else None

        def _entrypoint_route(self):
            try:
                decoded = unquote(urlsplit(self.path).path, errors='strict')
                if not decoded.startswith(prefix):
                    return None
                relative = decoded[len(prefix):]
                report_id = relative.split('/', 1)[0]
                if not re.fullmatch('[0-9a-f]{64}', report_id):
                    return None
                target = Path(self.translate_path(self.path))
                report_root = root / report_id
                if target != report_root and not target.is_relative_to(report_root):
                    return None
                return report_id, report_root, target
            except (OSError, ValueError, UnicodeError):
                return None

        @staticmethod
        def _served_entrypoint(report_root, target):
            try:
                if target.is_dir():
                    for name in ('index.html', 'index.htm'):
                        candidate = target / name
                        if candidate.is_file():
                            no_links(candidate)
                            return candidate.relative_to(report_root).as_posix()
                    return None
                no_links(target)
                return target.relative_to(report_root).as_posix()
            except (OSError, ValueError):
                return None

        def send_head(self):
            self._report_response_status = None
            self._pending_view = None
            if (self.command != 'GET' or not cache_view_tracking
                    or self.headers.get('User-Agent') == 'codex-plus-report/1'):
                return self._send_file_head()

            route = self._entrypoint_route()
            if route is None:
                return self._send_file_head()
            report_id, report_root, target = route
            result_unset = object()
            result = result_unset
            opened_under_lock = False
            try:
                with store.locked(read_only=True) as exists:
                    if exists:
                        try:
                            record = store.record(report_id)
                            actual_entrypoint = self._served_entrypoint(report_root, target)
                            registered = (record['state'] == 'published'
                                          and actual_entrypoint == record['snapshot']['entrypoint'])
                        except Exception:
                            registered = False
                            record = None
                        if registered:
                            opened_under_lock = True
                            result = self._send_file_head()
                            if (result is not None or self._report_response_status == 304):
                                self._pending_view = (report_id, record['created_at'])
            except Exception:
                # The metadata lookup and lock are only for view tracking. A
                # failure there must not make an otherwise readable report fail.
                if opened_under_lock:
                    if result is not result_unset:
                        return result
                    raise
            if opened_under_lock:
                return result
            return self._send_file_head()

        def _send_file_head(self):
            try:
                path = unquote(urlsplit(self.path).path, errors='strict')
            except (ValueError, UnicodeError):
                self.send_error(404, 'Report not found'); return None
            if prefix != '/' and (path == prefix.rstrip('/') or (path == '/' and config.catalog_enabled)):
                self.send_response(302 if path == '/' else 301)
                self.send_header('Location', home)
                self.send_header('Content-Length', '0')
                self.end_headers()
                return None
            code = self._short_route()
            if code:
                try:
                    destination = home + store.short_target(code)
                except (OSError, ValueError):
                    self.send_error(404, 'Report not found')
                    return None
                query = urlsplit(self.path).query
                if query:
                    destination += '?' + query
                self.send_response(302)
                self.send_header('Location', destination)
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return None
            if path == prefix + '_server-health':
                value = {'schema': 1, 'component': SESSION, 'version': VERSION,
                         'instance': token, 'fingerprint': fingerprint(config)}
                if cache_view_tracking:
                    value['cache_view_tracking'] = True
                data = canonical(value)
                self.send_response(200); self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data))); self.send_header('Cache-Control', 'no-store')
                self.end_headers(); return io.BytesIO(data)
            try:
                self.translate_path(self.path)
                if path in (prefix, prefix + "index.html"):
                    # Earlier, still-connected publishers can replace the index.
                    # Adapt only that page, preserving its public membership.
                    page = store.previous_catalog_view()
                    if page is not None:
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Content-Length", str(len(page)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        return io.BytesIO(page)
                return super().send_head()
            except (ValueError, OSError, UnicodeError):
                self.send_error(404, 'Report not found'); return None

        def do_GET(self):
            response = self.send_head()
            delivered = response is not None
            try:
                if response is not None:
                    self.copyfile(response, self.wfile)
                else:
                    delivered = self._report_response_status == 304
            finally:
                if response is not None:
                    response.close()
            if delivered and self._pending_view is not None:
                try:
                    store.record_view(*self._pending_view)
                except Exception:
                    # View bookkeeping is best-effort and never affects HTTP delivery.
                    pass

        def list_directory(self, path):
            self.send_error(404, 'Directory listing is disabled'); return None

        def end_headers(self):
            self.send_header('X-Content-Type-Options', 'nosniff')
            super().end_headers()

    server_type = ThreadingHTTPServer
    if ':' in bind:
        class IPv6Server(ThreadingHTTPServer):
            address_family = socket.AF_INET6
        server_type = IPv6Server
    server = server_type((bind, configured_port if port is None else port), Handler)
    try:
        with store.locked():
            store.rebuild(serving=True)
    except BaseException:
        server.server_close(); raise
    return server


class Controller:
    def __init__(self, config, path, *, socket_path=None):
        self.config, self.path = config, absolute_path(path)
        self.session = report_session(self.path)
        self.command = ['tmux'] + (['-S', str(absolute_path(socket_path)), '-f', '/dev/null']
                                   if socket_path else ['-L', 'default'])
        self.environment = dict(os.environ)
        self.environment.pop('TMUX', None)
        self.environment.pop('TMUX_PANE', None)

    def tmux(self, *args, optional=False):
        result = subprocess.run([*self.command, *map(str, args)], env=self.environment,
                                capture_output=True, text=True, timeout=5)
        if result.returncode:
            if optional: return None
            raise ValueError('tmux: ' + result.stderr.strip()[:1024])
        return result.stdout.strip()

    @contextmanager
    def locked(self):
        parent = self.config.data_root.parent
        owned_directory(parent, create=True)
        fd = os.open(parent / '.codex-report-server.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            s = os.fstat(fd)
            if not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid():
                raise ValueError('unsafe report server control lock')
            fcntl.flock(fd, fcntl.LOCK_EX); yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN); os.close(fd)

    def owned(self):
        inventory = self.tmux('list-sessions', '-F', '#{session_name}\t#{session_id}', optional=True)
        sid = next((line.split('\t', 1)[1] for line in (inventory or '').splitlines()
                    if line.startswith(self.session + '\t')), None)
        # Adopt an already-running legacy session only when its recorded config
        # fingerprint matches. Another environment's legacy session is untouched.
        if sid is None and self.session != SESSION:
            legacy = next((line.split('\t', 1)[1] for line in (inventory or '').splitlines()
                           if line.startswith(SESSION + '\t')), None)
            if legacy is not None:
                marker = self.tmux('show-options', '-qv', '-t', legacy, OWNER_OPTION)
                try:
                    value = json.loads(marker or '{}')
                except ValueError:
                    value = {}
                if (isinstance(value, dict) and value.get('schema') == 1
                        and value.get('component') == SESSION
                        and value.get('fingerprint') == fingerprint(self.config)):
                    sid, self.session = legacy, SESSION
        if sid is None: return None
        raw = self.tmux('show-options', '-qv', '-t', sid, OWNER_OPTION)
        if not raw or len(raw) > 16384:
            raise ValueError('the existing codex-report-server session is not owned by this launcher')
        owner = json.loads(raw)
        if (owner.get('schema') != 1 or owner.get('component') != SESSION
                or owner.get('fingerprint') != fingerprint(self.config)
                or not re.fullmatch('[0-9a-f]{32}', owner.get('instance', ''))):
            raise ValueError('the existing report session belongs to another configuration')
        panes = self.tmux('list-panes', '-s', '-t', sid, '-F', '#{pane_id}\t#{pane_pid}\t#{pane_dead}').splitlines()
        if len(panes) != 1:
            raise ValueError('the report session has additional panes; refusing to manage them')
        _, pid, dead = panes[0].split('\t')
        if dead != '1':
            actual = (Path('/proc') / pid / 'cmdline').read_bytes().rstrip(b'\0').split(b'\0')
            if actual != [arg.encode() for arg in owner.get('argv', [])]:
                raise ValueError('the report pane now runs a different process; no action was taken')
        return {**owner, 'session_id': sid, 'pid': int(pid) if pid else None, 'dead': dead == '1'}

    def status(self):
        owner = self.owned()
        tracking_configured = bool(getattr(self.config, 'cache_rotation_enabled', False))
        unknown_tracking = {'serving': False,
                            'cache_view_tracking_configured': tracking_configured,
                            'cache_view_tracking_advertised': None,
                            'cache_view_tracking_compatible': None}
        if owner is None:
            return {'state': 'stopped', 'session': self.session, 'url': self.config.base_url,
                    **unknown_tracking}
        result = {'state': 'unhealthy', 'session': self.session, 'session_id': owner['session_id'],
                  'pid': owner['pid'], 'url': self.config.base_url, **unknown_tracking}
        if owner['dead']:
            return {**result, 'detail': 'the HTTP server process has exited'}
        try:
            value = health(self.config)
            if value.get('instance') != owner['instance']: raise ValueError('the endpoint instance differs')
            # Older server binaries omit this capability when disabled.
            tracking_advertised = value.get('cache_view_tracking', False) is True
            tracking_compatible = tracking_configured == tracking_advertised
            healthy = {**result, 'state': 'running', 'serving': True, 'version': value['version'],
                       'cache_view_tracking_advertised': tracking_advertised,
                       'cache_view_tracking_compatible': tracking_compatible}
            if not tracking_compatible:
                command = f'codex-report-server --config {shlex.quote(str(self.path))} restart'
                healthy['detail'] = ('The HTTP server is serving with stale cache view tracking. '
                                     f'Restart explicitly with the same selected config using `{command}` to apply it.')
            return healthy
        except (OSError, ValueError) as error:
            return {**result, 'detail': str(error)[:1024]}

    def stop_owned(self):
        owner = self.owned()
        if owner is not None:
            birth = process_birth(owner['pid']) if not owner['dead'] else None
            self.tmux('kill-session', '-t', owner['session_id'])
            deadline = time.monotonic() + 3
            while birth is not None and process_birth(owner['pid']) == birth:
                if time.monotonic() >= deadline: raise ValueError('the owned HTTP process did not exit after stopping its session')
                time.sleep(0.02)
        return {'state': 'stopped', 'session': self.session, 'url': self.config.base_url}

    def start(self, *, restart=False, recover_dead=False):
        settings(self.config)
        with self.locked():
            owner = self.owned()
            if owner is not None:
                if not restart and not (recover_dead and owner['dead']):
                    result = self.status()
                    if result['state'] != 'running': raise ValueError('the owned server is unhealthy; use restart or attach to inspect it')
                    if not result['cache_view_tracking_compatible']:
                        raise ValueError(result['detail'])
                    return {**result, 'reused': True}
                self.stop_owned()
            store = Store(self.config)
            with store.locked(): store.rebuild()
            token = uuid.uuid4().hex
            script = Path(__file__).resolve().parents[2] / 'scripts/codex-report-server'
            argv = [sys.executable, '-B', str(script), '--config', str(self.path), 'serve', '--instance', token]
            sid = self.tmux('new-session', '-d', '-P', '-F', '#{session_id}', '-s', self.session,
                            '-n', 'http', '-c', self.config.data_root, *argv)
            marker = {'schema': 1, 'component': SESSION, 'fingerprint': fingerprint(self.config), 'instance': token, 'argv': argv}
            self.tmux('set-option', '-t', sid, OWNER_OPTION, json.dumps(marker))
            self.tmux('set-option', '-t', sid, 'remain-on-exit', 'on')
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    result = self.status()
                except (OSError, ValueError):
                    time.sleep(0.05); continue
                if result['state'] == 'running':
                    if not result['cache_view_tracking_compatible']:
                        raise ValueError(result['detail'])
                    return {**result, 'reused': False}
                time.sleep(0.05)
            raise ValueError('HTTP server did not become ready; attach to codex-report-server to inspect its output')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=config_path())
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--tmux-socket', type=Path, help='Separate tmux socket for isolated checks')
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('start', 'stop', 'restart', 'status', 'attach'): commands.add_parser(action)
    serve = commands.add_parser('serve'); serve.add_argument('--instance')
    args = parser.parse_args(argv)
    try:
        config = load(args.config)
        if args.action == 'serve':
            with make_server(config, instance=args.instance) as server:
                print(f'{SESSION}: serving {config.base_url} from {config.data_root / "public"}', flush=True)
                server.serve_forever()
            return 0
        controller = Controller(config, args.config, socket_path=args.tmux_socket)
        if args.action == 'start' or args.action == 'restart': result = controller.start(restart=args.action == 'restart')
        elif args.action == 'stop':
            with controller.locked(): result = controller.stop_owned()
        elif args.action == 'attach':
            owner = controller.owned()
            if owner is None: raise ValueError('the report server is not running')
            os.execvpe('tmux', [*controller.command, 'attach-session', '-t', owner['session_id']],
                      controller.environment)
        else: result = controller.status()
        if args.json:
            print(json.dumps(result))
        else:
            lines = [f'{SESSION}: {result["state"]}', result.get('url') or 'Hosting is unconfigured.']
            if result.get('cache_view_tracking_compatible') is not None:
                configured = 'enabled' if result['cache_view_tracking_configured'] else 'disabled'
                advertised = 'enabled' if result['cache_view_tracking_advertised'] else 'disabled'
                if result['cache_view_tracking_compatible']:
                    lines.append(f'Cache view tracking: {configured} (compatible)')
                else:
                    lines.append(f'Cache view tracking is mismatched. Configured: {configured}. '
                                 f'Server advertises: {advertised}. {result["detail"]}')
            elif result.get('detail'):
                lines.append('Detail: ' + result['detail'])
            print('\n'.join(lines))
        return 0 if result['state'] != 'unhealthy' else 1
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(json.dumps({'error': str(error)[:1024]}) if args.json else 'Report server error: ' + str(error), file=sys.stderr)
        return 1
