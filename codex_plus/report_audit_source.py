"""Read-only native source helpers for the report delivery audit."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import stat
import uuid


def _parse_time(value, *, unix_seconds=False):
    try:
        if unix_seconds and type(value) is int:
            parsed = datetime.fromtimestamp(value, timezone.utc)
        elif isinstance(value, str):
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        else:
            return None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.astimezone(timezone.utc)
    except (OverflowError, OSError, TypeError, ValueError):
        return None


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _uuid(value):
    if not isinstance(value, str) or len(value) != 36:
        return None
    try:
        parsed = uuid.UUID(value)
    except (ValueError, AttributeError):
        return None
    if str(parsed) != value.lower():
        return None
    return value


def _is_final_answer(message):
    # Interim updates and questions can carry the final_answer phase. Only
    # explicit async delivery identifies them without changing legacy reads.
    return message.get("phase") == "final_answer" and message.get("delivery") != "async"


def _final_text(payload):
    content = payload.get("content")
    if not isinstance(content, list):
        return None
    pieces = []
    for item in content:
        if (isinstance(item, dict) and item.get("type") in ("output_text", "text")
                and isinstance(item.get("text"), str)):
            pieces.append(item["text"])
    return "\n".join(pieces) if pieces else None


def _record_turn_id(payload):
    # Current native JSONL puts the passthrough directly on the message payload.
    # Retain the older `meta` shape as a read-only compatibility path.
    passthrough = payload.get("internal_chat_message_metadata_passthrough")
    if not isinstance(passthrough, dict):
        meta = payload.get("meta")
        passthrough = meta.get("internal_chat_message_metadata_passthrough") if isinstance(meta, dict) else None
    if not isinstance(passthrough, dict):
        return None
    return _uuid(passthrough.get("turn_id"))


def _aligned_content(payload):
    content = payload.get("content")
    passthrough = payload.get("internal_chat_message_metadata_passthrough")
    if not isinstance(passthrough, dict):
        meta = payload.get("meta")
        passthrough = meta.get("internal_chat_message_metadata_passthrough") if isinstance(meta, dict) else None
    kinds = passthrough.get("content_item_kinds") if isinstance(passthrough, dict) else None
    if not isinstance(content, list) or not isinstance(kinds, list) or len(content) != len(kinds):
        return None
    return list(zip(kinds, content))


def _home_and_database(home):
    try:
        root = Path(home).resolve(strict=True)
    except OSError as exc:
        raise ValueError("selected native home is unavailable") from exc
    database = root / "state_5.sqlite"
    try:
        info = database.lstat()
    except OSError as exc:
        raise ValueError("native thread index is unavailable") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise ValueError("native thread index must be a regular file")
    return root, database


def _connect(database):
    connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=2)
    connection.execute("PRAGMA query_only=ON")
    return connection


def _row_path(home, raw_path):
    if not isinstance(raw_path, str) or not raw_path or len(raw_path) > 4096:
        raise ValueError("native source path is unavailable")
    path = Path(raw_path)
    if not path.is_absolute():
        raise ValueError("native source path is not absolute")
    try:
        lexical = path.relative_to(home)
    except ValueError as exc:
        raise ValueError("native source path is outside selected home") from exc
    if not lexical.parts or any(part in ("", ".", "..") for part in lexical.parts):
        raise ValueError("native source path is invalid")
    current = home
    for part in lexical.parts:
        current = current / part
        try:
            if stat.S_ISLNK(current.lstat().st_mode):
                raise ValueError("native source path contains a symlink")
        except OSError as exc:
            raise ValueError("native source file is unavailable") from exc
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise ValueError("native source file is unavailable") from exc
    if not resolved.is_relative_to(home):
        raise ValueError("native source path is outside selected home")
    return path
