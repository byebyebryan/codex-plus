"""Audit review gates and safe aggregate output."""

import argparse
import base64
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import shutil
import stat
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from codex_plus.daily_audit import (
    _project, check_case, collect, configure_parser, label, replay, review_summary,
    render, run, sample_status, verify,
)
from codex_plus.diagnostics import atomic_private_json


class DailyAuditTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.state = {
            "schema": 1, "home": str(self.home),
            "case_pointers_expire": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
            "cases": {
                "case1": {"panels": ["ordinary", "observed_watches"], "calls": ["watches"],
                          "uncertain_components": ["peers"], "thread": "private-thread-sentinel"},
                "case2": {"panels": ["ordinary"], "calls": [], "uncertain_components": [],
                          "thread": "private-thread-other"},
            },
            "reviews": {},
        }
        atomic_private_json(self.root, "case-index.json", self.state)

    def cases(self):
        return json.loads((self.root / "case-index.json").read_text())

    def test_sample_keeps_tool_use_hidden_until_intent_is_recorded(self):
        self.assertEqual(sample_status(self.cases())["case1"], {"review": []})
        labels = {"watches": "eligible", "peers": "eligible", "routing": "ineligible"}
        label(self.root, "case1", self.home, "intent", labels, case_kind="ordinary_work")
        self.assertEqual(sample_status(self.cases())["case1"]["calls"], ["watches"])
        self.assertEqual(sample_status(self.cases())["case2"], {"review": []})
        review = review_summary(self.cases())["ordinary"]
        self.assertEqual(review["components"]["watches"]["eligible_with_identified_call"], 1)
        self.assertEqual(review["components"]["peers"]["eligible_action_coverage_unknown"], 1)

    def test_review_cannot_infer_effects_from_activity_or_missing_calls(self):
        with self.assertRaisesRegex(ValueError, "intent before"):
            check_case(self.root, "case1", self.home, outcome=True)
        labels = {"watches": "eligible", "peers": "eligible", "routing": "ineligible"}
        label(self.root, "case1", self.home, "intent", labels, case_kind="ordinary_work")
        with self.assertRaisesRegex(ValueError, "verified evidence"):
            label(self.root, "case1", self.home, "outcome",
                  {"watches": "useful", "peers": "unknown", "routing": "not_applicable"})
        for watches, peers in (("appropriate_nonuse", "unknown"), ("unknown", "appropriate_nonuse")):
            with self.assertRaisesRegex(ValueError, "supported non-use"):
                label(self.root, "case1", self.home, "outcome",
                      {"watches": watches, "peers": peers, "routing": "not_applicable"}, verified=True)
        label(self.root, "case1", self.home, "outcome",
              {"watches": "unknown", "peers": "unknown", "routing": "not_applicable"})
        self.assertEqual(self.cases()["reviews"]["case1"]["outcome"]["watches"], "unknown")

    def test_scope_and_expiry_are_checked_and_fixtures_are_excluded(self):
        labels = {name: "eligible" for name in ("watches", "peers", "routing")}
        with self.assertRaisesRegex(ValueError, "original Codex home"):
            label(self.root, "case2", self.home.parent, "intent", labels, case_kind="ordinary_work")
        label(self.root, "case2", self.home, "intent", labels, case_kind="qualification_or_study")
        review = review_summary(self.cases())["ordinary"]
        self.assertEqual(review["cases"]["qualification_or_study"], 1)
        self.assertEqual(review["components"]["watches"], {})
        state = self.cases()
        state["case_pointers_expire"] = "2000-01-01T00:00:00+00:00"
        atomic_private_json(self.root, "case-index.json", state)
        with self.assertRaisesRegex(ValueError, "expired"):
            check_case(self.root, "case2", self.home)

    def test_collection_uses_default_routing_ledger_subdirectory(self):
        output = self.root / "audit"
        state_root = self.root / "runtime-state"
        context = SimpleNamespace(home=self.home, state_root=lambda: state_root)
        native = {
            "coverage": {"complete_human_turns": 1, "turns_with_identified_component_call": 0},
            "calls": {"no_identified_component_call": 1},
            "component_calls": {name: {"identified": 0, "opaque_or_unresolved": 0,
                                        "no_identified_call": 1} for name in ("watches", "peers", "routing")},
            "sample": {}, "allowed_threads": {"selected"},
        }
        monitoring = {name: {"coverage": {}, "groups": {}} for name in ("watches", "peers")}
        monitoring["consumer_turns"] = {"exact-callback-turn"}
        routing = {"coverage": {"sol_study_present": 1}, "groups": {},
                   "linked_turns": {("private-thread", "private-turn")}}
        start = datetime(2030, 1, 1, tzinfo=timezone.utc)
        stop = start + timedelta(days=1)
        seed = b"f" * 32
        with (
            patch("codex_plus.daily_audit.native_index") as native_index,
            patch("codex_plus.daily_audit.native_membership", return_value={"selected"}) as membership,
            patch("codex_plus.daily_audit.audit_native", return_value=native) as native_audit,
            patch("codex_plus.daily_audit.audit_runtime_root", return_value=(state_root, "home_default")),
            patch("codex_plus.daily_audit_journals.collect_journals", return_value=([], {})) as journals,
            patch("codex_plus.daily_audit_monitoring.audit_monitoring", return_value=monitoring),
            patch("codex_plus.daily_audit_routing.audit_routing", return_value=routing) as ledger,
        ):
            result = collect(output, context, start.timestamp(), stop.timestamp(), clock=stop,
                             _seed=seed)
            replayed = collect(self.root / "audit-copy", context, start.timestamp(), stop.timestamp(),
                               clock=stop, _seed=seed)
        ledger.assert_called_with(self.home, state_root / "diagnostics", start, stop)
        self.assertEqual(ledger.call_count, 2)
        journals.assert_called_with(state_root, allowed_threads={"selected"})
        self.assertEqual(journals.call_count, 2)
        database = native_index.return_value.__enter__.return_value
        membership.assert_called_with(self.home, database=database)
        self.assertEqual(membership.call_count, 2)
        self.assertIs(native_audit.call_args.kwargs["database"], database)
        self.assertEqual(native_audit.call_args.kwargs["exclude_turns"], {"exact-callback-turn"})
        self.assertEqual(result["components"]["routing"]["coverage"]["sol_study_present"], 1)
        aggregate_text = (output / "summary.json").read_text()
        private_state = json.loads((output / "case-index.json").read_text())
        self.assertNotIn("private-thread", aggregate_text)
        self.assertEqual(private_state["run_id"], result["run_id"])
        self.assertEqual(private_state["sampling"]["seed"], base64.b64encode(seed).decode())
        self.assertTrue(all(len(value) == 64 for value in private_state["sampling"]["source_selection_fingerprints"].values()))
        self.assertNotIn(private_state["sampling"]["seed"], aggregate_text)
        self.assertNotIn(next(iter(private_state["sampling"]["source_selection_fingerprints"].values())), aggregate_text)
        self.assertEqual(result["provenance"]["sampling"]["algorithm"], "HMAC-SHA256 thread/turn rank")
        self.assertEqual(result["provenance"]["effective_bounds"]["native"]["sample_size"], 8)
        replay_state = json.loads((self.root / "audit-copy" / "case-index.json").read_text())
        self.assertEqual(private_state["cases"], replay_state["cases"])
        self.assertEqual(private_state["sampling"]["seed"], replay_state["sampling"]["seed"])
        self.assertEqual(private_state["sampling"]["source_selection_fingerprints"],
                         replay_state["sampling"]["source_selection_fingerprints"])
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o700)
        verify(output)
        state = json.loads((output / "case-index.json").read_text())
        state["run_id"] = "0" * 24
        atomic_private_json(output, "case-index.json", state)
        with self.assertRaisesRegex(ValueError, "another audit run"):
            render(output)

    def test_projection_and_render_omit_raw_case_and_adapter_data(self):
        projected = _project({"coverage": {"count": 3, "private-host/repo": 7},
                              "groups": {"watch": {"published": 2, "raw": "private-text"},
                                         "a87c300b-0776-4179-a455-605e013f1c0e": {"published": 6}},
                              "linked_turns": [["secret", "private-turn"]]},
                             {"count", "watch", "published"})
        self.assertEqual(projected, {"coverage": {"count": 3}, "groups": {"watch": {"published": 2}}})
        baseline = {
            "schema": 1, "window": {"start": "2030-01-01T00:00:00Z", "stop": "2030-01-02T00:00:00Z"},
            "captured_at": "2030-01-02T01:00:00Z", "scope": "untrusted local text is discarded",
            "components": {name: projected for name in ("watches", "peers", "routing")},
            "native": {"coverage": {"complete_human_turns": 8}, "calls": {"no_identified_component_call": 5}},
            "journals": {"complete": False},
        }
        original = json.dumps(baseline, sort_keys=True, indent=2) + "\n"
        atomic_private_json(self.root, "baseline.json", baseline)
        render(self.root)
        for name in ("summary.json", "baseline.html"):
            path = self.root / name
            text = path.read_text()
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertNotIn("private-thread", text)
            self.assertNotIn("private-host", text)
            self.assertNotIn("private-text", text)
            self.assertNotIn("case1", text)
        self.assertEqual((self.root / "baseline.json").read_text(), original)
        aggregate = json.loads((self.root / "summary.json").read_text())
        self.assertIn("native.component_calls", aggregate["provenance"]["legacy_unknowns"])
        self.assertIn("native.turns_with_identified_component_call", aggregate["provenance"]["legacy_unknowns"])
        self.assertIn("sampling.seed", aggregate["provenance"]["legacy_unknowns"])
        self.assertIsNone(aggregate["native"]["coverage"]["turns_with_identified_component_call"])
        html = (self.root / "baseline.html").read_text()
        self.assertNotIn("untrusted local text", html)
        self.assertIn("Legacy fields unavailable", html)
        self.assertIn("Unknown", html)
        self.assertIn("Complete user-attributed root turns scanned", html)
        self.assertIn("Turns with unresolved component call coverage", html)

    def test_frozen_aggregate_render_replay_and_verify_need_no_home_or_case_index(self):
        baseline = {
            "schema": 1, "window": {"start": "2030-01-01T00:00:00-08:00", "stop": "2030-01-02T00:00:00-08:00"},
            "captured_at": "2030-01-02T01:00:00-08:00", "scope": "legacy input",
            "components": {name: {"coverage": {}, "groups": {}} for name in ("watches", "peers", "routing")},
            "native": {"coverage": {"complete_human_turns": 0}, "calls": {}},
            "journals": {"complete": True},
            "review": {panel: {"cases": {"sampled": 0},
                                "components": {name: {} for name in ("watches", "peers", "routing")}}
                       for panel in ("ordinary", "no_identified_call", "observed_watches", "observed_peers", "observed_routing")},
        }
        frozen = self.root / "frozen"
        frozen.mkdir(mode=0o700)
        legacy_bytes = (json.dumps(baseline, sort_keys=True, indent=2) + "\n").encode()
        (frozen / "summary.json").write_bytes(legacy_bytes)
        (frozen / "summary.json").chmod(0o600)
        parser = argparse.ArgumentParser()
        configure_parser(parser)
        args = parser.parse_args(["--runtime-state-root", str(self.root / "ignored"),
                                  "render", "--directory", str(frozen), "--aggregate-only"])
        with patch("codex_plus.daily_audit.resolve", side_effect=ValueError("unusable CODEX_HOME")), redirect_stdout(io.StringIO()):
            self.assertEqual(run(args), 0)
            verify_args = argparse.Namespace(audit_action="verify", directory=frozen)
            self.assertEqual(run(verify_args), 0)
            replay_args = argparse.Namespace(audit_action="replay", directory=frozen)
            self.assertEqual(run(replay_args), 0)
        self.assertEqual((frozen / "summary.json").read_bytes(), legacy_bytes)
        self.assertFalse((frozen / "case-index.json").exists())
        self.assertFalse((frozen / "baseline.json").exists())
        self.assertEqual(verify(frozen)["state"], "verified")
        html = (frozen / "baseline.html").read_text()
        locations = [html.index(f"{title} sample") for title in (
            "Ordinary-work", "No identified call", "Watch and wakeup call", "Peer-call", "Worker-call")]
        self.assertEqual(locations, sorted(locations))

    def test_verify_rejects_incomplete_and_linked_aggregate_inputs(self):
        frozen = self.root / "unsafe-frozen"
        frozen.mkdir(mode=0o700)
        atomic_private_json(frozen, "summary.json", {"schema": 2})
        with self.assertRaisesRegex(ValueError, "aggregate"):
            verify(frozen)
        source = self.root / "outside.json"
        source.write_text('{"schema":2}\n')
        (frozen / "summary.json").unlink()
        (frozen / "summary.json").symlink_to(source)
        with self.assertRaises(OSError):
            verify(frozen)


if __name__ == "__main__":
    unittest.main()
