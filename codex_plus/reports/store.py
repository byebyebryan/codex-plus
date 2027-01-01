"""Bounded content-addressed publication with inspectable filesystem recovery."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import stat
import tempfile
import uuid
import zipfile

from . import catalog, rotation
from .config import Config, absolute_path


CHUNK = 128 * 1024
MAX_RECORD = 2 * 1024 * 1024
MAX_VIEW_RECORD = 512
MAX_IDENTITIES = 10000
# The index can exceed a single record. Allow a 64 KiB shell and up to 64 KiB
# per snapshot for an encoded 4096-character path and escaped labels. Stream
# the digest at this bound, never an in-memory read of untrusted index bytes.
MAX_CATALOG = (MAX_IDENTITIES + 1) * 64 * 1024
MAX_EXPIRY_BATCH = 200
MAX_EXPORT_REPORTS = 32
MAX_EXPORT_FILES = 10_000
SHORT_CODE = re.compile(r"[0-9a-f]{12}(?:[0-9a-f]{4}){0,12}")
SHORT_GROUPS = "0123456789abcdef"
OWNER = {"schema": 1, "component": "codex-plus-report"}
CACHE_OWNER = {**OWNER, "schema": 2}
ACTIVATING_OWNER = {**CACHE_OWNER, "phase": "activating"}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def expiry_deadline(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        raise ValueError("expires_at must be a timestamp with an explicit timezone offset")
    try:
        instant = datetime.fromisoformat(value)
        if instant.utcoffset() is not None:
            return instant.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        pass
    raise ValueError("expires_at must be a timestamp with an explicit timezone offset")


def require_future(deadline):
    if deadline is not None and deadline <= timestamp():
        raise ValueError("expires_at must be in the future")


def quota(used, reserved, limit):
    return {"used": used, "reserved": reserved, "limit": limit, "remaining": max(0, limit - used - reserved)}


def process_birth(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("an exact report ID is required")
    return value


def text(value, maximum, *, optional=False):
    if optional and value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise ValueError("report title/project is empty, invalid or too long")
    return value.strip()


def safe_relative(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or "\\" in value or any(ord(c) < 32 for c in value):
        raise ValueError("invalid bundle-relative path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(p in ("", ".", "..") for p in value.split("/")):
        raise ValueError("bundle paths must stay inside the selected report")
    return value


def no_links(path):
    for candidate in (path, *path.parents):
        if candidate.is_symlink():
            raise ValueError("symlink paths are not accepted: " + str(candidate))


def owned_directory(path, *, create=False):
    no_links(path)
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.is_dir() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o022:
        raise ValueError("report directories must be owned and not writable by others: " + str(path))


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_bytes(path, data):
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ValueError("refusing to replace an unsafe file: " + str(path))
    temporary = path.parent / (".write-" + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        temporary.replace(path)
        sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


class InvalidMetadata(ValueError):
    """An owned regular record contains unusable data."""


def read_json(path, *, maximum=MAX_RECORD):
    no_links(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            raise ValueError("unsafe report metadata")
        if st.st_size > maximum:
            raise InvalidMetadata("oversized report metadata")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(maximum + 1)
    finally:
        os.close(fd)
    if len(raw) > maximum:
        raise InvalidMetadata("oversized report metadata")
    try:
        return json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise InvalidMetadata(str(error)) from error


def files_under(root, maximum):
    no_links(root)
    if not root.is_dir():
        raise ValueError("report bundle must be a real directory")
    result = []
    for current, directories, files in os.walk(root, followlinks=False):
        current = Path(current)
        for name in directories:
            if (current / name).is_symlink():
                raise ValueError("bundle symlinks are not accepted")
        for name in files:
            path = current / name
            if path.is_symlink():
                raise ValueError("bundle symlinks are not accepted")
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError("bundle contains a non-regular file")
            result.append((safe_relative(path.relative_to(root).as_posix()), path))
            if len(result) > maximum:
                raise ValueError("report exceeds file-count limit")
    return sorted(result)


def read_file(path, maximum, destination=None):
    no_links(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    digest = hashlib.sha256(); count = 0
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(source.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
            raise ValueError("report file is invalid or exceeds byte limit")
        while chunk := source.read(CHUNK):
            count += len(chunk)
            if count > maximum:
                raise ValueError("report exceeds byte limit")
            digest.update(chunk)
            if destination is not None:
                destination.write(chunk)
        after = os.fstat(source.fileno())
    observed = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    if observed(before) != observed(after) or count != before.st_size:
        raise ValueError("source changed during report copying")
    return {"sha256": digest.hexdigest(), "bytes": count}


def describe_source(source, entrypoint, config):
    source = absolute_path(source); no_links(source)
    if source.is_file():
        entrypoint = entrypoint or source.name
        if entrypoint != source.name:
            raise ValueError("single-file entrypoint must match its filename")
        items = [(safe_relative(source.name), source)]
    elif source.is_dir():
        entrypoint = entrypoint or "index.html"
        items = files_under(source, config.max_bundle_files)
    else:
        raise ValueError("source must be an existing regular HTML file or report directory")
    entrypoint = safe_relative(entrypoint)
    if PurePosixPath(entrypoint).suffix.lower() not in (".html", ".htm"):
        raise ValueError("report entrypoint must be HTML")
    description = {}; total = 0
    for name, path in items:
        description[name] = read_file(path, config.max_bundle_bytes - total)
        total += description[name]["bytes"]
    if entrypoint not in description:
        raise ValueError("HTML entrypoint is missing from the selected bundle")
    return source, entrypoint, items, description, total


class Store:
    def __init__(self, config: Config):
        self.config = config
        self.root = config.data_root
        self.marker = self.root / "store.json"
        self.cache_operation = self.root / "cache-operation.json"
        self.short_links = self.root / "short-links"

    def initialized(self):
        if not self.root.exists():
            no_links(self.root)
            return False
        owned_directory(self.root)
        if not self.marker.exists():
            if any(p.name != "publish.lock" for p in self.root.iterdir()):
                raise ValueError("refusing a nonempty report store without its ownership marker")
            return False
        if read_json(self.marker) not in (OWNER, CACHE_OWNER, ACTIVATING_OWNER):
            raise ValueError("report store ownership/schema does not match")
        for name in ("public", "metadata", "staging", "trash"):
            if (self.root / name).exists():
                owned_directory(self.root / name)
        return True

    @contextmanager
    def locked(self, *, read_only=False, create=True, cache_admin=False):
        initialize = create and not read_only
        if initialize:
            owned_directory(self.root, create=True)
        else:
            no_links(self.root)
        access = os.O_RDONLY if read_only else os.O_RDWR
        flags = access | os.O_NOFOLLOW | os.O_NONBLOCK | (os.O_CREAT if initialize else 0)
        lock = self.root / "publish.lock"
        try:
            fd = os.open(lock, flags, 0o600)
        except FileNotFoundError:
            if initialize:
                raise
            if not self.root.exists() or not any(self.root.iterdir()):
                yield False
                return
            # A first publisher may have added the lock since the first open.
            fd = os.open(lock, flags)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_uid != os.getuid():
                raise ValueError("unsafe report lock file")
            fcntl.flock(fd, fcntl.LOCK_SH if read_only else fcntl.LOCK_EX)
            exists = self.initialized()
            if not exists and not initialize:
                yield False
                return
            if not exists:
                owner = CACHE_OWNER if self.config.cache_rotation_enabled else OWNER
                atomic_bytes(self.marker, canonical(owner))
            owner = read_json(self.marker)
            if not read_only and not cache_admin:
                self._require_writer(owner)
            if initialize:
                for name in ("public", "metadata", "staging", "trash"):
                    owned_directory(self.root / name, create=True)
                if not (self.root / "public/index.html").exists():
                    atomic_bytes(self.root / "public/index.html", catalog.render([], False))
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN); os.close(fd)

    def _require_writer(self, owner, *, repair=False):
        cache = owner in (CACHE_OWNER, ACTIVATING_OWNER)
        if cache != self.config.cache_rotation_enabled:
            raise ValueError("report cache configuration and store ownership differ; inspect cache activation")
        if cache:
            no_links(self.cache_operation)
        if not repair and cache and (owner == ACTIVATING_OWNER or self.cache_operation.exists()):
            raise ValueError("report cache operation needs repair --apply before another write")

    def record(self, report_id):
        return self._read_record(self.root / "metadata" / (identity(report_id) + ".json"), report_id)

    def _read_record(self, path, report_id):
        record = read_json(path)
        if (not isinstance(record, dict) or record.get("schema") != 1
                or record.get("report_id") != report_id
                or record.get("state") not in ("prepared", "published", "deleting", "deleted")
                or not isinstance(record.get("snapshot"), dict)
                or hashlib.sha256(canonical(record["snapshot"])).hexdigest() != report_id):
            raise ValueError("report metadata identity/schema is invalid")
        snapshot = record["snapshot"]
        text(record.get("created_at"), 64); text(record.get("origin"), 256)
        if record["state"] in ("deleting", "deleted") and (not isinstance(record.get("trash_id"), str)
                or not re.fullmatch(r"[0-9a-f]{32}", record["trash_id"])):
            raise ValueError("invalid deletion operation identity")
        if (snapshot.get("schema") != 1 or not isinstance(snapshot.get("files"), dict)
                or len(snapshot["files"]) > 10000):
            raise ValueError("report snapshot schema/limits are invalid")
        text(snapshot.get("title"), 256); text(snapshot.get("project"), 128, optional=True)
        safe_relative(snapshot.get("entrypoint"))
        for name, info in snapshot["files"].items():
            safe_relative(name)
            if (not isinstance(info, dict) or set(info) != {"bytes", "sha256"}
                    or type(info["bytes"]) is not int or not 0 <= info["bytes"] <= 1024 * 1024 * 1024 * 1024
                    or not isinstance(info["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", info["sha256"])):
                raise ValueError("invalid report file description")
        if snapshot["entrypoint"] not in snapshot["files"]:
            raise ValueError("report metadata lacks its entrypoint")
        if "expires_at" in snapshot and expiry_deadline(snapshot["expires_at"]) != snapshot["expires_at"]:
            raise ValueError("report expiry must use its canonical UTC timestamp")
        if record.get("deletion_reason") == "rotated" and record["state"] not in ("deleting", "deleted"):
            raise ValueError("invalid report cache deletion state")
        if record.get("deletion_reason") == "expired" and (
                "expires_at" not in snapshot or record["state"] not in ("deleting", "deleted")):
            raise ValueError("invalid automatic report expiry state")
        return record

    def records(self):
        if not self.initialized():
            return []
        metadata = self.root / "metadata"
        if not metadata.exists():
            return []
        result = []
        for path in metadata.iterdir():
            if path.name.startswith(".write-"):
                continue
            if path.suffix != ".json":
                raise ValueError("unknown report metadata member")
            result.append(self.record(path.stem))
            if len(result) > MAX_IDENTITIES:
                raise ValueError("report metadata inventory exceeds read bound")
        return result

    def save(self, record):
        data = canonical(record)
        if len(data) > MAX_RECORD:
            raise ValueError("report metadata exceeds the 2 MiB read bound")
        atomic_bytes(self.root / "metadata" / (identity(record["report_id"]) + ".json"), data)

    def verify(self, record):
        self._verify_bundle(self.root / "public" / record["report_id"], record["snapshot"]["files"])

    def _verify_bundle(self, root, expected):
        observed = {}
        for name, path in files_under(root, 10000):
            if name not in expected:
                raise ValueError("published snapshot contains unexpected files")
            observed[name] = read_file(path, expected[name]["bytes"])
        if observed != expected:
            raise ValueError("published snapshot integrity differs; it was not overwritten")

    @staticmethod
    def _short_code(key, bindings):
        for length in range(12, 64, 4):
            code = key[:length]
            if bindings.get(code, key) == key:
                return code
        return None

    def _enable_short_links(self):
        # Install a complete set together. A missing group in an existing
        # registry is lost history, never an empty namespace to reassign.
        no_links(self.short_links)
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".write-links-") as parent:
            stage = Path(parent) / "short-links"
            stage.mkdir(mode=0o700)
            for digit in SHORT_GROUPS:
                atomic_bytes(stage / (digit + ".json"), b"{}")
            stage.rename(self.short_links)
            sync_directory(self.root)

    def _bindings(self, digit):
        # Batch by first digit so a backfill needs at most 16 updates and
        # each HTTP lookup reads just one bounded private file.
        bindings = read_json(self.short_links / (digit + ".json"))
        if not isinstance(bindings, dict):
            raise ValueError("invalid report shortcut registry")
        for code, key in bindings.items():
            if (not SHORT_CODE.fullmatch(code) or not code.startswith(digit)
                    or not identity(key).startswith(code) or self._short_code(key, bindings) != code):
                raise ValueError("invalid report shortcut binding")
        return bindings

    def short_paths(self, records, *, bind=False):
        """Index only exact issued names for the selected published reports."""
        if not self.config.catalog_enabled or not self.short_links.exists():
            return {}
        owned_directory(self.short_links)
        paths, groups, changed = {}, {}, set()
        for record in records:
            if record["state"] != "published":
                continue
            key = record["report_id"]
            digit = key[0]
            if digit not in groups:
                groups[digit] = self._bindings(digit)
            bindings = groups[digit]
            code = self._short_code(key, bindings)
            if code is None:
                continue
            if code not in bindings:
                if not bind:
                    continue
                # Bind once under the publication lock. Rotation can reap
                # the record, so an issued name must outlive that record.
                bindings[code] = key
                changed.add(digit)
            paths["/r/" + code] = key + "/" + record["snapshot"]["entrypoint"]
        for digit in sorted(changed):
            data = canonical(groups[digit])
            if len(data) > MAX_RECORD:
                raise ValueError("report shortcut registry is full")
            atomic_bytes(self.short_links / (digit + ".json"), data)
        return paths

    def short_target(self, code):
        """Resolve a shortcut without scanning the store or trusting saved URLs."""
        if not self.config.catalog_enabled or not SHORT_CODE.fullmatch(code):
            raise ValueError("report shortcuts are disabled")
        with self.locked(read_only=True) as exists:
            if not exists:
                raise FileNotFoundError("missing report store")
            owned_directory(self.short_links)
            key = self._bindings(code[0]).get(code)
            if key is None:
                raise ValueError("unknown report shortcut")
            record = self.record(key)
            if record["state"] != "published":
                raise ValueError("unavailable report shortcut")
            target = self.root / "public" / key / record["snapshot"]["entrypoint"]
            no_links(target)
            if not target.is_file():
                raise FileNotFoundError("missing report entrypoint")
            return catalog.relative_url(self.flatten(record))

    def _usage(self, records):
        return sum(map(rotation.byte_count, records)), self.config.max_store_bytes, self.config.max_store_reports

    def _catalog_bytes(self, records):
        published = [r for r in records if r["state"] == "published"]
        days = self.config.max_report_age_days if self.config.cache_rotation_enabled else None
        return catalog.render([self.flatten(r) for r in published], self.config.catalog_enabled,
                              max_age_days=days, usage=self._usage(published))

    def _previous_usage(self, entries):
        # Old indexes omit sizes. Only total the manifests of explicitly
        # listed links. Never enumerate the registry to reconstruct a page.
        def listed():
            for entry in entries:
                record = self.record(entry["report_id"])
                if record["state"] != "published" or record["snapshot"]["entrypoint"] != entry["entrypoint"]:
                    raise ValueError("previous index no longer matches the store")
                yield record

        try:
            return self._usage(listed())
        except (OSError, ValueError):
            return None

    def previous_catalog_view(self):
        """Recognize an earlier publisher's index without taking a write lock."""
        if not self.config.catalog_enabled:
            return None
        path = self.root / "public/index.html"
        no_links(path)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECORD:
                return None
            heads = (catalog.PREVIOUS_HEAD, catalog.LIBRARY_V1_HEAD)
            if not stream.peek(max(map(len, heads))).startswith(heads):
                return None
            data = stream.read(MAX_RECORD + 1)
        if len(data) != info.st_size:
            return None
        days = self.config.max_report_age_days if self.config.cache_rotation_enabled else None
        return catalog.previous_view(data, max_age_days=days, measure=self._previous_usage)

    def rebuild(self, *, serving=False):
        records = self.records()
        atomic_bytes(self.root / "public/index.html", self._catalog_bytes(records))
        atomic_bytes(self.root / "catalog.json", canonical({"schema": 1, "updated_at": timestamp(), "enabled": self.config.catalog_enabled}))
        result = {"state": "updated" if self.config.catalog_enabled else "disabled"}
        # Only the built-in host enables this route. A shortcut failure must
        # never hold up a committed publication or require cache recovery.
        try:
            if serving and self.config.catalog_enabled and not self.short_links.exists():
                self._enable_short_links()
            self.short_paths(sorted(records, key=lambda r: (r["created_at"], r["report_id"])), bind=True)
        except (OSError, ValueError):
            result["short_links"] = "unavailable"
        return result

    def catalog_result(self):
        try:
            return self.rebuild()
        except (OSError, ValueError) as error:
            return {"state": "stale", "detail": str(error)[:1024]}

    @staticmethod
    def flatten(record):
        snap = record["snapshot"]
        item = {"report_id": record["report_id"], "title": snap["title"], "project": snap["project"],
                "entrypoint": snap["entrypoint"], "created_at": record["created_at"], "state": record["state"]}
        if "expires_at" in snap:
            item["expires_at"] = snap["expires_at"]
        return item

    def _navigation(self, project):
        home = self.config.base_url if self.config.catalog_enabled else None
        return {"catalog_url": home, "project_url": home + catalog.project_fragment(project) if home else None}

    def receipt(self, record, publication=None, catalog_state=None):
        result = self.flatten(record)
        result.update(schema=1, publication=publication or record["state"], origin=record["origin"],
                      snapshot_path=str(self.root / "public" / record["report_id"]),
                      file_count=len(record["snapshot"]["files"]),
                      byte_count=sum(f["bytes"] for f in record["snapshot"]["files"].values()),
                      url=record.get("url") or (self.config.base_url + catalog.relative_url(self.flatten(record))
                                               if self.config.base_url else None),
                      catalog=catalog_state or {"state": "unchecked"},
                      delivery={"state": "unchecked"})
        result.update(self._navigation(record["snapshot"]["project"]))
        if self.config.cache_rotation_enabled and read_json(self.marker) == CACHE_OWNER:
            result["retention"] = {"eligible_at": rotation.eligible_at(record, self.config.max_report_age_days)}
        return result

    def reservations(self):
        reservations = []
        staging = self.root / "staging"
        if not staging.exists():
            return reservations
        for path in staging.iterdir():
            operation = read_json(path / "operation.json")
            if (not isinstance(operation, dict) or operation.get("schema") != 1
                    or type(operation.get("reserved_bytes")) is not int
                    or operation["reserved_bytes"] < 0):
                raise ValueError("unknown staging operation; inspect doctor/repair")
            reservations.append((identity(operation.get("report_id")), operation["reserved_bytes"]))
        return reservations

    def capacity_status(self, inventory, reservations):
        records = []
        for record in inventory:
            if record['state'] == 'deleted':
                trash = self.root / 'trash' / record['trash_id']
                no_links(trash)
                if not trash.exists():
                    continue
            records.append(record)
        used = sum(sum(f["bytes"] for f in r["snapshot"]["files"].values()) for r in records)
        known = {record["report_id"] for record in inventory}
        staged = {report_id for report_id, _ in reservations}
        limits = {
            "reports": quota(len(records), len(reservations), self.config.max_store_reports),
            "bytes": quota(used, sum(size for _, size in reservations), self.config.max_store_bytes),
            "identities": quota(len(inventory), len(staged - known), MAX_IDENTITIES),
        }
        warnings = [dimension for dimension, usage in limits.items()
                    if (usage["used"] + usage["reserved"]) * 5 >= usage["limit"] * 4]
        return {"state": "known", **limits, "warnings": warnings}, known | staged

    def capacity(self, total, report_id):
        status, identities = self.capacity_status(self.records(), self.reservations())
        if not status["identities"]["remaining"] and report_id not in identities:
            raise ValueError("report metadata history is full; no new identity was stored")
        byte_quota = status["bytes"]
        if not status["reports"]["remaining"] or byte_quota["used"] + byte_quota["reserved"] + total > byte_quota["limit"]:
            raise ValueError("report store capacity exceeded; explicitly remove reports or change configured limits")

    def check_republication(self, record):
        if record.get("deletion_reason") == "expired":
            raise ValueError("temporary report expired; publish with a new future deadline")
        if record['state'] == 'deleting':
            raise ValueError("this report has an interrupted deletion; inspect repair")
        if record['state'] == 'deleted':
            trash = self.root / 'trash' / record['trash_id']
            no_links(trash)
            if trash.exists():
                raise ValueError("this report has unfinished trash cleanup; retry deletion or apply repair before republishing")

    def remove_trash(self, record):
        trash = self.root / 'trash' / record['trash_id']
        no_links(trash)
        if trash.exists():
            files_under(trash, 10000)
            shutil.rmtree(trash)
            sync_directory(trash.parent)

    def publish(self, source, title, *, entrypoint=None, project=None, expires_at=None):
        deadline = expiry_deadline(expires_at) if expires_at is not None else None
        require_future(deadline)
        source = absolute_path(source)
        if source == self.root or source.is_relative_to(self.root) or self.root.is_relative_to(source):
            raise ValueError("the report store itself cannot be a publication source")
        source, entrypoint, items, description, total = describe_source(source, entrypoint, self.config)
        snapshot = {"schema": 1, "entrypoint": entrypoint, "title": text(title, 256),
                    "project": text(project, 128, optional=True), "files": description}
        if deadline is not None:
            snapshot["expires_at"] = deadline
        # Leave room for provenance, URL and deletion state. Never write a
        # snapshot that subsequent bounded reads cannot inspect or recover.
        if len(canonical(snapshot)) > MAX_RECORD - 16384:
            raise ValueError("report metadata exceeds the 2 MiB read bound")
        report_id = hashlib.sha256(canonical(snapshot)).hexdigest()
        if self.config.cache_rotation_enabled:
            return self._publish_cache(source, items, report_id, snapshot, total, deadline)
        operation_id = uuid.uuid4().hex; stage = self.root / "staging" / operation_id
        with self.locked():
            require_future(deadline)
            path = self.root / "metadata" / (report_id + ".json")
            if path.exists():
                existing = self.record(report_id)
                self.check_republication(existing)
                if existing["state"] in ("published", "prepared") and (self.root / "public" / report_id).exists():
                    self.verify(existing)
                    existing["state"] = "published"; self.save(existing)
                    return self.receipt(existing, "reused", self.catalog_result())
            elif (self.root / "public" / report_id).exists():
                raise ValueError("unregistered snapshot exists; inspect doctor/repair")
            self.capacity(total, report_id)
            stage.mkdir(mode=0o700)
            atomic_bytes(stage / "operation.json", canonical({"schema": 1, "operation_id": operation_id,
                         "report_id": report_id, "reserved_bytes": total,
                         "pid": os.getpid(), "process_birth": process_birth(os.getpid())}))
            (stage / "bundle").mkdir(mode=0o700)
        try:
            self._copy_bundle(stage, source, items, description)
            with self.locked():
                require_future(deadline)
                target = self.root / "public" / report_id
                path = self.root / "metadata" / (report_id + ".json")
                if path.exists():
                    self.check_republication(self.record(report_id))
                if target.exists():
                    existing = self.record(report_id); self.verify(existing)
                    existing["state"] = "published"; self.save(existing)
                    return self.receipt(existing, "reused", self.catalog_result())
                record = self._new_record(source, report_id, snapshot)
                self.save(record)
                # Completed bytes become visible together. The prepared record
                # survives failure before the following commit for exact retry.
                (stage / "bundle").rename(target); sync_directory(target.parent)
                record["state"] = "published"; self.save(record)
                return self.receipt(record, "created", self.catalog_result())
        finally:
            with self.locked():
                if stage.exists():
                    shutil.rmtree(stage)

    def _copy_bundle(self, stage, source, items, description):
        for name, path in items:
            target = stage / "bundle" / name; target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as destination:
                observed = read_file(path, description[name]["bytes"], destination)
                destination.flush(); os.fsync(destination.fileno())
            if observed != description[name]:
                raise ValueError("source changed between hashing and copying")
        if source.is_dir() and [name for name, _ in files_under(source, self.config.max_bundle_files)] != list(description):
            raise ValueError("source file inventory changed during publication")

    def _new_record(self, source, report_id, snapshot):
        record = {"schema": 1, "report_id": report_id, "snapshot": snapshot,
                  "state": "prepared", "created_at": timestamp(), "origin": socket.gethostname(),
                  "source": str(source), "url": None}
        if self.config.base_url:
            record["url"] = self.config.base_url + catalog.relative_url(self.flatten(record))
        return record

    def _view_path(self, report_id):
        return self.root / "access" / (identity(report_id) + ".json")

    def _access_directory(self):
        access = self.root / "access"
        access.lstat()
        owned_directory(access)
        return access

    def _view_time(self, record):
        try:
            self._access_directory()
            view = read_json(self._view_path(record["report_id"]), maximum=MAX_VIEW_RECORD)
        except FileNotFoundError:
            return None
        if not isinstance(view, dict):
            raise InvalidMetadata("invalid report view record")
        try:
            expiry_deadline(view.get("created_at"))
            viewed_at = expiry_deadline(view.get("viewed_at"))
        except ValueError as error:
            raise InvalidMetadata("invalid report view timestamp") from error
        if view["created_at"] == record["created_at"]:
            return viewed_at
        return None

    def _last_view(self, record):
        try:
            viewed_at = self._view_time(record)
        except (OSError, ValueError):
            viewed_at = None
        return max(record["created_at"], viewed_at) if viewed_at else record["created_at"]

    def record_view(self, report_id, created_at):
        if not self.config.cache_rotation_enabled:
            return
        with self.locked(create=False, cache_admin=True) as exists:
            if not exists or read_json(self.marker) != CACHE_OWNER:
                return
            no_links(self.cache_operation)
            if self.cache_operation.exists():
                return
            try:
                record = self.record(report_id)
            except FileNotFoundError:
                return
            if record["state"] != "published" or record["created_at"] != created_at:
                return
            try:
                previous = self._view_time(record)
            except InvalidMetadata:
                previous = None
            viewed = max(created_at, previous or created_at, timestamp())
            path = self._view_path(report_id)
            owned_directory(path.parent, create=True)
            atomic_bytes(path, canonical({"created_at": created_at, "viewed_at": viewed}))

    def _forget_view(self, report_id, *, strict=False):
        path = self._view_path(report_id)
        try:
            self._access_directory()
            entry = path.lstat()
            if not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.getuid():
                raise ValueError("unsafe report view metadata")
            path.unlink()
            sync_directory(path.parent)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            # Recency is advisory, including during recovery after a commit.
            if strict:
                raise

    def _view_gaps(self, records):
        try:
            entries = list(self._access_directory().iterdir())
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            return [{"state": "unavailable_view_directory"}]
        published = {r["report_id"]: r for r in records if r["state"] == "published"}
        gaps = []
        for entry in entries:
            if not re.fullmatch(r"[0-9a-f]{64}\.json", entry.name):
                continue
            report_id = entry.stem
            record = published.get(report_id)
            if record is None:
                gaps.append({"report_id": report_id, "state": "orphaned_view_record"})
                continue
            try:
                self._view_time(record)
            except InvalidMetadata:
                gaps.append({"report_id": report_id, "state": "invalid_view_record"})
            except (OSError, ValueError):
                gaps.append({"report_id": report_id, "state": "unavailable_view_record"})
        return gaps

    def _check_rotation_inventory(self, inventory):
        if any(r["state"] in ("prepared", "deleting") for r in inventory):
            raise ValueError("report cache requires settled publications and deletions; inspect doctor/repair")
        published = {r["report_id"] for r in inventory if r["state"] == "published"}
        public = self.root / "public"
        observed = set()
        for member in public.iterdir():
            if member.name == "index.html" or member.name.startswith(".write-"):
                continue
            if member.name not in published or member.is_symlink() or not member.is_dir():
                raise ValueError("report cache public inventory differs from metadata; inspect doctor/repair")
            observed.add(member.name)
        if observed != published:
            raise ValueError("report cache public inventory differs from metadata; inspect doctor/repair")

    def _rotation_plan(self, inventory, *, incoming_bytes=None, as_of=None):
        self._check_rotation_inventory(inventory)
        if any(record.get("deletion_reason") == "rotated" for record in inventory):
            raise ValueError("report cache has an unmatched rotation record; inspect doctor/repair")
        reservations = self.reservations()
        if reservations:
            raise ValueError("report cache requires drained staging; inspect doctor/repair")
        status, _ = self.capacity_status(inventory, [])
        return rotation.plan(self.config, inventory, status, as_of or timestamp(), self._last_view,
                             incoming_bytes=incoming_bytes)

    def _activation_plan(self):
        if not self.config.cache_rotation_enabled:
            raise ValueError("cache activation requires cache_rotation_enabled")
        if read_json(self.marker) != OWNER:
            raise ValueError("cache activation requires a legacy store; inspect doctor/repair")
        inventory = self.records()
        if any(r.get("deletion_reason") == "expired" for r in inventory):
            raise ValueError("finish legacy expiry with expire --apply before cache activation")
        if any((self.root / "trash").iterdir()):
            raise ValueError("cache activation requires drained trash; inspect doctor/repair")
        plan = self._rotation_plan(inventory)
        plan["plan_digest"] = hashlib.sha256(canonical(plan)).hexdigest()
        return plan

    def _source_status(self, record):
        # A local entrypoint is a recovery lead, never a claim of byte equality.
        source = record.get("source")
        if (record["origin"] != socket.gethostname() or not isinstance(source, str)
                or not source.startswith("/") or len(source) > 4096):
            return "unknown"
        try:
            path = absolute_path(source)
            if path.is_relative_to(self.root) or self.root.is_relative_to(path):
                return "unknown"
            no_links(path)
            snapshot = record["snapshot"]
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                path = path / snapshot["entrypoint"]
                no_links(path)
                mode = path.lstat().st_mode
            elif path.name != snapshot["entrypoint"] or len(snapshot["files"]) != 1:
                # Only a single-file publication can use the source itself
                # as its entrypoint. A bundle may have since been replaced.
                return "unknown"
            return "present" if stat.S_ISREG(mode) else "unknown"
        except FileNotFoundError:
            return "missing"
        except (OSError, ValueError):
            return "unknown"

    def _preview_html(self, report_id, name, expected):
        buf = io.BytesIO()
        if read_file(self.root / "public" / report_id / name, expected["bytes"], buf) != expected:
            raise ValueError("report snapshot differs from its manifest")
        return buf.getvalue().decode("utf-8-sig")

    def preview_rotation(self, *, incoming_bytes=None, as_of=None):
        with self.locked(read_only=True, create=False) as exists:
            if not exists:
                raise ValueError("this store is absent; first publish initializes an opted-in cache")
            owner = read_json(self.marker)
            if owner == OWNER:
                if incoming_bytes is not None or as_of is not None:
                    raise ValueError("incoming size and as-of time require an active report cache")
                return self._activation_plan()
            self._require_writer(owner)
            current = timestamp()
            try:
                when = expiry_deadline(as_of) if as_of is not None else current
            except ValueError as error:
                raise ValueError("as-of time must be an ISO timestamp with a timezone offset") from error
            if when < current:
                raise ValueError("as-of time cannot precede the current inventory")
            inventory = self.records()
            if incoming_bytes is not None:
                if type(incoming_bytes) is not int or not 0 <= incoming_bytes <= self.config.max_bundle_bytes:
                    raise ValueError("incoming bytes must be an integer from zero through the bundle byte limit")
                if len(inventory) >= MAX_IDENTITIES:
                    raise ValueError("report metadata history is full; no new identity can be stored")
            plan = self._rotation_plan(inventory, incoming_bytes=incoming_bytes, as_of=when)

        # Immutable snapshot reads can take longer than planning. Let publishers
        # and view receipts proceed, then reject a changed inventory or ranking.
        records = {r["report_id"]: r for r in inventory}
        victims = []
        for row in plan["victims"]:
            record = records[row["report_id"]]
            victims.append({**row, "title": record["snapshot"]["title"], "project": record["snapshot"].get("project"),
                            "eligible_at": rotation.eligible_at(record, self.config.max_report_age_days),
                            "source_status": self._source_status(record)})
        try:
            shortcuts = self.short_paths(inventory) if victims else {}
        except (OSError, ValueError):
            shortcuts = None
        impact = rotation.impact(self.config.base_url, inventory, victims, self._preview_html, shortcuts)
        if shortcuts is None:
            impact["state"] = "partial"
            impact["gaps"]["short_links_unavailable"] = 1
        if victims:
            with self.locked(read_only=True, create=False) as exists:
                if not exists or read_json(self.marker) != CACHE_OWNER:
                    raise ValueError("report cache changed during preview; run cache-preview again")
                self._require_writer(CACHE_OWNER)
                latest = self.records()
                if ({r["report_id"]: r for r in latest} != records or
                        self._rotation_plan(latest, incoming_bytes=incoming_bytes,
                                            as_of=when if as_of is not None else None) != plan):
                    raise ValueError("report cache changed during preview; run cache-preview again")
        return {**plan, "mode": "active", "as_of": when, "incoming_bytes": incoming_bytes,
                "victims": victims, "impact": impact}

    def activate_rotation(self, expected_plan):
        identity(expected_plan)
        with self.locked(create=False, cache_admin=True) as exists:
            if not exists:
                raise ValueError("report store is absent")
            plan = self._activation_plan()
            if plan["plan_digest"] != expected_plan:
                raise ValueError("cache activation plan changed; run cache-preview again")
            self._verify_victims(plan["victims"])
            # A legacy writer ignores this inert file while the v1 marker remains.
            # The atomic marker change admits only v2 recovery before any deletion.
            self._write_rotation(None, plan["victims"])
            atomic_bytes(self.marker, canonical(ACTIVATING_OWNER))
            result = self._resume_rotation(victims_verified=True)
            return {**plan, **result}

    def deactivate_rotation(self):
        if self.config.cache_rotation_enabled:
            raise ValueError("cache deactivation requires the compatible legacy configuration")
        with self.locked(create=False, cache_admin=True) as exists:
            if not exists or read_json(self.marker) != CACHE_OWNER:
                raise ValueError("cache deactivation requires an active cache")
            no_links(self.cache_operation)
            inventory = self.records()
            if (self.cache_operation.exists() or self.reservations()
                    or any(r["state"] in ("deleting", "prepared") or r.get("deletion_reason") == "rotated"
                           for r in inventory)):
                raise ValueError("finish pending report operations before deactivation")
            status, _ = self.capacity_status(inventory, [])
            if any(status[key]["used"] > status[key]["limit"] for key in ("reports", "bytes")):
                raise ValueError("surviving reports exceed the compatible legacy limits")
            # Clear recency before old writers may replace generations and take over.
            try:
                access = self._access_directory()
            except FileNotFoundError:
                pass
            else:
                for path in access.iterdir():
                    if not path.name.startswith(".write-"):
                        self._forget_view(path.stem, strict=True)
                    else:
                        no_links(path)
                        path.unlink()
                access.rmdir()
                sync_directory(self.root)
            atomic_bytes(self.marker, canonical(OWNER))
            return {"state": "deactivated", "capacity": status}

    def _verify_victims(self, victims):
        for victim in victims:
            self.verify(self.record(victim["report_id"]))

    def _write_rotation(self, candidate, victims):
        journal = canonical({"schema": 1, "candidate": candidate, "victims": victims})
        if len(journal) > MAX_RECORD:
            raise ValueError("report cache operation exceeds the metadata read bound")
        atomic_bytes(self.cache_operation, journal)

    def _read_rotation(self):
        operation = read_json(self.cache_operation)
        if (not isinstance(operation, dict) or operation.get("schema") != 1
                or set(operation) != {"schema", "candidate", "victims"}
                or not isinstance(operation["victims"], list) or len(operation["victims"]) > MAX_IDENTITIES):
            raise ValueError("invalid report cache operation")
        seen = set()
        for victim in operation["victims"]:
            if (not isinstance(victim, dict) or set(victim) != {"report_id", "created_at", "reason", "bytes"}
                    or victim["reason"] not in ("age", "capacity")
                    or type(victim["bytes"]) is not int or victim["bytes"] < 0):
                raise ValueError("invalid report cache victim")
            report_id = identity(victim["report_id"])
            if report_id in seen or expiry_deadline(victim["created_at"]) != victim["created_at"]:
                raise ValueError("invalid report cache victim generation")
            seen.add(report_id)
        candidate = operation["candidate"]
        if candidate is not None:
            if (not isinstance(candidate, dict) or set(candidate) != {"report_id", "created_at", "stage"}
                    or not isinstance(candidate["stage"], str) or not re.fullmatch(r"[0-9a-f]{32}", candidate["stage"])
                    or identity(candidate["report_id"]) in seen
                    or expiry_deadline(candidate["created_at"]) != candidate["created_at"]):
                raise ValueError("invalid report cache candidate")
        return operation

    def _finish_candidate(self, candidate, *, verified=False):
        report_id = candidate["report_id"]
        target = self.root / "public" / report_id
        stage = self.root / "staging" / candidate["stage"]
        no_links(target)
        no_links(stage)
        if target.exists():
            try:
                record = self.record(report_id)
            except FileNotFoundError:
                record = None
            if record is None or record["created_at"] != candidate["created_at"]:
                record = self._read_record(stage / "candidate.json", report_id)
            if record["created_at"] != candidate["created_at"] or record["state"] not in ("prepared", "published"):
                raise ValueError("report cache candidate generation changed")
            if not verified:
                self.verify(record)
            sync_directory(target.parent)
            record["state"] = "published"
            self.save(record)
        if stage.exists():
            files_under(stage, 10003)
            shutil.rmtree(stage)
            sync_directory(stage.parent)
        return target.exists()

    def _resume_rotation(self, *, victims_verified=False, candidate_verified=False):
        operation = self._read_rotation()
        candidate = operation["candidate"]
        if candidate is not None and not self._finish_candidate(candidate, verified=candidate_verified):
            # Publication never crossed the public rename. No victim was touched.
            self.cache_operation.unlink()
            sync_directory(self.root)
            return {"state": "unpublished-cache-candidate"}

        victims = operation["victims"]
        for victim in victims:
            report_id = victim["report_id"]
            try:
                record = self.record(report_id)
            except FileNotFoundError:
                target = self.root / "public" / report_id
                no_links(target)
                if target.exists():
                    raise ValueError("report cache victim metadata is missing for a public snapshot")
                continue  # A prior attempt durably reaped this exact victim.
            if record["created_at"] != victim["created_at"] or (
                    record["state"] != "published" and record.get("deletion_reason") != "rotated"):
                raise ValueError("report cache victim generation changed")
            self._delete_locked(record, reason="rotated", verified=victims_verified)
            self._forget_view(report_id)
            self._reap_removed(record, "rotated")

        status, _ = self.capacity_status(self.records(), self.reservations())
        if any(status[key]["used"] + status[key]["reserved"] > status[key]["limit"] for key in ("reports", "bytes")):
            raise ValueError("finished cache operation still exceeds hard capacity; inspect the configured limits")
        new_catalog = self.rebuild()
        if read_json(self.marker) == ACTIVATING_OWNER:
            atomic_bytes(self.marker, canonical(CACHE_OWNER))
        self.cache_operation.unlink()
        sync_directory(self.root)
        removed = {reason: sum(v["reason"] == reason for v in victims) for reason in ("age", "capacity")}
        result = {"state": "cache-rotation-completed", "catalog": new_catalog,
                  "rotation": {**removed, "removed_bytes": sum(v["bytes"] for v in victims)}}
        if candidate is not None:
            result["committed_report_id"] = candidate["report_id"]
        return result

    def _publish_cache(self, source, items, report_id, snapshot, total, deadline):
        with self.locked():
            require_future(deadline)
            path = self.root / "metadata" / (report_id + ".json")
            target = self.root / "public" / report_id
            no_links(target)
            if path.exists():
                existing = self.record(report_id)
                self.check_republication(existing)
                if existing["state"] == "published":
                    self.verify(existing)
                    if rotation.eligible_at(existing, self.config.max_report_age_days) <= timestamp():
                        raise ValueError("existing temporary report is due for rotation; use a new snapshot")
                    return self.receipt(existing, "reused", {"state": "unchanged"})
                if existing["state"] != "deleted":
                    raise ValueError("unfinished report publication; inspect doctor/repair")
            if target.exists():
                raise ValueError("unregistered snapshot exists; inspect doctor/repair")
            inventory = self.records()
            if not path.exists() and len(inventory) >= MAX_IDENTITIES:
                raise ValueError("report metadata history is full; no new identity was stored")
            if total > self.config.max_store_bytes:
                raise ValueError("report exceeds the report cache byte limit")
            plan = self._rotation_plan(inventory, incoming_bytes=total)
            if shutil.disk_usage(self.root).free < total + 4 * MAX_RECORD:
                raise ValueError("insufficient disk space to stage a report before rotation")

            stage = self.root / "staging" / uuid.uuid4().hex
            stage.mkdir(mode=0o700)
            try:
                self._prepare_cache_stage(stage, source, items, report_id, snapshot, total)
                require_future(deadline)
                self._verify_victims(plan["victims"])
                require_future(deadline)
                record = self._new_record(source, report_id, snapshot)
                atomic_bytes(stage / "candidate.json", canonical(record))
                candidate = {"report_id": report_id, "created_at": record["created_at"], "stage": stage.name}
                self._write_rotation(candidate, plan["victims"])
                (stage / "bundle").rename(target)
                sync_directory(target.parent)
                sync_directory(stage)
                result = self._resume_rotation(victims_verified=True, candidate_verified=True)
                record["state"] = "published"
                receipt = self.receipt(record, "created", result["catalog"])
                return {**receipt, "rotation": result["rotation"]}
            finally:
                if not self.cache_operation.exists() and stage.exists():
                    shutil.rmtree(stage)
                    sync_directory(stage.parent)

    def _prepare_cache_stage(self, stage, source, items, report_id, snapshot, total):
        atomic_bytes(stage / "operation.json", canonical({"schema": 1, "operation_id": stage.name,
                     "report_id": report_id, "reserved_bytes": total,
                     "pid": os.getpid(), "process_birth": process_birth(os.getpid())}))
        bundle = stage / "bundle"
        bundle.mkdir(mode=0o700)
        self._copy_bundle(stage, source, items, snapshot["files"])
        self._verify_bundle(bundle, snapshot["files"])
        for directory, _, _ in os.walk(bundle, topdown=False):
            sync_directory(directory)
        sync_directory(stage)
        sync_directory(stage.parent)

    def get(self, report_id):
        with self.locked(read_only=True) as exists:
            if not exists:
                raise ValueError("report store has no published reports")
            return self.receipt(self.record(identity(report_id)))

    def _export_records(self, keys):
        records = {}
        for key in keys:
            record = self.record(key)
            if record["state"] != "published":
                raise ValueError("only published snapshots can be exported")
            records[key] = record
        return records

    def _write_export(self, target, records):
        manifest = {"schema": 1, "reports": []}
        shortcuts = self.short_paths(records.values())
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("index.html", catalog.portable_index(records.values()))
            for key, record in records.items():
                snapshot = record["snapshot"]
                # Keep the content-addressed manifest, never the authoring
                # location, originating hostname or other private store fields.
                changed = {}
                manifest["reports"].append({"report_id": key, "snapshot": snapshot, "offline_files": changed})
                for name, info in sorted(snapshot["files"].items()):
                    source = self.root / "public" / key / name
                    member = "reports/" + key + "/" + name
                    if name.lower().endswith((".html", ".htm")) and self.config.base_url:
                        if info["bytes"] > rotation.MAX_PAGE_BYTES:
                            raise ValueError("HTML page exceeds offline export limit")
                        buf = io.BytesIO()
                        if read_file(source, info["bytes"], buf) != info:
                            raise ValueError("exported page differs from its manifest")
                        raw = buf.getvalue()
                        page = catalog.portable_page(raw, self.config.base_url, key, name, records, shortcuts)
                        if page != raw:
                            archive.writestr("originals/" + key + "/" + name, raw)
                            changed[name] = {"sha256": hashlib.sha256(page).hexdigest(), "bytes": len(page)}
                        archive.writestr(member, page)
                    else:
                        with archive.open(member, "w", force_zip64=info["bytes"] >= 2**30) as dest:
                            if read_file(source, info["bytes"], dest) != info:
                                raise ValueError("exported file differs from its manifest")
            archive.writestr("manifest.json", canonical(manifest))
        return sum(len(row["offline_files"]) for row in manifest["reports"])

    def export(self, report_id, output, *, include=()):
        """Save only explicitly named snapshots. No catalog, recency or retention changes."""
        keys = [identity(key) for key in (report_id, *include)]
        if len(keys) > MAX_EXPORT_REPORTS or len(set(keys)) != len(keys):
            raise ValueError(f"select up to {MAX_EXPORT_REPORTS} distinct reports to export")
        output = absolute_path(output)
        if output.suffix.lower() != ".zip" or output.parent.resolve().is_relative_to(self.root.resolve()):
            raise ValueError("choose a new ZIP file outside the report store")
        owned_directory(output.parent)
        if output.is_symlink() or output.exists():
            raise ValueError("export destination already exists")
        with self.locked(read_only=True, create=False) as exists:
            if not exists:
                raise ValueError("report store has no published reports")
            records = self._export_records(keys)
        file_count = sum(len(r["snapshot"]["files"]) for r in records.values())
        if file_count > MAX_EXPORT_FILES:
            raise ValueError("selection exceeds export file-count limit")
        with tempfile.TemporaryDirectory(prefix=".report-export-", dir=output.parent) as directory:
            temp = Path(directory) / "bundle.zip"
            with temp.open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                changed = self._write_export(stream, records)
                stream.flush()
                os.fsync(stream.fileno())
            digest = read_file(temp, temp.stat().st_size)
            with self.locked(read_only=True, create=False) as exists:
                if not exists or self._export_records(keys) != records:
                    raise ValueError("selected reports changed during export")
                os.link(temp, output)  # Atomic create, including if another writer just finished.
                sync_directory(output.parent)
        return {"state": "exported", "output": str(output), "report_ids": keys,
                "file_count": file_count, "relocated_pages": changed, **digest}

    def list(self, *, limit=50, cursor=None, project=None):
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("list limit must be between 1 and 200")
        project = text(project, 128, optional=True)
        with self.locked(read_only=True) as exists:
            return self._list(self.records() if exists else [], limit, cursor, project)

    def _list(self, inventory, limit, cursor, project):
        records = sorted((r for r in inventory if r["state"] == "published"
                          and (project is None or r["snapshot"]["project"] == project)),
                         key=lambda r: (r["created_at"], r["report_id"]), reverse=True)
        offset = 0
        if cursor:
            identity(cursor)
            matches = [i for i, r in enumerate(records) if r["report_id"] == cursor]
            if not matches:
                raise ValueError("inventory cursor is no longer present; restart listing")
            offset = matches[0] + 1
        rows = []
        for record in records[offset:offset + limit]:
            row = self.flatten(record)
            receipt = self.receipt(record)
            row.update({key: receipt[key] for key in ("url", "catalog_url", "project_url")})
            if "retention" in receipt:
                row["retention"] = receipt["retention"]
            rows.append(row)
        # An unfiltered list spans all projects. Individual unlabeled reports
        # still get their own distinct Uncategorized view in their receipts.
        links = self._navigation(project)
        if project is None:
            links["project_url"] = None
        return {"reports": rows, "next_cursor": rows[-1]["report_id"] if rows and offset + limit < len(records) else None,
                "total": len(records), **links}

    def delete(self, report_id):
        identity(report_id)
        with self.locked(create=False) as exists:
            if not exists:
                raise ValueError("report store is absent")
            self._delete_locked(self.record(report_id))
            if self.config.cache_rotation_enabled:
                self._forget_view(report_id)
            return {"report_id": report_id, "state": "deleted", "catalog": self.catalog_result()}

    def _delete_locked(self, record, *, reason=None, verified=False):
        public = self.root / "public" / record["report_id"]
        automatic = reason or record.get("deletion_reason") in ("expired", "rotated")
        if record["state"] == "deleted":
            if automatic:
                no_links(public)
                if public.exists():
                    raise ValueError("completed automatic expiry still has a public snapshot")
            self.remove_trash(record)
            return
        if record["state"] not in ("published", "deleting"):
            raise ValueError("uncommitted report needs explicit repair before deletion")
        if record["state"] == "published":
            if not verified:
                self.verify(record)
            record.update(state="deleting", trash_id=uuid.uuid4().hex)
            if reason is not None:
                record["deletion_reason"] = reason
            self.save(record)
        trash = self.root / "trash" / record["trash_id"]
        no_links(public); no_links(trash)
        public_exists, trash_exists = public.exists(), trash.exists()
        if (public_exists and trash_exists) or (automatic and not public_exists and not trash_exists):
            raise ValueError("ambiguous public/trash deletion state")
        if public_exists:
            public.rename(trash)
        sync_directory(public.parent); sync_directory(trash.parent)
        record.update(state="deleted", deleted_at=timestamp()); self.save(record)
        self.remove_trash(record)

    def _reap_removed(self, record, reason):
        report_id = record["report_id"]
        public = self.root / "public" / report_id
        trash = self.root / "trash" / record["trash_id"]
        if (record.get("deletion_reason") != reason or record["state"] != "deleted"
                or public.exists() or trash.exists()):
            raise ValueError("automatic removal has unfinished public or trash state")
        no_links(public); no_links(trash)
        sync_directory(public.parent); sync_directory(trash.parent)
        path = self.root / "metadata" / (report_id + ".json")
        path.unlink(); sync_directory(path.parent)

    @staticmethod
    def _expired_records(inventory, now):
        return sorted((record for record in inventory if record.get("deletion_reason") == "expired"
                       or (record["state"] == "published" and "expires_at" in record["snapshot"]
                           and record["snapshot"]["expires_at"] <= now)),
                      key=lambda record: (record["snapshot"]["expires_at"], record["report_id"]))

    def expire(self, *, apply=False, limit=100):
        if apply and self.config.cache_rotation_enabled:
            raise ValueError("report cache expiry is applied on publication or cache activation")
        if type(apply) is not bool:
            raise ValueError("expiry apply must be boolean")
        if type(limit) is not int or not 1 <= limit <= MAX_EXPIRY_BATCH:
            raise ValueError(f"expiry limit must be between 1 and {MAX_EXPIRY_BATCH}")
        result = {"applied": apply, "eligible_count": 0, "deferred": 0, "eligible": [], "expired": [], "failures": []}
        with self.locked(read_only=not apply, create=False) as exists:
            if not exists:
                return result
            due = self._expired_records(self.records(), timestamp())
            reserved = {report_id for report_id, _ in self.reservations()}
            eligible = [record for record in due if record["report_id"] not in reserved]
            selected = eligible[:limit]
            result.update(eligible_count=len(eligible), deferred=len(due) - len(eligible),
                          eligible=[self.flatten(record) for record in selected])
            if apply:
                for record in selected:
                    report_id = record["report_id"]
                    try:
                        self._delete_locked(record, reason="expired")
                        self._reap_removed(record, "expired")
                    except (OSError, ValueError) as error:
                        result["failures"].append({"report_id": report_id, "detail": str(error)[:1024]})
                    else:
                        result["expired"].append(report_id)
                result["catalog"] = self.catalog_result()
            return result

    def doctor(self):
        with self.locked(read_only=True) as exists:
            return self._doctor(exists)

    def _doctor(self, exists):
        if not exists:
            status, _ = self.capacity_status([], [])
            return {"store": "absent", "data_root": str(self.root), "base_url": self.config.base_url,
                    "delivery": "unconfigured" if self.config.base_url is None else "unchecked", "gaps": [],
                    "capacity": status, "expiry": {"eligible": 0, "deferred": 0}}
        owner = read_json(self.marker)
        cache = owner in (CACHE_OWNER, ACTIVATING_OWNER)
        records = self.records(); known = {r["report_id"] for r in records}
        gaps = [{"report_id": r["report_id"], "state": r["state"]} for r in records if r["state"] in ("prepared", "deleting")]
        gaps += [{"report_id": r["report_id"], "state": "missing_snapshot"} for r in records
                 if r["state"] == "published" and not (self.root / "public" / r["report_id"]).is_dir()]
        if cache:
            gaps.extend(self._view_gaps(records))
        if self.short_links.exists() or self.short_links.is_symlink():
            try:
                owned_directory(self.short_links)
                for digit in SHORT_GROUPS:
                    self._bindings(digit)
            except (OSError, ValueError):
                gaps.append({"state": "short_links_unavailable"})
        public = self.root / "public"
        for path in public.iterdir() if public.exists() else []:
            if path.name != "index.html" and not path.name.startswith(".write-") and path.name not in known:
                gaps.append({"unknown_public_member": path.name})
        stages = [p.name for p in (self.root / "staging").iterdir()] if (self.root / "staging").exists() else []
        expected_index = self._catalog_bytes(records)
        index = self.root / "public/index.html"
        no_links(index)
        try:
            current = read_file(index, len(expected_index))["sha256"] == hashlib.sha256(expected_index).hexdigest()
        except (FileNotFoundError, ValueError):
            current = False
        try:
            reservations = self.reservations()
            status, _ = self.capacity_status(records, reservations)
            reserved = {report_id for report_id, _ in reservations}
            now = timestamp()
            if cache:
                due = [r for r in records if r["state"] == "published"
                       and rotation.eligible_at(r, self.config.max_report_age_days) <= now]
            else:
                due = self._expired_records(records, now)
            deferred = sum(record["report_id"] in reserved for record in due)
            expiry = {"eligible": len(due) - deferred, "deferred": deferred}
        except (OSError, ValueError) as error:
            status = {"state": "unavailable", "detail": str(error)[:1024]}
            expiry = {"state": "unavailable"}
        return {"cache_rotation": {"active": cache,
                                   "pending": cache and (owner == ACTIVATING_OWNER or self.cache_operation.exists())},
                "store": "initialized", "data_root": str(self.root), "base_url": self.config.base_url,
                "published": sum(r["state"] == "published" for r in records), "gaps": gaps,
                "staging": stages, "trash": [p.name for p in (self.root / "trash").iterdir()] if (self.root / "trash").exists() else [],
                "capacity": status, "expiry": expiry,
                "catalog": "current" if current else "stale"}

    @staticmethod
    def _repair_unreserved_stage(stage):
        if not re.fullmatch(r"[0-9a-f]{32}", stage.name) or not stage.is_dir() or stage.is_symlink():
            return False
        owned_directory(stage)
        members = list(stage.iterdir())
        if members:
            # A process may die during the first atomic write, before the
            # reservation exists. No publisher can still write it under this lock.
            member = members[0]
            stat_info = member.lstat()
            if (len(members) != 1 or not re.fullmatch(r"\.write-[0-9a-f]{32}", member.name)
                    or not stat.S_ISREG(stat_info.st_mode) or stat_info.st_uid != os.getuid()):
                return False
            member.unlink()
        stage.rmdir()
        sync_directory(stage.parent)
        return True

    def repair(self, *, apply=False):
        preview = self.doctor()
        if not apply or preview["store"] == "absent":
            return {"applied": False, "preview": preview}
        repaired = []
        recovery = None
        with self.locked(create=False, cache_admin=True):
            owner = read_json(self.marker)
            self._require_writer(owner, repair=True)
            if owner == ACTIVATING_OWNER or (owner == CACHE_OWNER and self.cache_operation.exists()):
                recovery = self._resume_rotation()
                repaired.append(recovery["state"])
            for record in self.records():
                if record["state"] == "prepared" and (self.root / "public" / record["report_id"]).exists():
                    self.verify(record); record["state"] = "published"; self.save(record)
                    repaired.append(record["report_id"])
            active_reports = set()
            for stage in (self.root / "staging").iterdir():
                if self._repair_unreserved_stage(stage):
                    repaired.append("empty-staging:" + stage.name)
                    continue
                operation = read_json(stage / "operation.json")
                if (operation.get("schema") != 1 or operation.get("operation_id") != stage.name
                        or not re.fullmatch(r"[0-9a-f]{32}", stage.name)
                        or type(operation.get("pid")) is not int or operation["pid"] <= 0
                        or not isinstance(operation.get("process_birth"), str)):
                    raise ValueError("unrecognized staging operation; no cleanup attempted")
                identity(operation.get("report_id"))
                if owner == CACHE_OWNER or process_birth(operation["pid"]) != operation["process_birth"]:
                    files_under(stage, 10003); shutil.rmtree(stage)
                    sync_directory(stage.parent)
                    repaired.append("staging:" + stage.name)
                else:
                    active_reports.add(operation["report_id"])
            for record in self.records():
                if (record["state"] == "prepared" and record["report_id"] not in active_reports
                        and not (self.root / "public" / record["report_id"]).exists()):
                    # No report became public and no publisher can still commit
                    # this reservation. Explicit repair releases its capacity.
                    (self.root / "metadata" / (record["report_id"] + ".json")).unlink()
                    sync_directory(self.root / "metadata")
                    repaired.append("unpublished:" + record["report_id"])
            for record in self.records():
                if record["state"] == "deleting":
                    self._delete_locked(record)
                    repaired.append(record["report_id"])
                elif record["state"] == "deleted":
                    trash = self.root / "trash" / record["trash_id"]
                    if trash.exists() or trash.is_symlink():
                        self._delete_locked(record)
                        repaired.append("trash:" + record["trash_id"])
            catalog_state = self.catalog_result()
        result = {"applied": True, "repaired": repaired, "catalog": catalog_state, "remaining": self.doctor()}
        if recovery is not None:
            result["cache_recovery"] = {
                key: recovery[key] for key in ("state", "committed_report_id", "rotation") if key in recovery
            }
        return result
