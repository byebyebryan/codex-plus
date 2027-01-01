"""Read-only browser report evidence from a selected native-history window."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat

from .report_delivery import (
    conflicting_receipts, conflicting_sources, is_publish_call, link_delivery, readable_links, rollout_receipts,
)
from .context import resolve
from .report_history import NativeHistory, open_history
from .report_audit_source import (
    _aligned_content, _connect, _final_text, _home_and_database, _is_final_answer, _iso, _parse_time,
    _record_turn_id, _row_path, _uuid,
)


MIB = 1024 * 1024
MAX_RECORD = 4 * MIB
MAX_TURN_TOOLS = 8 * MIB
POLICY_HEADING = "## Browser report preference"
SECTION_END = re.compile(r"^#{1,2}\s|^--- project-doc ---$|^</?INSTRUCTIONS>")
REPORT_PHRASE = re.compile(r"\b(?:proper|html|browser)\s+(?:html\s+)?reports?\b", re.I)
PREVIEW_PHRASE = re.compile(r"\bbrowser\s+preview\b", re.I)
LOCAL_PHRASE = re.compile(r"\b(?:local[- ]only|do not publish|don't publish|keep (?:it|this) local)\b", re.I)
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
OUTPUT_TYPES = {"function_call_output", "custom_tool_call_output"}
CALL_TYPES = {"function_call", "custom_tool_call"}
RESET_EVENTS = {"context_compacted", "session_resumed", "thread_resumed"}
NON_MESSAGE_HEAD = re.compile(
    rb'^\s*\{\s*"timestamp"\s*:\s*"[^"]+"\s*,\s*"type"\s*:\s*"response_item"\s*,\s*'
    rb'"payload"\s*:\s*\{\s*"type"\s*:\s*"(?:\w+_call(?:_output)?|reasoning)"',
)


def policy_digests(text):
    """Hash exact preference sections, excluding surrounding native/project wrappers."""
    sections = set()
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line != POLICY_HEADING:
            continue
        end = next((i for i in range(index + 1, len(lines)) if SECTION_END.match(lines[i])), len(lines))
        section = "\n".join(lines[index:end]).rstrip("\n \t")
        sections.add(hashlib.sha256(section.encode("utf-8")).hexdigest())
    return sections


def load_policies(specs):
    versions = {}
    for spec in specs:
        label, sep, filename = spec.partition("=")
        if not sep or not LABEL.fullmatch(label) or label in versions.values() or label == "unknown":
            raise ValueError("each --policy needs a unique revision label and a file")
        with Path(filename).expanduser().open("rb") as stream:
            source = stream.read(MAX_RECORD + 1)
        if len(source) > MAX_RECORD:
            raise ValueError("policy reference exceeds the supported size")
        sections = policy_digests(source.decode())
        if len(sections) != 1 or sections & versions.keys():
            raise ValueError("each --policy must identify one distinct browser report preference section")
        versions[sections.pop()] = label
    return versions


def candidate_rows(database, start, stop, origins, threads, limit):
    origin_filter = ",".join("?" for _ in origins)
    thread_filter = ",".join("?" for _ in threads)
    query = (
        "SELECT t.id, t.rollout_path FROM threads AS t "
        f"WHERE t.originator IN ({origin_filter}) AND t.updated_at >= ? "
        "AND COALESCE(t.attached_thread_parent_id, '') = '' "
        "AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges AS e WHERE e.child_thread_id=t.id) "
    )
    if threads:
        query += f"AND t.id IN ({thread_filter}) "
    with closing(_connect(database)) as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
        params = [*origins, math.floor(start.timestamp()), *threads]
        if "created_at" in columns:
            created = "t.created_at * 1000"
            if "created_at_ms" in columns:
                created = f"COALESCE(t.created_at_ms, {created})"
            query += f"AND {created} < ? "
            params.append(math.ceil(stop.timestamp() * 1000))
        query += "ORDER BY t.updated_at DESC, t.id ASC LIMIT ?"
        return db.execute(query, (*params, limit)).fetchall()


@dataclass
class ResultTurn:
    identity: str
    started: datetime
    eligible: bool
    human_led: bool
    exposure: str | None
    thread_matches: bool = False
    start_position: tuple = ()
    final_instant: datetime | None = None
    final_ordinal: int | None = None
    direct: set = field(default_factory=set)
    has_user_text: bool = False
    cues: set = field(default_factory=set)
    first_final: str | None = None
    final_count: int = 0
    final_gap: bool = False
    tool_gap: bool = False
    items: list = field(default_factory=list)
    call_ids: set = field(default_factory=set)
    other_calls: set = field(default_factory=set)
    item_bytes: int = 0


@dataclass
class Projection:
    start: datetime
    stop: datetime
    policies: dict
    coverage: Counter = field(default_factory=Counter)
    cells: Counter = field(default_factory=Counter)
    history: NativeHistory | None = None
    outcomes: Counter = field(default_factory=Counter)
    issues: Counter = field(default_factory=Counter)
    sources: Counter = field(default_factory=Counter)
    snapshots: set = field(default_factory=set)
    linked_turns: int = 0

    def observe(self, turn, statuses, had_earlier_report):
        if len(turn.direct) == 1 and turn.exposure in turn.direct and turn.exposure is not None:
            exposure = f"direct:{turn.exposure}"
        elif not turn.direct and turn.exposure is not None:
            exposure = f"earlier_without_logged_reset:{turn.exposure}"
        else:
            exposure = "unknown"
        cues = tuple(sorted(turn.cues)) or ("no_observed_cue",)
        self.cells[(exposure, cues, had_earlier_report, tuple(sorted(statuses)))] += 1

    def result(self):
        exposure_totals = Counter()
        delivery_totals = Counter()
        for (exposure, _, _, statuses), count in self.cells.items():
            exposure_totals[exposure] += count
            for status in statuses:
                delivery_totals[status] += count
        return {
            "schema": 2,
            "reconciliation": {
                "history_state": self.history.state if self.history else "unavailable",
                "history_read": self.history.coverage() if self.history else {},
                "typed_receipt_window": "eligible_completed_user_turns_in_window",
                "turns_by_history_outcome": dict(self.outcomes),
                "turns_by_issue": dict(self.issues),
                "turns_by_evidence_source": dict(self.sources),
                "linked_turns": self.linked_turns,
                "distinct_linked_snapshots": len(self.snapshots),
            },
            "window": {"start": _iso(self.start), "stop": _iso(self.stop)},
            "coverage": dict(self.coverage),
            "turns_by_exposure": dict(exposure_totals),
            "turns_by_delivery": dict(delivery_totals),
            "cells": [
                {"exposure": exposure, "request_cues": list(cues), "earlier_verified_delivery": earlier,
                 "delivery": list(delivery), "turns": count}
                for (exposure, cues, earlier, delivery), count in sorted(self.cells.items())
            ],
        }


class ThreadProjection:
    def __init__(self, audit, thread_id, rollout_size):
        self.audit = audit
        self.thread_id = thread_id
        self.rollout_size = rollout_size
        self.session_id = None
        self.coverage = audit.coverage
        self.active = None
        self.policy = None
        self.earlier_urls = {}
        self.earlier_delivery = False
        self.seen = set()

    def reset_policy(self):
        self.policy = None
        if self.active and not self.active.final_count:
            self.active.exposure = None
            self.active.direct.clear()

    def gap(self, *, possible_message):
        self.coverage["source_gaps"] += 1
        if self.active and not self.active.final_count:
            self.active.tool_gap = True
            if possible_message:
                self.active.final_gap = True
        if possible_message:
            self.reset_policy()

    def abandon(self):
        if self.active and self.active.eligible:
            self.coverage["unfinished"] += 1
        self.active = None

    def exclude_foreign(self, started):
        self.active = None
        self.reset_policy()
        if started >= self.audit.start:
            self.coverage["excluded_foreign_thread"] += 1

    def session_meta(self, payload):
        identity = payload.get("id")
        if identity is not None:
            self.session_id = identity
            if self.active and self.thread_id is not None and identity != self.thread_id:
                self.exclude_foreign(self.active.started)
        elif self.session_id == self.thread_id:
            self.session_id = None
            if self.active:
                self.active.thread_matches = False
        self.reset_policy()

    def typed_message(self, payload, turn):
        blocks = _aligned_content(payload)
        if blocks is None:
            if _record_turn_id(payload) is not None:
                self.reset_policy()
            return
        instructions = [item for kind, item in blocks if kind == "agents_md.instructions"]
        if instructions:
            sections = set()
            for item in instructions:
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    sections.update(policy_digests(item["text"]))
            self.policy = self.audit.policies.get(next(iter(sections))) if len(sections) == 1 else None
            if turn and not turn.final_count:
                turn.direct.add(self.policy)
                turn.exposure = self.policy
        if not turn or turn.final_count or payload.get("role") != "user":
            return
        for kind, item in blocks:
            if kind != "user.text" or not isinstance(item, dict) or not isinstance(item.get("text"), str):
                continue
            source = item["text"]
            turn.has_user_text |= bool(source.strip())
            if REPORT_PHRASE.search(source):
                turn.cues.add("report_format_phrase")
            if PREVIEW_PHRASE.search(source):
                turn.cues.add("browser_preview_phrase")
            if LOCAL_PHRASE.search(source):
                turn.cues.add("local_only_phrase")

    def response(self, payload, size, could_be_receipt, instant, ordinal):
        identity = _record_turn_id(payload)
        turn = self.active if self.active and self.active.identity == identity else None
        kind = payload.get("type")
        if not isinstance(kind, str):
            self.gap(possible_message=True)
            return
        if kind == "message":
            role = payload.get("role")
            if role in ("user", "developer") and turn:
                self.typed_message(payload, turn)
            if role == "assistant" and _is_final_answer(payload) and turn:
                if not turn.final_count:
                    turn.first_final = _final_text(payload)
                    turn.final_instant = instant
                    turn.final_ordinal = ordinal
                turn.final_count += 1
            return
        if not turn or turn.final_count:
            return
        call_id = payload.get("call_id")
        if not isinstance(call_id, str) or not call_id:
            return
        if kind in CALL_TYPES:
            if not isinstance(payload.get("name"), str):
                turn.tool_gap = True
                return
            if not is_publish_call(payload):
                turn.other_calls.add(call_id)
                return
            turn.call_ids.add(call_id)
        elif kind not in OUTPUT_TYPES or (call_id not in turn.call_ids and not could_be_receipt):
            return
        if turn.item_bytes + size > MAX_TURN_TOOLS:
            turn.tool_gap = True
            return
        turn.items.append(payload)
        turn.item_bytes += size

    def event(self, payload, instant, ordinal, start_byte, end_byte):
        kind = payload.get("type")
        if not isinstance(kind, str):
            self.gap(possible_message=True)
            return
        if kind in RESET_EVENTS:
            self.reset_policy()
            return
        identity = _uuid(payload.get("turn_id"))
        if kind == "task_started":
            root = _uuid(payload.get("root_turn_id"))
            if identity is None or instant is None:
                self.gap(possible_message=True)
                return
            if root is None:
                self.coverage["unattributed_task_starts"] += 1
                self.reset_policy()
                return
            if root != identity:
                if self.audit.start <= instant:
                    self.coverage["excluded_non_root"] += 1
                return
            if self.active:
                self.abandon()
                self.reset_policy()
            known_thread_ids = [value for value in (self.session_id, payload.get("thread_id")) if value is not None]
            if self.thread_id is not None and any(value != self.thread_id for value in known_thread_ids):
                self.exclude_foreign(instant)
                return
            if identity in self.seen:
                if self.audit.start <= instant:
                    self.coverage["replayed_turns"] += 1
                self.reset_policy()
                return
            self.seen.add(identity)
            attribution = payload.get("turn_attribution")
            trigger = attribution.get("turn_trigger") if isinstance(attribution, dict) else None
            in_window = self.audit.start <= instant
            human_led = trigger == "user"
            if in_window and not human_led:
                self.coverage["excluded_non_user"] += 1
            self.active = ResultTurn(identity, instant, in_window and human_led, human_led, self.policy,
                                     thread_matches=bool(known_thread_ids) and all(
                                         value == self.thread_id for value in known_thread_ids),
                                     start_position=(ordinal, start_byte))
            return
        turn = self.active
        if not turn or identity != turn.identity:
            return
        if kind in ("turn_aborted", "turn_error"):
            self.abandon()
            self.reset_policy()
        elif kind == "task_complete":
            if identity != _uuid(payload.get("root_turn_id")) or instant is None or instant < turn.started:
                self.gap(possible_message=True)
                self.abandon()
            else:
                self.complete(turn, instant, (ordinal, end_byte))
                self.active = None

    def complete(self, turn, instant, end_position):
        has_final = turn.first_final is not None and not turn.final_gap
        collisions = turn.call_ids & turn.other_calls
        items = [item for item in turn.items if item.get("call_id") not in collisions]
        issues, rollout = rollout_receipts(items)
        current = {receipt: {"rollout"} for receipt in rollout}
        links = list(readable_links(turn.first_final)) if has_final else []
        eligible = turn.eligible and turn.has_user_text
        if turn.started < self.audit.start <= instant and turn.human_led and turn.has_user_text:
            self.coverage["excluded_started_before_window"] += 1
        if turn.eligible and not turn.has_user_text:
            self.coverage["excluded_missing_typed_user_text"] += 1
        held = set()
        if eligible and self.audit.history:
            native = self.audit.history.turn(self.thread_id, turn, instant, end_position, self.rollout_size, links)
            self.audit.outcomes[native.outcome] += 1
            self.audit.issues.update(native.issues)
            for receipt, sources in native.receipts.items():
                current.setdefault(receipt, set()).update(sources)
            held = conflicting_receipts(current.keys() | native.held) | native.held
            held.update(conflicting_sources(rollout, native.receipts))
            if held:
                issues.add("conflicting_publish_evidence")
                for receipt in held:
                    current.pop(receipt, None)
            if "publish_evidence_unknown" in issues and native.receipts.keys() & current.keys():
                self.audit.issues["rollout_publish_evidence_unknown"] += 1
                issues.discard("publish_evidence_unknown")
            if native.issues - {"repeated_native_publication"}:
                issues.add("publish_evidence_unknown")

        held_urls = {url for receipt in held for url in receipt.urls}
        earlier = {url: digest for url, (time, digest) in self.earlier_urls.items()
                   if time <= turn.started and url not in held_urls}
        delivery, backed = link_delivery(links, current, earlier)
        statuses = delivery | issues
        if eligible:
            self.coverage["completed_user_turns"] += 1
            if not has_final:
                statuses.discard("verified_receipt_without_link")
                statuses.add("first_final_unknown")
            if turn.final_count > 1:
                self.coverage["multiple_final_messages"] += 1
            if turn.tool_gap or collisions:
                statuses.add("publish_evidence_unknown")
            if "conflicting_publish_evidence" in issues:
                self.audit.issues["conflicting_publish_evidence"] += 1
            if backed:
                self.audit.linked_turns += 1
                sources = set()
                current_links = set()
                for receipt, origins in current.items():
                    if receipt.urls & backed:
                        self.audit.snapshots.add(receipt.report_id)
                        current_links.update(receipt.urls & backed)
                        sources.update(origins)
                        if {"rollout", "native_mcp"} <= origins:
                            sources.add("rollout_native_mcp_overlap")
                if backed - current_links:
                    sources.add("earlier_same_thread")
                    self.audit.snapshots.update(earlier[url] for url in backed - current_links)
                self.audit.sources.update(sources)
            self.audit.observe(turn, statuses or {"no_report_delivery_observed"}, self.earlier_delivery)
        for receipt in current:
            for url in receipt.urls:
                self.earlier_urls.setdefault(url, (instant, receipt.report_id))
        if turn.human_led and turn.has_user_text:
            self.earlier_delivery |= bool(delivery & {"verified_created", "verified_reused"})


def scan_thread(stream, size, budget, projection, thread_id=None):
    seen = ThreadProjection(projection, thread_id, size)
    ordinal = -1
    ceiling = min(size, budget)
    while stream.tell() < ceiling:
        ordinal += 1
        start_byte = stream.tell()
        line = stream.readline(min(MAX_RECORD + 1, ceiling - stream.tell()))
        if not line:
            seen.gap(possible_message=True)
            break
        if len(line) > MAX_RECORD or not line.endswith(b"\n"):
            seen.gap(possible_message=not NON_MESSAGE_HEAD.match(line))
            while not line.endswith(b"\n") and stream.tell() < ceiling:
                line = stream.readline(min(MAX_RECORD, ceiling - stream.tell()))
                if not line:
                    break
            continue
        try:
            record = json.loads(line)
        except (ValueError, RecursionError):
            seen.gap(possible_message=True)
            continue
        if (not isinstance(record, dict) or not isinstance(record.get("type"), str)
                or not isinstance(record.get("payload"), dict)):
            seen.gap(possible_message=True)
            continue
        instant = _parse_time(record.get("timestamp"))
        if instant is not None and instant >= projection.stop:
            seen.abandon()
            return stream.tell(), False
        kind, payload = record.get("type"), record["payload"]
        if kind == "event_msg":
            seen.event(payload, instant, ordinal, start_byte, stream.tell())
        elif kind == "response_item" and instant is not None:
            seen.response(payload, len(line), b"structuredContent" in line and b"report_id" in line, instant, ordinal)
        elif kind == "session_meta":
            seen.session_meta(payload)
        elif kind == "compacted":
            seen.reset_policy()
        elif instant is None:
            seen.gap(possible_message=True)
    seen.abandon()
    return stream.tell(), stream.tell() < size


def audit(home, start, stop, policies, *, origins, threads=(), byte_budget=1024 * MIB, thread_budget=32):
    if start is None or stop is None or stop <= start:
        raise ValueError("select an ordered window with offset-aware --start and --stop")
    home, db = _home_and_database(home)
    rows = candidate_rows(db, start, stop, origins, threads, thread_budget + 1)
    projection = Projection(start, stop, policies)
    coverage = projection.coverage
    coverage["thread_limit_hit"] = int(len(rows) > thread_budget)
    coverage["byte_limit_hit"] = 0
    coverage["selected_threads_not_returned_by_index"] = len(set(threads) - {row[0] for row in rows})
    with open_history(home, byte_budget) as history:
        projection.history = history
        consumed = 0
        for identity, raw_path in rows[:thread_budget]:
            if consumed >= byte_budget:
                coverage["byte_limit_hit"] = 1
                break
            try:
                if not _uuid(identity):
                    raise ValueError("invalid native identity")
                path = _row_path(home, raw_path)
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode):
                        raise ValueError("native source must be regular")
                    coverage["threads_read"] += 1
                    read, limited = scan_thread(stream, info.st_size, byte_budget - consumed, projection, identity)
                    consumed += read
                    if limited:
                        coverage["byte_limit_hit"] = 1
            except (OSError, ValueError):
                coverage["unavailable_threads"] += 1
    coverage["bytes_read"] = consumed
    return projection.result()


def configure_parser(parser):
    parser.add_argument("--home", type=Path, help="Native history home; defaults to the current Codex environment")
    parser.add_argument("--start", required=True, help="inclusive ISO 8601 window start with offset")
    parser.add_argument("--stop", required=True, help="exclusive ISO 8601 window stop with offset")
    parser.add_argument("--policy", metavar="REVISION=FILE", action="append", default=[],
                        help="local rendered guidance reference; repeat for distinct revisions")
    parser.add_argument("--originator", action="append", help="exact native root originator; default codex-tui")
    parser.add_argument("--thread", action="append", default=[], help="restrict to a native root UUID; repeatable")
    parser.add_argument("--max-mib", type=int, default=1024)
    parser.add_argument("--max-threads", type=int, default=32)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="codex-plus-diagnostics report-audit", description=__doc__)
    configure_parser(parser)
    return run(parser.parse_args(argv), parser)


def run(args, parser):
    origins = args.originator or ["codex-tui"]
    if (len(origins) > 32 or not all(LABEL.fullmatch(o) for o in origins)
            or len(args.thread) > 256 or not all(_uuid(t) for t in args.thread)):
        parser.error("provide at most 32 originators and 256 valid native root UUIDs")
    if min(args.max_mib, args.max_threads) < 1 or args.max_threads > 4096:
        parser.error("budgets must be positive and --max-threads must be at most 4096")
    try:
        result = audit(args.home or resolve().home, _parse_time(args.start), _parse_time(args.stop), load_policies(args.policy),
                       origins=origins, threads=args.thread, byte_budget=args.max_mib * MIB,
                       thread_budget=args.max_threads)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "could not read the selected audit inputs")
    print(json.dumps(result, sort_keys=True))
    return 0
