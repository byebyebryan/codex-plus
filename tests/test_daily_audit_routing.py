from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from codex_plus import diagnostics
from codex_plus.daily_audit_routing import (
    COVERAGE_LABELS,
    GROUP_METRICS,
    GROUP_NAMES,
    audit_routing,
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


if __name__ == "__main__":
    unittest.main()
