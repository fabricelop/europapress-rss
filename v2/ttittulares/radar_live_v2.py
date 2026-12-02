#!/usr/bin/env python3
"""Independent news radar clock, with an editorial-free verified master feed."""
from __future__ import annotations

import argparse
import copy
import os
from datetime import datetime, timezone

from .radar_archive_v2 import archive_expired_events
from .master_news_v2 import project_master_news, stamp_master_arrivals
from .radar_ingest_v2 import ingest_scan
from .radar_snapshot_v2 import BRANCH, PREFIX, encode, sha256
from .radar_store_v2 import (Conflict, GitHubStore, RADAR_LIVE_BRANCH,
                             StoreError, UncertainCommit)
from .source_fetch_v2 import fetch_all_sources

RADAR_PATH = PREFIX + "state/radar/current.json"
HEALTH_PATH = PREFIX + "state/radar/source-health.json"
SUMMARY_PATH = PREFIX + "state/radar/live-summary.json"
MASTER_PATH = PREFIX + "state/radar/master-news.json"
INDEX_PATH = PREFIX + "state/news-index.json"


def compact_radar_coverage(health, observed_at):
    """Same-scan coverage, no extra requests, internal URLs or raw errors."""
    if not isinstance(health, dict) or health.get("updated_at") != observed_at:
        return None
    rows = health.get("sources")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 100:
        return None
    sources = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            return None
        name, family, kind, state = (row.get(k) for k in ("source", "family", "type", "state"))
        if (not all(isinstance(v, str) and 0 < len(v) <= 120 for v in (name, family))
                or name in seen or kind not in ("general", "sport", "discovery", "social")
                or state not in ("ok", "degraded", "failed", "not_checked")
                or row.get("ok") is not (state == "ok")):
            return None
        seen.add(name)
        sources.append({"name": name, "family": family, "type": kind, "state": state,
                        "fallback": state == "ok" and row.get("fallback_used") is True})
    general = [r for r in sources if r["type"] == "general"]
    healthy = [r for r in general if r["state"] == "ok"]
    minimum = health.get("minimum_healthy_general_sources")
    if (not general or type(minimum) is not int or not 1 <= minimum <= len(general)
            or health.get("configured_general_sources") != len(general)
            or health.get("healthy_general_sources") != len(healthy)
            or health.get("healthy_general_families") != len({r["family"] for r in healthy})):
        return None
    return {"schema_version": 1, "observed_at": observed_at,
            "minimum_general_sources": minimum, "sources": sources}


def persist_live(fetch_result, radar_store, editorial_store, *, now, max_attempts=4,
                 arrival_clock=lambda: datetime.now(timezone.utc)):
    """Persist one radar scan plus the compact, verified news master feed."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise StoreError("NOW_MUST_BE_TIMEZONE_AWARE")
    if radar_store.branch != RADAR_LIVE_BRANCH or editorial_store.branch != BRANCH:
        raise StoreError("RADAR_LIVE_BRANCH_ISOLATION_REQUIRED")
    if not 1 <= max_attempts <= 8:
        raise StoreError("INVALID_RETRY_BUDGET")
    if not any(x.get("ok") for x in fetch_result.get("source_statuses", [])):
        raise StoreError("NO_SOURCE_SUCCEEDED")

    # Legacy index is used only to preserve the original radar's dedup semantics.
    # It is never used to enqueue or carry out editorial work.
    editorial_head = editorial_store.head()
    editorial_index = editorial_store.read_documents(editorial_head, [INDEX_PATH])[INDEX_PATH]
    if editorial_index.get("project") != "ttittulares-v2":
        raise StoreError("EDITORIAL_INDEX_PROJECT_MISMATCH")

    for attempt in range(1, max_attempts + 1):
        head = radar_store.head()
        previous = radar_store.read_documents(head, [RADAR_PATH])[RADAR_PATH]
        if previous.get("project") != "ttittulares-v2":
            raise StoreError("RADAR_PROJECT_MISMATCH")
        earlier = previous.get("observed_at")
        if earlier and datetime.fromisoformat(earlier.replace("Z", "+00:00")) >= now:
            return {"verified": True, "replayed": True, "observed_at": earlier,
                    "branch": RADAR_LIVE_BRANCH, "commit_sha": head,
                    "new_job_count": 0, "editorial_execution_enabled": False,
                    "publication_enabled": False, "attempts": attempt}

        # Previous public master is the arrival authority, not first monitoring.
        try:
            previous_master = radar_store.read_documents(head, [MASTER_PATH])[MASTER_PATH]
        except StoreError as exc:
            if str(exc) != "PINNED_DOCUMENT_MISSING":
                raise
            # Initial bootstrap: retain historical dates rather than mark all new.
            previous_clock = datetime.fromisoformat(earlier.replace("Z", "+00:00")) if earlier else now
            previous_master = project_master_news(previous, now=previous_clock)
        if (previous_master.get("project") != "ttittulares-v2" or
                previous_master.get("kind") != "master_news" or
                not isinstance(previous_master.get("items"), list)):
            raise StoreError("PREVIOUS_MASTER_INVALID")
        plan = ingest_scan(fetch_result["rows"], fetch_result["source_statuses"],
                           copy.deepcopy(previous), copy.deepcopy(editorial_index),
                           now=now, conservative=True)
        radar = plan["radar_state"]
        master = project_master_news(radar, now=now, previous_master=previous_master)
        radar, archive_path, archive_document = archive_expired_events(radar, now=now)
        if archive_path:
            # Never overwrite a previous archive, including after a CAS retry.
            if archive_path in radar_store.inventory(head):
                raise StoreError("RADAR_ARCHIVE_FILE_EXISTS")
            if sha256(project_master_news(radar, now=now, previous_master=previous_master)) != sha256(master):
                raise StoreError("RADAR_ARCHIVE_MASTER_FEED_CHANGED")
        master = stamp_master_arrivals(master, previous_master, committed_at=arrival_clock())
        coverage = compact_radar_coverage(radar.get("source_health"), radar["observed_at"])
        if coverage is not None:
            master["radar_coverage"] = coverage
        summary = {"schema_version": 1, "project": "ttittulares-v2",
                   "kind": "independent_radar_summary", "observed_at": radar["observed_at"],
                   "radar_sha256": sha256(radar), "source_health_sha256": sha256(radar["source_health"]),
                   "metrics": radar["metrics"],
                   "editorial_index_read_at": editorial_index.get("updated_at"),
                   "master_news_count": master["count"]}
        writes = {RADAR_PATH: radar, HEALTH_PATH: radar["source_health"],
                  SUMMARY_PATH: summary, MASTER_PATH: master}
        if archive_path:
            writes[archive_path] = archive_document
        try:
            commit = radar_store.commit(head, writes,
                                        "TTiTTulares V2: radar y noticias verificadas")
        except (Conflict, UncertainCommit):
            continue
        verified = radar_store.read_documents(commit, list(writes))
        if any(sha256(verified[key]) != sha256(doc) for key, doc in writes.items()):
            raise StoreError("LIVE_RADAR_READBACK_MISMATCH")
        return {"verified": True, "replayed": False, "observed_at": radar["observed_at"],
                "branch": RADAR_LIVE_BRANCH, "commit_sha": commit,
                "new_job_count": 0, "master_news_count": master["count"],
                "archived_in_batch": archive_document["count"] if archive_document else 0,
                "metrics": radar["metrics"], "editorial_execution_enabled": False,
                "publication_enabled": False, "attempts": attempt}
    raise StoreError("LIVE_RADAR_RETRY_BUDGET_EXHAUSTED")


def main():
    parser = argparse.ArgumentParser(description="Radar and verified news; no editorial/browser")
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--persist", action="store_true", required=True)
    parser.parse_args()
    now = datetime.now(timezone.utc)
    fetched = fetch_all_sources(now=now)
    token = os.environ.get("GITHUB_TOKEN")
    report = persist_live(fetched, GitHubStore(token, branch=RADAR_LIVE_BRANCH),
                          GitHubStore(token), now=now)
    print(encode({**report, "source_metrics": fetched["metrics"]}))


if __name__ == "__main__":
    try:
        main()
    except StoreError as exc:
        raise SystemExit(str(exc)) from None
