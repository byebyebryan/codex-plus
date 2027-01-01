# Implementation handoff

**Preview.42 · 2027-01-01 UTC.** The [report library](html-report-usage.md#find-and-share-earlier-reports)
keeps **Latest** as the default. **By project** groups the newest matching
reports and opens the full list for a project. The layout uses stable
project colors and supports both earlier library layouts when older
publishers remain connected. See the [browser and server checks](html-report-results.md#project-labels-and-grouped-browsing).
Starship [upgraded reporting and restarted its server](reliability-packaging-results.md#preview42-project-labels-and-grouped-browsing).
The installed preview.41 package remains available for rollback. Starship
monitoring stayed on preview.41 and workers on preview.38.

Snap and Carbon then [upgraded their default report libraries](runtime-distribution.md#current-managed-state)
from preview.30 and activated the same cache policy as Starship. Each
library rotates on publication with limits of 100 days, 10 GiB and 1,000
reports. Both hosts retain preview.30 and its matching skill for rollback.
Deactivate the cache before selecting that older publisher. Snap's
separate Work service remains under local management.

**Preview.41 · 2027-01-01 UTC.** The [library](html-report-usage.md#find-and-share-earlier-reports)
shows storage and report count against the store's limits. Opt-in caches
default to 100 days, 10 GiB and 1,000 reports. Configure all three values
explicitly when publishers on different releases share a cache.

The built-in server registers [short links](html-report-usage.md#short-report-links)
for existing reports on restart. Keep the private `short-links/` registry
with store backups. A checked receipt can now include `delivery.verified_short_url`
alongside the full snapshot URL. The [delivery audit](routing-diagnostics.md#retrospective-report-delivery-audit)
accepts either verified address. The [qualification notes](html-report-results.md#short-links-and-usage-gauges)
cover older publishers, collisions and rollback.

The [release and deployment receipt](reliability-packaging-results.md#preview41-short-report-links-and-library-usage)
records Starship's monitoring and reporting upgrade, the owned HTTP server
restart and verification of every resident report. Workers stayed on
preview.38. Existing MCP clients pick up preview.41 on reconnect.

**Preview.40 · 2026-12-30 UTC.** The owner report CLI can now
[preview rotation on an active cache](html-report-usage.md#preview-a-running-cache)
and [save selected reports for offline use](html-report-usage.md#save-a-portable-copy).
The activation digest still belongs only to the initial migration. A running
cache preview uses the publisher's selection logic, checks static links outside
the store lock and rechecks the inventory and selection before returning.
An export copies only the requested snapshots, keeps original file digests and
does not change the cache. Neither operation adds an MCP tool.

The monitoring archive's [delivery audit](routing-diagnostics.md#retrospective-report-delivery-audit)
ignores explicit async messages when identifying the first final answer.
The native item and transcript checks share the same rule. Existing turn
identity, timing and URL checks still apply. The [release and deployment receipt](reliability-packaging-results.md#preview40-report-preview-export-and-delivery-audit)
covers the public archives, rollback checks and Starship's monitoring and
reporting upgrade. Its [selected packages](runtime-distribution.md#current-managed-state)
passed fresh MCP checks while the preview.39 report server kept running.
Workers stayed on preview.38.

**Preview.39 · 2026-12-30 UTC.** The [report library](html-report-usage.md#find-and-share-earlier-reports)
opens with recent work across projects. Its project directory, title search
and pagination use the existing catalog address. List responses provide return
links before publication. The publisher leaves exports and stored snapshots
intact. The [qualification notes](html-report-results.md#library-navigation)
cover browser behavior and an older writer connected across a server upgrade.
The [release and deployment receipt](reliability-packaging-results.md#preview39-report-library-navigation)
records Starship's reporting upgrade and the rollback check. Workers and
monitoring stayed on preview.38 at that point. Check the selected package,
running server and connected clients independently when assessing adoption.

**Preview.38 · 2026-12-29 UTC.** The
[Persistent mode proposal](codex-plus-plan.md#proposal-for-persistent-mode-and-background-follow-up)
is implemented in the [monitoring instructions](../codex_plus/model.py),
[daily guide](daily-use.md) and both named [worker loops](workers.md#persistent-mode-and-native-goals).
Active supervision stays in the turn. For a separate check, read the
registration window and consult history for missed reminders. A linked turn
can still finish after expiry. The named loops keep the selected primary and
respect existing goals, including holds. Ordinary work activates neither loop.

The [model fixtures](../tests/test_model.py) cover recap and pagination.
Each page reads its counts, registrations and receipts from one database
snapshot, even if a coordinator expires a reminder during the read. Watch
pages load up to three renewal receipts per listed watch, pending first.
A turn linked after a confirmed withdrawal brings the reminder back to
the current list so the conflict can be reviewed without resubmission.
The [fake owner](../tests/test_watch_engine.py) starts a delayed check at
119 seconds past due and withdraws the pending input at 120 under the
default window. Worker checks cover loaded selection, pinned effort and
the instructions in a standalone archive.

[Native checks on Codex 0.180.0](native-qualification-results.md#persistent-mode-and-command-completion)
covered steering during sleep, a queued update, expiry, Esc and both
named loops. A short command could finish while the coordinator was
requesting termination. The coordinator now uses that command’s recorded
exit when the stop request is rejected. Missing evidence still leaves
the source unresolved. Queue methods, the database schema, default timings,
role pins, studies and audit formats are unchanged. Check the selected
components on each host before inferring installed behavior.

The [preview.38 release and deployment receipt](reliability-packaging-results.md#preview38-persistent-mode-and-watch-completion)
records the public artifacts and Starship checks. Workers and monitoring
advanced together. Reporting stayed on preview.33. Snap and Carbon were
outside this rollout.

Preview.30 keeps a continuing goal in the routing study that enrolled it,
recovers usage attribution after a failed turn, and checks native execution
evidence when reporting Luna handoffs. Native qualification covered all four
named tasks. Snap default, Snap Work and Starship verified the installed
worker files. Carbon's rollout is pending. See the
[release and deployment receipt](reliability-packaging-results.md#preview30-worker-workflow-fixes).

Preview.29 lets both adaptive workflows run independent assignments
concurrently. Native trials verified parallel work and a dependent change
completed in sequence. Snap, Starship and Carbon selected the release through
chezmoi. See the [release and deployment receipt](reliability-packaging-results.md#preview29-parallel-adaptive-work).

Preview.28 ships the opt-in Astra-primary Sol route and private daily-use
study. An independent native task exercised the route and verified the
returned work. The default stays Astra/Luna pending daily-use evidence.
See the [release and deployment receipt](reliability-packaging-results.md#preview28-astra-primary-pilot).

Preview.27 adds short model contribution summaries to the adaptive task and
goal loop. Its read-only usage snapshot summarizes scoped native responses by
model and effort without study enrollment. The release from `877591e` is
selected through chezmoi `5481551` on Snap default/Work and Starship. See the
[delivery receipt](reliability-packaging-results.md#preview27-adaptive-usage-publication-and-rollout)
for coverage and adoption.

Preview.26 makes Astra XHigh available by default for explicit
adaptive invocations from supported Sol and current Terra primaries. Calls
still require a concrete reason. The Luna-only workflows, role pins, and
Sol/Luna baseline study remain distinct from this default. The release is
published from `66262c6` and selected on Snap default/Work and Starship through
published chezmoi `607935f`. See the
[delivery receipt](reliability-packaging-results.md#preview26-default-astra-publication-and-rollout)
for installed and fresh-protocol evidence.

Updated 2026-11-18. Preview.25 is published from `0dcb13f` and selected on Snap
and Starship through published chezmoi `ef77faa`. It corrects preview.24's
overly strict study version boundary. New studies record exact model/effort per
episode and turn; supported version updates remain observable without stopping
enrollment. Historical usage groups remain separate for analysis.

An explicit `allow-model-upgrades` operation updates an existing open study under
its lock, saves a private byte-for-byte backup and records the prior policy. It
preserves identity, recorded goals/outcomes, deadline and goal limit; it does not
backfill ongoing work or silently open/extend a window. Starting selections from
older native history remain labeled separately from retained enrollment contracts.
The selected private update, idempotence, bounds/history and model tags verify.

The 155-file gate, 519 tests on Python 3.11/3.14, ten skill validators and actual
published preview.24 payload rollback pass. Fetched unified assets, installed
component manifests, fresh 17/four-tool protocols, affected managed/quick checks,
isolated report/worker applies and empty scoped diffs verify. Current native
role/skill definitions and model selections stay unchanged. Native config/auth,
bindings/mtimes and owner identities remain intact. No daemon restart, global
reload or session input is issued. Carbon remains outside this rollout.

The dated preview.24 frozen-study policy below is historical. See the
[operator guide](routing-diagnostics.md#model-version-tracking) and
[delivery receipt](reliability-packaging-results.md#preview25-version-observation-correction).


Updated 2026-11-18. Preview.24 is published from `c85d2ed` and selected on Snap
and Starship through published chezmoi `350291a`, including Snap's Work worker
files. Carbon retains preview.23 and was outside this rollout. Model preferences
resolve latest stable catalogue candidates independently at requested refresh;
native role TOMLs retain concrete IDs and effort. Exact preferences, native
primary choice, opt-in escalation and explicit invocation stay intact.

The 155-file gate, 515 tests on Python 3.11/3.14, ten skill validators, standalone
worker CLI, release verification and actual preview.23 rollback pass. Managed
full/quick checks and isolated worker/report applies pass; all 54 scoped native
role/skill files, modes, manifests, command links, catalogue plans and fresh
17/four-tool protocols verify. Runtime acceptance proves completed Luna/max
handoffs; catalogue selection does not prove new 6.2 model execution.

New private studies freeze their first exact Sol primary. Older cohorts remain
unchanged; upgrading a model does not silently migrate a study or mix versions.
Native config/auth, captured bindings/mtimes and owners, prior releases, unrelated
source drift and original bytecode remain preserved. No daemon restart, global
reload or unsolicited session input is issued. Loaded roles/processes may retain
prior settings. See the [model guide](workers.md#model-versions) and
[delivery receipt](reliability-packaging-results.md#preview24-publication-and-model-family-rollout).


Updated 2026-11-16. Preview.23 is published from `1773892` and selected on
Snap OSS/work, Starship and Carbon through published chezmoi `76c52c0`. Carbon
reconnected and completed the previously pending delivery. Exact manifests,
roles/skills/modes, command links and fresh 17/four-tool protocols verify in all
four contexts. The installed reader supports native nullable Unix-second timing,
with finer outer-record precision retained for episode boundaries.

The clean 152-file gate, 484 tests on Python 3.11/3.14, ten skill validators,
unified assets, actual preview.21/22 monitoring/reporting rollback and ten-guide
site build pass. Source/affected managed checks and actual isolated report apply
pass; the earlier full managed gate remains recorded with its original scope.
The installed private helper flow passes, including a completed Luna/max worker
join and honest partial primary coverage. A bounded installed Starship native
read supports its timing/model/usage data; the history-bound notice stays
explicit. Private qualification studies are closed; the natural A window is
ready but unopened. No ordinary-use, savings or A/B result is claimed.

All 33 captured bindings/mtimes, native config/authentication, old releases and
unrelated source edits/history remain intact. Native owner identities are
unchanged. Four older Snap MCP processes exit during the follow-up interval;
their cause remains unlocalized, with no lifecycle command issued. No daemon
restart, global refresh, monitor recovery or unsolicited input is issued. The
two original canonical bytecode files remain unchanged. See the
[operator guide](routing-diagnostics.md),
[native qualification](native-qualification-results.md#native-diagnostic-timing-follow-up)
and [delivery receipt](reliability-packaging-results.md#preview23-publication-and-managed-rollout).

This Stage 1 delivery implements the private ledger/reader and invented fixtures
from the [targeted routing plan](codex-plus-plan.md#proposed-pass-targeted-routing-soak-and-policy-comparison).
It keeps Sol/Luna routing, named tasks, invocation boundaries and role pins.
Terra-enabled routing and comparative trials remain unimplemented and unstarted.
Goals remain outcome units; connected parent contexts are related observations.
Private captures and actual cases stay outside public source, artifacts and
unpublished history. The two original canonical bytecode files and unrelated
chezmoi edits/history remain preserved. Old experiment allowances stay closed.

The earlier
[Sol-primary Terra-offload assessment](codex-plus-plan.md#proposed-pass-sol-primary-terra-offload)
closed before implementation because the bounded review did not establish
sufficient additional routing opportunities. No model comparison or savings
claim was made. Keep the current adaptive default, Luna-only/named tasks and
all native role pins unchanged.

The reviewed design is retained as an unimplemented proposal. Trial allowances
are closed; future evaluation requires a newly selected scope and concrete
acceptance criteria. Keep personal examples, case-level observations and
runtime evidence private. Public records contain only generic conclusions and
methods. No release, managed deployment, restart or global reload was part of
this assessment.

The previous delivery receipt is retained below with its original date.

Updated 2026-11-12. Preview.21 is published from `0d01779` and selected on
Snap OSS/work, Starship and Carbon through chezmoi `0d53a91`. All three component
manifests, copied roles/skills, modes and fresh protocols verify in each context.
Sampled existing Snap/Starship monitoring/reporting connections still report
preview.20; Carbon's native owner is unavailable. Installation and loaded code
remain separate. Preserve the older report checkout, Starship owner-recovery
worktree, concurrent work and the two existing untracked bytecode files. Dated
source/rollout sections retain their original evidence boundaries.

## Preview.21 publication and managed rollout

Bryan requested review, publication and deployment after source qualification.
Review found no release blocker. The personal GitHub release publishes the exact
five qualified assets from `0d01779afb744805fcd007d7a8f4d80ddd5330d7`; fetched
bytes and GitHub digests match. Python 3.11/3.14 CI passes the 451-test suite,
inventory/worker validation and complete release build/verification. Source-only
native acceptance remains the bounded proof below, not a new production trial.

Published dotfiles `0d53a91bf375819320bd4fc9681a7c5639091344` updates three
pin/validator files together. Generic selectors/validators need no change.
The full dotfiles gate and isolated report-archive apply pass. All three canonical
host checkouts converge to that commit; Snap's eight unrelated Claude source
edits remain unchanged, and the already-absent retired source files on the remote
hosts match their published deletions without replacement or divergent history.

Snap OSS/work, Starship and Carbon verify preview.21 inventories/hashes/modes,
four roles/seven workflows, empty scoped diffs and fresh 17/four-tool stdio.
Across 2,587 existing protected paths only nine intended files change: two
selectors and the worker provenance manifest per host. All 33 saved bindings and
mtimes, all 30 captured native/MCP identities, native config/auth, old releases
and report configuration remain unchanged. No native cache or unclassified
protected change is observed. Report data/hosting stay outside the apply scope.

No daemon restart, global MCP refresh, real input or real-monitor recovery is
issued. Existing helpers/coordinators retain captured code until normal adoption;
sampled loaded versions remain preview.20. Carbon's fresh protocols prove its
selected entrypoints, with no loaded-owner claim or owner start. See the
[delivery receipt](reliability-packaging-results.md#preview21-soak-refinement-publication-and-rollout).

## Completed locally: soak-driven reliability candidate

Bryan selected `$adaptive-goal-loop` after the November 12 analysis. The
[plan](codex-plus-plan.md#selected-pass-soak-driven-reliability-refinement)
keeps coordinator identity, receipt tracking, integration and native acceptance
with the primary, with bounded validation/peer work delegated to Luna. No optional
escalation is configured. This historical pass prepared source and private
artifacts. The publication above supersedes its delivery boundary; production
recovery remains separate.

The research reproduced a false-offline mechanism after the coordinator changes
epoch without updating launch argv, and an early-acknowledgement receipt gap when
the coordinator exits before a consumed callback finishes. These are isolated
mechanism proofs, not a causal claim for every field refusal or missing receipt.
The implementation re-enters the captured release after handoff and observes
known running callback receipts independently of source expiry. Bounded passive
native history can reconcile missed terminal notifications; missing or conflicting
evidence stays unknown. Strict ownership, no replay, immutable history and the
original observation bounds remain in force.

Completed source: lifecycle `297c4f3`, argument/history refinements `751f3f9`,
and the native-discovered ephemeral-goal correction `6f47b31`. The clean 145-file
gate, **451 tests on Python 3.11.13/3.14**, ten skill validators, whitespace,
unified private release/relocated verification, preview.20 runtime/report rollback
and Pages checks pass. Canonical inventory still reports only the two preserved
pre-existing bytecode files.

Native 0.167.2 acceptance completes two automatic handoffs with the same correctly
recognized coordinator, original bounds and no duplicate start, followed by an
early-acknowledged/cancelled source and an 18-second callback whose terminal
receipt is recorded. Exactly two native Luna/max turns start and complete.
The extra ephemeral fork check discovers unsupported native goals; a corrected
metadata-only probe passes with no additional model turn. The initial combined
inspection failure and archived-fixture preparation refusal are retained in the
[qualification receipt](native-qualification-results.md#soak-driven-reliability-preview21-source-candidate).
All owned processes/credential copies are cleaned up; production owners, captured
config/auth/bindings and selectors are unchanged. Source, private candidate
artifacts and native evidence are separate from the published/managed preview.20.

## Preview.20 publication and managed rollout

Bryan requested publication and deployment after reviewing `f787ad6`. Immutable
release source `f787ad6f67d247bc8f132318b4350df08ee4b060` is published through the
personal github.com account. All five fetched assets match the qualified build
and GitHub SHA-256 digests. Python 3.11/3.14 CI passes the 428-test suite and
release build/verification. Runtime payload bodies match the native-qualified
candidate; worker definitions and explicit invocation remain unchanged.
Current guides and the walkthrough identify preview.20 and keep deferred-host
and loaded-code limits visible. The publication build passes 314 link/asset/anchor
checks, 15 release-claim checks and 37 focused Pages tests.

Published dotfiles `e73785e` updates only six pin/validator files together after
the release. Its full gate and actual isolated report-archive apply pass. Snap
canonical integration `84f8a7a` preserves divergent history and all eleven
unrelated dirty source files; Starship fast-forwards from the Agent Plus `c00942a`
base to `e73785e`. No Agent Plus preferences or launch behavior are changed by
this rollout.

Snap OSS/work and Starship verify all three manifests, exact payload inventories,
hashes/modes, four copied roles, seven workflow skills and empty scoped diffs.
Fresh stdio reports preview.20 with 17 monitoring/four reporting tools in all
three contexts. Read-only native discovery finds seven enabled workflows and
no retired aliases/errors without forced reread. This is not a new model trial.

Across 1,786 protected existing paths, six intended files change: the two
selectors and worker provenance manifest per host. Native config/auth, report
configuration, old releases and all 28 saved binding files/mtimes remain unchanged.
The later 23:49 UTC audit retains two changed existing Snap work native-system
skill cache files, with no new cache paths or unclassified protected changes.
Native owner identities remain exact. Snap keeps all 14 initial tracked
native/helper identities; Starship keeps 19 of 23 at that audit, with four
pre-existing MCP exits of unlocalized cause. No lifecycle action, owner
restart, global MCP refresh, real input or real-monitor recovery is issued.

Existing loaded versions remain separate: Snap's sampled OSS connection reports
preview.18, and three Starship monitoring samples report preview.19. Those helpers
and already running coordinators retain their captured code until normal native
adoption; installing preview.20 alone does not apply its logging fix to them.
Carbon remains unreachable after retry through Starship; deployment is deferred,
last verified on preview.18. Capture fresh preimages after it returns.
See the [delivery receipt](reliability-packaging-results.md#preview20-health-and-restart-publication-and-rollout).

## Selected refinement: health and completed restart follow-up

This is the historical source-only pass. The publication above supersedes its
delivery boundary while retaining its acceptance limits.

Bryan invoked `$luna-goal-loop` for the
[health/restart refinement](codex-plus-plan.md#selected-pass-health-diagnostics-and-restart-follow-up).
The source candidate was preview.20; published and installed selections were
preview.19. Luna owned doctor diagnostics and focused tests; the primary owned
native acceptance, coordinator log placement, integration and documentation.
Worker identities and explicit invocation remain unchanged.

Completed source qualification: the clean 145-file copy passes **428 tests**,
ten skill validators, unified private preview.20 build/verification and preview.19
runtime/report rollback verification. The Pages build checks 314 local
links/assets/anchors and 15 current-release claims. The working checkout retains
the two original bytecode paths; new task-generated caches were archived privately
and removed. The strict gate in this checkout still reports those two unexpected
files; the passing clean-source gate is reported separately.

The actual MCP-started preview.19 fixture exposed a log-descriptor blocker missed
by the earlier manually launched recipe. Preview.20 moves future coordinator
logs outside the frozen journal boundary, preserving the process/writer guards.
Real RTK descriptor tests cover held-journal refusal and post-release clearance
for both legacy and incarnation layouts; restoring the old log location makes
both cases fail. The source doctor now gives fixed diagnostic reasons/actions
without exposing native exception text or inferring embedded mode from absence.

The relocated candidate completes the native 0.167 restart-to-follow-up path:
one quiet MCP-registered read-only command watch, automatic handoff with original
bounds, one fresh admitted/acknowledged event and a completed callback. Both
persisted native turn contexts record Luna/max. The successful recipe uses two
started/completed turns; the retained failed preview.19 attempt completed one
setup turn. All 26 runtime payload members used for native acceptance match the
reviewed source bytes. Exact fixture cleanup, temporary credential removal and
unchanged production owner/config/auth/selectors/four saved binding files verify.
See the [qualification receipt](native-qualification-results.md#health-and-restart-follow-up-preview20-source-pass).

No public release, push, managed pin, live install, production restart or real
monitor recovery occurs in this pass. Preview.19 helpers retain their captured
launch behavior until ordinary code adoption after a separately selected upgrade.
Authenticated endpoint/MCP restart, long outages and daily-use reliability remain
open; the declared native baseline remains 0.162.1.

After the rollout snapshot below, a separate Agent Plus launcher repair removed
per-window animation overrides. Native 0.167 routes `codex agents` through normal
daemon eligibility; those overrides selected embedded mode. Starship now has a
reachable shared owner and two sampled conversations report preview.19 for both
monitoring/reporting, with 17/four tools. This is connection evidence, not an
inventory of recovered old watches. Snap has preview.19 selected; a separately
sampled daemon conversation still reports preview.18. Carbon remains unreachable
and last verified on preview.18. See [launch diagnosis](environments.md#native-launch-and-missing-conversations).

## Preview.19 publication and managed rollout

Bryan requested review, commit, publication and deployment on 2026-11-07. Release
source `0259d96` is published, with all five fetched assets verified against the
reviewed bytes and GitHub digests. The 145-file gate, 420 tests and ten skill
validators pass. Both Python 3.11/3.14 CI jobs pass. Initial CI exposed mismatched
real/fake monotonic clocks in older engine fixtures; `0259d96` aligns their clock
domains without changing runtime bytes. Those bytes match the native-qualified
candidate below. Worker identities and invocation remain unchanged.

Published managed pins `ff73822` advance URLs, revision, checksums and validators
together. The full dotfiles gate and actual isolated report-archive apply pass.
Scoped canonical integration is Snap `3afe1ee` and Starship `ff73822`; unrelated
Snap edits/history remain intact. Staged manifests, exact payloads/modes, copied
four roles/seven skills and empty scoped diffs verify on both hosts. Fresh stdio
reports preview.19 with 17 monitoring/four reporting tools in all three homes.

Across 1,684 protected paths, six intended existing files changed: the two
selectors and worker provenance manifest per host. Native config/auth, report
config, native caches, older releases and all 28 saved binding files/mtimes remain
unchanged. Snap preserves all 12 initial native/helper identities. Ten of 14
initial Starship MCP processes exited during the elapsed work with unlocalized
cause. At that rollout, its default native control socket was already absent
before installation and remained unavailable; no owner start/restart was attempted. Snap's sampled
loaded monitoring connection still reports preview.18, while selected/fresh
entrypoints report preview.19. No global MCP refresh, real input or incident
recovery occurred.

Carbon remains offline on its trusted Starship route and Tailscale after retry;
there is no current installation claim or apply. Capture fresh preimages and
validate its overrides before continuing from the published pins. The site now
distinguishes managed source selection from verified per-host installation, so
this deferred host is visible. See the [delivery receipt](reliability-packaging-results.md#preview19-restart-recovery-publication-and-rollout).
The earlier source-only receipt below is historical; this publication request
supersedes its delivery boundary. Existing native connections adopt on normal
reconnect; installation does not complete the outstanding real-source soak.

<a id="unreleased-preview19-daemon-restart-recovery"></a>

## Historical source qualification: preview.19 restart recovery

This section records the original source-only pass. The publication receipt
above supersedes its release/installation boundary; the refinement above records
the later Starship launcher repair.

Bryan selected `$adaptive-goal-loop` for the Starship restart fix on 2026-11-05.
The [restart contract](owner-recovery.md#daemon-restart-candidate-preview19) and
[selected plan](codex-plus-plan.md#selected-pass-daemon-restart-recovery-2026-11-05)
preserve the native owner and archive/history model. Luna supplied the bounded
zombie/withdrawal classifier fixes and focused regressions; the primary owns
handoff, continuation, stale inspection, packaging and acceptance. No escalation
target is enabled. Production Starship monitoring and its daemon remain untouched.

Source candidate `7a54f41` is separate from published/managed preview.18. Its
clean 145-file worktree passes all **420 tests**, ten skill validators, unified
private release build/verification and relocated runtime/report installation.
The Pages build verifies 310 links/assets/anchors and 15 current-release claims.
The canonical checkout retains only the two pre-existing untracked bytecode
files; its strict inventory failure is not hidden by deleting those files.

The actual relocated preview.19 runtime passes a real **0.167.0** disposable
daemon restart: the same coordinator hands off a passive peer watch, an opted-in
read-only periodic command and a future reminder. Original expiry, source grant
and event allowance survive; a lost expired command stays quarantined. A paused
native goal continues to hold delivery, with no admitted input or started model
turn in that acceptance recipe. Fixtures cover rollback-proof monotonic bounds,
legacy missing anchors, staged-counter corruption, delayed launchers, stopping
during handoff, crash retry, exact cached selectors and old callback fencing.

An exploratory idle-input admission probe exposed native 0.167 immediate
consumption: one native turn began before attempted withdrawal, which remained
`not_pending`/unknown. Its withdrawal assumption failed; no handling, successful
model inference or completion is claimed. It is separate from the zero-turn
automatic restart recipe, not evidence of a completed end-to-end model follow-up.
All seven disposable daemon replacements and their coordinators are cleaned up.
Raw captures and the corrected admission accounting stay outside source.

The actual fetched preview.18 runtime/report archives remain verifiable. A
preview.18 helper reads the new selector and explicit quarantine receipt in a
fixture, but its default list lacks the new warning and it gains no new runtime
behavior. Source, private artifacts, selected installation and loaded helpers
remain separate. No new public release, push, managed pin, apply or live incident
repair occurred. Starship's owner and all 24 pre-existing binding files/mtimes
match the original inspection; Snap's native owner also remains unchanged.

Remaining acceptance is managed adoption and real daily use. Unloaded peers and
legacy registrations without a trustworthy lease anchor remain quarantined;
unknown commands/messages are not replayed. Authenticated endpoint/MCP restart,
long outages, natural model follow-up after restart and the original Chrome
debugging failure are not established by these bounded fixtures. Publication and
chezmoi rollout remain a separately selected pass.

## Preview.18 published and deployed

Bryan requested review, commit, publication and managed deployment on 2026-11-05.
The [publication plan](codex-plus-plan.md#selected-publication-preview18-named-tasks)
supersedes the source-only boundary below. Release source `6950045` is published
and verified against all five fetched asset digests. Managed source `a84f9b0`
adds the three named task externals/current Terra role and removes the conflicting
retirement rule, with a real apply fixture proving current Terra survives cleanup.
The source gate, 387 tests, ten skill validators, Python 3.11/3.14 CI and full
dotfiles gate pass. Existing worker/legacy payloads remain byte-identical.

Snap OSS/work, Starship and Carbon verify all three manifests, four role files,
seven skills, private modes and empty scoped diffs. Snap/Starship fast-forwarded
to `a84f9b0`; Carbon preserves its earlier source lineage with scoped integration
`78cfb0c` (ahead one/behind five relative to the fetched main). All four native
homes discover seven enabled skills, no retired aliases and no errors without
forced reread. Fresh MCP entrypoints report preview.18 with 17/four tools.

The audit covers 2,126 existing protected paths: 15 intended existing paths
changed; older releases, config/auth, unrelated files and native caches remain
intact. All native daemon identities remain. Two pre-existing Starship MCP
connections exited with unlocalized cause; 38 of 40 initial native/helper
identities remain. No restart, global MCP refresh or real-session input occurred.
New named-skill model execution remains unqualified, especially current Terra.
See the [delivery receipt](reliability-packaging-results.md#preview18-named-task-publication-and-rollout).

## Completed source follow-up: GPT-6.1 Terra task

Bryan requested `$terra-task` alongside the named Sol/Astra tasks. The unreleased
preview.18 source now has seven worker workflows and four default roles.
`terra-6-1-xhigh` pins `gpt-6.1-terra` / `xhigh`; legacy `terra-xhigh` and its
GPT-5.6 workflow files remain byte-identical. Both task variants use the same
invocation name, so select one deliberately and migrate through its configuration
owner rather than merging discoverable copies or blanket-removing current paths.

The task uses the existing explicit review/investigation/implementation contract,
with no automatic Terra routing or new goal loop. The 142-file clean gate,
387 tests, seven worker skill validators and local Pages/browser checks pass.
Real archive fixtures verify both generations' separate pins, exact new skill
bytes, relocation and explicit-only metadata. The current-Terra role is not
exposed here; no Terra execution, retry or restart is claimed. Preview.17
remains published/installed. See the
[follow-up qualification](worker-escalation-results.md#terra-task-extension-2026-11-05).
Before a future managed rollout, reconcile the existing `.chezmoiremove` rule
for `.codex/skills/terra-task` with the chosen variant and new published pins.
It remains untouched in this source pass.

## Completed source pass: explicit Sol and Astra tasks

Bryan invoked `$adaptive-goal-loop` for the
[named-task plan](codex-plus-plan.md#selected-pass-explicit-sol-and-astra-tasks).
The unreleased preview.18 source candidate adds `$sol-task` and `$astra-task`
using the existing fixed roles. A named request selects one review, investigation
or implementation while preserving the primary; it needs no automatic escalation
grant or primary detection. Review returns evidence without implementation edits.
The four existing workflows and native role bytes remain invariant.

Luna owns the new skill files and packaging/metadata/test slice; the primary owns
design, integration, documentation and acceptance. This pass prepares validated
source and a private package candidate. Preview.17 remains the published and
installed release; no release, managed pin change, live apply or owner restart is
part of this source pass. The 139-file clean candidate passes all 387 tests, six
worker skill validators, unified private build/verification and local Pages/browser
checks. Independent Luna contract rehearsal found no substantive mismatch; it is
not new Sol/Astra execution proof. See the
[qualification receipt](worker-escalation-results.md#explicit-named-tasks-preview18-source-qualification-2026-11-05).
Keep runtime captures and fixture evidence outside source.

## Preview.17 published: four canonical workflows

Bryan approved the [four-workflow cleanup](codex-plus-plan.md#completed-cleanup-four-canonical-workflows).
Preview.17 source `047f6e1` removes both worker-name compatibility entries from
source, archives and current setup. Four canonical workflow bodies/metadata and
native role files remain byte-identical. The 135-file source gate, four skill
validators, relocated archive checks, 387-test CI and Pages/browser checks pass.
The real chezmoi fixture validates deletion scope, dry-run preservation, canonical
and unrelated-file retention, unknown-host exclusion and absent-path convergence.

Public dotfiles `7b1beeb` advances pins/checksums/validators and declares retired
paths. Narrow canonical integration commits are Snap `c56d940`, Starship
`3bdb059`, Carbon `8508597`. Installed manifests, roles, four workflows, selectors
and absence of both old directories verify, with empty scoped diffs in all four
native homes. Native discovery exposes only the four distinct canonical names;
Snap work and Carbon needed a supported skill-cache reread. No model turn was
run for this cleanup. Snap work's project-CWD scan has four user entries; a
home-directory scan also exposes the existing OSS copies as repo-scoped entries.
The separate native homes and policies remain unchanged.

Native owner identities, configuration, credentials, older releases and unrelated
files are preserved. Four pre-existing Snap MCP connections and four Starship
connections exited during the pass with unlocalized cause; no lifecycle action
was issued. Other pre-existing identities remain. Post-discovery audits found no
extra protected-file or native-cache changes beyond the 40 intended deployment
changes across 2,004 protected files. No daemon restart, global MCP refresh or
real-session input occurred. The full dotfiles gate retains the unrelated
OpenCode `--pure` failure after Codex checks. Historical receipts and immutable
preview.16 assets remain intact. See the [cleanup receipt](reliability-packaging-results.md#preview17-four-workflow-cleanup-and-rollout).

## Preview.16 published and deployed

Bryan selected the adaptive rename goal loop on 2026-11-03. The
[focused plan](codex-plus-plan.md#completed-pass-adaptive-workflow-names) makes
`adaptive-task` and `adaptive-goal-loop` canonical while retaining the existing
worker names as explicit-only compatibility entries. Preserve one policy body,
Luna identities, role pins, invocation boundaries, concurrent edits and live
owners. The 139-file candidate passes 387 tests, six workflow/compatibility skill
validators and Pages checks. Canonical policy bodies differ only in identity
references; native roles and Luna skills are byte-identical to baseline.
Immutable release `b13cc66` is published and Pages is current. Public dotfiles
commit `928da79` was integrated narrowly on Snap (`013b9b8`), Starship
(`d95b412`) and Carbon (`4b38145`); exact installed payloads and empty scoped diffs
pass. All 53 existing native/helper process identities were preserved through
their scoped deployment checks. Fresh MCP discovery reports
version16 with 17 monitoring/four reporting tools in all four native
homes. Native `skills/list` with `forceReload=false` discovers all six entries
enabled without errors on Snap OSS and Starship. Snap work's native control
socket is absent, so no native discovery claim or owner start is made there.

Carbon initially went offline after preflight. Once it returned, its earlier
snapshot was retained and a fresh baseline captured the changed source head and
unchanged installed bytes. The same scoped integration, backup, stage, selection,
doctor, protocol and final payload checks passed. Its cached native skill list
initially showed four names; the documented `skills/list` disk refresh then
exposed all six enabled entries with no errors. Both existing process identities,
configuration, credentials and managed workflows were preserved. Native-owned
built-in skill-cache changes were also observed during discovery and retained
under native ownership; counts and evidence limits are in the receipt.
No daemon restart, global MCP refresh or real-session input occurred. Snapshots and captures
stay outside committed source. See the [current receipt](reliability-packaging-results.md#preview16-publication-and-managed-rollout).

## Preview.15 published and deployed

Preview.15 is public from immutable source `0767e91`, with the polished worker
chooser and all nine HTML guides at the existing public Pages site. Python
3.11/3.14 release CI, 385 tests, four worker skill validators, fetched artifacts,
Pages metadata/links and desktop/mobile browser checks pass. The permission
policy remains verbal/default-off; no persistent escalation grant was installed.

Dotfiles pin/validator commit `6eaf5fc` is published independently of the divergent
canonical checkouts. Scoped integration/apply verifies preview.15 on Snap OSS/work,
Starship and Carbon, including three private native roles, four skills and aligned
monitoring/report payloads. Native owner identities and configuration are preserved;
no daemon restart, global MCP refresh or live-session input occurred. Some
pre-existing MCP connections exited with unlocalized cause; fresh stdio tools
report version15, while existing loaded conversations remain independent.

Carbon initially went offline after preflight. Once it returned, the original
snapshot was retained and a fresh preservation baseline was taken. Its installed
state and canonical source head were unchanged. Scoped integration, retained
backups, staged manifest verification, selection, doctor and fresh MCP discovery
then passed. All 431 protected paths were audited; 15 intended existing files
changed, and both pre-existing process identities were preserved. No native
owner restart or global MCP refresh was needed.

See the [delivery receipt](reliability-packaging-results.md#preview15-worker-policy-and-guide-publication)
for source/release/managed/installed/runtime evidence. Unrelated chezmoi edits and
history remain preserved. The full dotfiles gate retains the separately reproduced
OpenCode `--pure` failure after passing Codex checks. Private deployment state is
under the current preview.15 state directory; no raw captures are committed.

## Preview.15 preparation: primary, Luna and one escalation target

Bryan's post-research decisions are reconciled in the
[selected design](worker-routing-design.md#selected-design-primary-luna-and-one-escalation-target)
and [next plan](codex-plus-plan.md#selected-plan-primary-luna-and-optional-escalation).
The user chooses the native primary; adaptive routing offers direct work, useful
Luna assignments and one opt-in escalation target. Terra can select Sol or
Astra; Sol can select Astra; defaults are none. Reviews and second opinions use
that same target, with no separate review flag or quality/economy selector.
The operational tiers are Astra / Sol+Terra / Luna, with no claim of a universal
capability ordering or automatic Sol/Terra cost substitution.

Only three worker roles are needed: existing Luna/Sol plus the candidate Astra
role. Terra is a normal primary and needs no automatic worker role. Escalation
configuration uses the request/existing user guidance, keeping native pins and
managed ownership. No recursive escalation, automatic primary switch or
concealed alternative target is authorized. Unknown primary metadata holds
automatic escalation; the source helper was initially an unpublished candidate,
and worker-only installations retain direct/Luna use without monitoring.

Bryan selected the implementation goal loop after reviewing the plan. The plan
is committed as `f40b32a`; core implementation is `295ed24`, followed by local
qualification refinements. Only the two adaptive skills gain the policy. The
existing Luna role and both explicit Luna skill identities/bodies/metadata remain
byte-identical. No new settings file or service is introduced.

The initial 135-file candidate passed 383 tests, four worker skill validators and
complete private build/verification. Two core builds are byte-reproducible. The
Pages candidate verifies 301 local links/assets/anchors and 15 release claims.
Three native worker starts across nine turns qualify Sol-primary/Astra review,
explicit Luna implementation despite escalation permission, an explicit Sol
control and policy review, missing controls and a native pin conflict. All four
owned primary fixtures and three children are settled, archived and unloaded.
Terra-primary routes and real provider/model failures retain their evidence gaps.

The preparation preserved installed preview.14 and existing native owners. Fixture-generated
trust entries were removed through the version-checked native config owner with
no reload; the original config hash is restored. All 17 protected installed/config
paths match baseline. The same two untracked bytecode files remain outside the
clean export. See the [qualification record](worker-escalation-results.md) for
source, artifacts, model selection, accepted results and limits. No push,
publication, release or fleet apply occurred. Older proposals below retain their
historical limits.

## Review fixes qualified locally

Fix `92be2d6` makes the reporting-only context CLI return structured unknown
selection when its optional native client is absent, and includes the qualification
record in the worker artifact. Packaged relative documentation links are checked;
larger-plan references use immutable source URLs. Both real-archive regressions
fail on the previous source and pass on the fix. The complete suite now passes
385 tests, with the same 135-file inventory, four worker skill validators and
unified private build/verification. Roles and all four skill bodies/metadata
remain unchanged. Permissions remain natural-language instructions.

The matched native follow-up used one continuing Sol primary and the same
read-only request: omitted escalation permission selected Luna, explicit Astra
permission selected Astra, and revocation selected Luna again with no new turn
on the existing Astra worker. Each completed review was independently checked
by the primary. Three workers and six native turns settled error-free within the
four-start/twelve-turn cap. All four owned actors were archived/unloaded, and
fixture payload hashes/modes remained identical. The controller separately
verified loaded worker model/effort; primary-visible metadata limits were reported.

The fixture's generated trust entry was removed through the native config owner
with version checking and no reload. All 17 protected installed/config paths and
the daemon identity match baseline. No release, push, installed-policy patch,
fleet apply, owner restart or real-session interruption occurred. The existing
two bytecode files remain untracked. See the
[review qualification](worker-escalation-results.md#matched-native-permission-results)
for outcomes and remaining limits, including Terra and active-writer lifecycle.

## Research candidate: model facts and routing preferences

This earlier candidate is superseded by the selected proposal above; its
quality/balanced/economy selector is not part of V1.

The latest [focused capability research](worker-routing-study.md#focused-capability-evidence-astra-sol-and-terra-2026-11-02)
reviews independent Codex/agent evaluations and mixed first-person experiences.
It supports conditional priors rather than an Astra > Sol > Terra capability
ladder: Sol has strong coding value, Terra is a general coding candidate, and
Astra is a possible frontier alternative. Some Terra workloads reverse its
nominal token-price advantage; effort/harness choices matter. The
[draft refinement](worker-routing-design.md#capability-evidence-refinement-after-focused-research)
removes automatic Astra-as-upgrade language. Public CSV score arithmetic was
checked without running inference. Native access/fit and our own accepted-task
savings remain separate, unproved gates.
The focused research goal is complete as documentation/report work. A clean
export passes repository/skill validation and five validator fixtures; 117
documentation links and all 91 protected non-document source files verify.
The capability report's HTTP bytes and desktop/mobile data controls verify.
Planning edits remain local/uncommitted and preserve the prior research work;
native worker inference, implementation and deployment have not started.

The 2026-11-02 [research follow-up](worker-routing-study.md#follow-up-model-facts-and-routing-preference-2026-11-02)
and [draft design](worker-routing-design.md#draft-model-aware-routing-preferences-2026-11-02)
separate attributed model facts, native eligibility, user configuration and the
initiating primary. High/mid/low expresses a quality/balanced/economy preference
among credible task-specific routes without fixing a model or weakening
acceptance. The general design includes Luna, Terra, Sol and Astra, with live
eligibility scoped to each session. Terra's absence here does not exclude it
from supported profiles or other environments. Explicit Luna task/goal-loop
workflows keep their separate Luna-only contract.
Terra is a general worker candidate, including coding/configuration and
investigation. Its advertised writing/visual positioning is source context,
not an established task-routing advantage or a dedicated assignment bucket.
The current official Standard credit table puts Terra at half Sol's rates,
correcting the earlier opposite working premise; included subscription usage
and actual accepted-task cost remain separate questions.

The [next qualification plan](codex-plus-plan.md#research-pass-model-aware-worker-preferences)
can use Astra/Sol/Luna while Terra access remains unqualified here, with
Terra-present/absent and Terra-primary policy fixtures kept distinct from native
execution. The older Terra gate applies to this environment's execution, not
to general design support or all routing research. Source
selected-primary inspection and the prior Luna handoff are useful prerequisites;
they do not prove Astra execution or the new routing policy. This research
updated planning documentation and published a separate HTML review report.
It ran no model/worker trial, account catalog refresh, skill installation,
release/fleet publication or native-owner lifecycle action. Current skills,
native agent pins and invocation rules remain unchanged. The second research
review settles V1 on request/user-guidance preferences and native role pins,
with no new persistent configuration schema. All 22 documented policy cases
were reviewed as tabletop decisions, including first-use access, worker-only
exclusions, changing primary/preferences and unavailable billing telemetry.
See the [review findings](worker-routing-design.md#second-research-review-findings-and-readiness).

The initial research snapshot passed the clean 133-file repository gate,
382 existing fixture tests and all four worker skill validators. The subsequent
general-Terra/initiating-primary refinement passes the clean repository gate,
five existing validator tests, 110 local documentation links/anchors and
`git diff --check`; non-document source is unchanged. The working
checkout's strict inventory still rejects its two pre-existing untracked
bytecode files; they remain preserved. All 91 non-document source files match
HEAD. Research cases are a proposed qualification matrix, not executed routing
tests. No new functionality or savings claim follows from these checks.

The second review passes the clean repository gate, five validator fixtures,
all four worker skill validators, 112 local documentation links/anchors and
whitespace checks. The HTML report's published bytes verify over HTTP; both
local and published copies pass two viewport loads and 18 interactive states
in an owned browser. The report publisher started its configured shared report
server and left it running; this is separate from native agent ownership.
Review/report captures remain private and outside source. No worker-policy
implementation, source commit/push or managed deployment occurred in this pass.

## Preview.14 worker correction published and deployed

Bryan's confirmed native-control discovery fix is published as preview.14 from
`dc19a82`; dotfiles pin `59a889a` is published and scoped-applied on Snap OSS/work,
Starship and Carbon. The release excludes the separate selected-primary/Terra
research candidate. All four worker skill bodies now inspect actual declarations
and call collaboration controls directly with the explicit Luna role/no forked
history. Invocation metadata, model/effort pins and routing remain unchanged.

See the [publication/rollout receipt](reliability-packaging-results.md#preview14-worker-discovery-publication-and-rollout).
All 376 focused tests pass locally and in Python 3.11/3.14 CI; four skill validators,
reproducible fetched assets, prior-release rollback and installed inventories/modes
verify. Fresh MCP discovery reports 17/four tools at preview.14 in all four
contexts. The full dotfiles gate retains the unchanged OpenCode `--pure` failure.
Of 1,516 protected paths, only 40 intended worker/selector/provenance paths changed.
Native daemon identities remain unchanged. Starship MCP processes exited during
the rollout and subsequent verification; their cause is unlocalized. The
configured Starship report URL returns 200. No lifecycle action or global MCP
refresh was issued. Existing conversations can retain older loaded MCP metadata.

## Local candidate: native catalog ownership repair

The [repair results](three-model-routing-results.md#native-catalog-repair-candidate)
and [rollout plan](codex-plus-plan.md#planned-fix-native-model-catalog-ownership)
record the 2026-11-01 goal loop. During preparation, both native homes selected
the stale managed snapshot; the installed bundle includes Terra. Bryan then
authorized the scoped local repair. Both Snap homes' config and ChatGPT profile
files now omit the override; only that key changed semantically in each of the
four files. The canonical chezmoi candidate explicitly migrates only
integration-owned paths. `codexCatalogOnly` preserves every other live key
and rejects a provider transition. ChatGPT profiles drop their redundant catalog
line when the root uses OpenAI.

Native profiles cannot clear an inherited catalog. For the optional OpenRouter
default, the candidate keeps a compatibility snapshot refreshed by native Codex
for each home's account, with fresh-cache provenance and an explicit offline
fallback. Ori remains isolated from native credentials/history. No new catalog
service, launch refresh, worker identity or routing policy is introduced.

Focused managed checks and native 0.166.0 loopback tests pass, including eight
provider/profile/home combinations, distinct synthetic accounts, complete new
model metadata and rejected silent fallback. The full chezmoi gate reaches an
unrelated Claude fixture/Niri-staging failure reproduced on the pre-change
baseline. Preserve the divergent chezmoi history and overlapping provider edits;
this goal does not publish them. Source preparation is separate from installed
configuration, a loaded owner's inventory and backend inference acceptance.

The [applied repair evidence](three-model-routing-results.md#scoped-snap-repair-applied)
records exact rendered-byte/mode verification and 128 unchanged protected paths.
Both daemon identities are unchanged. Fresh native `debug models` reads now
successfully update each home's account-scoped cache to version 0.166.0, but
both server catalogs contain nine models and omit Terra. Restarting a daemon
alone does not address that result. Investigate account/upstream availability
before another Terra execution trial or three-tier worker changes. The optional
compatibility refresh helper remains a source candidate; no managed catalog
generation, worker payload, other host or daemon restart was part of this apply.

The subsequent [upstream check](three-model-routing-results.md#upstream-catalog-omission-localized)
confirms Bryan's restarted default owner still omits Terra. A minimal native home
and a direct authenticated OpenAI catalog GET both return the same nine models,
with HTTP 200 upstream and no Terra. Both homes select one ChatGPT account.
This excludes the repaired local config as the current omission's source;
account/workspace access, rollout and an upstream defect remain to distinguish.
Official guidance includes Terra on paid Codex plans and supports this CLI
version; the public status page reports no active incident. Keep the raw captures
and account details private, and use the prepared sanitized reproduction for
an account-specific support check when appropriate.

## Local candidate: three-model routing qualification

The 2026-11-01 [spike](three-model-routing-results.md) qualifies selected-primary
inspection through native loaded-thread metadata and an opt-in source
`codex-plus-context --primary` mode. Eight native control turns verify selection
changes/inheritance; the helper passes four live reads and rejects an archived
caller. Configured selection is explicitly distinct from execution telemetry.

Both exact Terra/XHigh inference attempts failed with `modelNotFound`, including
a retry with an owned thread's private catalog override. The managed catalog
omits Terra while the installed binary's bundled catalog includes it; the
remaining owner-cache/account/upstream cause is unresolved. Keep adaptive
routing, existing agents and Luna workflows unchanged. Both failed fixtures and
both successful controls are archived/unloaded. Follow the spike's continuation
gates before introducing a Terra worker or claiming Terra-primary escalation.

This is a local source candidate, not a release or deployment. Existing owners,
production configuration, installed selections and unrelated bytecode are
preserved. Candidate `4fe5ae6` passes 382 tests, a clean 133-file inventory and a
complete private release build/verification. The relocated context CLI works,
all 18 worker payload files are unchanged and all 375 protected files match.
The gated research pass is complete; final evidence is in the results.

## Lifecycle guide publication

Completed 2026-11-01 under Bryan's separate publish/deploy request. Reviewed
source `52ab312` and its preceding documentation commits are pushed to personal
github.com main. Pages build/deploy and Python 3.11/3.14 validation pass; each
Python job ran 376 tests and verified a complete release build. The deployed
14-file site matches the reviewed build, and all 13 served files return HTTP 200
with identical bytes. All 45 public browser checks pass. The agent guide is now
public at `/manage/` and its exact Markdown export at `/manage.md`.

See the [publication receipt](pages-deployment.md#agent-first-lifecycle-publication-2026-11-01).
This is a documentation deployment: no new product version/assets, runtime apply,
fleet mutation or daemon restart. Earlier fixture and native-acceptance limits
remain unchanged. The local-candidate sections below retain their dated scope.

## Lifecycle review and refinement

Completed 2026-11-01 against the local lifecycle candidate. The guide now routes
read-only and partial installations explicitly, pins the public GitHub host and
preserves custom monitoring bounds/allowlists as well as paths and policy. The
builder preserves attributed table cells, checks that all seven rendered action
requests appear exactly once and gives copy buttons distinct accessible names.

All 61 targeted tests and 45 browser checks pass. The three new regressions fail
against the previous builder. Released preview.13 generators pass five custom
configuration checks; a host-pinned metadata download succeeds with an inherited
enterprise host. The site still has nine HTML guides, an identical raw Markdown
export, 299 checked local links and 15 consistent current-release claims. See the
[review receipt](lifecycle-guidance-results.md#review-and-refinement-2026-11-01).

No new native actors, watches or messages were created, and the earlier idle
ephemeral fixture was not touched. Runtime sources, production configuration,
installed selections and active processes are unchanged. That review left a local
candidate; the publication receipt above records its subsequent deployment.

## Completed local pass: agent-first installation and maintenance

The [selected plan](codex-plus-plan.md#completed-local-pass-agent-first-installation-and-maintenance)
is complete as a local candidate. [The agent guide](manage-agent.md), `/manage/`
and its exact `/manage.md` export now provide seven short lifecycle requests.
README, landing and setup lead to that route; the human overview and component
references remain available. Existing archive installers and configuration owners
remain in place. Plugin migration is parked; its evidence below remains valid.

Candidate `e1b2d17` replaces moving-main worker setup with verified release
provenance and documents preservation/defer paths for cleanup and uninstall.
Both published preview.12/.13 artifact sets verify. Eighteen disposable lifecycle
checks, three failed-upgrade assertions and four synthetic manager assertions pass.
A fresh owned native actor completed read-only inspection from the short prompt;
agent-led installation and native MCP activation remain unqualified. The final
site passes 27 browser checks and all 58 relevant existing tests. See the
[full results and limits](lifecycle-guidance-results.md), including the corrected
first-trial collector failure.

The successful durable actor is archived/unloaded. One initial ephemeral test
thread remains loaded and idle: native archive/resume/delete reject its missing
persisted rollout, and unsubscribe from a new connection leaves it loaded. No
daemon restart was attempted. Owned preview servers and the manual MCP child are
stopped; all 596 protected paths and 13 baseline process identities match.

That preparation pass committed the candidate locally and performed no production
installation, watch, peer message, push, publication, deployment or restart.
The publication receipt above records its subsequent deployment without a runtime
release or fleet repin. The prior plugin documentation commits and existing
untracked bytecode files remain preserved.

## Plugin exploration: isolated installation works; migration deferred

The [plugin distribution-fit loop](codex-plus-plan.md#completed-exploration-native-plugin-installation-and-distribution-fit)
completed 2026-11-01 with a defer-migration recommendation. Native CLI 0.166.0
installs, lists, rolls back, upgrades and removes the private candidate without a
desktop app or new daemon. Forty unchanged release source files plus two portable
manifests form a reproducible local candidate; native installation preserves its
bytes/modes. Manual installed-payload stdio probes discover 17 monitoring/four
reporting tools and publish/retrieve a private report with hosting disabled.

Version changes delete the previous cache directory. Captured stdio servers keep
answering, but the removed version's helper path cannot be launched. Safe native
active updates are unqualified. The existing owner sees the private-home plugin
as uninstalled/disabled; no supported private installation scope on that owner
was qualified. Caller metadata, native policy/coexistence and the dependent
A-watches-B trials remain open. No native actor was created. See the
[full evidence and remaining scope](reliability-packaging-results.md#plugin-installation-follow-up-isolated-cli-and-lifecycle-gates).

All 596 protected paths and 13 baseline native/report process identities match.
The private install/marketplace are removed, both owned stdio processes closed,
and the private report/candidates retained. Workers, preview.13 managed selections,
production config and active owners are unchanged. Official local-MCP directory
submission separately requires partner allowlisting; our eligibility is unknown.
No runtime code, new installer, publication, push or managed deployment is part
of this research result.

## Preview.13 publication and rollout

Completed 2026-11-01 under the [selected plan](codex-plus-plan.md#completed-pass-preview13-publication-and-preservation-first-rollout).
Release source `5e6c9dd` and dotfiles pin `29d4d1d` (rollout receipt `8b191e6`) are published. Snap OSS/work,
Starship and Carbon select verified preview.13 workers, monitoring and reporting.
Both installed doctor formats and fresh MCP protocol discovery pass in all four
contexts. All 369 tests pass on Python 3.11/3.14; five fetched assets match two
reproducible builds and relocated qualification. Release CI and public guide
checks pass independently. See the [full receipt](reliability-packaging-results.md#preview13-publication-and-managed-rollout).

All 1,349 protected paths are preserved except the three intentional worker
version/provenance metadata updates; all 26 recorded native/report process
identities and HTTP baselines match. Canonical chezmoi sources have the scoped pin
commit and empty target diffs while preserving divergent history and 25/0/2
unrelated dirty paths on Snap/Starship/Carbon. No daemon/report-server restart or
global MCP refresh occurred. Loaded MCP processes reconnect normally; this
conversation still reports preview.11 against selected preview.13. Ordinary-use
follow-up acceptance remains open, and unified plugin distribution stays deferred.
The earlier local-candidate scopes below are historical.

## Current scope and entry points

The [release-claim boundary correction](reliability-packaging-results.md#review-correction-release-claim-boundaries)
completed 2026-11-01 under the
[selected plan](codex-plus-plan.md#completed-pass-release-claim-boundaries-and-candidate-readiness).
Candidate `b45728b` checks published and managed guide declarations independently
of source artifact versioning, accepting release/rollout lag and rollback while
rejecting contradictory claims. Self-contained fixtures repair the direct Pages
test invocation. All 369 tests pass on Python 3.11/3.14; both direct Pages tests
and discovery work without `PYTHONPATH`. Three external guide builds verify all
15 claims and 234 links/assets/anchors each; 24 focused browser checks pass.
The clean 130-file inventory and worker checks pass. All three component source
inventories and the two preserved bytecode files are unchanged. No native actors
or new artifact qualification were needed. Commits remain local; push, version
selection, publication and managed apply are separate actions. The earlier
364-test/artifact receipt below retains its original candidate and dated scope.

The [everyday reliability and native packaging pass](reliability-packaging-results.md)
is complete as a local candidate. Current-release claims are corrected and checked
by the Pages builder; the existing doctor adds opt-in `--human` while retaining
default JSON and its exit behavior. Code candidate `bceda12` passes 364 tests on
Python 3.11/3.14 and reproducible relocated archive checks. It retains the source
version constant only for private validation; it must not replace preview.12's
published assets. The final tracked-file inventory is 130 files.

Native plugin discovery works but prefixes skill names; worker registration and
installed-plugin caller metadata remain unqualified. The decision is partial fit:
retain archives/chezmoi and defer unified plugin distribution. Selected diagnostic
and historical incident evidence does not complete real-work follow-up acceptance.
This pass starts no native actors, model turns, watches or messages. All 1,349
protected paths and 26 recorded native/report process identities match baseline.
Preview.12 remains selected; publication, push and deployment are separate gates.

The separately authorized review follow-up closes ordinary endpoint setup and
live cancellation with three completed owned native turns on Snap OSS 0.166.0.
The source kept running after its one change callback and stopped only after the
explicit request, before expiry and below its event limit. A post-stop endpoint
change produced no reads or callbacks during 30.3 seconds. The fresh actor is
archived/unloaded and its endpoint/controller are closed. See the
[follow-up evidence](native-qualification-results.md#review-follow-up-ordinary-setup-and-live-cancellation).
Preview.12 source `f6ec874` includes the attention correction and explicit
preview.11 monitoring/reporting verification and rollback support. Publication
and scoped managed rollout completed on Snap OSS/work, Starship and Carbon.
All five fetched assets match two builds; 354 tests, Python 3.11/3.14 CI, public
Pages delivery and actual browser checks pass. Installed payloads and fresh MCP
protocol discovery verify preview.12. All 1,186 protected paths and 26 recorded
native/report process identities match baseline. Default chezmoi sources now
select this release while retaining unrelated edits and divergent local history.
The full dotfiles check passes Plus gates, then encounters the unchanged OpenCode
`--pure` failure. See the
[publication and rollout receipt](native-qualification-results.md#preview12-publication-and-managed-rollout).

The initial [native qualification and operational clarity pass](native-qualification-results.md)
completed 2026-10-31 within the [selected plan](codex-plus-plan.md#planned-pass-native-qualification-and-operational-clarity).
Two owned independent conversations used 17 native turns across the installed
preview.11 run and one affected repeat on the existing Snap OSS 0.166.0 pair.
Peer messages, blocker follow-up, normal MCP inspection, a reminder, fresh recap,
explicit stop, invented clean recovery/history and foreground interruption have
their scenario limits in the results. Both actors are archived/unloaded, queues
are empty and no fixture process remains. The observer's initial invocation
failure and conflicting fixture limits are retained; the repeat's command watch
was registered by the controller CLI, not by a natural-language actor request.

Correction `9804d99`, now released in preview.12, removes explicitly cancelled terminal source
errors from current watch attention while retaining history and unresolved
delivery. That pass passed 353 tests, a regression that failed before the fix, two
identical package builds and relocated CLI/MCP discovery. Native candidate
inspection confirmed zero current entries and preserved error history. All
139 protected local paths and 13 baseline native/report-related process
identities match baseline; selected releases, private configuration and the two
untracked bytecode files are preserved. Publication, release-version selection,
push and chezmoi rollout were outside that initial pass; the receipt above records
their subsequent completion.

The initial overview's read-only checks found Snap OSS's selected preview.11 manifests
valid and this conversation's two MCPs reporting preview.11. Both CLI and owner
reported native 0.166.0; general compatibility remains unestablished, with bounded
scenario evidence now recorded above. Snap OSS reporting now verifies over HTTP
200, and the public landing/architecture
pages return 200 with preview.11 content. This refreshes those local facts only;
it does not attest loaded payload bytes or re-audit Snap work, Starship or Carbon.
The October 29 rollout and native qualification records retain their dated scope.

That initial pass's final validation passed the clean **129-file inventory**, worker checks,
18 Pages tests, five inventory-check tests and whitespace checks. The external
walkthrough/eight-guide build verifies 234 local links/assets/anchors and public
metadata. The runtime's 353-test gate used Python 3.14.8; that initial pass started no new
CI or public deployment. Canonical `scripts/check` fails only on the two preserved
bytecode files; its clean tracked-file candidate passes. The earlier planning
gate's 128-file inventory and 234-link build remain documentation-only evidence.

The separately authorized 2026-10-29 release pass completed review corrections,
the 351-test source gate, Python 3.11/3.14 CI, reproducible/fetched artifact verification and
scoped managed rollout. Preview.11 source `5c9ec1d` includes strict boot-evidence
and journal classification checks added after the closed native sample. All four
installed contexts report 17 monitoring/four report tools in fresh protocol
discovery. All 252 protected paths and native Codex process identities are
preserved. HTTP baselines are unchanged, including already unavailable Snap OSS
and Carbon endpoints. See the [full receipt](owner-recovery.md#preview11-publication-and-managed-rollout).

Codex Plus supplies bounded observation, later checks, same-daemon peer
coordination and independent static reports around native Codex. Native Codex
owns its conversations, goals, execution policy and daemons. Worker workflows
remain explicitly invoked; a generic goal loop does not activate them.

The selected [owner-recovery pass](owner-recovery.md) follows the 2026-10-29
investigation. It implements explicit clean same-thread rollover, bootstrap
diagnosis and immutable inspectable history, while refusing live or uncertain
work. The initial source loop completed with
348 passing fixture tests, reproducible relocated packages and seven completed
owned native turns on 0.165.0. Two fresh messages were handled; old unknown turn
outcomes remained unknown. The actors/helpers are closed and the original owner
and real incident archives are preserved. No recovered incident
state was replayed; that source loop changed no existing owner or managed
installation. The recovery document records the qualified artifact revision and
evidence limits separately from the subsequent release/rollout above.

The earlier **preview.10 publication and managed rollout completed**. Release source
`078c630` supplied workers, monitoring and reporting under one tag; dotfiles main
`49cfc41` selected it on Snap (OSS/work), Starship and Carbon. All manifests verified,
scoped diffs converged and fresh MCP protocol discovery reported preview.10 with
15 monitoring/four report tools. All 39 recorded native/MCP/report processes,
265 protected paths and four HTTP report endpoints match the starting baseline.
No daemon/server restart, global MCP refresh or new native model trial occurred.
See the [full receipt](refinement-results.md#preview10-publication-and-managed-rollout).

The [documentation follow-up](site-polish-results.md#source-documentation-follow-up-2026-10-22)
completed 2026-10-22 after the recap fixes. It reconciles source/release availability
across the entry points and guides, and adds a fifth illustrative catch-up scene.
All 20 authored scene states pass actual candidate browser checks at desktop,
tablet and narrow mobile widths, alongside the eight guide routes and controls.
That local pass preserved runtime, worker and skill bytes. The authorized
publication packages the reviewed work as preview.10. Public delivery/browser
and managed rollout checks passed independently, with no historical trial replayed.

The [native alignment and natural follow-up pass](native-alignment-results.md)
completed 2026-10-22 after Bryan's project review and goal-loop request. Its source
candidate bounds reminder history, rediscovers outgoing receipts through the
existing tool, refines recap/quiet-follow-up guidance and adds native MCP version
metadata to the doctor. The 15-tool monitoring surface and native ownership stay
intact. Owned synthetic trials supply bounded 0.163.0 evidence; the candidate is
included in preview.10. Managed deployment remains outside that research pass.

The review follow-up fixes two recap gaps: acknowledged reminder callbacks stay
visible while their outcome is unknown or needs attention, and outgoing receipts
include the stored message kind and a bounded quoted purpose. Explicit reminder
cancellation closes known failure attention while preserving native work and
history. Five new regressions bring the fixture suite to 317; these fixes add no
new native-runtime qualification. See the [review results](native-alignment-results.md#review-corrections).

The completed refinement pass fixes status freshness, reminder expiry and bounded
watch history; adds full fixture CI and read-only installation diagnosis; and
unifies workers, monitoring and reporting under **v0.1.0-preview.9**. See
[the refinement results](refinement-results.md) for source/artifact/publication
acceptance and the subsequent scoped managed rollout. The documentation passes below are
completed context, not the current execution scope.

Start with [setup](getting-started.md), the [daily guide](daily-use.md), [worker workflows](workers.md), [architecture](architecture.md),
[environment contract](environments.md) and [public walkthrough](https://dev.byebyebryan.com/codex-plus/).
The [implementation plan](codex-plus-plan.md) records the selected scope and completed
contracts; the [reconciliation results](reconciliation-results.md) record the earlier
environment/documentation pass. The [historical checkpoints](implementation-history.md) preserve
older migration, notification, rollout and acceptance evidence.

The [site polish pass](site-polish-results.md) adds the component-based setup
path, a fourth illustrative scene for Luna and publication/navigation refinements.
Its source and publication acceptance remains separate from runtime qualification.
That pass is complete: eight HTML guides and 16 illustrative scene states passed
actual public delivery/browser checks at desktop, tablet and mobile widths.
The publication workflow uses pinned Pages actions on Ubuntu 24.04; its build and
deploy completed without annotations. Only the pre-existing untracked bytecode
remains outside committed source.

The repository-discovery follow-up makes the HTML site prominent in the README,
pairs all eight guides with their Markdown sources, and aligns guide/repository
navigation and GitHub metadata. Its plan and acceptance belong to the same
[polish results](site-polish-results.md). The follow-up is complete: Pages
deployed successfully without annotations, all 11 public pages/assets matched
the candidate bytes, and actual GitHub/Pages desktop and mobile checks passed.
Runtime, agent and skill files and the pre-existing bytecode are unchanged.
Continue with ordinary use and its evidence.

## Source, releases and installed state

| Layer | Release/rollout fact recorded 2026-11-01 |
| --- | --- |
| Published unified release | v0.1.0-preview.13, source `5e6c9dd`; one version, tag and release manifest, with optional worker/monitoring/report archives. All five fetched assets match two reproducible builds. |
| Managed upgrade | Dotfiles pin `29d4d1d` is published; scoped rollout and canonical source synchronization completed on all three hosts while preserving divergent history and unrelated work. |
| Earlier artifacts retained | Preview.12 source `f6ec874` and earlier runtime/report releases remain available for captured processes and rollback; new installers verify actual preview.12 archives. |
| Snap | All three preview.13 payloads, both doctor formats and fresh 17/four-tool MCP discovery verify in OSS/work; both HTTP endpoints retain identical 200 catalog bytes. |
| Starship | All three preview.13 payloads, both doctor formats and fresh MCP discovery verify; private configuration, native owners, old releases and HTTP bytes are preserved. |
| Carbon | All three preview.13 payloads, both doctor formats and fresh MCP discovery verify; private configuration and native owners are preserved; HTTP was already unavailable. |
| Native compatibility | Bounded earlier owned Snap OSS trials on 0.166.0; release baseline remains 0.162.1. Installed protocol discovery is separate from blanket compatibility or long operation. |
| Source | Readable doctor output and independent published/managed guide checks; preview.12 verification and rollback remain available. |
| Notification delivery | Native Codex to terminal. Formatting belongs to Kitty/chezmoi. Enrichment and the 349 inspector are parked/retired. |

Source documentation may advance beyond the selected immutable artifacts.
Existing MCP processes keep their captured code until normal reconnect. The
[runtime guide](runtime-distribution.md) and [report guide](html-report-usage.md)
explain optional component installation, serving and rollback under one release.
`scripts/codex-plus-doctor` checks selected manifests and native version evidence
without starting services. Preview.10 can also read reported MCP
versions for one positively loaded conversation. Selection or reported versions
do not establish loaded payload bytes; absent metadata remains unknown.

## Snap environment contract

| | OSS | Work |
| --- | --- | --- |
| Native command | `codex`, `codex agents` | `codex-work`, `codex-work agents` |
| Home | `~/.codex` | `~/.codex-work` |
| Explicit monitoring root | `~/.local/state/codex-plus-oss` | `~/.local/state/codex-plus-work` |
| Explicit report config | `~/.config/codex-plus/report.toml` | `~/.config/codex-plus/report-work.toml` |
| Report endpoint | `http://snap:8787/reports/` | `http://snap:8788/reports/` |
| Company MCPs | Omitted | Snap Bridge and gateway enabled |

The same account uses independent auth caches and native owners. This is
configuration separation under one Unix user, not a security boundary. Do not
recreate `codex-oss` or move the retained history. Private config and wrappers
belong to chezmoi; Codex Plus does not install a profile registry or migrate data.
Its canonical-home defaults apply only where explicit paths are absent. Pass the
actual overrides to `codex-plus-context` when diagnosing this managed setup.

## Acceptance and remaining work

The deployed environment pass verified both fresh MCP entry points, separate
stores, exact installed manifests, company-MCP admission and both HTTP endpoints.
The earlier native acceptance covers bounded watches, messages, inspections,
continuation and explicit stop on owned synthetic sessions. Those facts do not
establish provider recovery, long unattended reliability or personal UX.

The refinement release passes 303 fixture tests locally and in Python 3.11/3.14
CI, reproducible artifact verification, relocated CLI/MCP discovery, old-artifact
verification and public guide delivery/browser checks. Managed installation is
qualified in disposable Snap/Starship profile homes, including all three aligned
manifests, script-excluded apply and convergence. The subsequent user-authorized
rollout applied only selected Codex Plus targets on Snap and Starship, with
chezmoi scripts excluded. Payloads verified before selection; source edits,
private configuration, worker bytes, native/MCP processes and report serving were
preserved. All three report endpoints retained HTTP 200 and identical content.
See the [rollout receipt](refinement-results.md#managed-rollout-2026-10-22).
That managed rollout performed no service restart, global MCP refresh or new
native model trial.

The subsequent natural-follow-up source candidate, including review corrections,
passes 317 fixture tests.
Owned trials cover contextual peer choice, message handling, a known blocker, a
later configured MCP check, explicit stop, actual compaction and foreground
interruption that preserves observation. Helper loss is reported as uncertain;
expired recovery refuses. See the [results and limits](native-alignment-results.md)
before extending those claims.

Use the [soak checklist](soak-checklist.md) during ordinary work. No pending
historical trial, actor budget or wakeup should be replayed. Do not create a
watch, message, model workload or notification experiment merely to refresh docs.

## Continuation and validation

Commit directly to main, preserving concurrent edits. Prefix shell commands with
RTK. Run `scripts/check`, the meaningful test suite, `git diff --check`, and the
Pages builder outside the checkout. Presentation changes need actual browser
checks of scene state, environment selection, controls and desktop/mobile layout.
Public Pages deployment is separate from immutable report publication and from
managed runtime deployment. Retain source/artifact/installed/live evidence levels.
Do not restart native owners or report servers, repin workers, change credentials
or perform managed applies without a task that calls for those actions.
