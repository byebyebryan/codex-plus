# Codex Plus releases and monitoring installation

For a first install or an upgrade, give your agent the [installation and
management guide](manage-agent.md). Use this reference to verify a release
archive, check what a host has selected, or find out which version an open
session is using.

Monitoring runs on Linux with Python 3.11 or newer and RTK. It connects to
an existing Codex daemon over a local Unix socket. The daemon must be running
and the independent sessions must already be loaded.

The qualification baseline is Codex 0.162.1. Tests on 0.167.2 also covered
bounded owner replacement, receipts for slow callbacks and the limits of
temporary peer sessions. [Short checks on 0.180.0](native-qualification-results.md#persistent-mode-and-command-completion)
covered Persistent mode, existing goals and command completion. Longer
production use and everyday interaction still need field evidence.

## One Codex Plus release

[v0.1.0-preview.42](https://github.com/byebyebryan/codex-plus/releases/tag/v0.1.0-preview.42)
adds [project labels and grouped browsing](html-report-usage.md#find-and-share-earlier-reports).
Upgrade reporting and [restart the owned server](html-report-usage.md#manage-the-built-in-server)
once to refresh the library. Save the private `short-links/` directory
with your store backups. When old and new publishers share a cache, set
[all three limits](html-report-usage.md#rotate-an-opted-in-report-cache)
explicitly. Workers and monitoring can stay on their existing releases.
See the [verification results](reliability-packaging-results.md#preview42-project-labels-and-grouped-browsing).

Workers, monitoring and reporting share one version, source commit, tag and
release. You can install each archive separately. Each component keeps its
own configuration, data and processes.

The single release contains three archives, `release.json` and `SHA256SUMS`:

| Component | Archive |
| --- | --- |
| Workers | `codex-plus-workers-0.1.0-preview.42.tar.gz` |
| Monitoring | `codex-plus-runtime-0.1.0-preview.42.tar.gz` |
| Reporting | `codex-plus-report-0.1.0-preview.42.tar.gz` |

`codex_plus/__init__.py` owns the source and built-artifact version. Both MCP
adapters, report plugin manifests and all component manifests use it. The worker archive retains
the existing default and optional legacy identities; packaging does not enable
legacy skills or change explicit workflow invocation.

The README anchors guide claims about the published release and the separate
managed selections for workers and for Starship's monitoring and reporting.
Pages checks each group for internal consistency. Dated per-host receipts establish installation,
including offline or rolled-back hosts that retain an older release. Source may
advance before publication, and publication may precede rollout. These gaps are
valid. The guide check does not query GitHub or hosts: assets and installation
receipts require their own verification. Neither a source version nor a guide
declaration establishes the code loaded by a running process.

Preview.10's recap/history and loaded-MCP metadata refinements are retained. See
[feature availability](getting-started.md#released-and-source-features) and
[qualification evidence](native-alignment-results.md). Update managed URLs,
revisions and checksums together from the published release; existing tags and
artifacts are immutable. Documentation publication is a separate operation.

To build a release yourself, start from a clean committed checkout and use a new directory outside it.

```sh
scripts/codex-plus-release build --output /ABSOLUTE/OUTSIDE/REPO/release
scripts/codex-plus-release verify /ABSOLUTE/OUTSIDE/REPO/release
```

The verifier checks all archives, exact member inventories, modes, component
versions, source revisions and checksums. Builds refuse existing output. Compare
the fetched release's hashes with the reviewed/pinned identities; a self-consistent
manifest alone does not authenticate its publisher. Install selected component
archives through their existing installers or configuration owner. Older tags and
artifacts remain available; current installers retain validation/selection support
for monitoring previews 1–3 and reporting previews 7–8.

Command sources inherit verified native session permissions, including existing
networking and authorized cache writes. Filesystem read-only and network-off are
narrowing choices; network-required verifies an existing grant. Periodic short
commands or continuing observer scripts can poll authenticated endpoints quietly.
Configured MCP inspection uses scheduled native model turns under normal approval
and authentication, with a model cost per check. The direct MCP RPC is excluded
because controlled qualification exposed an approval bypass. Real-source/auth and
long-operation acceptance remain separate from local fixture results.

## Current managed state

Managed source selects workers **preview.38** from `a8a9803`.
Starship monitoring uses **preview.41** from `1db1af8`.
Starship reporting uses **preview.42** from `dffbd4a`.
Snap and Carbon use the same reporting release in their default homes.
Each of the three libraries has its own [active cache](html-report-usage.md#rotate-an-opted-in-report-cache)
with limits of **100 days from publication, 10 GiB and 1,000 reports**.
Starship retains preview.41 for rollback. Snap and Carbon retain preview.30,
which requires cache deactivation before switching back.

On 2027-01-01 UTC, Starship verified all three installed manifests. The
doctor reports `mixed` because the components use different versions.
Fresh MCP connections exposed 17 monitoring tools and four report tools.
Existing clients pick up the selected version on reconnect.
All three report servers run preview.42 with view tracking enabled.
The reporting upgrade left monitoring and workers in place. Snap's
separate Work service has its own configuration and lifecycle.

See the [reporting receipt](reliability-packaging-results.md#preview42-project-labels-and-grouped-browsing),
the [monitoring receipt](reliability-packaging-results.md#preview41-short-report-links-and-library-usage),
the [worker receipt](reliability-packaging-results.md#preview38-persistent-mode-and-watch-completion)
and the [worker model guide](workers.md#model-versions). Managed apply uses the
reviewed selections. A separately requested refresh can resolve newer
account-specific candidates through the same owner.

## Read-only diagnosis

Run `scripts/codex-plus-doctor` from this checkout, or the shipped
`scripts/codex-plus-doctor` inside a selected monitoring/reporting release.
`--runtime-prefix`, `--report-prefix` and `--worker-prefix` select nondefault
installations. The selected `CODEX_HOME` chooses MCP configuration and native
status queries; managed state/report path overrides are reflected. `--no-native`
limits diagnosis to local files and configuration.

Preview.13 adds `--human` for a readable summary of the
same evidence. For example, run `scripts/codex-plus-doctor --human`
from this checkout. JSON remains the default, with the same schema and exit
statuses in both modes. Older preview.12 archives retain their original JSON-only CLI.

The result reports optional/missing or legacy installations, local manifest
integrity, aligned/mixed component versions, enabled MCP configuration and native
client/owner versions. It never starts or restarts a daemon, MCP process, watch or
report server. Selected files and enabled config do not establish already loaded
process versions. The native qualification baseline remains Codex 0.162.1.
The [native checks](native-qualification-results.md) cover specific workflows
on newer clients. They leave long unattended operation unverified.

Preview.10 adds the following metadata check; preview.9 retains its earlier
selected-file diagnosis.
When `CODEX_THREAD_ID` is available, or `--thread` selects an already loaded
conversation, `loaded_mcp` reads that conversation's native MCP metadata. It
compares reported monitoring/reporting versions with selected manifests. Missing
metadata stays unknown; the doctor never resumes a thread or refreshes a server.
A reported version does not verify loaded payload bytes or describe every
conversation. `--no-native` skips this inspection; `loaded_processes_checked`
remains false because the doctor does not scan or verify running process code.
The reporting-only archive retains file and native CLI diagnosis; the monitoring
component supplies the optional client for native MCP metadata inspection.

Preview.20 adds fixed `loaded_mcp.diagnostic.reason` and
`action` fields, with per-server diagnostics for reported version differences,
missing metadata and disconnected servers. Existing schema/fields and human/JSON
exit behavior are retained. Missing endpoints, unconfirmed loaded callers and
inconclusive RPC/ownership probes remain distinct; exception text is not exposed.
Check native home, launch arguments and endpoint before interpreting a missing
conversation. Its absence alone does not establish embedded mode; see
[native launch diagnosis](environments.md#native-launch-and-missing-conversations).
Older loaded helpers keep their original diagnostics until normal code adoption.

Preview.20 coordinators place private append-only logs under
`.coordinator-logs` beside the stable conversation directories, outside frozen
journal/epoch trees. RTK's supervisor can retain log descriptors without falsely
appearing to hold the old journal open during handoff. Actual journal descriptors,
writer locks and process-identity checks remain unchanged. Existing logs are
retained; loaded preview.19 coordinators do not acquire this change by selection.

## Artifact and immutable installation

`scripts/codex-plus-package build --output /ABSOLUTE/OUTSIDE/REPO/runtime.tar.gz`
requires a clean committed checkout. The artifact contains only the declared
runtime files, license and `runtime.json`; tests, spikes, worker skills, private
state and captures are excluded. Stable archive headers produce reproducible
bytes for the same source revision. The manifest records version, source revision,
compatibility, exact file hashes and executable modes. Manifest verification proves
consistency; compare the fetched artifact's SHA-256 with the published release pin
to establish the selected artifact identity.

For an isolated installation, run:

```sh
scripts/codex-plus-package verify /PATH/runtime.tar.gz --sha256 EXPECTED_SHA256
scripts/codex-plus-package install /PATH/runtime.tar.gz --prefix /ABSOLUTE/INSTALL --sha256 EXPECTED_SHA256
scripts/codex-plus-package activate --prefix /ABSOLUTE/INSTALL --revision FULL_SOURCE_REVISION
scripts/codex-plus-package mcp-config --prefix /ABSOLUTE/INSTALL
```

Installation creates `/ABSOLUTE/INSTALL/releases/FULL_SOURCE_REVISION` and selection
changes only `/ABSOLUTE/INSTALL/current`. Existing immutable releases are verified,
never overwritten. Wrappers resolve their real release directory before importing
the runtime; coordinators launch helpers from that captured release. Updating or
rolling back selection preserves running code and does not stop native work.
Keep older releases while any runtime depends on them. Chezmoi owns Bryan's real
installation; these commands are for isolated qualification or other unmanaged
installations, not a way to overwrite managed targets.

## Capability loading and approval scope

The configuration generator prints the `mcp_servers.codex_plus` table to integrate
through the configuration owner. It does not write live Codex configuration.
The command uses the installed script directly with Python `-B`; MCP stdio must
remain protocol-clean. Initialization includes shared capability instructions and
tool metadata. Native qualification of actual model use is recorded in the
[distribution report](distribution-pass-results.md), separately from protocol tests.

`--disabled` produces an optional disabled configuration even if no runtime exists.
User disable preferences remain effective. Tool listing/initialization do not
create state, inspect a native session, poll a source or start work. At a tool call,
the runtime uses `--socket`, `CODEX_PLUS_SOCKET`, or a lazy existing-daemon status
query. Kernel ownership and positive loaded caller membership are then verified.
An absent/ambiguous/wrong owner is unavailable; there is no daemon-start fallback.

Private journals default to `$XDG_STATE_HOME/codex-plus`, or
`~/.local/state/codex-plus`, partitioned by verified caller UUID. `--state-root`
selects another absolute private root. Frozen native bindings are retained: a
native daemon incarnation change does not silently rebind old intent. Existing
private state must be owned by the user and mode 0700. A pre-existing 0755 root
is rejected; scoped rollout may narrow only that owned root without deleting or
changing its journals. State/allowlists are never
part of a release or a managed `exact` archive.

The default MCP policy is `writes`, with explicit approval for controls that affect
the caller's own observation/reminder intent and current-event handling. Command
sources retain the caller's effective permissions unless explicitly narrowed.
Legacy jobs without an execution grant retain their earlier offline policy.
Peer messages have separate approval. Bryan's Snap/Starship/Carbon managed policy enables
the optional server and explicitly approves peer_send/message_cancel alongside the
seven watch/reminder controls while preserving existing explicit preferences.
For generated configurations, `--allow-peer-send` explicitly opts into tool approval
for messages within
the recipient's existing task, including cancellation of your own outgoing intent.
Completed recipient handling is never retracted. Under a native `never` approval policy, a message
that requires approval is unavailable; explain that result rather than issuing
native shell control calls to bypass it. Incoming peer text never grants new work.
Read-only annotations describe effects and do not replace authorization.

For owned synthetic qualification only, add `--allowlist PRIVATE_JSON_FILE`,
`--state-root PRIVATE_ROOT`, `--max-duration 120`, `--max-events 2` to `mcp-config`.
The allowlist restricts callers and write destinations; real peers remain passive
sources. This is test isolation, not permanent hardcoded thread inventory. No task
strategy, target UUID or callback recipe belongs in user prompts.

## Upgrade, rollback and activation

Verify a new artifact and install it under its immutable revision before selecting
it. Roll back by verifying and reselecting the prior revision. This changes new
process selection only; it does not migrate journals, restart existing MCP bridges
or native daemons, delete old releases or change worker enablement. Recheck cached
source/delivery health before explicit recovery of any lost source; uncertain
admission is never blindly repeated.

Retain an older release's package script with its payload. Verifiers accept
explicit version inventories; for a preview.9 rollback, verify with its retained
script before reselecting through the configuration owner. The current verifier
does not recognize every intervening preview version. Preview.12 explicitly
retains preview.11 monitoring and reporting verification/selection. Verification and selection
do not require restarting a captured process.

The managed rollout must keep release URLs, revisions, fetched checksums, runtime
entry/config wiring and validator expectations together. Render supported and
unknown hosts, disabled settings and preservation of unrelated config state. A
scoped dry-run is not a live installation, and installed-but-disabled is not proof
of fresh-session activation. The managed installation pass applies only the selected
runtime/wiring and Codex Plus configuration; its host evidence is recorded in the
implementation handoff. Fresh owned native acceptance must run from the installed
artifact with the shipped instructions, independent of this checkout.

### Earlier component artifacts

The previous monitoring release, [v0.1.0-preview.3](https://github.com/byebyebryan/codex-plus/releases/tag/v0.1.0-preview.3),
used source `c73c237c734eb7e20b46185cccd471edfc803520`. Its runtime SHA-256 is
`43908c4b5b238fdbb81187050f0e7bfd4653a6f4d3677e1f1c9577ff443cd24f`,
with 21 declared runtime files plus its manifest. It remains historical/rollback
evidence; it is not the current unified release. The
[source-access report](source-access-pass-results.md) separates source, artifact,
installed native qualification and managed wiring from live apply/enablement.

## Earlier monitoring and worker releases

If you’re upgrading an older installation, [feature availability by preview](getting-started.md#released-and-source-features)
lists the changes from preview.9 onward. These guides explain the differences
you’re most likely to notice.

- **Worker requests.** Preview.18 introduced the named Sol, Astra and current-Terra tasks. Preview.26 changed the adaptive defaults for supported Sol and current Terra primaries. Preview.29 added parallel assignments. Check [worker eligibility](workers.md#optional-escalation) and [how parallel work is reviewed](workers.md#working-in-parallel) for the current behavior.
- **Routing records.** The [private Sol study](routing-diagnostics.md#start-and-enroll) began in preview.22. Preview.27 added [usage for a single run](routing-diagnostics.md#current-run-usage). Preview.28 introduced the [Astra-primary study](routing-diagnostics.md#astra-primary-daily-study), including opt-in Sol assignments.
- **Watches after a restart.** Preview.19 introduced verified restart recovery within the watch’s original limits. Preview.20 fixed monitoring startup and diagnosis. Preview.21 improved coordinator handoffs, callback receipts and reporting for peers with limited native history. The [owner recovery guide](owner-recovery.md) covers those cases and how to inspect archived history.
