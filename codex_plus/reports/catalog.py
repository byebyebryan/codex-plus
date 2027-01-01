"""One portable report index with ordinary links and enhanced navigation."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import posixpath
import re
from urllib.parse import quote, unquote, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree
from zlib import crc32

from . import rotation


STYLE = Path(__file__).with_suffix(".css").read_text(encoding="utf-8")
SCRIPT = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")


# Earlier publishers can remain connected across an independent server upgrade.
# Only the generated public index determines which entries appear.
PREVIOUS_HEAD = b'<!doctype html><html lang="en"><head><meta charset="utf-8">'


def relative_url(record):
    parts = record["entrypoint"].split("/")
    if parts[-1] == "index.html":
        return record["report_id"] + "/" + "".join(quote(p, safe="") + "/" for p in parts[:-1])
    return record["report_id"] + "/" + "/".join(quote(p, safe="") for p in parts)


def project_fragment(project):
    return "#project=" + quote(project, safe="") if project is not None else "#uncategorized=1"


def publication_label(value):
    try:
        date = datetime.fromisoformat(value)
        if date.tzinfo is not None:
            return date.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        pass
    return value


def _count(number, word="report"):
    return f"{number} {word}" + ("" if number == 1 else "s")


def _size(size):
    for power, unit in enumerate(("B", "KiB", "MiB", "GiB", "TiB", "PiB")):
        scale = 1024 ** power
        if size < scale * 1024 or unit == "PiB":
            hundredths = (size * 100 + scale // 2) // scale
            value = f"{hundredths // 100:,}.{hundredths % 100:02}".rstrip("0").rstrip(".")
            return f"{value} {unit}"


def _usage(count, usage):
    if usage is None:
        return ""
    size, byte_limit, report_limit = usage

    def gauge(label, used, limit, display):
        detail = f"{display(used)} / {display(limit)}"
        # Keep the actual totals visible if the owner has lowered a quota.
        return (f'<label><span>{label}</span><strong>{detail}</strong>'
                f'<meter min="0" max="{limit}" value="{min(used, limit)}" '
                f'aria-label="{label}" aria-valuetext="{detail}">{detail}</meter></label>')

    return ('<div class="usage" role="group" aria-label="Published report usage">'
            + gauge("Storage", size, byte_limit, _size)
            + gauge("Reports", count, report_limit, lambda n: f"{n:,}") + '</div>')


def _row(record, rank):
    # Keep the publisher's total order, including ties below browser date precision.
    href = escape(relative_url(record))
    title = escape(record["title"])
    date = escape(record["created_at"])
    display = escape(publication_label(record["created_at"]))
    expiry = record.get("expires_at")
    temporary = (f'<time class="expires" datetime="{escape(expiry)}">'
                 f'Temporary through {escape(publication_label(expiry))}</time>' if expiry else "")
    return (f'<li class="entry" data-rank="{rank}">'
            f'<a class="title" href="{href}">{title}</a>'
            f'<time datetime="{date}">Published {display}</time>{temporary}</li>')


def _inventory(records):
    groups = defaultdict(list)
    ordered = sorted(records, key=lambda r: (r["created_at"], r["report_id"]), reverse=True)
    for rank, record in enumerate(ordered):
        groups[record.get("project")].append((rank, record))

    options = [f'<option value="">All projects ({len(records)})</option>']
    links = []
    sections = []
    for number, (project, reports) in enumerate(groups.items()):
        # Keep a project's accent across publications, filtering and different
        # stores. Labels remain authoritative when two projects share a color.
        tone = crc32(project.encode()) % 16 if project is not None else "neutral"
        label = escape(project if project is not None else "Uncategorized (no project)")
        key = escape("p:" + project if project is not None else "u:")
        rows = "".join(_row(record, rank) for rank, record in reports)
        anchor = f"group-{number}"
        fragment = escape(project_fragment(project))
        sections.append(
            f'<section class="project-group" data-project="{key}" data-tone="{tone}" id="{anchor}" '
            f'aria-labelledby="project-{number}"><h3 id="project-{number}">'
            f'<a id="{fragment[1:]}" href="{fragment}">{label}</a>'
            f'<span class="group-count">{_count(len(reports))}</span></h3><ul>{rows}</ul></section>')
        # Short local targets work in static viewers with scripting disabled.
        links.append((project, f'<a class="project" data-tone="{tone}" data-key="{key}" href="#{anchor}">'
                               f'<span>{label}</span><small>{len(reports)}</small></a>',
                      f'<option value="{key}">{label} ({len(reports)})</option>'))

    links.sort(key=lambda item: (item[0] is None, (item[0] or "").casefold(), item[0]))
    options.extend(option for _, _, option in links)
    directory = "".join(link for _, link, _ in links)
    return directory, "".join(options), "".join(sections), len(groups)


_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer">
<link rel="icon" href="data:,">"""
LIBRARY_V1_HEAD = (_HEAD + "<title>Report library</title>\n<style>").encode()
LIBRARY_V2_HEAD = (_HEAD + '<title>Report library</title><meta name="report-library" content="2">\n<style>').encode()
PREVIOUS_HEADS = (PREVIOUS_HEAD, LIBRARY_V1_HEAD, LIBRARY_V2_HEAD)


def message(title, description, home=None):
    """Small non-listing landing page, also used for missing report URLs."""
    link = f'<p><a href="{escape(home)}">Browse the report library →</a></p>' if home else ""
    return (f"""{_HEAD}<title>{escape(title)}</title>
<style>html{{color-scheme:light dark;font:17px/1.55 system-ui,sans-serif}}
main{{max-width:34rem;margin:14vh auto;padding:0 1.2rem}}a{{text-underline-offset:.2em}}</style>
</head><body><main><h1>{escape(title)}</h1><p>{escape(description)}</p>{link}</main></body></html>\n""").encode()


def portable_index(records):
    """The archive has no web server to turn directory URLs into index files."""
    items = []
    for record in records:
        snap = record["snapshot"]
        href = f'reports/{record["report_id"]}/{quote(snap["entrypoint"])}'
        project = escape(snap.get("project") or "Uncategorized")
        items.append(f'<li><a href="{href}">{escape(snap["title"])}</a><br><small>{project}</small></li>')
    return (f"""{_HEAD}<title>Saved reports</title>
<style>html{{color-scheme:light dark;font:17px/1.55 system-ui,sans-serif}}
main{{max-width:38rem;margin:8vh auto;padding:0 1.2rem}}li{{margin:1rem 0}}
a{{text-underline-offset:.2em}}small{{opacity:.8}}</style></head>
<body><main><h1>Saved reports</h1><p>Open a saved copy below. Other links, scripts and
external assets may still need a connection.</p><ol>{''.join(items)}</ol></main></body></html>\n""").encode()


class _PortablePage(HTMLParser):
    """Change only start tags with relocated URLs. Ignore script text and comments."""

    def __init__(self, text):
        super().__init__()
        self.text = text
        self.tags = []
        self.base = None
        self.source_line = 1
        self.line_start = 0
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "base" and self.base is None:
            self.base = dict(attrs).get("href")
            if self.base and len(self.base) > rotation.MAX_URL_CHARS:
                raise ValueError("HTML base URL exceeds export limit")
        if not any(name in ("href", "src", "poster") or (tag == "object" and name == "data")
                   for name, _ in attrs):
            return
        if len(self.tags) >= rotation.MAX_REFERENCES:
            raise ValueError("HTML link count exceeds export limit")
        line, col = self.getpos()
        while self.source_line < line:
            self.line_start = self.text.index("\n", self.line_start) + 1
            self.source_line += 1
        self.tags.append((self.line_start + col, self.get_starttag_text(), tag, attrs))

    def render(self, base_url, key, name, reports, short_paths):
        location = base_url + key + "/" + quote(name)
        base = urljoin(location, self.base or "")
        home = urlsplit(base_url)
        directory = posixpath.dirname(f"reports/{key}/{name}")

        def relocate(raw):
            if raw is None or raw[:5].lower() == "data:" or (not self.base and (not raw or raw.startswith(("#", "?")))):
                return raw
            if len(raw) > rotation.MAX_URL_CHARS:
                raise ValueError("HTML reference exceeds export limit")
            url = urlsplit(urljoin(base, raw))
            library_path = rotation.library_path(home, url, short_paths)
            member = rotation.resolve_member(library_path, reports)
            if member:
                dest = "reports/" + member[0] + "/" + member[1]
            elif library_path in ("", "index.html"):
                return posixpath.relpath("index.html", directory)
            else:
                # Keep references outside the selected set online. No linked
                # content is fetched or silently added to the export.
                return url.geturl() if url.scheme in ("http", "https") else raw
            path = quote(posixpath.relpath(dest, directory))
            return urlunsplit(("", "", path, url.query, url.fragment))

        parts = []
        cursor = 0
        expanded = len(self.text)
        for start, original, tag, attrs in self.tags:
            rewritten = []
            for attr, value in attrs:
                if tag == "base" and attr == "href":
                    continue
                if attr in ("href", "src", "poster") or (tag == "object" and attr == "data"):
                    value = relocate(value)
                rewritten.append((attr, value))
            if rewritten == attrs:
                continue
            fields = "".join(" " + k + (f'="{escape(v)}"' if v is not None else "") for k, v in rewritten)
            replacement = "<" + tag + fields + ("/>" if original.endswith("/>") else ">")
            expanded += len(replacement) - len(original)
            if expanded > rotation.MAX_PAGE_BYTES * 2:
                raise ValueError("expanded HTML exceeds export limit")
            parts.extend((self.text[cursor:start], replacement))
            cursor = start + len(original)
        parts.append(self.text[cursor:])
        return "".join(parts).encode()


def portable_page(data, base_url, key, name, reports, short_paths=None):
    if not base_url:
        return data
    try:
        return _PortablePage(data.decode()).render(base_url, key, name, reports, short_paths)
    except (AssertionError, RecursionError, ValueError) as error:
        raise ValueError("cannot relocate links in the selected HTML page") from error


def render(records, enabled=True, *, max_age_days=None, usage=None):
    if not enabled:
        return message("Reports", "Open a report using its direct link.")

    directory, options, sections, projects = _inventory(records)
    empty = "No reports match these filters." if records else "This library has no reports yet."
    policy = ""
    if max_age_days is not None:
        age = _count(max_age_days, "day")
        policy = (f"<p>Reports become eligible for removal after {age}. "
                  "Temporary deadlines or storage limits can remove them sooner.</p>")
    return f"""{_HEAD}<title>Report library</title><meta name="report-library" content="3">
<style>{STYLE}</style></head>
<body id="top"><a class="skip" href="#feed">Skip to reports</a>
<header class="mast">
  <h1><a href="./"><svg aria-hidden="true" viewBox="0 0 36 36" fill="currentColor">
    <rect x="1" y="5" width="8" height="27" rx="2"/>
    <rect x="12" y="2" width="8" height="30" rx="2" opacity=".7"/>
    <rect x="22" y="7" width="8" height="25" rx="2" transform="rotate(-13 22 7)"/>
    <path d="M3 12h4m7 13h4m8-12 4-1" stroke="var(--paper)" stroke-width="2"/>
  </svg>Report library</a></h1>
  <div class="search enhanced" role="search">
    <input id="search" type="search" placeholder="Search by title or project"
      aria-label="Search by title or project" autocomplete="off" spellcheck="false">
    <kbd aria-hidden="true">/</kbd>
    <button id="clear-search" type="button" aria-label="Clear search" hidden>×</button>
  </div>
  {_usage(len(records), usage)}
</header>
<main>
  <aside>
    <div class="heading"><h2>Projects <span>{projects}</span></h2>
      <select class="enhanced" id="sort" aria-label="Sort project directory">
        <option value="name">A–Z</option><option value="recent">Recent</option>
        <option value="size">Count</option>
      </select>
    </div>
    <nav id="projects" aria-label="Browse projects">
      <a class="project enhanced" data-key="" href="./"><span>All projects</span><small>{len(records)}</small></a>
      {directory}
    </nav>
    <div class="picker"><select id="project" aria-label="Filter reports by project">{options}</select></div>
  </aside>
  <div id="feed" tabindex="-1">
    <div class="heading">
      <h2 id="scope" tabindex="-1">Reports by project</h2>
      <nav id="views" class="enhanced" aria-label="Report view">
        <a data-view="latest" href="./">Latest</a>
        <a data-view="projects" href="#view=projects">By project</a>
      </nav>
      <p class="enhanced" id="count" role="status"></p>
      <button id="clear" type="button" hidden>Clear filters</button>
    </div>
    <p id="empty"{' hidden' if records else ''}>{empty}</p>
    <div id="results">{sections}</div>
    <nav id="pages" aria-label="Report pages" hidden></nav>
  </div>
</main>
<footer>{policy}<a href="#top">Back to top ↑</a></footer>
<script>{SCRIPT}</script></body></html>
""".encode()


def previous_view(data, *, max_age_days=None, measure=None):
    """Render an earlier public directory in memory without adding entries."""
    if data.startswith((LIBRARY_V1_HEAD, LIBRARY_V2_HEAD)):
        start = b'<div id="results">'
        end = b'</div>\n    <nav id="pages"'
    elif data.startswith(PREVIOUS_HEAD):
        start = b'<p id="empty" hidden>No reports match these filters.</p>'
        end = b"</main><script>\nconst search = document.querySelector('#search');"
    else:
        return None
    head, found, body = data.partition(start)
    groups, closed, _ = body.partition(end)
    count = re.search(rb'<select id="project"(?: aria-label="Filter reports by project")?>'
                      rb'<option value="">All projects \(([0-9]{1,5})\)</option>', head)
    if not count or not found or not closed or b"<!" in groups:
        return None
    # The emitted sections are balanced XML with escaped text. Never copy the
    # old document's markup, scripts, or arbitrary destinations into the page.
    records = []
    try:
        for section in ElementTree.fromstring(b"<groups>" + groups + b"</groups>"):
            key = section.attrib["data-project"]
            if (section.tag != "section" or section.get("class") != "project-group"
                    or not (key == "u:" or key.startswith("p:"))):
                return None
            for row in section.findall("./ul/li"):
                link = row.find("a")
                times = row.findall("time")
                if link is None or not link.text or len(times) not in (1, 2):
                    return None
                href = link.attrib["href"]
                identity, slash, path = href.partition("/")
                if not slash or not re.fullmatch("[0-9a-f]{64}", identity):
                    return None
                entry = unquote(path, errors="strict")
                if not entry or entry.endswith("/"):
                    entry += "index.html"
                if any(part in ("", ".", "..") for part in entry.split("/")):
                    return None
                item = {"report_id": identity, "entrypoint": entry, "title": link.text,
                        "project": None if key == "u:" else key[2:],
                        "created_at": times[0].attrib["datetime"]}
                if len(times) == 2:
                    item["expires_at"] = times[1].attrib["datetime"]
                if relative_url(item) != href:
                    return None
                records.append(item)
    except (ElementTree.ParseError, KeyError, ValueError):
        return None
    if len(records) != int(count[1]) or len({r["report_id"] for r in records}) != len(records):
        return None
    return render(records, max_age_days=max_age_days, usage=measure(records) if measure else None)
