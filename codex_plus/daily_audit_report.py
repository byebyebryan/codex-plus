"""Self-contained private presentation for aggregate daily-work evidence."""

from datetime import datetime, timezone
from html import escape


TITLES = {"watches": "Watches and wakeups", "peers": "Peer handoffs", "routing": "Worker routing"}
PANEL_TITLES = {"ordinary": "Ordinary-work sample",
                "no_identified_call": "No identified call sample",
                "observed_watches": "Watch and wakeup call sample",
                "observed_peers": "Peer-call sample",
                "observed_routing": "Worker-call sample"}
LABELS = {"peers": "Peer handoffs", "watches": "Watches and wakeups", "routing": "Worker routing",
          "codex_tui": "Codex TUI", "unlinked_user_or_component_calls": "Unlinked user or tool records"}
PANEL_ORDER = ("ordinary", "no_identified_call", "observed_watches", "observed_peers", "observed_routing")


def _text(value):
    return escape(str(value))


def _label(name):
    return LABELS.get(name, name.replace("_", " ").replace("-", " ").capitalize())


def _count(value):
    if type(value) is bool:
        return "Yes" if value else "No"
    if type(value) is int:
        return f"{value:,}"
    return "Unknown"


def _flat(node, path=(), *, positive_only=False):
    if isinstance(node, dict):
        for key, value in sorted(node.items()):
            yield from _flat(value, (*path, _label(key)), positive_only=positive_only)
    elif path and (not positive_only or node != 0):
        yield " / ".join(path), _count(node)


def _table(node, caption, *, positive_only=False):
    rows = list(_flat(node, positive_only=positive_only))
    if not rows:
        return '<p class="empty">No recorded values in this panel.</p>'
    entries = "".join(f'<tr><th scope="row">{_text(label)}</th><td>{_text(value)}</td></tr>'
                      for label, value in rows)
    return ('<table><caption class="sr">' + _text(caption) + '</caption>'
            '<thead><tr><th scope="col">Measure</th><th scope="col">Observed</th></tr></thead>'
            '<tbody>' + entries + '</tbody></table>')



WATCH_COUNTS = {
    "watch": ("registrations_in_window", "carry_in_roots", "emissions_in_window", "zero_emissions_unknown_source"),
    "wake": ("registrations_in_window", "carry_in_roots", "wake_due_in_window",
             "wake_emissions_in_window", "wake_due_without_event_observed"),
}
PEER_DELIVERY = ("registrations_in_window", "carry_in_registrations", "delivery_native_queued")
PEER_COUNTS = {
    "information": (*PEER_DELIVERY, "response_received", "response_unknown"),
    "request": (*PEER_DELIVERY, "request_accepted", "request_declined", "response_unknown"),
    "unknown": (*PEER_DELIVERY, "response_unknown"),
}
ACTIVITY_FIELDS = frozenset(("registrations_in_window", "carry_in_registrations", "carry_in_roots",
                            "emissions_in_window", "wake_due_in_window", "wake_emissions_in_window"))
RECEIPT_GAP_FIELDS = {
    "watches": ("missing_binding_journals", "missing_thread_journals", "malformed_jobs",
                "malformed_events", "conflicting_jobs", "conflicting_events",
                "unresolved_renewals", "unmapped_events", "unknown_bound_registrations"),
    "peers": ("missing_binding_journals", "missing_thread_journals", "malformed_refs",
              "unmatched_refs", "ambiguous_refs", "missing_binding_refs",
              "unmatched_recipient_events", "unmatched_recipient_jobs"),
}
WORKER_COUNTS = ("children_observed", "children_with_completed_final", "turns_started",
                 "turns_completed_final", "turns_failed_or_interrupted", "review_unknown")
NUMBER_LABELS = {
    "registrations_in_window": "new registrations",
    "carry_in_registrations": "registrations carried in",
    "carry_in_roots": "roots carried in",
    "emissions_in_window": "source events",
    "zero_emissions_unknown_source": "quiet roots with unknown source coverage",
    "wake_due_in_window": "wakes due",
    "wake_emissions_in_window": "wake events",
    "wake_due_without_event_observed": "due roots with no wake event observed",
    "delivery_native_queued": "queue admissions at capture",
    "response_received": "received at capture",
    "request_accepted": "accepted at capture",
    "request_declined": "declined at capture",
    "response_unknown": "unknown handling at capture",
    "children_observed": "direct children observed",
    "children_with_completed_final": "children with a completed final",
    "turns_started": "child turns started",
    "turns_completed_final": "child turns with a completed final",
    "turns_failed_or_interrupted": "child turns failed or interrupted",
    "review_unknown": "children with review unknown",
    "turns_with_exact_parent_link": "turns linked to an exact parent turn",
    "turns_with_study_parent_link": "turns with a matching study initiation",
    "identified": "identified",
    "no_identified_call": "no identified call",
    "opaque_or_unresolved": "opaque or unresolved",
}


def _receipt_activity(groups, complete):
    counts = [count for row in groups.values() for key, count in row.items() if key in ACTIVITY_FIELDS]
    if any(count for count in counts if type(count) is int):
        return "recorded_receipt_activity"
    if complete is True and counts and all(type(count) is int for count in counts):
        return "no_recorded_receipt_activity"
    return "incomplete_receipt_coverage"


def _status_counts(group, fields):
    counts = {name: group.get(name) for name in fields}
    if any(value is not None and type(value) is not int for value in counts.values()):
        raise ValueError("daily audit status contains invalid operation counts")
    return counts


def status_view(summary, *, capture_schema):
    """The operator view uses the same validated aggregate as offline replay."""
    components = summary["components"]
    native = summary["native"]
    observations = summary.get("observations", {})
    journals = summary["journals"]
    if not isinstance(journals, dict) or not isinstance(journals.get("gaps", {}), dict):
        raise ValueError("daily audit status contains invalid journal coverage")
    for component in components.values():
        groups = component["groups"]
        if (not isinstance(component["coverage"], dict) or not isinstance(groups, dict)
                or any(not isinstance(group, dict) for group in groups.values())):
            raise ValueError("daily audit status contains invalid component evidence")
    watches = {kind: _status_counts(components["watches"]["groups"].get(kind, {}), fields)
               for kind, fields in WATCH_COUNTS.items()}
    peers = {kind: _status_counts(components["peers"]["groups"].get(kind, {}), fields)
             for kind, fields in PEER_COUNTS.items()}
    studies = {kind: row.get("units_in_window") for kind, row in components["routing"]["groups"].items()}
    receipt_gaps = {name: {field: components[name]["coverage"][field] for field in fields
                           if components[name]["coverage"].get(field)}
                    for name, fields in RECEIPT_GAP_FIELDS.items()}
    return {
        "kind": "daily-work-audit-status",
        "capture_schema": capture_schema,
        "window": summary["window"],
        "captured_at": summary["captured_at"],
        "native_coverage": native["coverage"],
        "native_calls": native["component_calls"],
        "journals": summary["journals"],
        "selected_components": summary["provenance"]["selected_components"],
        "watches": watches,
        "peers": peers,
        "receipt_activity": {name: _receipt_activity(groups, summary["journals"].get("complete") is True
                                                    and not receipt_gaps[name])
                             for name, groups in (("watches", watches), ("peers", peers))},
        "receipt_gaps": receipt_gaps,
        "wake_due_stage": components["watches"]["groups"].get("wake", {}).get("due_without_emission"),
        "peer_handoff_stage_at_capture": {kind: components["peers"]["groups"].get(kind, {}).get("handoff_at_capture")
                                          for kind in peers},
        "routing_study_units": studies,
        "worker_census": observations.get("worker_census"),
        "receipt_explanations": observations.get("receipt_explanations"),
        "source_read_at": observations.get("source_read_at"),
        "read_bounds": observations.get("read_bounds"),
        "review": summary["review"],
    }


def _count_line(counts, fields=None):
    return ", ".join(f"{_count(counts.get(key))} {NUMBER_LABELS[key]}" for key in (fields or counts))


def _call_line(status, name):
    counts = status["native_calls"][name]
    text = _count_line(counts) if any(value is not None for value in counts.values()) else "unavailable in this capture"
    return "  Native call coverage · " + text


def _receipt_lines(status, name):
    lines = ["  " + _label(status["receipt_activity"][name]), _call_line(status, name)]
    gaps = status["receipt_gaps"][name]
    if gaps:
        lines.append("  Receipt coverage gaps · " + ", ".join(
            f"{_label(field)} {_count(count)}" for field, count in sorted(gaps.items())))
    return lines


def _review_lines(panels):
    ordinary = panels["ordinary"]
    cases = ordinary["cases"]
    total = cases.get("sampled", 0)
    pending = cases.get("intent_unreviewed", 0)
    lines = ["", "Intent-first review", f"  Ordinary sample · {max(0, total - pending)} of {total} intents reviewed"]
    for name, counts in ordinary["components"].items():
        if not counts.get("eligible"):
            continue
        unresolved = counts.get("eligible_outcome_unknown", 0) + counts.get("eligible_outcome_unreviewed", 0)
        lines.append(f"  {TITLES[name]} · {counts['eligible']} eligible, {unresolved} outcomes unresolved or unreviewed")
    targeted = [f"{PANEL_TITLES[name]} {data['cases'].get('sampled', 0)}"
                for name, data in panels.items() if name != "ordinary" and data["cases"].get("sampled")]
    if targeted:
        lines.append("  Supplemental panels may overlap · " + ", ".join(targeted))
    return lines


def status_text(status):
    window = status["window"]
    count = status["native_coverage"]["complete_human_turns"]
    lines = [f"Daily work audit · {window['start']} to {window['stop']}",
             f"Capture started {status['captured_at']} · {_count(count)} complete user turns scanned"]
    versions = {name: row["version"] for name, row in status["selected_components"].items() if row["version"]}
    if versions:
        lines.append("Selected at capture · " + ", ".join(f"{_label(name)} {version}" for name, version in versions.items()))
    journal_scan = status["journals"]
    gaps = journal_scan.get("gaps", {})
    source_state = ("partial" if journal_scan.get("complete") is False else
                    "complete within scan scope" if journal_scan.get("complete") is True else "unknown")
    lines.append("Journal coverage · " + source_state)
    if gaps:
        lines.append("  " + ", ".join(f"{_label(k)} {_count(v)}" for k, v in sorted(gaps.items()) if v))
    lines += ["", TITLES["watches"], *_receipt_lines(status, "watches")]
    for kind, counts in status["watches"].items():
        lines.append(f"  {_label(kind)} · {_count_line(counts)}")
    for reason, value in _flat(status["wake_due_stage"], positive_only=True):
        lines.append(f"    Due wake without emission · {reason} · {value}")
    lines += ["", TITLES["peers"], *_receipt_lines(status, "peers")]
    for kind, counts in status["peers"].items():
        if kind == "unknown" and not any(counts.values()):
            continue
        lines.append(f"  {_label(kind)} · {_count_line(counts)}")
        for stage, value in _flat(status["peer_handoff_stage_at_capture"][kind], positive_only=True):
            lines.append(f"    At capture · {stage} · {value}")
    lines += ["", TITLES["routing"], _call_line(status, "routing")]
    studies = status["routing_study_units"]
    if studies:
        lines.append("  Recorded study units · " + ", ".join(f"{_label(k)} {_count(v)}" for k, v in sorted(studies.items())))
    if status["worker_census"] is None:
        lines.append("  Direct-worker census · unavailable in this capture")
    else:
        census = status["worker_census"]
        coverage = census["coverage"]
        if coverage["index_schema_unavailable"]:
            lines.append("  Direct-worker census · native index coverage unavailable")
        elif not coverage["history_ready"]:
            lines.append(f"  New child threads · {_count_line(census['fresh_children'], ('children_observed',))}")
            lines.append("  Child turn coverage · unavailable in this capture")
        else:
            for key, label in (("fresh_children", "New child threads"), ("carry_in_children", "Earlier child threads")):
                group = census[key]
                lines.append(f"  {label} · {_count_line(group, WORKER_COUNTS)}")
                if group["turns_started"]:
                    links = ("turns_with_exact_parent_link", "turns_with_study_parent_link")
                    lines.append("    Parent evidence · " + _count_line(group, links))
                choices = [f"{model} {effort} {_count(n)}"
                           for model, efforts in sorted(group["concrete_model_effort"].items())
                           for effort, n in sorted(efforts.items())]
                if choices:
                    lines.append("    Completed turns by observed model and effort · " + ", ".join(choices))
        limits = ", ".join(f"{label} {value}" for label, value in _flat(census["coverage"], positive_only=True))
        if limits:
            lines.append(f"  Census coverage · {limits}")
    if status["receipt_explanations"]:
        for name, row in status["receipt_explanations"].items():
            lines.append(f"{TITLES[name]} · {row['retained']} of {row['eligible']} receipt explanations retained")
            if row["last_dated"] is not None:
                latest = row["last_dated"]
                stamp = datetime.fromtimestamp(latest["when"], timezone.utc).isoformat()
                lines.append(f"  Latest dated {_label(latest['name']).lower()} · {stamp}")
    if status["source_read_at"] is not None:
        lines.append("Source read times")
        lines.extend(f"  {_label(name)} · {stamp}" for name, stamp in status["source_read_at"].items())
    lines.extend(_review_lines(status["review"]))
    lines.append("Counts describe recorded evidence. Untimed stages reflect the capture. Completion leaves acceptance open.")
    return "\n".join(lines)


def explain_text(output):
    if output["state"] == "unavailable":
        if output["reason"] == "private_case_index_missing":
            return "This capture needs its private case index to show receipt explanations."
        return "Receipt explanations are unavailable for this capture."
    lines = [f"Private receipt explanations · journal read finished {output['journal_read_at']}"]
    if "case" in output:
        case = output["case"]
        lines.append(f"{_label(case['kind'])} · {_label(case['cohort'])} · {case['key']}")
        event_numbers = {}
        for stage in case["stages"]:
            raw = stage["when"]
            stamp = "at capture"
            if stage["name"] in ("registration", "renewal", "due", "emission", "lifecycle", "message_event"):
                stamp = "time unavailable"
            if raw is not None:
                try:
                    stamp = datetime.fromtimestamp(raw, timezone.utc).isoformat()
                except (OSError, OverflowError, ValueError):
                    stamp = "time unavailable"
            key = stage.get("event")
            event = f"Event {event_numbers.setdefault(key, len(event_numbers) + 1)} · " if key is not None else ""
            lines.append(f"  {event}{stamp} · {_label(stage['name'])} · {_label(stage['reason'])}")
        lines.append("Last recorded reason · " + _label(case["last_reason"]))
    else:
        for name, group in output["components"].items():
            lines.append(f"{TITLES[name]} · {group['retained']} of {group['eligible']} retained")
            for case in group["cases"]:
                lines.append(f"  {case['key']} · {_label(case['kind'])} · {_label(case['last_reason'])}")
    return "\n".join(lines)


def _additional_evidence(name, summary):
    observations = summary.get("observations")
    if observations is None:
        return ""
    if name == "routing":
        census = observations["worker_census"]
        gap = ('<p class="muted">Child turn coverage is unavailable in this capture. '
               'The zero totals below count only verified child turns.</p>') if not census["coverage"]["history_ready"] else ""
        return ('<details open><summary>Native direct-worker census</summary>'
                '<p class="muted">The census includes eligible child work outside the study ledgers. '
                'Completion leaves first-review acceptance open.</p>'
                + gap + _table(census, "Direct-worker census") + '</details>')
    counts = observations["receipt_explanations"][name]
    return (f'<p class="muted">{counts["retained"]} of {counts["eligible"]} operational receipt explanations '
            'retained for private inspection.</p>')


def _component(name, summary):
    baseline = summary["components"][name]
    review = summary.get("review", {}).get("ordinary", {})
    sampled = review.get("cases", {}).get("sampled", 0)
    pending = review.get("cases", {}).get("intent_unreviewed", 0)
    reviewed = max(0, sampled - pending)
    count = summary["native"]["calls"].get(name, 0)
    reviews = review.get("components", {}).get(name, {})
    widget = (f'<progress value="{reviewed}" max="{sampled}" '
              f'aria-label="{reviewed} of {sampled} sampled intents reviewed"></progress>') if sampled else ""
    title = TITLES[name]
    call_evidence = summary["native"].get("component_calls", {}).get(name, {})
    return f"""<section class="card" aria-labelledby="{name}">
<h2 id="{name}">{title}</h2>
<div class="number">{_count(count)}</div>
<p class="number-note">Complete user-attributed root turns with an identified native call for this component</p>
<p class="panel-note">{reviewed} of {sampled} ordinary-panel intents reviewed</p>
{widget}
<details open><summary>Operational evidence</summary>{_table(baseline["groups"], title + " receipts", positive_only=True)}</details>{_additional_evidence(name, summary)}
<details><summary>Receipt coverage</summary>{_table(baseline["coverage"], title + " coverage")}</details>
<details><summary>Native call coverage across complete turns</summary>{_table(call_evidence, title + " native call coverage")}</details>
<details open><summary>Ordinary-panel judgments</summary>{_table(reviews, title + " reviewed judgments")}</details>
</section>"""


def _provenance(summary):
    provenance = summary["provenance"]
    rows = []
    tool = provenance["tool"]
    source = tool["source"]
    rows.extend([
        ("Audit tool", tool["name"]),
        ("Audit version", tool["version"]),
        ("Executing source identity", source["state"]),
        ("Executing source revision", source["source_revision"] or "Unknown"),
    ])
    for component in ("monitoring", "reporting", "workers"):
        item = provenance["selected_components"][component]
        title = _label(component)
        rows.append((title + " selected state", item["state"]))
        rows.append((title + " selected version", item["version"] or "Unknown"))
        rows.append((title + " selected source revision", item["source_revision"] or "Unknown"))
    for source_name in ("native", "runtime_journals", "routing_ledgers"):
        item = provenance["sources"][source_name]
        rows.append((item["label"] + " selection", item["selection_method"]))
    sampling = provenance["sampling"]
    rows.extend([
        ("Sample ranking", sampling["algorithm"]),
        ("Seed storage", sampling["seed_retention"]),
        ("Per-thread panel rule", sampling["one_case_per_thread_per_panel"]),
        ("Ordinary panel cap", sampling["panel_caps"].get("ordinary")),
        ("Supplemental panel cap", sampling["panel_caps"].get("supplemental")),
        ("Aggregate replay mode", sampling["replay_mode"]),
    ])
    for group in ("native", "journals", "audit"):
        for name, value in sorted(provenance["effective_bounds"].get(group, {}).items()):
            rows.append((group + " / " + name, value))
    unknowns = provenance["legacy_unknowns"]
    if unknowns:
        rows.append(("Legacy fields unavailable", ", ".join(unknowns)))
    body = "".join(f'<tr><th scope="row">{_text(key)}</th><td>{_text(value if value is not None else "Unknown")}</td></tr>'
                   for key, value in rows)
    return ('<table><caption class="sr">Audit capture provenance and effective limits</caption>'
            '<thead><tr><th scope="col">Capture field</th><th scope="col">Recorded</th></tr></thead>'
            '<tbody>' + body + '</tbody></table>')


def render_html(summary):
    window = summary["window"]
    coverage = summary["native"]["coverage"]
    calls = summary["native"]["calls"]
    no_call_cases = summary.get("review", {}).get("no_identified_call", {}).get("cases", {})
    no_call_ordinary = no_call_cases.get("ordinary_work", 0)
    no_call_eligible = no_call_cases.get("ordinary_with_eligible_component", 0)
    no_call_note = (f'<p>Review found a confirmed opportunity for at least one component in '
                    f'{_count(no_call_eligible)} of {_count(no_call_ordinary)} ordinary work cases '
                    f'in the no-call panel.</p>') if no_call_ordinary else ""
    panels = "".join(f'<details><summary>{_text(PANEL_TITLES[panel])}</summary>'
                     f'{_table(summary["review"][panel], PANEL_TITLES[panel])}</details>'
                     for panel in PANEL_ORDER)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>Daily work baseline</title>
<style>
:root {{ color-scheme: light dark; --page:#f5f7fb; --panel:#fff; --ink:#202633; --muted:#4d5869;
 --line:#d7dfeb; --accent:#24569b; --tint:#eceff9; }}
@media (prefers-color-scheme:dark) {{
 :root {{ --page:#151a24; --panel:#1e2633; --ink:#eef3fc; --muted:#b7c3d4;
  --line:#3d4b60; --accent:#a9c8ff; --tint:#26364d; }}
}}
* {{ box-sizing:border-box; }}
body {{ background:var(--page); color:var(--ink); margin:0; font:16px/1.55 system-ui,sans-serif; }}
main {{ width:min(1400px, 100%); padding:clamp(1rem,4vw,3rem); margin:auto; }}
header {{ border-bottom:1px solid var(--line); margin-bottom:1.5rem; padding-bottom:1.3rem; }}
h1,h2 {{ line-height:1.2; margin:.35rem 0 .7rem; letter-spacing:-.02em; }}
h1 {{ font-size:clamp(1.9rem,4vw,3.2rem); }}
h2 {{ font-size:1.27rem; }} p {{ margin:.5rem 0; }}
.window,.number-note,.panel-note,.muted {{ color:var(--muted); }}
.window {{ font-variant-numeric:tabular-nums; font-size:.9rem; overflow-wrap:anywhere; }}
.lead {{ max-width:80ch; }}
.metrics {{ display:flex; flex-wrap:wrap; gap:.75rem; padding-top:.8rem; }}
.metric {{ border:1px solid var(--line); border-radius:.5rem; background:var(--panel); padding:.6rem .85rem; }}
.metric strong {{ display:block; font-size:1.45rem; color:var(--accent); }}
.grid {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:1rem; align-items:start; }}
.card,.details {{ padding:1rem; border:1px solid var(--line); border-radius:.75rem; background:var(--panel); }}
.details {{ margin-top:1.15rem; }}
.number {{ color:var(--accent); font-size:2rem; font-weight:650; margin-top:.6rem; }}
.number-note,.panel-note,.empty {{ color:var(--muted); font-size:.89rem; }}
progress {{ width:100%; height:.55rem; display:block; margin:.55rem 0 1rem; accent-color:var(--accent); }}
details {{ margin-top:.85rem; border-top:1px solid var(--line); padding-top:.55rem; }}
summary {{ cursor:pointer; font-weight:620; }}
summary:focus-visible {{ outline:2px solid var(--accent); outline-offset:3px; }}
table {{ width:100%; border-collapse:collapse; margin:.45rem 0 .15rem; font-size:.85rem; }}
th,td {{ border-bottom:1px solid var(--line); padding:.32rem .31rem; vertical-align:top; }}
th {{ font-weight:500; text-align:left; overflow-wrap:anywhere; }}
thead th {{ background:var(--tint); font-weight:650; }}
td {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
thead th:last-child {{ text-align:right; }}
.sr {{ position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%); }}
@media (max-width:900px) {{ .grid {{ grid-template-columns:1fr; }} }}
</style></head><body><main>
<header><h1>Daily work baseline</h1>
<p class="window">{_text(window["start"])} to {_text(window["stop"])} · Captured {_text(summary["captured_at"])}</p>
<p class="lead">{_text(summary["scope"])} Operational receipts, native call observations and human review use separate denominators. Operational tables show recorded counts above zero. The aggregate JSON retains every counter. A frozen aggregate can be rendered and verified without native history or private case pointers.</p>
<p class="muted">Native classifiers recognize watch_start, watch_renew, watch_recover and wake_schedule for watches; peer_send for peer handoffs; and collaboration.spawn_agent or collaboration.followup_task for routing attempts. A routing attempt does not identify a Codex Plus skill or establish successful execution.</p>
<div class="metrics">
<div class="metric"><strong>{_count(coverage.get("complete_human_turns", 0))}</strong>Complete user-attributed root turns scanned</div>
<div class="metric"><strong>{_count(calls.get("no_identified_component_call", 0))}</strong>Turns with clear coverage and no identified component call</div>
<div class="metric"><strong>{_count(calls.get("unresolved_component_calls", 0))}</strong>Turns with unresolved component call coverage</div>
<div class="metric"><strong>{_count(coverage.get("turns_with_identified_component_call"))}</strong>Turns with any identified component call</div>
<div class="metric"><strong>{_count(coverage.get("sampled_distinct_turns", 0))}</strong>Distinct turns selected for review</div>
</div></header>
<div class="grid">{''.join(_component(name, summary) for name in TITLES)}</div>
<section class="details"><h2>Review panels</h2>
<p class="muted">The ordinary panel samples one turn per selected thread. Supplemental panels can overlap and are reported separately.
The case counts show reviewed and outstanding intents. Only cases classified as ordinary work contribute to the judgment tables.</p>
{no_call_note}{panels}</section>
<section class="details"><h2>Source coverage</h2>
<p class="muted">Restricted, incomplete and ambiguous records limit interpretation. Unlinked callbacks may remain in the native scan. A per-component no_identified_call means no recognized call for that component in that turn; the global unresolved count means zero identified component calls and at least one opaque or unresolved call path. Neither proves that the component was unused. Registration and emission times select the watch and peer cohorts. Untimestamped delivery, acknowledgment, handling and status fields reflect what was recorded at capture and may include activity after the window.</p>
<details open><summary>Native turn scan</summary>{_table(coverage, "Native turn scan")}</details>
<details><summary>Runtime journal scan</summary>{_table(summary["journals"], "Runtime journal scan")}</details>
</section>
<section class="details"><h2>Capture provenance and limits</h2>
<p class="muted">Selection identities and the reproducibility key remain in the private case index. Aggregate replay reuses this frozen summary and does not reread evidence sources.</p>
{_provenance(summary)}
</section>
<section class="details"><h2>What this baseline can support</h2>
<p class="lead">Use the receipt chains to locate friction for case review. Treat quiet watches as unknown when the relevant source history is unavailable. Peer acceptance establishes handling. Verify follow-through separately. The worker ledger panel counts recorded study metadata. First review and final acceptance are separate from native usage; this pass uses existing ledger judgments.</p>
<p class="lead">A prospective comparison needs a specific change, the same review criteria, comparable work and adequate exposure evidence.</p>
</section>
</main></body></html>
"""
