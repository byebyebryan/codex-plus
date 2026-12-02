"""Bounded native opportunity evidence for the private daily-work audit."""

from collections import Counter
from contextlib import contextmanager, closing, nullcontext
from datetime import datetime
import hashlib
import hmac
import json
import os
import re
import sqlite3
from pathlib import Path
import stat
import tempfile
from uuid import UUID

from .daily_audit_journals import _Gap, _ram_scratch
from .diagnostic_source import MAX_LINE


MAX_INDEX_BYTES = 128 * 1024 * 1024
MAX_REVIEW_BYTES = 128 * 1024
MAX_REQUEST_RECORDS = 32
MAX_ROOTS = 256
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_SCAN_BYTES = 256 * 1024 * 1024
WATCH_CALLS = {"watch_start", "watch_renew", "watch_recover", "wake_schedule"}
PEER_CALLS = {"peer_send"}
WORKER_CALLS = {"spawn_agent", "followup_task"}
CALL_COMPONENTS = ("watches", "peers", "routing")
COMPONENT_CALL_STATES = ("identified", "opaque_or_unresolved", "no_identified_call")
NATIVE_COVERAGE_KEYS = (
    "index_membership_truncated", "root_window_truncated", "roots_selected", "roots_read",
    "overall_byte_budget_reached", "unverified_root_membership", "bytes_scanned",
    "rollouts_changed_during_read", "unreadable_roots", "file_prefix_outside_budget",
    "file_shortened", "incomplete_or_oversized_lines", "malformed_records", "missing_event_time",
    "excluded_non_user_or_unattributed_starts", "duplicate_turn_boundaries",
    "unsettled_or_cross_cutoff_turns", "missing_request_or_final", "unlinked_user_or_component_calls",
    "ambiguous_or_oversized_request", "multiple_finals", "excluded_known_consumer_turns",
    "complete_human_turns", "turns_with_identified_component_call", "sampled_distinct_turns",
)


def native_id(value):
    if isinstance(value, str):
        try:
            if str(UUID(value)) == value:
                return value
        except ValueError:
            pass
    return None


def when(value):
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        stamp = datetime.fromisoformat(value)
        return stamp.timestamp() if stamp.utcoffset() is not None else None
    except (ValueError, OverflowError, OSError):
        return None


def typed_metadata(payload):
    meta = payload.get("internal_chat_message_metadata_passthrough")
    if isinstance(meta, dict):
        return meta
    nested = payload.get("meta")
    if isinstance(nested, dict):
        meta = nested.get("internal_chat_message_metadata_passthrough")
        if isinstance(meta, dict):
            return meta
    return {}


def user_text(payload):
    if payload.get("type") != "message" or payload.get("role") != "user":
        return []
    content = payload.get("content")
    kinds = typed_metadata(payload).get("content_item_kinds")
    if not isinstance(content, list) or not isinstance(kinds, list) or len(content) != len(kinds):
        return []
    return [item["text"] for kind, item in zip(kinds, content)
            if kind == "user.text" and isinstance(item, dict)
            and isinstance(item.get("text"), str) and item["text"].strip()]


def final_text(payload):
    if payload.get("type") != "message" or payload.get("role") != "assistant" or payload.get("phase") != "final_answer":
        return []
    content = payload.get("content")
    return [item["text"] for item in content if isinstance(item, dict)
            and isinstance(item.get("text"), str)] if isinstance(content, list) else []


def call_component(payload):
    if payload.get("type") != "function_call":
        return None
    name, namespace = payload.get("name"), payload.get("namespace")
    if not isinstance(name, str):
        return None
    if namespace == "collaboration" and name in WORKER_CALLS:
        return "routing"
    if name.startswith("mcp__codex_plus__"):
        name = name.removeprefix("mcp__codex_plus__")
        namespace = "mcp__codex_plus"
    if namespace == "mcp__codex_plus":
        if name in WATCH_CALLS:
            return "watches"
        if name in PEER_CALLS:
            return "peers"
    return None


def _file_signature(path, *, optional=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_mode & 0o022):
        raise ValueError("unsafe native evidence file")
    return _stat_identity(info)


def _stat_identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _index_files(path):
    return {suffix: _file_signature(Path(str(path) + suffix), optional=bool(suffix))
            for suffix in ("", "-wal", "-shm", "-journal")}


class _ChangingIndex(ValueError):
    pass


class _NativeIndex(sqlite3.Connection):
    """A frozen database connection bound to its selected native home."""

    audit_home: Path


def _copy_index(path, scratch, sources):
    for suffix in ("", "-wal"):
        signature = sources[suffix]
        if signature is None:
            continue
        source = Path(str(path) + suffix)
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if _stat_identity(os.fstat(fd)) != signature:
                raise _ChangingIndex("native index changed")
            dest = os.open(scratch / source.name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(dest, "wb") as output:
                remaining = signature[2]
                while remaining:
                    block = stream.read(min(remaining, 1024 * 1024))
                    if not block:
                        raise _ChangingIndex("native index shortened")
                    output.write(block)
                    remaining -= len(block)
            if _stat_identity(os.fstat(fd)) != signature:
                raise _ChangingIndex("native index changed")


@contextmanager
def native_index(home):
    """Expose one consistent index transaction without letting SQLite touch native files."""
    home = Path(home).absolute()
    if home.resolve(strict=True) != home:
        raise ValueError("native home must have a canonical path")
    path = home / "state_5.sqlite"
    for attempt in range(3):
        before = _index_files(path)
        if before["-journal"] or bool(before["-wal"]) != bool(before["-shm"]):
            raise ValueError("incomplete native index sidecars")
        if sum(identity[2] for identity in before.values() if identity) > MAX_INDEX_BYTES:
            raise ValueError("native index snapshot exceeds byte limit")
        try:
            ram = _ram_scratch()
        except (_Gap, OSError, ValueError) as exc:
            raise ValueError("private volatile index snapshot unavailable") from exc
        with tempfile.TemporaryDirectory(prefix="codex-plus-index-", dir=ram) as tmp:
            scratch = Path(tmp)
            try:
                _copy_index(path, scratch, before)
                if _index_files(path) != before:
                    raise _ChangingIndex("native index changed")
            except (_ChangingIndex, FileNotFoundError):
                if attempt < 2:
                    continue
                raise
            uri = (scratch / path.name).as_uri() + "?mode=ro"
            if not before["-wal"]:
                uri += "&immutable=1"
            with closing(sqlite3.connect(uri, uri=True, timeout=0.25, factory=_NativeIndex)) as db:
                db.audit_home = home
                # Retain the accepted source signature on the exact snapshot
                # connection. Callers can fingerprint it after this context
                # closes without re-statting a potentially newer live index.
                db.audit_index_signature = dict(before)
                # Bound SQLite work without charging time spent reading other
                # evidence between queries against this already frozen index.
                remaining_steps = 8000
                def progress():
                    nonlocal remaining_steps
                    remaining_steps -= 1
                    return remaining_steps <= 0
                db.set_progress_handler(progress, 5000)
                db.execute("PRAGMA query_only=ON")
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA temp_store=MEMORY")
                db.execute("BEGIN")
                if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
                    raise ValueError("invalid native index snapshot")
                tables = {row[1]: row[2] for row in db.execute("PRAGMA main.table_list")}
                if any(tables.get(name) != "table" for name in ("threads", "thread_spawn_edges")):
                    raise ValueError("native index schema unavailable")
                yield db
            return


@contextmanager
def open_source(home, raw, thread):
    path = Path(raw)
    if not native_id(thread) or not path.is_absolute() or not path.is_relative_to(home):
        raise ValueError("invalid indexed rollout path")
    parts = path.relative_to(home).parts
    if (len(parts) == 5 and parts[0] == "sessions" and
            all(re.fullmatch(pattern, part) for pattern, part in
                zip((r"[0-9]{4}", r"[0-9]{2}", r"[0-9]{2}"), parts[1:4]))):
        pass
    elif len(parts) != 2 or parts[0] != "archived_sessions":
        raise ValueError("outside native rollout directories")
    if (not re.fullmatch(r"rollout-[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}-"
                         + re.escape(thread) + r"\.jsonl", path.name)
            or path.resolve(strict=True) != path):
        raise ValueError("rollout path does not match native owner")
    signature = _file_signature(path)
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if _stat_identity(info) != signature:
            raise ValueError("native rollout changed while opening")
        yield stream, info


def _root_header(meta, thread):
    return not (not isinstance(meta, dict) or meta.get("id") != thread
            or any(meta.get(k, thread) != thread for k in ("thread_id", "session_id"))
            or meta.get("originator") != "codex-tui" or meta.get("source") not in ("cli", "vscode")
            or meta.get("thread_source") not in (None, "user")
            or any(meta.get(key) is not None for key in
                   ("parent_thread_id", "attached_thread_parent_id", "forked_from_id", "forked_from_thread_id",
                    "forked_from", "forkedFromId")))


def _header(stream, thread, byte_limit=MAX_LINE + 1):
    stream.seek(0)
    line = stream.readline(min(MAX_LINE + 1, byte_limit))
    if len(line) > MAX_LINE or not line.endswith(b"\n"):
        raise ValueError("incomplete native rollout header")
    row = json.loads(line)
    meta = row.get("payload") if isinstance(row, dict) and row.get("type") == "session_meta" else None
    if not _root_header(meta, thread):
        raise ValueError("unverified native root session header")
    return len(line), hashlib.sha256(line).hexdigest()


def _read_records(stream, first, end, coverage, *, skip_partial=False):
    stream.seek(first)
    if skip_partial:
        coverage["file_prefix_outside_budget"] += 1
        while stream.tell() < end:
            line = stream.readline(min(MAX_LINE + 1, end - stream.tell()))
            if not line:
                coverage["file_shortened"] += 1
                return
            if line.endswith(b"\n"):
                break
    while stream.tell() < end:
        position = stream.tell()
        line = stream.readline(min(MAX_LINE + 1, end - position))
        if not line:
            coverage["file_shortened"] += 1
            yield position, None, None
            break
        if not line.endswith(b"\n") or len(line) > MAX_LINE:
            coverage["incomplete_or_oversized_lines"] += 1
            while line and not line.endswith(b"\n") and stream.tell() < end:
                line = stream.readline(min(MAX_LINE + 1, end - stream.tell()))
            yield position, None, None
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
                raise ValueError("malformed native record")
        except (ValueError, RecursionError):
            coverage["malformed_records"] += 1
            yield position, None, None
            continue
        yield position, record, hashlib.sha256(line).hexdigest()


def _uncertain_axes(payload):
    # An opaque code-mode call may invoke either MCP component. Native
    # collaboration controls have their own explicit function-call namespace.
    return ({"watches", "peers"} if payload.get("type") in ("function_call", "custom_tool_call")
            and payload.get("name") in ("exec", "exec_command", "functions.exec")
            and payload.get("namespace") in (None, "functions") else set())


def _foreign(thread, payload):
    return any(source.get(key) not in (None, thread)
               for source in (payload, typed_metadata(payload))
               for key in ("thread_id", "threadId"))


def _scan_thread(stream, info, thread, start, stop, first, prefix, header_digest, coverage):
    open_turns, completed = {}, {}
    seen = set()
    for offset, row, digest in _read_records(stream, first, info.st_size, coverage, skip_partial=prefix):
        if row is None:
            open_turns.clear()
            continue
        payload = row["payload"]
        record_type = row.get("type")
        event = payload.get("type")
        if record_type == "session_meta":
            if not _root_header(payload, thread):
                raise ValueError("mixed native session identity")
            continue
        if record_type in ("event_msg", "response_item", "turn_context") and _foreign(thread, payload):
            raise ValueError("foreign thread in native rollout")
        if record_type == "event_msg" and event in ("task_started", "task_complete", "turn_aborted"):
            turn = native_id(payload.get("turn_id"))
            stamp = when(row.get("timestamp"))
            if event == "task_started":
                if stamp is None:
                    coverage["missing_event_time"] += 1
                    continue
                if not start <= stamp < stop:
                    continue
                attribution = payload.get("turn_attribution")
                if (turn is None or payload.get("root_turn_id") != turn or not isinstance(attribution, dict)
                        or attribution.get("turn_trigger") != "user"
                        or attribution.get("turn_id", turn) != turn or attribution.get("root_turn_id", turn) != turn
                        or attribution.get("parent_turn_id") is not None):
                    coverage["excluded_non_user_or_unattributed_starts"] += 1
                    continue
                if turn in seen:
                    coverage["duplicate_turn_boundaries"] += 1
                    open_turns.pop(turn, None)
                    completed.pop(turn, None)
                    continue
                seen.add(turn)
                open_turns[turn] = {"thread": thread, "turn": turn, "header_digest": header_digest,
                    "file_identity": [info.st_dev, info.st_ino], "request_offsets": [], "request_digests": [],
                    "final_offset": None, "final_digest": None, "calls": set(), "uncertain_components": set(),
                    "_started": stamp, "_responding": False}
                continue
            if turn in completed:
                completed.pop(turn)
                coverage["duplicate_turn_boundaries"] += 1
                continue
            case = open_turns.pop(turn, None)
            if case is None:
                continue
            began = case.pop("_started")
            case.pop("_responding")
            if (event != "task_complete" or stamp is None or not began <= stamp < stop
                    or payload.get("root_turn_id", turn) != turn):
                coverage["unsettled_or_cross_cutoff_turns"] += 1
                continue
            if not case["request_offsets"] or case["final_offset"] is None:
                coverage["missing_request_or_final"] += 1
                continue
            case["calls"] = sorted(case["calls"])
            case["uncertain_components"] = sorted(case["uncertain_components"] - set(case["calls"]))
            case["uncertain_calls"] = bool(case["uncertain_components"])
            completed[turn] = case
        elif record_type == "response_item":
            turn = native_id(typed_metadata(payload).get("turn_id"))
            case = open_turns.get(turn)
            component = call_component(payload)
            uncertain = _uncertain_axes(payload)
            if case is None:
                if not turn and (component or uncertain or user_text(payload)):
                    coverage["unlinked_user_or_component_calls"] += 1
                    for pending in open_turns.values():
                        pending["uncertain_components"].update({component} if component else uncertain)
                    if user_text(payload):
                        open_turns.clear()  # User intent boundaries would be ambiguous.
                continue
            if (payload.get("type") in ("function_call", "custom_tool_call", "reasoning")
                    or payload.get("role") == "assistant"):
                case["_responding"] = True
            if user_text(payload):
                if case["_responding"] or len(case["request_offsets"]) >= MAX_REQUEST_RECORDS:
                    open_turns.pop(turn)
                    coverage["ambiguous_or_oversized_request"] += 1
                    continue
                case["request_offsets"].append(offset)
                case["request_digests"].append(digest)
            elif final_text(payload):
                if case["final_offset"] is None:
                    case["final_offset"], case["final_digest"] = offset, digest
                else:
                    coverage["multiple_finals"] += 1
                    open_turns.pop(turn)
            elif component:
                case["calls"].add(component)
            else:
                case["uncertain_components"].update(uncertain)
    coverage["unsettled_or_cross_cutoff_turns"] += len(open_turns)
    return completed.values()


def _priority(key, *items):
    return hmac.new(key, "\0".join(items).encode(), hashlib.sha256).hexdigest()


def _index_context(home, database):
    if database is None:
        return native_index(home)
    if not isinstance(database, _NativeIndex) or database.audit_home != Path(home).absolute():
        raise ValueError("index snapshot belongs to another native home")
    return nullcontext(database)


def native_thread_member(home, thread, *, database):
    """Check one canonical thread ID against the selected frozen native index."""
    if not native_id(thread):
        return False
    with _index_context(home, database) as db:
        return db.execute("SELECT 1 FROM threads WHERE id=? LIMIT 1", (thread,)).fetchone() is not None


def audit_native(home, start, stop, key, *, sample_size=12, max_bytes=MAX_SCAN_BYTES,
                 exclude_turns=(), database=None):
    """Find complete human turns and sample at most one per thread and panel."""
    if not start < stop or sample_size < 1 or max_bytes < 1:
        raise ValueError("invalid native scan bounds")
    home = Path(home).absolute()
    coverage = Counter(complete_human_turns=0, turns_with_identified_component_call=0)
    excluded = frozenset(exclude_turns)
    if any(not native_id(turn) for turn in excluded):
        raise ValueError("excluded consumer turn IDs must be canonical native identities")
    with _index_context(home, database) as db:
        roots = db.execute(
            """SELECT t.id, t.rollout_path
               FROM threads AS t
               WHERE t.originator='codex-tui' AND t.created_at < ? AND t.updated_at >= ?
                 AND coalesce(t.attached_thread_parent_id,'')=''
                 AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges e WHERE e.child_thread_id=t.id)
               ORDER BY t.updated_at DESC, t.id LIMIT ?""",
            (stop, start, MAX_ROOTS + 1),
        ).fetchall()
    if len(roots) > MAX_ROOTS:
        coverage["root_window_truncated"] += 1
    coverage["roots_selected"] = min(len(roots), MAX_ROOTS)
    selected_roots = {thread for thread, _ in roots[:MAX_ROOTS] if native_id(thread)}
    calls = Counter()
    component_calls = {name: dict.fromkeys(COMPONENT_CALL_STATES, 0) for name in CALL_COMPONENTS}
    best = {panel: {} for panel in ("ordinary", "observed_watches", "observed_peers",
                                    "observed_routing", "no_identified_call")}
    remaining = max_bytes
    for thread, raw in roots[:MAX_ROOTS]:
        if remaining <= 0:
            coverage["overall_byte_budget_reached"] += 1
            break
        if not native_id(thread):
            coverage["unreadable_roots"] += 1
            continue
        try:
            with open_source(home, raw, thread) as (stream, info):
                limit = min(info.st_size, MAX_FILE_BYTES, remaining)
                remaining -= limit
                coverage["bytes_scanned"] += limit
                header_size, header_digest = _header(stream, thread, byte_limit=limit)
                coverage["roots_read"] += 1
                prefix = info.st_size > limit
                first = info.st_size - (limit - header_size) if prefix else header_size
                cases = _scan_thread(stream, info, thread, start, stop, first, prefix, header_digest, coverage)
                if _stat_identity(os.fstat(stream.fileno())) != _stat_identity(info):
                    coverage["rollouts_changed_during_read"] += 1
                    continue
                for case in cases:
                    # A coordinator can enqueue a native userMessage. An exact
                    # consumed turn receipt takes precedence over that user shape.
                    if case["turn"] in excluded:
                        coverage["excluded_known_consumer_turns"] += 1
                        continue
                    coverage["complete_human_turns"] += 1
                    for component, counts in component_calls.items():
                        if component in case["calls"]:
                            counts["identified"] += 1
                        elif component in case["uncertain_components"]:
                            counts["opaque_or_unresolved"] += 1
                        else:
                            counts["no_identified_call"] += 1
                    panels = ["ordinary", *(f"observed_{component}" for component in case["calls"])]
                    if case["calls"]:
                        coverage["turns_with_identified_component_call"] += 1
                        calls.update(case["calls"])
                    elif case["uncertain_calls"]:
                        calls["unresolved_component_calls"] += 1
                    else:
                        calls["no_identified_component_call"] += 1
                        panels.append("no_identified_call")
                    for panel in panels:
                        rank = _priority(key, panel, thread, case["turn"])
                        winner = best[panel].get(thread)
                        if winner is None or rank < winner[0]:
                            best[panel][thread] = rank, case
        except (OSError, ValueError, TypeError, RecursionError):
            coverage["unreadable_roots"] += 1
    sample = {}
    for panel in best:
        # Pick a thread independently of how many qualifying turns it contains.
        ordered = sorted(best[panel].values(), key=lambda item: _priority(key, panel, item[1]["thread"]))
        panel_limit = sample_size if panel == "ordinary" else min(4, sample_size)
        for _, case in ordered[:panel_limit]:
            opaque = _priority(key, case["thread"], case["turn"])[:24]
            entry = sample.setdefault(opaque, {**case, "panels": []})
            entry["panels"].append(panel)
    coverage["sampled_distinct_turns"] = len(sample)
    return {"coverage": dict(coverage), "calls": dict(calls), "component_calls": component_calls,
            "sample": sample, "selected_roots": selected_roots}


def read_case(home, pointer, *, outcome=False):
    """Recheck the indexed owner and original file generation before opening a case."""
    home = Path(home).absolute()
    thread, turn = pointer["thread"], pointer["turn"]
    if not native_id(thread) or not native_id(turn):
        raise ValueError("invalid native case owner")
    with native_index(home) as db:
        row = db.execute(
            """SELECT t.rollout_path FROM threads t WHERE t.id=? AND t.originator='codex-tui'
               AND coalesce(t.attached_thread_parent_id,'')=''
               AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges e WHERE e.child_thread_id=t.id)""",
            (thread,)).fetchone()
    if not row:
        raise ValueError("case source is no longer an indexed native root")
    offsets = [pointer["final_offset"]] if outcome else pointer["request_offsets"]
    digests = [pointer["final_digest"]] if outcome else pointer["request_digests"]
    if not 1 <= len(offsets) <= MAX_REQUEST_RECORDS or len(offsets) != len(digests):
        raise ValueError("case evidence outside bounded review")
    extract = final_text if outcome else user_text
    result = []
    size = 0
    with open_source(home, row[0], thread) as (stream, info):
        if ([info.st_dev, info.st_ino] != pointer["file_identity"]
                or _header(stream, thread)[1] != pointer["header_digest"]):
            raise ValueError("native case record changed")
        for offset, digest in zip(offsets, digests):
            if type(offset) is not int or not 0 <= offset < info.st_size:
                raise ValueError("invalid native case pointer")
            stream.seek(offset)
            raw = stream.readline(MAX_LINE + 1)
            if (len(raw) > MAX_LINE or not raw.endswith(b"\n")
                    or hashlib.sha256(raw).hexdigest() != digest):
                raise ValueError("frozen native record missing or changed")
            record = json.loads(raw)
            payload = record.get("payload", {})
            if (record.get("type") != "response_item" or _foreign(thread, payload)
                    or typed_metadata(payload).get("turn_id") != turn):
                raise ValueError("selected record belongs to a different owner")
            chunks = extract(payload)
            size += sum(len(item.encode("utf-8")) for item in chunks)
            if not chunks or size > MAX_REVIEW_BYTES:
                raise ValueError("case text unavailable within private review bound")
            result.extend(chunks)
    return result
