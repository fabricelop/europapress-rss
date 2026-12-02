#!/usr/bin/env python3
"""TTActualidad V2: exportar Top30 público (solo lectura, sin credenciales).

El snapshot procede de una pareja historial/cola V2 del mismo instante.
No expone tokens, leases, prompts, ID de sesión ni cola de producción.
"""
import argparse
import base64
import hashlib
import importlib.util
import json
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import time
from datetime import datetime, timezone

BRANCH = "feature/ttactualidad-v2-clean"
REPO = "fabricelop/europapress-rss"
DIR = "v2/ttendencias/state"
API = "https://api.github.com/repos/" + REPO + "/contents/"
ROOT = pathlib.Path(__file__).resolve().parents[2]
STATE = ROOT / DIR
STATUS = {
    "pending": ("pendiente", "Pendiente"),
    "review_pending": ("pendiente", "Pendiente"),
    "in_progress": ("en_elaboracion", "En elaboración"),
    "capture_recovery": ("incidencia", "Incidencia"),
    "captured_review": ("explicada", "Explicada · por revisar"),
    "ready": ("explicada", "Explicada"),
    "published": ("explicada", "Explicada"),
    "dismissed": ("desestimada", "Desestimada"),
    "cancelled": ("incidencia", "Incidencia"),
}

# A bounded, reader-friendly diagnostic only. Never put raw errors, chat URLs,
# tokens, journals or prompts into the public Top30 projection.
EDITORIAL_FAILURES = {
    "visible_transcript_bound_to_prompt_and_footer": ("Respuesta reconocida, pero no confirmada como terminada", "El chat tenía texto identificable. Es un problema de captura; RE-X no lo resuelve.", True),
    "dom_single_pair_verified": ("Respuesta identificada en el chat, sin cierre confirmado", "Conviene recuperar la respuesta del mismo chat antes de volver a investigar.", True),
    "session_5min_inactivity": ("Sin actividad durante 5 minutos", "Se liberó la sesión. Se probará otra tendencia; no necesitas usar RE-X.", False),
    "session_20min_safety_limit": ("Límite excepcional de 20 minutos", "La sesión se liberó por seguridad; se retomará en otra vuelta.", False),
    "capture_not_recognized": ("Respuesta visible sin captura válida", "El problema es técnico. Primero hay que recuperar la respuesta; RE-X no lo soluciona.", True),
    "captured_locally_needs_persist": ("Respuesta capturada; falta guardarla", "No es necesario volver a investigar. El sistema debe recuperar el guardado.", True),
    "session_cleanup_unverified": ("Chrome no se pudo liberar con seguridad", "La tendencia esperará hasta comprobar que su sesión terminó.", False),
    "chat_load_error": ("No se pudo cargar la conversación", "Problema de acceso al chat; no tiene relación con las pistas de investigación.", True),
    "chat_target_identity_not_verified": ("No se pudo verificar la conversación", "Se requiere recuperación técnica; evita RE-X hasta resolver la identidad del chat.", True),
    "github_rate_limit": ("GitHub sin cuota disponible", "La explicación se conservará si ya fue capturada. Esperar a que vuelva la cuota.", False),
    "github_access_or_rate_limit": ("GitHub no disponible", "Problema de acceso o cuota. RE-X no puede arreglarlo.", False),
    "github_auth_or_policy": ("Permiso de GitHub rechazado", "Hay que reparar el acceso a GitHub. RE-X no puede arreglarlo.", False),
    "chrome_or_cdp_failure": ("Problema con Chrome", "Se liberará o verificará la sesión antes de volver a intentar.", False),
    "chat_not_ready": ("ChatGPT no estaba listo", "Se intentará de nuevo en otra vuelta sin bloquear las demás tendencias.", False),
    "chat_no_response_progress": ("Sin respuesta visible", "No se observó avance en el chat durante cinco minutos.", False),
    "rex_missing_hints": ("RE-X sin pistas válidas", "Se elimina el modo RE-X incompleto y se reinvestiga normalmente.", False),
    "worker_or_capture_failed": ("Fallo técnico sin causa exacta", "Consultar el diagnóstico antes de volver a investigar.", False),
    "session_8min_timeout": ("Tiempo agotado en versión anterior", "Intento antiguo; la siguiente ejecución utilizará los controles nuevos.", False),
}


def editorial_failure_summary(item):
    if item.get("status") in ("captured_review", "ready", "published", "dismissed"):
        return None
    reason = item.get("capture_recovery_reason") or ""
    if not reason:
        attempts = item.get("previous_attempts") or []
        if isinstance(attempts, list) and attempts and isinstance(attempts[-1], dict):
            reason = attempts[-1].get("incident_reason") or ""
    if not isinstance(reason, str) or not reason:
        return None
    if "dom_" in reason or "completion_footer_missing" in reason:
        reason = "capture_not_recognized"
    elif reason.startswith("session_8min_timeout"):
        reason = "session_8min_timeout"
    label, guidance, recoverable = EDITORIAL_FAILURES.get(
        reason, ("Incidencia técnica en la elaboración", "El programa debe registrar y revisar el fallo; no uses RE-X para un error técnico.", False))
    return {"code": reason if reason in EDITORIAL_FAILURES else "technical_unknown",
            "label": label, "guidance": guidance, "recovery_suggested": recoverable}


def cause_status(answer):
    match = re.search(r"(?im)^\s*ESTADO_CAUSA\s*:\s*(CONFIRMADA|NO_CONFIRMADA)\s*$", answer)
    if match:
        return "confirmada_declarada" if match.group(1).upper() == "CONFIRMADA" else "no_confirmada"
    patterns = ("motivo no confirmado", "motivo no verificado", "no se ha podido confirmar")
    return "no_confirmada" if any(p in answer.lower() for p in patterns) else "sin_clasificar"


def saved_image_for_revision(item):
    """Solo indicar una imagen que el endpoint privado pueda servir íntegra."""
    cap = item.get("capture") or {}
    image = cap.get("image") or {}
    rev = item.get("revision")
    ident = item.get("trend_id") or ""
    sha = image.get("sha256") or ""
    ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(image.get("mime"))
    legacy_expected = (f"v2/ttendencias/generated-images/{ident}-r{rev}-{sha[:24]}.{ext}"
                       if ext else None)
    latest_expected = f"v2/ttendencias/generated-images/{ident}.image"
    return (item.get("status") in ("captured_review", "ready", "published")
            and isinstance(rev, int) and rev > 0
            and cap.get("revision") == rev
            and image.get("status") == "saved"
            and image.get("revision") == rev
            and image.get("backend") == "github_v1_style"
            and bool(re.fullmatch(r"trv2-[a-f0-9]{24}", ident))
            and bool(re.fullmatch(r"[a-f0-9]{64}", sha))
            and bool(re.fullmatch(r"v2-img-trv2-[a-f0-9]{24}-r[1-9][0-9]*-a[1-9][0-9]*-[a-zA-Z0-9_-]{8,60}",
                                  image.get("command_id") or ""))
            and image.get("path") in (legacy_expected, latest_expected))



def live_image_progress_for_revision(item, *, now=None):
    """Only project an unexpired image attempt for this exact editorial revision."""
    progress = item.get("image_progress") or {}
    cap = item.get("capture") or {}
    if (item.get("status") not in ("captured_review", "ready")
        or progress.get("status") != "in_progress"
        or progress.get("revision") != item.get("revision")
        or cap.get("revision") != item.get("revision")
        or not isinstance(cap.get("sha256"), str)
        or progress.get("editorial_sha256") != cap.get("sha256")
        or saved_image_for_revision(item)):
        return False
    expiry_text = progress.get("expires_at")
    if not isinstance(expiry_text, str):
        return False
    try:
        expiry = datetime.fromisoformat(expiry_text.replace("Z", "+00:00"))
        return expiry.tzinfo is not None and expiry > (now or datetime.now(timezone.utc))
    except (ValueError, TypeError):
        return False


def image_incident_for_revision(item, *, now=None):
    """Only signal a durable image failure of the exact visible editorial text.

    Public snapshots carry a boolean and, when valid, a timestamp for
    one-shot retry matching. Private codes/details are fetched only on click.
    Never project commands, journals or conversation URLs here.
    """
    incident = item.get("image_incident") or {}
    cap = item.get("capture") or {}
    if (item.get("status") not in ("captured_review", "ready")
        or incident.get("project") != "ttendencias-v2" or incident.get("trend_id") != item.get("trend_id")
        or type(item.get("revision")) is not int or incident.get("revision") != item.get("revision")
        or cap.get("revision") != item.get("revision")
        or not re.fullmatch(r"[a-f0-9]{64}", str(cap.get("sha256")))
        or incident.get("editorial_sha256") != cap.get("sha256")
        or not re.fullmatch(r"V2_IMAGE_[A-Z0-9_]{2,90}", str(incident.get("code")))
        or saved_image_for_revision(item) or live_image_progress_for_revision(item, now=now)):
        return False
    try:
        at = datetime.fromisoformat(incident.get("at", "").replace("Z", "+00:00"))
        return at.tzinfo is not None and at <= (now or datetime.now(timezone.utc))
    except (ValueError, TypeError, AttributeError):
        return False


def image_retry_public_status(item, *, now=None):
    """Expose only verified revision-bound counters, never worker journals."""
    if saved_image_for_revision(item):
        return {"state": "saved", "remaining": 0, "attempts": None}
    if live_image_progress_for_revision(item, now=now):
        return {"state": "generating", "remaining": None, "attempts": None}
    summary = item.get("image_retry_summary") or {}
    cap = item.get("capture") or {}
    if (item.get("status") in ("captured_review", "ready")
        and summary.get("revision") == item.get("revision")
        and cap.get("revision") == item.get("revision")
        and re.fullmatch(r"[a-f0-9]{64}", str(cap.get("sha256")))
        and summary.get("editorial_sha256") == cap.get("sha256")
        and summary.get("state") in ("pending", "retry_pending", "exhausted", "blocked", "saved")
        and type(summary.get("send_attempts")) is int
        and 0 <= summary["send_attempts"] <= 100
        and summary.get("send_limit") == 3
        and type(summary.get("pre_send_failures")) is int
        and 0 <= summary["pre_send_failures"] <= 100
        and summary.get("pre_send_limit") == 3):
        return {"state": summary["state"],
                "attempts": summary["send_attempts"],
                "remaining": (max(0, 3 - summary["send_attempts"])
                              if summary["state"] == "retry_pending" else 0),
                "pre_send_failures": summary["pre_send_failures"]}
    return {"state": "unknown", "remaining": None, "attempts": None}


def build(history, queue):
    if (history.get("step") != "03_movement" or history.get("country") != "ES"
        or queue.get("step") != "04_editorial_queue"
        or queue.get("effects_enabled") is not False
        or queue.get("source_observed_at") != history.get("observed_at")):
        raise ValueError("Historial y cola V2 no corresponden a la misma captura")
    names = history.get("top30")
    if not isinstance(names, list) or len(names) != 30 or len(set(names)) != 30:
        raise ValueError("Top30 incompleto o inconsistente")
    by_rank = {}
    for topic in (history.get("topics") or {}).values():
        if topic.get("active") is not True:
            continue
        rank = topic.get("rank")
        if not isinstance(rank, int) or not 1 <= rank <= 30:
            continue
        if rank in by_rank or topic.get("name") != names[rank - 1]:
            raise ValueError("Ranking duplicado o incoherente")
        by_rank[rank] = topic
    if len(by_rank) != 30:
        raise ValueError("Ranking incompleto")
    result = []
    for rank in range(1, 31):
        topic = by_rank[rank]
        item = (queue.get("items") or {}).get(topic["trend_id"]) or {}
        tech = item.get("status") or "pending"
        if tech not in STATUS:
            raise ValueError("Estado editorial desconocido: " + str(tech))
        category, label = STATUS[tech]
        if tech == "in_progress":
            # El lease caducado es incidencia, NO una autorización de reenvío.
            raw_expiry = (item.get("lease") or {}).get("expires_at")
            try:
                if raw_expiry:
                    expiry = datetime.fromisoformat(raw_expiry.replace("Z", "+00:00"))
                    if expiry.tzinfo is not None and expiry < datetime.now(timezone.utc):
                        category, label = "incidencia", "Elaboración interrumpida"
            except (ValueError, TypeError):
                category, label = "incidencia", "Reserva no válida"
        answer = ""
        chat_url = ""
        captured_at = ""
        displayed_revision = item.get("revision") or 1
        previous = item.get("previous_explanation") or {}
        previous_explained_at = (previous.get("completed_at")
                                 if isinstance(previous, dict)
                                 and isinstance(previous.get("revision"), int)
                                 and previous["revision"] < displayed_revision
                                 and isinstance(previous.get("completed_at"), str)
                                 else "")
        image_available = saved_image_for_revision(item)
        auto_reexplain = (item.get("reason") == "stale_reentry_48h"
                          and tech in ("review_pending", "in_progress", "capture_recovery"))
        re_in_progress = (item.get("reason") in ("user_reexplanation", "stale_reentry_48h")
                          and tech in ("review_pending", "in_progress", "capture_recovery"))
        if tech == "captured_review":
            capture = item.get("capture") or {}
            if (capture.get("verified_complete") is True
                and capture.get("revision") == item.get("revision")
                and isinstance(capture.get("answer"), str)
                and len(capture["answer"].strip()) >= 80
                and isinstance(capture.get("sha256"), str)
                and len(capture["sha256"]) == 64):
                answer = capture["answer"].strip()
                candidate = capture.get("chat_url") or ""
                if isinstance(candidate, str) and candidate.startswith("https://chatgpt.com/c/"):
                    chat_url = candidate
                captured_at = capture.get("captured_at") or ""
            else:
                category, label = "incidencia", "Incidencia de captura"
        elif tech in ("ready", "published"):
            answer = item.get("text") if isinstance(item.get("text"), str) else ""
            if not answer.strip():
                category, label = "incidencia", "Sin texto confirmado"
            captured_at = item.get("completed_at") or ""
        elif re_in_progress:
            # Un RE aceptado comienza una ficha limpia en la nueva revisión.
            # Nunca proyectar texto/imagen de una revisión anterior.
            category, label = ("en_elaboracion", "En revisión · nueva explicación") if tech == "in_progress" else ("pendiente", "En revisión · reinicio editorial")
            image_available = False
        delay_previous = None
        if item.get("reason")=="delay_refresh" and previous.get("revision")==displayed_revision-1:
            old_capture=item.get("previous_capture") or {}
            old_image=old_capture.get("image") or {}
            if not answer or not image_available:
                delay_previous={"revision":previous["revision"],"explanation":previous.get("text") or "",
                    "image_available":old_capture.get("revision")==previous["revision"] and old_image.get("revision")==previous["revision"] and old_image.get("status")=="saved"}
        result.append({
            "delay_previous": delay_previous,
            "rank": rank,
            "name": topic["name"],
            "entered_top30_at": topic.get("entered_top30_at") or topic.get("first_seen_at") or "",
            "trend_id": topic["trend_id"],
            "revision": displayed_revision,
            "status": category,
            "status_label": label,
            "editorial_status": tech,
            "editorial_failure": editorial_failure_summary(item),
            "re_in_progress": re_in_progress,
            "automatic_reexplanation": auto_reexplain,
            "pending_editorial_review": tech == "captured_review",
            "explanation": answer,
            "cause_status": cause_status(answer) if answer else "sin_datos",
            "chat_url": chat_url,
            "captured_at": captured_at,
            "previous_explained_at": previous_explained_at,
            "image_available": image_available,
            "image_retry": image_retry_public_status(item),
            "image_in_progress": (category == "explicada" and not image_available
                                  and live_image_progress_for_revision(item)),
            "image_incident_available": (category == "explicada" and not image_available
                                         and image_incident_for_revision(item)),
            "image_incident_at": ((item.get("image_incident") or {}).get("at")
                                  if category == "explicada" and not image_available
                                  and image_incident_for_revision(item) else None),
            "movement": topic.get("last_change") or "",
            "previous_rank": topic.get("previous_rank") if isinstance(topic.get("previous_rank"), int) else None,
            "positions_changed": topic.get("positions_changed") if isinstance(topic.get("positions_changed"), int) else None,
        })
    return {
        "schema_version": 1,
        "project": "ttactualidad-v2",
        "country": "ES",
        "source": history.get("source") or "GetDayTrends",
        "captured_at": history["observed_at"],
        "comparison_at": history.get("previous_observed_at"),
        # Hora de consulta y hora de último cambio REAL son conceptos distintos.
        "ranking_unchanged": history.get("ranking_unchanged") is True,
        "ranking_change_at": history.get("ranking_change_at"),
        "source_verified_against_x": False,
        "publication_allowed": False,
        "count": 30,
        "items": result,
    }


def gh(method, auth, path, payload=None):
    url = API + DIR + "/" + path
    if method == "GET":
        url += "?ref=" + urllib.parse.quote(BRANCH, safe="")
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/vnd.github+json",
               "Authorization": "Bearer " + auth,
               "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "TTActualidadV2-WebTop30"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, headers=headers, data=body, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            try:
                return json.loads(raw)
            except (ValueError, UnicodeDecodeError):
                mime = str(response.headers.get("Content-Type", "unknown"))[:60]
                raise RuntimeError("GitHub Top30 web HTTP %s invalid_json "
                                   "(type=%s, bytes=%d)" %
                                   (response.status, mime, len(raw))) from None
    except urllib.error.HTTPError as exc:
        if exc.code == 404 and method == "GET":
            return None
        raise RuntimeError("GitHub Top30 web HTTP %d" % exc.code) from None


def decode_remote_content(auth, response, name):
    """Read GitHub Contents including >1 MiB files returned with encoding=none.

    Use the immutable blob SHA for oversized payloads and verify both paths
    before trusting any state. This does not modify the editorial queue.
    """
    encoded = response.get("content") or ""
    if response.get("encoding") == "base64" and encoded:
        raw = base64.b64decode("".join(encoded.split()), validate=True)
    elif response.get("encoding") == "none" and not encoded:
        sha = response.get("sha")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise RuntimeError("Top30 web blob SHA missing: " + name)
        url = "https://api.github.com/repos/" + REPO + "/git/blobs/" + sha
        headers = {"Accept": "application/vnd.github+json",
                   "Authorization": "Bearer " + auth,
                   "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "TTActualidadV2-WebTop30"}
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=45) as stream:
                blob = json.load(stream)
        except urllib.error.HTTPError as exc:
            raise RuntimeError("Top30 web blob HTTP %d: %s" %
                               (exc.code, name)) from None
        if blob.get("encoding") != "base64" or not blob.get("content"):
            raise RuntimeError("Top30 web blob encoding unavailable: " + name)
        raw = base64.b64decode("".join(blob["content"].split()), validate=True)
    else:
        raise RuntimeError("Top30 web content unavailable: " + name)
    actual_sha = hashlib.sha1(
        b"blob " + str(len(raw)).encode("ascii") + b"\x00" + raw
    ).hexdigest()
    if actual_sha != response.get("sha"):
        raise RuntimeError("Top30 web blob SHA mismatch: " + name)
    return json.loads(raw.decode("utf-8-sig"))


def read_remote(auth, name):
    response = gh("GET", auth, name)
    if response is None:
        raise RuntimeError("Falta estado V2: " + name)
    return decode_remote_content(auth, response, name), response["sha"]


def sync_to_github(auth):
    """Solo sincronizar la proyección V2, con tolerancia a refresco concurrente.

    Si cambian los SHA de historial/cola por el cron, recomputar en vez de
    publicar un snapshot de fechas mezcladas. Nunca toca V1 ni publica.
    """
    last_error = ""
    for attempt in range(4):
        try:
            history, _ = read_remote(auth, "history.json")
            queue, _ = read_remote(auth, "editorial-queue.json")
            expected = build(history, queue)
            current = gh("GET", auth, "web-top30.json")
            stored = decode_remote_content(auth, current, "web-top30.json") if current else None
            if stored != expected:
                payload = {
                    "branch": BRANCH,
                    "message": "v2: refresh live Top30 web preview",
                    "content": base64.b64encode((json.dumps(expected, ensure_ascii=False,
                                                           indent=2) + "\n").encode("utf-8")).decode("ascii"),
                }
                if current:
                    payload["sha"] = current["sha"]
                result = gh("PUT", auth, "web-top30.json", payload)
                if not (result or {}).get("commit", {}).get("sha"):
                    raise RuntimeError("GitHub no confirmó Top30 web")
            verified, _ = read_remote(auth, "web-top30.json")
            if verified != expected:
                raise RuntimeError("Top30 web modificado concurrentemente")
            return expected
        except (RuntimeError, ValueError) as exc:
            last_error = str(exc)
            if attempt == 3:
                raise RuntimeError("Top30 web no sincronizado: " + last_error) from exc
            time.sleep(1 + attempt)
    raise RuntimeError("Top30 web no sincronizado: " + last_error)

def local_json(path):
    target = pathlib.Path(path).resolve()
    if target.parent != STATE.resolve() or target.suffix != ".json":
        raise ValueError("Solo v2/ttendencias/state/*.json")
    return target


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--history")
    parser.add_argument("--queue")
    parser.add_argument("--output")
    parser.add_argument("--sync", action="store_true")
    args = parser.parse_args()
    if args.sync:
        # Solo el flujo editorial V2 autorizado invoca sync.
        from persist_capture_github import token
        projected = sync_to_github(token())
        print("TT_V2_WEB_TOP30_SYNCED=YES")
    else:
        if not args.history or not args.queue or not args.output:
            parser.error("Se requieren --history, --queue y --output")
        projected = build(
            json.loads(local_json(args.history).read_text(encoding="utf-8")),
            json.loads(local_json(args.queue).read_text(encoding="utf-8")))
        local_json(args.output).write_text(
            json.dumps(projected, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        print("TT_V2_WEB_TOP30_LOCAL_READY=YES")
    print("TT_V2_WEB_TOP30_COUNT=" + str(projected["count"]))
    print("TT_V2_PUBLISHED=NO")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("TT_V2_WEB_TOP30_ERROR=" + str(exc), file=sys.stderr)
        sys.exit(1)

