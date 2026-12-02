"""Self-contained private presentation for aggregate daily-work evidence."""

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
<details open><summary>Operational evidence</summary>{_table(baseline["groups"], title + " receipts", positive_only=True)}</details>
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
