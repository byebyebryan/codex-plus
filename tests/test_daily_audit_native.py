from collections import Counter
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from codex_plus import daily_audit_native as native


ROOT = '00000000-0000-4000-8000-000000000011'
TURN = '00000000-0000-4000-8000-000000000012'
OTHER = '00000000-0000-4000-8000-000000000013'
START = native.when('2026-11-20T00:00:00+00:00')
STAMP = '2026-11-20T03:00:00+00:00'


def record(kind, payload):
    return {'timestamp': STAMP, 'type': kind, 'payload': payload}


def item(kind, *, turn=TURN, **fields):
    metadata = {'turn_id': turn} if turn else {}
    payload = dict(type=kind, internal_chat_message_metadata_passthrough=metadata, **fields)
    if fields.get('role') == 'user':
        metadata['content_item_kinds'] = ['user.text']
    return record('response_item', payload)


def rows(*actions):
    return [
        record('session_meta', dict(id=ROOT, session_id=ROOT, originator='codex-tui', source='vscode',
                                    thread_source='user')),
        record('event_msg', dict(type='task_started', turn_id=TURN, root_turn_id=TURN,
                                 turn_attribution=dict(turn_trigger='user', parent_turn_id=None))),
        item('message', role='user', content=[{'text': 'private request'}]),
        *actions,
        item('message', role='assistant', phase='final_answer', content=[{'text': 'private final'}]),
        record('event_msg', dict(type='task_complete', turn_id=TURN, root_turn_id=TURN)),
    ]


def dump(records):
    return b''.join(json.dumps(r).encode() + b'\n' for r in records)


def fingerprints(directory):
    return {p.name: (p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_mode,
                     hashlib.sha256(p.read_bytes()).hexdigest())
            for p in directory.glob('state_5.sqlite*')}


class DailyAuditNativeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        folder = self.home / 'sessions' / '2026' / '11' / '20'
        folder.mkdir(parents=True)
        self.rollout = folder / ('rollout-2026-11-20T00-00-00-' + ROOT + '.jsonl')
        self.rollout.write_bytes(dump(rows()))
        self.index = self.home / 'state_5.sqlite'
        with closing(sqlite3.connect(self.index)) as db:
            db.executescript('''
                CREATE TABLE threads(id TEXT PRIMARY KEY, rollout_path TEXT, originator TEXT,
                    created_at INT, updated_at INT, attached_thread_parent_id TEXT);
                CREATE TABLE thread_spawn_edges(child_thread_id TEXT,parent_thread_id TEXT);
            ''')
            db.execute('INSERT INTO threads VALUES(?,?,?,?,?,NULL)',
                       (ROOT, str(self.rollout), 'codex-tui', START, START + 40000))
            db.commit()

    def collect(self, **kwargs):
        return native.audit_native(self.home, START, START + 86400, b'fixture-key', **kwargs)

    def only_case(self):
        result = self.collect()
        self.assertEqual(result['coverage']['complete_human_turns'], 1, result['coverage'])
        self.assertEqual(len(result['sample']), 1)
        return next(iter(result['sample'].values()))

    def test_qualified_positive_opaque_and_unlinked_calls(self):
        self.rollout.write_bytes(dump(rows(
            item('function_call', name='spawn_agent', namespace='collaboration'),
            item('custom_tool_call', name='exec', input='private content that mentions peer_send'),
            item('function_call', name='mcp__codex_plus__watch_start', turn=None),
        )))
        case = self.only_case()
        self.assertEqual(case['calls'], ['routing'])
        self.assertNotIn('no_identified_call', case['panels'])
        self.assertTrue(case['uncertain_calls'])
        self.assertEqual(case['uncertain_components'], ['peers', 'watches'])
        self.assertEqual(native.read_case(self.home, case), ['private request'])
        self.assertEqual(native.read_case(self.home, case, outcome=True), ['private final'])
        self.assertNotIn('private ', json.dumps(case))
        self.rollout.write_bytes(dump(rows(item('function_call', name='peer_send', namespace='mcp__codex_plus'))))
        case = self.only_case()
        self.assertEqual(case['calls'], ['peers'])
        self.assertFalse(case['uncertain_calls'])
        self.rollout.write_bytes(dump(rows(item('function_call', name='peer_send', namespace='mcp__codex_plus',
                                                turn=None))))
        unresolved = self.collect()
        self.assertEqual(unresolved['calls'], {'unresolved_component_calls': 1})
        self.assertNotIn('no_identified_call', next(iter(unresolved['sample'].values()))['panels'])

    def test_mixed_foreign_or_forked_session_is_excluded(self):
        for mutation in ('header', 'fork', 'foreign_event', 'foreign_response', 'second_header', 'agent', 'steered'):
            with self.subTest(mutation=mutation):
                records = rows()
                if mutation == 'header':
                    records[0]['payload']['id'] = OTHER
                elif mutation == 'fork':
                    records[0]['payload']['forked_from_id'] = OTHER
                elif mutation == 'foreign_event':
                    records[-1]['payload']['thread_id'] = OTHER
                elif mutation == 'foreign_response':
                    records[2]['payload']['internal_chat_message_metadata_passthrough']['thread_id'] = OTHER
                elif mutation == 'agent':
                    records[1]['payload']['turn_attribution']['turn_trigger'] = 'subagent'
                elif mutation == 'steered':
                    records.insert(-1, item('message', role='user', content=[{'text': 'followup'}]))
                else:
                    records.append(record('session_meta', dict(id=OTHER)))
                self.rollout.write_bytes(dump(records))
                self.assertFalse(self.collect()['sample'])

    def test_each_component_partitions_every_complete_scanned_turn_independently(self):
        spawn = item('function_call', name='spawn_agent', namespace='collaboration')
        opaque = item('custom_tool_call', name='exec', input='do not inspect')
        watch = item('function_call', name='watch_start', namespace='mcp__codex_plus')
        peer = item('function_call', name='mcp__codex_plus__peer_send')
        unlinked_route = item('function_call', name='followup_task', namespace='collaboration', turn=None)
        inspection = item('function_call', name='watch_status', namespace='mcp__codex_plus')
        turns = ((spawn, opaque), (watch, peer, opaque), (opaque,), (unlinked_route,), (inspection,))
        fixture = dump(rows()[:1])
        for index, actions in enumerate(turns):
            turn = f'00000000-0000-4000-8000-{100 + index:012d}'
            fixture += dump(rows(*actions)[1:]).replace(TURN.encode(), turn.encode())
        self.rollout.write_bytes(fixture)
        result = self.collect(sample_size=1)
        self.assertEqual(result['coverage']['complete_human_turns'], 5)
        self.assertEqual(result['calls'], {'watches': 1, 'peers': 1, 'routing': 1,
                                          'unresolved_component_calls': 2, 'no_identified_component_call': 1})
        positive = result['coverage']['turns_with_identified_component_call']
        self.assertEqual(positive, 2)
        self.assertEqual(positive + result['calls']['unresolved_component_calls']
                         + result['calls']['no_identified_component_call'], result['coverage']['complete_human_turns'])
        self.assertEqual(result['component_calls'], {
            'watches': {'identified': 1, 'opaque_or_unresolved': 2, 'no_identified_call': 2},
            'peers': {'identified': 1, 'opaque_or_unresolved': 2, 'no_identified_call': 2},
            'routing': {'identified': 1, 'opaque_or_unresolved': 1, 'no_identified_call': 3},
        })

    def test_sessions_paths_only_and_selected_line_digest(self):
        frozen = self.only_case()
        self.rollout.write_bytes(self.rollout.read_bytes().replace(b'private final', b'changed final'))
        self.assertEqual(native.read_case(self.home, frozen), ['private request'])
        with self.assertRaises(ValueError):
            native.read_case(self.home, frozen, outcome=True)
        outside = self.home / 'auth.json'
        self.rollout.rename(outside)
        with closing(sqlite3.connect(self.index)) as db:
            db.execute('UPDATE threads SET rollout_path=?', (str(outside),))
            db.commit()
        self.assertFalse(self.collect()['sample'])
        with self.assertRaises(ValueError):
            native.read_case(self.home, frozen)
        archive = self.home / 'archived_sessions' / self.rollout.name
        archive.parent.mkdir()
        outside.rename(archive)
        with closing(sqlite3.connect(self.index)) as db:
            db.execute('UPDATE threads SET rollout_path=?', (str(archive),))
            db.commit()
        self.assertTrue(self.collect()['sample'])

    def test_shortened_prefix_loop_and_truncated_turn_are_bounded(self):
        coverage = Counter()
        self.assertEqual(list(native._read_records(io.BytesIO(b'data'), 8, 20, coverage,
                                                   skip_partial=True)), [])
        self.assertEqual(coverage['file_shortened'], 1)
        self.rollout.write_bytes(dump(rows())[:-3])
        self.assertFalse(self.collect()['sample'])
        self.rollout.write_bytes(dump(rows()))
        self.assertFalse(self.collect(max_bytes=40)['sample'])

    def test_uncheckpointed_index_and_concurrent_write_are_private(self):
        with closing(sqlite3.connect(self.index)) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA wal_autocheckpoint=0')
            db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            db.execute('INSERT INTO threads VALUES(?,?,?,0,0,NULL)', (OTHER, '', 'other'))
            db.commit()
            db.execute("UPDATE threads SET originator='other' WHERE id=?", (ROOT,))
            before = fingerprints(self.home)
            before_scratch = set(native._ram_scratch().glob('codex-plus-index-*'))
            result = self.collect()
            self.assertEqual(result['selected_roots'], {ROOT})
            self.assertEqual(result['coverage']['complete_human_turns'], 1)
            self.assertEqual(fingerprints(self.home), before)
            self.assertEqual(set(native._ram_scratch().glob('codex-plus-index-*')), before_scratch)
        before = fingerprints(self.home)
        self.assertEqual(len(before), 1)
        self.only_case()
        self.assertEqual(fingerprints(self.home), before)

    def test_changed_index_is_retried_in_ram_and_bounds_hold(self):
        original = native._copy_index
        copies = []
        def mutate_once(path, scratch, signatures):
            original(path, scratch, signatures)
            copies.append(Path(scratch))
            if len(copies) == 1:
                with closing(sqlite3.connect(self.index)) as writer:
                    writer.execute('INSERT INTO threads VALUES(?,?,?,0,0,NULL)', (OTHER, '', 'other'))
                    writer.commit()
        with patch.object(native, '_copy_index', side_effect=mutate_once):
            self.assertEqual(self.collect()['selected_roots'], {ROOT})
        self.assertEqual(len(copies), 2)
        self.assertTrue(all(not path.exists() for path in copies))
        with patch.object(native, 'MAX_INDEX_BYTES', 10), self.assertRaises(ValueError):
            self.collect()
        os.link(self.index, self.home / 'copy')
        with self.assertRaises(ValueError):
            self.collect()

    def test_oversized_review_and_duplicate_boundaries(self):
        case = self.only_case()
        with patch.object(native, 'MAX_REVIEW_BYTES', 5), self.assertRaises(ValueError):
            native.read_case(self.home, case)
        records = rows()
        self.rollout.write_bytes(dump(records + records[1:]))
        self.assertFalse(self.collect()['sample'])


    def test_clear_no_call_supplement_is_bounded_and_ordinary_selection_is_unchanged(self):
        with closing(sqlite3.connect(self.index)) as db:
            for num in range(20, 26):
                thread = ROOT[:-2] + str(num)
                turn = TURN[:-2] + str(num + 10)
                path = self.rollout.with_name(self.rollout.name.replace(ROOT, thread))
                path.write_bytes(dump(rows()).replace(ROOT.encode(), thread.encode()).replace(TURN.encode(), turn.encode()))
                db.execute('INSERT INTO threads VALUES(?,?,?,?,?,NULL)',
                           (thread, str(path), 'codex-tui', START, START + 40000))
            db.commit()
        result = self.collect(sample_size=5)
        clear = [p for p in result['sample'].values() if 'no_identified_call' in p['panels']]
        ordinary = [p for p in result['sample'].values() if 'ordinary' in p['panels']]
        expected = sorted(result['selected_roots'], key=lambda t: native._priority(b'fixture-key', 'ordinary', t))
        self.assertEqual({p['thread'] for p in ordinary}, set(expected[:5]))
        self.assertEqual(len(clear), 4)
        self.assertTrue(all(not p['calls'] and not p['uncertain_components'] for p in clear))
        self.assertEqual(len({p['thread'] for p in clear}), 4)


    def test_frozen_point_membership_and_known_queued_consumer_exclusion(self):
        queued = rows(item('function_call', namespace='collaboration', name='spawn_agent'))
        ordinary = dump(rows()[1:]).replace(TURN.encode(), OTHER.encode())
        self.rollout.write_bytes(dump(queued) + ordinary)
        with native.native_index(self.home) as db:
            accepted_signature = dict(db.audit_index_signature)
            self.assertTrue(native.native_thread_member(self.home, ROOT, database=db))
            self.assertFalse(native.native_thread_member(self.home, OTHER, database=db))
            with closing(sqlite3.connect(self.index)) as writer:
                writer.execute('INSERT INTO threads VALUES(?,?,?,0,0,NULL)', (OTHER, '', 'other'))
                writer.commit()
            result = self.collect(exclude_turns={TURN}, database=db)
            self.assertFalse(native.native_thread_member(self.home, OTHER, database=db))
            self.assertEqual(result['selected_roots'], {ROOT})
            self.assertEqual(db.audit_index_signature, accepted_signature)
            with self.assertRaises(ValueError):
                native.native_thread_member(self.home / 'other', ROOT, database=db)
        with native.native_index(self.home) as db:
            self.assertTrue(native.native_thread_member(self.home, OTHER, database=db))
        self.assertEqual(result['coverage']['excluded_known_consumer_turns'], 1)
        self.assertEqual(result['coverage']['complete_human_turns'], 1)
        self.assertEqual(result['calls'], {'no_identified_component_call': 1})
        self.assertEqual(result['coverage']['turns_with_identified_component_call'], 0)
        self.assertTrue(all(counts == {'identified': 0, 'opaque_or_unresolved': 0, 'no_identified_call': 1}
                            for counts in result['component_calls'].values()))
        self.assertEqual({p['turn'] for p in result['sample'].values()}, {OTHER})
        self.assertEqual(next(iter(result['sample'].values()))['panels'], ['ordinary', 'no_identified_call'])

    def test_off_window_index_population_does_not_hide_current_root(self):
        with closing(sqlite3.connect(self.index)) as db:
            db.executemany('INSERT INTO threads VALUES(?,?,?,?,?,NULL)', (
                (f'00000000-0000-3000-8000-{index:012d}', '', 'codex-tui', START - 100000,
                 START - 1)
                for index in range(20_000)
            ))
            db.commit()
        result = self.collect()
        self.assertEqual(result['selected_roots'], {ROOT})
        self.assertEqual(result['coverage']['roots_selected'], 1)
        self.assertEqual(result['coverage']['complete_human_turns'], 1)
        self.assertEqual(result['coverage'].get('index_membership_truncated', 0), 0)
        self.assertEqual(result['coverage'].get('unverified_root_membership', 0), 0)
