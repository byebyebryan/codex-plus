from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import uuid

from codex_plus import daily_audit_journals as reader
from codex_plus import daily_audit_native as native
from codex_plus import owner_recovery as owners
from codex_plus.store import Store


A = '00000000-0000-4000-8000-000000000001'
B = '00000000-0000-4000-8000-000000000002'
TURN = '00000000-0000-4000-8000-000000000003'
PRIVATE = 'fixture-private-material'


def binding(thread, pid=101):
    return {'thread_id': thread, 'host': 'fixture', 'uid': os.getuid(), 'pid': pid,
            'pid_namespace': 'fixture', 'requested_socket': '/redacted/socket',
            'resolved_socket': '/redacted/socket', 'executable': '/redacted/bin', 'start_ticks': '50'}


def write_json(path, value):
    path.write_text(json.dumps(value))
    path.chmod(0o600)


def inventory(root):
    # Exclude atime, which may advance on ordinary file reads. Include data,
    # mtime, modes, inodes and the exact set of entries, including SHM/locks.
    return {p.relative_to(root): (p.lstat().st_ino, p.lstat().st_mode, p.lstat().st_mtime_ns,
                                 hashlib.sha256(p.read_bytes()).digest() if p.is_file() else None)
            for p in root.rglob('*')}


class DailyAuditJournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / A
        self.state.mkdir(mode=0o700)
        write_json(self.state / 'binding.json', binding(A))

    def seed(self, state=None):
        store = Store(state or self.state, clock=lambda: 50)
        job = store.create('message', {'prompt': PRIVATE, 'duration': 60, 'sender': binding(B),
                                       'message_kind': 'request'})
        event = store.emit(job, PRIVATE, 'message')
        store.db.executescript('''
            CREATE TABLE model_refs(kind TEXT,identity TEXT,binding TEXT,label TEXT);
            CREATE TABLE model_responses(event_id TEXT,turn_id TEXT,outcome TEXT,detail TEXT);
        ''')
        store.db.execute('INSERT INTO model_refs VALUES(?,?,?,?)',
                         ('message', event, json.dumps(binding(B)), PRIVATE))
        store.db.execute('INSERT INTO model_refs VALUES(?,?,?,?)', ('peer', B, None, PRIVATE))
        store.db.execute('INSERT INTO model_responses VALUES(?,?,?,?)', (event, TURN, 'received', PRIVATE))
        store.control(job, 'native_unavailable: ' + PRIVATE)
        return store

    def test_legacy_projection_and_privacy(self):
        store = self.seed()
        store.create('watch', {'command': [PRIVATE], 'cwd': '/', 'duration': 90})
        store.create('wake', {'after': 20, 'duration': 90, 'prompt': PRIVATE})
        store.close()
        before = inventory(self.root)
        journals, coverage = reader.collect_journals(self.root)
        self.assertTrue(coverage['complete'], coverage)
        self.assertEqual(coverage['snapshot_modes'], {'immutable': 1})
        self.assertEqual(coverage['rows_read'], dict(jobs=3, events=1, responses=1, refs=1, renewals=0))
        journal, = journals
        self.assertEqual((journal['thread_id'], journal['epoch'], journal['lineage']), (A, 'legacy', 'legacy'))
        jobs = {row['kind']: row for row in journal['jobs']}
        self.assertEqual(jobs['watch']['source_kind'], 'command')
        self.assertEqual(jobs['wake']['due'], 70)
        self.assertEqual(jobs['message']['message_kind'], 'request')
        self.assertEqual(jobs['message']['control_reason'], 'native_unavailable')
        self.assertEqual(jobs['message']['sender_binding'], journal['refs'][0]['binding'])
        self.assertNotEqual(jobs['message']['sender_binding'], journal['binding'])
        serialized = json.dumps([journals, coverage])
        for text in (PRIVATE, '/redacted', 'observation"', 'label"', '"spec"'):
            self.assertNotIn(text, serialized)
        self.assertEqual(inventory(self.root), before)

    def test_read_committed_wal_without_modifying_source(self):
        store = self.seed()
        self.addCleanup(store.close)
        store.db.execute('PRAGMA wal_autocheckpoint=0')
        store.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        store.create('wake', {'after': 5, 'duration': 20, 'prompt': PRIVATE})
        store.db.execute('BEGIN IMMEDIATE')
        store.db.execute("UPDATE jobs SET source_state='lost'")
        self.assertGreater((self.state / 'journal.sqlite3-wal').stat().st_size, 0)
        before = inventory(self.root)
        scratch_before = set(reader.RAM_SCRATCH.glob('codex-plus-audit-*'))
        journals, coverage = reader.collect_journals(self.root)
        self.assertTrue(coverage['complete'], coverage)
        self.assertEqual(coverage['snapshot_modes'], {'wal_snapshot': 1})
        self.assertEqual({r['kind'] for r in journals[0]['jobs']}, {'message', 'wake'})
        self.assertNotIn('lost', {r['source_state'] for r in journals[0]['jobs']})
        self.assertEqual(inventory(self.root), before)
        self.assertEqual(set(reader.RAM_SCRATCH.glob('codex-plus-audit-*')), scratch_before)

    def test_wal_snapshot_scratch_change_and_incomplete_pairs_fail_closed(self):
        store = self.seed()
        try:
            with patch.object(reader, 'RAM_SCRATCH', self.root):
                journals, coverage = reader.collect_journals(self.root)
            self.assertFalse(journals)
            self.assertEqual(coverage['gaps'], {'ram_snapshot_unavailable': 1})
            copy_file = owners._copy_private_file

            def copy_then_write(*args):
                result = copy_file(*args)
                if args[0].name.endswith('-wal'):
                    store.create('wake', {'after': 2, 'duration': 10, 'prompt': PRIVATE})
                return result

            with patch.object(owners, '_copy_private_file', side_effect=copy_then_write):
                journals, coverage = reader.collect_journals(self.root)
            self.assertFalse(journals)
            self.assertEqual(coverage['gaps'], {'changed_during_read': 1})
        finally:
            store.close()
        (self.state / 'journal.sqlite3-wal').touch(mode=0o600)
        journals, coverage = reader.collect_journals(self.root)
        self.assertFalse(journals)
        self.assertEqual(coverage['gaps'], {'incomplete_sidecars': 1})

    def archived_state(self):
        self.seed().close()
        old = binding(A)
        current = binding(A, pid=202)
        old_epoch = 'legacy-' + '0' * 32
        epoch = 'e-' + '1' * 32
        store_dir = self.state / 'incarnations' / epoch
        for d in (self.state / 'incarnations', store_dir, self.state / 'archives'):
            d.mkdir(mode=0o700)
        directory = self.state / 'archives' / old_epoch
        directory.mkdir(mode=0o700)
        # The owner rollover has a separate, immutable journal snapshot.
        snapshot = directory / 'journal.snapshot.sqlite3'
        snapshot.write_bytes((self.state / 'journal.sqlite3').read_bytes())
        snapshot.chmod(0o400)
        boot = str(uuid.uuid4())
        source_digest = owners._sha(owners._canonical([]))
        manifest = dict(format=owners.ARCHIVE_FORMAT, epoch=old_epoch, binding=old,
                        source_tree=dict(entries=[], sha256=source_digest, bytes=0),
                        snapshot=dict(file=snapshot.name, sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest()),
                        preview_token='fixture', boot_id=boot,
                        prepared_for=dict(source_digest=source_digest, selected_epoch=epoch, current_binding=current))
        write_json(directory / 'manifest.json', manifest)
        write_json(store_dir / 'binding.json', current)
        write_json(store_dir / 'owner-epoch.json',
                   dict(format=owners.EPOCH_FORMAT, epoch=epoch, binding=current, boot_id=boot))
        Store(store_dir).close()
        write_json(self.state / 'binding.json',
                   dict(format=owners.SELECTION_FORMAT, thread_id=A, epoch=epoch,
                        selected='incarnations/' + epoch, binding=current, boot_id=boot, last_recovery=None,
                        archives=[dict(epoch=old_epoch, manifest_sha256=owners._sha(owners._canonical(manifest)))]))
        return directory, store_dir

    def test_stable_selection_supersedes_old_root_and_verifies_archived_snapshot(self):
        directory, selected = self.archived_state()
        # Include an unindexed archive and old root journal. Neither is admitted.
        (directory.parent / ('legacy-' + '3' * 32)).mkdir(mode=0o700)
        before = inventory(self.root)
        journals, coverage = reader.collect_journals(self.root, allowed_threads={A})
        self.assertTrue(coverage['complete'], coverage)
        self.assertEqual(coverage['journals_read'], {'selected': 1, 'archive': 1})
        self.assertEqual(coverage['rows_read']['jobs'], 1)
        archived = next(r for r in journals if r['lineage'] == 'archive')
        self.assertEqual(archived['binding'], reader._fingerprint(binding(A)))
        self.assertEqual(inventory(self.root), before)
        (directory / 'journal.snapshot.sqlite3').chmod(0o600)
        with (directory / 'journal.snapshot.sqlite3').open('ab') as stream:
            stream.write(b'tampered')
        journals, coverage = reader.collect_journals(self.root)
        self.assertEqual([r['lineage'] for r in journals], ['selected'])
        self.assertEqual(coverage['gaps'], {'invalid_archive': 1})
        (selected / 'journal.sqlite3').unlink()
        journals, coverage = reader.collect_journals(self.root)
        self.assertFalse(journals)
        self.assertEqual(coverage['gaps']['missing_file'], 1)
        self.assertFalse((selected / 'journal.sqlite3').exists())

    def test_scope_limits_and_sanitized_unknowns(self):
        store = self.seed()
        store.db.execute("UPDATE events SET start_state=?,turn_outcome=NULL", (PRIVATE,))
        store.db.execute('UPDATE model_refs SET binding=?', (PRIVATE,))
        store.close()
        (self.root / B).symlink_to(self.state, target_is_directory=True)
        journals, coverage = reader.collect_journals(self.root, allowed_threads={A})
        self.assertTrue(coverage['complete'], coverage)
        self.assertEqual(coverage['roots_seen'], 2)
        self.assertEqual(coverage['roots_selected'], 1)
        self.assertEqual(journals[0]['events'][0]['start_state'], 'unknown')
        self.assertIsNone(journals[0]['refs'][0]['binding'])
        self.assertNotIn(PRIVATE, repr(journals))
        for name, cap, reason in (('MAX_JOURNAL_ROWS', 2, 'journal_row_limit'),
                                  ('MAX_TOTAL_ROWS', 2, 'total_row_limit'),
                                  ('MAX_TOTAL_BYTES', 1, 'total_byte_limit'),
                                  ('MAX_DIRECTORY_ENTRIES', 1, 'directory_entry_limit'),
                                  ('MAX_SECONDS', 0, 'time_limit')):
            with self.subTest(name=name), patch.object(reader, name, cap):
                journals, coverage = reader.collect_journals(self.root, allowed_threads={A})
                self.assertFalse(journals)
                self.assertEqual(coverage['gaps'], {reason: 1})
        journals, coverage = reader.collect_journals(self.root)
        self.assertEqual(len(journals), 1)
        self.assertFalse(coverage['complete'])
        self.assertNotIn(A, json.dumps(coverage))
        self.assertNotIn(B, json.dumps(coverage))

    def test_callable_index_membership_uses_same_frozen_snapshot_and_skips_foreign_roots(self):
        self.seed().close()
        native_home = self.root / 'native-home'
        native_home.mkdir(mode=0o700)
        index = native_home / 'state_5.sqlite'
        with closing(sqlite3.connect(index)) as db:
            db.executescript('''
                CREATE TABLE threads(id TEXT PRIMARY KEY, rollout_path TEXT, originator TEXT,
                    created_at INT, updated_at INT, attached_thread_parent_id TEXT);
                CREATE TABLE thread_spawn_edges(child_thread_id TEXT,parent_thread_id TEXT);
            ''')
            db.execute('INSERT INTO threads VALUES(?,?,?,?,?,NULL)', (A, '', 'codex-tui', 1, 2))
            db.commit()
        outside = self.root / 'outside'
        outside.mkdir(mode=0o700)
        write_json(outside / 'binding.json', binding(B))
        (self.root / B).symlink_to(outside, target_is_directory=True)

        with native.native_index(native_home) as snapshot:
            with closing(sqlite3.connect(index)) as writer:
                writer.execute('INSERT INTO threads VALUES(?,?,?,?,?,NULL)', (B, '', 'codex-tui', 1, 2))
                writer.commit()
            predicate = lambda thread: native.native_thread_member(
                native_home, thread, database=snapshot)
            journals, coverage = reader.collect_journals(self.root, allowed_threads=predicate)

        self.assertTrue(coverage['complete'], coverage)
        self.assertEqual(coverage['roots_seen'], 2)
        self.assertEqual(coverage['roots_selected'], 1)
        self.assertEqual([journal['thread_id'] for journal in journals], [A])
        self.assertEqual(coverage['gaps'], {})

    def test_callable_membership_sqlite_and_time_bounds_are_coverage_gaps(self):
        self.seed().close()

        def sqlite_failure(_thread):
            raise sqlite3.OperationalError('private SQLite detail')

        journals, coverage = reader.collect_journals(self.root, allowed_threads=sqlite_failure)
        self.assertFalse(journals)
        self.assertFalse(coverage['complete'])
        self.assertEqual(coverage['gaps'], {'native_index_lookup_error': 1})

        def timed_out(_thread):
            raise reader._Gap('time_limit')

        journals, coverage = reader.collect_journals(self.root, allowed_threads=timed_out)
        self.assertFalse(journals)
        self.assertFalse(coverage['complete'])
        self.assertEqual(coverage['gaps'], {'time_limit': 1})

    def test_legacy_schema_optional_tables_and_missing_database(self):
        store = Store(self.state)
        store.create('wake', {'after': 1, 'duration': 3, 'prompt': PRIVATE})
        store.db.execute('ALTER TABLE events DROP COLUMN withdraw_state')
        store.db.execute('ALTER TABLE renewals DROP COLUMN created')
        store.close()
        journals, coverage = reader.collect_journals(self.root)
        self.assertTrue(coverage['complete'], coverage)
        self.assertEqual(len(journals[0]['jobs']), 1)
        self.assertEqual(journals[0]['responses'], [])
        self.assertEqual(journals[0]['refs'], [])
        (self.state / 'journal.sqlite3').unlink()
        journals, coverage = reader.collect_journals(self.root)
        self.assertFalse(journals)
        self.assertEqual(coverage['gaps'], {'missing_file': 1})
        self.assertFalse((self.state / 'journal.sqlite3').exists())

    def test_changed_marker_rejects_staged_journals_and_unindexed_shadow(self):
        self.archived_state()
        original = reader._read_journal

        def read_then_change(*args, **kwargs):
            result = original(*args, **kwargs)
            if args[3] == 'archive':
                marker = self.state / 'binding.json'
                value = json.loads(marker.read_bytes())
                value['archives'] = []
                write_json(marker, value)
            return result

        with patch.object(reader, '_read_journal', side_effect=read_then_change):
            journals, coverage = reader.collect_journals(self.root)
        self.assertFalse(journals)
        self.assertEqual(coverage['gaps'], {'changed_during_read': 1})
        journals, coverage = reader.collect_journals(self.root)
        self.assertEqual(coverage['journals_read'], {'selected': 1})
        self.assertFalse(journals[0]['jobs'])

    def test_changed_archive_manifest_and_invalid_schema_are_isolated(self):
        directory, selected = self.archived_state()
        manifest_path = directory / 'manifest.json'
        manifest = json.loads(manifest_path.read_bytes())
        manifest['binding']['pid'] += 1
        write_json(manifest_path, manifest)
        journals, coverage = reader.collect_journals(self.root)
        self.assertEqual([r['lineage'] for r in journals], ['selected'])
        self.assertEqual(coverage['gaps'], {'invalid_archive': 1})
        with closing(Store(selected)) as store:
            store.db.execute('DROP TABLE events')
            store.db.execute('CREATE VIEW events AS SELECT * FROM jobs')
        journals, coverage = reader.collect_journals(self.root)
        self.assertFalse(journals)
        self.assertEqual(coverage['gaps'], {'invalid_archive': 1, 'unsupported_schema': 1})

    def test_linked_binding_or_journal_is_never_read(self):
        self.seed().close()
        with tempfile.TemporaryDirectory() as other:
            moved = Path(other) / 'private'
            database = self.state / 'journal.sqlite3'
            database.rename(moved)
            database.symlink_to(moved)
            self.assertEqual(reader.collect_journals(self.root)[1]['gaps'], {'unsafe_file': 1})
            database.unlink()
            os.link(moved, database)
            self.assertEqual(reader.collect_journals(self.root)[1]['gaps'], {'unsafe_file': 1})
            marker = self.state / 'binding.json'
            marker.unlink()
            os.mkfifo(marker, mode=0o600)
            self.assertEqual(reader.collect_journals(self.root)[1]['gaps'], {'unsafe_file': 1})
