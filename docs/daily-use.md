<a id="using-codex-plus-day-to-day"></a>

# Watches and reminders

> Build the archive, fix any failures and check that it unpacks.

For work like this, stay with your selected primary. In Persistent mode it
can wait for the process, inspect the result and continue in the same turn.
It needs no Plus registration or worker. Say what would count as done and
when to stop.

> Watch the export pipeline in the background while we work on the importer.
> Only flag failures or a request for input.

For independent observation, Plus can run a command or script that filters
routine reads without using a model turn for each one. This follows the
background monitoring pattern in Claude Code. A useful change can reach
the same conversation, though an active turn can delay handling.

Preview.38 adds guidance for Persistent mode and missed reminders. The
current session determines which waiting options are available. If an open
session still offers older guidance, [check the loaded version](runtime-distribution.md#read-only-diagnosis).

## Choose a follow-up

- **[Watch a run](#read-a-command-or-script)** Follow a log or status endpoint with a command or script.
- **[Check once later](#check-again-later)** Wait in this turn or arrange a separate reminder when the session permits it.
- **[Watch a session](#watch-another-session)** Follow another open session on the same daemon. Ask for an update when that agent needs input.
- **[Schedule an MCP inspection](#inspect-a-configured-mcp-source)** Use a tool already connected to the session. Each inspection uses a model turn.

For initial setup, choose the components and open a fresh ordinary session in
the intended environment. Existing opt-outs still apply on managed installs.
[Choose components](getting-started.md#choose-what-to-install).

## Start with a real task

If the run is new to the conversation, include its link or log path. A
one-time check can wait behind active work and may expire before it runs.
Ask “What are you watching, and what checks are scheduled?” to see what Codex
set up, or “What am I still waiting on?” for the cached recap.
[Read a follow-up recap](#return-to-unfinished-work).

For delegated work, choose an explicit [worker workflow](workers.md#choose-a-workflow).

## Watch another session

Peer communication uses two independent, loaded sessions in the same daemon.
A child agent belongs to its primary and is excluded from peer discovery.
Codex uses project and recent task context to find a peer, asks if the match is
ambiguous, and reports when a reference disappears. [Find, message and inspect
independent sessions](session-communication.md) for the worked example and
boundaries.

Routine reads and phase changes can stay quiet. If you need to take over a
file, ask the other agent to tell you when it has finished editing. A session
can be idle or have no native goal with work still open. Accepting a message
only records agreement to the request.

## Watch an endpoint or inspect through MCP

### Read a command or script

> Watch this run and tell me if it stalls or fails.

The model can repeat a short command or run a continuing script against a
source that the session can access. Its filter can emit just the changes that
merit a turn in your conversation. Give the endpoint or run reference if it
is new to the conversation. Use the configured connection or an
authorized private reference for credentials.

### Inspect a configured MCP source

During active supervision, Codex can wait and call the configured tool
directly in this turn. For an independent watch, Plus schedules a native
model turn for each inspection. Both paths use the usual permissions and
approval checks. Each reassessment uses model time. Say “Check it less
often” to guide the cadence. If access is missing, Codex identifies the gap.

Both kinds of watch have a finite lease and event allowance. On expiry, the
model can report that observation ended or explicitly continue it under your
original request. The final state of the watched task needs its own evidence.
“Stop watching that run” cancels the watch and forbids renewal or replacement.

## Check again later

> Check the export pipeline once in 20 minutes. Is the archive ready?

In Persistent mode, Codex can keep the turn open, wait natively and inspect
the pipeline once. If you want a separate check and the session allows the
turn to end, Codex can register one reminder. Expect it to say which it chose.
Each promised check gets one path. A turn waiting for its own queued reminder
can prevent the reminder from starting.

The reminder receipt shows when the delivery window ends. The default is
two minutes after the requested delay, capped by the maximum lifetime from
registration. For a 20-minute delay and a sufficient cap, that means 22
minutes from registration. A different expiry can be chosen within the cap.
Queue admission can happen while this conversation is busy. Plus starts
its queued check only when the conversation is eligible and idle and the
check is first in line. The check can expire before then. Use a separately
verified alert path for time-critical notifications.

Ask “Cancel the endpoint reminder” to stop that check. Verify the receipt
before changing plans. Recurring calendar events and cron schedules are
outside this preview.

## Inspect follow-up health

Ask “What are you watching?” for active watches and unresolved findings.
The recap gives the age of cached receipts and flags source failures, gaps,
control holds or uncertain delivery. A previously running observer has unknown
status if its coordinator is offline. Request watch history for bounded pages
of settled entries and retained handling receipts.

In preview.21, tracking continues for a callback known to be running even
after early acknowledgement, source expiry or cancellation. After reconnect,
a bounded read of native history may recover a missing final receipt.
Otherwise the outcome stays unknown. Existing helpers pick up the change on
normal code adoption.

An ephemeral peer can expose its name, project and phase even when native
history or goals are unavailable. Codex reports those fields as unsupported
and can only watch available signals. The same independent-session rule applies.

<a id="return-to-unfinished-work--source-preview"></a>

### Return to unfinished work

Preview.10 added these ways to recover context. [Release history](getting-started.md#released-and-source-features).

| Ask | What the recap should cover |
| --- | --- |
| “What checks are still pending?” | This conversation's active reminders, unknown follow-up outcomes and failures needing attention, with due time, expiry and receipt freshness. |
| “Did it accept my request?” | The stored message kind, a short quoted excerpt and its received/accepted/declined handling receipt. Completion needs separate evidence. |
| “What am I still waiting on?” | Watches, reminder follow-ups and recorded outgoing messages, including relevant missed checks and any gaps in coverage. |
| “What happened to the archive check?” | Its registration, queue and turn receipts, including settled history even when no current reminder remains. |
| “Show me the history.” | Bounded pages of settled registrations and retained receipts. Codex reads or identifies additional pages. |

> I’m still watching packaging for a blocker. The CI reminder was received, but
> its follow-up turn hasn’t finished. Packaging accepted the release-note request. I don’t
> have a completion receipt. This recap uses the last recorded status for both.

Inspection reads cached receipts for this conversation. Recheck them after
compaction, interruption or a mode change. When the current list indicates
settled reminders, Codex also reads history. Active entries come first in
both views. Each page reads its counts, entries and receipts together.
The list can change between pages. Count each reference once and flag
incomplete pages. Polling a source, sending a message or restarting an
observer is a separate action.

### Interpret the receipt

- **Expired before admission** means the event never entered the queue. With no event recorded, the reason for a missing check can be unknown.
- **Withdrawn** means the exact pending input was removed. With no conflicting evidence, no follow-up turn started. Treat a confirmed cancellation as stopped by request.
- **Started** means a follow-up turn was observed. Its outcome still matters if the registration later expired or was cancelled. A completed turn alone cannot prove the archive is ready.
- **Acknowledged** means the reminder reached the conversation. Its follow-up turn may still be running.
- **Failed or interrupted** stays visible until you cancel the reminder. Cancellation keeps the receipts. If a turn appears after a confirmed withdrawal, the conflict stays visible even after cancellation.
- **Unknown** means a receipt is missing or evidence conflicts. A missing queue entry alone cannot tell you whether a turn consumed it. Keep that uncertainty visible and avoid resubmitting the check.

For example, “The archive check expired in the queue. Its pending input
was withdrawn. No follow-up started, so the archive status is still unknown.”
The timestamps alone cannot establish why the check missed its window.

Detailed inspection shows up to three event receipts, giving unresolved
delivery priority, plus bounded renewal details. Since preview.12, cancelling
a watch closes attention for a known terminal source error. The error stays in
history. Uncertain delivery or withdrawal and unacknowledged native input stay
visible. Preview.11 used the earlier cancellation behavior.
[Qualification and correction](native-qualification-results.md).

## Stop, interrupt or leave

| Action | Effect |
| --- | --- |
| Press Esc | Interrupts the foreground turn. Independent watches/reminders remain registered within their bounds. |
| Say “Stop watching that run” | Cancels that watch and forbids renewal or replacement. The observed work stays under its owner’s control. |
| Cancel a reminder | Stops the selected future reassessment and reports any already admitted delivery. |
| Detach the TUI | Independent observation can continue within its bounds while the owning runtime is available. |
| Lose the owner or source | Stops or holds follow-up and records the gap. Owner recovery requires explicit action. |

Cancellation cannot undo an already handled message or an external action.
The preview does not intercept native `/exit` to add a background-task
confirmation dialog. Treat viewer detachment and daemon shutdown separately.

### After a daemon restart

With preview.19 code loaded, eligible peer watches and un-emitted reminders
can continue within their original bounds after a verified daemon restart.
Commands and scheduled MCP checks require an original `restart=resume` choice
for a source safe to repeat. Older registrations without trustworthy lease
evidence and uncertain deliveries stay quarantined. Ask “What am I still
waiting on?” for cached state and gaps. The model can use explicit owner
recovery when needed. [Recovery and adoption limits](owner-recovery.md#daemon-restart-candidate-preview19).

## Make a browser report

> Make a browser report of what we learned, with the main risks.

The report skill or four report MCP tools can publish an immutable copy and
return its link, list or inspect existing snapshots, and delete a report you
select.
Reports are grouped by project. Publishing can start or reuse the
separately managed server. A read-only listing leaves its state alone.
The link works independently of the TUI while the host and endpoint are
online. From an SSH Kitty terminal, Ctrl+Shift-click opens the link on your
desktop. [Publish and find reports](html-report-usage.md#publish-and-find-reports).

## Choose the environment first

On Snap, `codex` and `codex agents` use OSS. `codex-work` and
`codex-work agents` use work. `codex-oss` is retired. A native `--profile`
chooses settings within the selected home.

Each environment has its own daemon, peers, report store and endpoint. Peer
messages stay within the selected daemon even when both environments run on
Snap. Existing sessions can retain older MCP code until reconnect.
[Environment selection](environments.md).

Completion and approval alerts use native Codex and terminal behavior; the
monitoring runtime adds no terminal relay or notification hook.
[Notification ownership](notifications.md).

## What daily use is testing

Useful watches, messages, endpoint access, configured MCP inspections and explicit
stop passed bounded native acceptance on Snap and Starship. Those checks used synthetic
sources and owned sessions. Real credentials/provider recovery, long unattended
operation and your judgment of the interaction still need daily-use evidence.

Use the [soak checklist](soak-checklist.md) during normal work. See
[how the package works](architecture.md) for component boundaries, Claude
workflow coverage and evidence, or the [browser walkthrough](https://dev.byebyebryan.com/codex-plus/walkthrough/#scenes)
for illustrative examples. Low-level CLI diagnostics remain in the
[technical watch guide](watch-candidate.md).
