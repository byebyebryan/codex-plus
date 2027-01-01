"""Read-only native audit integration fixtures using invented evidence."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from codex_plus.report_history import open_history, shell_readback_command
from codex_plus.report_audit import MIB, Projection, audit, load_policies, scan_thread


START = datetime(2030, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
STOP = START + timedelta(minutes=5)


def iso(offset):
    return (START + timedelta(seconds=offset)).isoformat()


def event(kind, payload, when):
    return {"type": kind, "timestamp": iso(when), "payload": payload}


def passthrough(turn_id, kinds):
    return {"turn_id": turn_id, "content_item_kinds": list(kinds)}


def message(role, turn_id, kinds, content, when, *, phase=None):
    payload = {
        "type": "message",
        "role": role,
        "internal_chat_message_metadata_passthrough": passthrough(turn_id, kinds),
        "content": content,
    }
    if phase is not None:
        payload["phase"] = phase
    return event("response_item", payload, when)


def started(thread_id, turn_id, when=10):
    return event("event_msg", {
        "type": "task_started", "thread_id": thread_id, "turn_id": turn_id,
        "root_turn_id": turn_id, "turn_attribution": {"turn_trigger": "user"},
    }, when)


def user_text(turn_id, text="Please publish a report.", when=11):
    return message("user", turn_id, ["user.text"],
                   [{"type": "input_text", "text": text}], when)


def injected_instructions(turn_id, text="Example guidance", when=12):
    return message("user", turn_id, ["agents_md.instructions"],
                   [{"type": "input_text", "text": text}], when)


def final_answer(turn_id, text, when=14):
    return message("assistant", turn_id, ["assistant.text"],
                   [{"type": "output_text", "text": text}], when, phase="final_answer")


def completed(turn_id, when=15, fallback="A neutral completion."):
    return event("event_msg", {
        "type": "task_complete", "turn_id": turn_id, "root_turn_id": turn_id,
        "last_agent_message": fallback,
    }, when)


ROOT = "00000000-0000-4000-8000-000000000010"
CURRENT = "## Browser report preference\n\nPublish when authorized for the library.\n"
PREVIOUS = "## Browser report preference\n\nAwait permission for the library.\n"
REPORT_ID = "a" * 64
URL = f"https://library.example.test/reports/{REPORT_ID}/"
LINK = f"[Open]({URL})"


def turn_id(index):
    return f"00000000-0000-4000-8000-{index:012}"


def encode(records):
    return b"".join(json.dumps(record).encode() + b"\n" for record in records)


def tool(identity, when, kind, fields):
    return event("response_item", {"type": kind, "call_id": "publish-call", **fields,
                                   "internal_chat_message_metadata_passthrough": {"turn_id": identity}}, when)


def publication(identity, when, *, output_turn=None):
    receipt = {"schema": 1, "state": "published", "publication": "created", "report_id": REPORT_ID,
               "url": URL, "snapshot_path": f"/reports/{REPORT_ID}/", "created_at": "2030-01-02T03:04:05Z",
               "delivery": {"state": "verified"}}
    return [tool(identity, when, "function_call", {"name": "mcp__html_report__report_publish", "arguments": "{}"}),
            tool(output_turn or identity, when + 1, "function_call_output",
                 {"output": json.dumps({"isError": False, "structuredContent": receipt})})]


def result_turn(index, offset, *, prompt="Continue the evaluation.", guidance=None, final="Done.", tools=()):
    identity = turn_id(index)
    records = [started(ROOT, identity, offset), user_text(identity, prompt, offset + 1)]
    if guidance:
        records.append(injected_instructions(identity, guidance, offset + 2))
    records.extend([*tools, final_answer(identity, final, offset + 5), completed(identity, offset + 8)])
    return records


HISTORY_SCHEMA = """
CREATE TABLE thread_turns (thread_id TEXT,turn_id TEXT,root_turn_id TEXT,status TEXT,error_json TEXT,
    started_at INTEGER,completed_at INTEGER,rollout_ordinal INTEGER,rollout_byte_offset INTEGER,
    rollout_end_ordinal INTEGER,rollout_end_byte_offset INTEGER,final_agent_item_id TEXT,
    PRIMARY KEY(thread_id,turn_id));
CREATE TABLE thread_items (thread_id TEXT,turn_id TEXT,item_id TEXT,item_type TEXT,item_json TEXT,
    created_at_ms INTEGER,started_at_ms INTEGER,completed_at_ms INTEGER,rollout_ordinal INTEGER,
    updated_at_ordinal INTEGER, PRIMARY KEY(thread_id,turn_id,item_id));
CREATE TABLE thread_history_projection_state (thread_id TEXT PRIMARY KEY,next_rollout_ordinal INTEGER,
    next_rollout_byte_offset INTEGER);
"""


def native_receipt(url=URL, digest=REPORT_ID, publication="created"):
    return {"schema": 1, "state": "published", "publication": publication, "report_id": digest, "url": url,
            "delivery": {"state": "verified", "verified_url": url}}


def mcp_item(value=None, **fields):
    return {"type": "mcpToolCall", "server": "html_report", "tool": "report_publish",
            "status": "completed", "error": None, "result": {"structuredContent": value or native_receipt()}, **fields}


BODY = ("rtk proxy codex-plus-report --json publish --source /tmp/example --title 'Example report' "
        "--project example --check-delivery > evidence/receipt.json\nrtk cat evidence/receipt.json")


def command_item(body=BODY, **fields):
    return {"type": "commandExecution", "commandActions": [{"type": "unknown", "command": body}],
            "command": '/usr/bin/zsh -lc "' + body + '"', "status": "completed", "cwd": "/tmp/example",
            "exitCode": 0, "aggregatedOutput": json.dumps(native_receipt()), **fields}


class ReportAuditTests(unittest.TestCase):
    def setUp(self):
        enclosing = tempfile.TemporaryDirectory()
        self.addCleanup(enclosing.cleanup)
        self.home = Path(enclosing.name)
        self.database = self.home / "state_5.sqlite"
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript(
                "CREATE TABLE threads (id TEXT, rollout_path TEXT, originator TEXT, "
                "attached_thread_parent_id TEXT, updated_at INTEGER);"
                "CREATE TABLE thread_spawn_edges (child_thread_id TEXT);"
            )
        current = self.home / "current.md"
        current.write_text(f"# Guidance\n\n{CURRENT}\n## Settings\nFurther guidance.\n")
        previous = self.home / "previous.md"
        previous.write_text(PREVIOUS)
        self.policies = load_policies([f"current={current}", f"previous={previous}"])

    def add_thread(self, identity, records, *, origin="codex-tui", spawned=False):
        path = self.home / f"{identity}.jsonl"
        path.write_bytes(encode(records))
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("INSERT INTO threads VALUES (?, ?, ?, ?, ?)",
                       (identity, str(path), origin, None, int(START.timestamp())))
            if spawned:
                db.execute("INSERT INTO thread_spawn_edges VALUES (?)", (identity,))
        return path

    def native_fixture(self, turns, *, thread=ROOT):
        """Project invented item rows at actual rollout byte/ordinal boundaries."""
        records = []
        history = self.home / "thread_history_1.sqlite"
        with closing(sqlite3.connect(history)) as db, db:
            if not db.execute("SELECT name FROM sqlite_schema WHERE name='thread_turns'").fetchone():
                db.executescript(HISTORY_SCHEMA)
            for case, (rows, candidates, final_text) in enumerate(turns):
                identity = rows[0]["payload"]["turn_id"]
                base = len(records)
                start_byte = len(encode(records))
                records.extend(rows)
                ms = [int(datetime.fromisoformat(r["timestamp"]).timestamp() * 1000) for r in rows]
                db.execute("INSERT INTO thread_turns VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                           (thread, identity, identity, "completed", None, ms[0] // 1000, ms[-1] // 1000,
                            base, start_byte, len(records)-1, len(encode(records)), "last-pointer-is-irrelevant"))
                finals = [n for n, r in enumerate(rows) if r["payload"].get("phase") == "final_answer"]
                items = dict(candidates)
                for n in finals:
                    items[n] = {"type": "agentMessage", "phase": "final_answer",
                                "text": final_text if n == finals[0] else "Another final"}
                for n, value in items.items():
                    value = {**value, "id": f"item-{case}-{n}"}
                    db.execute("INSERT INTO thread_items VALUES (?,?,?,?,?,?,?,?,?,?)",
                               (thread, identity, value["id"], value["type"], json.dumps(value),
                                ms[n], ms[n], ms[n], base+n, base+n))
            db.execute("INSERT INTO thread_history_projection_state VALUES (?,?,?)",
                       (thread, len(records), len(encode(records))))
        self.add_thread(thread, records)
        return history

    def observed(self):
        return audit(self.home, START, STOP, self.policies, origins=["codex-tui"])

    def test_only_explicitly_async_native_messages_can_precede_the_first_final(self):
        # The native projection can contain an interim question or update at
        # an ordinal where the transcript has no assistant final.
        interim = {"type": "agentMessage", "phase": "final_answer", "text": "Ready to proceed?"}
        cases = [
            ({"delivery": "async"}, True),
            ({"delivery": "async", "questions": [{"title": "Which chart?"}]}, True),
            ({"phase": "commentary"}, True),
            ({}, False),
            ({"delivery": None}, False),
            ({"delivery": "unknown"}, False),
        ]
        rows = []
        for index, (attributes, _) in enumerate(cases, 1):
            offset = index * 10
            tools = [event("event_msg", {"type": "token_count"}, offset + step) for step in (2, 3)]
            rows.append((result_turn(index, offset, final=LINK, tools=tools),
                         {2: {**interim, **attributes}, 3: mcp_item()}, LINK))
        self.native_fixture(rows)
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE threads SET updated_at=?", (int(STOP.timestamp()),))
        for index, (attributes, expected) in enumerate(cases, 1):
            with self.subTest(attributes=attributes):
                start = START + timedelta(seconds=index * 10)
                result = audit(self.home, start, start + timedelta(seconds=9),
                               self.policies, origins=["codex-tui"])
                outcome = "aligned" if expected else "first_final_links_mismatch"
                self.assertEqual(result["reconciliation"]["turns_by_history_outcome"], {outcome: 1})
                self.assertEqual(result["turns_by_delivery"].get("verified_created", 0), int(expected))

    def test_async_selection_preserves_missing_finals_and_receipt_checks(self):
        tools = [event("event_msg", {"type": "token_count"}, n) for n in (12, 13)]
        interim = {"type": "agentMessage", "phase": "final_answer", "text": LINK, "delivery": "async"}
        history = self.native_fixture([(result_turn(1, 10, final=LINK, tools=tools),
                                        {2: interim, 3: mcp_item()}, LINK)])
        original = history.read_bytes()
        for sql, outcome in [
            ("DELETE FROM thread_items WHERE rollout_ordinal=4", "first_final_unknown"),
            ("UPDATE thread_items SET updated_at_ordinal=4 WHERE rollout_ordinal=3", "aligned"),
            ("UPDATE thread_items SET item_json=replace(item_json,'verified','failed') "
             "WHERE rollout_ordinal=3", "aligned"),
        ]:
            with self.subTest(sql=sql):
                history.write_bytes(original)
                with closing(sqlite3.connect(history)) as db, db:
                    db.execute(sql)
                result = self.observed()
                self.assertEqual(result["reconciliation"]["turns_by_history_outcome"], {outcome: 1})
                self.assertNotIn("verified_created", result["turns_by_delivery"])

    def test_explicit_async_transcript_message_does_not_close_the_receipt_window(self):
        interim = final_answer(turn_id(1), "A progress update.", 12)
        interim["payload"]["delivery"] = "async"
        self.add_thread(ROOT, result_turn(1, 10, final=LINK, tools=[interim, *publication(turn_id(1), 13)]))
        self.assertEqual(self.observed()["turns_by_delivery"], {"verified_created": 1})

    def test_async_only_transcript_cannot_supply_a_delivery_link(self):
        rows = result_turn(1, 10, final=LINK, tools=publication(turn_id(1), 13))
        rows[-2]["payload"]["delivery"] = "async"
        self.add_thread(ROOT, rows)
        observed = self.observed()
        self.assertIn("first_final_unknown", observed["turns_by_delivery"])
        self.assertNotIn("verified_created", observed["turns_by_delivery"])
        self.assertEqual(observed["reconciliation"]["linked_turns"], 0)

    def test_native_alignment_exact_links_overlap_multiple_finals_and_prior_thread_scope(self):
        old = result_turn(1, 10, final=LINK, tools=publication(turn_id(1), 13))
        old.insert(-1, final_answer(turn_id(1), "Another final.", 16))
        next_turn = result_turn(2, 20, final=LINK)
        self.native_fixture([(old, {2: mcp_item()}, f"Changed prose {LINK}"),
                             (next_turn, {}, f"Different text again. {LINK}")])
        foreign = turn_id(99)
        foreign_rows = result_turn(3, 40, final=LINK)
        foreign_rows[0]["payload"]["thread_id"] = foreign
        self.native_fixture([(foreign_rows, {}, LINK)], thread=foreign)
        got = self.observed()
        self.assertEqual(got["reconciliation"]["turns_by_evidence_source"],
                         {"native_mcp": 1, "rollout": 1, "rollout_native_mcp_overlap": 1, "earlier_same_thread": 1})
        self.assertEqual(got["reconciliation"]["linked_turns"], 2)
        self.assertEqual(got["reconciliation"]["distinct_linked_snapshots"], 1)
        self.assertEqual(got["reconciliation"]["turns_by_history_outcome"], {"aligned": 3})
        self.assertEqual(got["turns_by_delivery"]["unresolved_report_link"], 1)
        self.assertEqual(self.observed(), got)
        for private in (URL, ROOT, "item-0", "Changed prose", str(self.home)):
            self.assertNotIn(private, json.dumps(got))

    def test_supported_compound_shell_output_only_and_exact_link(self):
        self.native_fixture([(result_turn(1, 10, final=LINK), {1: command_item()}, LINK),
                             (result_turn(2, 20, final="Done."), {1: command_item()}, "Done.")])
        got = self.observed()
        self.assertEqual(got["reconciliation"]["turns_by_evidence_source"], {"shell_output": 1})
        self.assertEqual(got["turns_by_delivery"]["shell_reported_created"], 1)
        self.assertEqual(got["reconciliation"]["turns_by_issue"], {"shell_output_without_matching_link": 1})
        self.assertNotIn("verified_created", got["turns_by_delivery"])

    def test_verified_shortcuts_reconcile_mcp_shell_and_earlier_links_once(self):
        short = f"https://library.example.test/r/{REPORT_ID[:12]}"
        link = f"[Read]({short})"
        receipt = native_receipt()
        receipt["delivery"]["verified_short_url"] = short
        tools = publication(turn_id(1), 13)
        tools[-1]["payload"]["output"] = json.dumps({"isError": False, "structuredContent": receipt})
        self.native_fixture([
            (result_turn(1, 10, final=link, tools=tools), {2: mcp_item(receipt)}, link),
            (result_turn(2, 20, final=LINK), {}, LINK),
            (result_turn(3, 30, final=link), {1: command_item(aggregatedOutput=json.dumps(receipt))}, link),
        ])
        got = self.observed()
        self.assertEqual(got["turns_by_delivery"],
                         {"verified_created": 1, "earlier_reference": 1, "shell_reported_created": 1})
        self.assertEqual(got["reconciliation"]["linked_turns"], 3)
        self.assertEqual(got["reconciliation"]["distinct_linked_snapshots"], 1)
        self.assertEqual(got["reconciliation"]["turns_by_evidence_source"]["rollout_native_mcp_overlap"], 1)
        self.assertNotIn(short, json.dumps(got))

    def test_shell_receipt_requires_exact_literal_command_and_whole_stdout(self):
        for body in (BODY.replace("rtk cat", "echo ok; rtk cat"), BODY.replace("rtk cat evidence", "rtk cat other"),
                     BODY.replace(" > ", " '>' "), BODY.replace("example --check", "$(printf example) --check"),
                     BODY.replace("example --check", "`printf example` --check"),
                     BODY.replace("evidence/receipt.json", "$file"), BODY.replace("--check-delivery", ""),
                     BODY.replace("rtk proxy", "printf 'rtk proxy"), BODY + "\nrtk cat evidence/receipt.json"):
            with self.subTest(body=body):
                self.assertFalse(shell_readback_command(command_item(body)))
        self.assertFalse(shell_readback_command(command_item(commandActions=[])))
        self.assertFalse(shell_readback_command(command_item(command="/bin/echo output")))
        bad = [command_item(aggregatedOutput=json.dumps(native_receipt()) + "\n{}"), command_item(exitCode=True),
               command_item(aggregatedOutput='{"state":"discarded",' + json.dumps(native_receipt())[1:]),
               command_item(aggregatedOutput="metadata\n" + json.dumps(native_receipt()))]
        self.native_fixture([(result_turn(n, 10*n, final=LINK), {1: item}, LINK) for n, item in enumerate(bad, 1)])
        got = self.observed()
        self.assertEqual(got["reconciliation"]["linked_turns"], 0)
        self.assertEqual(got["reconciliation"]["turns_by_issue"], {"unverified_native_publish": len(bad)})

    def test_native_errors_wrong_server_partial_output_never_supply_evidence(self):
        bad = [mcp_item(result={"isError": True, "structuredContent": native_receipt()}),
               mcp_item(result={"isError": None, "structuredContent": native_receipt()}),
               mcp_item(status="failed"), mcp_item(error={"message": "failure"}),
               mcp_item(result={"content": [{"type": "text", "text": json.dumps(native_receipt())}]}),
               mcp_item(native_receipt(digest="d" * 64)), mcp_item(server="other"), mcp_item(tool="report_get")]
        self.native_fixture([(result_turn(n, n*10, final=LINK), {1: item}, LINK) for n, item in enumerate(bad, 1)])
        got = self.observed()
        self.assertEqual(got["reconciliation"]["linked_turns"], 0)
        self.assertEqual(got["reconciliation"]["turns_by_issue"], {"unverified_native_publish": 6})

    def test_late_receipt_by_completion_and_by_ordinal(self):
        rows = result_turn(1, 10, final=LINK)
        p = self.native_fixture([(rows, {1: mcp_item()}, LINK)])
        for sql in ("UPDATE thread_items SET completed_at_ms=completed_at_ms+5000 WHERE item_type='mcpToolCall'",
                    "UPDATE thread_items SET updated_at_ordinal=2 WHERE item_type='mcpToolCall'"):
            with self.subTest(update=sql):
                with closing(sqlite3.connect(p)) as db, db:
                    db.execute("UPDATE thread_items SET completed_at_ms=started_at_ms,updated_at_ordinal=rollout_ordinal")
                    db.execute(sql)
                got = self.observed()["reconciliation"]
                self.assertEqual(got["turns_by_issue"], {"late_native_publish": 1})
                self.assertEqual(got["linked_turns"], 0)

    def test_inconsistent_sources_hold_only_colliding_snapshots(self):
        other = "b" * 64
        href = URL.replace(REPORT_ID, other)
        text = f"{LINK} [Independent]({href})"
        rows = result_turn(1, 10, final=text, tools=publication(turn_id(1), 13))
        different = mcp_item(native_receipt(publication="reused"))
        independent = mcp_item(native_receipt(href, other))
        p = self.native_fixture([(rows, {1: independent, 2: different}, text)])
        got = self.observed()
        self.assertEqual(got["reconciliation"]["turns_by_evidence_source"], {"native_mcp": 1})
        self.assertEqual(got["reconciliation"]["distinct_linked_snapshots"], 1)
        self.assertIn("conflicting_publish_evidence", got["turns_by_delivery"])
        self.assertIn("unresolved_report_link", got["turns_by_delivery"])
        with closing(sqlite3.connect(p)) as db, db:
            db.execute("UPDATE thread_items SET item_json=replace(item_json,'reused','created')")
        got = self.observed()
        self.assertEqual(got["reconciliation"]["distinct_linked_snapshots"], 2)
        self.assertEqual(got["reconciliation"]["turns_by_evidence_source"],
                         {"native_mcp":1, "rollout":1, "rollout_native_mcp_overlap":1})

    def test_repeated_native_publications_back_one_snapshot(self):
        rows = result_turn(1, 10, final=LINK, tools=publication(turn_id(1), 13))
        p = self.native_fixture([(rows, {1: mcp_item(), 2: mcp_item()}, LINK)])
        for later in ("created", "reused"):
            with self.subTest(later=later):
                with closing(sqlite3.connect(p)) as db, db:
                    db.execute("UPDATE thread_items SET item_json=replace(item_json,'created',?) WHERE item_id=?",
                               (later, "item-0-2"))
                got = self.observed()
                self.assertEqual(got["reconciliation"]["linked_turns"], 1)
                self.assertEqual(got["reconciliation"]["distinct_linked_snapshots"], 1)
                self.assertEqual(got["reconciliation"]["turns_by_issue"], {"repeated_native_publication": 1})
                self.assertEqual(set(got["turns_by_delivery"]), {"verified_created", f"verified_{later}"})
                self.assertEqual(got["reconciliation"]["turns_by_evidence_source"],
                                 {"native_mcp": 1, "rollout": 1, "rollout_native_mcp_overlap": 1})

    def test_foreign_starts_do_not_seed_rollout_history_or_policy(self):
        foreign = turn_id(99)
        before = result_turn(1, -20, guidance=CURRENT, final=LINK, tools=publication(turn_id(1), -17))
        present = result_turn(2, 10, guidance=CURRENT, final=LINK, tools=publication(turn_id(2), 13))
        later = result_turn(3, 30, final=LINK)
        for rows in (before, present):
            rows[0]["payload"]["thread_id"] = foreign
        p = self.native_fixture([(before, {1: mcp_item()}, LINK), (present, {1: mcp_item()}, LINK), (later, {}, LINK)])
        for state in ("ready", "missing"):
            with self.subTest(state=state):
                if state == "missing":
                    p.unlink()
                got = self.observed()
                self.assertEqual(got["coverage"]["completed_user_turns"], 1)
                self.assertEqual(got["coverage"]["excluded_foreign_thread"], 1)
                self.assertEqual(got["turns_by_exposure"], {"unknown": 1})
                self.assertEqual(got["turns_by_delivery"], {"unresolved_report_link": 1})
                self.assertEqual(got["reconciliation"]["linked_turns"], 0)
                self.assertEqual(got["reconciliation"]["history_state"], state)

    def test_foreign_session_metadata_quarantines_an_active_turn(self):
        foreign = turn_id(99)
        first = result_turn(1, 10, final=LINK, guidance=CURRENT, tools=publication(turn_id(1), 13))
        first.insert(-1, event("session_meta", {"id": foreign}, 17))
        second = result_turn(2, 20, final=LINK, guidance=CURRENT, tools=publication(turn_id(2), 23))
        second[0]["payload"].pop("thread_id")
        later = result_turn(3, 30, final=LINK)
        self.add_thread(ROOT, [*first, *second, event("session_meta", {"id": ROOT}, 29), *later])
        got = self.observed()
        self.assertEqual(got["coverage"]["completed_user_turns"], 1)
        self.assertEqual(got["coverage"]["excluded_foreign_thread"], 2)
        self.assertEqual(got["turns_by_exposure"], {"unknown": 1})
        self.assertEqual(got["turns_by_delivery"], {"unresolved_report_link": 1})
        self.assertFalse(got["cells"][0]["earlier_verified_delivery"])

    def test_missing_legacy_thread_identity_preserves_rollout_evidence(self):
        first = result_turn(1, 10, final=LINK, tools=publication(turn_id(1), 13))
        first[0]["payload"].pop("thread_id")
        self.native_fixture([(first, {1: mcp_item()}, LINK), (result_turn(2, 20, final=LINK), {}, LINK)])
        got = self.observed()
        self.assertEqual(got["coverage"]["completed_user_turns"], 2)
        self.assertEqual(got["reconciliation"]["turns_by_history_outcome"], {"thread_identity_unknown": 1, "aligned": 1})
        self.assertEqual(got["reconciliation"]["turns_by_evidence_source"], {"rollout": 1, "earlier_same_thread": 1})

    def test_window_budget_checks_each_size_before_fetching_item_json(self):
        self.native_fixture([(result_turn(n, n*10, final=LINK), {1: mcp_item(arguments="x" * 65536)}, LINK)
                             for n in range(1, 7)])
        from codex_plus import report_history
        connect = report_history._connect
        queries = []

        def traced(path):
            db = connect(path)
            db.set_trace_callback(queries.append)
            return db

        with patch("codex_plus.report_history.MAX_WINDOW_BYTES", 256), patch.object(report_history, "_connect", traced):
            got = self.observed()["reconciliation"]
        self.assertEqual(got["turns_by_history_outcome"], {"limit": 6})
        self.assertEqual(got["history_read"]["item_bytes"], 0)
        self.assertFalse(any("SELECT item_json FROM" in sql for sql in queries))
        self.assertEqual(sum("typeof(item_json)" in sql for sql in queries), 6)

    def test_unavailable_stale_mismatched_and_bounded_secondary_projection(self):
        rows = result_turn(1, 10, final=LINK)
        p = self.native_fixture([(rows, {1: mcp_item()}, LINK)])
        updates = [
            ("DELETE FROM thread_history_projection_state", "missing_projection"),
            ("UPDATE thread_history_projection_state SET next_rollout_ordinal=2", "stale"),
            ("UPDATE thread_history_projection_state SET next_rollout_byte_offset=0", "stale"),
            ("UPDATE thread_turns SET completed_at=completed_at+1", "turn_mismatch"),
            ("UPDATE thread_turns SET root_turn_id=thread_id", "turn_mismatch"),
            ("UPDATE thread_turns SET rollout_byte_offset=1", "turn_mismatch"),
            ("UPDATE thread_turns SET turn_id='foreign'", "missing_turn"),
            ("UPDATE thread_items SET item_json='invalid'", "malformed"),
            ("UPDATE thread_items SET item_type='wrong' WHERE item_type='agentMessage'", "item_mismatch"),
            ("UPDATE thread_items SET item_json=replace(item_json,'https://','http://') WHERE item_type='agentMessage'",
             "first_final_links_mismatch"),
            ("UPDATE thread_items SET completed_at_ms=started_at_ms+9000 WHERE item_type='agentMessage'",
             "first_final_mismatch"),
            ("DELETE FROM thread_items WHERE item_type='agentMessage'", "first_final_unknown"),
            ("DROP TABLE thread_items", "unsupported_schema"),
        ]
        original = p.read_bytes()
        for sql, reason in updates:
            with self.subTest(expected=reason, sql=sql):
                p.write_bytes(original)
                with closing(sqlite3.connect(p)) as db, db:
                    db.execute(sql)
                got = self.observed()
                self.assertEqual(got["coverage"]["completed_user_turns"], 1)
                self.assertEqual(got["reconciliation"]["turns_by_history_outcome"], {reason: 1})
                self.assertEqual(got["reconciliation"]["linked_turns"], 0)
        p.write_bytes(original)
        with patch("codex_plus.report_history.MAX_ITEM_BYTES", 8):
            self.assertEqual(self.observed()["reconciliation"]["turns_by_history_outcome"], {"limit": 1})
        with open_history(self.home, MIB) as reader:
            self.assertTrue(reader.db.in_transaction)
            self.assertEqual(reader.db.execute("PRAGMA query_only").fetchone(), (1,))
            with self.assertRaises(sqlite3.OperationalError):
                reader.db.execute("DELETE FROM thread_turns")
        p.unlink()
        self.assertEqual(self.observed()["reconciliation"]["turns_by_history_outcome"], {"missing": 1})

    def test_post_cutoff_roots_do_not_take_limited_thread_slots(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("ALTER TABLE threads ADD COLUMN created_at INTEGER")
            db.execute("ALTER TABLE threads ADD COLUMN created_at_ms INTEGER")
        for n, creation in ((1, START), (2, STOP)):
            ident = turn_id(n)
            path = self.home / f"{ident}.jsonl"
            rows = result_turn(n, 10)
            rows[0]["payload"]["thread_id"] = ident
            path.write_bytes(encode(rows))
            ms = int(creation.timestamp()*1000)
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?)",
                           (ident, str(path), "codex-tui", None, ms//1000, ms//1000, ms))
        got = audit(self.home, START, STOP, self.policies, origins=["codex-tui"], thread_budget=1)
        self.assertEqual(got["coverage"]["thread_limit_hit"], 0)
        self.assertEqual(got["coverage"]["completed_user_turns"], 1)

    def test_bounded_audit_tracks_typed_policy_first_delivery_and_prior_reference(self):
        records = result_turn(1, -15, guidance=PREVIOUS, final=LINK, tools=publication(turn_id(1), -12))
        records.extend(result_turn(2, 10, final=LINK))
        records.extend(result_turn(3, 20, prompt="Give me a proper HTML report.",
                                   guidance=f"<INSTRUCTIONS>\n{CURRENT}\n</INSTRUCTIONS>\nproject",
                                   final="[Workspace file](/tmp/fixture.html)", tools=publication(turn_id(3), 23)))
        # A second final does not retroactively replace the first delivery.
        records.insert(-1, final_answer(turn_id(3), LINK, 26))
        records.append(event("compacted", {}, 29))
        records.extend(result_turn(4, 30, prompt=f"Quoted example only:\n{CURRENT}"))
        records.extend(result_turn(5, 40, guidance="## Browser report preference\n\nUnregistered text."))
        self.add_thread(ROOT, records)
        self.add_thread(turn_id(100), records, origin="fixture-origin")
        self.add_thread(turn_id(101), records, spawned=True)

        observed = audit(self.home, START, STOP, self.policies, origins=["codex-tui"])
        self.assertEqual(observed["coverage"]["completed_user_turns"], 4)
        self.assertEqual(observed["coverage"]["threads_read"], 1)
        self.assertEqual(observed["coverage"]["multiple_final_messages"], 1)
        self.assertEqual(observed["turns_by_exposure"],
                         {"direct:current": 1, "earlier_without_logged_reset:previous": 1, "unknown": 2})
        self.assertEqual(observed["turns_by_delivery"], {"earlier_reference": 1, "local_html": 1,
                                                        "verified_receipt_without_link": 1,
                                                        "no_report_delivery_observed": 2})
        explicit = next(row for row in observed["cells"] if row["exposure"] == "direct:current")
        self.assertEqual(explicit["request_cues"], ["report_format_phrase"])
        self.assertTrue(explicit["earlier_verified_delivery"])
        visible = json.dumps(observed)
        for private in (ROOT, URL, REPORT_ID, "Give me", str(self.home)):
            self.assertNotIn(private, visible)

    def test_filters_foreign_tool_turns_excludes_unfinished_and_does_not_use_terminal_fallback(self):
        records = result_turn(100, -4, guidance=PREVIOUS)
        records.extend(result_turn(1, 10, guidance=CURRENT, final=LINK,
                                   tools=publication(turn_id(1), 13, output_turn=turn_id(99))))
        nested_start = started(ROOT, turn_id(98), 13)
        nested_start["payload"]["root_turn_id"] = turn_id(1)
        records.insert(-4, nested_start)
        records.extend([started(ROOT, turn_id(2), 20), user_text(turn_id(2), when=21),
                        completed(turn_id(2), when=28, fallback=LINK)])
        records.extend(result_turn(3, 293, final=LINK))
        self.add_thread(ROOT, records, origin="fixture-origin")
        observed = audit(self.home, START, STOP, self.policies, origins=["fixture-origin"], threads=[ROOT])
        self.assertEqual(observed["coverage"]["completed_user_turns"], 2)
        self.assertEqual(observed["coverage"]["excluded_started_before_window"], 1)
        self.assertEqual(observed["coverage"]["excluded_non_root"], 1)
        self.assertEqual(observed["coverage"]["unfinished"], 1)
        self.assertEqual(observed["turns_by_delivery"]["unresolved_report_link"], 1)
        self.assertEqual(observed["turns_by_delivery"]["first_final_unknown"], 1)
        self.assertNotIn("verified_created", observed["turns_by_delivery"])

    def test_source_gap_invalidates_continuity_and_byte_cutoff_is_visible(self):
        records = (encode(result_turn(1, 10, guidance=CURRENT)) + b"unreadable native record\n" +
                   encode(result_turn(2, 20)))
        projection = Projection(START, STOP, self.policies)
        used, limited = scan_thread(BytesIO(records), len(records), MIB, projection)
        self.assertEqual((used, limited), (len(records), False))
        self.assertEqual(projection.result()["turns_by_exposure"], {"direct:current": 1, "unknown": 1})
        self.assertEqual(projection.coverage["source_gaps"], 1)
        projection = Projection(START, STOP, self.policies)
        used, limited = scan_thread(BytesIO(records), len(records), len(records) - 1, projection)
        self.assertEqual((used, limited), (len(records) - 1, True))
        self.assertEqual(projection.coverage["completed_user_turns"], 1)

    def test_selected_roots_and_budgets_are_visible(self):
        self.add_thread(ROOT, result_turn(1, 10))
        observed = audit(self.home, START, STOP, self.policies, origins=["codex-tui"],
                         threads=[ROOT, turn_id(100)], byte_budget=64)
        self.assertEqual(observed["coverage"]["selected_threads_not_returned_by_index"], 1)
        self.assertEqual(observed["coverage"]["byte_limit_hit"], 1)
        self.assertEqual(observed["cells"], [])


if __name__ == "__main__":
    unittest.main()
