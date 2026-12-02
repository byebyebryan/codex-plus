"""Finite vocabularies allowed in aggregate daily-work exports."""

from .daily_audit_monitoring import (
    COVERAGE_KEYS, MONITORING_BREAKDOWN_FIELDS, PEER_GROUP_NAMES, PEER_METRICS,
    WATCH_GROUP_NAMES, WATCH_METRICS,
)
from .daily_audit_routing import COVERAGE_LABELS, GROUP_METRICS, GROUP_NAMES


JOURNAL_FIELDS = frozenset({
    "complete", "roots_seen", "roots_selected", "journals_read", "snapshot_modes", "rows_read", "gaps",
    "legacy", "selected", "archive", "immutable", "wal_snapshot",
    "jobs", "events", "refs", "responses", "renewals",
    "time_limit", "journal_byte_limit", "total_byte_limit", "unsafe_file", "ram_snapshot_unavailable",
    "incomplete_sidecars", "invalid_archive", "invalid_journal", "changed_during_read", "unsupported_schema",
    "journal_row_limit", "total_row_limit", "journal_limit", "unsafe_root", "directory_entry_limit",
    "invalid_lineage", "missing_file", "unavailable_root", "native_index_lookup_error",
})
MONITORING_FIELDS = frozenset((*COVERAGE_KEYS, *PEER_METRICS, *WATCH_METRICS,
                              *PEER_GROUP_NAMES, *WATCH_GROUP_NAMES, *MONITORING_BREAKDOWN_FIELDS))
ROUTING_FIELDS = frozenset((*COVERAGE_LABELS, *GROUP_METRICS, *GROUP_NAMES))
