# HTML report v1 implementation plan

Planning checkpoint, 2026-10-13, source baseline `6a04536`. Read the
[design](html-report-design.md) for product intent and the hosting/index choices.
This plan supplies defaults, interfaces, recovery semantics and execution gates.
See [execution evidence](html-report-results.md) for implementation and qualification.

## Native selection and delivery

The home preference selects browser reports for explicit report requests and
for finished work where the presentation materially improves the result. The
Starship profile treats “proper report” as a browser report request. Apply the
choice to revisions and clearly related work for the same audience. Preserve
explicit exceptions, local-only output and ordinary short answers.

The portable skill owns the handoff. For authorized browser delivery, verify
the exact snapshot through the existing publisher and return its receipt URL in
the first final answer. Match the exact verified short or full link to the
receipt for that operation.
A successful publish call, catalog entry or local HTML artifact supplies only
part of the evidence. A failed delivery should explain what was saved and what
remains available.

Qualify the packaged skill with matching managed instructions. Use a positively
identified isolated publisher before any model-driven fixture writes. Exercise
explicit requests, a comparison without format cues, a related revision after
resume, and local-only, Markdown and unauthorized controls. Verify HTTP and
snapshot bytes separately from opening the link in the receiving browser.
Keep ordinary-work observations tied to the policy actually loaded and treat
missing exposure or receipt evidence as unknown.

## Temporary report retention and capacity

The store continues to account for quota before reserving a publish. `doctor`
uses the same inventory and staged reservations to show count, bytes and
metadata identity headroom. Each dimension warns independently. Reserve a
new metadata identity during admission so concurrent copies cannot exceed the
inventory read bound.

An explicit future `expires_at` is normalized to UTC and included only in a
temporary snapshot's canonical identity. Existing identities and default
publication keep their original format. An older publisher computes the same
durable ID and can read both shapes. Reuse with the same deadline is safe, and
publication rechecks the deadline after copying. A normal publication does
not run cleanup, including when a quota rejects it.

The owner can preview an expiry batch or apply it with the CLI. Apply selects
eligible records under the publication lock and uses the existing deletion
and trash protocol. An interrupted expiry resumes from its recorded intent.
Remove that intent only after the owned public and trash directories are clear
and synced. Keep manual deletion records. Shared locks make inventory reads
consistent while expiry removes metadata. Report delivery retains its receipt
if cleanup completes before the HTTP check.

Release the feature with the current report delivery guidance and test an
upgrade and rollback using the previous report component. Verify the exact
installed CLI, a fresh four-tool MCP session and an expiry run in an isolated
store. Use upgraded publishers for consistent deadline labels and concurrent
identity accounting across writers. Roll out the publisher before installing
the optional user timer. Check the preview against the intended store and
enable the timer separately for that store. Stop the timer before selecting
an older component. A package
rollback preserves surviving snapshots. Restore any already removed payload
from its original export or a backup if needed.

This retention policy takes effect when someone publishes with a deadline.
A store full of durable reports still needs an operator to select reports for
deletion before publication can resume. The sweep cannot reclaim durable
slots. [Operator procedure](html-report-usage.md#check-capacity-and-expire-temporary-reports)

## Opt-in cache rotation

The default cache limits are 100 days from publication, 10 GiB and 1,000
snapshots. Each explicit limit overrides its own default. An earlier report
deadline still applies. The publisher checks age on initial activation and
each valid new publication. A qualifying HTTP GET for the report entrypoint records
recency for capacity eviction. Internal delivery checks, asset requests and
catalog views leave recency alone. A snapshot with no recorded view sorts by
publication time, with publication time and identity breaking ties.

After removing age-eligible snapshots, a publish that still exceeds either
quota selects least-recently-viewed snapshots until both dimensions have 5%
headroom where possible. The publisher hashes, stages, reads back and syncs
the candidate before journaling the exact generations selected for removal.
Once the candidate is public, recovery finishes that plan and makes the
catalog current. Until then a failure can abandon the candidate and leave
the existing library intact. The operation occupies at most one extra bundle
and one available metadata identity. Manual deletion history is retained.

The owner migrates a settled store using `cache-preview` and an exact preview
digest. The new store marker fences older publishers before the first removal.
The owner can finish a pending operation with `repair --apply` and return
surviving snapshots to the prior component using a compatible configuration
and `cache-deactivate`. Archived exports remain the source for recreating a
snapshot removed by the cache. A direct cutover ranks snapshots without view
history by publication time. Qualify the installed CLI, actual HTTP
entrypoint requests and a fresh MCP session for the opted-in store.

## Scope and finish line

Deliver a report publisher usable from ordinary agent sessions on Starship, Snap
and Carbon. A completed static bundle becomes a durable, host-addressed link;
its optional browser catalog and lifetime do not depend on the agent session.
The user opens the link locally. Client-side JavaScript is supported; automatic
browser opening and applications with a running backend are outside v1.

First execution finish: implemented and tested core/CLI/catalog, qualified agent
integration and a verified report-component artifact, with a reviewable chezmoi
installation change. Real service provisioning and fleet apply require deployment
scope. Desktop acceptance and offline hosts remain separately recorded gates.
Do not activate the existing watch preview to make report publishing work.

## Decisions for this plan

| Decision | Baseline |
| --- | --- |
| Repository | codex-plus; standalone report component |
| Hosting | One plain HTTP server in the `codex-report-server` tmux session per host |
| Returned URL | User-selected short MagicDNS HTTP hostname; never `localhost` |
| Port/path | Dedicated configured port, proposed 8787; prefix `/reports/` |
| Catalog | Optional static page; proposed host profile enables it |
| Storage | XDG user data, default `~/.local/share/codex-plus/reports` |
| Revision links | Immutable, provisionally; changed output receives a new link |
| Repeated publish | Identical bundle and public metadata reuse the same snapshot |
| Retention | Explicit deletion in the initial release. The later [temporary retention policy](#temporary-report-retention-and-capacity) adds an owner-scheduled exception. |
| Required agent integration | Provider-neutral `html-report` skill and CLI |
| Optional integration | Report-only local stdio MCP and plugin packaging |

The user confirmed static bundles, manual local opening and short HTTP hostnames
for the Snap/Starship mesh. Immutable revision semantics remain the recommended
baseline. Remaining entries are implementation
defaults for review, not claims that deployment has been approved.

## Current host evidence and prerequisites

Read-only planning checks found:

- Starship: Tailscale 1.104.1; Serve configuration empty; port 8000 already has a
  listener on `0.0.0.0`. Tailscale operator user is unset.
- Snap: Serve configuration empty; no listener on proposed port 8787. Its resolver
  resolves `starship` to `100.84.31.64` through the tailnet.
- Port 8787 was also absent from Starship's listener inspection. These are
  observations, not port reservations; recheck immediately before provisioning.
- Carbon is offline in the observed tailnet inventory and remains unqualified.
- Canonical chezmoi currently selects the worker archive at `56b7158`. The newer
  supervision runtime is a separately published preview with rollout deferred.

Initial execution found Starship's short hostname resolved to `127.0.1.1` locally
while its full MagicDNS name resolved to its tailnet address. The user subsequently
selected short HTTP URLs. Starship's local host mapping selects its Tailscale
address; short names must resolve and reach the endpoint on publishing and viewing
hosts. This host-side mapping remains outside chezmoi. A temporary direct
Serve route delivered HTTP 200 to Snap and Chrome; a plain Python listener bound
to the tailnet address did not pass that peer route check. Persistent serving,
reboot behavior and Carbon remain separate deployment gates.

The user subsequently selected a plain HTTP server in tmux. `codex-report-server`
owns the foreground Python server and explicit start/status/attach/restart/stop
controls for the same-named detached session. Publishing and HTTP health checks
are independent of Tailscale Serve. SSH/terminal closure preserves the session;
after host reboot the next opted-in publish starts it again. Existing project servers remain separate
until their content and project-specific behavior are deliberately migrated.

HTTP supports ordinary rendering and client-side controls. Some browser APIs,
including `navigator.clipboard.writeText`, require a secure context; use a usable
fallback or an explicitly configured HTTPS profile for reports needing those APIs.
Keep HTTPS supported without silently rewriting earlier returned URLs.
[Clipboard requirement](https://developer.mozilla.org/en-US/docs/Web/API/Clipboard/writeText).

## Configuration and serving ownership

Proposed user configuration: `~/.config/codex-plus/report.toml`. Example host
profile, not a deployed configuration:

```toml
schema = 1
data_root = "/home/bryan/.local/share/codex-plus/reports"
base_url = "http://starship:8787/reports/"
catalog_enabled = true
server_autostart = true
max_bundle_bytes = 104857600
max_bundle_files = 2000
max_store_bytes = 5368709120
max_store_reports = 1000
```

These are proposed initial tunables: 100 MiB per bundle, 2,000 files, 5 GiB for
the store and 1,000 snapshots. Check representative reports before deployment;
reject excessive inputs clearly and never discard existing reports to fit them.
Missing configuration is an explicit delivery condition, not permission to invent
an endpoint. Validate an absolute owned data root and a host-addressed HTTP/HTTPS
base URL with no embedded credentials, query or fragment.

Metadata has an additional hard bound of 2 MiB per snapshot and 10,000 identities
including retained deletion records. Inputs/configuration that exceed these bounds
are refused before unreadable state is stored. These bounds preserve inspectability;
they do not prune reports or deletion history.

Chezmoi owns code selection, publisher configuration, server entry point and
skill/MCP discovery wiring. Scoped installation starts the owned tmux server
explicitly. The fleet enables `server_autostart = true`: publish starts or reuses
the shared owned server and leaves it running. Read-only commands do not start it,
and there is no automatic shutdown. Standalone installations default to external
hosting without automatic startup. Inspect the selected
bind/port and existing firewall before activation. Any necessary firewall opening
is a precise host-side deployment action, preserving unrelated rules. Tailscale
Serve state and network policy are not copied into report artifacts.

The route maps `/reports/` to the store's `public` directory. Dedicated port
ownership isolates the report origin from unrelated host web applications.
Permitted tailnet clients can read published bundles; catalog visibility is a
discovery preference, not a per-report access boundary. The component assumes one
local user's trusted report store, not isolated tenants or untrusted uploads.

## Source, identity and on-disk contract

Agents finish a dedicated export before publication. Sources may follow a project's
artifact convention or live in a scratch directory. Accept one self-contained
HTML file, or a real directory with an HTML entrypoint and regular-file assets.
Directory entrypoint defaults to `index.html`; other relative entrypoints are
explicit. Reject symlinks, special files and path escapes. Support spaces and
Unicode filenames with correct URL encoding. Do not run builds, collect arbitrary
parent files or rewrite the report's HTML/JavaScript.

Report identity is the full SHA-256 digest of a versioned canonical snapshot
description: entrypoint, title, optional project label, and sorted relative file
paths with their content hashes. Timestamps, source paths and optional agent
provenance do not enter that digest. Unchanged retries reuse a snapshot; changed
output becomes a new immutable revision. The report ID is not an access token.

```text
reports/
  public/index.html          # generated catalog or non-listing landing page
  public/<report-id>/...     # immutable HTML/assets only
  metadata/<report-id>.json  # private publication state and provenance
  staging/<operation-id>/    # incomplete copies, never served
  trash/<operation-id>/      # interrupted deletion cleanup, never served
  publish.lock              # host-local commit/catalog lock
```

Bounded reads use metadata; optional integrity verification checks the selected
bundle. No database, native Codex history, watcher journal or model wakeup is
required. Private metadata is never copied into the served bundle.

## Publish, recover and delete behavior

1. Copy and hash the explicit source into bounded staging, outside the served tree.
   Detect observed source edits or growth and fail cleanly; this is not a filesystem
   snapshot of an actively edited project.
2. Compute the report identity. Under the host-local commit lock, verify whether
   the exact snapshot already exists. Reuse a verified match; never overwrite
   mismatching bytes or commit over an unknown directory.
3. Write an atomic private `prepared` record containing the snapshot description.
   Atomically rename the completed staged directory into `public/<report-id>`.
4. Commit the private `published` record and first-publication timestamp. Rebuild
   the catalog from committed records using atomic file replacement.
5. Return the receipt after a requested bounded HTTP check. Network or catalog
   failure does not destroy the stored report.

Before the rename, staging is unpublished. After the rename but before the record
commit, the complete bundle may be readable at its direct URL but is not yet
catalogued or reported as committed success. An explicit retry of the same publish
can verify and finish its own prepared record. Doctor/list do not mutate storage
to hide gaps. An explicit repair command previews prepared/orphaned records before
completing validated commits or removing abandoned staging; it never guesses what
an unrelated directory contains.

Delete first moves exactly the selected bundle outside the public root, then
records deletion and rebuilds the catalog. Cleanup removes only owned trash.
Interrupted deletion remains identifiable; original source files and other report
URLs remain intact. Successful deletion cannot erase browser/downloaded copies.
No operation resumes an agent, sends a peer message or automatically republishes
a report whose retention was explicitly ended.

### Library navigation

Generate one static document with escaped labels, encoded relative links and
the host's configured retention terms. Order reports by publication timestamp
and report ID, descending. Give each row its rank before grouping by project
so the browser can reconstruct this order without rounding timestamps. Keep
all links reachable without JavaScript. Search, pagination and project
selection run in the browser. Preserve existing fragment links.

Expose `catalog_url` and `project_url` on list responses, including an empty
project. An unfiltered list has a null top-level project URL. Authors can
link back before the publisher computes the snapshot identity. Do not change
submitted bytes. With listing disabled, omit navigation destinations, serve
the non-listing landing page and preserve direct links.

Keep the prior complete index on generation failure, disclose stale state
and offer explicit rebuild. Test an older publisher connected across a server
upgrade. For the previous layout within its 2 MiB read limit, render the
same public entries in memory. Reject partial inventories and noncanonical
links from that view and leave the original file alone. Keep GET and HEAD
consistent, including on missing reports. Verify hosted bytes, browser
navigation and rollback independently. Browser deletion is outside v1.

## CLI, MCP and receipts

CLI: `codex-plus-report publish|get|list|delete|doctor|repair|catalog-rebuild`.
The last two are explicit maintenance writes; repair defaults to a preview.
CLI output supports readable text and structured JSON for automation. Snapshot
operations use Linux filesystem locking; the initial compatibility is Linux and
Python 3.11 or newer, without a required Codex version.

Optional MCP adapter:

| Tool | Arguments | Effects |
| --- | --- | --- |
| `report_publish` | absolute `source`, `title`, optional `entrypoint`, `project`, `check_delivery` | Writes snapshot/catalog; requested bounded delivery check |
| `report_get` | exact `report_id`, optional `check_delivery` | Reads metadata; requested bounded network read |
| `report_list` | optional `limit`, `cursor`, `project` | Bounded local metadata read |
| `report_delete` | exact `report_id` | Removes one snapshot; destructive write |

Keep maintenance in the CLI initially. Initialization/tool listing perform no
native daemon calls, serving setup or storage writes. Read/write annotations
describe real effects and client authorization remains effective. Do not advertise
publication as universally idempotent when source paths can change between calls;
unchanged-snapshot deduplication has a narrower guarantee.

Receipt schema 1 contains `report_id`, `title`, `project`, `entrypoint`, `origin`,
`created_at`, `snapshot_path`, file/byte counts and independent status fields:

- `publication`: new snapshot committed or existing verified snapshot reused.
- `url`: configured URL or null; availability is not implied by the string.
- `catalog`: updated, disabled or stale, with a bounded explanation when needed.
- `delivery`: unchecked, verified or unavailable, with checked time/location and
  a bounded reason. Verification fetches expected entrypoint bytes.

MCP returns readable link text plus structured data. Routine chat presents the
useful result and visible URL, disclosing material delivery failures. Origin-side
HTTP success is not desktop reachability, rendering or user acceptance. Capacity,
path or copy failures return a clear error and operation identity when useful;
never invent success. Configuration changes do not rewrite earlier returned URLs
or alter existing snapshot content.

## Implementation boundaries and sequence

Use a small independent `codex_plus/reports/` package with store/publisher, catalog,
config/hosting checks and CLI modules. Proposed launchers: `scripts/codex-plus-report`
and, if selected, `scripts/codex-plus-report-mcp`. The report core uses Python
stdlib and does not import native caller/watch/peer control modules. Skill path:
`skills/html-report`. Keep catalog presentation simple.

| Slice | Deliverable | Acceptance before proceeding |
| --- | --- | --- |
| 1. Core and CLI | Config, snapshots, receipts, list/get/delete/doctor and recovery | Multi-asset HTML, unchanged retry, changed revision, path/size failure, concurrent commits and crash/delete recovery pass isolated tests |
| 2. Static catalog | Optional index, filtering, atomic rebuild, stale-state reporting | Concurrent publish/delete loses no entries; escaped titles and disabled mode work; direct URLs remain usable |
| 3. Hosting qualification | Reviewable route setup and readonly checks | Configured hostname/port serves exact HTML/assets from another host; unrelated routes/processes stay intact; persistence verified after publisher exit |
| 4. Agent surface | Skill, optional report MCP and client wiring | An ordinary report request produces a meaningful report and a working visible link; discovery/publication never touches native ownership |
| 5. Packaging | Report artifact/profile and thin plugin wrapper if useful | Fetched hashes, modes, exact inventory and isolated installed behavior pass; existing runtime/worker compatibility stays covered |
| 6. Managed rollout | Prepared scoped chezmoi change; requested fleet apply | Review drift/dry-run, verify installed bytes and endpoint ownership per host, record desktop acceptance and offline hosts as pending |

No new native watch study or monitoring experiment belongs in these checks.
Offline fixtures use isolated directories and bounded temporary servers. Live
checks preserve existing project servers, Serve routes, daemons and agent drafts.
Browser checks use the actual desktop, including SSH TUI and tmux paths; include
a table/filter, plot/image and relative JSON fetch. HTTP-only controls must work
without secure-context assumptions.

## Packaging and completion evidence

Create a report-specific artifact identity and compatibility declaration. Do not
inherit supervision's required Codex version/Unix owner, or repin the worker archive
just to install reports. Reuse verified packaging with an explicit report profile;
keep published preview bytes/tag intact. Data/config/Serve state never enter archives.

The required installation is CLI plus skill. Local stdio MCP and plugin wrappers
are convenience integrations, not another implementation or public remote service.
Select manifests supported by installed clients and test actual loading. Official
OpenAI documentation separates skill/MCP capabilities from their plugin package
and supports compatibility manifests; a public marketplace submission is not
needed for this personal fleet.
[Plugin packaging](https://developers.openai.com/plugins/build/plugins).

## Concurrent development and integration

Report work uses `feat/html-report` in Starship's checkout. Snap has its own
checkout and may continue scheduling/communication work independently; this
feature does not change its branch or working files. Separate host checkouts
already isolate edits and staging. A linked worktree is useful if another local
task needs the same checkout concurrently, but does not prevent merge conflicts.

Keep report implementation in new report modules, launchers, skill files and
report-specific tests/docs. Existing native scheduling, peer communication and
their caller/turn validation remain owned by the other work. Shared integration
points are `README.md`, `scripts/check` and package/release plumbing; edit these
narrowly and reconcile both inventories and features rather than replacing one
side. Separate report compatibility/version metadata avoids unnecessary edits to
the existing supervision version.

Push the feature branch when publication is requested. Before integration, fetch
fresh `origin/main`, merge it into a published feature branch (or rebase unpublished
local commits), resolve overlaps and review the combined diff. Run inventory,
report checks and the existing runtime regression suite on that integrated state.
Integrate branches into `main` one at a time with normal history-preserving pushes.
If `main` advances again, repeat reconciliation and appropriate checks; do not
force-push shared `main` or overwrite the other host's checkout to gain parity.
Same-file textual conflicts and semantic interactions still require review even
when Git merges cleanly.

Record source checks, artifact verification, network delivery and desktop acceptance
separately. This task changes documentation and inventory only. Before execution,
recheck upstream/dirty work, chosen URL/revision defaults and serving prerequisites.
Live apply, service changes, daemon restarts and source publication are not implied
by completing this planning document.

## Review refinement

Report preview 5 selects the default tmux socket explicitly, independent of the
calling client attachment, and uses the controller attach command for inspection.
An interrupted physical deletion preserves its trash identity and capacity until
explicit delete retry or repair completes; both publication admission and final
commit recheck that state. Completed snapshot files may use `.write-*` names;
HTTP hides temporary index files only at the public root. Regression coverage
includes alternate socket callers, deletion racing a copy, exact cleanup retry,
capacity release, and entrypoint/asset delivery.
