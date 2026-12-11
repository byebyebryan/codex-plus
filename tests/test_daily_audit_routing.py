from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from uuid import UUID
from unittest.mock import patch

from codex_plus import diagnostics, daily_audit_routing as routing
from codex_plus.daily_audit_native import native_index
from codex_plus.daily_audit_routing import (
    COVERAGE_LABELS,
    GROUP_METRICS,
    GROUP_NAMES,
    audit_routing,
    audit_workers,
    validate_worker_census,
)


UTC = timezone.utc
WINDOW_START = datetime(2030, 1, 1, tzinfo=UTC)
WINDOW_STOP = WINDOW_START + timedelta(days=1)
PRIVATE_NOTE = "INVENTED acceptance prose that must never appear in output"
PRIVATE_REF = "private-artifact:invented-review"


def _stamp(value: datetime) -> str:
    return value.isoformat()


def _sol_episode(thread: str, turn: str, started: datetime | None, *,
                 assignments: list[dict] | None = None,
                 outcome: dict | None = None) -> dict:
    return {
        "thread_id": thread,
        "lineage": thread,
        "start_turn": turn,
        "native_start_time": _stamp(started) if started is not None else None,
        "enrolled_at": _stamp(WINDOW_START),
        "runtime_version": "fixture-runtime",
        "acceptance_ref": PRIVATE_REF,
        "source_gaps": [],
        "assignments": list(assignments or []),
        "outcome": outcome,
        "scope": "entire_start_turn_included",
        "routing_not_started_attested": True,
    }


def _assignment(route: str, status: str, first_result: str, recorded_at: datetime) -> dict:
    return {
        "thread_id": None,
        "turn_id": None,
        "route": route,
        "contract_ref": PRIVATE_REF,
        "recorded_at": _stamp(recorded_at),
        "status": status,
        "first_result": first_result,
        "source_gaps": [],
    }


class DailyAuditRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "native-home"
        self.home.mkdir(mode=0o700)
        self.state_root = self.base / "diagnostics"
        self.diagnostics_root = self.state_root
        self.ledger = diagnostics.Ledger(self.diagnostics_root, self.home)
        self.astra = diagnostics.AstraStudy(self.diagnostics_root, self.home)

    def start_studies(self):
        with patch.object(diagnostics, "now", return_value=WINDOW_START):
            self.ledger.start()
            self.astra.start()
        with self.astra.write() as study:
            study["sequence"] = ["A", "A", "B", "B"] * 3
            self.astra.save(study)

    def add_sol_episodes(self, episodes: dict[str, dict]):
        with self.ledger.write() as study:
            study["episodes"].update(episodes)
            self.ledger.save(study)

    def add_astra_contexts(self, contexts: dict[str, dict]):
        with self.astra.write() as study:
            study["contexts"].update(contexts)
            self.astra.save(study)

    def astra_context(self, thread: str, turn: str, index: int, arm: str,
                      assigned: datetime, *, notes: list[dict] | None = None) -> dict:
        return {
            "thread_id": thread,
            "index": index,
            "arm": arm,
            "workflow": "goal",
            "check": "invented bounded acceptance check",
            "initiating_turn": turn,
            "assigned_at": _stamp(assigned),
            "notes": list(notes or []),
        }

    def test_static_groups_exact_half_open_window_and_unclassified_astra_note(self):
        self.start_studies()
        self.add_sol_episodes({
            "private-episode-key-a": _sol_episode(
                "sol-primary-in-window", "sol-turn-in-window", WINDOW_START + timedelta(minutes=10),
                assignments=[
                    _assignment("luna", "returned", "accepted", WINDOW_START + timedelta(minutes=50)),
                    _assignment("other", "spawn_rejected", "unknown", WINDOW_START + timedelta(minutes=55)),
                    _assignment("luna", "returned", "accepted", WINDOW_STOP),
                ],
                outcome={
                    "result": "primary_takeover",
                    "evidence_ref": PRIVATE_REF,
                    "recorded_at": _stamp(WINDOW_START + timedelta(hours=2)),
                    "end_turn": "sol-turn-final",
                    "children_reviewed_attested": True,
                    "user_intervention": "rescue",
                    "after_observation_cutoff": True,
                },
            ),
            "private-episode-key-boundary": _sol_episode(
                "sol-primary-at-stop", "sol-turn-at-stop", WINDOW_STOP,
            ),
            "private-episode-key-missing": _sol_episode(
                "sol-primary-no-time", "sol-turn-no-time", None,
            ),
        })
        self.add_astra_contexts({
            "astra-primary-a": self.astra_context(
                "astra-primary-a", "astra-turn-a", 1, "A", WINDOW_START + timedelta(minutes=20),
                notes=[{"recorded_at": _stamp(WINDOW_START + timedelta(hours=3)),
                        "text": PRIVATE_NOTE, "final": True}],
            ),
            "astra-primary-b-at-stop": self.astra_context(
                "astra-primary-b-at-stop", "astra-turn-b", 3, "B", WINDOW_STOP,
            ),
        })
        before = {p.relative_to(self.diagnostics_root): p.read_bytes()
                  for p in self.diagnostics_root.rglob("*") if p.is_file()}

        result = audit_routing(self.home, self.state_root, WINDOW_START, WINDOW_STOP)

        self.assertEqual(set(result), {"coverage", "groups", "linked_turns"})
        self.assertEqual(set(result["coverage"]), set(COVERAGE_LABELS))
        self.assertEqual(set(result["groups"]), set(GROUP_NAMES))
        for metrics in result["groups"].values():
            self.assertEqual(set(metrics), set(GROUP_METRICS))
            self.assertTrue(all(type(value) is int for value in metrics.values()))
        self.assertEqual(result["groups"]["sol_single_policy"]["units_in_window"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["assignments_recorded"], 2)
        self.assertEqual(result["groups"]["sol_single_policy"]["assignments_route_luna"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["assignments_route_other"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["assignments_recorded_after_cutoff"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["assignments_status_returned"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["assignments_status_failed_or_blocked"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["first_result_accepted"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["first_result_unknown"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["final_outcome_primary_takeover"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["final_outcome_after_study_cutoff"], 1)
        self.assertEqual(result["groups"]["sol_single_policy"]["user_intervention_rescue"], 1)
        self.assertEqual(result["groups"]["astra_arm_A"]["units_in_window"], 1)
        self.assertEqual(result["groups"]["astra_arm_B"]["units_in_window"], 0)
        self.assertEqual(result["groups"]["astra_arm_A"]["final_notes_recorded"], 1)
        self.assertEqual(result["groups"]["astra_arm_A"]["final_acceptance_unclassified"], 1)
        self.assertEqual(result["groups"]["astra_arm_A"]["takeover_unknown"], 1)
        self.assertEqual(result["coverage"]["window_membership_unknown"], 1)
        self.assertEqual(result["coverage"]["units_in_window"], 2)
        self.assertEqual(result["coverage"]["study_metadata_only"], 1)
        self.assertEqual(result["coverage"]["native_revalidation_absent"], 1)
        self.assertEqual(result["coverage"]["native_usage_revalidation_absent"], 1)
        self.assertEqual(result["coverage"]["free_text_notes_parsed"], 0)
        self.assertEqual(result["coverage"]["acceptance_inferred_from_completion_or_tokens"], 0)
        self.assertEqual(result["coverage"]["complete_routing_coverage_claimed"], 0)
        self.assertEqual(result["linked_turns"], {
            ("sol-primary-in-window", "sol-turn-in-window"),
            ("astra-primary-a", "astra-turn-a"),
        })
        rendered = json.dumps({k: v for k, v in result.items() if k != "linked_turns"})
        for private_value in ("private-episode-key", "private-artifact", PRIVATE_NOTE,
                              "sol-primary-in-window", "astra-primary-a"):
            self.assertNotIn(private_value, rendered)
        after = {p.relative_to(self.diagnostics_root): p.read_bytes()
                 for p in self.diagnostics_root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertFalse((self.home / "state_5.sqlite").exists())

    def test_missing_studies_are_read_only_noop_and_foreign_home_is_separated(self):
        absent = audit_routing(self.home, self.state_root, WINDOW_START, WINDOW_STOP)
        self.assertFalse(self.state_root.exists())
        self.assertEqual(absent["coverage"]["sol_study_missing"], 1)
        self.assertEqual(absent["coverage"]["astra_study_missing"], 1)
        self.assertEqual(absent["coverage"]["units_in_window"], 0)

        self.start_studies()
        other_home = self.base / "other-home"
        other_home.mkdir(mode=0o700)
        foreign = audit_routing(other_home, self.state_root, WINDOW_START, WINDOW_STOP)
        self.assertEqual(foreign["coverage"]["sol_foreign_home_rejected"], 1)
        self.assertEqual(foreign["coverage"]["astra_foreign_home_rejected"], 1)
        self.assertEqual(foreign["coverage"]["sol_study_present"], 0)
        self.assertEqual(foreign["coverage"]["astra_study_present"], 0)
        self.assertEqual(foreign["linked_turns"], set())

    def test_malformed_nested_metadata_is_counted_as_unknown_without_echoing_values(self):
        self.ledger.start()
        episode = _sol_episode(
            "sol-primary-corrupt", "sol-turn-corrupt", WINDOW_START + timedelta(minutes=1),
            assignments=[{
                "route": ["private route text"],
                "status": [],
                "first_result": [],
                "recorded_at": _stamp(WINDOW_START + timedelta(minutes=2)),
            }],
            outcome={
                "result": ["private outcome text"],
                "recorded_at": _stamp(WINDOW_START + timedelta(minutes=3)),
                "children_reviewed_attested": False,
                "user_intervention": [],
            },
        )
        self.add_sol_episodes({"private-key": episode})

        result = audit_routing(self.home, self.state_root, WINDOW_START, WINDOW_STOP)

        counts = result["groups"]["sol_single_policy"]
        self.assertEqual(counts["assignments_route_unknown"], 1)
        self.assertEqual(counts["assignments_status_unknown"], 1)
        self.assertEqual(counts["first_result_missing"], 1)
        self.assertEqual(counts["final_outcome_unknown"], 1)
        self.assertEqual(counts["user_intervention_unknown"], 1)
        rendered = json.dumps({k: v for k, v in result.items() if k != "linked_turns"})
        self.assertNotIn("private route text", rendered)
        self.assertNotIn("private outcome text", rendered)

    def test_unreadable_and_size_bounded_study_files_are_reported_without_details(self):
        self.start_studies()
        sol_path = self.diagnostics_root / "study.json"
        astra_path = self.diagnostics_root / "astra-study" / "study.json"
        sol_path.chmod(0o644)
        astra_path.chmod(0o644)
        unreadable = audit_routing(self.home, self.state_root, WINDOW_START, WINDOW_STOP)
        self.assertEqual(unreadable["coverage"]["sol_study_unreadable"], 1)
        self.assertEqual(unreadable["coverage"]["astra_study_unreadable"], 1)

        large_state_root = self.base / "large-diagnostics"
        large_root = large_state_root
        large_root.mkdir(mode=0o700)
        (large_root / "study.json").write_bytes(b" " * (2 * 1024 * 1024 + 1))
        (large_root / "study.json").chmod(0o600)
        large_astra = large_root / "astra-study"
        large_astra.mkdir(mode=0o700)
        (large_astra / "study.json").write_bytes(b" " * (2 * 1024 * 1024 + 1))
        (large_astra / "study.json").chmod(0o600)
        oversized = audit_routing(self.home, large_state_root, WINDOW_START, WINDOW_STOP)
        self.assertEqual(oversized["coverage"]["sol_read_budget_exhausted"], 1)
        self.assertEqual(oversized["coverage"]["astra_read_budget_exhausted"], 1)
        self.assertFalse(oversized["linked_turns"])

    def test_window_requires_aware_increasing_bounds(self):
        with self.assertRaises(ValueError):
            audit_routing(self.home, self.state_root, datetime(2030, 1, 1), WINDOW_STOP)
        with self.assertRaises(ValueError):
            audit_routing(self.home, self.state_root, WINDOW_STOP, WINDOW_START)


def _id(n):
    return str(UUID(int=n))


class DailyWorkerCensusTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.folder = self.home / "sessions" / "2030" / "01" / "01"
        self.folder.mkdir(parents=True)
        self.start = int(WINDOW_START.timestamp())
        self.stop = int(WINDOW_STOP.timestamp())
        self.index = self.home / "state_5.sqlite"
        self.history = self.home / "thread_history_1.sqlite"
        with closing(sqlite3.connect(self.index)) as db:
            db.executescript("""
                CREATE TABLE threads(id TEXT PRIMARY KEY, rollout_path TEXT, source TEXT, thread_source TEXT,
                  originator TEXT, created_at INTEGER, created_at_ms INTEGER, updated_at INTEGER,
                  attached_thread_parent_id TEXT);
                CREATE TABLE thread_spawn_edges(parent_thread_id TEXT, child_thread_id TEXT);
            """)
        with closing(sqlite3.connect(self.history)) as db:
            # This is the subset needed by the worker projection. Position
            # and watermark tables are independent of a typed final link.
            db.executescript("""
                CREATE TABLE thread_turns(thread_id TEXT, turn_id TEXT, status TEXT,
                  started_at INTEGER, completed_at INTEGER, final_agent_item_id TEXT, error_json TEXT,
                  PRIMARY KEY(thread_id, turn_id));
                CREATE TABLE thread_items(thread_id TEXT, turn_id TEXT, item_id TEXT,
                  item_type TEXT, item_json TEXT, created_at_ms INTEGER, started_at_ms INTEGER,
                  completed_at_ms INTEGER, PRIMARY KEY(thread_id, turn_id, item_id));
            """)
        self.root = self.thread(100, self.start - 150)
        self.child = self.thread(101, self.start, self.root)

    def path(self, thread):
        return self.folder / f"rollout-2030-01-01T00-00-00-{thread}.jsonl"

    def record(self, thread, stamp, kind, payload):
        with self.path(thread).open("a", encoding="utf-8") as stream:
            print(json.dumps({"timestamp": datetime.fromtimestamp(stamp, UTC).isoformat(),
                              "type": kind, "payload": payload}), file=stream)

    def thread(self, n, created, parent=None, *, attached=None, fork=False):
        thread = _id(n)
        source = ({"subagent": {"thread_spawn": {"parent_thread_id": parent, "depth": 1}}}
                  if parent else "vscode")
        storage = json.dumps(source) if parent else source
        thread_source = "subagent" if parent else "user"
        with closing(sqlite3.connect(self.index)) as db:
            db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?)",
                       (thread, str(self.path(thread)), storage, thread_source, "codex-tui",
                        int(created), int(created * 1000), self.stop, attached))
            if parent:
                db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (parent, thread))
            db.commit()
        meta = dict(id=thread, originator="codex-tui", source=source, thread_source=thread_source,
                    session_id=parent or thread)
        if parent:
            meta["parent_thread_id"] = parent
        if fork:
            meta["forked_from_id"] = _id(1)
        self.record(thread, created, "session_meta", meta)
        return thread

    def turn(self, child, number, begun, end, *, status="completed", phase="final_answer",
             effort="xhigh", model="gpt-6.2-astra", usage_model=None):
        turn = _id(number)
        item = "final-" + turn
        body = {"id": item, "type": "agentMessage", "phase": phase, "text": PRIVATE_NOTE}
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("INSERT INTO thread_turns VALUES (?,?,?,?,?,?,?)",
                       (child, turn, status, begun, end, item, None))
            stamp = begun * 1000 + 1
            db.execute("INSERT INTO thread_items VALUES (?,?,?,?,?,?,?,?)",
                       (child, turn, item, "agentMessage", json.dumps(body), stamp, stamp, stamp))
            db.commit()
        self.record(child, begun, "turn_context", {"turn_id": turn, "model": model, "effort": effort})
        if usage_model:
            usage = {"thread_id": child, "session_id": self.root, "turn_id": turn,
                     "response_id": "fixture-response", "model": usage_model, "usage": {"total_tokens": 4}}
            self.record(child, begun + 0.5, "token_usage_record", usage)
            self.record(child, begun + 0.5, "token_usage_record", usage)
        return turn

    def collect(self, start=WINDOW_START, stop=WINDOW_STOP, *, study_turns=()):
        with native_index(self.home) as db:
            return audit_workers(self.home, start, stop, database=db, study_turns=study_turns)

    def test_direct_children_attempts_reuse_ancestry_and_exact_cutoff(self):
        old = self.thread(102, self.start - 150, self.root)
        self.turn(old, 201, self.start + 5, self.start + 6, model="gpt-6-luna", effort="max")
        self.turn(self.child, 202, self.start, self.start + 2, usage_model="gpt-6.2-astra")
        self.turn(self.child, 203, self.start + 30, self.start + 40)
        self.turn(self.child, 204, self.stop - 2, self.stop)
        self.turn(self.child, 205, self.stop, self.stop + 7)
        self.turn(self.child, 206, self.start + 80, self.start + 81, status="interrupted")
        self.turn(self.child, 207, self.start + 90, self.start + 91, phase="commentary")
        grandchild = self.thread(103, self.start, self.child)
        self.turn(grandchild, 208, self.start, self.start + 2)
        self.thread(104, self.stop, self.root)
        self.thread(105, self.start, self.root, attached=grandchild)
        fork = self.thread(106, self.start - 1, fork=True)
        self.thread(107, self.start, fork)
        self.thread(108, self.start - 200, self.root)  # No in-window typed turn.
        with closing(sqlite3.connect(self.index)) as db:
            db.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (self.root, self.child))
            db.commit()
        result = self.collect()
        self.assertIs(validate_worker_census(result), result)
        fresh, carry, coverage = result["fresh_children"], result["carry_in_children"], result["coverage"]
        self.assertEqual((fresh["children_observed"], fresh["review_unknown"], fresh["children_with_completed_final"]),
                         (1, 1, 1))
        self.assertEqual((fresh["turns_started"], fresh["turns_completed"], fresh["turns_completed_final"],
                          fresh["turns_failed_or_interrupted"], fresh["turns_unsettled_or_unknown"]), (5, 3, 2, 1, 1))
        self.assertEqual((fresh["astra_xhigh"], fresh["response_model_observed"], fresh["executed_context_only"]),
                         (2, 1, 1))
        self.assertEqual((carry["children_observed"], carry["turns_started"], carry["luna_max"]), (1, 1, 1))
        self.assertEqual(fresh["concrete_model_effort"], {"gpt-6.2-astra": {"xhigh": 2}})
        self.assertEqual(coverage["unverified_lineage"], 2)
        self.assertEqual(coverage["final_item_gaps"], 1)
        self.assertEqual(coverage["parent_turn_column_unavailable"], 1)
        self.assertEqual(coverage["projection_freshness_unavailable"], 1)
        self.assertEqual(fresh["turns_without_exact_parent_link"], fresh["turns_started"])
        for private in (self.root, self.child, str(self.home), PRIVATE_NOTE, "fixture-response"):
            self.assertNotIn(private, json.dumps(result))

    def test_exact_parent_join_scope_timing_and_study_link(self):
        other_parent = self.thread(115, self.start - 200)
        old_child = self.thread(116, self.start - 100, self.root)
        initiator = self.turn(self.root, 310, self.start - 5, self.start + 30)
        other_turn = self.turn(other_parent, 311, self.start, self.start + 30)
        nested = self.turn(self.root, 312, self.start, self.start + 30)
        later = self.turn(self.root, 313, self.start + 10, self.start + 30)
        earlier = self.turn(self.root, 314, self.start - 5, self.start)
        unstudied = self.turn(self.root, 315, self.start, self.start + 30)
        parent_ids = [(self.root, initiator, initiator), (other_parent, other_turn, other_turn),
                      (self.root, nested, other_turn), (self.root, later, later),
                      (self.root, earlier, earlier), (self.root, unstudied, unstudied)]
        child_ids = []
        for n, root in enumerate((initiator, other_turn, nested, later, earlier, None, unstudied)):
            child_ids.append((self.child, self.turn(self.child, 320 + n, self.start + 2, self.start + 4), root))
        child_ids.append((old_child, self.turn(old_child, 333, self.start + 3, self.start + 8), initiator))
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("ALTER TABLE thread_turns ADD COLUMN root_turn_id TEXT")
            db.executemany("UPDATE thread_turns SET root_turn_id=? WHERE thread_id=? AND turn_id=?",
                           [(root, thread, turn) for thread, turn, root in parent_ids + child_ids])
            db.commit()
        result = self.collect(study_turns={(self.root, initiator), (other_parent, other_turn),
                                           (other_parent, unstudied)})
        self.assertEqual(result["coverage"]["parent_turn_column_unavailable"], 0)
        fresh, carry = result["fresh_children"], result["carry_in_children"]
        self.assertEqual((fresh["turns_with_exact_parent_link"], fresh["turns_with_study_parent_link"],
                          fresh["turns_without_exact_parent_link"]), (2, 1, 5))
        self.assertEqual((carry["turns_with_exact_parent_link"], carry["turns_with_study_parent_link"],
                          carry["turns_without_exact_parent_link"]), (1, 1, 0))
        self.assertEqual(fresh["review_unknown"], 1)
        self.assertNotIn(initiator, json.dumps(result))
        fresh["turns_with_study_parent_link"] = 3
        with self.assertRaises(ValueError):
            validate_worker_census(result)

    def test_missing_unsupported_and_mismatched_snapshot_keep_fresh_membership(self):
        self.history.unlink()
        missing = self.collect()
        self.assertFalse(self.history.exists())
        self.assertEqual(missing["coverage"]["history_missing"], 1)
        self.assertEqual(missing["fresh_children"]["children_observed"], 1)
        self.assertEqual(missing["fresh_children"]["turns_started"], 0)
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("CREATE TABLE thread_turns(thread_id TEXT, turn_id TEXT)")
        self.assertEqual(self.collect()["coverage"]["history_schema_unsupported"], 1)
        with native_index(self.home) as db:
            with self.assertRaises(ValueError):
                audit_workers(self.folder, WINDOW_START, WINDOW_STOP, database=db)
        with self.assertRaises(ValueError):
            audit_workers(self.home, WINDOW_START, WINDOW_STOP, database=None)

    def test_byte_and_turn_bounds_preserve_prior_evidence(self):
        self.turn(self.child, 214, self.start, self.start + 6)
        self.turn(self.child, 215, self.start + 60, self.start + 70)
        with patch.object(routing, "MAX_FINAL_BYTES", 1):
            result = self.collect()
            self.assertEqual(result["coverage"]["final_payload_bytes"], 0)
            self.assertEqual(result["coverage"]["final_payload_bound"], 2)
            self.assertEqual(result["fresh_children"]["turns_completed"], 2)
            self.assertEqual(result["fresh_children"]["turns_completed_final"], 0)
        with patch.object(routing, "MAX_WORKER_TURNS", 1), patch.object(routing, "MAX_CHILD_ROLLOUT_BYTES", 1):
            result = self.collect()
            self.assertEqual(result["coverage"]["turn_budget_reached"], 1)
            self.assertEqual(result["coverage"]["rollout_byte_bound"], 1)
            self.assertEqual(result["fresh_children"]["turns_completed_final"], 1)
            self.assertEqual(result["fresh_children"]["unknown_model_effort"], 1)

    def test_fractional_window_and_conflicting_model_sources(self):
        partial_start = WINDOW_START + timedelta(milliseconds=2)
        self.turn(self.child, 210, self.start, self.start + 3)
        self.turn(self.child, 211, self.start + 60, self.start + 61, usage_model="gpt-6-luna")
        other = self.thread(110, self.start + 95, self.root)
        self.turn(other, 212, self.start + 95, self.start + 96)
        with closing(sqlite3.connect(self.index)) as db:
            db.execute("UPDATE threads SET created_at_ms=NULL WHERE id=?", (other,))
            db.commit()
        result = self.collect(partial_start, WINDOW_START + timedelta(seconds=95, milliseconds=500))
        self.assertEqual(result["carry_in_children"]["children_observed"], 1)
        self.assertEqual(result["carry_in_children"]["turns_completed_final"], 1)
        self.assertEqual(result["carry_in_children"]["unknown_model_effort"], 1)
        self.assertEqual(result["coverage"]["imprecise_window_boundary"], 2)
        self.assertEqual(result["fresh_children"]["children_observed"], 0)

    def test_lock_free_history_change_discards_all_mixed_history_results(self):
        self.turn(self.child, 220, self.start, self.start + 8)
        real = routing._worker_turns

        def change(*args):
            result = real(*args)
            with closing(sqlite3.connect(self.history)) as db:
                db.execute("UPDATE thread_turns SET status='failed'")
                db.commit()
            return result

        with patch.object(routing, "_worker_turns", side_effect=change):
            result = self.collect()
        self.assertEqual(result["coverage"]["history_unavailable"], 1)
        self.assertEqual(result["coverage"]["history_ready"], 0)
        self.assertEqual(result["fresh_children"]["children_observed"], 1)
        self.assertEqual(result["fresh_children"]["turns_completed_final"], 0)

    def test_explicit_final_owner_conflicts_are_quarantined(self):
        turn = self.turn(self.child, 220, self.start, self.start + 8)
        item_id = "final-" + turn
        base = dict(id=item_id, type="agentMessage", phase="final_answer", text=PRIVATE_NOTE)
        for field in ({"turnId": _id(999)}, {"thread_id": self.root}, {"turnId": turn, "turn_id": _id(999)},
                      {"internal_chat_message_metadata_passthrough": {"threadId": self.root}},
                      {"meta": {"internal_chat_message_metadata_passthrough": {"turn_id": _id(999)}}}):
            with self.subTest(field=tuple(field)):
                with closing(sqlite3.connect(self.history)) as db:
                    db.execute("UPDATE thread_items SET item_json=?", (json.dumps(base | field),))
                    db.commit()
                result = self.collect()
                self.assertEqual(result["fresh_children"]["turns_completed"], 1)
                self.assertEqual(result["fresh_children"]["turns_completed_final"], 0)
                self.assertEqual(result["coverage"]["final_identity_conflicts"], 1)

    def add_ranged_projection(self):
        with closing(sqlite3.connect(self.history)) as db:
            db.executescript("""
                CREATE TABLE thread_history_projection_state(
                    thread_id TEXT PRIMARY KEY, next_rollout_ordinal INTEGER, next_rollout_byte_offset INTEGER);
                ALTER TABLE thread_turns ADD COLUMN rollout_ordinal INTEGER;
                ALTER TABLE thread_turns ADD COLUMN rollout_byte_offset INTEGER;
                ALTER TABLE thread_turns ADD COLUMN rollout_end_ordinal INTEGER;
                ALTER TABLE thread_turns ADD COLUMN rollout_end_byte_offset INTEGER;
                UPDATE thread_turns SET rollout_ordinal=3, rollout_byte_offset=12,
                    rollout_end_ordinal=5, rollout_end_byte_offset=42;
            """)
            db.execute("INSERT INTO thread_history_projection_state VALUES (?, 6, 42)", (self.child,))
            db.commit()
    def test_projection_watermarks_bound_child_turns_and_finals(self):
        self.turn(self.child, 220, self.start, self.start + 8)
        self.add_ranged_projection()
        good = self.collect()
        self.assertEqual(good["fresh_children"]["turns_completed_final"], 1)
        self.assertEqual(good["coverage"]["projection_freshness_unavailable"], 0)
        for ordinal, offset, starts in ((0, 0, 0), (3, 42, 0), (6, 12, 0), (5, 42, 1),
                                      (6, 41, 1), (6, self.path(self.child).stat().st_size + 1, 0)):
            with self.subTest(ordinal=ordinal, offset=offset):
                with closing(sqlite3.connect(self.history)) as db:
                    db.execute("UPDATE thread_history_projection_state SET next_rollout_ordinal=?, "
                               "next_rollout_byte_offset=?", (ordinal, offset))
                    db.commit()
                result = self.collect()
                self.assertEqual(result["fresh_children"]["children_observed"], 1)
                self.assertEqual(result["fresh_children"]["turns_started"], starts)
                self.assertEqual(result["fresh_children"]["turns_completed"], 0)
                self.assertEqual(result["fresh_children"]["turns_completed_final"], 0)
                self.assertEqual(result["coverage"]["projection_terminals_quarantined"], starts)
                self.assertEqual(result["coverage"]["projection_turns_quarantined"], 1 - starts)

    def test_parent_watermark_beyond_root_eof_preserves_child_completion(self):
        initiator = self.turn(self.root, 310, self.start - 5, self.start + 30)
        self.turn(self.child, 220, self.start, self.start + 8)
        self.add_ranged_projection()
        with closing(sqlite3.connect(self.history)) as db:
            db.execute("ALTER TABLE thread_turns ADD COLUMN root_turn_id TEXT")
            db.execute("UPDATE thread_turns SET root_turn_id=?", (initiator,))
            db.execute("INSERT INTO thread_history_projection_state VALUES (?, 6, 42)", (self.root,))
            db.commit()
        study = {(self.root, initiator)}
        valid = self.collect(study_turns=study)["fresh_children"]
        self.assertEqual((valid["turns_with_exact_parent_link"], valid["turns_with_study_parent_link"]), (1, 1))
        eof = self.path(self.root).stat().st_size
        for watermark, first, end in ((eof + 2, eof, eof + 1), (eof, 12, eof + 1)):
            with self.subTest(watermark=watermark, end=end):
                with closing(sqlite3.connect(self.history)) as db:
                    db.execute("UPDATE thread_history_projection_state SET next_rollout_byte_offset=? WHERE thread_id=?",
                               (watermark, self.root))
                    db.execute("UPDATE thread_turns SET rollout_byte_offset=?, rollout_end_byte_offset=? WHERE thread_id=?",
                               (first, end, self.root))
                    db.commit()
                child = self.collect(study_turns=study)["fresh_children"]
                self.assertEqual((child["turns_with_exact_parent_link"], child["turns_with_study_parent_link"]), (0, 0))
                self.assertEqual((child["turns_without_exact_parent_link"], child["turns_completed_final"]), (1, 1))

    def test_active_wal_snapshot_sees_commits_and_preserves_all_native_file_bytes(self):
        with closing(sqlite3.connect(self.history)) as writer:
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            writer.execute("PRAGMA wal_autocheckpoint=0")
            writer.execute("BEGIN")
            writer.execute("SELECT count(*) FROM thread_turns").fetchone()
            self.turn(self.child, 220, self.start, self.start + 8)
            checkpoint = self.home / "fixture-checkpoint.sqlite"
            checkpoint.write_bytes(self.history.read_bytes())
            with closing(sqlite3.connect(checkpoint.as_uri() + "?immutable=1", uri=True)) as base:
                self.assertEqual(base.execute("SELECT count(*) FROM thread_turns").fetchone(), (0,))
            def identities():
                return {f.name: (f.stat().st_size, f.stat().st_mtime_ns, hashlib.sha256(f.read_bytes()).digest())
                        for f in self.home.glob("thread_history_1.sqlite*")}
            before = identities()
            self.assertEqual(len(before), 3)
            self.assertEqual(routing.worker_census_bounds()["history_snapshot_main_bytes"], 16 * 1024 ** 3)
            with patch.object(routing, "MAX_HISTORY_SNAPSHOT_MAIN_BYTES", 1), patch.object(routing.fcntl, "ioctl") as clone:
                limited = self.collect()
                self.assertEqual(limited["coverage"]["history_snapshot_unavailable"], 1)
                self.assertEqual(limited["fresh_children"]["children_observed"], 1)
                clone.assert_not_called()
            # Exercise the bounded fallback even on filesystems that can clone.
            with patch.object(routing.fcntl, "ioctl", side_effect=OSError("unsupported")):
                result = self.collect()
                self.assertEqual(result["fresh_children"]["turns_completed_final"], 1)
                self.assertEqual(result["coverage"]["history_snapshot_bounded_copy"], 1)
                with patch.object(routing, "MAX_HISTORY_COPY_BYTES", 1):
                    bounded = self.collect()
                    self.assertEqual(bounded["coverage"]["history_snapshot_unavailable"], 1)
                    self.assertEqual(bounded["fresh_children"]["turns_started"], 0)
                    self.assertEqual(bounded["fresh_children"]["children_observed"], 1)
            self.assertEqual(identities(), before)

    def test_concrete_attribution_rejects_arbitrary_model_text_and_late_execution_evidence(self):
        first = self.turn(self.child, 220, self.start, self.start + 2)
        self.record(self.child, self.stop, "turn_context",
                    {"turn_id": first, "model": "private late model", "effort": "private effort"})
        self.turn(self.child, 221, self.start + 6, self.start + 9,
                  model="private model label", effort="private effort")
        result = self.collect()
        histogram = result["fresh_children"]["concrete_model_effort"]
        self.assertEqual(histogram, {"gpt-6.2-astra": {"xhigh": 1}, "other_model": {"other_effort": 1}})
        self.assertNotIn("private", json.dumps(result))
        for bad in ({"private label": {"max": 2}}, {"other_model": {"private effort": 2}},
                    {"gpt-6.2-astra": {"xhigh": True}}, {"gpt-6.2-astra": {"xhigh": 1}}):
            result["fresh_children"]["concrete_model_effort"] = bad
            with self.assertRaises(ValueError):
                validate_worker_census(result)

    def test_validator_rejects_extra_fields_booleans_and_inconsistent_counts(self):
        for field, value in (("private", PRIVATE_NOTE), ("turns_started", True), ("children_observed", 10)):
            result = self.collect()
            result["fresh_children"][field] = value
            with self.assertRaises(ValueError):
                validate_worker_census(result)


if __name__ == "__main__":
    unittest.main()
