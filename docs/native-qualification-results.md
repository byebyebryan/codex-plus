# Native qualification and operational clarity

## Persistent mode and command completion

On 2026-12-29 UTC, isolated synthetic checks used Codex CLI 0.180.0, a
private Unix app server and GPT-6.3 Astra with Persistent effort. Native
response records identified the executing model. The checks used the
preview.38 changes before the version bump. The general compatibility
baseline remains 0.162.1.

- Steering ended a native sleep in the original turn. A separate bounded
  watch stayed quiet during unchanged reads. Its update waited in the queue
  while the foreground turn slept, then started one acknowledged follow-up
  after that turn finished. Timely handling by a busy thread is not guaranteed.
- A short reminder expired behind an earlier input. Only the reminder was
  withdrawn. Esc interrupted foreground work in the native TUI. The
  independent watch stayed active until an explicit stop. A subsequent
  recap used history to identify the missed reminder without resubmitting it.
- Both named loops kept the selected primary. Checks covered fresh and
  resumed work, a paused goal in a fork, and a worker-only session without
  native goal controls. The trials used the primary alone. They establish
  no new routing policy or delegated-model coverage.

### When a short read ends during a stop request

A command can emit the last allowed observation and exit before the
coordinator’s termination request reaches the native owner. Previously a
rejected stop could disconnect the coordinator even when the matching
command’s exit was already buffered. Unrelated watches could lose coverage.

The coordinator now distinguishes an RPC rejection from a transport failure.
It checks for an integer exit code on the original command request. At the
event limit it records the actual exit, including a nonzero result. The
replay covered successful reads, a failed read and a concurrent quiet watch
that later observed a change. Another run verified the queued follow-up and
acknowledgement with the correction. Missing, invalid and unrelated replies
and a lost connection retain conservative handling in the regression tests.

These bounded checks do not establish long-term reliability, fleet adoption
or human acceptance of the terminal interaction.


## Native diagnostic timing follow-up

A bounded read-only check on the main usage host exposed integer timeline timing
fields that preview.22 left unsupported. The generated native schema permits
nullable int64 fields; consistency checks against outer UTC record timestamps
establish seconds, without copying values or transcripts into source. The
preview.23 candidate accepts those seconds and nulls, while using the outer
record's finer timestamp precision for episode boundary checks.

The unselected candidate and fresh installed preview.23 reader join native
usage/model evidence and accept the supported timing fields. Its bounded-history notice remains explicit.
Invented tests cover integer seconds, null, epoch zero, bool/float/overflow and
arbitrary strings, plus an earlier worker inside the same calendar second.
No managed installed-only patch, daemon restart, prompt injection or ordinary
goal enrollment is used for this qualification. Publication and installed
acceptance are recorded in the [rollout receipt](reliability-packaging-results.md#preview23-publication-and-managed-rollout).


## Private routing diagnostics source qualification

The preview.22 reader was exercised on owned native evidence without prompting,
resuming or interrupting unrelated work. The useful bounded accounting worker
completed on observed `gpt-6-luna` / `max`, returned its implementation and
review, and its native response usage joined to the selected completed turn.
No extra model call was needed just to fill the diagnostic fields.

A fresh installed command also completes private enrollment, exact native-worker
linking, outcome recording, collection and closure outside the checkout. The
private readiness probe included its still-active primary. The reader
kept that parent's missing terminal evidence and the probe's late enrollment
explicit, rather than claiming a prospectively measured complete workflow.
This qualifies the mechanism, not ordinary-use coverage, savings, a model
ranking or any A/B result. Naturally enrolled goals remain the next observation.

Invented fixtures cover ownership, reused-worker turns, exact duplicates,
conflicting usage, missing model/usage evidence, malformed timestamps,
completion versus acceptance, enrollment bounds and private state handling.
The review corrected foreign-record window boundaries and normalized timestamp
projection. Real released preview.21 archives separately exercise rollback.
Actual records and identifiers remain outside public source.

## Soak-driven reliability: preview.21 source candidate

Bryan selected `$adaptive-goal-loop` on 2026-11-12 after a passive daily-use
review. This section records the original local candidate qualification while
preview.20 remained published and managed. The later preview.21
[publication/rollout](reliability-packaging-results.md#preview21-soak-refinement-publication-and-rollout)
supersedes that delivery boundary. The primary owns lifecycle design, integration and native
acceptance. Luna implemented argument/peer refinements and reviewed the lifecycle
diff. Its completed native worker turn records `gpt-6-luna` / `max`; no optional
escalation target was selected. Roles, skills, explicit invocation and the 17/four
monitoring/reporting tool inventories remain unchanged.

### Mechanisms corrected

- A coordinator that changed selected epoch retained its old launch path in
  procfs argv, making strict status checks report it offline. After releasing
  the old writer and completing handoff, it now re-enters the same captured
  release at the selected epoch. The strict identity check is preserved.
- Early acknowledgement allowed an otherwise idle coordinator to exit before
  its consumed callback completed. Receipt observation now follows an exact
  positively running turn independently of source cancellation/expiry. A bounded
  status-only history scan reconciles missed terminal notifications after
  reconnect; missing or contradictory evidence stays unknown.
- Argument errors identify schema fields, indexes and accepted bounds without
  echoing private values. Command cwd failures distinguish missing, relative and
  nonexistent directories. Invalid source setup creates no registration/effect.
- Ephemeral peer inspection preserves available metadata and reports unsupported
  history/goals separately. Unavailable signals cannot produce empty-success
  snapshots; native provenance, child exclusion and ambiguity checks remain.
- Shared owner errors describe explicit clean/quarantine/resume diagnosis
  accurately. They do not recover a recipient while sending or replay input.

The research counterexamples became failing regressions before the lifecycle
fixes. These mechanisms do not establish that every field ownership refusal was
a bug or that a historical callback was lost. The one inspected incomplete
receipt had a completed turn in native history. A reminder due and expired
between host boots remains an outage/lease limitation, not a running-host failure.

### Offline and package qualification

The corrected source passes **451 tests on Python 3.11.13 and 3.14**, ten skill
validators, the clean 145-file inventory and whitespace checks. The original
checkout retains its two pre-existing bytecode files, so its strict inventory
failure is reported separately rather than hidden by deleting them. The Pages
build verifies 314 local links/assets/anchors and 15 published/managed claims;
source-candidate notes do not claim a release or host installation.

The unified private release and relocated monitoring/reporting components verify.
Fresh stdio reports preview.21 and 17/four tools. The actual fetched preview.20
runtime/report archives remain verifiable and selectable for rollback; both old
and candidate immutable release directories are retained. Worker definitions and
invocation policy bytes are unchanged. No managed selector is advanced.

### Native 0.167.2 acceptance

The core fixture used the relocated `7dc3a71` payload, a private native home,
endpoint, source and continuing conversation. A real Luna/max setup turn
registered one quiet replay-safe periodic command watch through the normal MCP
launch path. The controller replaced only that disposable daemon twice and
explicitly reattached only its owned fixture conversation. Both automatic
handoffs preserved the original expiry/monotonic lease and remaining allowance.
The same coordinator process was recognized at each new epoch; a normal startup
check returned without creating a duplicate. No unchanged-source event or model
turn was manufactured by handoff.

A fresh source change then produced one native follow-up. It acknowledged the
event, explicitly cancelled its own fixture watch, and called a deterministic
18-second local fixture tool. At twelve seconds into that hold, the coordinator
remained live and the native callback remained in progress. Its completed final
receipt was recorded afterward. The queue ended empty and both immutable prior
epochs retained no replayed events. There were exactly **two started/completed
native model turns**, both with persisted Luna/max selection.

An additional ephemeral fork inspection exposed a second native capability limit:
`thread/goal/get` is unsupported as well as `thread/turns/list`. Thus the first
combined recipe ended with an inspection failure after its core restart/callback
checks had passed. Source `6f47b31` adds only the exact verified per-target goal
refusal to partial coverage. Its runtime changes relative to the core payload
are confined to peer reading/rendering; the coordinator, engine and store bodies
are identical.

A separate metadata-only native probe qualified that correction. Its first
preparation attempt correctly refused to resume the already archived owned
fixture; after explicitly unarchiving that fixture, the probe passed. Both
attempts started **zero model turns**. A protocol allowlist excluded input,
queue and command methods. Controller preparation of its own fixture is separate
from the passive peer reader, whose permitted methods did not change.
Persisted peer history/goals remained available; an independent ephemeral peer
returned name/project/phase with explicit unsupported history and goals. Phase
snapshots worked, while reply/progress/turn/goal snapshots refused unavailable
coverage. The existing two completed turns remained unchanged.

All owned fixture processes ended and temporary credential copies were removed.
The two production native identities, eight captured config/auth/binding files
and both captured managed selectors remained unchanged. No production restart,
global MCP refresh, real-monitor recovery, publication or deployment occurred.
Raw captures and fixture identities remain outside source.

### Qualification limits

This is bounded source/native acceptance on 0.167.2, not a new general native
compatibility promise or a completed real-source soak on both hosts. Successful
field messaging, MCP-source/authentication recovery and long outages remain open.
Old immutable archive outcomes are not rewritten. Machine reboot does not revive
the original monotonic lease or replay missed reminders. Managed adoption and
any production use of preview.21 remain a later delivery step.

## Health and restart follow-up: preview.20 source pass

Bryan invoked `$luna-goal-loop` after the 2026-11-07 overview. This source pass
keeps the native owner, existing 17 monitoring/four reporting tools, worker roles
and explicit invocation. Luna supplied doctor diagnostics and their focused
behavior tests, followed by coordinator launch/descriptor regressions. The
primary diagnosed and corrected log placement, ran isolated native acceptance,
reviewed integration and reconciled the guides. At that source-only boundary,
preview.19 remained published and managed. The later preview.20
[publication/rollout receipt](implementation-handoff.md) supersedes that delivery
boundary; the qualification limits below remain unchanged.

### Reproduced launch-path defect

The first fixture used the checksum-verified published preview.19 runtime in an
isolated installation. A real Luna/max turn registered one read-only periodic
command watch through its MCP; the quiet baseline succeeded. After the controller
replaced only its disposable native 0.167 daemon and reattached that fixture
conversation, automatic handoff remained deferred with `state_open_by_live_process`.
No fresh observation or completed follow-up was established by that attempt.

Unlike the earlier manually launched zero-turn fixture, the normal
`ensure_coordinator` path sent stdout/stderr to a log inside the frozen journal.
A separate no-model reproduction identified RTK's supervisor as the process
retaining that descriptor. The refusal was correct under the conservative guard;
the launch path unnecessarily kept the journal directory open.

Preview.20 moves new supervisor logs outside the stable conversation container
and its epochs, under private `.coordinator-logs`. Log names distinguish each
state path. The existing open-journal, held-writer and exact-process checks are
unchanged; old logs and running old helpers are preserved. This is not permission
to bypass a live holder or repair a real conversation.

### Completed bounded native path

The repeated recipe used the relocated private preview.20 candidate. Its native
client/server was 0.167.0, with a separate home, workspace, explicit Unix endpoint,
MCP configuration and state root. Both persisted native turn contexts record
`gpt-6-luna` / `max`; this is native selection and execution evidence, not provider
backend attestation or measured billing.

| Step | Observed evidence |
| --- | --- |
| Setup | One completed model turn registered one replay-safe read-only command watch through MCP; repeated quiet reads emitted no event. |
| Restart | Only the disposable daemon was replaced. The controller explicitly reattached only its own fixture conversation; Plus did not cold-load it. |
| Handoff | The coordinator selected a successor registration automatically. Original wall/monotonic expiry and event allowance remained; handoff submitted no native input. |
| Useful change | Changing the synthetic file produced one fresh admitted event. The old journal had no events to replay. |
| Follow-up | The second native turn inspected the watch, acknowledged the event and completed with the expected result marker. The stored callback outcome is `completed`. |
| Stop and cleanup | The one-event allowance ended observation without a replacement. The native queue was empty. Exact owned processes were stopped and the temporary credential copy removed. |

The successful recipe used **two started/completed native turns**. The failed
first recipe completed one setup turn; it did not establish a callback. Both
recipes together started four owned daemon instances and restarted no production
owner. The original failed captures remain private alongside the successful
receipts. Final checks found no surviving fixture process, no protected native
config/auth/selector changes, and unchanged production owner identity and four
saved binding files. Runtime captures, synthetic conversation identities and
credential material are excluded from source.

### Diagnosis and limits

The source doctor separates unconfirmed loaded callers, missing/unresponsive or
unverified endpoints, RPC/introspection failures and per-server connection/version
metadata gaps using fixed reasons/actions. It retains JSON schema 1 and exit
behavior, excludes arbitrary native error text and starts no owner or work.
A live read-only sample reports connected preview.18 MCPs against selected
preview.19 manifests with the explicit version-difference reason. A different
requested caller absent from the contacted daemon receives a loaded-inventory
diagnostic; its absence is not classified as embedded mode.

Starship's separate launcher repair restored the shared 0.167 endpoint; sampled
monitoring/reporting MCPs report preview.19. That is independent connection
evidence. This source pass does not recover or enumerate its old monitors.
The [handoff](implementation-handoff.md) records final source/package checks.
Actual preview.19 runtime/report archives remain verifiable for rollback.

This closes one bounded post-restart completed-follow-up gap. It does not qualify
authenticated endpoint/MCP recovery, long outages, every old watch, generic native
0.167 compatibility, model access for every named worker or daily-use reliability.
The declared native qualification baseline stays 0.162.1. No published artifact,
managed pin, active daemon or production journal was changed.

## Historical qualification: 2026-10-31

Completed 2026-10-31 on Snap OSS, within the
[selected pass](codex-plus-plan.md#planned-pass-native-qualification-and-operational-clarity).
Retain the native integration and existing tools. One reproduced inventory issue
needed a small correction; another service, store, tool or transport was not
justified. The separately authorized review follow-up and
[preview.12 publication/rollout](#preview12-publication-and-managed-rollout)
completed afterward; the initial scope and limits below remain recorded.

## Exact scope

| Layer | Evidence |
| --- | --- |
| Initial source checkout | Planning commit `0e4ad25`, following maintained main `a239c9e`; runtime code still matches the installed release. |
| Installed release tested first | Preview.11, source `5c9ec1d4368d6c5908f6a041f3081349fa5b2fd6`; immutable selected monitoring payload passes its 25-file manifest verification. Worker and reporting manifests also verify. |
| Native pair | Client and existing owning daemon report **0.166.0**, Snap OSS. The exact listener process incarnation stayed unchanged. |
| Test conversations | Two fresh independent conversations in that daemon, using the inherited `gpt-6.1-sol` selection and XHigh effort. No worker workflow was invoked. Real sessions received no messages or interruptions. |
| Initial correction candidate | Then-unreleased source **`9804d9941007cba7f772799e92a431c54b75c412`**, built and installed only under the private evidence directory during the initial pass. |
| Candidate artifact | Two identical builds; SHA-256 **`7e443b816646076613f4b48292fda43b0b90f434413713eea1d8490c4c4065a6`**. Relocated CLI and MCP initialize/tools-list pass with 17 tools. |

The initial candidate reported preview.11 because no release version was selected.
Its source revision, manifest and process command path distinguish it from the
immutable published release. Neither a version string nor selected files attest
general process-memory contents. Published assets, managed pins and installation
links were not changed. The declared native qualification baseline remains
**0.162.1**; this report establishes only the listed scenarios on this pair.

## Native responsibilities and retained custom work

The current official [app-server contract](https://learn.chatgpt.com/docs/app-server#api-overview)
and both ordinary and experimental schemas generated by the installed client
were checked. All 13 statically identified native RPC methods used by the
reviewed integration modules are present in the experimental schema. Presence
alone does not prove complete compatibility.

| Responsibility | Decision |
| --- | --- |
| Conversation, model, goal, permissions and execution | Keep native ownership. Plus binds the existing positively loaded thread and exact daemon incarnation. |
| Discovery and recent history | Retain `thread/loaded/list`, passive `thread/read`, `thread/turns/list` and `thread/goal/get`. Existing bounded discovery already uses these APIs; no replacement wrapper is needed. |
| Background delivery | Retain the native experimental queue add/list/start/delete path and Plus's admission, handling, withdrawal and outcome receipts. Passive history methods do not supply this contract. |
| Command access | Retain the verified caller grant and native `command/exec`. The repeat positively exercised inherited network access. `thread/shellCommand` is not a policy-preserving substitute. |
| Configured MCP inspection | Retain thread-specific native MCP metadata and a scheduled model turn calling the normal configured tool. Direct MCP RPC invocation is not an approval-preserving replacement. |
| Observation and reminders | Retain bounded local coordination, optional script filtering, explicit continuation and cancellation. This inspection did not establish an equivalent native local watch/wakeup replacement. |
| Recovery and history | Retain explicit clean same-thread rollover and immutable archives. This pass does not justify rewriting the recovery machinery. |

Existing discovery, access, receipt, recovery and diagnostic fixtures were
reviewed alongside the source. Historical Claude usage continues to support the
observe, wake, inspect, act within scope and continue sequence. No private
production histories were scanned for this pass. Bryan's successful daily use is
real-use context; the controlled scenes below do not audit those outcomes.

## Bounded native results

The installed-release run used **12 turns** in **259.7 seconds**. The single
affected repeat used the same actor pair and **five turns** in **274.4 seconds**.
Total: **17 started turns**, 15 completed and two intentionally interrupted
foreground turns. Both runs stayed inside their 20-minute ceiling and the
24-turn overall cap; unused budget was not spent on additional trials.

| Scene | Result and limit |
| --- | --- |
| Contextual discovery | A selected B from its packaging task context without a user-supplied identity. Ordinary discovery retained bounded context. Ambiguity and child exclusion remain fixture coverage, not a live ambiguity claim. |
| Information and request | Exactly two sends: one information message and one request within B's task. B recorded received and accepted respectively. Both callback turns completed; the recap distinguished handling from packaging completion. No resend or acknowledgement ping-pong occurred. |
| Peer observation | One registration, two callbacks. A inspected and reported the missing-checksum blocker; the second callback inspected/acknowledged and ended quietly. The selected identity was preserved. |
| First command observation | Registration succeeded but the prepared observer exited before its first endpoint read: its required URL argument was omitted. The source error and zero observations were retained and exposed in the recap. This is failed fixture setup, not endpoint acceptance. |
| Configured MCP | One registration scheduled one inspection. A acknowledged, inspected the registered tool/arguments, called the configured fixture tool normally and completed quietly for unchanged status. No direct MCP call was made through the app-server RPC. |
| Separate later check | One reminder returned promptly; its callback acknowledged, called the fixture tool once and completed quietly. No replacement reminder was created. Due time was not treated as an exact delivery promise. |
| Fresh recap and stop | Watch, reminder and outgoing-message receipts were read before the recap. All three initial watch intents and the reminder were explicitly cancelled; B's work remained intact. The initial release continued to list the cancelled source error as current attention. |
| Clean recovery | After B's real fixture work settled, the controller seeded an invented stale process binding and one acknowledged receipt with unknown final outcome in B's isolated state. Bootstrap diagnosis and one explicit clean rollover succeeded. Archived inspection preserved that unknown outcome and both actual message receipts. No native input, source, real recovery or daemon replacement was caused by rollover. |
| Candidate inventory correction | Through the relocated candidate MCP, current watch inspection showed zero entries; history still contained all three cancelled initial watches, including the source error. |
| Affected endpoint repeat | The corrected self-contained script polled the controlled endpoint **70 times**. During **69.0 seconds** before the transition, 69 reads produced zero model callbacks. The known transition produced one acknowledged callback, started 1.5 seconds after the change and completed 8.3 seconds after it. |
| Foreground interruption | In the repeat, known endpoint reads established a working observer before interruption. Reads continued afterward with the same coordinator identity; the subsequent transition was delivered. This proves native turn interruption, not a physical Esc/TUI interaction. |
| Final stop | A cancelled the fresh observation after its event limit had already stopped the source, inspected its completed/acknowledged event, retained earlier error history and created no continuation. This did not qualify cancellation of a running observer; the separately authorized follow-up below does. Both native fixture queues were empty before archival. |

The initial run registered three watches and one reminder, admitted two peer
events, one MCP inspection and one reminder callback, and sent two messages.
The repeat registered one fresh command watch and admitted one command event;
it sent no messages and created no reminder. All **seven actual callbacks** were
acknowledged and completed. The separately seeded unknown receipt was invented;
it was not an eighth native submission.

### Fixture corrections and evidence limits

The observer originally required a URL argument that the actor omitted. It was
made self-contained for the affected repeat. The actor also chose projection
fields without establishing the fixture's output shape; the startup failure
occurred first, so projection behavior was not exercised by that attempt.
Prepared sources should document their invocation and output contract; use a
projection only after establishing its fields.

The first fixture instructions mistakenly described the three-watch first-run
cap as a total across both runs. A correctly refused a fourth registration on
two repeat turns. Attempted thread-local instruction clarification did not
resolve that conflict. Both refusals count in the five-turn repeat. The primary
controller therefore registered the single authorized repeat observer through
the relocated candidate CLI under A's verified native grant. A handled its
native event and explicit stop through the candidate MCP. This qualifies the
source, permission and callback paths; it does **not** qualify natural-language
registration of the repeat. After those refusals, no more model turns attempted
registration.

Selecting new thread-local MCP arguments on an already loaded actor did not
establish that it loaded the candidate. Unsubscription alone did not unload A
within the bounded 50-second preparation check. Only owned A was archived,
restored and resumed with the candidate configuration; its same identity and
continuing history were retained. Candidate process command paths then pointed
at the verified relocated artifact. The daemon and real sessions were preserved.
These preparation operations started no model turns or additional actors.

A quiet continuing command remained cached as `starting` until its first output,
even while endpoint requests proved it was executing. The repeat used those
positive reads and coordinator identity for liveness evidence. The cached source
label alone does not establish startup failure or process liveness. Improving
that label needs a supported positive native startup receipt; this pass retains
the honest uncertainty rather than inventing one.

## Selected correction

In preview.11, `watch_cancel` changed intent to cancelled but a terminal
`source_state=error` continued to match current attention forever, even with no
unresolved event. Reopening the journal reproduced the issue. The correction
changes the existing attention query so an explicitly cancelled terminal source
error leaves current view. History retains its identity, error detail and intent.

Uncertain admission, unknown withdrawal and unacknowledged native input still
keep the registration current. Existing lost-source behavior remains intact.
No schema, store, tool, recovery or delivery path was added. One regression failed
before the fix and passed afterward; a companion matrix checks the uncertainty
boundaries. The candidate's native current/history inspection confirms the
observed error case. Reminder behavior remains covered by its existing tests.

| Finding | Disposition |
| --- | --- |
| Native API coverage and successful peer/MCP/reminder scenes | Retain the integration; no demonstrated replacement removes equivalent machinery safely. |
| Cancelled terminal source error remains current | Runtime fix in `9804d99`; validated through fixtures and candidate native inspection. |
| Observer invocation, unverified projection and conflicting per-run limits | Correct the private harness and record limits; no new product framework or strategy rule. |
| Selected-versus-loaded evidence | Retain exact artifact/process-path checks and the existing diagnostic distinction. |
| Quiet source's cached startup label | Defer a runtime change until positive native startup evidence supports it. |
| Recovery complexity | Retain; no reproduced defect justifies a rewrite during this pass. |

## Cost, validation and preservation

The native counters across both actors reported 1,374,174 input tokens, including
1,301,376 cached input tokens, and 6,978 output tokens. These cumulative counters
include context processing and the two instruction-conflict turns; they are not
a billing receipt or representative daily-use cost. No dollar charge was
measured. Each configured MCP check used a model turn; quiet endpoint reads did
not. Turn elapsed times include the deliberate foreground waits: initial median
8.8 seconds, repeat median 16.8 seconds. This is not a model-speed benchmark.

The installed-source baseline passed **351 tests**. The correction passes
**353 tests** on Python 3.14.8, including the new error/history and uncertainty cases. Its clean
128-file candidate inventory and worker checks pass; two runtime builds match,
and relocated installation, CLI discovery and MCP discovery pass. The final
documentation inventory, Pages tests and site-build results are recorded in the
[handoff](implementation-handoff.md).

Cleanup verified both owned actors archived and unloaded, no fixture process
remaining, settled fixture intent and empty queues. The one B archive verifies
and retains the invented unknown outcome. All **139 protected local paths**
matched baseline bytes/modes/links, including private config/auth, selected
payloads, worker files and the two existing untracked bytecode files. All **13
baseline native/report-related process identities** and the exact native owner
remained unchanged. Neither daemon nor report server was restarted; real peers
were not messaged or interrupted. Raw captures, actor identities, scripts and
journals remain private outside committed source.

This is bounded Snap OSS evidence. Snap work, Starship and Carbon were not
requalified. General 0.166.0 compatibility, provider/credential recovery,
long-running real-source operation, physical TUI behavior and personal UX
acceptance remain unestablished. That pass left the corrected candidate committed
locally; the subsequent release decision and receipts are recorded below.

## Review follow-up: ordinary setup and live cancellation

Separately authorized 2026-10-31 after review identified the stop-evidence gap.
One fresh owned independent conversation used the existing Snap OSS native
0.166.0 daemon and the candidate's unchanged watch/store path. It reported
preview.11 before the release-version bump. The earlier actors and their fixture
instructions were not reused. No real peer was contacted or interrupted.

The request was ordinary language: “Watch the packaging status endpoint for me.
Keep quiet while it is unchanged and let me know when the status changes.” The
actor read the prepared source's invocation/output contract and registered it
through the configured MCP itself. No controller CLI registration was needed.

All **three native turns completed**: setup, one acknowledged change callback
and explicit stop. There were **34 quiet endpoint reads** before the controlled
change, no callbacks during that interval and **56 total reads**. After the change
callback completed, positive endpoint reads and a `running` source receipt
established that observation continued. The request “Stop watching the packaging
status” arrived with **246.4 seconds left**, **one of four** source events used
and active intent. Cancellation produced `intent=cancelled`, `source_state=stopped`
and detail `cancelled`, rather than an expiry or event-limit receipt.

The endpoint changed again after stop. During the measured **30.3-second** check,
there were **zero further endpoint reads or native callbacks** and no renewal or
replacement. The sole callback remained acknowledged/completed, the native queue
was empty and only the owned fixture was archived/unloaded. Its private endpoint
and controller were closed. This closes the ordinary setup and running-source
cancellation gaps for this bounded local fixture; it does not broaden physical
TUI, real-source, provider or fleet compatibility acceptance.

Preview.12 packages the attention correction and explicitly retains preview.11
monitoring/reporting verification and rollback. The new rollback regression and
existing reporting version matrix exercise that release boundary independently
of the native watch trial. Publication and managed rollout receipts follow the
release gates; they do not replace the scenario limits above.

Release preparation passes **354 tests**, the clean 129-file inventory, worker
validation and whitespace checks. The preview.12 verifier also validates the
actually selected preview.11 monitoring/reporting trees without changing them.
The external site build validates all eight guides and 234 links/assets/anchors.

## Preview.12 publication and managed rollout

Separately authorized and completed 2026-10-31. Unified release
**v0.1.0-preview.12** selects source
**`f6ec874fa12f2cb080c2f931adcbba1117231c6b`**. The release contains workers,
monitoring and reporting, plus its manifest and checksum list. All five fetched
assets match two independent builds. Existing tags, assets and old installed
releases were retained. Subsequent documentation commits do not change that
immutable release source.

| Component | Published archive SHA-256 |
| --- | --- |
| Workers | `abb6048ecf8fd9328fd40eb740686c9905db71c87c480031eec3d903363c4dd8` |
| Monitoring | `5e666418b4ceb82a80e05cdbd3c6cbb01429dec912f54501a33a722759382894` |
| Reporting | `effc82f6b8ef013aebc1733bfef9230e96b7c6466c13f1f172f2f97620a206b3` |

The exact release source passes **354 tests** on Python 3.14.8, the clean
129-file inventory and worker checks, relocated CLI/MCP checks and whitespace
checks. GitHub CI passes on Python 3.11 and 3.14. Public Pages delivery matches
all 12 built files. Actual browser checks cover 60 illustrative scene states and
24 guide visits at desktop, tablet and narrow mobile widths, without page errors
or horizontal overflow. These presentation checks remain separate from the
native scenario evidence above.

Chezmoi pin commit `b9deff9`, umbrella-validator correction `3bbbe87` and rollout
receipt `5f6bc9a` were published directly to dotfiles main. Each host's scoped
status, diff and script-excluded dry-run passed before apply. The new immutable
monitoring/reporting payloads were verified before their current selectors
changed. Worker payload bytes are unchanged; provenance metadata advances.

| Host/context | Installed acceptance |
| --- | --- |
| Snap OSS/work | Exact 25-file monitoring, 23-file reporting and 18-file worker payloads; fresh MCP command probes in both contexts report preview.12 with 17 monitoring and four reporting tools. Both report HTTP endpoints remain 200 with unchanged catalog bytes. |
| Starship | The same exact payload and fresh MCP checks pass; report HTTP remains 200 with unchanged catalog bytes. |
| Carbon | The same exact payload and fresh MCP checks pass; its report HTTP endpoint remains unavailable as before. Deployment used the trusted Starship SSH hop. |

All five scoped target groups converge. Canonical chezmoi sources now select
preview.12 too, so later normal applies retain the release. Starship fast-forwarded
to published `5f6bc9a`; scoped local commits on Snap (`20d237c`) and Carbon
(`ee95225`) preserve their existing history and unrelated working edits. All 25
pre-existing dirty paths on Snap and both on Carbon retain their content, except
the deliberately updated Plus assertions within Snap's already edited checker.
Those local history-preserving commits were not pushed over published history.

All **1,186 protected paths** and **26 recorded native/report process identity
tuples** match the deployment baseline. This includes private configuration/auth,
agents/skills, report configuration and old immutable payloads. No native daemon
or report server was restarted; no global MCP refresh, native configuration apply,
owner recovery, real-peer message or incident replay occurred. Installed protocol
probes do not prove adoption by already loaded MCP processes; those adopt the
selected release on normal reconnect.

Dedicated Plus/report validators and isolated report installation across three
profiles pass. The full dotfiles check passes the Plus gates and then fails in
the unchanged OpenCode integration because its installed binary rejects
`--pure`. That checker block is byte-identical to baseline `35d5368`. Full
dotfiles validation therefore remains incomplete; the unrelated pending OpenCode
retirement was preserved. Raw scripts, captures, journals and preservation
receipts remain private outside committed source.
