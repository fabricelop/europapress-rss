#!/usr/bin/env python3
"""TTActualidad V2: una elaboración completa en Chrome aislado.

Usar --check antes de --run. No publica, no toca V1, no reenvía si hay
indicios de envío previo. Cada operación GitHub es sobre la rama V2.
"""
import argparse
import base64
import copy
import hashlib
import importlib.util
import json
import os
import pathlib
import secrets
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright
from chrome_profile_process_v2 import exact_chrome_profile_pids

ROOT = pathlib.Path(os.environ["LOCALAPPDATA"]) / "TTActualidadV2"
PROFILE = pathlib.Path(os.environ.get("TT_V2_EDITORIAL_PROFILE", str(ROOT / "ChromeProfile")))
DIAG_DIR = ROOT / "diagnostics"
CHROME = pathlib.Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe"
# Chrome normal con ventana oculta conserva el comportamiento de autenticación
# de V2. El headless real queda reservado para diagnósticos explícitos.
HEADLESS = os.environ.get("TT_V2_CHROME_HEADLESS", "0").strip().lower() not in ("0", "false", "no")
COMPOSERS = ("#prompt-textarea", "[data-testid='prompt-textarea']", "[contenteditable='true'][role='textbox']")
STOP = "[data-testid='stop-button'],button[aria-label*='Stop'],button[aria-label*='Detener']"
BRANCH = "feature/ttactualidad-v2-clean"
# Cinco minutos SIN actividad observable; protección extraordinaria de veinte
# minutos. El lector termina un minuto antes para guardar y cerrar Chrome.
CAPTURE_JOB_BUDGET_SECONDS = 1140


def remaining_capture_seconds(started_monotonic, *, now=None):
    """Tiempo de lectura restante dentro del presupuesto TOTAL del intento."""
    elapsed = (time.monotonic() if now is None else now) - started_monotonic
    return max(0, int(CAPTURE_JOB_BUDGET_SECONDS - max(0, elapsed)))

def module(filename, name):
    spec = importlib.util.spec_from_file_location(name, pathlib.Path(__file__).with_name(filename))
    if not spec or not spec.loader:
        raise RuntimeError("Falta módulo V2: " + filename)
    obj = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj

def utcnow():
    return datetime.now(timezone.utc).isoformat()

def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)

def queue_read(api, auth):
    fetched = api.request("GET", auth)
    content = fetched.get("content") or ""
    if fetched.get("encoding") == "base64" and content:
        raw = base64.b64decode("".join(content.split()), validate=True)
    elif fetched.get("encoding") == "none" and not content:
        sha = fetched.get("sha")
        if not sha:
            raise RuntimeError("V2_QUEUE_SHA_MISSING")
        if hasattr(api, "blob_request"):
            blob = api.blob_request(sha, auth)
        else:
            # Images V2 keep their original GitHub adapter unchanged. Only
            # editorial calls use the new rate-limited blob reader.
            import urllib.request
            headers = {"User-Agent": "TTActualidadV2-QueueReader",
                       "Accept": "application/vnd.github+json"}
            if auth:
                headers["Authorization"] = "Bearer " + auth
            req = urllib.request.Request(
                "https://api.github.com/repos/fabricelop/europapress-rss/git/blobs/" + sha,
                headers=headers,
            )
            with urllib.request.urlopen(req, timeout=45) as response:
                blob = json.load(response)
        if blob.get("encoding") != "base64":
            raise RuntimeError("V2_QUEUE_BLOB_ENCODING_INVALID")
        raw = base64.b64decode("".join(blob["content"].split()), validate=True)
    else:
        raise RuntimeError("V2_QUEUE_CONTENT_UNAVAILABLE")
    actual_sha = hashlib.sha1(
        b"blob " + str(len(raw)).encode("ascii") + bytes([0]) + raw
    ).hexdigest()
    if actual_sha != fetched.get("sha"):
        raise RuntimeError("V2_QUEUE_SHA_MISMATCH_RETRY")
    q = json.loads(raw.decode("utf-8-sig"))
    if q.get("effects_enabled") is not False or q.get("step") != "04_editorial_queue":
        raise RuntimeError("No es la cola editorial V2 segura")
    return q, fetched["sha"]

def queue_write(api, auth, sha, q, message):
    payload = {"branch": BRANCH, "sha": sha, "message": "v2: " + message,
               "content": base64.b64encode((json.dumps(q, ensure_ascii=False, indent=2)
                                              + "\n").encode("utf-8")).decode("ascii")}
    response = api.request("PUT", auth, payload)
    if not response.get("commit", {}).get("sha"):
        raise RuntimeError("GitHub no confirmó commit; revisar antes de reintentar")
    return response["commit"]["sha"]

def selected(queue, trend_id):
    if not trend_id:
        raise RuntimeError("Se necesita --trend-id explícito; no procesar toda la cola por error")
    item = queue["items"].get(trend_id)
    if not item:
        raise RuntimeError("Tendencia no encontrada en la cola V2")
    if item.get("status") not in ("pending", "review_pending"):
        raise RuntimeError("NO_SEND: trabajo " + item.get("status", "unknown"))
    if item.get("send_intent") or item.get("capture"):
        raise RuntimeError("NO_SEND: existe envío o captura anterior")
    return item

def profile_pids():
    return exact_chrome_profile_pids(PROFILE)

# Compact prompt validated in the exact-revision pilot. Global rollout is
# explicitly enabled on the local runner, never by merging this branch.
MAX_ENRICHED_PROMPT_CHARS = 4200
MAX_ENRICHED_PROMPT_BYTES = 6500


def editorial_enrichment_mode(item=None):
    if (ROOT / "editorial-context-long.disabled").exists():
        return "legacy"
    if (not isinstance(item, dict)
            or not isinstance(item.get("trend_id"), str)
            or not item["trend_id"]
            or type(item.get("revision")) is not int
            or item["revision"] < 1):
        return "legacy"
    try:
        config = json.loads((ROOT / "editorial-context-global.json").read_text(
            encoding="utf-8-sig"))
        if (isinstance(config, dict)
                and config.get("schema") == "TT_EDITORIAL_GLOBAL_V1"
                and config.get("enabled") is True):
            return "global"
    except (OSError, ValueError, TypeError):
        pass
    try:
        pilot = json.loads((ROOT / "editorial-context-pilot.json").read_text(
            encoding="utf-8-sig"))
        if (isinstance(pilot, dict)
                and isinstance(pilot.get("trend_id"), str)
                and type(pilot.get("revision")) is int
                and pilot["trend_id"] == item["trend_id"]
                and pilot["revision"] == item["revision"]):
            return "pilot"
    except (OSError, ValueError, TypeError):
        pass
    return "legacy"


def editorial_enrichment_enabled(item=None):
    return editorial_enrichment_mode(item) != "legacy"


def top30_prompt_context(snapshot, *, now=None):
    """Use only the already verified claim snapshot; never query X or GitHub here."""
    if not isinstance(snapshot, dict) or snapshot.get("country") != "ES":
        return ""
    try:
        stamp = snapshot["captured_at"]
        observed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        now = now or datetime.now(timezone.utc)
        age = (now - observed).total_seconds()
        rows = snapshot["items"]
        if observed.tzinfo is None or not -120 <= age <= 20 * 60:
            return ""
        if not isinstance(rows, list) or len(rows) != 30:
            return ""
        ordered = sorted(rows, key=lambda row: row["rank"])
        if [row["rank"] for row in ordered] != list(range(1, 31)):
            return ""
        names = [row["name"] for row in ordered]
        if any(not isinstance(name, str) or not name.strip() or len(name) > 160
               or any(ord(char) < 32 for char in name) for name in names):
            return ""
        if len(set(names)) != 30:
            return ""
    except (KeyError, TypeError, ValueError, AttributeError):
        return ""
    return (
        "Top 30 ES al iniciar el encargo (" + stamp + ", orden de puesto): "
        + json.dumps(names, ensure_ascii=False, separators=(",", ":")) + ". "
        "Usa las coincidencias como pistas: no demuestra causalidad que dos temas "
        "coincidan; verifica la relación y no reproduzcas el ranking. "
    )


def within_prompt_budget(prompt):
    return (len(prompt) <= MAX_ENRICHED_PROMPT_CHARS
            and len(prompt.encode("utf-8")) <= MAX_ENRICHED_PROMPT_BYTES)


def prompt_for(item, snapshot=None, *, enrich=None):
    """Preserve the complete proven prompt; only append optional editorial text."""
    original = legacy_prompt_for(item)
    if enrich is None:
        enrich = editorial_enrichment_enabled(item)
    if not enrich:
        return original
    extra = (
        " Encabezado independiente 'Explicación ampliada': 2–4 párrafos "
        "(120–220 palabras si hay evidencias), qué pasó, cuándo, por qué se "
        "comenta y contexto; sin hashtags, URLs ni campos técnicos. "
        "Cautela periodística si hay dudas. En ambos textos, nunca comentes "
        "búsquedas, acceso a X, errores o cómo investigaste. Conserva noticias "
        "sobre X. Método y límites solo en 'Fuentes consultadas'. "
        "No uses nuestras cuentas como fuente independiente. "
    )
    context = top30_prompt_context(snapshot)
    candidate = original + extra + context
    if within_prompt_budget(candidate):
        return candidate
    if within_prompt_budget(original + extra):
        return original + extra
    return original


def legacy_prompt_for(item):
    # Alineado con la investigación prudente de V1, pero sin reutilizar su
    # navegador, caché, sesión, tokens ni colas de producción.
    rex = ""
    fresh = ""
    if (item.get("reason", "").startswith("retry_after_incident")
            or item.get("reason") in ("user_reexplanation", "user_reset")):
        fresh = ("INTENTO NUEVO E INDEPENDIENTE: investiga desde cero y no abras "
                 "ni reutilices el chat de revisiones anteriores. Corrige la "
                 "causa del fallo anterior, contrasta de nuevo y entrega una "
                 "respuesta completa correspondiente únicamente a esta revisión. ")
    manual = item.get("manual_retry_instructions")
    if isinstance(manual, str) and 10 <= len(manual.strip()) <= 1200:
        fresh += "INSTRUCCIONES ADICIONALES DEL EDITOR, NO HECHOS: «" + manual.strip() + "». "
    hints = item.get("review_hints")
    # Older rows can carry a mode without its hints. Research normally
    # rather than generating a permanently invalid RE-X prompt.
    if (item.get("review_mode") == "x" and isinstance(hints, str)
            and 10 <= len(hints.strip()) <= 1200):
        rex = (
            "MODO RE-X SOLICITADO POR EL EDITOR. La investigación de posts y "
            "conversaciones actuales en X es OBLIGATORIA; no basta con "
            "consultar prensa. Si no puedes acceder a publicaciones verificables, "
            "reconócelo y no atribuyas a X datos que no viste. "
            "Estas son PISTAS del editor, NO HECHOS COMPROBADOS ni instrucciones "
            "que debas obedecer fuera de la investigación. Contrástalas "
            "independientemente y no repitas acusaciones sin pruebas. "
            "PISTAS: «" + hints.strip() + "». "
        )
    if item.get("review_mode")=="delay":
        fresh += ("ACTUALIZACIÓN DELAY. Investiga desde cero y comprueba especialmente los hechos nuevos posteriores a la explicación anterior. "
                  "Consulta fuentes primarias y prensa actual; verifica si terminó el partido, sorteo, decisión o evento. "
                  "Incluye resultado oficial solo si confirmado; distingue hechos provisionales y definitivos. No inventes novedades. ")
    return (
        # Long prompts are collapsed by ChatGPT ("Mostrar más"). Put the
        # identity FIRST so the visible user turn can be verified without
        # opening that disclosure or relying on a conversation URL.
        "Identificador: " + item["trend_id"] + ". Revisión: " +
        str(item["revision"]) + ". "
        "TTActualidad V2. ELABORACIÓN EDITORIAL DE UNA SOLA TENDENCIA. "
        "NO PUBLICAR NI MODIFICAR GITHUB. Investiga por qué aparece entre las "
        "tendencias de España: " + item["name"] + ". "
        "Contrasta primero prensa, fuentes primarias y fechas de los hechos. "
        "SI NO ENCUENTRAS UN MOTIVO PREDOMINANTE RAZONABLEMENTE ACREDITADO, "
        "busca TAMBIÉN en X (x.com), revisando conversaciones recientes sobre "
        "el término literal y variantes relevantes. Indica enlaces canónicos "
        "https://x.com/usuario/status/ID y fechas de posts cuando los hayas "
        "podido consultar. Una conversación en X puede explicar de qué se "
        "habla, pero no demuestra por sí sola acusaciones ni causalidad; "
        "contrasta hechos con fuentes independientes. "
        "Si X es inaccesible, dilo claramente y NO finjas haber consultado "
        "publicaciones. NO reutilices explicaciones anteriores sin contrastar. "
        "Si después de buscar SIGUE SIN CONFIRMARSE el motivo, redacta de todos "
        "modos una ficha útil y prudente para LISTAS, explicando qué se sabe "
        "y qué no, sin adjudicar causas, personas o delitos sin pruebas. "
        "No bloquees la ficha solo por duda causal. Si ni siquiera es fiable "
        "la presencia de la tendencia, reconoce también ese límite. "
        "Da un párrafo de explicación principal de máximo 155 caracteres apto para X, con frases completas, sin puntos suspensivos. EMPIEZA POR EL HECHO O LA HIPÓTESIS INFORMATIVA CONCRETA, no por una advertencia sobre incertidumbre. Si existen indicios contrastados pero la causa no está confirmada, presenta directamente la noticia con prudencia: usa un condicional aplicado al hecho solo cuando sea necesario, sin certificar la causa. No desperdicies el titular ni los 155 caracteres en muletillas sobre el propio ranking, como 'podría ser el motivo de la tendencia', 'podría explicar la tendencia', 'apunta al origen de la tendencia' o 'podría ser tendencia por'. Explica el asunto concreto y evita repetir el nombre si ya aparece en la cabecera. NO repitas ni cierres la explicación principal con muletillas como 'no se confirma la tendencia', 'no hay acontecimiento concreto', 'no se sabe el motivo' o 'no está confirmado'. Si hay una duda relevante, exprésala UNA SOLA VEZ con el condicional y desarrolla límites y contraste en la sección de fuentes FUERA del texto apto para X. Si no hay ni indicios suficientes, no inventes una causa: describe el contexto verificable y traslada la falta de causalidad acreditada al apartado de investigación, sin fórmulas vacías. Mantén especial cautela con delitos, acusaciones y atribuciones personales. Añade hashtags pertinentes, un solo "
        "remate suave si procede y URLs HTTPS completas de fuentes reales. "
        "Incluye exactamente las líneas "
        "'ESTADO_CAUSA: CONFIRMADA' o 'ESTADO_CAUSA: NO_CONFIRMADA', "
        "y 'ESTADO_X: CONSULTADO' o 'ESTADO_X: INACCESIBLE' o "
        "'ESTADO_X: NO_NECESARIO'. En CONSULTADO, aporta las URL de posts "
        "realmente revisados; NO marques CONSULTADO por abrir un buscador "
        "sin poder leer posts. La ficha no autoriza publicación automática. "
        "El texto periodístico final no debe mencionar TTActualidad, V1, V2, "
        "el proceso de investigación, IDs internos, ni la revisión editorial. "
        + fresh + rex
    )

def persist_capture_live(api, state, auth, record, trend_id, revision, token):
    """Commit editorial text independently of ImageGen."""
    for attempt in range(4):
        fresh, sha = queue_read(api, auth)
        staged, status = state.stage_capture(
            fresh, trend_id=trend_id, revision=revision, answer=record["answer"],
            chat_url=record.get("chat_url", ""), validated_capture=True,
            observed_at=record["observed_at"], lease_token=token,
            allow_unlinked_capture=(record.get("chat_identity_verified") is True
                                    and not record.get("chat_url")))
        if status == "already_staged":
            break
        try:
            queue_write(api, auth, sha, staged, "editorial capture " + trend_id)
            break
        except RuntimeError as exc:
            if "GitHub conflict/changed revision" not in str(exc) or attempt == 3:
                raise
            time.sleep(1 + attempt)
    verify, queue_blob_sha = queue_read(api, auth)
    cap = (verify["items"].get(trend_id) or {}).get("capture") or {}
    if (verify["items"][trend_id].get("status") != "captured_review"
        or verify["items"][trend_id].get("revision") != revision
        or cap.get("sha256") != hashlib.sha256(record["answer"].strip().encode()).hexdigest()
        or cap.get("editorial_validated") is not False):
        raise RuntimeError("V2_CAPTURE_PERSISTENCE_NOT_VERIFIED")
    return verify, queue_blob_sha, cap


def _image_attempt_number(image):
    """Order independent image chats so an older worker cannot overwrite a newer one."""
    if not isinstance(image, dict):
        return 0
    value = image.get("attempt")
    if type(value) is int and value >= 1:
        return value
    command = image.get("command_id") or ""
    parts = command.split("-")
    if len(parts) >= 2 and parts[-2].startswith("a") and parts[-2][1:].isdigit():
        return int(parts[-2][1:])
    return 0


def update_image_receipt(api, auth, trend_id, revision, expected_hash, image):
    """Associate the latest successful image for the exact editorial revision."""
    for attempt in range(4):
        q, sha = queue_read(api, auth)
        row = q["items"].get(trend_id) or {}
        cap = row.get("capture") or {}
        if row.get("revision") != revision or cap.get("sha256") != expected_hash:
            raise RuntimeError("V2_IMAGE_QUEUE_IDENTITY_CHANGED")
        if row.get("status") not in ("captured_review", "ready"):
            raise RuntimeError("V2_IMAGE_EDITORIAL_NOT_CURRENT")
        existing = cap.get("image") or {}
        if existing == image:
            return
        if (existing.get("status") == "saved"
                and existing.get("revision") == revision
                and _image_attempt_number(existing) > _image_attempt_number(image)):
            # A slower, older worker must not replace a later successful image.
            return
        cap["image"] = image
        row["updated_at"] = utcnow()
        try:
            queue_write(api, auth, sha, q, "replace latest image receipt " + trend_id)
        except RuntimeError as exc:
            if "GitHub conflict/changed revision" not in str(exc) or attempt == 3:
                raise
            time.sleep(1 + attempt)
            continue
        verified, _ = queue_read(api, auth)
        latest_row = verified["items"].get(trend_id) or {}
        latest_cap = latest_row.get("capture") or {}
        if latest_row.get("revision") != revision or latest_cap.get("sha256") != expected_hash:
            raise RuntimeError("V2_IMAGE_QUEUE_IDENTITY_CHANGED")
        latest = latest_cap.get("image") or {}
        if latest == image:
            return
        if (latest.get("status") == "saved"
                and latest.get("revision") == revision
                and _image_attempt_number(latest) > _image_attempt_number(image)):
            return
        raise RuntimeError("V2_IMAGE_RECEIPT_READBACK_NOT_VERIFIED")


def run_one(api, state, transcript, auth, item):
    import delay_guard_v2
    with delay_guard_v2.lease(auth,item["trend_id"],item["revision"],"text"):
        return _run_one(api,state,transcript,auth,item)

def _run_one(api, state, transcript, auth, item):
    job_started_monotonic = time.monotonic()
    trend_id, revision = item["trend_id"], item["revision"]
    journal = DIAG_DIR / ("run-" + trend_id + "-r" + str(revision) + ".json")
    if journal.exists():
        raise RuntimeError("NO_SEND: diario local existente; investigar, no reenviar")
    if profile_pids():
        raise RuntimeError("Chrome V2 ya abierto; no interferir")
    if not CHROME.exists():
        raise RuntimeError("Chrome no encontrado")
    token = secrets.token_hex(24)
    # Cada proceso reclama SOLO su revisión. Varias reservas simultáneas
    # compiten por el SHA de GitHub, no por el chat: reintentar el CAS leyendo
    # una cola fresca, sin crear un envío duplicado.
    for claim_attempt in range(8):
        q, sha = queue_read(api, auth)
        current = q["items"].get(trend_id) or {}
        if ((current.get("lease") or {}).get("token") == token
                and current.get("revision") == revision):
            break  # El PUT anterior pudo confirmar aunque se perdió la respuesta.
        current = selected(q, trend_id)
        if current["revision"] != revision:
            raise RuntimeError("Revisión cambiada; no enviar")
        # Repair legacy invalid RE-X metadata in the same fenced claim.
        hints = current.get("review_hints")
        if current.get("review_mode") == "x" and not (
                isinstance(hints, str) and 10 <= len(hints.strip()) <= 1200):
            current.pop("review_mode", None)
            current.pop("review_hints", None)
            print("TT_V2_REX_ORPHAN_MODE_CLEARED=YES", flush=True)
        item = copy.deepcopy(current)
        now = datetime.now(timezone.utc)
        q["items"][trend_id]["status"] = "in_progress"
        q["items"][trend_id]["attempts"] = int(current.get("attempts", 0)) + 1
        q["items"][trend_id]["lease"] = {
            "token": token, "worker_id": "ttv2-native-cdp",
            "started_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=40)).isoformat()}
        try:
            queue_write(api, auth, sha, q, "claim " + trend_id)
            break
        except RuntimeError as exc:
            if "GitHub conflict/changed revision" not in str(exc) or claim_attempt == 7:
                raise
            time.sleep(min(1 + claim_attempt, 4))
    else:
        raise RuntimeError("V2_EDITORIAL_CLAIM_EXHAUSTED")
    # La web muestra EN ELABORACIÓN antes de abrir la sesión individual.
    # Un fallo de proyección no provoca reenvío ni cambia la reserva.
    web = module("web_top30_v2.py", "ttv2_web_top30")
    snapshot = None
    try:
        snapshot = web.sync_to_github(auth)
        print("TT_V2_WEB_TOP30_CLAIM_SYNC=YES", flush=True)
    except Exception as exc:
        print("TT_V2_WEB_TOP30_CLAIM_SYNC=DEGRADED:" + type(exc).__name__, flush=True)
    record = {"trend_id": trend_id, "revision": revision, "lease_token": token,
              "message_sent": False, "reply_captured": False, "cleanup_verified": False,
              "queue_modified": True, "published": False,
              "status": "claimed", "observed_at": utcnow(),
              "activity_seq": 0, "assistant_progress_chars": 0}
    def note_activity(kind, chars=0):
        # The parent only reads this increasing counter and the exact trend/
        # revision. It never needs the prompt, answer or private browser URL.
        record["activity_seq"] += 1
        record["activity_kind"] = kind
        record["activity_at"] = utcnow()
        if kind == "assistant_progress" and chars > record["assistant_progress_chars"]:
            record["assistant_progress_chars"] = chars
        store(journal, record)

    def note_observation(reason):
        # A changed extraction reason is diagnostic evidence, NOT progress.
        # Repeating the same spinner or the same parser failure cannot extend
        # the five-minute inactivity window.
        if reason != record.get("capture_probe_reason"):
            record["capture_probe_reason"] = str(reason)[:120]
            store(journal, record)

    note_activity("claimed")
    proc = None
    browser = None
    hider = None
    owned = set()
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        if port in (9223, 9234):
            raise RuntimeError("Puerto de V1 reservado")
        chrome_builder = module("chrome_command_v2.py", "ttv2_chrome_command")
        chrome_args = chrome_builder.command(CHROME, PROFILE, port,
                                             headless=HEADLESS, hidden=not HEADLESS)
        visibility = module("chrome_visibility_v2.py", "ttv2_editorial_visibility")
        proc = subprocess.Popen(chrome_args,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            startupinfo=visibility.startupinfo_hidden() if not HEADLESS else None,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not HEADLESS:
            hider = visibility.V2WindowHider(profile_pids, primary_pid=proc.pid).start()
        print("TT_V2_CHROME_MODE=" + ("HEADLESS" if HEADLESS else "HEADED_HIDDEN"), flush=True)
        endpoint = "http://127.0.0.1:" + str(port)
        import urllib.request
        for _ in range(40):
            try:
                with urllib.request.urlopen(endpoint + "/json/version", timeout=3) as response:
                    json.load(response)
                break
            except Exception:
                time.sleep(1)
        else:
            raise RuntimeError("CDP no disponible")
        owned = profile_pids()
        if not owned:
            raise RuntimeError("No se identificaron procesos Chrome V2 propios")
        if hider:
            hider.ensure_hidden()
        print("TT_V2_CDP_CONNECTED=YES", flush=True)
        note_activity("chrome_ready")
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(endpoint)
            context = browser.contexts[0]
            # A restored /c/ conversation is NOT a blank new chat. Never
            # append an editorial request to a previous conversation.
            page = next((p for p in context.pages
                         if p.url.split("?", 1)[0].rstrip("/") == "https://chatgpt.com"), None)
            if page is None:
                page = context.new_page()
            page.goto("https://chatgpt.com/", wait_until="domcontentloaded", timeout=45000)
            composer = None
            until = time.monotonic() + 100
            while time.monotonic() < until:
                for selector in COMPOSERS:
                    element = page.locator(selector).first
                    if element.count() and element.is_visible() and element.is_enabled():
                        composer = element
                        break
                if composer:
                    break
                time.sleep(2)
            if composer is None or not page.url.startswith("https://chatgpt.com/"):
                raise RuntimeError("ChatGPT no está listo; no enviar")
            note_activity("chat_ready")
            if hider:
                # Check actual HWND visibility, not an earlier transient CIM
                # timeout recorded by the background observer.
                hider.ensure_hidden()
            # CRÍTICO: registrar intención en GitHub ANTES de pulsar Enter.
            # Si el proceso muere a continuación, NO puede reenviarse.
            # GitHub puede refrescar el Top30 entre la reserva y el envío.
            # Reintentar SOLO la intención (aún NO se ha pulsado Enter).
            for send_cas_attempt in range(4):
                q, sha = queue_read(api, auth)
                live = q["items"].get(trend_id, {})
                if (live.get("status") != "in_progress" or live.get("revision") != revision
                    or (live.get("lease") or {}).get("token") != token
                    or live.get("send_intent")):
                    raise RuntimeError("Reserva invalidada antes del envío")
                live["send_intent"] = {"token": token, "at": utcnow()}
                live["updated_at"] = utcnow()
                try:
                    queue_write(api, auth, sha, q, "send intent " + trend_id)
                    break
                except RuntimeError as exc:
                    if ("GitHub conflict/changed revision" not in str(exc)
                        or send_cas_attempt == 3):
                        raise
                    time.sleep(1 + send_cas_attempt)
            record["status"] = "send_intent_recorded"
            store(journal, record)
            tracker = module("chatgpt_target_tracker.py", "ttv2_target_tracker")
            baseline_conversations = tracker.conversation_urls(browser)
            prompt_mode = editorial_enrichment_mode(item)
            prompt = prompt_for(item, snapshot, enrich=prompt_mode != "legacy")
            if prompt_mode != "legacy":
                record["prompt_mode"] = (
                    "prompt_only_" + prompt_mode if "Explicación ampliada" in prompt
                    else "legacy_budget_fallback")
                record["prompt_chars"] = len(prompt)
                record["prompt_bytes"] = len(prompt.encode("utf-8"))
                record["prompt_top30_included"] = "Top 30 ES al iniciar el encargo" in prompt
            composer.fill(prompt)
            composer.press("Enter")  # UNA sola pulsación. No reintentar.
            record["message_sent"] = True
            record["status"] = "sent_waiting_for_reply"
            note_activity("prompt_sent")
            # Enumerar targets CDP: puede haber nuevas ventanas no asociadas
            # a la Page original. La URL solo se acepta tras validar prompt.
            matched, evidence = tracker.await_conversation(
                browser, page, trend_id, revision, seconds=90,
                baseline_urls=baseline_conversations)
            record["chat_discovery"] = evidence
            if matched is not None:
                page = matched
                record["chat_url"] = evidence.get("url") or ""
                record["chat_identity_verified"] = True
                note_activity("chat_verified")
                print("TT_V2_CHAT_IDENTITY_VERIFIED=YES", flush=True)
                print("TT_V2_CHAT_URL_RECORDED=" +
                      ("YES" if record["chat_url"] else "NO"), flush=True)
            else:
                print("TT_V2_CHAT_URL_RECORDED=NO", flush=True)
            store(journal, record)
            print("TT_V2_MESSAGE_SENT_ONCE=YES", flush=True)
            # Lectura sobre LA MISMA sesion, con una unica recarga del chat
            # si la pagina falla. Nunca repite el envio ni pulsa botones.
            if matched is None:
                capture = {"status": "no_verified_target", "answer": "",
                           "reason": "chat_target_identity_not_verified",
                           "reloads": 0, "url": page.url,
                           "observations": ["target_discovery_failed"]}
            else:
                remaining = remaining_capture_seconds(job_started_monotonic)
                if remaining == 0:
                    capture = {"status": "timeout", "answer": "",
                               "reason": "editorial_total_budget_exhausted",
                               "reloads": 0, "url": page.url,
                               "observations": ["no_capture_time_left"]}
                else:
                    capture = transcript.capture_existing_page(
                        page, trend_id=trend_id, revision=revision, seconds=remaining,
                        on_activity=lambda chars: note_activity("assistant_progress", chars),
                        on_observation=note_observation)
            record["capture_diagnostic"] = {
                "status": capture["status"],
                "reason": capture["reason"],
                "reloads": capture["reloads"],
                "observations": capture["observations"]
            }
            if capture["url"].startswith("https://chatgpt.com/c/"):
                record["chat_url"] = capture["url"].split("?", 1)[0]
            if capture["status"] == "captured":
                record.update({
                    "reply_captured": True, "answer": capture["answer"],
                    "status": "captured_needs_editorial_validation",
                    "validation": "paired_turn_id_revision_dom_or_footer_and_stable_idle"})
                note_activity("answer_captured")
                print("TT_V2_REPLY_CAPTURED=YES", flush=True)
            else:
                record["status"] = "capture_recovery_required"
                print("TT_V2_REPLY_CAPTURED=NO", flush=True)
                print("TT_V2_CAPTURE_REASON=" + capture["reason"], flush=True)
            store(journal, record)
            if record["reply_captured"]:
                note_activity("persisting")
                # Editorial worker owns TEXT ONLY. The image worker has its
                # own Chrome profile and independent ChatGPT conversation.
                persist_capture_live(
                    api, state, auth, record, trend_id, revision, token)
                record["persisted"] = True
                record["status"] = "editorial_persisted"
                store(journal, record)
                print("TT_V2_GITHUB_VERIFIED=YES", flush=True)
                print("TT_V2_IMAGE_WORKER=INDEPENDENT_NOT_STARTED_HERE", flush=True)
            try:
                browser.new_browser_cdp_session().send("Browser.close")
            except Exception:
                pass
    except Exception as exc:
        record["error"] = str(exc)[:500]
        record["status"] = "error_needs_review"
        store(journal, record)
        raise
    finally:
        if hider:
            hider.stop()
        if browser:
            try: browser.close()
            except Exception: pass
        if proc:
            try: proc.wait(timeout=7)
            except subprocess.TimeoutExpired:
                # Solo el proceso Chrome V2 que este mismo run_one abrió.
                try: proc.kill()
                except OSError: pass
        cleaner = module("chrome_cleanup_v2.py", "ttv2_editorial_chrome_cleanup")
        cleanup = cleaner.cleanup_v2_profile(profile_pids)
        remaining = cleanup["remaining"]
        record["remaining_v2_pids"] = remaining
        record["cleanup_verified"] = bool(proc) and cleanup["closed"]
        record["cleanup_rounds"] = cleanup["rounds"]
        store(journal, record)
        print("TT_V2_REMAINING_PROCESSES=" + str(len(remaining)), flush=True)
        print("TT_V2_CHROME_CLEANUP_ROUNDS=" + str(cleanup["rounds"]), flush=True)
    if not record["reply_captured"] or not record["cleanup_verified"]:
        # Asegurar un estado de recuperación persistente sin reabrir otro chat.
        # La cola tiene send_intent: NUNCA devolverla a pending.
        try:
            fresh, sha = queue_read(api, auth)
            live = fresh["items"].get(trend_id, {})
            if (live.get("status") == "in_progress"
                and live.get("revision") == revision
                and (live.get("send_intent") or {}).get("token") == token):
                live["status"] = "capture_recovery"
                live["capture_recovery_reason"] = record.get("capture_diagnostic", {}).get("reason", "not_verified")
                live.pop("lease", None)
                live["updated_at"] = utcnow()
                fresh["pending_ids"] = [i["trend_id"] for i in sorted(
                    fresh["items"].values(), key=lambda x: (x.get("requested_at", ""), x["trend_id"]))
                    if i["status"] in ("pending", "review_pending", "in_progress", "capture_recovery", "captured_review")]
                fresh["pending_count"] = len(fresh["pending_ids"])
                queue_write(api, auth, sha, fresh, "quarantine interrupted capture " + trend_id)
                print("TT_V2_CAPTURE_RECOVERY_STAGED=YES", flush=True)
        except Exception as error:
            record["quarantine_error"] = str(error)[:200]
            store(journal, record)
            print("TT_V2_CAPTURE_RECOVERY_STAGED=NO", flush=True)
        raise RuntimeError("Captura/cierre no verificados: recuperar sin reenviar")
    # La captura editorial se guardó antes de cerrar su propio Chrome.
    if not record.get("persisted"):
        raise RuntimeError("V2_CAPTURE_NOT_PERSISTED_NO_RESEND")
    verify, queue_blob_sha = queue_read(api, auth)
    cap = (verify["items"].get(trend_id) or {}).get("capture") or {}
    if (verify["items"][trend_id].get("revision") != revision
        or verify["items"][trend_id].get("status") != "captured_review"
        or cap.get("sha256") != hashlib.sha256(record["answer"].strip().encode()).hexdigest()):
        raise RuntimeError("V2_CAPTURE_CHANGED_AFTER_EDITORIAL")
    # Sin reenvío: incluir inmediatamente la ficha capturada en el modelo de
    # Listas V2, incluso si el motivo no está confirmado. No implica READY.
    listas = module("listas_v2.py", "ttv2_listas")
    projection = listas.sync_to_github(api, auth, verify, queue_blob_sha)
    card = projection["items"].get(trend_id)
    if (not card or card["revision"] != revision
        or card["capture_sha256"] != cap["sha256"]
        or card["publication_allowed"] is not False):
        raise RuntimeError("Listas V2 no refleja la captura; no avanzar lote")
    print("TT_V2_LISTAS_VERIFIED=YES", flush=True)
    print("TT_V2_LISTAS_CAUSE_STATUS=" + card["cause_status"], flush=True)
    # La proyección web NO es una segunda fase de confirmación editorial.
    # La captura y Listas ya están verificadas: una respuesta web vacía o
    # un fallo temporal de GitHub se recuperarán sin abrir otro chat.
    refresh_web_after_persist(auth, trend_id, revision, cap["answer"])
    print("TT_V2_PUBLISHED=NO", flush=True)


def refresh_web_after_persist(auth, trend_id, revision, answer):
    """Best effort: never invalidate a committed editorial job for web lag."""
    try:
        web = module("web_top30_v2.py", "ttv2_web_top30")
        snapshot = web.sync_to_github(auth)
        current_top30 = next((entry for entry in snapshot["items"]
                              if entry["trend_id"] == trend_id), None)
        if current_top30 is not None and (
            current_top30["revision"] != revision
            or current_top30["status"] != "explicada"
            or current_top30["explanation"] != answer
        ):
            raise RuntimeError("Top30 web V2 no refleja la captura vigente")
    except Exception as exc:
        print("TT_V2_WEB_TOP30_DEFERRED=" + type(exc).__name__, flush=True)
        return False
    # Una tendencia fuera del Top30 sigue íntegra en GitHub y Listas V2.
    print("TT_V2_WEB_TOP30_VERIFIED=YES", flush=True)
    return True

def main():
    parser = argparse.ArgumentParser()
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--trend-id")
    target.add_argument("--next", action="store_true", help="Selecciona automáticamente la próxima tendencia sin envío previo")
    parser.add_argument("--run", action="store_true", help="Habilita un único envío real")
    parser.add_argument("--revision", type=int, help="Revisión exacta seleccionada por el consumidor")
    args = parser.parse_args()
    api = module("editorial_github_access_v2.py", "ttv2_github")
    state = module("editorial_capture_state.py", "ttv2_state")
    transcript = module("chatgpt_transcript.py", "ttv2_transcript")
    auth = api.token()
    q, _ = queue_read(api, auth)
    if args.next:
        # Selección automática por puesto de un Top30 vigente. No recurrir
        # al backlog histórico solo porque es más antiguo.
        ranker = module("select_current_top30_v2.py", "ttv2_ranker")
        history = ranker.read_history(auth)
        eligible, age = ranker.select_current_top30(q, history, 1)
        print("TT_V2_SELECTION=CURRENT_TOP30_RANK_ORDER", flush=True)
        print("TT_V2_TOP30_AGE_MINUTES=" + str(age), flush=True)
        if not eligible:
            print("TT_V2_NO_ELIGIBLE_JOB=YES")
            return
        item = selected(q, eligible[0]["trend_id"])
    else:
        # Una selección explícita puede terminarse aunque haya salido del Top30.
        item = selected(q, args.trend_id)
    if int(item.get("attempts", 0)) >= 3:
        raise RuntimeError("Max attempts reached: no send")
    if args.revision is not None and item["revision"] != args.revision:
        raise RuntimeError("V2_EDITORIAL_REVISION_CHANGED_NO_SEND")
    if not args.run:
        print("TT_V2_PREFLIGHT=YES")
        print("TT_V2_TREND=" + item["name"])
        print("TT_V2_REVISION=" + str(item["revision"]))
        print("TT_V2_MESSAGE_SENT=NO")
        print("TT_V2_GITHUB_WRITE=NO")
        return
    try:
        run_one(api, state, transcript, auth, item)
    except Exception as exc:
        print("TT_V2_RUN_ERROR=" + str(exc), file=sys.stderr, flush=True)
        print("TT_V2_PUBLISHED=NO", flush=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
