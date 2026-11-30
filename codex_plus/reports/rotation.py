"""Pure retention and capacity planning for an opted-in report cache."""

from datetime import datetime, timedelta, timezone


def eligible_at(record, max_age_days):
    published = datetime.fromisoformat(record["created_at"]).astimezone(timezone.utc)
    age = published + timedelta(days=max_age_days)
    deadline = record["snapshot"].get("expires_at")
    age = age.isoformat(timespec="microseconds")
    return min(age, deadline) if deadline is not None else age


def byte_count(record):
    return sum(file["bytes"] for file in record["snapshot"]["files"].values())


def plan(config, inventory, status, now, last_view, *, incoming_bytes=None):
    """Select age victims first and use LRU only when hard capacity is exceeded."""
    counts = status["reports"]
    sizes = status["bytes"]
    count = counts["used"] + counts["reserved"] + (incoming_bytes is not None)
    size = sizes["used"] + sizes["reserved"] + (incoming_bytes or 0)
    victims = []

    def select(record, reason):
        nonlocal count, size
        amount = byte_count(record)
        victims.append({"report_id": record["report_id"], "created_at": record["created_at"],
                        "reason": reason, "bytes": amount})
        count -= 1
        size -= amount

    published = [r for r in inventory if r["state"] == "published"]
    age_order = sorted(published, key=lambda r: (eligible_at(r, config.max_report_age_days), r["report_id"]))
    retained = []
    for record in age_order:
        if eligible_at(record, config.max_report_age_days) <= now:
            select(record, "age")
        else:
            retained.append(record)

    count_limit, size_limit = counts["limit"], sizes["limit"]
    if count > count_limit or size > size_limit:
        count_target = max(incoming_bytes is not None, count_limit - (count_limit + 19) // 20)
        size_target = max(incoming_bytes or 0, size_limit - (size_limit + 19) // 20)
        for record in sorted(retained, key=lambda r: (last_view(r), r["created_at"], r["report_id"])):
            if count <= count_target and size <= size_target:
                break
            select(record, "capacity")
    if count > count_limit or size > size_limit:
        raise ValueError("report cache cannot fit within its hard limits; inspect doctor/repair")
    return {"victims": victims, "projected": {"reports": count, "bytes": size},
            "limits": {"reports": count_limit, "bytes": size_limit, "max_age_days": config.max_report_age_days}}
