"""Publish static reports with optional on-demand tmux HTTP hosting."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .config import load
from .hosting import check_delivery, ensure_server, inspect_hosting
from .store import Store


def readable(value):
    if value.get("state") == "exported":
        return (f'Saved {len(value["report_ids"])} report(s) to {value["output"]}.\n'
                f'Extract the ZIP and open index.html. SHA-256 {value["sha256"]}')
    if value.get("mode") == "active" and "impact" in value:
        incoming = value["incoming_bytes"]
        scenario = "existing reports only" if incoming is None else f"one new report of {incoming} bytes"
        projected = value["projected"]
        impact = value["impact"]
        lines = [f'Active cache preview (read-only) at {value["as_of"]}, {scenario}.',
                 f'{len(value["victims"])} would leave. Projected use is {projected["reports"]} reports '
                 f'and {projected["bytes"]} bytes.',
                 f'{impact["affected_reports"]} surviving reports have identified static references.']
        if impact["gaps"]:
            lines.append("Partial scan. Additional links may be affected. " +
                         ", ".join(f"{k}={v}" for k, v in impact["gaps"].items()))
        for row in value["victims"]:
            lines.append(f'{row["title"]} ({row["reason"]}, {row["bytes"]} bytes, source {row["source_status"]}, '
                         f'{len(row["referenced_by"])} referring reports)')
            lines.append(f'  Age or expiry deadline {row["eligible_at"]}')
            lines.append('  ' + row["report_id"])
            for ref in row["referenced_by"]:
                lines.append(f'  {ref["kind"]} from {ref["title"]} ({ref["page"]}, {ref["report_id"]})')
        return "\n".join(lines)
    if "publication" in value:
        status = value["publication"]
        url = value["delivery"].get("verified_short_url") or value.get("url")
        output = [f'{value["title"]} ({status})', url or "Hosting is unconfigured; the report is stored locally."]
        if value["delivery"]["state"] == "unavailable":
            output.append(value["delivery"]["detail"])
        if value.get("server", {}).get("state") == "unavailable":
            output.append("Report stored; server startup failed: " + value["server"]["detail"])
        if value["catalog"]["state"] == "stale":
            output.append("Report stored; catalog update failed: " + value["catalog"]["detail"])
        if value.get("catalog_url"):
            output.append("Report library: " + value["catalog_url"])
        if value.get("project_url"):
            output.append("Project reports: " + value["project_url"])
        retention = value.get("retention")
        if value.get("expires_at"):
            cleanup_note = ("." if isinstance(retention, dict)
                            else " (eligible for owner-scheduled cleanup).")
            output.append("Temporary report deadline: " + value["expires_at"] +
                          cleanup_note)
        if isinstance(retention, dict) and retention.get("eligible_at"):
            output.append(f'Eligible for age-based cleanup from {retention["eligible_at"]}. '
                          "Capacity limits may evict this report sooner.")
        rotation = value.get("rotation")
        if isinstance(rotation, dict):
            evicted = rotation.get("evicted")
            if isinstance(evicted, list):
                output.append(f"Cache rotation evicted {len(evicted)} report(s).")
                for report in evicted:
                    label = report.get("title") or report.get("report_id", "unknown report")
                    output.append(f'  {label} ({report.get("reason", "rotation")})')
            elif any(type(rotation.get(reason)) is int for reason in ("age", "capacity")):
                age = rotation.get("age", 0)
                capacity = rotation.get("capacity", 0)
                output.append(f"Cache rotation evicted {age + capacity} report(s) "
                              f"(age: {age}, capacity: {capacity}).")
        output.append("Report ID: " + value["report_id"])
        return "\n".join(output)
    if "reports" in value:
        lines = []
        if value.get("catalog_url"):
            lines.append("Report library: " + value["catalog_url"])
        if value.get("project_url"):
            lines.append("Project reports: " + value["project_url"])
        if not value["reports"]:
            lines.append("No published reports.")
        for row in value["reports"]:
            lines.extend((row["title"], row.get("url") or row["report_id"]))
            retention = row.get("retention")
            eligible_at = retention.get("eligible_at") if isinstance(retention, dict) else None
            if eligible_at:
                lines.append(f'Eligible for age-based cleanup from {eligible_at}. '
                             "Capacity limits may evict this report sooner.")
            elif row.get("expires_at"):
                lines.append(f'Eligible for cleanup from {row["expires_at"]}')
        return "\n".join(lines)
    return json.dumps(value, indent=2, ensure_ascii=False)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--data-root", type=Path, help="Explicit isolated store override")
    parser.add_argument("--json", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    publish = commands.add_parser("publish"); publish.add_argument("--source", type=Path, required=True)
    publish.add_argument("--title", required=True); publish.add_argument("--entrypoint"); publish.add_argument("--project")
    publish.add_argument("--check-delivery", action="store_true")
    publish.add_argument("--expires-at", help="Explicit UTC-offset ISO deadline for an authorized temporary report")
    get = commands.add_parser("get"); get.add_argument("report_id"); get.add_argument("--check-delivery", action="store_true")
    export = commands.add_parser("export", help="Save selected snapshots in a local ZIP with an offline index")
    export.add_argument("report_id")
    export.add_argument("--include", action="append", default=[], metavar="REPORT_ID",
                        help="Also include this exact report and relocate links to it. Repeat for more reports")
    export.add_argument("--output", type=Path, required=True, help="New absolute ZIP path outside the report store")
    listing = commands.add_parser("list"); listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--cursor"); listing.add_argument("--project")
    delete = commands.add_parser("delete"); delete.add_argument("report_id")
    doctor = commands.add_parser("doctor"); doctor.add_argument("--check-hosting", action="store_true")
    repair = commands.add_parser("repair"); repair.add_argument("--apply", action="store_true")
    expire = commands.add_parser("expire", help="Inspect or remove temporary reports past their deadline")
    expire.add_argument("--limit", type=int, default=100, help="Maximum records to inspect (default: 100; maximum: 200)")
    expire.add_argument("--apply", action="store_true", help="Delete eligible temporary snapshots")
    preview = commands.add_parser("cache-preview", help="Preview activation or inspect active cache rotation read-only")
    preview.add_argument("--incoming-bytes", type=int, help="Active cache only. Simulate one new report of this size")
    preview.add_argument("--as-of", help="Active cache only. Simulate a future ISO timestamp with timezone offset")
    activate = commands.add_parser("cache-activate", help="Activate cache rotation after reviewing its exact plan")
    activate.add_argument("--expected-plan", required=True, help="Plan digest returned by cache-preview")
    commands.add_parser("cache-deactivate", help="Disable cache rotation while keeping the store compatible")
    commands.add_parser("catalog-rebuild")
    args = parser.parse_args(argv)
    try:
        config = load(args.config, data_root=args.data_root)
        store = Store(config)
        if args.command == "publish":
            value = store.publish(args.source, args.title, entrypoint=args.entrypoint, project=args.project,
                                  expires_at=args.expires_at)
            serving = ensure_server(store.config, args.config)
            if serving is not None: value["server"] = serving
        elif args.command == "get": value = store.get(args.report_id)
        elif args.command == "export": value = store.export(args.report_id, args.output, include=args.include)
        elif args.command == "list": value = store.list(limit=args.limit, cursor=args.cursor, project=args.project)
        elif args.command == "delete": value = store.delete(args.report_id)
        elif args.command == "doctor":
            value = store.doctor()
            if args.check_hosting: value["hosting"] = inspect_hosting(store.config)
        elif args.command == "repair": value = store.repair(apply=args.apply)
        elif args.command == "expire": value = store.expire(apply=args.apply, limit=args.limit)
        elif args.command == "cache-preview":
            value = store.preview_rotation(incoming_bytes=args.incoming_bytes, as_of=args.as_of)
        elif args.command == "cache-activate": value = store.activate_rotation(args.expected_plan)
        elif args.command == "cache-deactivate": value = store.deactivate_rotation()
        else:
            if not store.initialized(): raise ValueError("report store is absent")
            with store.locked(): value = {"catalog": store.rebuild()}
        if getattr(args, "check_delivery", False):
            value["delivery"] = check_delivery(store, value)
        print(json.dumps(value, ensure_ascii=False) if args.json else readable(value))
        if args.command == "expire" and (value.get("failures")
                or (args.apply and value.get("catalog", {}).get("state") == "stale")):
            return 1
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        print(json.dumps({"error": str(error)[:1024]}) if args.json else "Report error: " + str(error), file=sys.stderr)
        return 1
