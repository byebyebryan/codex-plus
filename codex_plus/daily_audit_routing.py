"""Private, read-only routing-study aggregates for a bounded daily audit.

This projection consumes only the already-recorded Ledger and AstraStudy
metadata. It deliberately does not open the live native index: callers that
need native ancestry or usage must supply a frozen native-index view in a
separate projection. Astra notes are counted by metadata only; their text is
never interpreted as evidence of review or acceptance.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Any

from .diagnostic_source import identity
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
