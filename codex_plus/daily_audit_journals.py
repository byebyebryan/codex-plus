"""Read bounded, metadata-only projections of an explicitly scoped model-state root."""

from __future__ import annotations

from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
import itertools
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time
import uuid

from . import owner_recovery as owners


MAX_DIRECTORY_ENTRIES = 4096
MAX_JOURNALS = 256
MAX_JOURNAL_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024
MAX_JOURNAL_ROWS = 20_000
MAX_TOTAL_ROWS = 80_000
MAX_SECONDS = 45
RAM_SCRATCH = Path('/dev/shm')


class _Gap(Exception):
    """A fixed, publishable reason for incomplete evidence."""


@dataclass
class _Budget:
    bytes_left: int = field(default_factory=lambda: MAX_TOTAL_BYTES)
    rows_left: int = field(default_factory=lambda: MAX_TOTAL_ROWS)
    journals_left: int = field(default_factory=lambda: MAX_JOURNALS)
    deadline: float = field(default_factory=lambda: time.monotonic() + MAX_SECONDS)

    def check_time(self):
        if time.monotonic() >= self.deadline:
            raise _Gap('time_limit')

    def charge(self, size):
        if size > MAX_JOURNAL_BYTES:
            raise _Gap('journal_byte_limit')
        if size > self.bytes_left:
            raise _Gap('total_byte_limit')
        self.bytes_left -= size


def _signature(path, *, optional=False):
    try:
        s = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077
            or s.st_nlink != 1):
        raise _Gap('unsafe_file')
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _database_files(path):
    return {suffix: _signature(Path(str(path) + suffix), optional=bool(suffix))
            for suffix in ('', '-wal', '-shm', '-journal')}


def _ram_scratch():
    # Select an exact tmpfs mount. A machine without it can still read sealed journals.
    with open('/proc/self/mountinfo', encoding='ascii') as stream:
        for line in stream:
            mount, _, filesystem = line.partition(' - ')
            if mount.split()[4] == str(RAM_SCRATCH) and filesystem.split()[0] == 'tmpfs':
                if RAM_SCRATCH.is_dir() and RAM_SCRATCH.resolve() == RAM_SCRATCH:
                    return RAM_SCRATCH
    raise _Gap('ram_snapshot_unavailable')


@contextmanager
def _database(path, budget, *, archive=None):
    """Open a sealed main file or a separately recovered volatile DB/WAL pair.

    An immutable SQLite connection ignores WAL. Use it only for a stable main file
    with no sidecars. SQLite may write a WAL index even in mode=ro, so it only
    sees scratch paths while reading a journal with sidecars.
    """
    before = _database_files(path)
    if before['-journal'] is not None or bool(before['-wal']) != bool(before['-shm']):
        raise _Gap('incomplete_sidecars')
    wal = before['-wal'] is not None
    if archive and wal:
        raise _Gap('invalid_archive')
    budget.charge(sum(signature[2] for signature in before.values() if signature))
    if archive:
        # _archive_manifest validates schema and the SHA-256 of the snapshot itself.
        directory, entry, thread = archive
        _signature(directory / 'manifest.json')
        try:
            manifest = owners._archive_manifest(directory)
            if (manifest['epoch'] != entry['epoch'] or manifest['binding']['thread_id'] != thread
                    or owners._sha(owners._canonical(manifest)) != entry['manifest_sha256']):
                raise ValueError
            owner = _fingerprint(manifest['binding'])
        except (ValueError, OSError, TypeError, KeyError):
            raise _Gap('invalid_archive') from None
    else:
        owner = None

    @contextmanager
    def connect(database, immutable):
        uri = database.as_uri() + ('?mode=ro&immutable=1' if immutable else '?mode=ro')
        with closing(sqlite3.connect(uri, uri=True, timeout=0.25)) as db:
            db.row_factory = sqlite3.Row
            db.set_progress_handler(lambda: int(time.monotonic() >= budget.deadline), 5000)
            db.execute('PRAGMA trusted_schema=OFF')
            db.execute('PRAGMA temp_store=MEMORY')
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            if db.execute('PRAGMA quick_check(1)').fetchone()[0] != 'ok':
                raise _Gap('invalid_journal')
            yield db

    if wal:
        # SQLite rebuilds the WAL index from private copies. Never copy the
        # live SHM mapping, whose read marks are volatile and process-local.
        with tempfile.TemporaryDirectory(prefix='codex-plus-audit-', dir=_ram_scratch()) as tmp:
            scratch = Path(tmp)
            for suffix in ('', '-wal'):
                source = Path(str(path) + suffix)
                copied = owners._copy_private_file(source, scratch / source.name, MAX_JOURNAL_BYTES)
                if copied != before[suffix][:4]:
                    raise _Gap('changed_during_read')
            if before != _database_files(path):
                raise _Gap('changed_during_read')
            with connect(scratch / path.name, False) as db:
                yield db, 'wal_snapshot', owner
    else:
        with connect(path, True) as db:
            yield db, 'immutable', owner
        if before != _database_files(path):
            raise _Gap('changed_during_read')


def _id(value, optional=False):
    if optional and value is None:
        return None
    if not isinstance(value, str) or len(value) != 36 or str(uuid.UUID(value)) != value:
        raise ValueError('invalid identity')
    return value


def _fingerprint(value):
    return owners._sha(owners._canonical(owners._valid_binding(value)))


def _optional_fingerprint(raw):
    if not isinstance(raw, str) or len(raw) > 32768:
        return None
    try:
        return _fingerprint(json.loads(raw))
    except (ValueError, TypeError, RecursionError, KeyError):
        return None


def _number(value):
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('invalid timestamp')
    return value


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError('invalid count')
    return value


_ENUMS = {
    'intent': ('active', 'cancelled', 'expired', 'replacing', 'replaced', 'completed'),
    'source_state': ('none', 'pending', 'starting', 'running', 'stop_requested', 'stopped',
                     'completed', 'lost', 'error'),
    'delivery': ('pending', 'dispatching', 'uncertain', 'native_queued', 'cancelled', 'expired'),
    'start_state': ('pending', 'starting', 'started', 'unknown', 'not_in_queue', 'withdrawn'),
    'turn_outcome': (None, 'completed', 'failed', 'interrupted'),
    'withdraw_state': ('none', 'unknown', 'consumed', 'not_pending', 'withdrawn'),
    'outcome': ('received', 'accepted', 'declined'),
    'state': ('pending', 'done', 'expired', 'cancelled', 'interrupted'),
    'message_kind': (None, 'request', 'information'),
}
_CONTROLS = (
    '', 'ready', 'thread_mismatch', 'direct_input_unavailable', 'runtime_unavailable',
    'runtime_waiting_or_unknown', 'goal_unknown', 'goal_paused', 'goal_blocked',
    'goal_usageLimited', 'goal_budgetLimited', 'peer_provenance_unavailable',
    'sender_owner_unavailable', 'sender_provenance_unavailable',
)
# Project spec inside SQLite. Commands, prompts, arguments, observations,
# labels, detail/error text and raw JSON specs never become Python result rows.
_JOBS = """
    SELECT id, kind, intent, created, expires, due, parent_id, root_id, source_state,
           CASE WHEN control_reason IN ({controls}) THEN control_reason
                WHEN control_reason GLOB 'native_unavailable: *' THEN 'native_unavailable'
                ELSE 'unknown' END AS control_reason,
           CASE WHEN kind != 'watch' THEN NULL WHEN NOT json_valid(spec) THEN 'unknown'
                WHEN json_type(spec, '$.peer')='object' THEN 'peer'
                WHEN json_type(spec, '$.mcp')='object' THEN 'mcp'
                WHEN json_type(spec, '$.command')='array' THEN 'command' ELSE 'unknown'
                END AS source_kind,
           CASE WHEN kind != 'message' THEN NULL WHEN NOT json_valid(spec) THEN 'unknown'
                WHEN json_type(spec) != 'object' THEN 'unknown'
                WHEN json_type(spec, '$.message_kind') IS NULL THEN 'information'
                WHEN json_extract(spec, '$.message_kind') IN ('information', 'request')
                     THEN json_extract(spec, '$.message_kind') ELSE 'unknown' END AS message_kind,
           CASE WHEN kind='message' AND json_valid(spec) THEN
                CASE WHEN json_type(spec, '$.sender')='object' THEN json_extract(spec, '$.sender') END
                END AS sender_binding,
           event_count, notice_count FROM jobs
""".format(controls=','.join('?' for _ in _CONTROLS))


def _projection(table, row):
    output = dict(row)
    for key, value in output.items():
        if key in ('id', 'job_id', 'identity', 'root_id', 'event_id', 'new_id'):
            output[key] = _id(value)
        elif key in ('turn_id', 'parent_id'):
            output[key] = _id(value, optional=True)
        elif key in ('binding', 'sender_binding'):
            output[key] = _optional_fingerprint(value)
        elif key in ('created', 'expires', 'due'):
            output[key] = _number(value)
        elif key in ('event_count', 'notice_count'):
            output[key] = _count(value)
        elif key == 'acknowledged':
            if type(value) is not int or value not in (0, 1):
                raise ValueError('invalid flag')
        elif key in _ENUMS and value not in _ENUMS[key]:
            output[key] = 'unknown'
        elif key == 'kind':
            kinds = ('source', 'lifecycle', 'wake', 'message') if table == 'events' else ('watch', 'wake', 'message')
            output[key] = value if value in kinds else 'unknown'
    return output


def _rows(db, budget):
    # Refuse views/virtual tables. Absent model tables are supported for
    # recipient-only Store journals. Old withdrawal/renewal columns lack dates.
    tables = {r['name']: r['type'] for r in db.execute('PRAGMA main.table_list')}
    for name in ('jobs', 'events', 'renewals', 'model_refs', 'model_responses'):
        if tables.get(name, 'missing') != 'table' and not (
                name in ('model_refs', 'model_responses') and name not in tables):
            raise _Gap('unsupported_schema')
    event_columns = {r['name'] for r in db.execute('PRAGMA table_info(events)')}
    renewal_columns = {r['name'] for r in db.execute('PRAGMA table_info(renewals)')}
    withdrawal = 'withdraw_state' if 'withdraw_state' in event_columns else (
        "CASE WHEN start_state='withdrawn' THEN 'withdrawn' ELSE 'unknown' END AS withdraw_state")
    renewal_created = 'created' if 'created' in renewal_columns else 'NULL AS created'
    queries = {
        'jobs': (_JOBS, _CONTROLS),
        'events': ('SELECT id,job_id,kind,created,expires,delivery,start_state,turn_id,'
                   'turn_outcome,acknowledged,' + withdrawal + ' FROM events', ()),
        'renewals': ('SELECT parent_id,new_id,state,' + renewal_created + ' FROM renewals', ()),
    }
    if 'model_refs' in tables:
        queries['refs'] = ("SELECT kind,identity,binding FROM model_refs WHERE kind='message'", ())
    if 'model_responses' in tables:
        queries['responses'] = ('SELECT event_id,turn_id,outcome FROM model_responses', ())
    results = {'refs': [], 'responses': []}
    remaining = MAX_JOURNAL_ROWS
    for name, (query, params) in queries.items():
        rows = []
        limit = min(remaining, budget.rows_left)
        gap = 'journal_row_limit' if remaining <= budget.rows_left else 'total_row_limit'
        for row in db.execute(query + ' LIMIT ?', (*params, limit + 1)):
            if len(rows) == limit:
                raise _Gap(gap)
            budget.rows_left -= 1
            rows.append(_projection(name, row))
        remaining -= len(rows)
        results[name] = rows
    return results


def _read_journal(budget, thread, epoch, lineage, path, binding=None, archive=None):
    budget.check_time()
    if budget.journals_left == 0:
        raise _Gap('journal_limit')
    budget.journals_left -= 1
    with _database(path, budget, archive=archive) as (db, mode, archived_owner):
        projection = _rows(db, budget)
    journal = dict(thread_id=thread, epoch=epoch, lineage=lineage,
                   binding=archived_owner or _fingerprint(binding), **projection)
    return journal, mode


def _gap(error, default):
    if isinstance(error, _Gap):
        return error.args[0]
    if isinstance(error, sqlite3.Error) and getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_INTERRUPT:
        return 'time_limit'
    if isinstance(error, FileNotFoundError):
        return 'missing_file'
    return default


_ERRORS = (_Gap, OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error)


def collect_journals(state_root: Path, *, allowed_threads=None):
    """Return private in-memory journal rows and aggregate-only source coverage.

    allowed_threads may be a set or a predicate; either filters canonical
    thread containers before opening anything inside them. A stable selection
    supersedes every file at its old legacy root. Per-journal limits discard
    the whole journal. Sibling verified sources survive.
    """
    coverage = {'complete': False, 'roots_seen': 0, 'roots_selected': 0,
                'journals_read': Counter(), 'snapshot_modes': Counter(), 'rows_read': Counter(),
                'gaps': Counter()}
    journals = []
    budget = _Budget()
    root = Path(state_root).absolute()
    try:
        if root != root.resolve(strict=True) or owners._safe_private_dir(root) is None:
            raise _Gap('unsafe_root')
        with os.scandir(root) as entries:
            names = [e.name for e in itertools.islice(entries, MAX_DIRECTORY_ENTRIES + 1)]
        if len(names) > MAX_DIRECTORY_ENTRIES:
            raise _Gap('directory_entry_limit')
    except _ERRORS as error:
        coverage['gaps'][_gap(error, 'unavailable_root')] += 1
        return journals, coverage
    allowed = None
    membership = allowed_threads if callable(allowed_threads) else None
    if allowed_threads is not None and membership is None:
        allowed = set(allowed_threads)
    for name in sorted(names):
        try:
            _id(name)
        except ValueError:
            continue
        coverage['roots_seen'] += 1
        if membership is not None:
            try:
                budget.check_time()
                selected_by_index = membership(name)
            except _ERRORS as error:
                reason = _gap(error, 'native_index_lookup_error')
                if reason not in ('time_limit', 'native_index_lookup_error'):
                    reason = 'native_index_lookup_error'
                coverage['gaps'][reason] += 1
                if reason == 'time_limit':
                    break
                continue
            if not selected_by_index:
                continue
        elif allowed is not None and name not in allowed:
            continue
        coverage['roots_selected'] += 1
        thread_root = root / name
        staged = []
        try:
            budget.check_time()
            if owners._safe_private_dir(thread_root) is None:
                raise _Gap('unsafe_root')
            marker_path = thread_root / 'binding.json'
            marker_sig = _signature(marker_path)
            selection = owners._marker(marker_path)
            if selection:
                incarnations = owners._managed_dir(thread_root, 'incarnations')
                if incarnations is None:
                    raise _Gap('invalid_lineage')
                selected = incarnations / selection['epoch']
                if owners._safe_private_dir(selected) is None:
                    raise _Gap('invalid_lineage')
                _signature(selected / 'binding.json')
                _signature(selected / 'owner-epoch.json')
            state, epoch, binding, marker = owners.selected_state(thread_root)
            if selection != marker:
                raise _Gap('changed_during_read')
            try:
                staged.append(_read_journal(budget, name, epoch, 'selected' if marker else 'legacy',
                                            state / 'journal.sqlite3', binding=binding))
            except _ERRORS as error:
                coverage['gaps'][_gap(error, 'invalid_journal')] += 1
            for entry in marker['archives'] if marker else []:
                try:
                    directory = owners._archive_dir(thread_root, entry['epoch'])
                    staged.append(_read_journal(budget, name, entry['epoch'], 'archive',
                                                directory / 'journal.snapshot.sqlite3',
                                                archive=(directory, entry, name)))
                except _ERRORS as error:
                    coverage['gaps'][_gap(error, 'invalid_archive')] += 1
            if (_signature(marker_path) != marker_sig or
                    owners.selected_state(thread_root) != (state, epoch, binding, marker)):
                raise _Gap('changed_during_read')
        except _ERRORS as error:
            coverage['gaps'][_gap(error, 'invalid_lineage')] += 1
            continue
        for journal, mode in staged:
            journals.append(journal)
            coverage['journals_read'][journal['lineage']] += 1
            coverage['snapshot_modes'][mode] += 1
            for table in ('jobs', 'events', 'refs', 'responses', 'renewals'):
                coverage['rows_read'][table] += len(journal[table])
    coverage['complete'] = not coverage['gaps']
    return journals, coverage
