"""Private, read-only routing-study aggregates for a bounded daily audit.

The study projection consumes only already-recorded Ledger and AstraStudy
metadata. It deliberately does not open the live native index: callers that
need native ancestry or usage must supply a frozen native-index view in a
separate projection. Astra notes are counted by metadata only; their text is
never interpreted as evidence of review or acceptance.
"""
from __future__ import annotations

from contextlib import ExitStack, closing, contextmanager
from collections import Counter
from datetime import datetime, timezone
import fcntl
import math
import os
import re
from pathlib import Path
import sqlite3
import tempfile
from typing import Any

from .daily_audit_native import (_ChangingIndex, _copy_index, _file_signature, _header, _index_context,
                                 _index_files, _read_records,
                                 _stat_identity, native_id, open_source, when)
from .diagnostic_source import identity
from .report_history import decode
from .diagnostics import AstraStudy, Ledger, OUTCOMES


GROUP_NAMES = ("sol_single_policy", "astra_arm_A", "astra_arm_B")

COVERAGE_LABELS = (
    "sol_study_present",
    "sol_study_missing",
    "sol_study_unreadable",
    "sol_foreign_home_rejected",
    "sol_read_budget_exhausted",
    "astra_study_present",
    "astra_study_missing",
    "astra_study_unreadable",
    "astra_foreign_home_rejected",
    "astra_read_budget_exhausted",
    "window_membership_known",
    "window_membership_unknown",
    "units_in_window",
    "study_metadata_only",
    "native_revalidation_absent",
    "native_usage_revalidation_absent",
    "free_text_notes_parsed",
    "acceptance_inferred_from_completion_or_tokens",
    "complete_routing_coverage_claimed",
)

GROUP_METRICS = (
    "units_in_window",
    "initiating_turn_identities_recorded",
    "initiating_turn_identities_missing_or_invalid",
    "assignment_fields_not_recorded",
    "assignments_recorded",
    "assignments_route_primary",
    "assignments_route_luna",
    "assignments_route_other",
    "assignments_route_unknown",
    "assignments_status_returned",
    "assignments_status_failed_or_blocked",
    "assignments_status_cancelled",
    "assignments_status_unresolved",
    "assignments_status_unknown",
    "assignments_recorded_time_unknown",
    "assignments_recorded_after_cutoff",
    "first_result_accepted",
    "first_result_correction",
    "first_result_rejected",
    "first_result_unknown",
    "first_result_missing",
    "first_result_review_outstanding",
    "final_outcome_accepted_first_review",
    "final_outcome_minor_correction",
    "final_outcome_substantial_repair",
    "final_outcome_primary_takeover",
    "final_outcome_unresolved",
    "final_outcome_cancelled",
    "final_outcome_missing",
    "final_outcome_pending_after_cutoff",
    "final_outcome_time_unknown",
    "final_outcome_after_study_cutoff",
    "final_outcome_unknown",
    "children_reviewed_attested",
    "children_review_outstanding",
    "user_intervention_none",
    "user_intervention_clarification",
    "user_intervention_correction",
    "user_intervention_rescue",
    "user_intervention_unknown",
    "final_notes_recorded",
    "final_notes_missing",
    "final_notes_pending_after_cutoff",
    "final_notes_time_unknown",
    "final_acceptance_unclassified",
    "takeover_unknown",
    "astra_user_intervention_unknown",
    "native_revalidation_absent",
    "native_usage_revalidation_absent",
)

_OUTCOME_LABELS = {
    "accepted_first_review": "final_outcome_accepted_first_review",
    "minor_correction": "final_outcome_minor_correction",
    "substantial_repair": "final_outcome_substantial_repair",
    "primary_takeover": "final_outcome_primary_takeover",
    "unresolved": "final_outcome_unresolved",
    "cancelled": "final_outcome_cancelled",
}
_FIRST_RESULT_LABELS = {
    "accepted": "first_result_accepted",
    "correction": "first_result_correction",
    "rejected": "first_result_rejected",
    "unknown": "first_result_unknown",
}
_STATUS_FAILED = {"execution_failed", "controls_missing", "spawn_rejected"}
_INTERVENTION_LABELS = {
    "none": "user_intervention_none",
    "clarification": "user_intervention_clarification",
    "correction": "user_intervention_correction",
    "rescue": "user_intervention_rescue",
    "unknown": "user_intervention_unknown",
}


def _empty_counts(labels: tuple[str, ...]) -> dict[str, int]:
    return {label: 0 for label in labels}


def _aware_utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("audit window bounds must be timezone-aware datetimes")
    return value.astimezone(timezone.utc)


def _recorded_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _inside(value: datetime, start: datetime, stop: datetime) -> bool:
    return start <= value < stop


def _identity_pair(thread: Any, turn: Any) -> tuple[str, str] | None:
    try:
        return identity(thread), identity(turn)
    except (TypeError, ValueError):
        return None


def _is_home_mismatch(error: BaseException) -> bool:
    # Error messages are inspected only to classify the failure. They are
    # never returned or logged because they may carry local state details.
    message = str(error).lower()
    return "environment mismatch" in message or "native home mismatch" in message


def _read_study(reader: Any, *, prefix: str, coverage: dict[str, int]) -> dict[str, Any] | None:
    try:
        study = reader.read()
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
        if _is_home_mismatch(error):
            coverage[f"{prefix}_foreign_home_rejected"] += 1
        elif "size bound" in str(error).lower():
            coverage[f"{prefix}_read_budget_exhausted"] += 1
        else:
            coverage[f"{prefix}_study_unreadable"] += 1
        return None
    if study is None:
        coverage[f"{prefix}_study_missing"] += 1
        return None
    coverage[f"{prefix}_study_present"] += 1
    return study


def _record_sol_outcome(episode: dict[str, Any], counts: dict[str, int],
                        unit_start: datetime, stop: datetime) -> None:
    outcome = episode.get("outcome")
    if outcome is None:
        counts["final_outcome_missing"] += 1
        counts["children_review_outstanding"] += 1
        counts["user_intervention_unknown"] += 1
        return
    if not isinstance(outcome, dict):
        counts["final_outcome_unknown"] += 1
        counts["user_intervention_unknown"] += 1
        return
    recorded_at = _recorded_time(outcome.get("recorded_at"))
    if recorded_at is None:
        counts["final_outcome_time_unknown"] += 1
        counts["final_outcome_missing"] += 1
        counts["children_review_outstanding"] += 1
        counts["user_intervention_unknown"] += 1
        return
    if recorded_at >= stop:
        counts["final_outcome_pending_after_cutoff"] += 1
        counts["final_outcome_missing"] += 1
        counts["children_review_outstanding"] += 1
        counts["user_intervention_unknown"] += 1
        return
    if recorded_at < unit_start:
        counts["final_outcome_unknown"] += 1
        counts["user_intervention_unknown"] += 1
        return
    result = outcome.get("result")
    label = _OUTCOME_LABELS.get(result) if isinstance(result, str) else None
    if label is None or result not in OUTCOMES:
        counts["final_outcome_unknown"] += 1
    else:
        counts[label] += 1
        if result == "unresolved":
            counts["final_outcome_unknown"] += 1
    if outcome.get("children_reviewed_attested") is True:
        counts["children_reviewed_attested"] += 1
    else:
        counts["children_review_outstanding"] += 1
    raw_intervention = outcome.get("user_intervention")
    intervention = (_INTERVENTION_LABELS.get(raw_intervention)
                    if isinstance(raw_intervention, str) else None)
    counts[intervention or "user_intervention_unknown"] += 1
    if outcome.get("after_observation_cutoff") is True:
        counts["final_outcome_after_study_cutoff"] += 1


def _record_sol_assignments(episode: dict[str, Any], counts: dict[str, int],
                            unit_start: datetime, stop: datetime) -> None:
    assignments = episode.get("assignments")
    if not isinstance(assignments, list):
        counts["assignments_status_unknown"] += 1
        counts["first_result_review_outstanding"] += 1
        return
    for assignment in assignments:
        if not isinstance(assignment, dict):
            counts["assignments_status_unknown"] += 1
            counts["first_result_missing"] += 1
            counts["first_result_review_outstanding"] += 1
            continue
        recorded_at = _recorded_time(assignment.get("recorded_at"))
        if recorded_at is None:
            counts["assignments_status_unknown"] += 1
            counts["assignments_recorded_time_unknown"] += 1
            counts["first_result_review_outstanding"] += 1
            continue
        if recorded_at >= stop:
            counts["assignments_status_unknown"] += 1
            counts["assignments_recorded_after_cutoff"] += 1
            counts["first_result_review_outstanding"] += 1
            continue
        if recorded_at < unit_start:
            counts["assignments_status_unknown"] += 1
            counts["assignments_recorded_time_unknown"] += 1
            counts["first_result_review_outstanding"] += 1
            continue

        counts["assignments_recorded"] += 1
        route = assignment.get("route")
        route_label = ({
            "primary": "assignments_route_primary",
            "luna": "assignments_route_luna",
            "other": "assignments_route_other",
        }.get(route, "assignments_route_unknown") if isinstance(route, str)
            else "assignments_route_unknown")
        counts[route_label] += 1

        status = assignment.get("status")
        if status == "returned":
            counts["assignments_status_returned"] += 1
        elif status == "cancelled":
            counts["assignments_status_cancelled"] += 1
        elif isinstance(status, str) and status in _STATUS_FAILED:
            counts["assignments_status_failed_or_blocked"] += 1
        elif status == "unresolved":
            counts["assignments_status_unresolved"] += 1
        else:
            counts["assignments_status_unknown"] += 1

        first_result = assignment.get("first_result")
        result_label = (_FIRST_RESULT_LABELS.get(first_result)
                        if isinstance(first_result, str) else None)
        if result_label is None:
            counts["first_result_missing"] += 1
            counts["first_result_review_outstanding"] += 1
        else:
            counts[result_label] += 1
            if first_result == "unknown":
                counts["first_result_review_outstanding"] += 1


def _record_astra_context(context: dict[str, Any], counts: dict[str, int],
                          unit_start: datetime, stop: datetime) -> None:
    notes = context.get("notes")
    final_notes: list[dict[str, Any]] = []
    if isinstance(notes, list):
        final_notes = [note for note in notes if isinstance(note, dict) and note.get("final") is True]
    final_recorded_by_cutoff = False
    pending_after_cutoff = False
    for note in final_notes:
        recorded_at = _recorded_time(note.get("recorded_at"))
        if recorded_at is None:
            counts["final_notes_time_unknown"] += 1
            continue
        if recorded_at >= stop:
            pending_after_cutoff = True
        if unit_start <= recorded_at < stop:
            final_recorded_by_cutoff = True
            break
    if final_recorded_by_cutoff:
        counts["final_notes_recorded"] += 1
    else:
        counts["final_notes_missing"] += 1
        if pending_after_cutoff:
            counts["final_notes_pending_after_cutoff"] += 1

    # The note text is intentionally not interpreted. A recorded final note
    # can describe acceptance, rejection, or unresolved work.
    counts["final_acceptance_unclassified"] += 1
    counts["takeover_unknown"] += 1
    counts["astra_user_intervention_unknown"] += 1
    counts["first_result_review_outstanding"] += 1
    counts["assignment_fields_not_recorded"] += 1


def audit_routing(home: Path, state_root: Path, start: datetime, stop: datetime) -> dict[str, Any]:
    """Return static routing-study counts for the half-open UTC window.

    Window membership uses the Sol ledger's recorded native start timestamp and
    the Astra study's recorded assignment timestamp. The exact initiating
    primary identities are returned only as an in-memory set for joining with
    the caller's separately frozen native audit. This function performs no
    native-index access, study mutation, enrollment, or native action.
    """
    window_start = _aware_utc(start)
    window_stop = _aware_utc(stop)
    if window_start >= window_stop:
        raise ValueError("audit window start must precede stop")

    coverage = _empty_counts(COVERAGE_LABELS)
    groups = {name: _empty_counts(GROUP_METRICS) for name in GROUP_NAMES}
    linked_turns: set[tuple[str, str]] = set()

    # These constants communicate the evidence boundary to the integrating
    # auditor; native ancestry and usage are joined from its frozen snapshot.
    coverage["native_revalidation_absent"] = 1
    coverage["native_usage_revalidation_absent"] = 1
    coverage["study_metadata_only"] = 1
    coverage["free_text_notes_parsed"] = 0
    coverage["acceptance_inferred_from_completion_or_tokens"] = 0
    coverage["complete_routing_coverage_claimed"] = 0

    diagnostics_root = Path(state_root)
    sol_reader = Ledger(diagnostics_root, Path(home))
    sol_study = _read_study(sol_reader, prefix="sol", coverage=coverage)
    if sol_study is not None:
        episodes = sol_study.get("episodes")
        if isinstance(episodes, dict):
            counts = groups["sol_single_policy"]
            for episode in episodes.values():
                if not isinstance(episode, dict):
                    coverage["window_membership_unknown"] += 1
                    continue
                if not _inside_window_record(episode.get("native_start_time"), window_start, window_stop,
                                             coverage):
                    continue
                unit_start = _recorded_time(episode.get("native_start_time"))
                assert unit_start is not None
                counts["units_in_window"] += 1
                coverage["units_in_window"] += 1
                pair = _identity_pair(episode.get("thread_id"), episode.get("start_turn"))
                if pair is not None:
                    linked_turns.add(pair)
                    counts["initiating_turn_identities_recorded"] += 1
                else:
                    counts["initiating_turn_identities_missing_or_invalid"] += 1
                _record_sol_assignments(episode, counts, unit_start, window_stop)
                _record_sol_outcome(episode, counts, unit_start, window_stop)
                counts["native_revalidation_absent"] += 1
                counts["native_usage_revalidation_absent"] += 1
        else:
            coverage["sol_study_unreadable"] += 1

    astra_reader = AstraStudy(diagnostics_root, Path(home))
    astra_study = _read_study(astra_reader, prefix="astra", coverage=coverage)
    if astra_study is not None:
        contexts = astra_study.get("contexts")
        if isinstance(contexts, dict):
            for context in contexts.values():
                if not isinstance(context, dict):
                    coverage["window_membership_unknown"] += 1
                    continue
                parsed = _recorded_time(context.get("assigned_at"))
                if parsed is None:
                    coverage["window_membership_unknown"] += 1
                    continue
                coverage["window_membership_known"] += 1
                if not _inside(parsed, window_start, window_stop):
                    continue
                arm = context.get("arm")
                group_name = ({"A": "astra_arm_A", "B": "astra_arm_B"}.get(arm)
                              if isinstance(arm, str) else None)
                if group_name is None:
                    coverage["window_membership_unknown"] += 1
                    continue
                counts = groups[group_name]
                counts["units_in_window"] += 1
                coverage["units_in_window"] += 1
                pair = _identity_pair(context.get("thread_id"), context.get("initiating_turn"))
                if pair is not None:
                    linked_turns.add(pair)
                    counts["initiating_turn_identities_recorded"] += 1
                else:
                    counts["initiating_turn_identities_missing_or_invalid"] += 1
                _record_astra_context(context, counts, parsed, window_stop)
                counts["native_revalidation_absent"] += 1
                counts["native_usage_revalidation_absent"] += 1
        else:
            coverage["astra_study_unreadable"] += 1

    return {"coverage": coverage, "groups": groups, "linked_turns": linked_turns}


def _inside_window_record(value: Any, start: datetime, stop: datetime,
                          coverage: dict[str, int]) -> bool:
    parsed = _recorded_time(value)
    if parsed is None:
        coverage["window_membership_unknown"] += 1
        return False
    coverage["window_membership_known"] += 1
    if _inside(parsed, start, stop):
        return True
    return False


# Independent of the private studies. Limits apply to a whole census unless
# a name explicitly identifies a per-child or per-item limit.
MAX_CHILDREN_PER_COHORT = 256
MAX_CHILD_TURNS = 64
MAX_WORKER_TURNS = 2048
MAX_FINAL_BYTES = 256 * 1024
MAX_FINAL_TOTAL_BYTES = 16 * 1024 * 1024
MAX_CHILD_ROLLOUT_BYTES = 8 * 1024 * 1024
MAX_WORKER_ROLLOUT_BYTES = 64 * 1024 * 1024
MAX_HISTORY_SNAPSHOT_MAIN_BYTES = 16 * 1024 ** 3
MAX_HISTORY_WAL_BYTES = 64 * 1024 * 1024
MAX_HISTORY_COPY_BYTES = 64 * 1024 * 1024
MAX_HISTORY_SNAPSHOT_ATTEMPTS = 3
MAX_HISTORY_VM_STEPS = 5_000_000


def worker_census_bounds():
    return {
        "children_per_cohort": MAX_CHILDREN_PER_COHORT, "turns_per_child": MAX_CHILD_TURNS,
        "turns_total": MAX_WORKER_TURNS, "final_item_bytes": MAX_FINAL_BYTES,
        "final_total_bytes": MAX_FINAL_TOTAL_BYTES, "child_rollout_bytes": MAX_CHILD_ROLLOUT_BYTES,
        "rollout_total_bytes": MAX_WORKER_ROLLOUT_BYTES, "history_snapshot_main_bytes": MAX_HISTORY_SNAPSHOT_MAIN_BYTES,
        "history_wal_bytes": MAX_HISTORY_WAL_BYTES,
        "history_copy_bytes": MAX_HISTORY_COPY_BYTES, "history_snapshot_attempts": MAX_HISTORY_SNAPSHOT_ATTEMPTS,
        "history_sqlite_vm_steps": MAX_HISTORY_VM_STEPS,
    }



MODEL_COUNTS = ("luna_max", "astra_xhigh", "sol_xhigh", "terra_xhigh",
                "other_model_effort", "unknown_model_effort")
# Installed/current and retained worker models. Keep arbitrary native text out
# of the export while retaining version changes within supported families.
CONCRETE_MODELS = frozenset({
    "gpt-5.6-luna", "gpt-5.6-terra", "gpt-6-luna", "gpt-6-astra", "gpt-6-sol",
    "gpt-6.1-sol", "gpt-6.1-terra", "gpt-6.2-sol", "gpt-6.2-astra",
})
CONCRETE_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"})
WORKER_METRICS = (
    "children_observed", "children_with_completed_final", "review_unknown",
    "turns_started", "turns_with_exact_parent_link", "turns_with_study_parent_link",
    "turns_without_exact_parent_link", "turns_completed", "turns_completed_final", "turns_failed_or_interrupted",
    "turns_unsettled_or_unknown", *MODEL_COUNTS, "response_model_observed", "executed_context_only",
)
WORKER_COVERAGE = (
    "index_schema_unavailable", "fresh_candidates_truncated", "carry_in_candidates_truncated",
    "unverified_lineage", "imprecise_window_boundary", "history_missing", "history_unavailable",
    "history_schema_unsupported", "history_snapshot_unavailable", "history_ready",
    "history_snapshot_immutable", "history_snapshot_reflink", "history_snapshot_bounded_copy", "child_turns_truncated", "turn_budget_reached",
    "children_without_observed_turn", "invalid_turn_rows", "history_query_gaps", "parent_turn_column_unavailable",
    "final_item_gaps", "final_identity_conflicts", "final_payload_bound", "final_payload_bytes", "rollout_source_gaps",
    "projection_freshness_unavailable", "projection_turns_quarantined", "projection_terminals_quarantined",
    "rollout_byte_bound", "rollout_bytes",
)


def _empty_worker_census():
    return {"coverage": _empty_counts(WORKER_COVERAGE),
            **{name: {**_empty_counts(WORKER_METRICS), "concrete_model_effort": {}}
               for name in ("fresh_children", "carry_in_children")}}


def validate_worker_census(value):
    """Validate the exact public integer-only projection before display or replay."""
    shape = _empty_worker_census()
    if not isinstance(value, dict) or value.keys() != shape.keys():
        raise ValueError("invalid worker census")
    for group, fields in shape.items():
        counts = value[group]
        if (not isinstance(counts, dict) or counts.keys() != fields.keys()
                or any(type(n) is not int or not 0 <= n < (1 << 63)
                       for key, n in counts.items() if key != "concrete_model_effort")):
            raise ValueError("invalid worker census counts")
        if group == "coverage":
            source_states = ("history_missing", "history_unavailable", "history_snapshot_unavailable",
                             "history_schema_unsupported", "history_ready")
            if (sum(counts[k] for k in source_states) > 1
                    or sum(counts[k] for k in ("history_snapshot_reflink", "history_snapshot_immutable",
                                               "history_snapshot_bounded_copy")) > 1
                    or any(counts[k] > 1 for k in ("index_schema_unavailable", "turn_budget_reached", "parent_turn_column_unavailable",
                                                     "projection_freshness_unavailable",
                                                     "fresh_candidates_truncated", "carry_in_candidates_truncated"))
                    or counts["rollout_bytes"] > MAX_WORKER_ROLLOUT_BYTES
                    or counts["final_payload_bytes"] > MAX_FINAL_TOTAL_BYTES):
                raise ValueError("inconsistent worker census coverage")
            continue
        histogram = counts["concrete_model_effort"]
        if not isinstance(histogram, dict) or histogram.keys() - (CONCRETE_MODELS | {"other_model"}):
            raise ValueError("invalid concrete worker model")
        observed = 0
        for efforts in histogram.values():
            if (not isinstance(efforts, dict) or not efforts
                    or efforts.keys() - (CONCRETE_EFFORTS | {"other_effort"})
                    or any(type(n) is not int or not 0 < n <= MAX_WORKER_TURNS for n in efforts.values())):
                raise ValueError("invalid concrete worker effort")
            observed += sum(efforts.values())
        final = counts["turns_completed_final"]
        if (counts["children_observed"] > MAX_CHILDREN_PER_COHORT or counts["turns_started"] > MAX_WORKER_TURNS
                or final != observed + counts["unknown_model_effort"]
                or (not value["coverage"]["history_ready"] and counts["turns_started"])
                or (value["coverage"]["index_schema_unavailable"] and counts["children_observed"])
                or counts["children_with_completed_final"] > min(counts["children_observed"], final)
                or counts["children_observed"] != counts["review_unknown"]
                or counts["turns_started"] != counts["turns_with_exact_parent_link"] + counts["turns_without_exact_parent_link"]
                or counts["turns_with_study_parent_link"] > counts["turns_with_exact_parent_link"]
                or (value["coverage"]["parent_turn_column_unavailable"] and counts["turns_with_exact_parent_link"])
                or counts["turns_started"] != (counts["turns_completed"] + counts["turns_failed_or_interrupted"]
                                               + counts["turns_unsettled_or_unknown"])
                or final > counts["turns_completed"] or final != sum(counts[key] for key in MODEL_COUNTS)
                or final != (counts["response_model_observed"] + counts["executed_context_only"]
                             + counts["unknown_model_effort"])):
            raise ValueError("inconsistent worker census counts")
    return value


def _direct_candidates(db, home, start, stop, coverage):
    # Membership comes from a direct edge, independent child source metadata,
    # and a root with the same checked header as the daily opportunity audit.
    roots = {}
    selected = []
    info = db.execute("PRAGMA table_info(threads)").fetchall()
    columns = {row[1] for row in info}
    required = {"id", "rollout_path", "source", "thread_source", "originator", "created_at",
                "updated_at", "attached_thread_parent_id"}
    edge = {row[1] for row in db.execute("PRAGMA table_info(thread_spawn_edges)")}
    if (required - columns or {"parent_thread_id", "child_thread_id"} - edge
            or [row[1] for row in info if row[5]] != ["id"]):
        coverage["index_schema_unavailable"] = 1
        return selected
    has_ms = "created_at_ms" in columns
    time_ms = "coalesce(c.created_at_ms, c.created_at * 1000)" if has_ms else "(c.created_at * 1000)"
    precision = "CASE WHEN c.created_at_ms IS NULL THEN 1000 ELSE 1 END" if has_ms else "1000"
    for fresh, predicate, truncation in (
        (True, f"{time_ms} >= ? AND {time_ms} < ?", "fresh_candidates_truncated"),
        (False, f"{time_ms} < ? AND c.updated_at >= ?", "carry_in_candidates_truncated"),
    ):
        params = (math.floor(start * 1000), math.ceil(stop * 1000)) if fresh else (
            math.floor(start * 1000), math.floor(start))
        query = f"""
            SELECT DISTINCT c.id, p.id, {time_ms} AS birth, {precision},
                CASE WHEN length(c.source) <= 16384 THEN c.source END,
                CASE WHEN length(c.rollout_path) <= 4096 THEN c.rollout_path END,
                CASE WHEN length(p.rollout_path) <= 4096 THEN p.rollout_path END,
                (coalesce(c.attached_thread_parent_id,'') IN ('', p.id)
                 AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges b
                                 WHERE b.child_thread_id=c.id AND b.parent_thread_id != p.id))
            FROM threads c JOIN thread_spawn_edges e ON e.child_thread_id=c.id
            JOIN threads p ON p.id=e.parent_thread_id
            WHERE {predicate} AND c.thread_source='subagent'
              AND p.originator='codex-tui' AND p.source IN ('cli','vscode')
              AND coalesce(p.thread_source,'user')='user'
              AND coalesce(p.attached_thread_parent_id,'')=''
              AND NOT EXISTS (SELECT 1 FROM thread_spawn_edges a WHERE a.child_thread_id=p.id)
            ORDER BY birth DESC, c.id LIMIT ?
        """
        try:
            rows = db.execute(query, (*params, MAX_CHILDREN_PER_COHORT + 1)).fetchall()
        except sqlite3.Error:
            coverage[truncation] = 1
            continue
        coverage[truncation] = int(len(rows) > MAX_CHILDREN_PER_COHORT)
        for child, parent, created_ms, resolution, raw, path, root_path, consistent in rows[:MAX_CHILDREN_PER_COHORT]:
            if (type(created_ms) is not int
                    or (fresh and (created_ms < start * 1000 or created_ms + resolution > stop * 1000))
                    or (not fresh and created_ms + resolution > start * 1000)):
                coverage["imprecise_window_boundary"] += 1
                continue
            try:
                if not native_id(child) or not native_id(parent) or not consistent:
                    raise ValueError("unverified direct edge")
                spawn = decode(raw)["subagent"]["thread_spawn"]
                if spawn["parent_thread_id"] != parent or type(spawn["depth"]) is not int or spawn["depth"] != 1:
                    raise ValueError("unverified spawn metadata")
                if parent not in roots:
                    roots[parent] = None
                    with open_source(home, root_path, parent) as (stream, info):
                        _header(stream, parent)
                        roots[parent] = info.st_size
                if roots[parent] is None:
                    raise ValueError("unverified root")
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                coverage["unverified_lineage"] += 1
                continue
            selected.append((fresh, child, parent, created_ms, path, roots[parent]))
    return selected


_HISTORY_COLUMNS = {
    "thread_turns": (("thread_id", "turn_id"), {
        "thread_id": "TEXT", "turn_id": "TEXT", "status": "TEXT", "started_at": "INTEGER",
        "completed_at": "INTEGER", "final_agent_item_id": "TEXT", "error_json": "TEXT",
    }),
    "thread_items": (("thread_id", "turn_id", "item_id"), {
        "thread_id": "TEXT", "turn_id": "TEXT", "item_id": "TEXT", "item_type": "TEXT",
        "created_at_ms": "INTEGER", "started_at_ms": "INTEGER", "completed_at_ms": "INTEGER",
        "item_json": "TEXT",
    }),
}


def _worker_history_schema(db):
    for name, (required_key, required_columns) in _HISTORY_COLUMNS.items():
        if db.execute("SELECT type FROM sqlite_schema WHERE name=?", (name,)).fetchone() != ("table",):
            return False
        columns = db.execute(f"PRAGMA table_info({name})").fetchall()
        key = tuple(c[1] for c in sorted(columns, key=lambda c: c[5]) if c[5])
        types = {c[1]: c[2].upper() for c in columns}
        if key != required_key or any(types.get(k) != v for k, v in required_columns.items()):
            return False
    return True


_TURN_POSITIONS = ("rollout_ordinal", "rollout_byte_offset", "rollout_end_ordinal", "rollout_end_byte_offset")


def _projection_mode(db, turn_columns):
    table = "thread_history_projection_state"
    if db.execute("SELECT type FROM sqlite_schema WHERE name=?", (table,)).fetchone() != ("table",):
        return None
    schema = db.execute("PRAGMA table_info(thread_history_projection_state)").fetchall()
    types = {r[1]: r[2].upper() for r in schema}
    if ([r[1] for r in schema if r[5]] != ["thread_id"] or types.get("thread_id") != "TEXT"
            or any(types.get(k) != "INTEGER" for k in ("next_rollout_ordinal", "next_rollout_byte_offset"))):
        return None
    return "ranged" if all(turn_columns.get(k) == "INTEGER" for k in _TURN_POSITIONS) else "watermark_only"


class _HistorySnapshotUnavailable(ValueError):
    pass


def _history_scratch(path, device):
    temporary = Path(tempfile.gettempdir())
    # The profile and general temporary directory may be different mounts.
    for base in dict.fromkeys((temporary, Path.home() / ".local" / "state", path.parent.parent)):
        try:
            if not base.is_relative_to(path.parent) and base.stat().st_dev == device:
                return tempfile.TemporaryDirectory(prefix="codex-plus-history-", dir=base)
        except OSError:
            continue
    return tempfile.TemporaryDirectory(prefix="codex-plus-history-", dir=temporary)


def _snapshot_main(path, scratch, before):
    # FICLONE is a Linux file-descriptor ioctl. Python before 3.12 does not
    # expose its constant. Copying the already bounded WAL is separate.
    source = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(source, "rb") as original:
        if _stat_identity(os.fstat(source)) != before:
            raise _ChangingIndex("history changed while opening")
        target = scratch / path.name
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as copy:
            try:
                fcntl.ioctl(copy.fileno(), getattr(fcntl, "FICLONE", 0x40049409), original.fileno())
                return "history_snapshot_reflink"
            except OSError as error:
                if before[2] > MAX_HISTORY_COPY_BYTES:
                    raise _HistorySnapshotUnavailable("history exceeds bounded copy") from error
        target.unlink()
    _copy_index(path, scratch, {"": before, "-wal": None})
    return "history_snapshot_bounded_copy"


@contextmanager
def _history_source(path, coverage):
    for _ in range(MAX_HISTORY_SNAPSHOT_ATTEMPTS):
        before = _index_files(path)
        if before["-journal"] or bool(before["-shm"]) != bool(before["-wal"]):
            continue
        if before["-wal"] is None:
            coverage["history_snapshot_immutable"] = 1
            yield path.as_uri() + "?mode=ro&immutable=1", before[""]
            return
        if before[""][2] > MAX_HISTORY_SNAPSHOT_MAIN_BYTES:
            raise _HistorySnapshotUnavailable("history database exceeds logical snapshot limit")
        if before["-wal"][2] > MAX_HISTORY_WAL_BYTES:
            raise _HistorySnapshotUnavailable("history WAL exceeds snapshot limit")
        with _history_scratch(path, before[""][0]) as name:
            scratch = Path(name)
            try:
                method = _snapshot_main(path, scratch, before[""])
                _copy_index(path, scratch, {"": None, "-wal": before["-wal"]})
                after = _index_files(path)
                if any(after[k] != before[k] for k in ("", "-wal", "-journal")):
                    continue
            except (_ChangingIndex, FileNotFoundError):
                continue
            # SQLite can create shared-memory read marks only in this
            # disposable copy. Native DB, WAL and SHM never enter its VFS.
            coverage[method] = 1
            yield (scratch / path.name).as_uri() + "?mode=ro", None
            return
    raise _HistorySnapshotUnavailable("stable history snapshot unavailable")


@contextmanager
def _worker_history(home, coverage):
    path = home / "thread_history_1.sqlite"
    with ExitStack() as stack:
        db = mode = None
        try:
            uri, before = stack.enter_context(_history_source(path, coverage))
            candidate = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=0.25)))
            candidate.execute("PRAGMA query_only=ON")
            candidate.execute("PRAGMA trusted_schema=OFF")
            candidate.execute("PRAGMA temp_store=MEMORY")
            candidate.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 4 * 1024 * 1024)
            steps = MAX_HISTORY_VM_STEPS // 1000

            def progress():
                nonlocal steps
                steps -= 1
                return steps <= 0

            candidate.set_progress_handler(progress, 1000)
            candidate.execute("BEGIN")
            if _worker_history_schema(candidate):
                columns = {row[1]: row[2].upper() for row in candidate.execute("PRAGMA table_info(thread_turns)")}
                coverage["parent_turn_column_unavailable"] = int(columns.get("root_turn_id") != "TEXT")
                mode = _projection_mode(candidate, columns)
                coverage["projection_freshness_unavailable"] = int(mode != "ranged")
                db = candidate
                coverage["history_ready"] = 1
            else:
                coverage["history_schema_unsupported"] = 1
        except FileNotFoundError:
            coverage["history_missing"] = 1
        except _HistorySnapshotUnavailable:
            coverage["history_snapshot_unavailable"] = 1
        except (OSError, ValueError, sqlite3.Error):
            coverage["history_unavailable"] = 1
        yield db, mode
        if db is not None and before is not None and (
                _file_signature(path) != before
                or any(Path(str(path) + s).exists() for s in ("-wal", "-shm", "-journal"))):
            raise ValueError("history changed during lock-free read")


def _completed_final(db, child, turn, item_id, first_ms, end, coverage):
    if not isinstance(item_id, str) or not 0 < len(item_id) <= 256:
        return False
    row = db.execute("""
        SELECT item_type, created_at_ms, started_at_ms, completed_at_ms,
               typeof(item_json), length(CAST(item_json AS BLOB))
        FROM thread_items WHERE thread_id=? AND turn_id=? AND item_id=?
    """, (child, turn, item_id)).fetchone()
    if not row:
        return False
    kind, creation, started, finished, storage, size = row
    if (kind != "agentMessage" or storage != "text" or type(size) is not int
            or any(type(t) is not int for t in (creation, started, finished))
            or not first_ms <= creation <= started <= finished < (end + 1) * 1000):
        return False
    if size > min(MAX_FINAL_BYTES, MAX_FINAL_TOTAL_BYTES - coverage["final_payload_bytes"]):
        coverage["final_payload_bound"] += 1
        return False
    # The bounded point lookup shares the transaction that checked the size.
    coverage["final_payload_bytes"] += size
    raw, = db.execute("SELECT item_json FROM thread_items WHERE thread_id=? AND turn_id=? AND item_id=?",
                      (child, turn, item_id)).fetchone()
    item = decode(raw)
    # Only ownership metadata describes the final itself. Citations and text
    # may refer to any other thread and never participate in this check.
    metadata = item.get("meta")
    containers = [item]
    if isinstance(metadata, dict):
        containers.append(metadata)
    for container in tuple(containers):
        passthrough = container.get("internal_chat_message_metadata_passthrough")
        if isinstance(passthrough, dict):
            containers.append(passthrough)
    if any(container.get(key, expected) != expected for container in containers
           for key, expected in (("thread_id", child), ("threadId", child), ("turn_id", turn), ("turnId", turn))):
        coverage["final_identity_conflicts"] += 1
        return False
    return (item.get("id") == item_id and item.get("type") == kind and item.get("phase") == "final_answer"
            and isinstance(item.get("text"), str) and bool(item["text"].strip()))


def _child_watermark(db, home, child, path, coverage):
    watermark = db.execute("""
        SELECT next_rollout_ordinal, next_rollout_byte_offset FROM thread_history_projection_state
        WHERE thread_id=?
    """, (child,)).fetchone()
    if not watermark or any(type(n) is not int or n <= 0 for n in watermark):
        return None
    try:
        # A stat on this verified file bounds the projection even if model
        # evidence is unavailable or its scan would exceed the byte budget.
        with open_source(home, path, child) as (_, info):
            if watermark[1] > info.st_size:
                return None
    except (OSError, TypeError, ValueError):
        coverage["projection_freshness_unavailable"] = 1
    return watermark


def _exact_parent_turn(db, parent, root_turn, begun, projection, parent_size):
    # The checked composite primary key guarantees at most one matching turn.
    # Times are in native seconds. An old parent turn may precede the window.
    valid_projection = ""
    if projection:
        ranges = ("""AND typeof(p.rollout_ordinal)='integer' AND typeof(p.rollout_byte_offset)='integer'
                     AND p.rollout_ordinal BETWEEN 0 AND (w.next_rollout_ordinal-1)
                     AND p.rollout_byte_offset BETWEEN 0 AND (w.next_rollout_byte_offset-1)
                     AND (p.completed_at IS NULL OR (
                          typeof(p.rollout_end_ordinal)='integer' AND typeof(p.rollout_end_byte_offset)='integer'
                          AND p.rollout_end_ordinal BETWEEN p.rollout_ordinal AND (w.next_rollout_ordinal-1)
                          AND p.rollout_end_byte_offset BETWEEN p.rollout_byte_offset+1 AND w.next_rollout_byte_offset))"""
                  if projection == "ranged" else "")
        valid_projection = f"""AND EXISTS (
            SELECT 1 FROM thread_history_projection_state w WHERE w.thread_id=p.thread_id
              AND typeof(w.next_rollout_ordinal)='integer' AND w.next_rollout_ordinal>0
              AND typeof(w.next_rollout_byte_offset)='integer'
              AND w.next_rollout_byte_offset BETWEEN 1 AND :parent_size {ranges})"""
    return db.execute(f"""
        SELECT 1 FROM thread_turns p
        WHERE thread_id=:parent AND turn_id=:turn AND root_turn_id=turn_id {valid_projection}
          AND typeof(started_at)='integer' AND started_at<=:begun
          AND ((typeof(completed_at)='integer' AND completed_at>=:begun)
               OR (completed_at IS NULL AND status IN ('inProgress', 'in_progress')))
    """, {"parent": parent, "turn": root_turn, "begun": begun, "parent_size": parent_size}).fetchone() is not None


def _worker_turns(db, home, child, parent, path, parent_size, created_ms, start, stop, remaining,
                  coverage, study_turns, projection):
    counts = _empty_counts(WORKER_METRICS)
    completed = {}
    if not remaining:
        coverage["turn_budget_reached"] = 1
        return counts, completed, 0
    limit = min(remaining, MAX_CHILD_TURNS)
    root_column = ("NULL" if coverage["parent_turn_column_unavailable"]
                   else "CASE WHEN length(root_turn_id) = 36 THEN root_turn_id END")
    positions = ", ".join(_TURN_POSITIONS) if projection == "ranged" else "NULL, NULL, NULL, NULL"
    rows = db.execute(f"""
        SELECT turn_id, status, started_at, completed_at, error_json IS NULL,
               CASE WHEN length(final_agent_item_id) <= 256 THEN final_agent_item_id END, {root_column}, {positions}
        FROM thread_turns WHERE thread_id=? AND started_at>=? AND started_at<?
        ORDER BY started_at, turn_id LIMIT ?
    """, (child, max(math.floor(start), created_ms // 1000), math.ceil(stop), limit + 1)).fetchall()
    if len(rows) > limit:
        coverage["child_turns_truncated"] += 1
        if limit == remaining:
            coverage["turn_budget_reached"] = 1
    watermark = None
    if projection and rows:
        watermark = _child_watermark(db, home, child, path, coverage)
        if watermark is None:
            coverage["projection_turns_quarantined"] += min(len(rows), limit)
            return counts, completed, min(len(rows), limit)
    for turn, status, begun, end, no_error, item, root_turn, first_ord, first_byte, end_ord, end_byte in rows[:limit]:
        if not native_id(turn) or type(begun) is not int:
            coverage["invalid_turn_rows"] += 1
            continue
        # Native turn times resolve seconds. The complete second must fit
        # inside the requested interval before it can establish membership.
        if begun < start or begun + 1 > stop:
            coverage["imprecise_window_boundary"] += 1
            continue
        if projection == "ranged" and (
                type(first_ord) is not int or type(first_byte) is not int
                or not 0 <= first_ord < watermark[0] or not 0 <= first_byte < watermark[1]):
            coverage["projection_turns_quarantined"] += 1
            continue
        counts["turns_started"] += 1
        linked = False
        if native_id(root_turn) and root_turn != turn:
            try:
                linked = _exact_parent_turn(db, parent, root_turn, begun, projection, parent_size)
            except sqlite3.Error:
                coverage["history_query_gaps"] += 1
        if linked:
            counts["turns_with_exact_parent_link"] += 1
            counts["turns_with_study_parent_link"] += int((parent, root_turn) in study_turns)
        else:
            counts["turns_without_exact_parent_link"] += 1
        before_cutoff = type(end) is int and begun <= end and end + 1 <= stop
        if before_cutoff and projection == "ranged" and (
                type(end_ord) is not int or type(end_byte) is not int
                or not first_ord <= end_ord < watermark[0] or not first_byte < end_byte <= watermark[1]):
            coverage["projection_terminals_quarantined"] += 1
            counts["turns_unsettled_or_unknown"] += 1
            continue
        if before_cutoff and status == "completed" and no_error:
            counts["turns_completed"] += 1
            try:
                first_ms = max(begun * 1000, created_ms)
                has_final = _completed_final(db, child, turn, item, first_ms, end, coverage)
            except sqlite3.DataError:
                coverage["final_payload_bound"] += 1
                has_final = False
            except (ValueError, sqlite3.Error):
                has_final = False
            if has_final:
                completed[turn] = (begun, end)
                counts["turns_completed_final"] += 1
            else:
                coverage["final_item_gaps"] += 1
        elif before_cutoff and status in ("failed", "interrupted", "aborted"):
            counts["turns_failed_or_interrupted"] += 1
        else:
            counts["turns_unsettled_or_unknown"] += 1
    return counts, completed, min(len(rows), limit)


def _worker_model(model, effort):
    if not isinstance(model, str) or not model or not isinstance(effort, str) or not effort:
        return "unknown_model_effort"
    family = re.fullmatch(r"gpt-[0-9]+(?:\.[0-9]+)?-(luna|astra|sol|terra)", model)
    bucket = family[1] + "_" + effort if family else None
    return bucket if bucket in MODEL_COUNTS[:4] else "other_model_effort"


def _worker_models(home, child, parent, path, completed, counts, histogram, coverage):
    """Count executed turn contexts, distinguishing a matching usage-record model."""
    if not completed:
        return
    counts["unknown_model_effort"] = len(completed)
    # An incomplete prefix or tail cannot rule out conflicting context. Keep
    # typed completed/final evidence even when model evidence is unavailable.
    contexts = {turn: set() for turn in completed}
    responses = {turn: set() for turn in completed}
    try:
        with open_source(home, path, child) as (stream, info):
            if info.st_size > min(MAX_CHILD_ROLLOUT_BYTES, MAX_WORKER_ROLLOUT_BYTES - coverage["rollout_bytes"]):
                coverage["rollout_byte_bound"] += 1
                return
            coverage["rollout_bytes"] += info.st_size
            records = _read_records(stream, 0, info.st_size, Counter())
            header = next(records, (None, None, None))[1]
            if not header or header.get("type") != "session_meta":
                raise ValueError("missing child header")
            meta = header["payload"]
            spawn = meta["source"]["subagent"]["thread_spawn"]
            session = meta.get("session_id", child)
            if (meta.get("id") != child or session not in (parent, child)
                    or meta.get("thread_id", child) != child or meta.get("parent_thread_id", parent) != parent
                    or spawn["parent_thread_id"] != parent or meta.get("thread_source") != "subagent"):
                raise ValueError("foreign child source")
            for _, record, _ in records:
                if record is None or record.get("type") == "session_meta":
                    raise ValueError("incomplete or mixed child source")
                kind = record.get("type")
                if kind not in ("turn_context", "token_usage_record"):
                    continue
                payload = record["payload"]
                turn = native_id(payload.get("turn_id"))
                if turn not in completed:
                    continue
                stamp = when(record.get("timestamp"))
                begun, end = completed[turn]
                if stamp is None:
                    raise ValueError("undated execution metadata")
                if not begun <= stamp < end + 1:
                    continue
                if payload.get("thread_id", child) != child or payload.get("session_id", session) != session:
                    raise ValueError("foreign execution metadata")
                model, effort = payload.get("model"), payload.get("effort")
                if kind == "turn_context":
                    if any(not isinstance(v, str) or not 0 < len(v) <= 128 for v in (model, effort)):
                        raise ValueError("invalid turn context")
                    contexts[turn].add((model, effort))
                elif (payload.get("thread_id") == child and isinstance(model, str) and 0 < len(model) <= 128
                      and isinstance(payload.get("response_id"), str) and payload["response_id"]
                      and isinstance(payload.get("usage"), dict)
                      and type(payload["usage"].get("total_tokens")) is int and payload["usage"]["total_tokens"] > 0):
                    responses[turn].add(model)
            if _stat_identity(os.fstat(stream.fileno())) != _stat_identity(info):
                raise ValueError("child source changed")
    except (OSError, TypeError, KeyError, ValueError, RecursionError):
        coverage["rollout_source_gaps"] += 1
        return
    for turn, choices in contexts.items():
        if len(choices) == 1:
            model, effort = next(iter(choices))
            if responses[turn] - {model}:
                continue
            exact_model = model if model in CONCRETE_MODELS else "other_model"
            exact_effort = effort if effort in CONCRETE_EFFORTS else "other_effort"
            efforts = histogram.setdefault(exact_model, {})
            efforts[exact_effort] = efforts.get(exact_effort, 0) + 1
            counts[_worker_model(model, effort)] += 1
            counts["unknown_model_effort"] -= 1
            counts["response_model_observed" if responses[turn] else "executed_context_only"] += 1


def audit_workers(home, start, stop, *, database, study_turns=()):
    """Count direct worker children and in-window child turns without enrollment.

    Fresh membership uses native child creation time. Older direct children
    count only with a typed turn starting in the window. A child turn can
    reference its exact parent and match a recorded study initiator. Human
    authorship, skill invocation and review require independent evidence.
    """
    start, stop = _aware_utc(start).timestamp(), _aware_utc(stop).timestamp()
    if start >= stop or database is None:
        raise ValueError("worker census requires a frozen index and increasing time bounds")
    home = Path(home).absolute()
    result = _empty_worker_census()
    coverage = result["coverage"]
    with _index_context(home, database) as db:
        try:
            children = _direct_candidates(db, home, start, stop, coverage)
        except sqlite3.Error:
            coverage["index_schema_unavailable"] = 1
            return result
    if coverage["index_schema_unavailable"]:
        return result
    for fresh, *_ in children:
        if fresh:
            result["fresh_children"]["children_observed"] += 1
            result["fresh_children"]["review_unknown"] += 1
    remaining = MAX_WORKER_TURNS
    study_turns = frozenset(study_turns)
    try:
        with _worker_history(home, coverage) as (history, projection):
            if history is None:
                return result
            for fresh, child, parent, created_ms, path, parent_size in children:
                try:
                    counts, finals, examined = _worker_turns(
                        history, home, child, parent, path, parent_size, created_ms, start, stop, remaining, coverage,
                        study_turns, projection)
                except sqlite3.Error:
                    coverage["history_query_gaps"] += 1
                    continue
                remaining -= examined
                if not counts["turns_started"]:
                    coverage["children_without_observed_turn"] += 1
                    continue
                group = result["fresh_children" if fresh else "carry_in_children"]
                _worker_models(home, child, parent, path, finals, counts, group["concrete_model_effort"], coverage)
                counts["children_with_completed_final"] = int(bool(finals))
                if not fresh:
                    counts["children_observed"] = counts["review_unknown"] = 1
                for key, n in counts.items():
                    group[key] += n
    except (OSError, ValueError, sqlite3.Error):
        # A changed lock-free history view invalidates all history-derived
        # figures. Exact fresh membership is independent of the projection.
        fresh_count = result["fresh_children"]["children_observed"]
        result = _empty_worker_census()
        result["fresh_children"]["children_observed"] = result["fresh_children"]["review_unknown"] = fresh_count
        for key in ("fresh_candidates_truncated", "carry_in_candidates_truncated", "unverified_lineage",
                    "imprecise_window_boundary"):
            result["coverage"][key] = coverage[key]
        result["coverage"]["history_unavailable"] = 1
    return validate_worker_census(result)
