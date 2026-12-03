"""RE resets a trend immediately; RE-X requests a guided re-explanation.

Solo transforma una copia de la cola aislada y no publica contenido.
"""

from copy import deepcopy


DISPLAYED = {"captured_review", "ready", "published"}
NOT_STARTED = {"pending", "review_pending"}
IN_FLIGHT = {"in_progress", "capture_recovery"}


def request_reexplanation(queue, history, *, trend_id, base_revision, entered_top30_at, requested_at, mode="standard", hints="", allow_cancelled_incident=False):
    """Make RE a new priority revision, even when the old chat is in flight.

    RE-X preserves the existing in-flight chat and stages search hints. A stale
    worker is fenced by the new revision and can no longer persist into it.
    """
    if mode not in {"standard", "x", "delay"}:
        raise ValueError("Modalidad RE incorrecta")
    if mode in {"x","delay"}:
        if not isinstance(hints, str) or not 10 <= len(hints.strip()) <= 1200:
            raise ValueError("RE-X necesita pistas de 10 a 1200 caracteres")
        hints = hints.strip()
    elif hints:
        raise ValueError("RE ordinaria no acepta pistas")
    if (queue.get("step") != "04_editorial_queue"
            or queue.get("effects_enabled") is not False
            or history.get("step") != "03_movement"
            or history.get("country") != "ES"
            or queue.get("source_observed_at") != history.get("observed_at")):
        raise ValueError("Estado V2 sin correspondencia temporal")
    topics = history.get("topics") or {}
    # A deliberately requested RE remains valid after the trend leaves Top30.
    # The stable identity must still exist in our historical topic registry.
    matching = [topic for topic in topics.values()
                if topic.get("trend_id") == trend_id]
    if len(matching) != 1:
        raise ValueError("La tendencia no pertenece al historial V2")
    topic = matching[0]
    # El reloj Cloudflare y el de GitHub atribuyen fechas de entrada distintas.
    # Esta diferencia no puede bloquear una solicitud explícita ni cambiar el ID.
    if not isinstance(entered_top30_at, str) or not entered_top30_at:
        raise ValueError("Falta fecha informativa de entrada")
    old = (queue.get("items") or {}).get(trend_id)
    if not old or old.get("trend_id") != trend_id:
        raise ValueError("Identidad editorial incorrecta")
    revision = old.get("revision")
    if not isinstance(revision, int) or not isinstance(base_revision, int) or base_revision < 1:
        raise ValueError("Revisión inválida")
    if revision > base_revision:
        # El mismo RE fue procesado ya: evitar cualquier duplicación.
        return deepcopy(queue), "ALREADY_APPLIED"
    if revision != base_revision:
        raise ValueError("La revisión editorial ha cambiado")
    if not isinstance(requested_at, str) or not requested_at:
        raise ValueError("Fecha de solicitud no válida")
    if mode == "x" and old.get("status") in IN_FLIGHT:
        # A live/sent chat is immutable. Stage the owner's request for a NEW
        # revision after normal completion or verified incident recovery.
        existing = old.get("deferred_re_request") or {}
        if existing.get("base_revision") == base_revision:
            return deepcopy(queue), "ALREADY_STAGED"
        copy = deepcopy(queue)
        row = copy["items"][trend_id]
        row["deferred_re_request"] = {
            "base_revision": base_revision, "mode": mode, "hints": hints,
            "requested_at": requested_at,
        }
        # The incident worker must still fence the lease and confirm Chrome
        # cleanup. This flag is NEVER permission to resend in the current chat.
        row["manual_retry_requested_at"] = requested_at
        if mode == "x":
            row["incident_review_hints_pending"] = hints
        else:
            row.pop("incident_review_hints_pending", None)
        return copy, "STAGED"
    allowed = DISPLAYED | NOT_STARTED
    if mode == "standard":
        allowed |= IN_FLIGHT | {"cancelled"}
    elif mode == "delay":
        allowed |= {"cancelled"}
    elif allow_cancelled_incident:
        allowed |= {"cancelled"}
    if old.get("status") not in allowed:
        raise ValueError("La revisión editorial no admite RE todavía")
    if (mode == "x" and old.get("status") in NOT_STARTED
            and any(old.get(k) for k in ("lease", "send_intent", "capture"))):
        raise ValueError("La revisión ya tiene evidencia de envío; no reiniciar")
    copy = deepcopy(queue)
    item = copy["items"][trend_id]
    # La revisión previa sigue en el historial de Git, pero no en la cola activa:
    # ni su imagen ni su texto deben aparecer durante el nuevo proceso editorial.
    capture = old.get("capture") or {}
    old_text = (capture.get("answer") if old.get("status") == "captured_review"
                else old.get("text"))
    old_date = (capture.get("captured_at") if old.get("status") == "captured_review"
                else old.get("completed_at"))
    previous_editorial = (dict(revision=base_revision, status=old.get("status"),
                              completed_at=old_date, text=old_text)
                         if old.get("status") in DISPLAYED
                         and isinstance(old_text, str) and old_text.strip()
                         and isinstance(old_date, str) and old_date else None)
    previous_editorial = previous_editorial or old.get("previous_explanation")
    for key in ("previous_revision", "previous_status", "previous_capture",
                "previous_explanation"):
        item.pop(key, None)
    if previous_editorial:
        item["previous_explanation"] = deepcopy(previous_editorial)
    if mode=="delay" and previous_editorial and old.get("status") in DISPLAYED:
        item["previous_revision"]=base_revision
        item["previous_status"]=old["status"]
        item["previous_capture"]=deepcopy(capture)
    if mode == "standard":
        # A deliberate RESET is allowed to duplicate an earlier chat, but
        # never destroys the evidence needed to trace what was superseded.
        attempts = list(item.get("previous_attempts") or [])
        attempts.append({
            "revision": base_revision,
            "status": old.get("status"),
            "chat_url": capture.get("chat_url") or "",
            "capture_sha256": capture.get("sha256") or "",
            "captured_at": old_date or "",
            "sent_at": (old.get("send_intent") or {}).get("at"),
            "reset_at": requested_at,
            "reason": "explicit_RE_reset",
        })
        item["previous_attempts"] = attempts[-10:]
    item["revision"] = base_revision + 1
    item["status"] = "review_pending"
    item["reason"] = "delay_refresh" if mode=="delay" else "user_reset" if mode == "standard" else "user_reexplanation"
    item["review_mode"] = mode
    if mode in {"x","delay"}:
        item["review_hints"] = hints
    else:
        item.pop("review_hints", None)
    # New revision gets a fresh retry budget; failures of the old explanation
    # must not silently make the user-requested revision ineligible.
    item["attempts"] = 0
    item["incident_retries"] = 0
    item["requested_at"] = requested_at
    item["updated_at"] = requested_at
    item.pop("capture", None)
    # The old revision's image progress marker must not block/display as the
    # newly requested image. The new image job starts with a fresh marker.
    item.pop("image_progress", None)
    item.pop("image_retry_summary", None)
    item.pop("text", None)
    item.pop("completed_at", None)
    item.pop("lease", None)
    item.pop("send_intent", None)
    item.pop("incident_review_hints_pending", None)
    item.pop("deferred_re_request", None)
    item.pop("manual_retry_requested_at", None)
    pending = sorted((x for x in copy["items"].values() if x.get("status")
                     in {"pending", "review_pending", "in_progress", "captured_review", "capture_recovery"}),
                     key=lambda x: (x.get("requested_at", ""), x["trend_id"]))
    copy["pending_ids"] = [x["trend_id"] for x in pending]
    copy["pending_count"] = len(pending)
    return copy, "ENQUEUED"
