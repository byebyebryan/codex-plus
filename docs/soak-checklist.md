# Daily-use soak checklist

Use this checklist the next time a real task leaves you waiting. Tell Codex
which change matters, then note whether you heard about it in time to act.
One useful signal, one missed update or one watch that was hard to stop is
worth recording. Use work already underway and sources you already have
permission to read. The [daily guide](daily-use.md) has requests you can adapt.

## During the first several working days

Try a peer watch/message when two independent sessions are already doing related
work. Try an endpoint or log source that matters to a current task, a later check,
and a browser handoff when useful. Include configured MCP inspection when the
task needs it. Host coverage follows actual work; one host's experience does not
prove the other's real-source behavior.

Keep user-facing requests natural. If you repeatedly need exact titles, UUIDs,
JSON or detailed polling recipes, record that as an interaction problem rather
than making it the normal usage pattern.

## What to notice

| Area | Useful evidence |
| --- | --- |
| Setup and discovery | Chose the intended source or independent peer. Used a native wait for active supervision or a separate registration for background work, with one path per promised check. |
| Useful follow-up | Relevant changes reached the conversation; no missed transition was concealed by a success summary. |
| Quiet operation | Unchanged data and irrelevant churn did not create needless model turns or repeated chat updates. |
| Permissions/authentication | Used the existing grant/connection; unavailable or expired access was explained without a bypass. |
| Continuation | A useful successor was explicitly registered; expiry was distinguished from task completion. |
| Control | Explicit stop prevented renewal/replacement and left observed work intact; Esc behaved as foreground interruption. |
| Conversation | Follow-ups respected foreground work, human input and drafts; a peer's text did not create new task authority. |
| Delivery/receipts | Queued, handled, accepted/declined and external success were reported separately; uncertainty was not blindly replayed. |
| Returning to work | A recap reread current receipts and relevant history, identified missed checks even with no pending reminders and explained gaps without resending or restarting. |
| Cost | Cadence matched the task; MCP checks had visible model use, while quiet command reads avoided inference per poll. |
| Reporting | A readable result and reachable immutable link were useful from the viewing desktop; publication and HTTP delivery were distinguished. |

Record a clear success as well as failures. “No issue noticed” is weaker than
observing a known useful transition, its handling and an effective stop.

## Small private observation note

When there’s something worth remembering, keep a short private note.

```text
Date / host / Codex Plus version and source revision, if known:
Scenario: peer / endpoint / logs / MCP / reminder / report
Request, summarized without private names or credentials:
Expected useful condition:
Observed setup / update / continuation / stop:
Result: useful / noisy / missed / ambiguous / access failure / not observed
Latency or model cost, if actually measured:
Receipt stage and private evidence location, if relevant:
User friction / smallest follow-up:
```

Keep credentials, transcripts, event journals, actual session IDs and private
resource names outside committed source and report exports. A published issue
should use a sanitized trigger, expected/actual behavior, versions and a small
reproduction. Runtime journals and authoritative native history can support
diagnosis privately; summaries alone do not prove a failed or successful tool call.

## Review after representative use

Group findings as interaction, runtime/delivery, source access/provider, cost or
report presentation. Prioritize wrong destination, ineffective stop or lost
useful events before wording improvements. Do not compensate for those findings
by silently retrying ambiguous messages, widening access or restarting an owner.

Keep untested dimensions explicit: longer operation, real credential/provider
recovery, each host's actual sources and personal UX. A week with no relevant
transition is not a completed reliability test. Decide the next bounded pass from
the observed gaps, without promoting this checklist into production acceptance.

This guide starts no watch, reminder, peer message or background job. Normal
requests authorize their own bounded use; collecting feedback requires no new
automatic monitoring of other sessions.

## What the field review covered

The November 12 review found representative monitoring use on Starship. On
Snap it found worker and report activity but no new watch registrations in
the review window. Trials on both hosts and across source types are still open.

The review identified generic argument errors, an ephemeral-peer history limit,
ownership-recovery friction and one incomplete completion receipt whose native
turn was actually completed. Separate local reproductions exposed coordinator
status after handoff and early-acknowledgement receipt tracking gaps. The
[preview.21 source pass](codex-plus-plan.md#selected-pass-soak-driven-reliability-refinement)
addresses those mechanisms and is published/managed. Installation does not
complete the field soak or reload an existing helper. Successful
field message handling, configured MCP-source monitoring, authentication recovery
and longer outages retain their own evidence limits. A reminder whose due and
expiry window fell between boots is not proof of failure on a running host.

## Private daily-work audit

Select the native Codex home whose work you want to review. Use the installed
diagnostics command and start with its path preflight. Pick completed start and
stop times with explicit UTC offsets and a new audit directory under a private
local parent. Collection reads native evidence, runtime journals, and study
ledger metadata. It writes the requested local audit bundle.

```sh
rtk proxy codex-plus-diagnostics audit preflight
rtk proxy codex-plus-diagnostics audit collect \
  --start "$audit_start" --stop "$audit_stop" --directory "$audit_directory"
rtk proxy codex-plus-diagnostics audit sample --directory "$audit_directory"
```

From a source checkout, use `scripts/codex-plus-daily-audit` with the same
actions. `codex-plus-doctor --no-native` also shows audit capability and
evidence path availability. A preflight checks paths. Collection checks
content, identity and observed coverage within the declared bounds.
Place `--runtime-state-root` after `audit` and before the action to override the
monitoring root. Without that override, collection rejects an MCP configuration
for another Codex home. The routing ledger directory follows the normal
diagnostics writer, including when the monitor uses a separate root. The
top-level diagnostics `--state-root` selects an explicit ledger directory and
goes before `audit` when needed.

`baseline.html` is a self-contained local report. `summary.json` has aggregate
counts, provenance and coverage. The ordinary panel samples complete user-attributed Codex
TUI root turns with at most one case per thread. It excludes linked runtime
callbacks. Unlinked callbacks may remain when journal coverage is incomplete.
Separate panels sample identified calls and turns with clear scanned coverage
and no identified call. Panels can overlap. Other tool and CLI paths can remain
unobserved. Each component has its own call coverage. Runtime receipts and
routing ledgers have separate denominators. Untimestamped delivery and handling
fields describe capture time.

For a case, use `request` with its opaque case key before recording
`label-intent`. Decide whether each component was eligible, ineligible or
unknown from the request and applicable constraints. Classify qualification
and study turns separately. `outcome` opens the typed first final after intent
is recorded. Review follow-through in its native evidence. With
`label-outcome`, use `unknown` when the effect is unestablished. A useful or
friction judgment needs attributable evidence. Appropriate non-use also needs
a supported alternative and reliable evidence for that component. Use
`audit render` to refresh the aggregates after review.

Keep `case-index.json` private. It contains local evidence pointers, labels and
sampling metadata. The reviewer can open case evidence for 30 days. Keep the
aggregate exports as needed. `audit replay` renders a saved `summary.json`
offline, and `audit verify` checks the rendered HTML against that aggregate.
They use the frozen aggregate and work with an aggregate-only directory.
Legacy v1 bundles support frozen replay and verification. Case-based review
requires a v2 bundle with a matching run identity.
Re-running collection reads the sources available at that time.

The audit measures a completed retrospective window. For a prospective
comparison, freeze the window and eligibility criteria before review. Record
capability availability at the time of each eligible decision, observed
action, and evidence for the outcome. Report unknowns and sample overlap.
