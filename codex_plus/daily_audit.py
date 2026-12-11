"""Private diagnostics for recorded daily-work evidence."""

import argparse
import base64
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import tempfile

from . import VERSION
from .context import absolute, audit_runtime_root, resolve, routing_ledger_root
from .daily_audit_native import (
    CALL_COMPONENTS, COMPONENT_CALL_STATES, NATIVE_COVERAGE_KEYS as _NATIVE_COVERAGE_KEYS,
    MAX_FILE_BYTES, MAX_INDEX_BYTES, MAX_ROOTS, MAX_SCAN_BYTES,
    audit_native, native_index, native_thread_member, read_case, when,
)
from .diagnostics import atomic_private_json, check_private_directory, private_directory_write, private_file


COMPONENTS = ("watches", "peers", "routing")
PANELS = ("ordinary", "no_identified_call", "observed_watches", "observed_peers", "observed_routing")
INTENTS = ("eligible", "ineligible", "unknown")
OUTCOMES = ("useful", "friction", "appropriate_nonuse", "not_applicable", "unknown")
INTENT_REVIEW = ("ordinary_work", "qualification_or_study", "unknown")
SCHEMA = 3
PREVIOUS_SCHEMA = 2
LEGACY_SCHEMA = 1
RECEIPT_SAMPLE_LIMIT = 8
SOURCE_CLOCKS = ("native_index", "runtime_journals", "native_turns", "routing_ledgers", "worker_history")
STATE_BOUND = 8 * 1024 * 1024
RUN_ID_RE = re.compile(r"[0-9a-f]{24}\Z")
REVISION_RE = re.compile(r"[0-9a-f]{40}\Z")
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?\Z")
PANEL_ORDER = ("ordinary", "no_identified_call", "observed_watches", "observed_peers", "observed_routing")
SCOPE = ("Selected Codex home. The native sample uses user-attributed Codex TUI root turns "
         "after excluding linked callbacks.")

NATIVE_CALLS = frozenset((*CALL_COMPONENTS, "no_identified_component_call", "unresolved_component_calls"))

NATIVE_COVERAGE_KEYS = frozenset(_NATIVE_COVERAGE_KEYS)


def _utc(epoch):
    return datetime.fromtimestamp(epoch, tz=timezone.utc)


def _safe_metrics(node, allowed, *, remaining_depth=5):
    """Drop identifiers and other data outside the aggregate evidence schema."""
    if type(node) is bool or (type(node) is int and node >= 0):
        return node
    if isinstance(node, dict) and remaining_depth:
        return {name: _safe_metrics(item, allowed, remaining_depth=remaining_depth - 1)
                for name, item in node.items() if name in allowed}
    return None


def _project(value, allowed):
    return {field: _safe_metrics(value.get(field, {}), allowed) for field in ("coverage", "groups")}


def _json_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("utf-8")


def _opaque_fingerprint(seed, value):
    return hmac.new(seed, _json_bytes(value), hashlib.sha256).hexdigest()


def _native_coverage(value, *, allow_unknown=False):
    if not isinstance(value, dict):
        raise ValueError("native coverage is incomplete")
    result = {}
    for name, count in value.items():
        if name == "turns_with_identified_component_call" and count is None and allow_unknown:
            result[name] = None
            continue
        if name not in NATIVE_COVERAGE_KEYS or type(count) is not int or count < 0:
            raise ValueError("native coverage contains an unsupported measurement")
        result[name] = count
    result.setdefault("complete_human_turns", 0)
    return result


def _component_call_counts(value, complete_turns):
    if not isinstance(value, dict) or set(value) != set(CALL_COMPONENTS):
        raise ValueError("per-component native call coverage is unavailable")
    result = {}
    for component in CALL_COMPONENTS:
        counts = value.get(component)
        if not isinstance(counts, dict) or set(counts) != set(COMPONENT_CALL_STATES):
            raise ValueError("per-component native call coverage is incomplete")
        if any(type(counts[state]) is not int or counts[state] < 0 for state in COMPONENT_CALL_STATES):
            raise ValueError("per-component native call coverage is invalid")
        if sum(counts[state] for state in COMPONENT_CALL_STATES) != complete_turns:
            raise ValueError("per-component native call coverage does not match complete turns")
        result[component] = {state: counts[state] for state in COMPONENT_CALL_STATES}
    return result


def _native_calls(value):
    if not isinstance(value, dict):
        raise ValueError("native call counts are unavailable")
    result = {}
    for name, count in value.items():
        if name not in NATIVE_CALLS or type(count) is not int or count < 0:
            raise ValueError("native call counts contain an unsupported measurement")
        result[name] = count
    return result


def _selected_components(context):
    """Keep public release identity, never selected installation paths/details."""
    try:
        from .doctor import selected_components
        selected = selected_components(context)
    except (AttributeError, ImportError, OSError, TypeError, ValueError):
        selected = {}
    output = {}
    for name in ("monitoring", "reporting", "workers"):
        row = selected.get(name, {}) if isinstance(selected, dict) else {}
        state = row.get("state") if isinstance(row, dict) else None
        if state not in ("manifest_verified", "not_installed", "legacy_unversioned", "invalid"):
            state = "unavailable"
        version = row.get("version") if state == "manifest_verified" else None
        revision = row.get("source_revision") if state == "manifest_verified" else None
        if not isinstance(version, str) or not VERSION_RE.fullmatch(version):
            version = None
        if not isinstance(revision, str) or not REVISION_RE.fullmatch(revision):
            revision = None
        output[name] = {"state": state, "version": version, "source_revision": revision}
    return output


def _runtime_identity():
    """Read only the manifest adjacent to the executing component, when present."""
    manifest = Path(__file__).resolve().parents[1] / "runtime.json"
    try:
        info = manifest.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 256 * 1024:
            return {"state": "unavailable", "source_revision": None}
        from .package import verify_install
        metadata = verify_install(manifest.parent)
        if (metadata.get("name") != "codex-plus-runtime" or metadata.get("version") != VERSION
                or not isinstance(metadata.get("source_revision"), str)
                or not REVISION_RE.fullmatch(metadata["source_revision"])):
            return {"state": "unverified", "source_revision": None}
        return {"state": "manifest_verified", "source_revision": metadata["source_revision"]}
    except FileNotFoundError:
        return {"state": "unavailable", "source_revision": None}
    except (OSError, ValueError, TypeError, RecursionError, KeyError, ImportError):
        return {"state": "unverified", "source_revision": None}


def _effective_bounds(samples):
    from .daily_audit_journals import (
        MAX_DIRECTORY_ENTRIES, MAX_JOURNAL_BYTES, MAX_JOURNAL_ROWS, MAX_JOURNALS,
        MAX_SECONDS, MAX_TOTAL_BYTES, MAX_TOTAL_ROWS,
    )
    return {
        "native": {"sample_size": samples, "max_scan_bytes": MAX_SCAN_BYTES,
                   "max_roots": MAX_ROOTS, "max_file_bytes": MAX_FILE_BYTES,
                   "max_index_bytes": MAX_INDEX_BYTES},
        "journals": {"max_seconds": MAX_SECONDS, "max_directory_entries": MAX_DIRECTORY_ENTRIES,
                     "max_journals": MAX_JOURNALS, "max_journal_bytes": MAX_JOURNAL_BYTES,
                     "max_total_bytes": MAX_TOTAL_BYTES, "max_journal_rows": MAX_JOURNAL_ROWS,
                     "max_total_rows": MAX_TOTAL_ROWS},
        "audit": {"max_serialized_bytes": STATE_BOUND, "case_pointer_retention_days": 30},
    }


def _journal_selection(journals):
    selected = []
    for journal in journals:
        selected.append({
            "thread_id": journal.get("thread_id"), "epoch": journal.get("epoch"),
            "lineage": journal.get("lineage"), "binding": journal.get("binding"),
            "rows": {name: [row for row in rows if isinstance(row, dict)]
                     for name, rows in (("jobs", journal.get("jobs", ())),
                                        ("events", journal.get("events", ())),
                                        ("refs", journal.get("refs", ())),
                                        ("responses", journal.get("responses", ())),
                                        ("renewals", journal.get("renewals", ())))},
        })
    return sorted(selected, key=lambda row: _json_bytes(row))


def _native_selection(native):
    sample = native.get("sample", {})
    return {
        "selected_roots": sorted(native.get("selected_roots", ())),
        "sample": {key: {
            field: pointer.get(field) for field in (
                "thread", "turn", "header_digest", "file_identity", "request_offsets",
                "request_digests", "final_offset", "final_digest", "calls",
                "uncertain_components", "panels") if field in pointer
        } for key, pointer in sorted(sample.items())},
        "coverage": _native_coverage(native.get("coverage", {})),
    }


def _legacy_provenance():
    return {
        "tool": {"name": "codex-plus-daily-audit", "version": "unknown",
                 "source": {"state": "unavailable", "source_revision": None}},
        "selected_components": {name: {"state": "unknown", "version": None,
                                        "source_revision": None}
                                for name in ("monitoring", "reporting", "workers")},
        "sources": {
            "native": {"label": "selected Codex home native history", "selection_method": "legacy_unknown"},
            "runtime_journals": {"label": "Codex Plus monitoring journals", "selection_method": "legacy_unknown"},
            "routing_ledgers": {"label": "Codex Plus routing study ledgers", "selection_method": "legacy_unknown"},
        },
        "effective_bounds": {},
        "sampling": {"algorithm": "unknown", "seed_retention": "unknown",
                     "one_case_per_thread_per_panel": None, "panel_caps": {},
                     "source_selection_fingerprints": "unknown", "replay_mode": "frozen_aggregate_only"},
        "legacy_unknowns": ["tool.version", "tool.source", "selected_components",
                            "sources.selection_method", "effective_bounds",
                            "sampling.seed", "sampling.source_selection_fingerprints",
                            "sampling.algorithm", "sampling.per_panel_caps",
                            "window.requested_offset", "case_index.run_binding",
                            "native.component_calls"],
    }


def _measurement_fields():
    from .daily_audit_metrics import JOURNAL_FIELDS, MONITORING_FIELDS, ROUTING_FIELDS
    return JOURNAL_FIELDS, MONITORING_FIELDS, ROUTING_FIELDS


def _check_metric_tree(node, allowed, *, depth=6):
    if node is None or type(node) is bool or (type(node) is int and node >= 0):
        return node
    if not isinstance(node, dict) or not depth or any(key not in allowed for key in node):
        raise ValueError("aggregate contains an unsupported measurement shape")
    return {key: _check_metric_tree(value, allowed, depth=depth - 1)
            for key, value in node.items()}


def _check_timestamp(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("aggregate timestamp is invalid")
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("aggregate timestamp is invalid") from None
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise ValueError("aggregate timestamp must include an offset")
    return stamp.astimezone(timezone.utc)


def _window_text(value, epoch):
    if value is None:
        return _utc(epoch).isoformat()
    try:
        stamp = datetime.fromisoformat(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("use ISO timestamps with explicit offsets") from None
    if stamp.tzinfo is None or stamp.utcoffset() is None or abs(stamp.timestamp() - epoch) > 0.001:
        raise ValueError("window timestamp must match the selected instant and include an offset")
    return stamp.isoformat()


def _review_keys():
    case_keys = {"sampled", "intent_unreviewed", *INTENT_REVIEW,
                 "ordinary_with_eligible_component"}
    component_keys = {
        *INTENTS, "eligible_with_identified_call", "eligible_action_coverage_unknown",
        "eligible_without_identified_call", "unneeded_action_friction",
        *("eligible_outcome_" + value for value in (*OUTCOMES, "unreviewed")),
    }
    return case_keys, component_keys


def _check_review(value):
    if not isinstance(value, dict) or set(value) != set(PANEL_ORDER):
        raise ValueError("aggregate review panels are incomplete")
    case_keys, component_keys = _review_keys()
    result = {}
    for panel in PANEL_ORDER:
        data = value[panel]
        if not isinstance(data, dict) or set(data) != {"cases", "components"}:
            raise ValueError("aggregate review panel is invalid")
        cases = data["cases"]
        components = data["components"]
        if not isinstance(cases, dict) or any(key not in case_keys for key in cases):
            raise ValueError("aggregate review cases are invalid")
        if any(type(count) is not int or count < 0 for count in cases.values()):
            raise ValueError("aggregate review cases are invalid")
        if not isinstance(components, dict) or set(components) != set(COMPONENTS):
            raise ValueError("aggregate review components are invalid")
        normalized_components = {}
        for component in COMPONENTS:
            counts = components[component]
            if not isinstance(counts, dict) or any(key not in component_keys for key in counts):
                raise ValueError("aggregate component review is invalid")
            if any(type(count) is not int or count < 0 for count in counts.values()):
                raise ValueError("aggregate component review is invalid")
            normalized_components[component] = dict(sorted(counts.items()))
        result[panel] = {"cases": dict(sorted(cases.items())),
                         "components": normalized_components}
    return result


_BOUND_KEYS = {
    "native": {"sample_size", "max_scan_bytes", "max_roots", "max_file_bytes",
               "max_index_bytes"},
    "journals": {"max_seconds", "max_directory_entries", "max_journals",
                 "max_journal_bytes", "max_total_bytes", "max_journal_rows", "max_total_rows"},
    "audit": {"max_serialized_bytes", "case_pointer_retention_days"},
}
_LEGACY_UNKNOWN_FIELDS = frozenset({
    "tool.version", "tool.source", "selected_components", "sources.selection_method",
    "effective_bounds", "sampling.seed", "sampling.source_selection_fingerprints",
    "sampling.algorithm", "sampling.per_panel_caps", "window.requested_offset",
    "case_index.run_binding", "native.component_calls", "native.turns_with_identified_component_call",
})


def _check_provenance(value):
    if not isinstance(value, dict) or set(value) != {
            "tool", "selected_components", "sources", "effective_bounds", "sampling", "legacy_unknowns"}:
        raise ValueError("aggregate provenance is incomplete")
    tool = value["tool"]
    if not isinstance(tool, dict) or set(tool) != {"name", "version", "source"}:
        raise ValueError("aggregate tool provenance is invalid")
    if tool["name"] != "codex-plus-daily-audit" or not isinstance(tool["version"], str):
        raise ValueError("aggregate tool provenance is invalid")
    if tool["version"] != "unknown" and (
            len(tool["version"]) > 128 or not VERSION_RE.fullmatch(tool["version"])):
        raise ValueError("aggregate tool version is invalid")
    source = tool["source"]
    if (not isinstance(source, dict) or set(source) != {"state", "source_revision"}
            or source["state"] not in ("manifest_verified", "unavailable", "unverified")):
        raise ValueError("aggregate source provenance is invalid")
    revision = source["source_revision"]
    if source["state"] == "manifest_verified":
        if not isinstance(revision, str) or not REVISION_RE.fullmatch(revision):
            raise ValueError("aggregate source revision is invalid")
    elif revision is not None:
        raise ValueError("unverified aggregate source revision must be unknown")

    selected = value["selected_components"]
    if not isinstance(selected, dict) or set(selected) != {"monitoring", "reporting", "workers"}:
        raise ValueError("selected component provenance is incomplete")
    for row in selected.values():
        if (not isinstance(row, dict) or set(row) != {"state", "version", "source_revision"}
                or row["state"] not in ("manifest_verified", "not_installed", "legacy_unversioned",
                                         "invalid", "unavailable", "unknown")):
            raise ValueError("selected component provenance is invalid")
        version, component_revision = row["version"], row["source_revision"]
        if version is not None and (not isinstance(version, str) or len(version) > 128 or not VERSION_RE.fullmatch(version)):
            raise ValueError("selected component version is invalid")
        if component_revision is not None and (
                not isinstance(component_revision, str) or not REVISION_RE.fullmatch(component_revision)):
            raise ValueError("selected component source revision is invalid")
        if row["state"] == "manifest_verified" and (version is None or component_revision is None):
            raise ValueError("verified component provenance is incomplete")

    sources = value["sources"]
    expected_labels = {
        "native": "selected Codex home native history",
        "runtime_journals": "Codex Plus monitoring journals",
        "routing_ledgers": "Codex Plus routing study ledgers",
    }
    if not isinstance(sources, dict) or set(sources) != set(expected_labels):
        raise ValueError("aggregate source labels are incomplete")
    for name, label_text in expected_labels.items():
        row = sources[name]
        if not isinstance(row, dict) or set(row) != {"label", "selection_method"} or row["label"] != label_text:
            raise ValueError("aggregate source label is invalid")
        methods = ({"selected_codex_home", "legacy_unknown"} if name == "native" else
                   {"explicit", "mcp_argument", "mcp_environment", "mcp_home_default",
                    "environment", "home_default",
                    "runtime_default", "diagnostics_default", "legacy_unknown"})
        if row["selection_method"] not in methods:
            raise ValueError("aggregate source selection method is invalid")

    bounds = value["effective_bounds"]
    unknowns = value["legacy_unknowns"]
    if not isinstance(bounds, dict) or set(bounds) not in (set(), set(_BOUND_KEYS)):
        raise ValueError("aggregate effective bounds are invalid")
    if bounds:
        for group, keys in _BOUND_KEYS.items():
            values = bounds.get(group)
            compatible = (keys, keys | {"max_index_threads"}) if group == "native" else (keys,)
            if not isinstance(values, dict) or set(values) not in compatible:
                raise ValueError("aggregate effective bounds are incomplete")
            if any(type(count) is not int or count < 1 for count in values.values()):
                raise ValueError("aggregate effective bounds are invalid")
    sampling = value["sampling"]
    if not isinstance(sampling, dict) or set(sampling) != {
            "algorithm", "seed_retention", "one_case_per_thread_per_panel", "panel_caps",
            "source_selection_fingerprints", "replay_mode"}:
        raise ValueError("aggregate sampling provenance is incomplete")
    if sampling["replay_mode"] != "frozen_aggregate_only":
        raise ValueError("aggregate replay provenance is invalid")
    if sampling["algorithm"] == "HMAC-SHA256 thread/turn rank":
        sample_size = bounds.get("native", {}).get("sample_size")
        if (not bounds or type(sample_size) is not int
                or sampling["seed_retention"] != "private_case_index_only"
                or sampling["one_case_per_thread_per_panel"] is not True
                or sampling["source_selection_fingerprints"] != "private_case_index_only"
                or sampling["panel_caps"] != {"ordinary": sample_size,
                                               "supplemental": min(4, sample_size)}):
            raise ValueError("aggregate sampling provenance is inconsistent")
    elif sampling["algorithm"] == "unknown":
        if (not unknowns or sampling["seed_retention"] != "unknown"
                or sampling["one_case_per_thread_per_panel"] is not None
                or sampling["panel_caps"] != {}
                or sampling["source_selection_fingerprints"] != "unknown"):
            raise ValueError("legacy sampling availability is invalid")
    else:
        raise ValueError("aggregate sampling algorithm is invalid")
    if not isinstance(unknowns, list) or len(unknowns) != len(set(unknowns)) or any(
            item not in _LEGACY_UNKNOWN_FIELDS for item in unknowns):
        raise ValueError("aggregate legacy availability labels are invalid")
    return {"tool": tool, "selected_components": selected, "sources": sources,
            "effective_bounds": bounds, "sampling": sampling,
            "legacy_unknowns": sorted(unknowns)}


def _upgrade_legacy(value):
    if not isinstance(value, dict) or value.get("schema") != LEGACY_SCHEMA:
        raise ValueError("unrecognized audit format")
    from .daily_audit_metrics import JOURNAL_FIELDS, MONITORING_FIELDS, ROUTING_FIELDS
    try:
        window = value["window"]
        start = _check_timestamp(window["start"])
        stop = _check_timestamp(window["stop"])
        if start >= stop:
            raise ValueError
        captured_at = _check_timestamp(value["captured_at"])
        native = value["native"]
        raw_coverage = native["coverage"]
        if not isinstance(raw_coverage, dict):
            raise ValueError
        missing_global_turns = "turns_with_identified_component_call" not in raw_coverage
        coverage = _native_coverage(raw_coverage, allow_unknown=True)
        if missing_global_turns:
            coverage["turns_with_identified_component_call"] = None
        calls = _native_calls(native["calls"])
        components = value["components"]
        projected = {name: _project(components[name], MONITORING_FIELDS)
                     for name in ("watches", "peers")}
        projected["routing"] = _project(components["routing"], ROUTING_FIELDS)
        journals = _safe_metrics(value["journals"], JOURNAL_FIELDS)
    except (KeyError, TypeError, ValueError):
        raise ValueError("legacy audit aggregate is incomplete") from None
    run_id = hashlib.sha256(_json_bytes({"window": {"start": window["start"], "stop": window["stop"]},
                                         "captured_at": captured_at.isoformat(),
                                         "coverage": coverage, "calls": calls})).hexdigest()[:24]
    result = {
        "schema": PREVIOUS_SCHEMA, "kind": "daily-work-audit-aggregate", "run_id": run_id,
        "window": {"start": window["start"], "stop": window["stop"]},
        "captured_at": captured_at.isoformat(), "scope": SCOPE,
        "provenance": _legacy_provenance(),
        "native": {"coverage": coverage, "calls": calls,
                   "component_calls": {component: dict.fromkeys(COMPONENT_CALL_STATES)
                                       for component in CALL_COMPONENTS}},
        "journals": journals, "components": projected,
    }
    if missing_global_turns:
        result["provenance"]["legacy_unknowns"].append("native.turns_with_identified_component_call")
    if "review" in value:
        result["review"] = _check_review(value["review"])
    return result


def _receipt_explanation_counts(traces):
    return {name: {"eligible": row["eligible"], "retained": len(row["cases"]), "last_dated": row["last_dated"]}
            for name, row in traces.items()}


def _check_observations(value, start, stop):
    from .daily_audit_routing import validate_worker_census, worker_census_bounds

    if (not isinstance(value, dict)
            or set(value) != {"worker_census", "receipt_explanations", "source_read_at", "read_bounds"}):
        raise ValueError("daily audit observations are invalid")
    receipts = value["receipt_explanations"]
    if not isinstance(receipts, dict) or set(receipts) != {"watches", "peers"}:
        raise ValueError("aggregate receipt explanation coverage is invalid")
    for component, counts in receipts.items():
        if (not isinstance(counts, dict) or set(counts) != {"eligible", "retained", "last_dated"}
                or any(type(counts[key]) is not int or counts[key] < 0 for key in ("eligible", "retained"))
                or counts["retained"] > min(counts["eligible"], RECEIPT_SAMPLE_LIMIT)):
            raise ValueError("aggregate receipt explanation coverage is invalid")
        last_dated = counts["last_dated"]
        allowed_stages = (("registration", "emission", "lifecycle") if component == "watches"
                          else ("registration", "message_event"))
        if last_dated is not None and (
                not counts["eligible"] or not isinstance(last_dated, dict) or set(last_dated) != {"name", "when"}
                or last_dated["name"] not in allowed_stages or type(last_dated["when"]) not in (int, float)
                or not start.timestamp() <= last_dated["when"] < stop.timestamp()):
            raise ValueError("aggregate last dated receipt is invalid")
    source_times = value["source_read_at"]
    if not isinstance(source_times, dict) or set(source_times) != set(SOURCE_CLOCKS):
        raise ValueError("aggregate source read times are invalid")
    bounds = value["read_bounds"]
    expected = {"workers": set(worker_census_bounds()), "receipt_explanations": {"cases_per_component", "stages_per_case"}}
    if not isinstance(bounds, dict) or set(bounds) != set(expected):
        raise ValueError("aggregate observation limits are invalid")
    for name, keys in expected.items():
        row = bounds[name]
        if not isinstance(row, dict) or set(row) != keys or any(type(n) is not int or n < 1 for n in row.values()):
            raise ValueError("aggregate observation limits are invalid")
    if any(row["retained"] > bounds["receipt_explanations"]["cases_per_component"] for row in receipts.values()):
        raise ValueError("aggregate receipt coverage exceeds the capture limit")
    return {"worker_census": validate_worker_census(value["worker_census"]),
            "receipt_explanations": receipts, "read_bounds": bounds,
            "source_read_at": {name: _check_timestamp(source_times[name]).isoformat() for name in SOURCE_CLOCKS}}


def _validate_aggregate(value, *, require_review=False):
    if isinstance(value, dict) and value.get("schema") == LEGACY_SCHEMA:
        value = _upgrade_legacy(value)
    if (not isinstance(value, dict) or type(value.get("schema")) is not int
            or value["schema"] not in (PREVIOUS_SCHEMA, SCHEMA)
            or value.get("kind") != "daily-work-audit-aggregate"):
        raise ValueError("unrecognized aggregate format")
    schema = value["schema"]
    required = {"schema", "kind", "run_id", "window", "captured_at", "scope",
                "provenance", "native", "journals", "components"}
    if schema == SCHEMA:
        required.add("observations")
    if "review" in value:
        required.add("review")
    if set(value) != required or (require_review and "review" not in value):
        raise ValueError("aggregate bundle is incomplete")
    if not isinstance(value["run_id"], str) or not RUN_ID_RE.fullmatch(value["run_id"]):
        raise ValueError("aggregate run identity is invalid")
    window = value["window"]
    if not isinstance(window, dict) or set(window) != {"start", "stop"}:
        raise ValueError("aggregate window is invalid")
    start, stop = _check_timestamp(window["start"]), _check_timestamp(window["stop"])
    if start >= stop or _check_timestamp(value["captured_at"]) < stop:
        raise ValueError("aggregate capture is outside its completed window")
    if value["scope"] != SCOPE:
        raise ValueError("aggregate scope label is invalid")
    provenance = _check_provenance(value["provenance"])
    native = value["native"]
    if not isinstance(native, dict) or set(native) != {"coverage", "calls", "component_calls"}:
        raise ValueError("aggregate native evidence is incomplete")
    has_legacy_global_unknown = "native.turns_with_identified_component_call" in provenance["legacy_unknowns"]
    coverage = _native_coverage(native["coverage"], allow_unknown=has_legacy_global_unknown)
    if has_legacy_global_unknown:
        if coverage.get("turns_with_identified_component_call", "missing") is not None:
            raise ValueError("legacy global native call count must remain unknown")
    elif "turns_with_identified_component_call" not in coverage:
        raise ValueError("aggregate global native call count is missing")
    calls = _native_calls(native["calls"])
    component_calls = native["component_calls"]
    if provenance["legacy_unknowns"] and "native.component_calls" in provenance["legacy_unknowns"]:
        if (not isinstance(component_calls, dict) or set(component_calls) != set(CALL_COMPONENTS)
                or any(not isinstance(component_calls[name], dict)
                       or set(component_calls[name]) != set(COMPONENT_CALL_STATES)
                       or any(component_calls[name][state] is not None for state in COMPONENT_CALL_STATES)
                       for name in CALL_COMPONENTS)):
            raise ValueError("legacy per-component call coverage is invalid")
    else:
        component_calls = _component_call_counts(component_calls, coverage["complete_human_turns"])
        complete = coverage["complete_human_turns"]
        identified_any = coverage.get("turns_with_identified_component_call")
        no_identified = calls.get("no_identified_component_call", 0)
        unresolved = calls.get("unresolved_component_calls", 0)
        if identified_any + no_identified + unresolved != complete:
            raise ValueError("native global call coverage does not partition complete turns")
        for component in CALL_COMPONENTS:
            if calls.get(component, 0) != component_calls[component]["identified"]:
                raise ValueError("native call totals disagree with per-component coverage")

    journal_fields, monitoring_fields, routing_fields = _measurement_fields()
    journals = _check_metric_tree(value["journals"], journal_fields)
    components = value["components"]
    if not isinstance(components, dict) or set(components) != set(COMPONENTS):
        raise ValueError("aggregate component evidence is incomplete")
    checked_components = {}
    for name in COMPONENTS:
        row = components[name]
        if not isinstance(row, dict) or set(row) != {"coverage", "groups"}:
            raise ValueError("aggregate component evidence is invalid")
        allowed = routing_fields if name == "routing" else monitoring_fields
        checked_components[name] = {key: _check_metric_tree(value, allowed)
                                     for key, value in row.items()}
    result = {"schema": schema, "kind": "daily-work-audit-aggregate", "run_id": value["run_id"],
              "window": {"start": window["start"], "stop": window["stop"]},
              "captured_at": _check_timestamp(value["captured_at"]).isoformat(), "scope": SCOPE,
              "provenance": provenance,
              "native": {"coverage": coverage, "calls": calls, "component_calls": component_calls},
              "journals": journals, "components": checked_components}
    if schema == SCHEMA:
        result["observations"] = _check_observations(value["observations"], start, stop)
    if "review" in value:
        result["review"] = _check_review(value["review"])
    return result


def _provenance(context, runtime_selection, routing_selection, bounds):
    return {
        "tool": {"name": "codex-plus-daily-audit", "version": VERSION,
                 "source": _runtime_identity()},
        "selected_components": _selected_components(context),
        "sources": {
            "native": {"label": "selected Codex home native history", "selection_method": "selected_codex_home"},
            "runtime_journals": {"label": "Codex Plus monitoring journals",
                                 "selection_method": runtime_selection},
            "routing_ledgers": {"label": "Codex Plus routing study ledgers",
                                "selection_method": routing_selection},
        },
        "effective_bounds": bounds,
        "sampling": {"algorithm": "HMAC-SHA256 thread/turn rank",
                     "seed_retention": "private_case_index_only",
                     "one_case_per_thread_per_panel": True,
                     "panel_caps": {"ordinary": bounds["native"]["sample_size"],
                                    "supplemental": min(4, bounds["native"]["sample_size"])},
                     "source_selection_fingerprints": "private_case_index_only",
                     "replay_mode": "frozen_aggregate_only"},
        "legacy_unknowns": [],
    }


def collect(directory, context, start, stop, *, samples=8, clock=None,
            runtime_state_root=None, routing_root=None, window_start_text=None,
            window_stop_text=None, _seed=None):
    from .daily_audit_journals import collect_journals
    from .daily_audit_monitoring import RECEIPT_TRACE_MAX_STAGES, audit_monitoring, validate_receipt_traces
    from .daily_audit_routing import audit_routing, audit_workers, worker_census_bounds
    from .daily_audit_metrics import JOURNAL_FIELDS, MONITORING_FIELDS, ROUTING_FIELDS

    now = clock or datetime.now(timezone.utc)

    def observed_at():
        return (clock or datetime.now(timezone.utc)).isoformat()

    if not start < stop <= now.timestamp() or not 1 <= samples <= 20:
        raise ValueError("choose a completed window and a sample size between 1 and 20")
    seed = secrets.token_bytes(32) if _seed is None else _seed
    if not isinstance(seed, bytes) or len(seed) != 32:
        raise ValueError("private replay seed must contain exactly 32 bytes")
    if directory.exists() or directory.is_symlink():
        raise ValueError("choose a new private audit directory")
    if directory.parent.resolve(strict=True) != directory.parent:
        raise ValueError("audit directory parent must exist without symlinks")
    runtime_root, runtime_selection = audit_runtime_root(context, runtime_state_root)
    route_root = routing_ledger_root(context, routing_root)
    route_selection = "explicit" if routing_root is not None else "diagnostics_default"
    bounds = _effective_bounds(samples)
    start_time, stop_time = _utc(start), _utc(stop)
    with native_index(context.home) as database:
        index_signature = database.audit_index_signature
        source_times = {"native_index": observed_at()}
        journals, journal_coverage = collect_journals(
            runtime_root, allowed_threads=lambda thread: native_thread_member(context.home, thread, database=database))
        source_times["runtime_journals"] = observed_at()
        monitoring = audit_monitoring(journals, start_time, stop_time, trace_key=seed, trace_limit=RECEIPT_SAMPLE_LIMIT)
        native = audit_native(context.home, start, stop, seed, sample_size=samples,
                              exclude_turns=monitoring["consumer_turns"], database=database)
        source_times["native_turns"] = observed_at()
        routing = audit_routing(context.home, route_root, start_time, stop_time)
        source_times["routing_ledgers"] = observed_at()
        workers = audit_workers(context.home, start_time, stop_time, database=database,
                                study_turns=routing.get("linked_turns", ()))
        source_times["worker_history"] = observed_at()
    receipts = validate_receipt_traces(monitoring["receipt_traces"])
    receipt_counts = _receipt_explanation_counts(receipts)
    native_coverage = _native_coverage(native["coverage"])
    component_calls = _component_call_counts(native.get("component_calls"),
                                               native_coverage["complete_human_turns"])
    native_calls = _native_calls(native["calls"])
    run_id = secrets.token_hex(12)
    provenance = _provenance(context, runtime_selection, route_selection, bounds)
    baseline = {
        "schema": SCHEMA,
        "kind": "daily-work-audit-aggregate",
        "run_id": run_id,
        "window": {"start": _window_text(window_start_text, start),
                   "stop": _window_text(window_stop_text, stop)},
        "captured_at": now.isoformat(),
        "scope": SCOPE,
        "provenance": provenance,
        "native": {"coverage": native_coverage, "calls": native_calls,
                   "component_calls": component_calls},
        "journals": _safe_metrics(journal_coverage, JOURNAL_FIELDS),
        "components": {name: _project(monitoring[name], MONITORING_FIELDS) for name in ("watches", "peers")},
        "observations": {
            "worker_census": workers, "receipt_explanations": receipt_counts, "source_read_at": source_times,
            "read_bounds": {
                "workers": worker_census_bounds(),
                "receipt_explanations": {"cases_per_component": RECEIPT_SAMPLE_LIMIT,
                                         "stages_per_case": RECEIPT_TRACE_MAX_STAGES},
            },
        },
    }
    baseline["components"]["routing"] = _project(routing, ROUTING_FIELDS)
    source_fingerprints = {
        "native_index": _opaque_fingerprint(seed, {
            "index_files": index_signature,
            "selection": _native_selection(native),
        }),
        "runtime_journals": _opaque_fingerprint(seed, _journal_selection(journals)),
        "routing_ledgers": _opaque_fingerprint(seed, {
            "projection": {"coverage": routing.get("coverage", {}),
                           "groups": routing.get("groups", {}),
                           "linked_turns": sorted(routing.get("linked_turns", ()))},
        }),
    }
    state = {
        "schema": SCHEMA, "run_id": run_id, "home": str(context.home),
        "case_pointers_expire": (now + timedelta(days=30)).isoformat(),
        "cases": native["sample"], "reviews": {},
        "receipt_traces": receipts,
        "sampling": {
            "seed": base64.b64encode(seed).decode("ascii"),
            "effective_bounds": bounds,
            "source_selection_fingerprints": source_fingerprints,
            "fingerprint_scope": {
                "native_index": "accepted index snapshot identity, bounded root selection, and sampled native pointers",
                "runtime_journals": "selected thread/epoch membership and bounded projected rows",
                "routing_ledgers": "bounded aggregate projection and linked turn identities",
            },
            "source_selection_methods": {"runtime_journals": runtime_selection,
                                          "routing_ledgers": route_selection},
        },
    }
    baseline = _validate_aggregate(baseline)
    directory.mkdir(mode=0o700)
    check_private_directory(directory, "audit output")
    atomic_private_json(directory, "baseline.json", baseline, max_bytes=STATE_BOUND)
    atomic_private_json(directory, "case-index.json", state, max_bytes=STATE_BOUND)
    render(directory)
    return baseline


def _read(directory, name):
    check_private_directory(directory, "audit output")
    fd = private_file(directory / name, os.O_RDONLY)
    if os.fstat(fd).st_nlink != 1:
        os.close(fd)
        raise ValueError("private audit files must not be hard-linked")
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(STATE_BOUND + 1)
    if len(raw) > STATE_BOUND:
        raise ValueError("private audit exceeds its read bound")
    data = json.loads(raw)
    if (not isinstance(data, dict) or type(data.get("schema")) is not int
            or data["schema"] not in (LEGACY_SCHEMA, PREVIOUS_SCHEMA, SCHEMA)):
        raise ValueError("unrecognized audit format")
    return data


def _check_run_binding(directory, state, *, baseline=None):
    if state.get("schema") == LEGACY_SCHEMA:
        raise ValueError("legacy case index has no verified run binding; replay its frozen summary")
    baseline = baseline if baseline is not None else _read(directory, "baseline.json")
    run_id = state.get("run_id")
    if (state.get("schema") not in (PREVIOUS_SCHEMA, SCHEMA) or baseline.get("schema") != state["schema"]
            or not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id) or run_id != baseline.get("run_id")):
        raise ValueError("private case index belongs to another audit run")


def _check_review_scope(state, home):
    if state.get("home") != str(home):
        raise ValueError("select the original Codex home for case review")
    expiry = when(state.get("case_pointers_expire"))
    if expiry is None or expiry <= datetime.now(timezone.utc).timestamp():
        raise ValueError("case pointers have expired")


def _check_case(state, key, home):
    _check_review_scope(state, home)
    if key not in state["cases"]:
        raise ValueError("unknown case key")
    return state["cases"][key]


def check_case(directory, key, home, *, outcome=False):
    state = _read(directory, "case-index.json")
    _check_run_binding(directory, state)
    pointer = _check_case(state, key, home)
    if outcome and "intent" not in state["reviews"].get(key, {}):
        raise ValueError("record the intent before opening the outcome")
    return read_case(home, pointer, outcome=outcome)


def label(directory, key, home, phase, labels, *, case_kind=None, verified=False):
    check_private_directory(directory, "audit output")
    if phase not in ("intent", "outcome"):
        raise ValueError("unsupported review phase")
    allowed = INTENTS if phase == "intent" else OUTCOMES
    if set(labels) != set(COMPONENTS) or any(value not in allowed for value in labels.values()):
        raise ValueError("select one supported label for each component")
    if phase == "intent" and case_kind not in INTENT_REVIEW:
        raise ValueError("select the case kind during intent review")
    with private_directory_write(directory, lambda: check_private_directory(directory),
                                 lambda: _read(directory, "case-index.json")) as state:
        _check_run_binding(directory, state)
        pointer = _check_case(state, key, home)
        entry = state["reviews"].setdefault(key, {})
        if phase in entry:
            raise ValueError("a review for this phase already exists")
        if phase == "outcome":
            if "intent" not in entry:
                raise ValueError("record intent before outcome")
            if any(value in ("useful", "friction", "appropriate_nonuse") for value in labels.values()) and not verified:
                raise ValueError("an attributed outcome requires verified evidence beyond a claim in the final")
            uncertain = pointer.get("uncertain_components")
            if uncertain is None:
                uncertain = COMPONENTS if pointer.get("uncertain_calls") else ()
            for component, value in labels.items():
                intent = entry["intent"][component]
                if value == "appropriate_nonuse" and (
                        intent != "eligible" or component in pointer["calls"] or component in uncertain):
                    raise ValueError("appropriate non-use requires an eligible case with supported non-use")
                if value == "useful" and intent != "eligible":
                    raise ValueError("useful requires an eligible case")
                if value == "not_applicable" and intent != "ineligible":
                    raise ValueError("not applicable requires an ineligible case")
            entry["outcomes_verified"] = verified
        entry[phase] = labels
        if phase == "intent":
            entry["kind"] = case_kind
        atomic_private_json(directory, "case-index.json", state, max_bytes=STATE_BOUND)


def review_summary(state):
    result = {}
    for panel in PANELS:
        selected = [key for key, pointer in state["cases"].items() if panel in pointer["panels"]]
        counters = {name: Counter() for name in COMPONENTS}
        cases = Counter(sampled=len(selected))
        for key in selected:
            review = state["reviews"].get(key, {})
            intent = review.get("intent")
            if intent is None:
                cases["intent_unreviewed"] += 1
                continue
            kind = review["kind"]
            cases[kind] += 1
            if kind != "ordinary_work":
                continue
            if "eligible" in intent.values():
                cases["ordinary_with_eligible_component"] += 1
            outcome = review.get("outcome")
            pointer = state["cases"][key]
            uncertain = pointer.get("uncertain_components")
            if uncertain is None:
                uncertain = COMPONENTS if pointer.get("uncertain_calls") else ()
            for component in COMPONENTS:
                values = counters[component]
                values[intent[component]] += 1
                if intent[component] == "eligible":
                    if component in pointer["calls"]:
                        values["eligible_with_identified_call"] += 1
                    elif component in uncertain:
                        values["eligible_action_coverage_unknown"] += 1
                    else:
                        values["eligible_without_identified_call"] += 1
                    values[f"eligible_outcome_{outcome[component] if outcome else 'unreviewed'}"] += 1
                if intent[component] == "ineligible" and outcome and outcome[component] == "friction":
                    values["unneeded_action_friction"] += 1
        result[panel] = {"cases": dict(cases), "components": {key: dict(value) for key, value in counters.items()}}
    return result


def sample_status(state):
    result = {}
    for key, row in state["cases"].items():
        review = state["reviews"].get(key, {})
        result[key] = {"review": [phase for phase in ("intent", "outcome") if phase in review]}
        if "intent" in review:
            result[key].update(panels=row["panels"], calls=row["calls"],
                               uncertain_components=row.get("uncertain_components", []))
    return result


def _read_bytes(directory, name):
    check_private_directory(directory, "audit output")
    fd = private_file(directory / name, os.O_RDONLY)
    if os.fstat(fd).st_nlink != 1:
        os.close(fd)
        raise ValueError("private audit files must not be hard-linked")
    with os.fdopen(fd, "rb") as stream:
        data = stream.read(STATE_BOUND + 1)
    if len(data) > STATE_BOUND:
        raise ValueError("private audit exceeds its read bound")
    return data


def _write_html(directory, html):
    check_private_directory(directory, "audit output")
    payload = html.encode("utf-8")
    if len(payload) > STATE_BOUND:
        raise ValueError("aggregate report exceeds its serialized size bound")
    fd, temp = tempfile.mkstemp(prefix=".audit-", dir=directory)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, directory / "baseline.html")
    finally:
        Path(temp).unlink(missing_ok=True)


def render(directory, *, aggregate_only=False):
    from .daily_audit_report import render_html

    check_private_directory(directory, "audit output")
    with private_directory_write(directory, lambda: check_private_directory(directory), lambda: None):
        if aggregate_only:
            summary = _validate_aggregate(_read(directory, "summary.json"), require_review=True)
        else:
            state = _read(directory, "case-index.json")
            baseline = _read(directory, "baseline.json")
            _check_run_binding(directory, state, baseline=baseline)
            baseline["review"] = review_summary(state)
            summary = _validate_aggregate(baseline, require_review=True)
            atomic_private_json(directory, "summary.json", summary, max_bytes=STATE_BOUND)
        _write_html(directory, render_html(summary))
    return summary


def replay(directory):
    """Rebuild the view from frozen aggregate data; never reopen evidence sources."""
    return render(directory, aggregate_only=True)


def verify(directory):
    """Check an aggregate-only bundle without opening pointers or native state."""
    from .daily_audit_report import render_html

    summary = _validate_aggregate(_read(directory, "summary.json"), require_review=True)
    expected = render_html(summary).encode("utf-8")
    actual = _read_bytes(directory, "baseline.html")
    if not hmac.compare_digest(actual, expected):
        raise ValueError("aggregate report does not match its frozen summary")
    return {"state": "verified", "schema": summary["schema"], "run_id": summary["run_id"]}


def status(directory):
    """Read aggregate evidence without looking up the original environment."""
    from .daily_audit_report import status_view

    raw = _read(directory, "summary.json")
    return status_view(_validate_aggregate(raw, require_review=True), capture_schema=raw["schema"])


def explain(directory, home, key=None):
    """Read typed operational receipts from the original private audit run."""
    from .daily_audit_monitoring import validate_receipt_traces

    baseline = _validate_aggregate(_read(directory, "summary.json"), require_review=True)
    if baseline["schema"] != SCHEMA:
        return {"state": "unavailable", "reason": "capture_has_no_receipt_explanations"}
    try:
        state = _read(directory, "case-index.json")
    except FileNotFoundError:
        return {"state": "unavailable", "reason": "private_case_index_missing"}
    _check_run_binding(directory, state, baseline=baseline)
    _check_review_scope(state, home)
    traces = validate_receipt_traces(state.get("receipt_traces"))
    expected = baseline["observations"]["receipt_explanations"]
    actual = _receipt_explanation_counts(traces)
    if actual != expected:
        raise ValueError("private receipt coverage does not match this audit")
    journal_read_at = baseline["observations"]["source_read_at"]["runtime_journals"]
    if key is None:
        components = {name: {**actual[name], "cases": [
            {field: case[field] for field in ("key", "kind", "cohort", "last_reason")} for case in row["cases"]
        ]} for name, row in traces.items()}
        return {"state": "ready", "journal_read_at": journal_read_at, "components": components}
    for component, row in traces.items():
        for case in row["cases"]:
            if case["key"] == key:
                return {"state": "ready", "journal_read_at": journal_read_at, "component": component, "case": case}
    raise ValueError("unknown receipt explanation key")


def configure_parser(parser):
    """Add only audit-specific arguments and actions to a caller's subparser."""
    parser.add_argument("--runtime-state-root", type=Path,
                        help="Explicit Codex Plus monitoring state root; otherwise use selected MCP configuration")
    commands = parser.add_subparsers(dest="audit_action", required=True)
    commands.add_parser("preflight", help="Check selected evidence paths without opening databases")
    actions = ("collect", "sample", "request", "outcome", "label-intent", "label-outcome",
               "render", "replay", "verify", "status", "explain")
    help_text = {"status": "Read a saved aggregate without opening evidence sources",
                 "explain": "List or inspect private operational receipt explanations"}
    for action in actions:
        child = commands.add_parser(action, **({"help": help_text[action]} if action in help_text else {}))
        child.add_argument("--directory", required=True, type=Path)
        if action in ("request", "outcome", "label-intent", "label-outcome"):
            child.add_argument("case")
        if action == "explain":
            child.add_argument("case", nargs="?", help="Receipt key from this run; omit to list available cases")
        if action in ("status", "explain"):
            child.add_argument("--format", choices=("human", "json"), default="human")
        if action.startswith("label-"):
            for component in COMPONENTS:
                child.add_argument("--" + component, required=True,
                                   choices=INTENTS if action == "label-intent" else OUTCOMES)
        if action == "label-intent":
            child.add_argument("--case-kind", required=True, choices=INTENT_REVIEW)
        if action == "label-outcome":
            child.add_argument("--verified", action="store_true",
                               help="Attest attributable evidence for a reported effect or suitable alternative")
        if action == "collect":
            child.add_argument("--start", required=True)
            child.add_argument("--stop", required=True)
            child.add_argument("--samples", type=int, default=8)
        if action == "render":
            child.add_argument("--aggregate-only", action="store_true",
                               help="Render the frozen summary without reading private case pointers")
    return parser


def run(args, *, routing_root=None):
    action = getattr(args, "audit_action", getattr(args, "action", None))
    try:
        context = resolve() if action in (
            "preflight", "collect", "request", "outcome", "label-intent", "label-outcome", "explain") else None
        if action == "preflight":
            from .context import audit_preflight
            output = audit_preflight(context, getattr(args, "runtime_state_root", None), routing_root)
        elif action == "collect":
            directory = absolute(args.directory)
            start, stop = when(args.start), when(args.stop)
            if start is None or stop is None:
                raise ValueError("use ISO timestamps with explicit offsets")
            collect(directory, context, start, stop, samples=args.samples,
                    runtime_state_root=getattr(args, "runtime_state_root", None),
                    routing_root=routing_root, window_start_text=args.start, window_stop_text=args.stop)
            output = {"report": str(directory / "baseline.html")}
        elif action in ("status", "explain"):
            from .daily_audit_report import explain_text, status_text

            directory = absolute(args.directory)
            if action == "status":
                output, formatter = status(directory), status_text
            else:
                output, formatter = explain(directory, context.home, args.case), explain_text
            if getattr(args, "format", "human") == "human":
                print(formatter(output))
                return 0
        elif action == "sample":
            directory = absolute(args.directory)
            state = _read(directory, "case-index.json")
            _check_run_binding(directory, state)
            output = sample_status(state)
        elif action in ("request", "outcome"):
            directory = absolute(args.directory)
            output = check_case(directory, args.case, context.home, outcome=action == "outcome")
        elif action.startswith("label-"):
            directory = absolute(args.directory)
            label(directory, args.case, context.home, action.split("-", 1)[1],
                  {component: getattr(args, component) for component in COMPONENTS},
                  case_kind=getattr(args, "case_kind", None),
                  verified=getattr(args, "verified", False))
            output = {"recorded": True}
        elif action == "render":
            directory = absolute(args.directory)
            render(directory, aggregate_only=getattr(args, "aggregate_only", False))
            output = {"report": str(directory / "baseline.html")}
        elif action == "replay":
            directory = absolute(args.directory)
            replay(directory)
            output = {"report": str(directory / "baseline.html"), "source_reacquired": False}
        elif action == "verify":
            directory = absolute(args.directory)
            output = verify(directory)
        else:
            raise ValueError("unknown daily audit action")
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error, RecursionError) as error:
        print(f"Daily audit failed: {type(error).__name__}", file=sys.stderr)
        return 1


def main(argv=None):
    cli = argparse.ArgumentParser(prog="codex-plus-daily-audit",
                                  description="Private daily work evidence (read-only runtime sources)")
    configure_parser(cli)
    args = cli.parse_args(argv)
    return run(args)
