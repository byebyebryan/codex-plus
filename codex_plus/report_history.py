"""Bounded read-only reconciliation of native items for rollout-selected turns."""
from __future__ import annotations

from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field
import json
import math
import re
import sqlite3
import stat

from .report_delivery import classify_link, conflicting_receipts, readable_links, verified_receipt, web_parts
from .report_audit_source import _connect, _is_final_answer


MIB = 1024 * 1024
MAX_ITEM_BYTES = 4 * MIB
MAX_TURN_ITEMS = 4096
MAX_WINDOW_ITEMS = 100_000
MAX_WINDOW_TURNS = 4096
MAX_WINDOW_BYTES = 128 * MIB
TYPES = {
    "thread_turns": {
        "TEXT": "thread_id turn_id root_turn_id status error_json",
        "INTEGER": "started_at completed_at rollout_ordinal rollout_end_ordinal rollout_byte_offset rollout_end_byte_offset",
    },
    "thread_items": {
        "TEXT": "thread_id turn_id item_id item_type item_json",
        "INTEGER": "rollout_ordinal updated_at_ordinal created_at_ms started_at_ms completed_at_ms",
    },
    "thread_history_projection_state": {
        "TEXT": "thread_id", "INTEGER": "next_rollout_byte_offset next_rollout_ordinal",
    },
}
KEYS = {
    "thread_turns": ["thread_id", "turn_id"],
    "thread_items": ["thread_id", "turn_id", "item_id"],
    "thread_history_projection_state": ["thread_id"],
}
BARE = r"[A-Za-z0-9_./:+-]+"
ARG = rf"(?:{BARE}|'[^'\\\r\n]*')"
PUBLISH_LINE = re.compile(
    rf"rtk proxy codex-plus-report --json publish --source ({ARG}) --title ({ARG}) "
    rf"--project ({ARG}) --check-delivery > ({ARG})"
)
READ_LINE = re.compile(rf"rtk cat ({ARG})")


def literal(word):
    return word[1:-1] if word.startswith("'") else word


def shell_readback_command(item):
    actions = item.get("commandActions")
    if not isinstance(actions, list) or len(actions) != 1 or not isinstance(actions[0], dict):
        return False
    action = actions[0]
    body = action.get("command")
    if (action.get("type") != "unknown" or not isinstance(body, str) or len(body) > 8192
            or item.get("command") != '/usr/bin/zsh -lc "' + body + '"'
            or any(c in body for c in ('$', '`', '\\', '"', '!'))
            or any(ord(c) < 32 and c != '\n' for c in body)):
        return False
    lines = body.split("\n")
    if len(lines) != 2:
        return False
    call, read = PUBLISH_LINE.fullmatch(lines[0]), READ_LINE.fullmatch(lines[1])
    if not call or not read:
        return False
    source, title, project, output = map(literal, call.groups())
    return (source.startswith("/") and bool(title) and not title.startswith("-")
            and bool(project) and not project.startswith("-")
            and bool(output) and not output.startswith("-") and output == literal(read[1])
            and isinstance(item.get("cwd"), str) and item["cwd"].startswith("/"))


class InvalidEvidence(ValueError):
    """A private input failed a check; only the controlled reason is emitted."""


def strict_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise InvalidEvidence("malformed")
    return value


def reject_nonfinite(_):
    raise InvalidEvidence("malformed")


def decode(raw):
    try:
        value = json.loads(raw, object_pairs_hook=strict_object, parse_constant=reject_nonfinite)
    except (TypeError, ValueError, RecursionError):
        raise InvalidEvidence("malformed") from None
    if not isinstance(value, dict):
        raise InvalidEvidence("malformed")
    return value


def valid_schema(db):
    for table, required in TYPES.items():
        if db.execute("SELECT type FROM sqlite_schema WHERE name=?", (table,)).fetchone() != ("table",):
            return False
        columns = db.execute(f"PRAGMA table_info({table})").fetchall()
        types = {r[1]: r[2].upper() for r in columns}
        key = [r[1] for r in sorted(columns, key=lambda r: r[5]) if r[5]]
        if key != KEYS[table] or any(types.get(name) != kind for kind, names in required.items()
                                     for name in names.split()):
            return False
    return True


@dataclass
class NativeEvidence:
    outcome: str
    receipts: dict = field(default_factory=dict)
    issues: set = field(default_factory=set)
    held: set = field(default_factory=set)


@contextmanager
def open_history(home, byte_budget):
    reader = NativeHistory(min(byte_budget, MAX_WINDOW_BYTES))
    path = home / "thread_history_1.sqlite"
    with ExitStack() as stack:
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise InvalidEvidence("unavailable")
            reader.db = stack.enter_context(closing(_connect(path)))
            # Also cap SQLite-side materialization of oversized individual values.
            reader.db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 8 * MIB)
            reader.db.execute("BEGIN")
            reader.db.set_progress_handler(reader.check_work, 1000)
            reader.state = "ready" if valid_schema(reader.db) else "unsupported_schema"
        except FileNotFoundError:
            reader.state = "missing"
        except (OSError, ValueError, sqlite3.Error):
            reader.state = "unavailable"
        yield reader


class NativeHistory:
    def __init__(self, budget):
        self.db = None
        self.state = "unavailable"
        self.byte_budget = self.bytes_left = budget
        self.items_left = MAX_WINDOW_ITEMS
        self.turns_left = MAX_WINDOW_TURNS
        self.work_left = 30_000  # 30 million VM instructions across the snapshot.

    def coverage(self):
        return {"item_bytes": self.byte_budget - self.bytes_left, "item_byte_limit": self.byte_budget,
                "items": MAX_WINDOW_ITEMS - self.items_left, "item_limit": MAX_WINDOW_ITEMS,
                "turns": MAX_WINDOW_TURNS - self.turns_left, "turn_limit": MAX_WINDOW_TURNS}

    def check_work(self):
        self.work_left -= 1
        return self.work_left < 0

    def turn(self, thread_id, turn, end, end_position, rollout_size, links):
        if self.state != "ready":
            return NativeEvidence(self.state)
        if not turn.thread_matches:
            return NativeEvidence("thread_identity_unknown")
        if self.turns_left <= 0 or self.items_left <= 0 or self.bytes_left <= 0 or self.work_left < 0:
            return NativeEvidence("limit")
        self.turns_left -= 1
        try:
            self.check_turn(thread_id, turn, end, end_position, rollout_size)
            if turn.first_final is None or turn.final_instant is None or turn.final_gap:
                raise InvalidEvidence("first_final_unknown")
            if not turn.started <= turn.final_instant <= end:
                raise InvalidEvidence("first_final_mismatch")
            return self.items(thread_id, turn, end_position[0], links)
        except InvalidEvidence as exc:
            return NativeEvidence(str(exc))
        except sqlite3.DataError:
            return NativeEvidence("limit")
        except sqlite3.Error:
            return NativeEvidence("limit" if self.work_left < 0 else "unavailable")

    def check_turn(self, thread_id, turn, end, end_position, rollout_size):
        watermark = self.db.execute(
            "SELECT next_rollout_ordinal,next_rollout_byte_offset FROM thread_history_projection_state "
            "WHERE thread_id=?", (thread_id,)).fetchone()
        if not watermark:
            raise InvalidEvidence("missing_projection")
        if any(type(n) is not int or n < 0 for n in watermark):
            raise InvalidEvidence("malformed")
        end_ord, end_byte = end_position
        if watermark[0] <= end_ord or not end_byte <= watermark[1] <= rollout_size:
            raise InvalidEvidence("stale")
        row = self.db.execute(
            "SELECT root_turn_id,status,error_json,started_at,completed_at,rollout_ordinal,rollout_byte_offset,"
            "rollout_end_ordinal,rollout_end_byte_offset FROM thread_turns WHERE thread_id=? AND turn_id=?",
            (thread_id, turn.identity)).fetchone()
        if not row:
            raise InvalidEvidence("missing_turn")
        expected = (turn.identity, "completed", None, math.floor(turn.started.timestamp()),
                    math.floor(end.timestamp()), *turn.start_position, end_ord, end_byte)
        if row != expected:
            raise InvalidEvidence("turn_mismatch")

    def items(self, thread_id, turn, end_ord, links):
        first_final = None
        candidates = []
        previous = turn.start_position[0] - 1
        query = (
            "SELECT rollout_ordinal,updated_at_ordinal,item_id,item_type,created_at_ms,started_at_ms,"
            "completed_at_ms,length(CAST(item_json AS BLOB)),typeof(item_json) "
            "FROM thread_items WHERE thread_id=? AND turn_id=? ORDER BY rollout_ordinal LIMIT ?"
        )
        with closing(self.db.execute(query, (thread_id, turn.identity, MAX_TURN_ITEMS + 1))) as rows:
            for index, (ordinal, updated, identity, kind, created, started, completed, size, storage) in enumerate(rows):
                if index == MAX_TURN_ITEMS or self.items_left <= 0:
                    raise InvalidEvidence("limit")
                self.items_left -= 1
                if storage != "text" or type(size) is not int:
                    raise InvalidEvidence("malformed")
                if size > min(MAX_ITEM_BYTES, self.bytes_left):
                    raise InvalidEvidence("limit")
                # The metadata and point lookup share one immutable read snapshot.
                # Gate the actual payload fetch against the remaining window bytes.
                self.bytes_left -= size
                raw = self.db.execute("SELECT item_json FROM thread_items WHERE thread_id=? AND turn_id=? AND item_id=?",
                                      (thread_id, turn.identity, identity)).fetchone()
                if not raw:
                    raise InvalidEvidence("item_mismatch")
                item = decode(raw[0])
                if (type(ordinal) is not int or type(updated) is not int or not previous < ordinal <= updated <= end_ord
                        or not isinstance(identity, str) or not identity or not isinstance(kind, str)
                        or item.get("type") != kind or item.get("id") != identity):
                    raise InvalidEvidence("item_mismatch")
                previous = ordinal
                if kind == "agentMessage":
                    if first_final is None and _is_final_answer(item):
                        if not isinstance(item.get("text"), str):
                            raise InvalidEvidence("malformed")
                        first_final = (ordinal, updated, created, started, completed, item["text"])
                elif kind == "mcpToolCall" and (item.get("server"), item.get("tool")) == ("html_report", "report_publish"):
                    candidates.append(("native_mcp", ordinal, updated, created, started, completed, item))
                elif kind == "commandExecution" and shell_readback_command(item):
                    candidates.append(("shell_output", ordinal, updated, created, started, completed, item))

        if not first_final:
            raise InvalidEvidence("first_final_unknown")
        ordinal, updated, created, started, completed, text = first_final
        first_ms = math.floor(turn.final_instant.timestamp() * 1000)
        turn_ms = math.floor(turn.started.timestamp() * 1000)
        if (not ordered_times(turn_ms, created, started, completed, first_ms)
                or updated > turn.final_ordinal):
            raise InvalidEvidence("first_final_mismatch")
        native_links = list(readable_links(text))
        native_hrefs = {href for _, href in native_links}
        hrefs = {href for _, href in links}
        # Native text can omit unrelated citations and inline attachments.
        # Require identical report-relevant hrefs and separately check every
        # accepted publisher URL even if its configured path is unusual.
        relevant = {href for label, href in links + native_links if classify_link(label, href)}
        if (native_hrefs & relevant) != (hrefs & relevant):
            raise InvalidEvidence("first_final_links_mismatch")
        result = NativeEvidence("aligned")
        seen_snapshots = set()
        for source, order, update, creation, start, completion, item in candidates:
            if not ordered_times(turn_ms, creation, start, completion):
                result.issues.add("incomplete_native_timing")
            elif order >= ordinal or update >= ordinal or completion > started:
                result.issues.add("late_native_publish")
            elif receipt := native_receipt(source, item):
                if (receipt.urls & native_hrefs) != (receipt.urls & hrefs):
                    raise InvalidEvidence("first_final_links_mismatch")
                if source == "shell_output" and not receipt.urls & hrefs:
                    result.issues.add("shell_output_without_matching_link")
                else:
                    if receipt.snapshot in seen_snapshots:
                        result.issues.add("repeated_native_publication")
                    seen_snapshots.add(receipt.snapshot)
                    result.receipts.setdefault(receipt, set()).add(source)
            else:
                result.issues.add("unverified_native_publish")
        conflicts = conflicting_receipts(result.receipts)
        if conflicts:
            result.issues.add("conflicting_native_receipts")
            result.held.update(conflicts)
        for receipt in result.held:
            result.receipts.pop(receipt, None)
        return result


def ordered_times(*times):
    return all(type(t) is int for t in times) and all(a <= b for a, b in zip(times, times[1:]))


def native_receipt(source, item):
    if item.get("status") != "completed" or item.get("error") is not None:
        return None
    if source == "native_mcp":
        result = item.get("result")
        if not isinstance(result, dict) or result.get("isError", False) is not False:
            return None
        value = result.get("structuredContent")
    else:
        if type(item.get("exitCode")) is not int or item["exitCode"] != 0:
            return None
        try:
            value = decode(item.get("aggregatedOutput"))
        except InvalidEvidence:
            return None
    receipt = verified_receipt(value)
    if receipt and receipt.report_id in web_parts(receipt.url).path.split("/"):
        return receipt
    return None
