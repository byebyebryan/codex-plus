# Get started with Codex Plus

Start with something you’d like Codex to handle. If you often wait for a job
to finish, install monitoring. If you want charts or comparisons you can open
in a browser, install reporting. You can ask your coding agent to install any
combination from the same release, then try it in a fresh Codex CLI session.

## Choose what to install

- **[Workers](#set-up-workers)** Give a well-defined job to Luna, ask Astra for a review, or let Codex choose.
- **[Monitoring](#set-up-monitoring-and-coordination)** Hear when a job needs attention, check back later, or arrange a handoff with another open session.
- **[Reporting](#set-up-reporting)** Put results side by side in a browser and find earlier reports by project.

## Install or manage with your agent

Give your agent this request. Add the component names if you only want part of the release.

> Read https://dev.byebyebryan.com/codex-plus/manage.md and install Codex Plus on this machine.

For an existing installation, ask it to “upgrade my existing Codex Plus
installation.” The agent identifies the configuration owner, verifies the
selected release archives and preserves your settings, reports and active work.
It can start from an ordinary coding session. The same guide covers inspection,
configuration, rollback, cleanup and uninstall.
[Read the agent guide](manage-agent.md) · [Plain Markdown for your agent](https://dev.byebyebryan.com/codex-plus/manage.md).

## If your setup is already managed

Use the configuration manager that owns your agent, skill and MCP files. For
Snap, Starship and Carbon, that is chezmoi. Explicit opt-outs still apply. Open a
fresh ordinary session in the environment where you want to use the component.
An existing MCP connection adopts the selected code on its normal reconnect.

On Snap, `codex` selects personal/OSS work and `codex-work` selects work. Each
has its own conversations, tools, follow-up state and report store.
[Choose an environment](environments.md).

## Set up workers

Install four native roles (`luna-max`, `sol-xhigh`, `astra-xhigh` and
`terra-6-1-xhigh`) and seven workflow skills. Your client and account need
access to custom agents, skills and the selected models. You choose the
primary, which reviews the work and checks the result.
[Worker installation](workers.md#installation).

```text
$adaptive-task Add Markdown and plain-text exports for the agreed reading-list
format. Verify both through the CLI.
```

The adaptive task can run independent assignments in parallel. Choose a named
task to specify the worker, or an explicit goal loop for work through final
acceptance. [Compare the workflows](workers.md#choose-a-workflow).

## Set up monitoring and coordination

> Watch this run and tell me if it stalls or fails.

Give Codex a source your session can already access and describe the change
you care about. In the same conversation you can also schedule a reminder or
ask Codex to send a message to another independent session on the same daemon.
[Watch a run](daily-use.md#choose-a-follow-up) · [Contact another session](session-communication.md).

The monitoring archive requires Linux, Python 3.11 or newer and RTK. Your
agent configures its 17 MCP tools through the manager that owns your settings.
The release qualification baseline is Codex 0.162.1. Later trials covered
specific paths on 0.163.0 and restart, callback and ephemeral-peer behavior on
0.167.2. [Checks on 0.180.0](native-qualification-results.md#persistent-mode-and-command-completion)
covered Persistent mode and short commands finishing during a stop request.
[Installation and qualification](runtime-distribution.md).

## Set up reporting

> Make a browser report of the results, including the risks.

If you use Codex over SSH, choose a report address you can open from your
laptop. Your agent can publish through the CLI or the four report MCP tools.
For hosting, use the built-in tmux option or serve the report store’s public
directory with your own HTTP server. Reports stay available after the Codex
session ends while that server is running.
[Report setup and hosting](html-report-usage.md#configuration-and-hosting).

Codex saves a snapshot. A delivery check verifies the served HTML bytes.
Open the link in your own browser to check the presentation.
[From export to browser](html-report-usage.md#from-export-to-browser).

## Try one useful request

Pick a task you can check yourself. For a watch, ask “What are you watching?”
to see its registration or “Stop watching that run” to cancel it. Esc interrupts
the foreground turn while independent observation continues within its bounds.
For a worker assignment, ask the primary how it verified the result.
[Everyday requests](daily-use.md) · [Interactive walkthrough](https://dev.byebyebryan.com/codex-plus/walkthrough/#scenes).

Use the [daily-use checklist](soak-checklist.md) to record outcomes and friction
during ordinary work. The [architecture guide](architecture.md) explains how
the components fit together.

## Released and source features

**v0.1.0-preview.42** supplies the released workflows shown in these guides.
The three archives share a version and source commit. You can upgrade the
components separately. Existing MCP connections pick up the selected archive
on reconnect. [Release verification](runtime-distribution.md#one-codex-plus-release).

| Available in | What to expect |
| --- | --- |
| Added in preview.42 | In the [report library](html-report-usage.md#find-and-share-earlier-reports), follow colored project labels in **Latest** or switch to **By project** for each project's newest matches. Upgrade reporting and restart the built-in server once. |
| Added in preview.41 | Share [verified short links](html-report-usage.md#short-report-links) and check storage and report count in the [library](html-report-usage.md#find-and-share-earlier-reports). Restart the built-in report server once on upgrade. The [delivery audit](routing-diagnostics.md#retrospective-report-delivery-audit) recognizes both addresses. |
| Added in preview.40 | [Preview cache removals](html-report-usage.md#preview-a-running-cache) and [save an offline copy](html-report-usage.md#save-a-portable-copy) with the reporting CLI. The [delivery audit](routing-diagnostics.md#retrospective-report-delivery-audit) in monitoring now skips explicit async updates. |
| Added in preview.39 | Browse [recent reports and project views](html-report-usage.md#find-and-share-earlier-reports), bookmark filtered pages and link back from a new report before publication. |
| Changed in preview.38 | [Watches and reminders](daily-use.md) account for active turns and missed reminders. [Named loops](workers.md#persistent-mode-and-native-goals) check for existing goals before handing off work. Short commands can finish during a stop request without interrupting other watches. |
| Added in preview.37 | [Daily audit status and receipt explanations](routing-diagnostics.md#daily-status-and-private-receipt-explanations) show offline evidence and a native direct-worker census. |
| Added in preview.36 | The [report delivery audit](routing-diagnostics.md#retrospective-report-delivery-audit) reconciles first-answer links with native publisher receipts. |
| Added in preview.35 | The [private daily-work audit](routing-diagnostics.md#retrospective-daily-work-audit) reviews watches, wakeups, peer handoffs and worker routing in a completed window. |
| Added in preview.34 | Report cache recovery identifies committed snapshots and eviction totals. Server status detects a stale view-tracking setting. |
| Added in preview.33 | Opt-in [report cache rotation](html-report-usage.md#rotate-an-opted-in-report-cache) bounds report count, bytes and age, and uses recent views for capacity eviction. |
| Added in preview.32 | Reporting checks the verified snapshot link for browser handoff. [Temporary report retention](html-report-usage.md#check-capacity-and-expire-temporary-reports) adds quota visibility and owner-scheduled cleanup. |
| Changed in preview.30 | Luna workflows verify execution evidence. [Routing diagnostics](routing-diagnostics.md) preserve study assignments across primary changes and recover usage after failed turns. |
| Added in preview.29 | Both adaptive workflows can [run independent assignments in parallel](workers.md#working-in-parallel), including implementation. |
| Added in preview.28 | Astra primaries can opt into [bounded Sol delegation](workers.md#optional-escalation) and a [private daily study](routing-diagnostics.md#astra-primary-daily-study). |
| Added in preview.27 | Adaptive tasks and goal loops summarize who did what and can show [observed tokens by model](routing-diagnostics.md#current-run-usage). |
| Changed in preview.26 | Explicit adaptive workflows make Astra XHigh available by default for supported Sol or current Terra primaries. Luna workflows stay Luna-only. |

<details>
<summary>Earlier previews, from preview.25 back to preview.9</summary>

| Available in | What to expect |
| --- | --- |
| Fixed in preview.25 | Model upgrades no longer block new-study enrollment. An explicit backed-up update preserves an existing study and its bounds while exact versions remain available for analysis. |
| Added in preview.24 | Resolve latest available stable worker versions at managed refresh, preserve exact preferences, and recognize supported primary families. Preview.25 superseded its frozen-study policy. |
| Fixed in preview.23 | Native nullable Unix-second timing fields normalize to UTC. Outer record precision remains available for enrollment and worker boundaries. |
| Added in preview.22 | Opt-in [private Sol/Luna routing diagnostics](routing-diagnostics.md), with prospective bounded enrollment and read-only native accounting. No Terra route or comparison trial is enabled. |
| Fixed in preview.21 | Truthful coordinator status after handoff, callback completion tracking after early acknowledgement, clearer argument errors and partial ephemeral-peer inspection. Read the [qualification](native-qualification-results.md#soak-driven-reliability-preview21-source-candidate) for acceptance and limits. |
| Fixed in preview.20 | Normal MCP-started coordinator handoff now keeps supervisor logs outside the frozen journal. The doctor distinguishes endpoint, loaded-caller and version/metadata gaps. A bounded native restart completes a model callback. See [qualification](native-qualification-results.md#health-and-restart-follow-up-preview20-source-pass). |
| Added in preview.19 | Verified daemon restart handoff, bounded stale inspection, quarantine and opt-in replay-safe source continuation under original limits. Uncertain messages/commands stay quarantined. See [recovery and adoption limits](owner-recovery.md#daemon-restart-candidate-preview19). |
| Added in preview.18 | Explicit `$sol-task`, `$astra-task` and GPT-6.1 `$terra-task` for one named review, investigation or implementation, preserving the primary. Older installations need an upgrade. See the [contract](workers.md#choose-sol-or-astra-explicitly-source-candidate) and [Terra variant selection](workers.md#choose-current-terra-explicitly-source-candidate). |
| Changed in preview.17 | Removed the worker-name compatibility entries. Use the four canonical Luna/adaptive workflows and update old prompts. |
| Added in preview.16 | Introduced canonical `$adaptive-task` and `$adaptive-goal-loop` names with worker-name compatibility entries, which preview.17 removed. Routing and Luna workflows stayed unchanged. |
| Added in preview.15 | Optional primary-aware escalation and the Astra XHigh role, defaulting off. Added read-only loaded-primary selection with graceful reporting-only fallback. Natural-language permission and native role pins remain separate. |
| Added in preview.14 | Correct native collaboration discovery and direct role selection in all four worker workflows. |
| Added in preview.13 | The existing read-only doctor accepts `--human` for readable diagnostics. JSON remains the default. Pages builds check published and managed guide declarations independently. Preview.12 archives remain verifiable and selectable for rollback. |
| Added in preview.12 | Explicit watch cancellation closes attention for a terminal source error while preserving history and unresolved delivery. See the [native qualification results](native-qualification-results.md). |
| Added in preview.11 | Explicit owner diagnosis and clean same-thread rollover, with immutable archived history. Active or uncertain intent refuses recovery. See the [contract and acceptance](owner-recovery.md). |
| Added in preview.10 | Bounded reminder history, outgoing-message rediscovery with kind and quoted purpose, pending/failed follow-up visibility, and reported MCP-version diagnosis for one loaded conversation. |
| Preview.9 and later | Worker workflows, watches, one-shot later checks, same-daemon peer coordination, reports and selected-file diagnosis. |

The “What am I still waiting on?” example uses preview.10's inspection
improvements. Existing preview.9 artifacts retain their original contents.
Select a newer release through your configuration owner. [Inspection behavior](daily-use.md#inspect-follow-up-health) · [Review evidence and limits](native-alignment-results.md#review-corrections).

</details>
