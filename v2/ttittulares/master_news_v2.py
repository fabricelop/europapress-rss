"""Read-only projection of verified radar stories into one news feed.

There is no editorial job, ChatGPT session, image or revision in this feed.
Only a radar event with four independent general-source families can enter.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .selection_v1_parity_v2 import same_editorial_fact
from .identity_v2 import radar_anchor_match

RETENTION_DAYS = 30
MIN_FAMILIES = 4


def _when(raw):
    if not isinstance(raw, str):
        return None
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value.astimezone(timezone.utc) if value.tzinfo else None


def _sources(event):
    sources = {}
    for appearance in event.get("appearances") or []:
        if appearance.get("source_type") != "general":
            continue
        family = appearance.get("source_family")
        url = appearance.get("url")
        if not family or not isinstance(url, str) or not url.startswith("https://"):
            continue
        # One representative article per independent family.
        sources.setdefault(family, {
            "source": appearance.get("source"),
            "family": family,
            "title": appearance.get("title"),
            "url": url,
            "published_at": appearance.get("published_at"),
        })
    return list(sources.values())


def corroborated_radar_duplicate(candidate, prior):
    """Strong independent evidence before withholding a NEW visible identity.
    Both events remain intact in the durable radar ledger.
    """
    if not radar_anchor_match(candidate["title"], prior["title"]):
        return False
    new_families = {s["family"] for s in candidate["sources"]
                    if radar_anchor_match(s.get("title"), prior["title"], 0.80)}
    old_families = {s["family"] for s in prior["sources"]
                    if radar_anchor_match(s.get("title"), candidate["title"], 0.65)}
    return len(new_families) >= 3 and len(old_families) >= 2


def project_master_news(radar_state, *, now=None, previous_master=None):
    """Return a deterministic, 30-day master list from proven radar events.

    Every scan recomputes this projection from the durable radar history.
    Publication/suppression controls belong to the serving DB, not this feed.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("NOW_MUST_BE_TIMEZONE_AWARE")
    current = current.astimezone(timezone.utc)
    cutoff = current - timedelta(days=RETENTION_DAYS)
    items = radar_state.get("items") or {}
    if not isinstance(items, dict):
        raise ValueError("RADAR_ITEMS_MUST_BE_MAPPING")
    candidates = []
    for event_id, event in items.items():
        if event.get("status") != "eligible" or event.get("event_id") != event_id:
            continue
        verified_at = _when(event.get("eligible_at"))
        if not verified_at or not cutoff <= verified_at <= current:
            continue
        if int(event.get("source_count") or 0) < MIN_FAMILIES:
            continue
        # Radar already required corroborating, independent headlines when
        # setting 'eligible'. Re-checking combinations every poll is wasteful.
        sources = _sources(event)
        if len(sources) < MIN_FAMILIES:
            continue
        candidates.append({
            "id": event_id,
            "title": event.get("canonical_title") or "",
            "url": event.get("canonical_url") or sources[0]["url"],
            "first_seen_at": event.get("first_seen_at"),
            "verified_at": event.get("eligible_at"),
            "last_seen_at": event.get("last_seen_at"),
            "source_count": len(sources),
            "sources": sources,
        })
    # Keep the first verified version of the same fact as the stable identity.
    candidates.sort(key=lambda item: (item["verified_at"], item["id"]))
    if previous_master is None:
        # Legacy projections and previews retain their historical behavior.
        selected = []
        for item in candidates:
            when = _when(item["verified_at"])
            duplicate = False
            for prior in reversed(selected):
                if when - _when(prior["verified_at"]) > timedelta(hours=48):
                    break
                if (same_editorial_fact(item["title"], prior["title"])
                        or (item["url"] and item["url"] == prior["url"])):
                    duplicate = True
                    break
            if not duplicate:
                selected.append(item)
        selected.reverse()
    else:
        # Already visible IDs can carry private R/PU/suppression flags. Never
        # consolidate them retrospectively. Normal retention/quorum still apply.
        protected = {row["id"] for row in previous_master["items"]}
        selected = [row for row in candidates if row["id"] in protected]
        for item in candidates:
            if item["id"] in protected:
                continue
            when = _when(item["verified_at"])
            duplicate = any(
                abs(when - _when(prior["verified_at"])) <= timedelta(hours=48)
                and (same_editorial_fact(item["title"], prior["title"])
                     or (item["url"] and item["url"] == prior["url"])
                     or corroborated_radar_duplicate(item, prior))
                for prior in selected)
            if not duplicate:
                selected.append(item)
        selected.sort(key=lambda item: (item["verified_at"], item["id"]), reverse=True)
    return {
        "schema_version": 1,
        "project": "ttittulares-v2",
        "kind": "master_news",
        "observed_at": radar_state.get("observed_at"),
        "retention_days": RETENTION_DAYS,
        "minimum_independent_families": MIN_FAMILIES,
        "count": len(selected),
        "items": selected,
    }


def stamp_master_arrivals(master, previous, *, committed_at):
    """Stamp newly visible news at durable feed publication, not source date."""
    if committed_at.tzinfo is None or committed_at.utcoffset() is None:
        raise ValueError("NEWS_ARRIVAL_CLOCK_INVALID")
    at = committed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    old_by_id = {row["id"]: row for row in previous["items"]}
    rows = []
    for row in master["items"]:
        old = old_by_id.get(row["id"])
        if old is not None:
            value = old.get("arrived_at")
            arrival = value if _when(value) else old["verified_at"]
            origin = old.get("arrival_source") if _when(value) else "legacy_verification"
            if origin not in ("feed_commit", "legacy_verification"):
                origin = "legacy_verification"
        else:
            arrival, origin = at, "feed_commit"
        rows.append({**row, "arrived_at": arrival, "arrival_source": origin})
    rows.sort(key=lambda row: (_when(row["arrived_at"]), row["id"]), reverse=True)
    return {**master, "items": rows}
