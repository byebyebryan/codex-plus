"""Retention planning and read-only link impact for an opted-in report cache."""

from collections import Counter
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urljoin, urlsplit


MAX_PAGE_BYTES = 32 * 1024 * 1024
MAX_SCAN_BYTES = 512 * 1024 * 1024
MAX_PAGES = 10_000
MAX_REFERENCES = 250_000
MAX_PAIRS = 10_000
MAX_URL_CHARS = 64 * 1024


def eligible_at(record, max_age_days):
    published = datetime.fromisoformat(record["created_at"]).astimezone(timezone.utc)
    age = published + timedelta(days=max_age_days)
    deadline = record["snapshot"].get("expires_at")
    age = age.isoformat(timespec="microseconds")
    return min(age, deadline) if deadline is not None else age


def byte_count(record):
    return sum(file["bytes"] for file in record["snapshot"]["files"].values())


def plan(config, inventory, status, now, last_view, *, incoming_bytes=None):
    """Select age victims first and use LRU only when hard capacity is exceeded."""
    counts = status["reports"]
    sizes = status["bytes"]
    count = counts["used"] + counts["reserved"] + (incoming_bytes is not None)
    size = sizes["used"] + sizes["reserved"] + (incoming_bytes or 0)
    victims = []

    def select(record, reason):
        nonlocal count, size
        amount = byte_count(record)
        victims.append({"report_id": record["report_id"], "created_at": record["created_at"],
                        "reason": reason, "bytes": amount})
        count -= 1
        size -= amount

    published = [r for r in inventory if r["state"] == "published"]
    age_order = sorted(published, key=lambda r: (eligible_at(r, config.max_report_age_days), r["report_id"]))
    retained = []
    for record in age_order:
        if eligible_at(record, config.max_report_age_days) <= now:
            select(record, "age")
        else:
            retained.append(record)

    count_limit, size_limit = counts["limit"], sizes["limit"]
    if count > count_limit or size > size_limit:
        count_target = max(incoming_bytes is not None, count_limit - (count_limit + 19) // 20)
        size_target = max(incoming_bytes or 0, size_limit - (size_limit + 19) // 20)
        for record in sorted(retained, key=lambda r: (last_view(r), r["created_at"], r["report_id"])):
            if count <= count_target and size <= size_target:
                break
            select(record, "capacity")
    if count > count_limit or size > size_limit:
        raise ValueError("report cache cannot fit within its hard limits; inspect doctor/repair")
    return {"victims": victims, "projected": {"reports": count, "bytes": size},
            "limits": {"reports": count_limit, "bytes": size_limit, "max_age_days": config.max_report_age_days}}


class _References(HTMLParser):
    """Collect static targets before resolving them against the first base href."""

    def __init__(self, remaining):
        super().__init__()
        self.base = None
        self.targets = []
        self.remaining = remaining

    def add(self, kind, value):
        if value is None:
            return
        if value.lstrip()[:5].lower() == "data:":
            return
        if len(value) > MAX_URL_CHARS:
            raise _Limit("url")
        if self.remaining <= 0:
            raise _Limit("references")
        self.remaining -= 1
        self.targets.append((kind, value.strip()))

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "base" and self.base is None and fields.get("href") is not None:
            if len(fields["href"]) > MAX_URL_CHARS:
                raise _Limit("url")
            self.base = fields["href"]
        if tag in ("a", "area"):
            self.add("link", fields.get("href"))
        if tag in ("img", "script", "source", "video", "audio", "iframe", "embed", "frame", "input"):
            self.add("resource", fields.get("src"))
        if tag == "video":
            self.add("resource", fields.get("poster"))
        if tag == "object":
            self.add("resource", fields.get("data"))
        if tag == "link" and {"stylesheet", "icon", "preload"}.intersection(
                (fields.get("rel") or "").lower().split()):
            self.add("resource", fields.get("href"))


class _Limit(Exception):
    pass


def _origin(url):
    return url.scheme, url.hostname, url.port if url.port is not None else (443 if url.scheme == "https" else 80)


def library_path(home, url, short_paths=None):
    """Return a library-relative URL path, or None for another site or route."""
    try:
        if url.username is not None or _origin(url) != _origin(home):
            return None
        if short_paths and url.path in short_paths:
            return short_paths[url.path]
        prefix = unquote(home.path, errors="strict")
        path = unquote(url.path, errors="strict")
    except ValueError:
        return None
    if path == prefix.rstrip("/"):
        return ""
    return path[len(prefix):] if path.startswith(prefix) else None


def resolve_member(path, reports):
    # Resolve URLs only into known manifest members. Never turn a link into
    # a filesystem path or use it to initiate an HTTP request.
    if not path:
        return None
    key, _, name = path.partition("/")
    if key not in reports:
        return None
    files = reports[key]["snapshot"]["files"]
    if name in files:
        return key, name
    directory = name.rstrip("/") + "/" if name else ""
    for index in ("index.html", "index.htm"):
        if directory + index in files:
            return key, directory + index
    return None


class StaticLinks:
    """Bounded walk from snapshot entrypoints through local HTML members."""

    def __init__(self, base_url, inventory, read_html, short_paths=None):
        self.base_url = base_url
        self.home = urlsplit(base_url) if base_url else None
        self.reports = {r["report_id"]: r for r in inventory if r["state"] == "published"}
        self.read_html = read_html
        self.short_paths = short_paths
        self.gaps = Counter()
        self.pages = self.size = 0
        self.remaining = MAX_REFERENCES

    def _page(self, key, name, file):
        if self.pages >= MAX_PAGES:
            raise _Limit("pages")
        self.pages += 1
        if file["bytes"] > MAX_PAGE_BYTES:
            self.gaps["large_page"] += 1
            return
        if self.size + file["bytes"] > MAX_SCAN_BYTES:
            raise _Limit("bytes")
        self.size += file["bytes"]
        parser = _References(self.remaining)
        try:
            parser.feed(self.read_html(key, name, file))
            parser.close()
            location = self.base_url + key + "/" + quote(name)
            base = urljoin(location, parser.base or "")
        except (OSError, ValueError, AssertionError, RecursionError):
            self.gaps["unreadable_page"] += 1
            return
        finally:
            self.remaining = parser.remaining
        for kind, href in parser.targets:
            # A fragment normally stays on this page, but a base element
            # can send it to a different snapshot.
            if not parser.base and (not href or href.startswith("#")):
                continue
            try:
                url = urlsplit(urljoin(base, href))
            except ValueError:
                continue
            resolved = resolve_member(library_path(self.home, url, self.short_paths), self.reports)
            if resolved:
                yield kind, *resolved

    def references(self, key):
        snapshot = self.reports[key]["snapshot"]
        pending = [snapshot["entrypoint"]]
        seen = set(pending)
        while pending:
            name = pending.pop()
            for kind, target, path in self._page(key, name, snapshot["files"][name]):
                if target != key:
                    yield target, name, kind
                elif path.lower().endswith((".html", ".htm")) and path not in seen:
                    seen.add(path)
                    pending.append(path)


def impact(base_url, inventory, victims, read_html, short_paths=None):
    """Find one example per surviving report and outgoing snapshot pair."""
    scan = StaticLinks(base_url, inventory, read_html, short_paths)
    outgoing = {row["report_id"]: row for row in victims}
    for row in victims:
        row["referenced_by"] = []
    affected = pairs = 0
    if outgoing and not base_url:
        scan.gaps["no_base_url"] += 1
    elif outgoing:
        try:
            for key in sorted(scan.reports.keys() - outgoing.keys()):
                found = set()
                for target, name, kind in scan.references(key):
                    if target not in outgoing or target in found:
                        continue
                    if pairs >= MAX_PAIRS:
                        raise _Limit("pairs")
                    outgoing[target]["referenced_by"].append({
                        "report_id": key, "title": scan.reports[key]["snapshot"]["title"],
                        "page": name, "kind": kind,
                    })
                    if not found:
                        affected += 1
                    found.add(target)
                    pairs += 1
        except _Limit as limit:
            scan.gaps[str(limit) + "_limit"] += 1
    return {"state": "partial" if scan.gaps else "complete", "gaps": dict(scan.gaps),
            "affected_reports": affected, "affected_pairs": pairs,
            "pages_examined": scan.pages, "bytes_considered": scan.size}
