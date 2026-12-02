from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codex_plus.daily_audit_monitoring import audit_monitoring


START = datetime.fromtimestamp(1000, timezone.utc)
STOP = datetime.fromtimestamp(2000, timezone.utc)
SENDER_THREAD = "sender-thread"
RECIPIENT_THREAD = "recipient-thread"
SENDER = hashlib.sha256(b"canonical sender owner").hexdigest()
RECIPIENT = hashlib.sha256(b"canonical recipient owner").hexdigest()
OTHER_RECIPIENT = hashlib.sha256(b"another recipient owner").hexdigest()
ROLLED = hashlib.sha256(b"rolled owner binding").hexdigest()


def journal(thread, binding, lineage="selected", *, jobs=(), events=(), refs=(),
            responses=(), renewals=()):
    return {
        "thread_id": thread, "binding": binding, "lineage": lineage,
        "jobs": list(jobs), "events": list(events), "refs": list(refs),
        "responses": list(responses), "renewals": list(renewals),
    }


def job(identity, kind, created, expires, **changes):
    row = {
        "id": identity, "kind": kind, "intent": "active", "created": created,
        "expires": expires, "due": None, "parent_id": None, "root_id": identity,
        "source_state": "none" if kind != "watch" else "running",
        "control_reason": None, "source_kind": None,
        "message_kind": None, "sender_binding": None, "event_count": 0,
        "notice_count": 0,
    }
    row.update(changes)
    return row


def event(identity, job_id, kind, created, **changes):
    row = {
        "id": identity, "job_id": job_id, "kind": kind, "created": created,
        "expires": 1900, "delivery": "native_queued", "start_state": "started",
        "turn_id": None, "turn_outcome": None, "acknowledged": 0,
        "withdraw_state": "none",
    }
    row.update(changes)
    return row


class DailyAuditMonitoringTests(unittest.TestCase):
    def test_watch_renewal_chain_carry_in_unknown_quiet_and_unrelated_registration(self):
        parent = job("watch-parent", "watch", 900, 1500, intent="replaced",
                     root_id="watch-root", source_state="stopped", source_kind="peer")
        child = job("watch-child", "watch", 1200, 1800, parent_id="watch-parent",
                    root_id="watch-root", source_state="completed", source_kind="peer",
                    intent="completed")
        quiet = job("quiet-watch", "watch", 1300, 1900, source_state="lost",
                    source_kind="unknown", control_reason="source_unavailable")
        cancelled = job("cancelled-watch", "watch", 1400, 1900, intent="cancelled",
                        source_state="stopped", source_kind="peer")
        expired = job("expired-watch", "watch", 1450, 1900, intent="expired",
                      source_state="completed", source_kind="command")
        unrelated = job("outside-watch", "watch", 2100, 2600, source_state="stopped",
                        intent="cancelled", source_kind="peer")
        emission = event("watch-event", "watch-child", "source", 1400,
                         turn_id="watch-turn", turn_outcome="completed", acknowledged=1)
        renewal = {"parent_id": "watch-parent", "new_id": "watch-child",
                   "created": 1190, "state": "done"}
        result = audit_monitoring([
            journal("watch-thread", SENDER, jobs=[parent, child, quiet, cancelled, expired, unrelated],
                    events=[emission], renewals=[renewal]),
        ], START, STOP)

        watch = result["watches"]["groups"]["watch"]
        self.assertEqual(watch["roots_with_carry_in_and_new"], 1)
        self.assertEqual(watch["renewals_done"], 1)
        self.assertEqual(watch["emissions_in_window"], 1)
        self.assertEqual(watch["job_intent_completed"], 1)
        self.assertEqual(watch["zero_emissions_unknown_source"], 3)
        self.assertEqual(watch["source_status_recorded"], 4)
        self.assertEqual(watch["source_status_unknown"], 0)
        self.assertEqual(watch["source_state_lost"], 1)
        self.assertEqual(watch["job_intent_cancelled"], 1)
        self.assertEqual(watch["job_intent_expired"], 1)
        self.assertEqual(watch["outside_window_roots"], 1)
        self.assertEqual(result["consumer_turns"], {"watch-turn"})

    def test_source_snapshot_delivery_control_and_quiet_intervals_are_independent(self):
        rows = [
            job("watch-ready", "watch", 1000, 1900, source_state="running", control_reason="ready"),
            job("watch-held", "watch", 1000, 1900, source_state="running", control_reason="goal_blocked"),
            job("watch-lost", "watch", 1100, 1900, source_state="lost", intent="expired"),
            job("watch-error", "watch", 1200, 1900, source_state="error", intent="cancelled"),
            job("watch-unknown", "watch", 1300, 1900, source_state="unknown", control_reason="ready"),
        ]
        watch = audit_monitoring([journal("watch-thread", SENDER, jobs=rows)],
                                 START, STOP)["watches"]["groups"]["watch"]
        self.assertEqual(watch["source_status_recorded"], 4)
        self.assertEqual(watch["source_status_unknown"], 1)
        self.assertEqual(watch["source_state_running"], 2)
        self.assertEqual(watch["source_state_lost"], 1)
        self.assertEqual(watch["source_state_error"], 1)
        self.assertEqual(watch["job_intent_expired"], 1)
        self.assertEqual(watch["job_intent_cancelled"], 1)
        self.assertEqual(watch["delivery_control_at_capture"], {"ready": 2, "goal_blocked": 1, "unrecorded": 2})
        self.assertEqual(watch["zero_emissions_unknown_source"], 5)

    def test_identical_watch_rows_deduplicate_but_owner_rollover_does_not_join(self):
        old = job("rollover-watch", "watch", 900, 1500, source_state="stopped",
                  source_kind="peer", intent="replaced")
        new_owner_child = job("rollover-child", "watch", 1200, 1800,
                              parent_id="rollover-watch", root_id="same-root",
                              source_state="running", source_kind="peer")
        old["root_id"] = "same-root"
        result = audit_monitoring([
            journal("watch-thread", SENDER, jobs=[old]),
            journal("watch-thread", SENDER, "archive", jobs=[old]),
            journal("watch-thread", ROLLED, jobs=[new_owner_child]),
        ], START, STOP)
        watch = result["watches"]["groups"]["watch"]
        self.assertEqual(result["watches"]["coverage"]["duplicate_jobs"], 1)
        self.assertEqual(watch["roots_seen"], 2)
        self.assertEqual(watch["roots_with_carry_in_and_new"], 0)
        self.assertEqual(watch["carry_in_roots"], 1)
        self.assertEqual(watch["roots_in_window"], 1)

    def test_wakeups_distinguish_due_events_from_due_without_observed_event(self):
        emitted = job("wake-emitted", "wake", 1100, 1900, due=1500, intent="completed")
        quiet = job("wake-quiet", "wake", 1200, 1900, due=1700, intent="expired")
        callback = event("wake-event", "wake-emitted", "wake", 1501,
                         turn_id="wake-turn", turn_outcome=None, acknowledged=1)
        result = audit_monitoring([
            journal("wake-thread", SENDER, jobs=[emitted, quiet], events=[callback]),
        ], START, STOP)
        wake = result["watches"]["groups"]["wake"]
        self.assertEqual(wake["wake_due_in_window"], 2)
        self.assertEqual(wake["wake_emissions_in_window"], 1)
        self.assertEqual(wake["wake_due_without_event_observed"], 1)
        self.assertEqual(wake["due_without_emission"], {"in_window": {"expired": {"registration_only": 1}}})
        self.assertEqual(wake["source_status_unknown"], 0)
        self.assertEqual(wake["zero_emissions_unknown_source"], 0)
        self.assertEqual(result["consumer_turns"], {"wake-turn"})

    def test_due_wake_joint_stage_keeps_carry_in_incarnations_and_cutoff(self):
        carry = job("carried", "wake", 999, 1900, due=1000, intent="expired")
        cancelled = job("cancelled", "wake", 1000, 2300, due=1500, intent="cancelled")
        later = job("late", "wake", 1500, 2300, due=1900, intent="completed")
        conflict = job("conflict", "wake", 1500, 2300, due=1999)
        outside = job("outside", "wake", 1500, 2300, due=2000)
        projected = [
            journal("wake-thread", SENDER, jobs=[carry, cancelled, later, conflict, outside],
                    events=[event("notice", "carried", "lifecycle", 1300),
                            event("after", "late", "wake", 2000),
                            event("duplicate", "conflict", "wake", 1999)]),
            journal("wake-thread", SENDER, "archive", jobs=[carry],
                    events=[event("duplicate", "conflict", "wake", 2001)]),
            journal("wake-thread", ROLLED, jobs=[carry]),
        ]
        wake = audit_monitoring(projected, START, STOP)["watches"]["groups"]["wake"]
        self.assertEqual(wake["wake_due_in_window"], 5)
        self.assertEqual(wake["wake_due_outside_window"], 1)
        self.assertEqual(wake["wake_due_without_event_observed"], 5)
        self.assertEqual(wake["due_without_emission"], {
            "carry_in": {"expired": {"lifecycle_in_window": 1, "registration_only": 1}},
            "in_window": {"active": {"event_evidence_unresolved": 1}, "cancelled": {"registration_only": 1},
                          "completed": {"wake_emitted_after_cutoff": 1}},
        })

    def test_failed_renewal_attempt_is_counted_without_a_successor_job(self):
        parent = job("renewal-parent", "watch", 900, 1500, root_id="renewal-root",
                     intent="expired", source_state="stopped", source_kind="command")
        attempt = {"parent_id": "renewal-parent", "new_id": "not-created",
                   "created": 1300, "state": "expired"}
        result = audit_monitoring([
            journal("watch-thread", SENDER, jobs=[parent], renewals=[attempt]),
        ], START, STOP)
        watch = result["watches"]["groups"]["watch"]
        self.assertEqual(watch["renewals_in_window"], 1)
        self.assertEqual(watch["renewals_expired"], 1)
        self.assertEqual(watch["job_intent_expired"], 1)
        self.assertEqual(result["watches"]["coverage"]["unresolved_renewals"], 0)

    def test_peer_response_requires_acknowledged_admission_and_exact_native_turn(self):
        jobs = [
            job("unacked-job", "message", 1400, 1900, message_kind="request",
                sender_binding=SENDER),
            job("mismatch-job", "message", 1500, 1900, message_kind="request",
                sender_binding=SENDER),
        ]
        events = [
            event("unacked-event", "unacked-job", "message", 1400,
                  turn_id="turn-unacked", acknowledged=0),
            event("mismatch-event", "mismatch-job", "message", 1500,
                  turn_id="turn-event", acknowledged=1),
        ]
        refs = [
            {"kind": "message", "identity": "unacked-event", "binding": RECIPIENT},
            {"kind": "message", "identity": "mismatch-event", "binding": RECIPIENT},
        ]
        responses = [
            {"event_id": "unacked-event", "turn_id": "turn-unacked", "outcome": "accepted"},
            {"event_id": "mismatch-event", "turn_id": "different-turn", "outcome": "accepted"},
        ]
        result = audit_monitoring([
            journal(SENDER_THREAD, SENDER, refs=refs),
            journal(RECIPIENT_THREAD, RECIPIENT, jobs=jobs, events=events,
                    responses=responses),
        ], START, STOP)
        request = result["peers"]["groups"]["request"]
        self.assertEqual(request["request_accepted"], 0)
        self.assertEqual(request["response_unknown"], 2)
        self.assertEqual(request["response_turn_mismatch"], 1)
        self.assertEqual(request["handoff_at_capture"],
                         {"active": {"turn_linked_unacknowledged": 1, "turn_linked_acknowledged": 1}})

    def test_exact_peer_matches_are_timed_by_registration_and_acceptance_is_not_fulfillment(self):
        request_a = job("request-a", "message", 1500, 1900, message_kind="request",
                        sender_binding=SENDER)
        request_b = job("request-b", "message", 1600, 1950, message_kind="request",
                        sender_binding=SENDER)
        carry_in = job("request-carry", "message", 900, 1800, message_kind="request",
                       sender_binding=SENDER)
        untimed = job("request-untimed", "message", None, None, message_kind="request",
                      sender_binding=SENDER)
        sender_refs = [
            {"kind": "message", "identity": "event-a", "binding": RECIPIENT},
            {"kind": "message", "identity": "event-b", "binding": RECIPIENT},
            {"kind": "message", "identity": "event-carry", "binding": RECIPIENT},
            {"kind": "message", "identity": "event-untimed", "binding": RECIPIENT},
        ]
        recipient_jobs = [request_a, request_b, carry_in, untimed]
        recipient_events = [
            event("event-a", "request-a", "message", 1500, turn_id="turn-a", acknowledged=1),
            event("event-b", "request-b", "message", 1600, turn_id="turn-b", acknowledged=1),
            event("event-carry", "request-carry", "message", 950, turn_id="turn-c", acknowledged=1),
            event("event-untimed", "request-untimed", "message", None, turn_id="turn-u", acknowledged=1),
        ]
        recipient_responses = [
            {"event_id": "event-a", "turn_id": "turn-a", "outcome": "accepted"},
            {"event_id": "event-b", "turn_id": "turn-b", "outcome": "declined"},
            {"event_id": "event-carry", "turn_id": "turn-c", "outcome": "accepted"},
            {"event_id": "event-untimed", "turn_id": "turn-u", "outcome": "accepted"},
        ]
        result = audit_monitoring([
            journal(SENDER_THREAD, SENDER, refs=sender_refs),
            journal(SENDER_THREAD, SENDER, "archive", refs=sender_refs[:2]),
            journal(RECIPIENT_THREAD, RECIPIENT, jobs=recipient_jobs,
                    events=recipient_events, responses=recipient_responses),
            journal(RECIPIENT_THREAD, RECIPIENT, "archive", jobs=recipient_jobs[:2],
                    events=recipient_events[:2], responses=recipient_responses[:2]),
        ], START, STOP)

        coverage = result["peers"]["coverage"]
        request = result["peers"]["groups"]["request"]
        self.assertEqual(coverage["exact_peer_matches"], 4)
        self.assertEqual(coverage["duplicate_refs"], 2)
        self.assertEqual(coverage["duplicate_events"], 2)
        self.assertEqual(coverage["untimed_matched_refs"], 1)
        self.assertEqual(coverage["carry_in_peer_matches"], 1)
        self.assertEqual(request["registrations_in_window"], 2)
        self.assertEqual(request["carry_in_registrations"], 1)
        self.assertEqual(request["untimed_registrations"], 1)
        self.assertEqual(request["request_accepted"], 1)
        self.assertEqual(request["request_declined"], 1)
        self.assertEqual(request["turn_linked"], 2)
        self.assertEqual(request["turn_unknown"], 2)
        self.assertEqual(request["turn_completed"], 0)
        self.assertEqual(request["handoff_at_capture"], {"active": {"request_accepted": 1, "request_declined": 1}})
        self.assertNotIn("fulfilled", request)
        self.assertEqual(result["consumer_turns"], {"turn-a", "turn-b", "turn-c", "turn-u"})

    def test_peer_queue_withdrawal_and_acknowledgment_require_compatible_fields(self):
        fixtures = {
            "queued": dict(start_state="pending"),
            "withdrawn": dict(start_state="withdrawn", withdraw_state="withdrawn"),
            "absent": dict(start_state="not_in_queue", withdraw_state="not_pending"),
            "uncertain": dict(start_state="unknown", withdraw_state="unknown"),
            "admitting": dict(delivery="dispatching", start_state="pending"),
            "started": dict(start_state="started", turn_id="started-turn", withdraw_state="consumed"),
            "manual-ack": dict(start_state="pending", acknowledged=1),
            "contradiction": dict(start_state="started", turn_id="contradictory-turn",
                                  acknowledged=1, withdraw_state="withdrawn"),
        }
        jobs = [job(name, "message", 1200, 1700, message_kind="request", intent="expired", sender_binding=SENDER)
                for name in fixtures]
        events = [event("event-" + name, name, "message", 1300, **fields) for name, fields in fixtures.items()]
        refs = [dict(kind="message", identity=row["id"], binding=RECIPIENT) for row in events]
        jobs.append(job("orphan-job", "message", 1500, 1800, sender_binding=SENDER))
        events.append(event("orphan-event", "no-job", "message", 1600))
        response = dict(event_id="event-contradiction", turn_id="contradictory-turn", outcome="accepted")
        result = audit_monitoring([
            journal(SENDER_THREAD, SENDER, refs=refs),
            journal(RECIPIENT_THREAD, RECIPIENT, jobs=jobs, events=events, responses=[response]),
            journal(RECIPIENT_THREAD, RECIPIENT, "archive", jobs=jobs, events=events),
        ], START, STOP)
        coverage = result["peers"]["coverage"]
        request = result["peers"]["groups"]["request"]
        self.assertEqual(request["handoff_at_capture"], {"expired": {
            "queued_start_pending": 1, "withdrawal_recorded": 1, "withdrawal_not_pending": 1,
            "withdrawal_unknown": 1, "delivery_dispatching": 1, "turn_linked_unacknowledged": 1,
            "acknowledged_without_linked_turn": 1, "incompatible_or_unknown": 1,
        }})
        self.assertEqual(request["start_at_capture"]["started"], 2)
        self.assertEqual(request["withdrawal_at_capture"]["withdrawn"], 2)
        self.assertEqual(request["request_accepted"], 0)
        self.assertEqual(request["turn_linked"], 1)
        self.assertEqual(result["consumer_turns"], {"started-turn"})
        self.assertEqual(coverage["recipient_message_jobs"], 9)
        self.assertEqual(coverage["recipient_message_events"], 9)
        self.assertEqual(coverage["unmatched_recipient_jobs"], 1)
        self.assertEqual(coverage["unmatched_recipient_events"], 1)

    def test_conflicting_and_unrelated_peer_handoffs_remain_ambiguous(self):
        exact_job = job("exact-job", "message", 1400, 1900, message_kind="information",
                        sender_binding=SENDER)
        exact_event = event("exact-event", "exact-job", "message", 1450,
                            turn_id="exact-turn", acknowledged=1)
        unrelated_job = job("unrelated-job", "message", 1450, 1900, message_kind="request",
                            sender_binding=ROLLED)
        unrelated_event = event("unrelated-event", "unrelated-job", "message", 1450,
                                turn_id="unrelated-turn")
        conflict_a = job("conflict-a", "message", 1450, 1900, message_kind="request",
                         sender_binding=SENDER)
        conflict_b = job("conflict-b", "message", 1450, 1900, message_kind="request",
                         sender_binding=SENDER)
        result = audit_monitoring([
            journal(SENDER_THREAD, SENDER, refs=[
                {"kind": "message", "identity": "exact-event", "binding": RECIPIENT},
                {"kind": "message", "identity": "unrelated-event", "binding": OTHER_RECIPIENT},
                {"kind": "message", "identity": "conflicting-event", "binding": RECIPIENT},
                {"kind": "message", "identity": "conflicting-event", "binding": OTHER_RECIPIENT},
                {"kind": "message", "identity": "ambiguous-event", "binding": RECIPIENT},
                {"kind": "message", "identity": "missing-event", "binding": RECIPIENT},
            ]),
            journal(RECIPIENT_THREAD, RECIPIENT, jobs=[exact_job, conflict_a, conflict_b],
                    events=[exact_event,
                            event("conflicting-event", "conflict-a", "message", 1450),
                            event("conflicting-event", "conflict-b", "message", 1450),
                            event("ambiguous-event", "conflict-a", "message", 1450),
                            event("ambiguous-event", "conflict-b", "message", 1450)]),
            journal("other-recipient", OTHER_RECIPIENT, jobs=[unrelated_job],
                    events=[unrelated_event]),
        ], START, STOP)
        coverage = result["peers"]["coverage"]
        self.assertEqual(coverage["exact_peer_matches"], 1)
        self.assertEqual(coverage["conflicting_refs"], 1)
        self.assertEqual(coverage["conflicting_events"], 2)
        self.assertEqual(coverage["ambiguous_refs"], 3)
        self.assertEqual(coverage["unmatched_refs"], 1)
        self.assertEqual(coverage["untimed_unresolved_refs"], 4)
        self.assertEqual(result["peers"]["groups"]["information"]["registrations_in_window"], 1)
        self.assertEqual(result["peers"]["groups"]["request"]["registrations_in_window"], 0)
        self.assertEqual(coverage["unmatched_recipient_events"], 3)
        self.assertEqual(coverage["unmatched_recipient_jobs"], 3)


if __name__ == "__main__":
    unittest.main()
