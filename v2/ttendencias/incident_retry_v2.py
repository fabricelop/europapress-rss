#!/usr/bin/env python3
"""Retry V2 incidents until the current trend has one captured explanation.

Pure state transitions. The caller must confirm no V2 Chrome is running,
must try recovering a known sent conversation first, and use GitHub SHA CAS.
"""
import copy
from datetime import datetime, timedelta, timezone

# The counter remains an internal attempt fence, not an editorial limit.
# A missing explanation must not become permanently stuck after two failures.
GRACE_MINUTES = 8
INCIDENT_STATUSES = frozenset(("in_progress", "capture_recovery"))
ACTIVE = frozenset(("pending", "review_pending", "in_progress", "capture_recovery", "captured_review"))


def moment(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Falta fecha de incidencia")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Fecha sin zona horaria")
    return parsed.astimezone(timezone.utc)


def eligible_incident(item, *, now=None):
    """Incident has aged out and is not a currently leased/active response."""
    if item.get("status") not in INCIDENT_STATUSES:
        return False
    if (item.get("capture") or {}).get("verified_complete") is True:
        return False
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Reloj sin zona horaria")
    try:
        if item["status"] == "in_progress":
            lease = item.get("lease") or {}
            if not lease.get("expires_at"):
                return False
            threshold = moment(lease["expires_at"])
        else:
            threshold = moment(item.get("updated_at"))
    except (TypeError, ValueError):
        return False
    return now.astimezone(timezone.utc) >= threshold + timedelta(minutes=GRACE_MINUTES)


def ranked_incident(queue, history, *, now=None):
    """Prefer current Top30; honor an explicit manual retry from historical Listas."""
    from select_current_top30_v2 import select_current_top30
    # Validation also rejects stale/mismatched history, before any change.
    _ranked, age = select_current_top30(queue, history, 30, now=now)
    for rank, name in enumerate(history["top30"], 1):
        topic = next((t for t in history["topics"].values()
                      if t.get("active") is True and t.get("rank") == rank
                      and t.get("name") == name), None)
        if not topic:
            raise ValueError("Rank incoherente")
        item = queue["items"].get(topic["trend_id"])
        if item and eligible_incident(item, now=now):
            return item, age
    known = {t.get("trend_id") for t in history.get("topics", {}).values()}
    requested = [item for item in queue.get("items", {}).values()
                 if item.get("trend_id") in known and item.get("manual_retry_requested_at")
                 and eligible_incident(item, now=now)]
    requested.sort(key=lambda item: (item["manual_retry_requested_at"], item["trend_id"]))
    if requested:
        return requested[0], age
    return None, age


def restart_as_new_revision(queue, trend_id, *, now=None, chrome_clear=False,
                            recovery_checked=False, previous_chat_url="",
                            finished_lease_token=None):
    """Return a fresh PENDING revision, preserving evidence of every attempt.

    Explicit guard from the caller: no current V2 browser; attempted to recover
    an existing sent chat, or proved there was no message to recover.
    """
    if queue.get("step") != "04_editorial_queue" or queue.get("effects_enabled") is not False:
        raise ValueError("La cola no es V2 segura")
    if not chrome_clear or not recovery_checked:
        raise ValueError("No reiniciar: falta cierre de Chrome o comprobación de rescate")
    original = (queue.get("items") or {}).get(trend_id)
    # The watchdog has already stopped this exact child and verified its
    # Chrome profile was removed. No need to wait for the 40-minute remote
    # lease plus the incident grace period before offering a fresh revision.
    finished = bool(finished_lease_token and original
                    and original.get("status") == "in_progress"
                    and (original.get("lease") or {}).get("token") == finished_lease_token
                    and not (original.get("capture") or {}).get("verified_complete"))
    if not original or not (finished or eligible_incident(original, now=now)):
        raise ValueError("Incidencia todavía activa o captura ya verificada")
    now = now or datetime.now(timezone.utc)
    iso = now.astimezone(timezone.utc).isoformat()
    output = copy.deepcopy(queue)
    row = output["items"][trend_id]
    archive = list(row.get("previous_attempts") or [])
    archive.append({
        "revision": row["revision"],
        "status": row["status"],
        "attempts": row.get("attempts", 0),
        "chat_url": previous_chat_url or (row.get("capture") or {}).get("chat_url"),
        "started_at": (row.get("lease") or {}).get("started_at"),
        "send_intent_at": (row.get("send_intent") or {}).get("at"),
        "incident_reason": row.get("capture_recovery_reason") or "lease_expired_without_capture",
        "archived_at": iso,
    })
    row["previous_attempts"] = archive[-10:]
    row["revision"] = int(row["revision"]) + 1
    manual = bool(row.pop("manual_retry_requested_at", None))
    row["incident_retries"] = 0 if manual else int(row.get("incident_retries", 0)) + 1
    instructions = row.pop("manual_retry_instructions_pending", "")
    if instructions:
        row["manual_retry_instructions"] = instructions
    hints = row.pop("incident_review_hints_pending", None)
    deferred = row.pop("deferred_re_request", None)
    if isinstance(deferred, dict):
        # The owner may have requested RE/RE-X while the previous chat ran.
        # Apply those exact instructions only to the newly fenced revision.
        if deferred.get("mode") == "x":
            hints = deferred.get("hints")
        else:
            hints = None
            row.pop("review_mode", None)
            row.pop("review_hints", None)
    with_hints = isinstance(hints, str) and 10 <= len(hints.strip()) <= 1200
    row["status"] = "review_pending" if with_hints else "pending"
    row["reason"] = "retry_after_incident_with_hints" if with_hints else "retry_after_incident"
    if with_hints:
        row["review_mode"] = "x"
        row["review_hints"] = hints.strip()
    # Retain only a complete, valid RE-X pair. Historical resets could
    # remove review_hints while leaving review_mode=x, causing a retry loop.
    existing_hints = row.get("review_hints")
    if row.get("review_mode") == "x" and not (
            isinstance(existing_hints, str) and 10 <= len(existing_hints.strip()) <= 1200):
        row.pop("review_mode", None)
        row.pop("review_hints", None)
    # Without new hints, preserve valid existing RE-X context.
    row["requested_at"] = iso
    row["updated_at"] = iso
    row["attempts"] = 0
    for key in ("lease", "send_intent", "capture", "capture_recovery_reason",
                "completed_at", "text"):
        row.pop(key, None)
    pending = sorted((v for v in output["items"].values()
                      if v.get("status") in ACTIVE),
                     key=lambda v: (v.get("requested_at", ""), v["trend_id"]))
    output["pending_ids"] = [v["trend_id"] for v in pending]
    output["pending_count"] = len(pending)
    return output
