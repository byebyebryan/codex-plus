"""Safe aggregate projections for private watch, wake and peer audit journals.

The reader is responsible for validating native owner bindings and supplying
only the fields documented by its journal projection.  This module performs
bounded joins and returns fixed-vocabulary counts; it never returns journal
identities, labels, payloads, or source details.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import re
from collections.abc import Iterable, Mapping


_LINEAGES = ("legacy", "selected", "archive")
_SOURCE_STATES = ("pending", "starting", "running", "stop_requested", "stopped", "completed", "lost", "error")
_INTENTS = ("active", "replacing", "replaced", "expired", "cancelled", "completed")
_CONTROL_REASONS = (
    "ready", "thread_mismatch", "direct_input_unavailable", "runtime_unavailable",
    "runtime_waiting_or_unknown", "goal_unknown", "goal_paused", "goal_blocked",
    "goal_usageLimited", "goal_budgetLimited", "peer_provenance_unavailable",
    "sender_owner_unavailable", "sender_provenance_unavailable", "native_unavailable",
)
_START_STATES = ("pending", "starting", "started", "unknown", "not_in_queue", "withdrawn")
_WITHDRAW_STATES = ("none", "unknown", "consumed", "not_pending", "withdrawn")
_WAKE_STAGES = (
    "registration_only", "wake_emitted_before_window", "wake_emitted_after_cutoff",
    "wake_emission_time_unknown", "lifecycle_in_window", "lifecycle_before_window",
    "lifecycle_after_cutoff", "lifecycle_time_unknown", "event_evidence_unresolved",
)
_HANDOFF_STAGES = (
    "delivery_pending", "delivery_dispatching", "delivery_uncertain", "delivery_cancelled",
    "delivery_expired", "queued_start_pending", "queued_starting", "queued_start_unknown",
    "queued_not_in_queue", "withdrawal_recorded", "withdrawal_not_pending", "withdrawal_unknown",
    "turn_linked_unacknowledged", "turn_linked_acknowledged", "acknowledged_without_linked_turn",
    "response_received", "request_accepted", "request_declined", "incompatible_or_unknown",
)
_FINGERPRINT = re.compile(r"[0-9a-f]{64}\Z")
_TRACE_KEY = re.compile(r"[0-9a-f]{24}\Z")

RECEIPT_TRACE_MAX_CASES = 64
RECEIPT_TRACE_MAX_STAGES = 32
RECEIPT_TRACE_STAGE_NAMES = (
    "registration", "renewal", "due", "emission", "lifecycle", "message_event", "source_status",
    "intent", "delivery", "start", "withdrawal", "acknowledgement", "turn",
    "response", "handoff", "evidence",
)
_TRACE_EVENT_STAGE_NAMES = (
    "emission", "lifecycle", "message_event", "delivery", "start", "withdrawal",
    "acknowledgement", "turn", "response", "handoff", "evidence",
)
RECEIPT_TRACE_STAGE_REASONS = (
    "in_window", "carry_in", "untimed", "unknown_bounds", "outside_window",
    "observed_in_window", "observed_before_window", "observed_after_cutoff", "time_unknown",
    "done", "pending", "cancelled", "expired", "interrupted", "unknown",
    "before_window", "after_cutoff", "running", "starting", "started", "stop_requested",
    "stopped", "completed", "lost", "error",
    "replacing", "replaced", "active", "native_queued", "dispatching", "uncertain",
    "other", "not_in_queue", "withdrawn", "none", "consumed", "not_pending",
    "acknowledged", "unacknowledged", "failed", "linked_outcome_unknown", "not_linked",
    "incompatible", "received", "accepted", "declined", "missing", "conflicting",
    "turn_mismatch", "not_admitted", *_HANDOFF_STAGES, "registration_only",
    "wake_emitted_before_window",
    "wake_emitted_after_cutoff", "wake_emission_time_unknown", "lifecycle_in_window",
    "lifecycle_before_window", "lifecycle_after_cutoff", "lifecycle_time_unknown",
    "event_evidence_unresolved", "event_observed", "event_incompatible",
    "renewal_evidence_unresolved", "root_evidence_unresolved", "owner_binding_unavailable",
    "thread_provenance_unavailable", "additional_stages_omitted",
)
RECEIPT_TRACE_LAST_REASONS = (
    "owner_binding_unavailable", "thread_provenance_unavailable", "root_evidence_unresolved",
    "renewal_evidence_unresolved", "event_evidence_unresolved", "source_emission_observed",
    "quiet_interval_unknown", "emission_outside_window", "emission_time_unknown",
    "wake_due_without_observed_event", "wake_emitted_before_window",
    "wake_emitted_after_cutoff", "wake_emission_time_unknown", "lifecycle_in_window",
    "lifecycle_before_window", "lifecycle_after_cutoff", "lifecycle_time_unknown",
    "registration_only", "wake_emission_observed", "wake_followthrough_unknown",
    "wake_due_time_unknown", "wake_due_outside_window", *_HANDOFF_STAGES,
    "response_unobserved", "response_evidence_unresolved", "response_turn_mismatch",
    "response_accepted_followthrough_unknown", "response_received", "response_declined",
    "response_other", "response_not_admitted",
)

_JOB_FIELDS = (
    "id", "kind", "intent", "created", "expires", "due", "parent_id", "root_id",
    "source_state", "control_reason", "source_kind", "message_kind", "sender_binding",
    "event_count", "notice_count",
)
_EVENT_FIELDS = (
    "id", "job_id", "kind", "created", "expires", "delivery", "start_state", "turn_id",
    "turn_outcome", "acknowledged", "withdraw_state",
)
_REF_FIELDS = ("kind", "identity", "binding")
_RESPONSE_FIELDS = ("event_id", "turn_id", "outcome")
_RENEWAL_FIELDS = ("parent_id", "new_id", "created", "state")

_WATCH_KEYS = (
    "roots_seen", "roots_in_window", "carry_in_roots", "roots_with_carry_in_and_new",
    "untimed_roots", "outside_window_roots", "ambiguous_roots", "missing_root_id_roots",
    "registrations_seen", "registrations_in_window", "carry_in_registrations",
    "untimed_registrations", "unknown_bound_registrations", "outside_window_registrations",
    "emissions_in_window", "wake_emissions_in_window", "wake_due_in_window",
    "wake_due_unknown", "wake_due_outside_window", "wake_due_without_event_observed",
    "lifecycle_events_in_window",
    "zero_emissions_unknown_source", "source_status_recorded", "source_status_unknown",
    "job_intent_completed", "job_intent_cancelled", "job_intent_expired",
    "job_intent_active", "job_intent_replaced", "job_intent_unknown",
    *("source_state_" + state for state in _SOURCE_STATES),
    "renewals_in_window", "renewals_carry_in", "renewals_untimed",
    "renewals_unknown_time", "renewals_outside_window", "renewals_done",
    "renewals_pending", "renewals_cancelled",
    "renewals_expired", "renewals_interrupted", "renewals_unknown",
    "events_in_window", "untimed_events", "event_delivery_native_queued",
    "event_delivery_pending", "event_delivery_dispatching", "event_delivery_uncertain",
    "event_delivery_cancelled", "event_delivery_expired", "event_delivery_other",
    "event_turn_linked", "event_turn_completed", "event_turn_failed",
    "event_turn_interrupted", "event_turn_unknown", "event_acknowledged",
    "event_unacknowledged", "event_acknowledgement_unknown",
)

_PEER_KEYS = (
    "registrations_in_window", "carry_in_registrations", "untimed_registrations",
    "outside_window_registrations", "ambiguous_or_unresolved_refs",
    "delivery_native_queued", "delivery_pending", "delivery_dispatching",
    "delivery_uncertain", "delivery_cancelled", "delivery_expired", "delivery_other",
    "turn_linked", "turn_completed", "turn_failed", "turn_interrupted", "turn_unknown",
    "acknowledged", "unacknowledged", "acknowledgement_unknown",
    "job_intent_completed", "job_intent_cancelled", "job_intent_expired",
    "job_intent_active", "job_intent_replaced", "job_intent_unknown",
    "response_received", "request_accepted", "request_declined", "response_other",
    "response_unknown", "response_turn_mismatch",
)

_COVERAGE_KEYS = (
    "journals_seen", "legacy_journals", "selected_journals", "archive_journals",
    "unknown_lineage_journals", "missing_thread_journals", "missing_binding_journals",
    "jobs_seen", "events_seen", "refs_seen", "responses_seen", "renewals_seen",
    "malformed_jobs", "malformed_events", "malformed_refs", "malformed_responses",
    "malformed_renewals", "duplicate_jobs", "conflicting_jobs", "duplicate_events",
    "conflicting_events", "duplicate_refs", "conflicting_refs", "duplicate_responses",
    "conflicting_responses", "duplicate_renewals", "conflicting_renewals",
    "in_window_registrations", "carry_in_registrations", "untimed_registrations",
    "unknown_bound_registrations", "outside_window_registrations", "unresolved_renewals",
    "unmapped_events", "consumer_turn_links", "exact_peer_matches", "unmatched_refs",
    "ambiguous_refs", "missing_binding_refs", "untimed_matched_refs",
    "untimed_unresolved_refs", "carry_in_peer_matches", "matched_outside_window",
    "matched_in_window", "renewal_attempts_in_window", "carry_in_renewal_attempts",
    "untimed_renewal_attempts", "unknown_bound_renewal_attempts",
    "outside_window_renewal_attempts", "recipient_message_events", "unmatched_recipient_events",
    "recipient_message_jobs", "unmatched_recipient_jobs",
)

# Public finite vocabularies for report builders. The internal consumer turn
# set is intentionally absent from these report dictionaries.
COVERAGE_KEYS = _COVERAGE_KEYS
WATCH_METRICS = _WATCH_KEYS
PEER_METRICS = _PEER_KEYS
WATCH_GROUP_NAMES = ("watch", "wake")
PEER_GROUP_NAMES = ("information", "request", "unknown")
MONITORING_BREAKDOWN_FIELDS = (
    "delivery_control_at_capture", "due_without_emission", "handoff_at_capture",
    "start_at_capture", "withdrawal_at_capture", "in_window", "carry_in", "unknown",
    "unrecorded", *_INTENTS, *_CONTROL_REASONS, *_START_STATES, *_WITHDRAW_STATES,
    *_WAKE_STAGES, *_HANDOFF_STAGES,
)


def _epoch(value):
    """Return finite Unix seconds or None for an absent/invalid timestamp."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        value = float(value)
    except (OverflowError, ValueError):
        return None
    return value if math.isfinite(value) else None


def _window(start: datetime, stop: datetime) -> tuple[float, float]:
    if not isinstance(start, datetime) or not isinstance(stop, datetime):
        raise TypeError("start and stop must be datetimes")
    if start.tzinfo is None or start.utcoffset() is None or stop.tzinfo is None or stop.utcoffset() is None:
        raise ValueError("start and stop must be timezone-aware")
    begin, end = start.astimezone(timezone.utc).timestamp(), stop.astimezone(timezone.utc).timestamp()
    if not begin < end:
        raise ValueError("start must precede stop")
    return begin, end


def _fingerprint(value):
    return value if isinstance(value, str) and _FINGERPRINT.fullmatch(value) else None


def _identifier(value):
    return value if isinstance(value, str) and value and len(value) <= 256 else None


def _row(row, fields):
    if not isinstance(row, Mapping):
        return None
    return {key: row.get(key) for key in fields}


def _signature(row):
    try:
        return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                          allow_nan=False)
    except (TypeError, ValueError):
        return None


def _deduplicate(target, key, row, duplicate_key, conflict_key, coverage):
    """Keep one projection and mark differing copies unusable for exact joins."""
    signature = _signature(row)
    if signature is None:
        coverage[conflict_key] += 1
        target.setdefault(key, {"row": row})["ambiguous"] = True
        return target[key]
    current = target.get(key)
    if current is None:
        target[key] = {"row": row, "signature": signature, "ambiguous": False}
        return target[key]
    if signature == current.get("signature"):
        coverage[duplicate_key] += 1
    else:
        if not current["ambiguous"]:
            coverage[conflict_key] += 1
        current["ambiguous"] = True
    return current


def _time_class(created, expires, begin, end):
    created, expires = _epoch(created), _epoch(expires)
    if created is None:
        return "untimed"
    if begin <= created < end:
        return "in_window"
    if created < begin:
        if expires is None:
            return "unknown_bounds"
        if expires > begin:
            return "carry_in"
    return "outside_window"


def _increment(counter, key, amount=1):
    if key in counter:
        counter[key] += amount


def _intent_key(intent):
    if not isinstance(intent, str):
        intent = None
    return {
        "completed": "job_intent_completed",
        "cancelled": "job_intent_cancelled",
        "expired": "job_intent_expired",
        "active": "job_intent_active",
        "replacing": "job_intent_active",
        "replaced": "job_intent_replaced",
    }.get(intent, "job_intent_unknown")


def _delivery_key(delivery, prefix="delivery"):
    if not isinstance(delivery, str):
        delivery = None
    return {
        "native_queued": prefix + "_native_queued",
        "pending": prefix + "_pending",
        "dispatching": prefix + "_dispatching",
        "uncertain": prefix + "_uncertain",
        "cancelled": prefix + "_cancelled",
        "expired": prefix + "_expired",
    }.get(delivery, prefix + "_other")


def _turn_metrics(group, row, *, prefix="turn"):
    turn_id = _identifier(row.get("turn_id"))
    outcome = row.get("turn_outcome")
    if (turn_id is None or row.get("start_state") != "started"
            or row.get("delivery") != "native_queued" or row.get("withdraw_state") == "withdrawn"):
        _increment(group, prefix + "_unknown")
        return False
    _increment(group, prefix + "_linked")
    if outcome == "completed":
        _increment(group, prefix + "_completed")
    elif outcome == "failed":
        _increment(group, prefix + "_failed")
    elif outcome == "interrupted":
        _increment(group, prefix + "_interrupted")
    else:
        _increment(group, prefix + "_unknown")
    return True


def _ack_metrics(group, row, *, prefix="event"):
    value = row.get("acknowledged")
    if type(value) is int and value in (0, 1):
        _increment(group, prefix + ("_acknowledged" if value else "_unacknowledged"))
    else:
        _increment(group, prefix + "_acknowledgement_unknown")


def _known(value, options):
    return value if isinstance(value, str) and value in options else "unknown"


def _trace_secret(value):
    if isinstance(value, str):
        value = value.encode("utf-8")
    if not isinstance(value, bytes):
        raise TypeError("trace_key must be bytes, str, or None")
    if not value:
        raise ValueError("trace_key must not be empty")
    return value


def _trace_limit(value):
    if type(value) is not int or not 0 <= value <= RECEIPT_TRACE_MAX_CASES:
        raise ValueError(f"trace_limit must be an integer from 0 to {RECEIPT_TRACE_MAX_CASES}")
    return value


def _trace_token(secret, component, identity):
    payload = json.dumps([component, identity], separators=(",", ":"), ensure_ascii=True,
                         allow_nan=False).encode("ascii")
    return hmac.new(secret, payload, hashlib.sha256).hexdigest()[:24]


def _event_trace_token(secret, component, owner, event):
    identity = [owner[0], owner[1], owner[2], event.get("id")]
    return _trace_token(secret, component + "-event", identity)


def _trace_stage(name, reason, when=None, event=None):
    if name not in RECEIPT_TRACE_STAGE_NAMES or reason not in RECEIPT_TRACE_STAGE_REASONS:
        raise ValueError("receipt trace stage is outside its fixed vocabulary")
    stage = {"name": name, "reason": reason, "when": _epoch(when)}
    if event is not None:
        if name not in _TRACE_EVENT_STAGE_NAMES or not isinstance(event, str) or not _TRACE_KEY.fullmatch(event):
            raise ValueError("receipt trace event key is invalid")
        stage["event"] = event
    return stage


def _trace_stage_sort_key(stage):
    return (
        stage["when"] is None,
        stage["when"] if stage["when"] is not None else 0.0,
        stage["name"],
        stage["reason"],
        stage.get("event", ""),
    )


class _TraceStageBuffer:
    """Keep first and last typed stages with a fixed per-case memory bound."""

    def __init__(self):
        self._items = []
        self._omitted = False
        self._last_dated = None

    def append(self, stage):
        positive = (
        stage["name"] == "registration" and stage["reason"] == "in_window"
            or stage["name"] in ("emission", "lifecycle", "message_event")
            and stage["reason"] == "observed_in_window"
        )
        if positive and stage["when"] is not None:
            candidate = {"name": stage["name"], "when": stage["when"]}
            if self._last_dated is None or (
                candidate["when"], candidate["name"]
            ) > (self._last_dated["when"], self._last_dated["name"]):
                self._last_dated = candidate
        self._items.append(stage)
        if len(self._items) > RECEIPT_TRACE_MAX_STAGES - 1:
            ordered = sorted(self._items, key=_trace_stage_sort_key)
            self._items = ordered[:15] + ordered[-16:]
            self._omitted = True

    def extend(self, stages):
        for stage in stages:
            self.append(stage)

    def finalized(self):
        ordered = sorted(self._items, key=_trace_stage_sort_key)
        if self._omitted:
            ordered.append(_trace_stage("evidence", "additional_stages_omitted"))
        return ordered

    @property
    def last_dated(self):
        return self._last_dated


def _trace_event_time_reason(value, begin, end):
    stamp = _epoch(value)
    if stamp is None:
        return "time_unknown"
    if stamp < begin:
        return "observed_before_window"
    if stamp >= end:
        return "observed_after_cutoff"
    return "observed_in_window"


def _trace_due_reason(value, begin, end):
    stamp = _epoch(value)
    if stamp is None:
        return "time_unknown"
    if stamp < begin:
        return "before_window"
    if stamp >= end:
        return "after_cutoff"
    return "in_window"


def _trace_case(secret, component, identity, kind, cohort, stages, last_reason):
    if kind not in ("watch", "wake", "information", "request", "unknown"):
        raise ValueError("receipt trace kind is outside its fixed vocabulary")
    if cohort not in ("in_window", "carry_in"):
        raise ValueError("receipt trace cohort is outside its fixed vocabulary")
    if last_reason not in RECEIPT_TRACE_LAST_REASONS:
        raise ValueError("receipt trace reason is outside its fixed vocabulary")
    ordered = (stages.finalized() if isinstance(stages, _TraceStageBuffer)
               else sorted(stages, key=_trace_stage_sort_key))
    if len(ordered) > RECEIPT_TRACE_MAX_STAGES:
        ordered = ordered[:15] + ordered[-16:]
        ordered.append(_trace_stage("evidence", "additional_stages_omitted"))
    return {
        "key": _trace_token(secret, component, identity),
        "kind": kind,
        "cohort": cohort,
        "stages": ordered,
        "last_reason": last_reason,
    }


def _trace_turn_reason(row):
    stage = _peer_stage(row)
    if stage in ("turn_linked_acknowledged", "turn_linked_unacknowledged"):
        outcome = row.get("turn_outcome")
        if outcome in ("completed", "failed", "interrupted"):
            return outcome
        return "linked_outcome_unknown"
    return "incompatible" if stage == "incompatible_or_unknown" else "not_linked"


def _keep_trace_sample(samples, case, limit):
    if limit == 0:
        return
    samples.append(case)
    samples.sort(key=lambda item: item["key"])
    del samples[limit:]


def _merge_last_dated(current, candidate):
    if candidate is None:
        return current
    if current is None or (candidate["when"], candidate["name"]) > (
        current["when"], current["name"],
    ):
        return candidate
    return current


def _update_last_dated(current, case, component, begin, end):
    if case["last_reason"] in ("owner_binding_unavailable", "thread_provenance_unavailable"):
        return current
    allowed = {"registration", "message_event"} if component == "peers" else {
        "registration", "emission", "lifecycle",
    }
    for stage in case["stages"]:
        stamp = stage["when"]
        if (stage["name"] not in allowed or stamp is None
                or not begin <= stamp < end):
            continue
        if stage["name"] == "registration" and stage["reason"] != "in_window":
            continue
        if (stage["name"] in ("emission", "lifecycle", "message_event")
                and stage["reason"] != "observed_in_window"):
            continue
        candidate = {"name": stage["name"], "when": stamp}
        current = _merge_last_dated(current, candidate)
    return current


def _watch_trace_case(secret, root_key, root, group_name, cohort, leaf, root_events,
                      unresolved_renewals, conflicting_event_jobs, begin, end):
    owner = root_key[0]
    members = root["members"]
    if any(item["ambiguous"] for item in members):
        return None, None
    bound_owner = owner[0] is not None and owner[1] is not None and owner[2] is None
    isolated_unbound_owner = owner[1] is None and owner[2] is not None
    if not bound_owner and not isolated_unbound_owner:
        return None, None

    stages = _TraceStageBuffer()
    stages.extend(
        _trace_stage("registration", item["time_class"], item["row"].get("created"))
        for item in members
    )
    identity = [owner[0], owner[1], owner[2], root_key[1]]
    kind = group_name
    if isolated_unbound_owner:
        reason = ("owner_binding_unavailable" if owner[0] is not None
                  else "thread_provenance_unavailable")
        case = _trace_case(secret, "watches", identity, kind, cohort, stages,
                           reason)
        return case, stages.last_dated
    if root["missing_root"]:
        case = _trace_case(secret, "watches", identity, kind, cohort, stages,
                           "root_evidence_unresolved")
        return case, stages.last_dated

    if group_name == "wake":
        stages.extend(
            _trace_stage("due", _trace_due_reason(item["row"].get("due"), begin, end),
                         item["row"].get("due"))
            for item in members
        )
    for renewal in root["renewal_rows"]:
        row = renewal["row"]
        stages.append(_trace_stage("renewal", renewal["status"], row.get("created")))
    renewal_unresolved = root_key in unresolved_renewals
    if renewal_unresolved:
        stages.append(_trace_stage("evidence", "renewal_evidence_unresolved"))

    compatible_events = {
        "watch": {"source": "emission", "lifecycle": "lifecycle"},
        "wake": {"wake": "emission", "lifecycle": "lifecycle"},
    }[group_name]
    event_unresolved = any(
        (item["owner"], item["row"]["id"]) in conflicting_event_jobs
        for item in members
    )
    for event in root_events:
        event_kind = event.get("kind")
        event_key = _event_trace_token(secret, "watches", owner, event)
        stage_name = compatible_events.get(event_kind)
        event_reason = _trace_event_time_reason(event.get("created"), begin, end)
        if stage_name is None:
            event_unresolved = True
            stages.append(_trace_stage(
                "evidence", "event_incompatible", event.get("created"), event_key,
            ))
            continue
        stages.append(_trace_stage(stage_name, event_reason, event.get("created"), event_key))
        stages.extend((
            _trace_stage("delivery", _known(
                event.get("delivery"),
                ("native_queued", "pending", "dispatching", "uncertain", "cancelled", "expired"),
            ), event=event_key),
            _trace_stage("start", _known(event.get("start_state"), _START_STATES),
                         event=event_key),
            _trace_stage("withdrawal", _known(event.get("withdraw_state"), _WITHDRAW_STATES),
                         event=event_key),
        ))
        ack = event.get("acknowledged")
        ack_reason = "acknowledged" if type(ack) is int and ack == 1 else (
            "unacknowledged" if type(ack) is int and ack == 0 else "unknown"
        )
        stages.append(_trace_stage("acknowledgement", ack_reason, event=event_key))
        stages.append(_trace_stage("turn", _trace_turn_reason(event), event=event_key))

    if event_unresolved:
        stages.append(_trace_stage("evidence", "event_evidence_unresolved"))
    stages.append(_trace_stage("intent", _known(leaf.get("intent") if leaf else None, _INTENTS)))
    if group_name == "watch":
        stages.append(_trace_stage(
            "source_status",
            _known(leaf.get("source_state") if leaf else None, _SOURCE_STATES),
        ))

    if renewal_unresolved:
        last_reason = "renewal_evidence_unresolved"
    elif event_unresolved:
        last_reason = "event_evidence_unresolved"
    elif group_name == "watch":
        source_events = [event for event in root_events if event.get("kind") == "source"]
        if any(_trace_event_time_reason(event.get("created"), begin, end) == "observed_in_window"
               for event in source_events):
            last_reason = "source_emission_observed"
        elif any(_epoch(event.get("created")) is None for event in source_events):
            last_reason = "emission_time_unknown"
        elif source_events:
            last_reason = "emission_outside_window"
        else:
            last_reason = "quiet_interval_unknown"
    else:
        wake_events = [event for event in root_events if event.get("kind") == "wake"]
        due_in_window = any(
            _trace_due_reason(item["row"].get("due"), begin, end) == "in_window"
            for item in members
        )
        if due_in_window and not any(
            _trace_event_time_reason(event.get("created"), begin, end) == "observed_in_window"
            for event in wake_events
        ):
            last_reason = _wake_stage(root_events, False, begin, end)
            if last_reason == "registration_only":
                last_reason = "wake_due_without_observed_event"
        elif any(_trace_event_time_reason(event.get("created"), begin, end) == "observed_in_window"
                 for event in wake_events):
            last_reason = "wake_emission_observed"
        elif any(_epoch(item["row"].get("due")) is not None for item in members):
            last_reason = "wake_due_outside_window"
        else:
            last_reason = "wake_due_time_unknown"
    case = _trace_case(secret, "watches", identity, kind, cohort, stages, last_reason)
    return case, stages.last_dated


def _peer_trace_case(secret, sender_owner, recipient_owner, recipient_binding, identity,
                     kind, job, event, response_entry, cohort, begin, end):
    created = _epoch(job.get("created"))
    event_key = _event_trace_token(secret, "peers", recipient_owner, event)
    stages = [
        _trace_stage("registration", cohort, created),
        _trace_stage("message_event", _trace_event_time_reason(event.get("created"), begin, end),
                     event.get("created"), event_key),
        _trace_stage("intent", _known(job.get("intent"), _INTENTS)),
        _trace_stage("delivery", _known(event.get("delivery"),
                                        ("native_queued", "pending", "dispatching", "uncertain",
                                         "cancelled", "expired")), event=event_key),
        _trace_stage("start", _known(event.get("start_state"), _START_STATES), event=event_key),
        _trace_stage("withdrawal", _known(event.get("withdraw_state"), _WITHDRAW_STATES),
                     event=event_key),
    ]
    ack = event.get("acknowledged")
    ack_reason = "acknowledged" if type(ack) is int and ack == 1 else (
        "unacknowledged" if type(ack) is int and ack == 0 else "unknown"
    )
    stages.extend((
        _trace_stage("acknowledgement", ack_reason, event=event_key),
        _trace_stage("turn", _trace_turn_reason(event), event=event_key),
    ))

    handoff = _peer_stage(event)
    response_reason = "missing"
    last_reason = handoff
    if response_entry is not None:
        if response_entry["ambiguous"]:
            response_reason = "conflicting"
            last_reason = "response_evidence_unresolved"
        else:
            response = response_entry["row"]
            response_turn = _identifier(response.get("turn_id"))
            event_turn = _identifier(event.get("turn_id"))
            if response_turn is None or response_turn != event_turn:
                response_reason = "turn_mismatch"
                last_reason = "response_turn_mismatch"
            elif handoff != "turn_linked_acknowledged":
                response_reason = "not_admitted"
                last_reason = handoff
            elif kind == "information" and response.get("outcome") == "received":
                response_reason = "received"
                handoff = "response_received"
                last_reason = "response_received"
            elif kind == "request" and response.get("outcome") == "accepted":
                response_reason = "accepted"
                handoff = "request_accepted"
                last_reason = "response_accepted_followthrough_unknown"
            elif kind == "request" and response.get("outcome") == "declined":
                response_reason = "declined"
                handoff = "request_declined"
                last_reason = "response_declined"
            else:
                response_reason = "other"
                last_reason = "response_other"
    elif handoff == "turn_linked_acknowledged":
        last_reason = "response_unobserved"

    stages.extend((
        _trace_stage("response", response_reason, event=event_key),
        _trace_stage("handoff", handoff, event=event_key),
    ))
    return _trace_case(
        secret, "peers",
        [sender_owner[0], sender_owner[1], recipient_owner[0], recipient_binding, identity],
        kind, cohort, stages, last_reason,
    )


def validate_receipt_traces(value, *, trace_limit=8):
    """Validate and copy the private receipt-trace projection.

    The requested case bound is trace_limit; the stage bound is fixed.
    """
    limit = _trace_limit(trace_limit)
    if not isinstance(value, Mapping) or set(value) != {"watches", "peers"}:
        raise ValueError("receipt traces must contain exactly watches and peers")
    validated = {}
    all_keys = set()
    for component in ("watches", "peers"):
        section = value[component]
        if not isinstance(section, Mapping) or set(section) != {
            "eligible", "cases", "last_dated",
        }:
            raise ValueError("receipt trace component has an invalid shape")
        eligible = section["eligible"]
        cases = section["cases"]
        if type(eligible) is not int or eligible < 0 or not isinstance(cases, list):
            raise ValueError("receipt trace eligibility or cases are invalid")
        if len(cases) > limit or eligible < len(cases):
            raise ValueError("receipt trace component exceeds its case bound")
        last_dated = section["last_dated"]
        if last_dated is not None:
            if not isinstance(last_dated, Mapping) or set(last_dated) != {"name", "when"}:
                raise ValueError("receipt trace last-dated fact has an invalid shape")
            allowed_last_dated = (
                {"registration", "emission", "lifecycle"}
                if component == "watches" else {"registration", "message_event"}
            )
            stamp = _epoch(last_dated["when"])
            if (last_dated["name"] not in allowed_last_dated
                    or last_dated["when"] is None or stamp is None):
                raise ValueError("receipt trace last-dated fact is invalid")
            last_dated = {"name": last_dated["name"], "when": stamp}
        checked_cases = []
        for case in cases:
            if not isinstance(case, Mapping) or set(case) != {
                "key", "kind", "cohort", "stages", "last_reason",
            }:
                raise ValueError("receipt trace case has an invalid shape")
            token = case["key"]
            if not isinstance(token, str) or not _TRACE_KEY.fullmatch(token) or token in all_keys:
                raise ValueError("receipt trace case key is invalid")
            all_keys.add(token)
            kind = case["kind"]
            allowed_kinds = (
                ("watch", "wake") if component == "watches"
                else ("information", "request", "unknown")
            )
            if kind not in allowed_kinds:
                raise ValueError("receipt trace case kind is invalid")
            cohort = case["cohort"]
            if cohort not in ("in_window", "carry_in"):
                raise ValueError("receipt trace case cohort is invalid")
            last_reason = case["last_reason"]
            if last_reason not in RECEIPT_TRACE_LAST_REASONS:
                raise ValueError("receipt trace case reason is invalid")
            stages = case["stages"]
            if not isinstance(stages, list) or not 1 <= len(stages) <= RECEIPT_TRACE_MAX_STAGES:
                raise ValueError("receipt trace stages exceed their bound")
            checked_stages = []
            for stage in stages:
                if not isinstance(stage, Mapping) or set(stage) not in (
                    {"name", "reason", "when"},
                    {"name", "reason", "when", "event"},
                ):
                    raise ValueError("receipt trace stage has an invalid shape")
                name, reason, when = stage["name"], stage["reason"], stage["when"]
                if name not in RECEIPT_TRACE_STAGE_NAMES or reason not in RECEIPT_TRACE_STAGE_REASONS:
                    raise ValueError("receipt trace stage uses an unknown vocabulary item")
                stamp = _epoch(when)
                if when is not None and stamp is None:
                    raise ValueError("receipt trace stage time must be finite epoch seconds")
                checked_stage = {"name": name, "reason": reason, "when": stamp}
                if "event" in stage:
                    event_key = stage["event"]
                    if (name not in _TRACE_EVENT_STAGE_NAMES
                            or not isinstance(event_key, str)
                            or not _TRACE_KEY.fullmatch(event_key)):
                        raise ValueError("receipt trace stage event key is invalid")
                    checked_stage["event"] = event_key
                checked_stages.append(checked_stage)
            checked_cases.append({
                "key": token, "kind": kind, "cohort": cohort,
                "stages": checked_stages, "last_reason": last_reason,
            })
        validated[component] = {
            "eligible": eligible, "cases": checked_cases, "last_dated": last_dated,
        }
    return validated


def _count_path(table, *labels):
    for label in labels[:-1]:
        table = table.setdefault(label, {})
    label = labels[-1]
    table[label] = table.get(label, 0) + 1


def _wake_stage(events, unresolved, begin, end):
    """Explain a due root with no in-window wake emission in the usable rows."""
    if unresolved or any(row["kind"] not in ("wake", "lifecycle") for row in events):
        return "event_evidence_unresolved"
    wakes = [row for row in events if row["kind"] == "wake"]
    if len(wakes) > 1:
        return "event_evidence_unresolved"
    if wakes:
        stamp = _epoch(wakes[0]["created"])
        if stamp is None:
            return "wake_emission_time_unknown"
        return "wake_emitted_before_window" if stamp < begin else "wake_emitted_after_cutoff"
    if not events:
        return "registration_only"
    if len(events) != 1:
        return "event_evidence_unresolved"
    stamp = _epoch(events[0]["created"])
    if stamp is None:
        return "lifecycle_time_unknown"
    if stamp < begin:
        return "lifecycle_before_window"
    return "lifecycle_after_cutoff" if stamp >= end else "lifecycle_in_window"


def _peer_stage(event):
    """Furthest compatible delivery evidence, using only the projected fields."""
    delivery, start = event["delivery"], event["start_state"]
    withdrawal, ack = event["withdraw_state"], event["acknowledged"]
    linked = _identifier(event["turn_id"]) is not None
    if (start not in _START_STATES or withdrawal not in _WITHDRAW_STATES
            or type(ack) is not int or ack not in (0, 1)
            or (start == "started") != linked or (event["turn_outcome"] is not None and not linked)
            or (withdrawal == "consumed" and not linked)):
        return "incompatible_or_unknown"
    if delivery != "native_queued":
        if start == "pending" and withdrawal in ("none", "unknown") and not ack:
            if delivery in ("pending", "dispatching", "uncertain", "cancelled", "expired"):
                return "delivery_" + delivery
        return "incompatible_or_unknown"
    if withdrawal == "withdrawn" or start == "withdrawn":
        if withdrawal == start == "withdrawn" and not ack:
            return "withdrawal_recorded"
        return "incompatible_or_unknown"
    if linked:
        return "turn_linked_acknowledged" if ack else "turn_linked_unacknowledged"
    if ack:
        return "acknowledged_without_linked_turn"
    if withdrawal in ("not_pending", "unknown"):
        return "withdrawal_" + withdrawal
    return {"pending": "queued_start_pending", "starting": "queued_starting",
            "unknown": "queued_start_unknown", "not_in_queue": "queued_not_in_queue"}[start]


def _handoff_stage(kind, group, event, response_entry):
    stage = _peer_stage(event)
    if response_entry is None or response_entry["ambiguous"]:
        group["response_unknown"] += 1
        return stage
    response = response_entry["row"]
    turn = _identifier(response["turn_id"])
    if turn is None or turn != _identifier(event["turn_id"]):
        group["response_turn_mismatch"] += 1
        group["response_unknown"] += 1
        return stage
    if stage != "turn_linked_acknowledged":
        group["response_unknown"] += 1
        return stage
    outcome = response["outcome"]
    if kind == "information" and outcome == "received":
        stage = "response_received"
    elif kind == "request" and outcome in ("accepted", "declined"):
        stage = "request_" + outcome
    else:
        group["response_other"] += 1
        return stage
    group[stage] += 1
    return stage


def audit_monitoring(journals, start: datetime, stop: datetime, trace_key=None,
                    trace_limit=8) -> dict:
    """Project watch/wakeup and exact peer-message receipts for ``[start, stop)``.

    The timed cohort is based on native registration timestamps. Watch roots
    join renewals only within the exact `(thread, frozen binding, root_id)`.
    Peer rates require one unique frozen sender/ref -> recipient event -> job
    join; unmatched or untimed references remain in coverage counts and never
    enter the timed denominators.

    ``consumer_turns`` is an internal helper set of exact native turn IDs
    proven by a uniquely linked Codex Plus event. Callers must omit it from
    rendered reports.
    """
    begin, end = _window(start, stop)
    trace_secret = _trace_secret(trace_key) if trace_key is not None else None
    trace_limit = _trace_limit(trace_limit) if trace_secret is not None else 0
    if isinstance(journals, (str, bytes, Mapping)) or not isinstance(journals, Iterable):
        raise TypeError("journals must be an iterable of journal mappings")

    coverage = Counter({key: 0 for key in _COVERAGE_KEYS})
    jobs, events, refs, responses, renewals = {}, {}, {}, {}, {}
    recipient_jobs, recipient_events = set(), set()
    message_events_by_job = defaultdict(set)
    conflicting_event_jobs = set()
    consumer_turns = set()
    watch_trace_cases = []
    watch_trace_eligible = 0
    watch_last_dated = None
    peer_trace_cases = []
    peer_trace_eligible = 0
    peer_last_dated = None

    for slot, journal in enumerate(journals):
        if not isinstance(journal, Mapping):
            coverage["journals_seen"] += 1
            coverage["missing_thread_journals"] += 1
            continue
        coverage["journals_seen"] += 1
        thread = _identifier(journal.get("thread_id"))
        binding = _fingerprint(journal.get("binding"))
        lineage = journal.get("lineage")
        if lineage in _LINEAGES:
            coverage[lineage + "_journals"] += 1
        else:
            coverage["unknown_lineage_journals"] += 1
        if thread is None:
            coverage["missing_thread_journals"] += 1
        if binding is None:
            coverage["missing_binding_journals"] += 1
        # Unbound copies are intentionally isolated per journal. They may not
        # be merged across a rollover or used as a source of recipient proof.
        owner = (thread, binding, None if binding is not None else slot)

        for source_name, fields, table, malformed_key, dup_key, conflict_key, row_id_key in (
            ("jobs", _JOB_FIELDS, jobs, "malformed_jobs", "duplicate_jobs", "conflicting_jobs", "id"),
            ("events", _EVENT_FIELDS, events, "malformed_events", "duplicate_events", "conflicting_events", "id"),
            ("refs", _REF_FIELDS, refs, "malformed_refs", "duplicate_refs", "conflicting_refs", "identity"),
            ("responses", _RESPONSE_FIELDS, responses, "malformed_responses", "duplicate_responses", "conflicting_responses", "event_id"),
            ("renewals", _RENEWAL_FIELDS, renewals, "malformed_renewals", "duplicate_renewals", "conflicting_renewals", "new_id"),
        ):
            values = journal.get(source_name, ())
            if not isinstance(values, (list, tuple)):
                coverage[malformed_key] += 1
                continue
            for raw in values:
                coverage[source_name + "_seen"] += 1
                projected = _row(raw, fields)
                row_id = _identifier(projected.get(row_id_key)) if projected else None
                if projected is None or row_id is None:
                    coverage[malformed_key] += 1
                    continue
                if source_name == "refs":
                    key = (owner, row_id)
                    # A ref with no verified sender cannot become an exact join.
                    if binding is None:
                        key = (owner, row_id, slot, coverage["malformed_refs"])
                    projected["binding"] = _fingerprint(projected.get("binding"))
                elif source_name == "responses":
                    key = (owner, row_id)
                elif source_name == "renewals":
                    parent = _identifier(projected.get("parent_id"))
                    if parent is None:
                        coverage[malformed_key] += 1
                        continue
                    key = (owner, parent, row_id)
                else:
                    key = (owner, row_id)
                if source_name == "jobs" and projected["kind"] == "message":
                    recipient_jobs.add(key)
                if source_name == "events" and projected["kind"] == "message":
                    recipient_events.add(key)
                    message_events_by_job[(owner, _identifier(projected["job_id"]))].add(key)
                record = _deduplicate(table, key, projected, dup_key, conflict_key, coverage)
                if source_name == "events" and record["ambiguous"]:
                    for copy in (projected, record["row"]):
                        conflicting_event_jobs.add((owner, _identifier(copy["job_id"])))

    # Materialize registration classes once for both aggregate sections.
    registrations = []
    for key, entry in jobs.items():
        row = entry["row"]
        cls = _time_class(row.get("created"), row.get("expires"), begin, end)
        registrations.append({"key": key, "owner": key[0], "row": row,
                              "ambiguous": entry["ambiguous"], "time_class": cls})
        if cls == "in_window":
            coverage["in_window_registrations"] += 1
        elif cls == "carry_in":
            coverage["carry_in_registrations"] += 1
        elif cls == "untimed":
            coverage["untimed_registrations"] += 1
        elif cls == "unknown_bounds":
            coverage["unknown_bound_registrations"] += 1
        else:
            coverage["outside_window_registrations"] += 1

    registration_by_owner_id = {}
    for item in registrations:
        row = item["row"]
        registration_by_owner_id[(item["owner"], row["id"])] = item

    # Correlate each event with exactly one job in its same frozen owner.
    events_by_owner_job = defaultdict(list)
    all_message_events = []
    for key, entry in events.items():
        row = entry["row"]
        job_id = _identifier(row.get("job_id"))
        job = registration_by_owner_id.get((key[0], job_id)) if job_id else None
        candidate = {"key": key, "owner": key[0], "row": row, "job": job,
                     "ambiguous": entry["ambiguous"] or job is None or job["ambiguous"]}
        if (key[0][1] is not None and row.get("kind") == "message"
                and _identifier(row.get("id")) is not None):
            all_message_events.append(candidate)
        if candidate["ambiguous"]:
            coverage["unmapped_events"] += 1
        else:
            events_by_owner_job[(key[0], job_id)].append(row)
            compatible_kind = {"watch": ("source", "lifecycle"), "wake": ("wake", "lifecycle"),
                               "message": ("message", "lifecycle")}.get(job["row"].get("kind"), ())
            if (key[0][0] is not None and key[0][1] is not None and row.get("kind") in compatible_kind
                    and _identifier(row.get("turn_id")) is not None
                    and row.get("start_state") == "started"
                    and row.get("delivery") == "native_queued" and row.get("withdraw_state") != "withdrawn"):
                consumer_turns.add(row["turn_id"])
    coverage["consumer_turn_links"] = len(consumer_turns)

    # Root identity is deliberately exact. Missing root IDs get a private
    # per-registration fallback and cannot merge into another renewal chain.
    roots = {}
    registration_root = {}
    for item in registrations:
        row = item["row"]
        if row.get("kind") not in ("watch", "wake"):
            continue
        root_id = _identifier(row.get("root_id"))
        missing_root = root_id is None
        root_id = root_id if root_id is not None else "\0missing:" + row["id"]
        root_key = (item["owner"], root_id)
        root = roots.setdefault(root_key, {"members": [], "ambiguous": False,
                                          "missing_root": False, "renewal_rows": []})
        root["members"].append(item)
        root["ambiguous"] |= item["ambiguous"] or None in item["owner"][:2]
        root["missing_root"] |= missing_root
        registration_root[item["key"]] = root_key

    # Validate renewal edges; mismatched or incomplete copies are counted but
    # never used to combine owners or imply a successful continuation.
    unresolved_renewal_roots = set()
    for key, entry in renewals.items():
        row = entry["row"]
        owner, parent_id, new_id = key
        parent = registration_by_owner_id.get((owner, parent_id))
        child = registration_by_owner_id.get((owner, new_id))
        parent_expiry = parent["row"].get("expires") if parent is not None else None
        attempt_class = _time_class(row.get("created"), parent_expiry, begin, end)
        if attempt_class == "in_window":
            coverage["renewal_attempts_in_window"] += 1
        elif attempt_class == "carry_in":
            coverage["carry_in_renewal_attempts"] += 1
        elif attempt_class == "untimed":
            coverage["untimed_renewal_attempts"] += 1
        elif attempt_class == "unknown_bounds":
            coverage["unknown_bound_renewal_attempts"] += 1
        else:
            coverage["outside_window_renewal_attempts"] += 1

        parent_root_key = registration_root.get(parent["key"]) if parent is not None else None
        if (entry["ambiguous"] or parent is None
                or parent["row"].get("kind") != "watch"
                or owner[1] is None):
            if parent_root_key is not None:
                unresolved_renewal_roots.add(parent_root_key)
            coverage["unresolved_renewals"] += 1
            continue
        root_key = parent_root_key
        root = roots.get(root_key)
        if root is None:
            coverage["unresolved_renewals"] += 1
            continue
        state = row.get("state")
        edge_valid = (
            state != "done"
            or child is not None
            and child["row"].get("kind") == "watch"
            and child["row"].get("parent_id") == parent_id
            and registration_root.get(child["key"]) == root_key
        )
        if state != "done" and child is not None:
            edge_valid = False
        if (not isinstance(state, str)
                or state not in {"done", "pending", "cancelled", "expired", "interrupted"}):
            edge_valid = False
        if not edge_valid:
            coverage["unresolved_renewals"] += 1
            unresolved_renewal_roots.add(root_key)
        root["renewal_rows"].append({
            "row": row,
            "time_class": attempt_class,
            "status": state if edge_valid else "unknown",
        })

    watch_groups = {name: {key: 0 for key in _WATCH_KEYS} for name in ("watch", "wake")}
    watch_groups["wake"]["due_without_emission"] = {}
    watch_groups["watch"]["delivery_control_at_capture"] = {}
    # Derive renewal leaves within each exact root, then count only roots with
    # an in-window registration or a bounded carry-in candidate.
    for root_key, root in roots.items():
        members = root["members"]
        kinds = {value if isinstance(value, str) else None
                 for value in (item["row"].get("kind") for item in members)}
        group_name = next(iter(kinds)) if len(kinds) == 1 and next(iter(kinds)) in watch_groups else None
        if group_name is None:
            continue
        group = watch_groups[group_name]
        in_window = [item for item in members if item["time_class"] == "in_window"]
        carry_in = [item for item in members if item["time_class"] == "carry_in"]
        untimed = [item for item in members if item["time_class"] in ("untimed", "unknown_bounds")]
        outside = [item for item in members if item["time_class"] == "outside_window"]
        renewal_in_window = [row for row in root["renewal_rows"] if row["time_class"] == "in_window"]
        renewal_carry_in = [row for row in root["renewal_rows"] if row["time_class"] == "carry_in"]
        renewal_untimed = [row for row in root["renewal_rows"] if row["time_class"] == "untimed"]
        renewal_unknown_time = [row for row in root["renewal_rows"] if row["time_class"] == "unknown_bounds"]
        renewal_outside = [row for row in root["renewal_rows"] if row["time_class"] == "outside_window"]
        group["roots_seen"] += 1
        group["registrations_seen"] += len(members)
        group["registrations_in_window"] += len(in_window)
        group["carry_in_registrations"] += len(carry_in)
        group["untimed_registrations"] += sum(item["time_class"] == "untimed" for item in members)
        group["unknown_bound_registrations"] += sum(item["time_class"] == "unknown_bounds" for item in members)
        group["outside_window_registrations"] += len(outside)
        if root["missing_root"]:
            group["missing_root_id_roots"] += 1
        if root["ambiguous"] or len(kinds) != 1 or root_key[0][1] is None:
            group["ambiguous_roots"] += 1
        group["renewals_in_window"] += len(renewal_in_window)
        group["renewals_carry_in"] += len(renewal_carry_in)
        group["renewals_untimed"] += len(renewal_untimed)
        group["renewals_unknown_time"] += len(renewal_unknown_time)
        group["renewals_outside_window"] += len(renewal_outside)
        if in_window or renewal_in_window:
            group["roots_in_window"] += 1
        if carry_in or renewal_carry_in:
            group["carry_in_roots"] += 1
        if (in_window or renewal_in_window) and (carry_in or renewal_carry_in):
            group["roots_with_carry_in_and_new"] += 1
        has_unknown_time = bool(untimed or renewal_untimed or renewal_unknown_time)
        has_any_in_window = bool(in_window or renewal_in_window)
        has_any_carry_in = bool(carry_in or renewal_carry_in)
        if not has_any_in_window and not has_any_carry_in:
            if has_unknown_time:
                group["untimed_roots"] += 1
            elif outside or renewal_outside:
                group["outside_window_roots"] += 1
            continue

        by_id = {item["row"]["id"]: item for item in members}
        children = defaultdict(list)
        for item in members:
            parent_id = _identifier(item["row"].get("parent_id"))
            if parent_id in by_id:
                children[by_id[parent_id]["key"]].append(item["key"])
        leaves = [item for item in members if not children.get(item["key"])]
        leaf = {}
        if len(leaves) == 1 and not (root["ambiguous"] or root["missing_root"]):
            leaf = leaves[0]["row"]
        intent = _known(leaf.get("intent"), _INTENTS)
        group[_intent_key(intent)] += 1

        for attempt in renewal_in_window:
            renewal_status = attempt["status"]
            renewal_key = {
                "done": "renewals_done", "pending": "renewals_pending",
                "cancelled": "renewals_cancelled", "expired": "renewals_expired",
                "interrupted": "renewals_interrupted",
            }.get(renewal_status if isinstance(renewal_status, str) else None,
                  "renewals_unknown")
            group[renewal_key] += 1

        source_rows = [item["row"] for item in members]
        if group_name == "watch":
            source = _known(leaf.get("source_state"), _SOURCE_STATES)
            if source == "unknown":
                group["source_status_unknown"] += 1
            else:
                group["source_status_recorded"] += 1
                group["source_state_" + source] += 1
            control = _known(leaf.get("control_reason"), _CONTROL_REASONS)
            if leaf and leaf["control_reason"] in (None, ""):
                control = "unrecorded"
            _count_path(group["delivery_control_at_capture"], control)
        else:
            due_in_window = False
            for row in source_rows:
                due = _epoch(row.get("due"))
                if due is None:
                    group["wake_due_unknown"] += 1
                elif begin <= due < end:
                    group["wake_due_in_window"] += 1
                    due_in_window = True
                else:
                    group["wake_due_outside_window"] += 1

        root_events = []
        for item in members:
            root_events.extend(events_by_owner_job.get((item["owner"], item["row"]["id"]), ()))
        emission_count = 0
        for event in root_events:
            event_time = _epoch(event.get("created"))
            if event_time is None:
                group["untimed_events"] += 1
                continue
            if not begin <= event_time < end:
                continue
            group["events_in_window"] += 1
            if group_name == "watch" and event.get("kind") == "source":
                emission_count += 1
                group["emissions_in_window"] += 1
            elif group_name == "wake" and event.get("kind") == "wake":
                emission_count += 1
                group["wake_emissions_in_window"] += 1
            elif event.get("kind") == "lifecycle":
                group["lifecycle_events_in_window"] += 1

            group[_delivery_key(event.get("delivery"), prefix="event_delivery")] += 1
            _turn_metrics(group, event, prefix="event_turn")
            _ack_metrics(group, event)

        if group_name == "wake" and emission_count == 0 and due_in_window:
            group["wake_due_without_event_observed"] += 1
            # A wake has one registration; only watches can be renewed.
            exact = bool(leaf) and len(members) == 1 and leaf["parent_id"] is None and leaf["id"] == leaf["root_id"]
            cohort = members[0]["time_class"] if exact else "unknown"
            unresolved = not exact or members[0]["key"] in conflicting_event_jobs
            stage = _wake_stage(root_events, unresolved, begin, end)
            _count_path(group["due_without_emission"], cohort, intent if exact else "unknown", stage)
        if group_name == "watch" and emission_count == 0:
            # Current source status is not a complete history of polling or
            # delivery, so a quiet interval cannot be treated as confirmed.
            group["zero_emissions_unknown_source"] += 1
        if (trace_secret is not None and (has_any_in_window or has_any_carry_in)
                and not any(item["ambiguous"] for item in members)):
            trace_cohort = "in_window" if has_any_in_window else "carry_in"
            trace_case, dated = _watch_trace_case(
                trace_secret, root_key, root, group_name, trace_cohort, leaf, root_events,
                unresolved_renewal_roots, conflicting_event_jobs, begin, end,
            )
            if trace_case is not None:
                watch_trace_eligible += 1
                if trace_case["last_reason"] not in (
                    "owner_binding_unavailable", "thread_provenance_unavailable",
                ):
                    watch_last_dated = _merge_last_dated(watch_last_dated, dated)
                _keep_trace_sample(watch_trace_cases, trace_case, trace_limit)

    # Build exact incoming candidates by recipient event and its journal binding.
    incoming_candidates = defaultdict(list)
    for item in all_message_events:
        event = item["row"]
        recipient_binding = _fingerprint(item["owner"][1])
        event_id = _identifier(event.get("id"))
        if recipient_binding and event_id and event.get("kind") == "message":
            incoming_candidates[(recipient_binding, event_id)].append(item)

    peer_groups = {name: {key: 0 for key in _PEER_KEYS}
                   for name in ("information", "request", "unknown")}
    for group in peer_groups.values():
        for field in ("handoff_at_capture", "start_at_capture", "withdrawal_at_capture"):
            group[field] = {}
    matched_events, matched_jobs = set(), set()
    for key, entry in refs.items():
        ref = entry["row"]
        owner, identity = key[0], key[1]
        sender_binding = _fingerprint(owner[1])
        recipient_binding = _fingerprint(ref.get("binding"))
        if (entry["ambiguous"] or owner[0] is None or ref.get("kind") != "message"
                or sender_binding is None or recipient_binding is None):
            coverage["ambiguous_refs"] += 1
            peer_groups["unknown"]["ambiguous_or_unresolved_refs"] += 1
            if recipient_binding is None:
                coverage["missing_binding_refs"] += 1
            coverage["untimed_unresolved_refs"] += 1
            continue

        candidates = incoming_candidates.get((recipient_binding, identity), [])
        if len(candidates) != 1:
            coverage["unmatched_refs"] += 1
            coverage["untimed_unresolved_refs"] += 1
            peer_groups["unknown"]["ambiguous_or_unresolved_refs"] += 1
            if len(candidates) > 1:
                coverage["ambiguous_refs"] += 1
            continue
        candidate = candidates[0]
        event = candidate["row"]
        job_entry = candidate["job"]
        if (candidate["ambiguous"] or job_entry is None
                or job_entry["ambiguous"] or job_entry["row"].get("kind") != "message"
                or candidate["owner"][0] in (None, owner[0])
                or len(message_events_by_job[job_entry["key"]]) != 1
                or _fingerprint(job_entry["row"].get("sender_binding")) != sender_binding):
            coverage["ambiguous_refs"] += 1
            coverage["untimed_unresolved_refs"] += 1
            peer_groups["unknown"]["ambiguous_or_unresolved_refs"] += 1
            continue
        job = job_entry["row"]
        matched_events.add(candidate["key"])
        matched_jobs.add(job_entry["key"])
        coverage["exact_peer_matches"] += 1
        created_class = _time_class(job.get("created"), job.get("expires"), begin, end)
        kind = job.get("message_kind")
        group_name = kind if kind in ("information", "request") else "unknown"
        group = peer_groups[group_name]
        if trace_secret is not None and created_class in ("in_window", "carry_in"):
            trace_case = _peer_trace_case(
                trace_secret, owner, candidate["owner"], recipient_binding, identity,
                group_name, job, event, responses.get(candidate["key"]), created_class,
                begin, end,
            )
            peer_trace_eligible += 1
            peer_last_dated = _update_last_dated(
                peer_last_dated, trace_case, "peers", begin, end,
            )
            _keep_trace_sample(peer_trace_cases, trace_case, trace_limit)
        if created_class == "in_window":
            coverage["matched_in_window"] = coverage.get("matched_in_window", 0) + 1
            group["registrations_in_window"] += 1
        elif created_class == "carry_in":
            coverage["carry_in_peer_matches"] += 1
            group["carry_in_registrations"] += 1
            continue
        elif created_class == "untimed" or created_class == "unknown_bounds":
            coverage["untimed_matched_refs"] += 1
            group["untimed_registrations"] += 1
            continue
        else:
            coverage["matched_outside_window"] += 1
            group["outside_window_registrations"] += 1
            continue

        group[_delivery_key(event.get("delivery"))] += 1
        _count_path(group["start_at_capture"], _known(event["start_state"], _START_STATES))
        _count_path(group["withdrawal_at_capture"], _known(event["withdraw_state"], _WITHDRAW_STATES))
        _turn_metrics(group, event)
        acknowledged = event.get("acknowledged")
        if type(acknowledged) is int and acknowledged in (0, 1):
            _increment(group, "acknowledged" if acknowledged else "unacknowledged")
        else:
            _increment(group, "acknowledgement_unknown")

        intent = _known(job["intent"], _INTENTS)
        group[_intent_key(intent)] += 1
        stage = _handoff_stage(group_name, group, event, responses.get(candidate["key"]))
        _count_path(group["handoff_at_capture"], intent, stage)

    coverage["recipient_message_events"] = len(recipient_events)
    coverage["unmatched_recipient_events"] = len(recipient_events - matched_events)
    coverage["recipient_message_jobs"] = len(recipient_jobs)
    coverage["unmatched_recipient_jobs"] = len(recipient_jobs - matched_jobs)
    result = {
        "watches": {"coverage": {}, "groups": watch_groups},
        "peers": {"coverage": {}, "groups": peer_groups},
        "consumer_turns": consumer_turns,
    }
    for key in _COVERAGE_KEYS:
        result["watches"]["coverage"][key] = int(coverage.get(key, 0))
        result["peers"]["coverage"][key] = int(coverage.get(key, 0))
    if trace_secret is not None:
        result["receipt_traces"] = {
            "watches": {
                "eligible": watch_trace_eligible,
                "cases": watch_trace_cases,
                "last_dated": watch_last_dated,
            },
            "peers": {
                "eligible": peer_trace_eligible,
                "cases": peer_trace_cases,
                "last_dated": peer_last_dated,
            },
        }
    return result
