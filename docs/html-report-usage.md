<a id="using-the-html-report-component"></a>

# Publish an HTML report

A chart beside its data or two versions of an export are easier to read in
a browser. Configure a report address for your Codex environment and use it
for reports whose intended audience can access that address.

## Use it from Codex

Ask for an HTML or browser report, or invoke `$html-report` directly. A
Codex home with a browser-report preference can choose the same workflow
for work that benefits from a chart, side-by-side evidence, or an interactive
view. Ask for Markdown, chat, or a local-only HTML export when you need that
delivery.

> Show the same book in both export formats side by side. Publish the
> comparison with my other reading-list reports and give me the link.

When the configured report audience is authorized, Codex verifies publication
and links the exact snapshot in its answer. Open the report to compare the
same record in both formats. Ask “Update the comparison with the third export
format” to continue the review. A changed report has a new snapshot URL, and
the project view links earlier snapshots while they remain in the store.

## From export to browser

1. **Prepare the export.** Codex creates the HTML and collects its assets.
2. **Publish a snapshot.** The publisher stores a copy under a stable link. A project label groups related reports.
3. **Check delivery.** Codex can compare the served HTML with the saved copy.
4. **Open the report.** Follow the link from a browser that can reach the report host.

Choose the report address from the reader’s side. Use a hostname the viewing
browser can reach, including when Codex runs over SSH and the browser runs
on your laptop.

[Set up reporting](getting-started.md#set-up-reporting) · [Agent installation guide](manage-agent.md) · [Verified artifacts and MCP](#verified-artifacts-and-optional-mcpplugin-loading).

## Publish and find reports

### Publish an export

```sh
codex-plus-report --json publish --source /absolute/report-export --title "Exporter comparison" --project "reading-list" --check-delivery
```

Use `codex-plus-report` when it is on PATH, or `scripts/codex-plus-report`
from source. A directory export uses `index.html` by default. Select another
relative HTML file with `--entrypoint`. Include only intended files. The
publisher rejects symlinks, escaping paths and special files.

Publishing the same files, entrypoint, title and project reuses the snapshot.
Changing any of them creates a new immutable link. The conventional store is `~/.local/share/codex-plus/reports`.
Moving or deleting your export leaves the stored copy accessible. Ordinary
reports stay until you select them for deletion when cache rotation is disabled.
With opted-in cache rotation, a publish may remove reports past their effective
age/expiry deadline or least-recently-used reports to stay within the configured
quotas. An identical publication to an unexpired resident reuses its URL without
rotating the store. If that resident is already due by age or `expires_at`, the
identical retry errors and does not rotate; publish a fresh snapshot instead.

### Read the receipt

A report can be safely stored even when the server is down. If the link
doesn’t open, ask “Check delivery for this report” to see how far it got.

| Result | What it tells you |
| --- | --- |
| Publication | The store holds the snapshot. If hosting is unconfigured or unreachable, the copy is still there. A later configuration can supply its URL. |
| Catalog | An enabled index links the report under its project. A catalog update failure preserves the previous index and the stored report. |
| Server startup | When enabled, automatic startup records whether the publisher started or reused its server. A startup failure leaves the snapshot in place and reports the hosting problem. |
| Delivery | `--check-delivery` verifies the HTML bytes and identifies the check location. Open the link separately on your viewing desktop. |

### Find and share earlier reports

```sh
codex-plus-report list
codex-plus-report --json list --project "reading-list"
codex-plus-report get FULL_REPORT_ID --check-delivery
codex-plus-report doctor --check-hosting
```

Share **`delivery.verified_short_url`** when the checked receipt includes it.
Otherwise share the verified **`url`**. Both open the exact snapshot. The
full `url` remains the base for links to individual files in the bundle.
Open the **library** (`catalog_url`, usually `/reports/`) to find other work
on this host. A **project link** (`project_url`) opens the current reports
for one label.

- **Storage and Reports** show the total size of published files and the
  number of published snapshots against this store's configured limits.
  The gauges stay constant while you search or filter. Run `doctor` to
  check reservations, pending cleanup and metadata capacity separately.
- **Latest** shows the newest publications across projects, grouped by
  UTC day, 18 at a time. Select the project label beside a title to see
  its reports. Each label matches its directory marker. Colors can repeat.
  Sort the directory by name, latest activity or report count. On a phone,
  use the project picker above the list.
- **By project** shows up to three recent reports for each project, with
  18 projects per page. Search narrows the list before grouping. The project
  with the newest match comes first. Select its heading to see all matches.
  **All projects** returns to the chosen overview. Bookmark `/reports/#view=projects`
  to open the grouped view directly.
- Press `/` to search by title or project. Search within a project by
  selecting it first. Esc clears the search box. **Clear filters** clears
  both the search and the project selection.
- Bookmark a view such as `/reports/#project=reading-list&search=export&page=2`.
  The view, project, search and page travel in the URL fragment. Back and reload
  restore the view. With JavaScript disabled, follow the directory links
  to the full list of reports grouped by project.

Reuse the same project label, including capitalization, across sessions. A
repository name is a convenient default. A missing project shows zero matches.
`#uncategorized=1` selects unlabeled reports even if a project is also named
`Uncategorized`. Each host has its own library.

### Short report links

With the built-in server and library enabled, a link such as
`http://library.example:8787/r/42bc5fd60a31` redirects to the registered
start page. This works even when the page lives several directories inside
the export. The browser displays the full URL after the redirect, so relative
links, images and stylesheets still resolve from that page. Query parameters
and fragments travel with the link.

MCP checks delivery on publish by default. For an earlier report, use
`report_get` with `check_delivery=true` or run the `get` command above.
The readable result shows the verified short address when available.
The JSON receipt keeps the full URL and report ID. Unchecked inventory
reads make no network requests. Always use the full ID for owner commands.

On upgrade, restart the owned report server once to enable the route and
register existing reports. A publisher that was already connected may still
return full links until it reconnects. For reports it added after the restart,
run `codex-plus-report catalog-rebuild` with the new release to register
short links without republishing. Static hosting and earlier servers can keep
serving ordinary snapshot links. The short address expires with the report.
Keep the private `short-links/` directory with store backups so previously
issued names stay reserved across removals and restores.

### Link back from a new report

Before exporting, use `report_list(project="reading-list", limit=1)` or run
`codex-plus-report --json list --project "reading-list" --limit 1`. The top-level
`catalog_url` and `project_url` give the destinations even before the first
publication. An unfiltered list has no single project, so its top-level
`project_url` is null. Both links are null if hosting or the catalog is disabled.
These are configured destinations. Check delivery separately.

For a report you are writing, a path like **Reports / reading-list / Exporter
comparison** in the header or footer lets readers return to either view.
Link the first two labels with the supplied URLs. Use an existing menu in a
full-screen view. Omit unavailable links. The publisher preserves the submitted
files byte for byte, including existing exports without this navigation.

For a comparison, link earlier reports in the new HTML and open the snapshots
in separate tabs. Reports that share a label remain individual snapshots with
their original links. You choose which reports to compare.

### Save a portable copy

Preview.40 adds an owner-only ZIP export. Choose a published
report by its full ID from the list. Repeat `--include` for each additional
snapshot you want to keep with it.

```sh
codex-plus-report --json list --project reading-list
codex-plus-report export "$report_id" --include "$comparison_id" \
  --output "$HOME/reading-list.zip"
```

Use a new absolute ZIP path outside the store in an existing directory you
own that others cannot write to. The command saves up to 32 distinct reports
and 10,000 files per selection. It checks each file against its snapshot,
then checks that the selected records still match before creating the final
file. An existing file is never replaced. The export skips server startup,
view tracking and cache rotation. Earlier authoring directories are optional.

Extract the ZIP and open `index.html`. With a configured library URL, the
export relocates static HTML links and common embedded resources between
selected snapshots. Library and project links lead to the saved index.
Unselected reports stay outside the ZIP. Links to them still need the
original host and a resident copy. A store without a base URL keeps the
original page links. Test important interactions offline before relying on
an archive. JavaScript-generated URLs, CSS references, media source sets and
external services can still depend on the network or an HTTP origin.

The `reports/` directory holds the browsable copies. For a changed page,
`originals/` holds the original HTML at the same relative path.
`manifest.json` records each original snapshot and its file digests, plus
the digests of the relocated pages under `offline_files`. Hosted HTML must
be UTF-8 and at most 32 MiB per page. Keep the ZIP with the intended
audience. It contains the selected files, including their existing scripts,
and survives cache cleanup.

### Delete and repair

```sh
codex-plus-report delete FULL_REPORT_ID
codex-plus-report repair
codex-plus-report repair --apply
codex-plus-report catalog-rebuild
```

- **Delete** selects one report. If physical trash removal is interrupted, retry that deletion or apply repair. Remaining trash reserves capacity, and the store refuses republication of that identity until cleanup finishes, including during another copy.
- **Repair** previews the changes. Applying it finishes verified prepared publications, retries exact interrupted deletions and clears positively identified abandoned staging. It releases an unpublished prepared record once both the public snapshot and active publisher are absent. Active copies, unknown directories, source files and other reports are preserved.
- **Rebuild the catalog** to restore the index from stored reports after an indexing failure.

### Check capacity and expire temporary reports

`codex-plus-report doctor` shows used, reserved, limit and remaining values
for stored reports, payload bytes and metadata identities. It warns when any
of these reaches 80 percent, including reservations. An outstanding copy
reserves capacity, and unfinished trash still counts as used. The metadata
identity limit also counts manual deletion history. The expiry section shows
how many reports are eligible and how many are deferred by reserved copies.

Choose a deadline only for a report whose readers can use a temporary link.
Pass an absolute date and time with a timezone offset, or supply `expires_at`
when calling `report_publish` through MCP. The receipt and catalog display its
UTC deadline. The deadline is when cleanup becomes eligible. The file can
remain readable until cleanup runs, so use audience controls for confidential
material.

```sh
codex-plus-report publish --source /absolute/reading-list-preview --title "Weekly preview" --expires-at 2030-01-08T12:00:00Z --check-delivery
codex-plus-report --json expire
codex-plus-report --json expire --apply
```

Repeating the same temporary publication with the same deadline reuses its
link. A different deadline gives it a new link. Publishing the same export
without a deadline gives it the ordinary durable link. The earlier temporary
link keeps its original deadline.

`expire` previews a batch without writing. `expire --apply` rechecks deadlines
under the publication lock, removes eligible temporary snapshots and refreshes
the catalog. It reports failures for retry. Each batch selects up to 100
reports by default. `--limit` accepts 1 through 200. Completed automatic
expiry releases the payload and identity reservation. Its old URL returns
404. The source export and ordinary snapshots remain available. A failed
partial cleanup can be retried, and outstanding reservations can be inspected
with `doctor` and `repair`.

### Rotate an opted-in report cache

The default libraries on Starship, Snap and Carbon have opted into cache
rotation. Each applies the limits below to its own store when a new report
is published. Snap's separate Work library uses its own configuration.

For standalone installations, rotation is opt-in. With rotation disabled,
the default storage limit is 5 GiB and there is no automatic age limit.
An existing store needs explicit activation before it can rotate.

With rotation enabled, preview.42 uses these limits for settings
you omit. An earlier explicit deadline still applies. When a new publication
would exceed either capacity limit, the publisher can evict the least
recently used reports before they reach the age limit.

| Setting | Cache default | Meaning |
| --- | ---: | --- |
| `max_report_age_days` | 100 | Days from publication, from 1 through 3650 |
| `max_store_bytes` | 10737418240 | 10 GiB across all reports |
| `max_store_reports` | 1000 | Published reports across all projects |

Preview.40 used 60 days and 8 GiB by default for caches.
If writers on different versions share a store, set all three limits
explicitly so they agree on when to evict reports. After an age change,
`codex-plus-report catalog-rebuild` refreshes the library notice. Existing
reports keep their original publication dates.

Rotation is passive: ordinary publish activity applies it, with no hourly timer.
Preview, identical retries to unexpired residents, `get`, `list`, and other read
paths do not rotate; activation is the explicit initial trim. The source export
is never removed. An evicted snapshot URL stops working, but a resident snapshot
keeps its original immutable URL. Store reports here only when their retention
fits this policy; keep durable project artifacts in their usual long-term
location.

Set `cache_rotation_enabled = true` in the selected report config, then review
the current store before enabling rotation:

```sh
codex-plus-report --config /absolute/report.toml --json cache-preview
codex-plus-report --config /absolute/report.toml --json cache-activate --expected-plan PLAN_DIGEST
```

Preview is read-only and works with a legacy store marker. Activation performs
the explicit initial trim only when its plan digest still matches. The result
includes the applied plan and exact evicted report summaries; each victim's
`age` or `capacity` reason explains its selection. Publish receipts can include
the effective `retention.eligible_at` (the earlier of its cache-age deadline and
`expires_at`, if set) and aggregate `rotation` counts. Later cache-enabled
publishes may evict reports under the same rules. Read the preview again if the
digest changed. The four report MCP tools stay the same; when the
selected config enables cache rotation, `report_publish` is marked destructive.
MCP has no cache lifecycle tools.

**Rolling back from preview.42 to preview.41** keeps the same skill,
snapshots, short links, usage gauges and active cache. Select the verified
previous package and restart the owned server to restore the earlier
timeline. Project and search links still work. The earlier library ignores
`view=projects`.

**Rolling back from preview.41 to preview.40** preserves snapshots and the
active cache. Set all three limits explicitly before changing versions.
Keep the shortcut registry. A preview.40 server serves the full URLs and
its earlier index. Short links work again when the newer server returns.

**Rolling back from preview.40 to preview.39** keeps the same catalog,
snapshot URLs and active cache. Select the verified previous package.
Preview.39 offers the initial activation preview only. It cannot export
ZIPs. Archives already saved can still be opened independently.

**Rolling back from preview.39 to preview.33** keeps the same active cache.
Preserve the configuration and store marker. Verify the previous archive,
select it together with its matching skill, restart the owned server and
check the catalog and a direct snapshot link. The earlier package restores
its own catalog layout.

**Returning to a publisher without cache support** requires deactivation.
Prepare a config that points to the same `data_root`, omits both cache-specific
keys (`cache_rotation_enabled` and `max_report_age_days`) and restores the
intended legacy quotas (normally 5 GiB and 1,000 reports). Use the
cache-capable CLI with that config before switching to the legacy publisher.

```sh
codex-plus-report --config /absolute/report-legacy.toml cache-deactivate
```

If cleanup was interrupted, first use the active cache config with the existing
`repair --apply` operation to finish verified prepared work, deletions and
trash cleanup. For example,
`codex-plus-report --config /absolute/report.toml --json repair --apply` returns
an additive `cache_recovery` object when it resumes the journal, with
`committed_report_id` for a committed publish and the age, capacity and
removed-byte totals. Activation repair can have rotation totals only. After
deactivation completes with the legacy marker restored, switch writers to the
compatible config and older report CLI if needed.

The built-in HTTP server captures its cache view tracking setting at startup.
After cache activation or deactivation changes `cache_rotation_enabled`, check
that the config selected by the built-in server has the matching setting. Use
that server config for both status and restart. For example,
`codex-report-server --config /absolute/server-report.toml status` reports any
tracking mismatch. Run
`codex-report-server --config /absolute/server-report.toml restart` to explicitly
apply the setting. A normal start or autostart-enabled publish surfaces the
restart requirement and leaves the serving process running.
Report delivery continues until the explicit restart.

For automatic cleanup in a legacy store, the owner can schedule `expire --apply`. For
example, install these user units for the selected publisher and config, then
enable the timer. The service runs in batches and uses the host's UTC clock to
compare deadlines.

`codex-plus-report-expiry.service`

```ini
[Unit]
Description=Expire temporary Codex Plus reports

[Service]
Type=oneshot
ExecStart=%h/.local/bin/codex-plus-report --config %h/.config/codex-plus/report.toml --json expire --apply
```

`codex-plus-report-expiry.timer`

```ini
[Unit]
Description=Check for expired temporary Codex Plus reports

[Timer]
OnCalendar=hourly
Persistent=true

[Install]
WantedBy=timers.target
```

Confirm the selected executable supports `expire`, preview the configured
store, then enable the user timer through the host's managed configuration.
Disable the timer before rolling back to a publisher without `expire`.

### Preview a running cache

Preview.40 also supports `cache-preview` after activation. Use the
owner CLI on the publishing host. These examples use the selected store.

```sh
codex-plus-report cache-preview
codex-plus-report --json cache-preview --incoming-bytes 1048576
codex-plus-report cache-preview --as-of 2030-02-01T00:00:00Z
```

With no options, inspect the current inventory without adding a report.
`--incoming-bytes` models a distinct publication, including one report slot
even at zero bytes. `--as-of` advances the clock to a future time with an
explicit offset. Combine them to test both age and capacity against the
present library and view history. An identical retry, a new view, another
publication or a configuration change can produce a different result.

An active preview returns `mode=active`, the projected count and bytes,
and the reports that would leave. Each includes its removal reason, age or
expiry deadline, local source status and one example per surviving report
that references it. A present source means the recorded file or directory
entrypoint exists. Its contents may have changed. A missing source can have
copies elsewhere. An unsafe path or different originating host is unknown.
The output omits local authoring paths.

The scan starts at each surviving entrypoint, follows local HTML pages and
checks static links and common embedded resources against the configured
library and snapshot manifests. It excludes scripts that generate links,
CSS references and external sites. It never requests linked URLs. Inspect
`impact.gaps` if coverage is partial, including when the host is unconfigured,
a page cannot be verified or a scan bound is reached. Counts in a partial
scan are lower bounds. The preview leaves snapshots, view times and cache
policy alone. It creates no activation digest and cannot apply a rotation.

## Configuration and hosting

### Choose the config and store

The conventional home uses `~/.config/codex-plus/report.toml` and respects
`XDG_CONFIG_HOME`. Alternate `CODEX_HOME` values derive separate config and
data paths. `CODEX_PLUS_REPORT_CONFIG`, `--config` and `--data-root` select
explicit paths. A missing explicitly selected config stops the command.
[Environment contract](environments.md) · [Configuration schema and limits](html-report-plan.md#configuration-and-serving-ownership).

On Snap, the Work MCP uses `report-work.toml` and port 8788. OSS uses
`report.toml` and port 8787. The MCP commands share a selected package.
The separate Work HTTP service keeps its loaded version until its owner
restarts it. For a standalone Work command, select the Work home **and**
pass its existing config explicitly. Setting `CODEX_HOME` alone selects
the derived default.

### Choose a reachable endpoint

Serve the store’s `public` subtree at the configured URL prefix. The managed
host profiles use `http://HOST:8787/reports/` with `starship`, `snap` or
`carbon`. Starship already has a listener on port 8000.

- The short hostname must resolve to the serving host’s Tailscale address on both the publisher and viewing desktops. Starship’s host-side mapping corrects its earlier loopback alias. This mapping lives outside chezmoi and needs rechecking after re-enrollment.
- A full MagicDNS URL also works. Tailscale-managed HTTPS certificates require the full MagicDNS hostname. The report software can run on other networks.
- Allow the serving port through the host’s firewall. `doctor --check-hosting` verifies HTTP catalog bytes from any configured server without calling Tailscale.

With the catalog enabled, the built-in server redirects its bare host
address to the configured prefix. A missing snapshot returns HTTP 404 with
a link back to the library. External hosts keep their own root and error pages.

An older publisher can still write an earlier index. The preview.42 built-in
server recognizes the previous layouts with and without usage gauges.
It displays the current library using the reports listed in that index.
Here `doctor --check-hosting` can report verified delivery with
`catalog_source=previous_layout` while the on-disk catalog is stale. Run
`codex-plus-report catalog-rebuild` with the current version to update the
static file and register any missing short links. The next successful
catalog update from a current publisher also refreshes the index.

### Manage the built-in server

```sh
codex-report-server start
codex-report-server status
codex-report-server attach
codex-report-server restart
codex-report-server stop
```

**Start.** The first start initializes an owned store if needed and starts a
detached tmux session with an `http` window. The conventional config names
the session `codex-report-server`. Other configs get stable, distinct names.
Starting again reuses a healthy owned server whose cache view tracking matches
the selected config. Its pane starts in the configured report data root, and
HTTP serves that store’s `public` subtree.

**Publish.** New reports appear without a server restart. With
`server_autostart = true`, publication starts a missing server, reuses a
compatible healthy one or replaces an exited owned pane. A foreign session or
listener, an unhealthy live server, and a live server with stale cache view
tracking are left alone. The stale capability is reported with an explicit
restart requirement. An explicit `--data-root`
override needs matching store settings in the chosen config for autostart.
Read-only get, list and doctor commands leave the server as they find it.

**Stop and restart.** Both commands verify session ownership, configuration
and the actual process. A foreign same-named session or extra user panes block
the operation. Stopping the server preserves the reports. TUI closure, SSH
disconnect and terminal closure leave the tmux session running. After a reboot,
run `codex-report-server start` or let the next autostart-enabled publish start
it. The server has no idle shutdown or report cleanup timer.

**Defaults and overrides.** Standalone installs default to
`server_autostart = false`. Chezmoi enables it for default-home configs
and its scoped apply starts the server idempotently. Snap work uses its
existing service with autostart disabled. The bind address defaults to the URL
hostname. Set `server_bind` to use a different local address. The built-in
server speaks HTTP. An external server can provide HTTPS.

Use `--config` for another configuration. Server management uses tmux’s
default socket and clears inherited attachment variables, even when you
call it from another socket. Use `--tmux-socket` to select a
separate socket explicitly.

### Open a report URL

An `index.html` entrypoint gets a directory URL. The built-in server accepts
the index filename or its directory, including nested reports. Other HTML
filenames stay in the link. Delivery checks accept only the same origin’s
exact index-to-directory redirect and verify the returned bytes.

The optional index contains public titles, projects, dates and links. Private
source, provenance and hash records live outside the served tree. Disabling
the catalog leaves a non-listing landing page and working direct URLs.
Completed snapshots may include files and directories named `.write-*`.
Only temporary index files at the public root are hidden over HTTP.

From an SSH TUI in Kitty, Ctrl+Shift-click opens the link in your local
desktop browser. When authoring interactive reports for HTTP, give controls
like clipboard copy a fallback for APIs that require HTTPS.

## Verified artifacts and optional MCP/plugin loading

Reporting is an optional archive in the single Codex Plus release, sharing its
version and source commit with workers and monitoring. See
[release verification](runtime-distribution.md#one-codex-plus-release).
For a standalone install, build or verify the archive before selecting its revision.

```sh
scripts/codex-plus-report-package build --output /absolute/outside/repo/report.tar.gz
scripts/codex-plus-report-package verify /path/report.tar.gz --sha256 EXPECTED_SHA256
scripts/codex-plus-report-package install /path/report.tar.gz --prefix /absolute/install --sha256 EXPECTED_SHA256
scripts/codex-plus-report-package activate --prefix /absolute/install --revision FULL_SOURCE_REVISION
scripts/codex-plus-report-package mcp-config --prefix /absolute/install --config /absolute/report.toml
```

A source build requires a clean, committed checkout. The archive records hashes,
modes, source revision and Linux/Python compatibility. Selecting an immutable
release updates `current`. The store and config live outside that prefix.
Each wrapper resolves its real release before importing code. Use the component
installer for unmanaged or isolated installations. Chezmoi owns the managed fleet.

**Skill and MCP.** The portable and Codex compatibility plugin manifests
expose the same provider-neutral skill. It can use the installed CLI or a
separately configured report MCP. The generated MCP config points to the
installed stdio entrypoint and retains the write approval policy. Its four
tools publish, get, list and delete reports. Discovery needs neither a store
nor a daemon. Operations run independently of native thread metadata.

**Managed loading.** On supported hosts, enabling reporting enables its MCP
by default. It sets `required=false` and explicitly approves `report_publish`
and `report_delete` under the configured never-approval policy. Publication
and deletion still require user intent. Explicit opt-outs, disabled tools and
custom approval settings take precedence.

A report-only Codex config apply uses `htmlReportOnly=true` to preserve
unrelated settings. Open a fresh native session to load the tools. The
configured report endpoint handles serving and desktop access.
