"""Audit review gates and safe aggregate output."""

import argparse
import base64
from contextlib import closing, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import shutil
import sqlite3
import stat
import tempfile
from threading import Event, Thread, current_thread
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from codex_plus.daily_audit import (
    _native_selection, _opaque_fingerprint, _project, check_case, collect, configure_parser, label, replay, review_summary,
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
            "schema": 2, "run_id": "1" * 24, "home": str(self.home),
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
        atomic_private_json(self.root, "baseline.json", {"schema": 2, "run_id": self.state["run_id"]})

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
        writer_root = self.root / "cli-state"
        context = SimpleNamespace(home=self.home, state_root=lambda: writer_root)
        native = {
            "coverage": {"complete_human_turns": 1, "turns_with_identified_component_call": 0},
            "calls": {"no_identified_component_call": 1},
            "component_calls": {name: {"identified": 0, "opaque_or_unresolved": 0,
                                        "no_identified_call": 1} for name in ("watches", "peers", "routing")},
            "sample": {}, "selected_roots": {"selected"},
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
            patch("codex_plus.daily_audit.native_thread_member", return_value=True) as membership,
            patch("codex_plus.daily_audit.audit_native", return_value=native) as native_audit,
            patch("codex_plus.daily_audit.audit_runtime_root", return_value=(state_root, "home_default")),
            patch("codex_plus.daily_audit_journals.collect_journals",
                  side_effect=lambda root, *, allowed_threads: ([], {}) if allowed_threads("selected") else None) as journals,
            patch("codex_plus.daily_audit_monitoring.audit_monitoring", return_value=monitoring),
            patch("codex_plus.daily_audit_routing.audit_routing", return_value=routing) as ledger,
        ):
            database = native_index.return_value.__enter__.return_value
            database.audit_index_signature = {"": (1, 2, 3, 4, 5)}
            result = collect(output, context, start.timestamp(), stop.timestamp(), clock=stop,
                             _seed=seed)
            replayed = collect(self.root / "audit-copy", context, start.timestamp(), stop.timestamp(),
                               clock=stop, _seed=seed)
        ledger.assert_called_with(self.home, writer_root / "diagnostics", start, stop)
        self.assertEqual(ledger.call_count, 2)
        self.assertEqual(journals.call_args.args, (state_root,))
        self.assertEqual(journals.call_count, 2)
        membership.assert_called_with(self.home, "selected", database=database)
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
        self.assertEqual(result["provenance"]["sources"]["routing_ledgers"]["selection_method"], "diagnostics_default")
        self.assertEqual(result["provenance"]["effective_bounds"]["native"]["sample_size"], 8)
        replay_state = json.loads((self.root / "audit-copy" / "case-index.json").read_text())
        self.assertEqual(private_state["cases"], replay_state["cases"])
        self.assertEqual(private_state["sampling"]["seed"], replay_state["sampling"]["seed"])
        self.assertEqual(private_state["sampling"]["source_selection_fingerprints"],
                         replay_state["sampling"]["source_selection_fingerprints"])
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o700)
        verify(output)
        old_v2 = json.loads(aggregate_text)
        old_v2["provenance"]["effective_bounds"]["native"]["max_index_threads"] = 20_000
        old_v2["provenance"]["sources"]["routing_ledgers"]["selection_method"] = "runtime_default"
        old_aggregate = self.root / "old-v2"
        old_aggregate.mkdir(mode=0o700)
        atomic_private_json(old_aggregate, "summary.json", old_v2)
        replay(old_aggregate)
        verify(old_aggregate)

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
        baseline["review"] = review_summary(self.cases())
        atomic_private_json(self.root, "summary.json", baseline)
        original = (self.root / "summary.json").read_bytes()
        aggregate = replay(self.root)
        for name in ("summary.json", "baseline.html"):
            path = self.root / name
            text = path.read_text()
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertNotIn("private-thread", text)
            self.assertNotIn("private-host", text)
            self.assertNotIn("private-text", text)
            self.assertNotIn("case1", text)
        self.assertEqual((self.root / "summary.json").read_bytes(), original)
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

    def test_legacy_case_index_cannot_supply_review_for_unbound_baseline(self):
        legacy = {**self.cases(), "schema": 1}
        legacy.pop("run_id")
        atomic_private_json(self.root, "case-index.json", legacy)
        atomic_private_json(self.root, "baseline.json", {"schema": 1})
        before = (self.root / "case-index.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "no verified run binding"):
            render(self.root)
        with self.assertRaisesRegex(ValueError, "no verified run binding"):
            label(self.root, "case1", self.home, "intent",
                  dict.fromkeys(("watches", "peers", "routing"), "unknown"), case_kind="ordinary_work")
        self.assertFalse((self.root / "summary.json").exists())
        self.assertEqual((self.root / "case-index.json").read_bytes(), before)

    def test_collection_fingerprints_the_snapshot_before_routing_changes_live_index(self):
        from codex_plus import daily_audit_native
        from test_daily_audit_native import DailyAuditNativeTests, START

        fixture = DailyAuditNativeTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        context = SimpleNamespace(home=fixture.home, state_root=lambda: self.root / "runtime")
        seed = b"f" * 32
        before = daily_audit_native._index_files(fixture.index)

        def capture_routing(*args):
            with closing(sqlite3.connect(fixture.index)) as db:
                db.execute("UPDATE threads SET updated_at = updated_at + 1")
                db.commit()
            return {"coverage": {}, "groups": {}}

        selection = []

        def capture_native(*args, **kwargs):
            result = daily_audit_native.audit_native(*args, **kwargs)
            selection.append(_native_selection(result))
            return result

        output = self.root / "snapshot"
        with (
            patch("codex_plus.daily_audit.audit_native", side_effect=capture_native),
            patch("codex_plus.daily_audit_routing.audit_routing", side_effect=capture_routing),
        ):
            collect(output, context, START, START + 86400, _seed=seed)
        after = daily_audit_native._index_files(fixture.index)
        self.assertNotEqual(before, after)
        sampling = json.loads((output / "case-index.json").read_text())["sampling"]
        key = sampling["source_selection_fingerprints"]["native_index"]
        self.assertEqual(key, _opaque_fingerprint(seed, {"index_files": before, "selection": selection[0]}))
        self.assertNotEqual(key, _opaque_fingerprint(seed, {"index_files": after, "selection": selection[0]}))

    def test_aggregate_replay_serializes_with_review_render(self):
        from codex_plus import daily_audit
        from test_daily_audit_native import DailyAuditNativeTests, START

        fixture = DailyAuditNativeTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        context = SimpleNamespace(home=fixture.home, state_root=lambda: self.root / "runtime")
        output = self.root / "concurrent"
        collect(output, context, START, START + 86400)
        case = next(iter(json.loads((output / "case-index.json").read_text())["cases"]))
        replay_writing, resume_replay, review_started, review_done = (Event() for _ in range(4))
        errors = []
        original = daily_audit._write_html

        def write(directory, html):
            if current_thread() is replay_thread:
                replay_writing.set()
                if not resume_replay.wait(5):
                    raise TimeoutError("fixture replay stalled")
            original(directory, html)

        def do_review():
            review_started.set()
            try:
                label(output, case, fixture.home, "intent",
                      dict.fromkeys(("watches", "peers", "routing"), "eligible"), case_kind="ordinary_work")
                render(output)
            finally:
                review_done.set()

        def guarded(operation):
            try:
                operation()
            except Exception as error:
                errors.append(error)

        replay_thread = Thread(target=guarded, args=(lambda: replay(output),))
        review_thread = Thread(target=guarded, args=(do_review,))
        with patch.object(daily_audit, "_write_html", side_effect=write):
            replay_thread.start()
            try:
                self.assertTrue(replay_writing.wait(5))
                review_thread.start()
                self.assertTrue(review_started.wait(5))
                self.assertFalse(review_done.wait(0.1))
            finally:
                resume_replay.set()
                replay_thread.join(5)
                if review_thread.ident is not None:
                    review_thread.join(5)
        self.assertEqual(errors, [])
        self.assertTrue(review_done.is_set())
        self.assertEqual(verify(output)["state"], "verified")
        summary = json.loads((output / "summary.json").read_text())
        self.assertEqual(summary["review"]["ordinary"]["cases"]["ordinary_work"], 1)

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
