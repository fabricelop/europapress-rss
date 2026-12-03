"""Independent, fail-closed hourly news contract sourced from V2 trends.

No browser, Cloudflare write, News V2 legacy job or automatic X publication.
The model suggests articles; trusted code owns IDs, photos and persistence.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from .news_bol_identity_v2 import bol_identity_proof
from .selection_v1_parity_v2 import same_editorial_fact
from .identity_v2 import comparable_url, event_actions, event_stage, tokens

BRANCH = "feature/ttactualidad-v2-clean"
REPO = "fabricelop/europapress-rss"
PATH = "v2/ttittulares/state/trend-hourly-news.json"
TREND = re.compile(r"trv2-[a-f0-9]{24}\Z")
NEWS = re.compile(r"ttn2-[a-f0-9]{24}\Z")
KEY = re.compile(r"[a-z0-9][a-z0-9-]{9,119}\Z")
MARKER_BEGIN = "TTN2_EDITORIAL_BEGIN"
MARKER_END = "TTN2_EDITORIAL_END"
LIMIT = 4


class HourlyContractError(ValueError):
    pass


def require(condition, error):
    if not condition:
        raise HourlyContractError(error)


def stamp(value):
    require(isinstance(value, str), "HOURLY_INVALID_TIMESTAMP")
    try:
        date = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HourlyContractError("HOURLY_INVALID_TIMESTAMP") from None
    require(date.tzinfo is not None, "HOURLY_INVALID_TIMESTAMP")
    return date.astimezone(timezone.utc)


def clean_text(value, min_length, max_length, error):
    require(isinstance(value, str) and min_length <= len(value.strip()) <= max_length,
            error)
    require(not any(ord(c) < 32 and c not in "\n\t" for c in value), error)
    return value.strip()


def public_url(value):
    require(isinstance(value, str) and len(value) <= 2500, "HOURLY_SOURCE_URL_INVALID")
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    require(parts.scheme == "https" and "." in host and not parts.username
            and not parts.password and parts.port in (None, 443)
            and not parts.fragment and not any(ch.isspace() for ch in value),
            "HOURLY_SOURCE_URL_INVALID")
    require(not host.endswith((".local", ".test", ".invalid"))
            and host not in ("chatgpt.com", "example.com", "x.com", "twitter.com"),
            "HOURLY_SOURCE_URL_INVALID")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise HourlyContractError("HOURLY_SOURCE_URL_INVALID")
    return value


def source_domain(url):
    host = urlsplit(url).hostname.lower().removeprefix("www.")
    labels = host.split(".")
    return ".".join(labels[-3:] if ".".join(labels[-2:]) in ("co.uk", "com.au", "com.br") else labels[-2:])


def stable_id(key):
    return "ttn2-" + hashlib.sha256(("trend-news-hourly-v1:" + key).encode()).hexdigest()[:24]


def normalized_title(value):
    value = unicodedata.normalize("NFKD", value).casefold()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9ñ]+", " ", value)).strip()


# The relationship badge is intentionally broad; a durable duplicate veto
# needs stronger evidence. Compare only BOL, never Radar headlines.
_BOL_DUPLICATE_WINDOW = timedelta(days=7)
_BOL_GENERIC = set("""noticia noticias nuevo nueva nuevos nuevas hecho hechos dato datos
    confirma confirmado avance avances informacion acontecimiento anterior anteriores
    actualidad personas persona gobierno presidente ministro partido pais paises ciudad
    estado equipo mundo ultima hora lunes martes miercoles jueves viernes sabado domingo
    hoy ayer presenta anuncia explica publica declarado declara ano anos mes meses
    millones euros medida medidas cambia cambio importante detalles""".split())


def _bol_fact_signature(value):
    if not isinstance(value, str):
        return ""
    # Preserve negation, words and numeric punctuation; only normalize
    # typography/case/whitespace, not meaning or numeric values.
    text = "".join(c for c in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(c))
    return " ".join(text.strip().rstrip(".").split())


def _bol_specific(value):
    return {word for word in tokens(value) if not word.isdigit() and word not in _BOL_GENERIC}


def _bol_source_keys(row):
    result = set()
    sources = row.get("source_evidence")
    if not isinstance(sources, list):
        return result
    for evidence in sources:
        if not isinstance(evidence, dict):
            continue
        key = comparable_url(evidence.get("url"))
        if key and key.startswith("https://") and urlsplit(key).path:
            result.add(key)
    return result


def same_bol_new_fact(candidate, prior):
    """High-precision guard; shared links alone or similarity are never enough.

    Exact specific fact text, two shared independent article URLs, comparable
    headline anchors, compatible numerical/action details and a recent window.
    A possible relation that fails any test remains a separate article.
    """
    if candidate.get("origin") != "trend_hourly" or prior.get("origin") != "trend_hourly":
        return False
    fact = _bol_fact_signature(candidate.get("new_fact"))
    if not fact or fact != _bol_fact_signature(prior.get("new_fact")) or len(_bol_specific(fact)) < 6:
        return False
    try:
        if abs(stamp(candidate.get("verified_at")) - stamp(prior.get("verified_at"))) > _BOL_DUPLICATE_WINDOW:
            return False
    except (HourlyContractError, OverflowError):
        return False
    title, old_title = candidate.get("title"), prior.get("title")
    if not isinstance(title, str) or not isinstance(old_title, str):
        return False
    if len(_bol_specific(title) & _bol_specific(old_title)) < 2:
        return False
    nums = lambda value: set(re.findall(r"\b\d+(?:[.,]\d+)*\b", value))
    a_nums, b_nums = nums(title), nums(old_title)
    if a_nums and b_nums and a_nums != b_nums:
        return False
    a_actions, b_actions = event_actions(title), event_actions(old_title)
    if event_stage(title) != event_stage(old_title) or (a_actions and b_actions and not a_actions & b_actions):
        return False
    shared = _bol_source_keys(candidate) & _bol_source_keys(prior)
    return len({source_domain(url) for url in shared}) >= 2


def empty_feed():
    return {"schema_version": 1, "project": "ttittulares-v2",
            "kind": "trend_hourly_news", "items": []}


def validate_feed(feed):
    require(isinstance(feed, dict) and feed.get("schema_version") == 1
            and feed.get("project") == "ttittulares-v2"
            and feed.get("kind") == "trend_hourly_news"
            and isinstance(feed.get("items"), list), "HOURLY_FEED_INVALID")
    seen = set()
    for row in feed["items"]:
        require(isinstance(row, dict) and NEWS.fullmatch(str(row.get("id", "")))
                and KEY.fullmatch(str(row.get("story_key", "")))
                and row["id"] == stable_id(row["story_key"]), "HOURLY_FEED_ID_INVALID")
        require(row["id"] not in seen, "HOURLY_FEED_DUPLICATE_ID")
        seen.add(row["id"])
    return feed


def snapshot_trends(top30, queue, visibility, *, include_pending=False):
    """Return only current explained revisions; attach image only with visible=1.

    A missing, failed or partial Cloudflare visibility read yields zero images.
    The queue is the repository's actual latest image/sha authority.
    """
    require(isinstance(top30, dict) and isinstance(top30.get("items"), list),
            "HOURLY_TOP30_INVALID")
    require(isinstance(queue, dict) and isinstance(queue.get("items"), dict),
            "HOURLY_TREND_QUEUE_INVALID")
    prefs = {}
    if isinstance(visibility, dict) and isinstance(visibility.get("visibility"), list):
        for row in visibility["visibility"]:
            if (isinstance(row, dict) and TREND.fullmatch(str(row.get("trend_id", "")))
                    and type(row.get("revision")) is int and row.get("visible") in (0, 1)):
                prefs[(row["trend_id"], row["revision"])] = row["visible"]
    trends = []
    for row in top30["items"][:30]:
        tid, rev = row.get("trend_id"), row.get("revision")
        if (not isinstance(tid, str) or not TREND.fullmatch(tid)
                or type(rev) is not int or rev < 1
                or (not include_pending and row.get("status") != "explicada")
                or (row.get("status") == "explicada" and not isinstance(row.get("explanation"), str))):
            continue
        record = queue["items"].get(tid) or {}
        if (record and record.get("revision") != rev or
                not include_pending and record.get("status") not in ("captured_review", "ready", "published")):
            continue
        capture = record.get("capture") or {}
        # Images must be saved for the CURRENT explanatory revision, not a past one.
        image = capture.get("image") or {}
        image_path = None
        if (row.get("status") == "explicada" and prefs.get((tid, rev)) == 1
                and row.get("image_available") is True
                and capture.get("revision") == rev and image.get("revision") == rev
                and image.get("status") == "saved" and image.get("backend") == "github_v1_style"
                and re.fullmatch(r"[a-f0-9]{64}", str(image.get("sha256", "")))):
            mime = image.get("mime")
            ext = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}.get(mime)
            legacy = (f"v2/ttendencias/generated-images/{tid}-r{rev}-{image['sha256'][:24]}.{ext}"
                      if ext else "")
            stable = f"v2/ttendencias/generated-images/{tid}.image"
            if image.get("path") in (legacy, stable):
                image_path = image["path"]
        trends.append({"trend_id": tid, "revision": rev, "rank": row.get("rank"),
                       "name": str(row.get("name", ""))[:150],
                       "captured_at": row.get("captured_at"),
                       "explanation": (row.get("explanation") or "")[:1500] if row.get("status") == "explicada" else "",
                       "image_path": image_path})
    return trends


def select_manual_trends(trends, selection):
    """Use the trusted snapshot frozen at the click, not a later mutable Top30.

    Legacy two-field tickets retain their strict revision check. A frozen
    snapshot contains hints, not verified news; ChatGPT must investigate anew.
    Only the current exact revision may contribute a visible photo.
    """
    require(isinstance(selection, list) and 1 <= len(selection) <= 30,
            "BOL_SELECTION_INVALID")
    by_id = {row["trend_id"]: row for row in trends}
    seen, chosen = set(), []
    for item in selection:
        require(isinstance(item, dict) and set(item) in ({"trend_id", "revision"},
                                                        {"trend_id", "revision", "snapshot"})
                and isinstance(item["trend_id"], str) and TREND.fullmatch(item["trend_id"])
                and type(item["revision"]) is int and item["revision"] > 0
                and item["trend_id"] not in seen, "BOL_SELECTION_INVALID")
        row = by_id.get(item["trend_id"])
        if "snapshot" in item:
            snap = item["snapshot"]
            require(isinstance(snap, dict) and set(snap) ==
                    {"rank", "name", "captured_at", "explanation"}
                    and (snap["rank"] is None or
                         type(snap["rank"]) is int and 1 <= snap["rank"] <= 30)
                    and isinstance(snap["name"], str) and 1 <= len(snap["name"]) <= 150
                    and (snap["captured_at"] is None or isinstance(snap["captured_at"], str)
                         and len(snap["captured_at"]) <= 100)
                    and isinstance(snap["explanation"], str)
                    and len(snap["explanation"]) <= 1500, "BOL_SELECTION_INVALID")
            row = {"trend_id": item["trend_id"], "revision": item["revision"],
                   **snap, "image_path": (row.get("image_path") if row is not None
                       and row["revision"] == item["revision"] else None)}
        else:
            require(row is not None and row["revision"] == item["revision"],
                    "BOL_SELECTION_OUTDATED")
        seen.add(item["trend_id"])
        chosen.append(row)
    return chosen


BOL_HISTORY_BUDGET = 240_000
BOL_PROMPT_BUDGET = 360_000


def _compact_bytes(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def compact_bol_history(history, *, budget=BOL_HISTORY_BUDGET):
    """Keep every identity, title and date; include full facts within budget.

    No persistent index, duplicate database, or silent 200-story cutoff.
    A partial factual context is explicitly labeled, and persistence still
    compares against the complete authoritative feed.
    """
    rows = [[x.get("story_key"), x.get("title"), x.get("verified_at"), None]
            for x in history]
    require(_compact_bytes(rows) <= budget, "BOL_HISTORY_INDEX_BUDGET_EXCEEDED")
    remaining = budget - _compact_bytes(rows)
    omitted = 0
    # Prefer newest verification times, including updated older identities.
    order = sorted(range(len(history)), key=lambda i: str(history[i].get("verified_at") or ""), reverse=True)
    for i in order:
        fact = history[i].get("new_fact")
        if fact is None:
            continue
        extra = _compact_bytes(fact) - 4
        if extra <= remaining:
            rows[i][3] = fact
            remaining -= extra
        else:
            omitted += 1
    return rows, omitted


def bounded_bol_prompt(prompt):
    require(len(prompt.encode("utf-8")) <= BOL_PROMPT_BUDGET, "BOL_PROMPT_BUDGET_EXCEEDED")
    return prompt


def build_prompt(run_id, command_id, trends, history, radar_titles, *, now, manual=False):
    require(NEWS.fullmatch(run_id), "HOURLY_RUN_ID_INVALID")
    require(len(trends) <= 30, "HOURLY_TOO_MANY_TRENDS")
    history_rows, omitted = compact_bol_history(history)
    context = {"event_id": run_id, "revision": 1, "command_id": command_id,
               "hour_utc": now.isoformat(), "manual_selection": manual,
               "current_trends": [{key: row[key] for key in
                                   ("trend_id", "revision", "rank", "name", "captured_at", "explanation")}
                                  for row in trends],
               "photo_candidates_visible_on_v2": [
                   {"trend_id": row["trend_id"], "name": row["name"], "rank": row["rank"]}
                   for row in trends if row.get("image_path")],
               "existing_news_columns": ["story_key", "title", "verified_at", "new_fact"],
               "existing_news_count": len(history_rows),
               "existing_news_facts_omitted": omitted,
               "existing_news": history_rows}
    # ChatGPT may collapse a long user bubble to the first few visible words.
    # Use a compact 128-bit proof as the FIRST line so that the existing
    # confirmation reader can identify this exact send even in that layout.
    # Keep the full identity for the model's editorial response contract.
    submission_identity = json.dumps({"event_id": run_id, "revision": 1,
                                      "command_id": command_id},
                                     ensure_ascii=False, separators=(",", ":"))
    output_rule = (
        "Devuelve una única respuesta que sea EXCLUSIVAMENTE un objeto JSON completo. "
        "Comienza directamente con { y termina con }. Sin marcadores de apertura o cierre, "
        "sin bloque Markdown, prólogos ni mensajes parciales. Si no hay noticias verificadas, "
        "el JSON completo debe incluir articles: []. "
        if manual else
        "Entrega solo un JSON entre los marcadores exactos TTN2_EDITORIAL_BEGIN y "
        "TTN2_EDITORIAL_END. "
    )
    return bounded_bol_prompt(bol_identity_proof(run_id, 1, command_id) + "\n"
            "TTN2_BOL_SUBMISSION_ID " + submission_identity + "\n"
            "TTActualidad · BOLETÍN "+("MANUAL BOL" if manual else "HORARIO")+" DE NOTICIAS A PARTIR DE TENDENCIAS. "
            "Una única conversación NUEVA, investigación real, y NINGUNA publicación.\n"
            "La entrada ya está recogida de GitHub por el programa; no modifiques repositorios. "
            "No invoques ImageGen ni generes imágenes. Las explicaciones de tendencias son PISTAS, "
            "no fuentes verificadas. Verifica cada hecho y fecha mediante prensa o fuentes primarias actuales.\n"
            "Agrupa términos que traten el mismo hecho, hasta 4 noticias REALMENTE nuevas. "
            "Puedes desarrollar noticias del radar: el radar no es el historial de BOL. "
            "Si no hay hechos nuevos frente a noticias ya escritas por BOL, devuelve articles: []. "
            "No conviertas saludos, etiquetas vagas, rumores ni el propio trending en noticias. "
            "Un partido acabado exige resultado FINAL contrastado. Dos fuentes independientes "
            "HTTPS con URL canónica comprobable por artículo; distingue el hecho del supuesto motivo de tendencia. "
            "No repitas noticias ya redactadas por BOL; una actualización debe contener HECHOS NUEVOS identificados.\n"
            "No crees otra story_key para el mismo hecho solo porque cambie el titular. "
            "Expresa en new_fact el avance concreto, con entidades, acción, cifras o fechas pertinentes; "
            "no uses frases genéricas de novedad.\n"
            + output_rule + "Formato: {event_id,revision,command_id,articles:[{story_key," 
            "title,summary,body,x_text,new_fact,trend_ids,source_evidence:[{url,publisher,title}]," 
            "image_candidate_trend_id}]}. story_key: identificador semántico estable en minúsculas "
            "y guiones (10-120 caracteres) que incluya EL HECHO concreto; reutiliza el existente "
            "si sería la misma noticia. body: 500-4500 caracteres, artículo periodístico largo, "
            "sin instrucciones internas, con fechas y contexto; summary <=280 caracteres; "
            "x_text <=250 caracteres listo para @ttittulares, objetivo 235-250 si hay hechos suficientes; "
            "prioriza hechos contrastados y contexto útil, añade 1-3 hashtags pertinentes si caben "
            "dentro de 250 incluyendo espacios. No rellenes ni sacrifiques hechos por etiquetas. "
            "El compositor añade el enlace (23 caracteres ponderados por X más salto de línea); "
            "el total debe ser <=280. Sin afirmar publicación. "
            "trend_ids: IDs exactos de las tendencias que originan el artículo; "
            "image_candidate_trend_id: el MEJOR de los photo_candidates_visible_on_v2 "
            "que también esté en trend_ids; null solamente si no hay ninguno relacionado. "
            "El programa comprueba de nuevo identidad y disponibilidad antes de usarlo. "
            "Cada fuente debe acreditar los hechos con un dominio editorial independiente. "
            "No inventes citas, enlaces ni atribuciones. Si falta evidencia, omite el artículo. "
            "Escribe las URL como https://dominio/ruta, sin escapes Markdown ante : o .; "
            "verifica que el JSON sea válido.\n"
            "existing_news contiene todas las identidades BOL; cada fila sigue existing_news_columns. "
            "Un new_fact nulo no demuestra que no existan hechos previos; si el titular coincide, "
            "no inventes una identidad ni una actualización sin evidencia.\n"
            "CONTEXTO JSON:\n" + json.dumps(context, ensure_ascii=False, separators=(",", ":")))


# Accept only Markdown-style \: and \. accidentally inserted into HTTPS
# source URLs by ChatGPT. Never rewrite editorial prose or other JSON fields.
_BOL_HTTPS_URL_FIELD = re.compile(
    r'("url"\s*:\s*")(https(?:\\:|:)(?:\\/|/){2}[^"\r\n]{0,2500})(")'
)


def load_bol_json(payload):
    try:
        return json.loads(payload)
    except json.JSONDecodeError:
        pass

    def fix_url(match):
        link = match.group(2).replace(r"\:", ":").replace(r"\.", ".")
        return match.group(1) + link + match.group(3)

    repaired = _BOL_HTTPS_URL_FIELD.sub(fix_url, payload)
    # Other bad escapes, incomplete JSON, and wrong identity remain rejected.
    return json.loads(repaired)


def _answer_articles(answer, *, run_id, command_id):
    begin, end = answer.find(MARKER_BEGIN), answer.find(MARKER_END)
    if begin >= 0 or end >= 0:
        require(begin >= 0 and end > begin, "HOURLY_RESPONSE_INCOMPLETE")
        payload = answer[begin + len(MARKER_BEGIN):end].strip()
    else:
        # Manual BOL returns a complete, unmarked JSON document. Retain the
        # legacy framed form, but never accept a half-written framed reply.
        payload = answer.strip()
    if payload.startswith("```json"):
        payload = payload[7:].strip()
    if payload.startswith("```"):
        payload = payload[3:].strip()
    if payload.endswith("```"):
        payload = payload[:-3].strip()
    try:
        data = load_bol_json(payload)
    except (ValueError, TypeError):
        raise HourlyContractError("HOURLY_RESPONSE_NOT_JSON") from None
    require(isinstance(data, dict) and data.get("event_id") == run_id
            and data.get("revision") == 1 and data.get("command_id") == command_id,
            "HOURLY_RESPONSE_IDENTITY_MISMATCH")
    articles = data.get("articles")
    require(isinstance(articles, list) and len(articles) <= LIMIT,
            "HOURLY_ARTICLE_COUNT_INVALID")
    return articles


def parse_answer(answer, *, run_id, command_id, trends, existing, radar_titles, now,
                 prevent_fact_duplicates=True):
    articles = _answer_articles(answer, run_id=run_id, command_id=command_id)
    known = {t["trend_id"] for t in trends}
    existing_keys = {x.get("story_key") for x in existing}
    # Radar coverage is a short alert, not a previously written BOL article.
    existing_titles = [x.get("title", "") for x in existing]
    new_keys = set()
    accepted = []
    for item in articles:
        require(isinstance(item, dict), "HOURLY_ARTICLE_INVALID")
        key = item.get("story_key")
        require(isinstance(key, str) and KEY.fullmatch(key), "HOURLY_STORY_KEY_INVALID")
        # Skip a prior BOL article without losing other independently new ones.
        if key in existing_keys or key in new_keys:
            continue
        title = clean_text(item.get("title"), 25, 200, "HOURLY_TITLE_INVALID")
        if any(normalized_title(title) == normalized_title(old)
               or same_editorial_fact(title, old) for old in existing_titles if old):
            continue
        trend_ids = item.get("trend_ids")
        require(isinstance(trend_ids, list) and trend_ids
                and len(trend_ids) <= 30 and len(set(trend_ids)) == len(trend_ids)
                and all(t in known for t in trend_ids), "HOURLY_TREND_RELATION_INVALID")
        evidence, domains = [], set()
        for source in item.get("source_evidence") or []:
            require(isinstance(source, dict), "HOURLY_SOURCE_INVALID")
            url = public_url(source.get("url"))
            domains.add(source_domain(url))
            evidence.append({"url": url,
                             "publisher": clean_text(source.get("publisher"), 2, 150, "HOURLY_SOURCE_INVALID"),
                             "title": clean_text(source.get("title"), 8, 300, "HOURLY_SOURCE_INVALID")})
        require(2 <= len(evidence) <= 12 and len(domains) >= 2,
                "HOURLY_TWO_SOURCES_REQUIRED")
        candidate = item.get("image_candidate_trend_id")
        require(candidate is None or candidate in trend_ids, "HOURLY_IMAGE_RELATION_INVALID")
        related_with_image = [t for t in trends if t["trend_id"] in trend_ids and t.get("image_path")]
        # Model chooses the best eligible photo; if it omitted one, choose
        # the best-ranked related eligible trend, never an invisible photo.
        if candidate is None and related_with_image:
            candidate = min(related_with_image, key=lambda t: t.get("rank") or 999)["trend_id"]
        image = next((t["image_path"] for t in related_with_image if t["trend_id"] == candidate), None)
        x_text = clean_text(item.get("x_text"), 30, 250, "HOURLY_X_TEXT_INVALID")
        require(len(x_text.encode("utf-16-le")) // 2 <= 250, "HOURLY_X_TEXT_INVALID")
        row = {"id": stable_id(key), "story_key": key, "origin": "trend_hourly",
                         "title": title,
                         "summary": clean_text(item.get("summary"), 40, 280, "HOURLY_SUMMARY_INVALID"),
                         "body": clean_text(item.get("body"), 500, 4500, "HOURLY_BODY_INVALID"),
                         "x_text": x_text,
                         "new_fact": clean_text(item.get("new_fact"), 30, 500, "HOURLY_NEW_FACT_INVALID"),
                         "trend_ids": trend_ids, "source_evidence": evidence,
                         "image_url": ("https://raw.githubusercontent.com/" + REPO + "/" + BRANCH + "/" + image)
                                      if image else None,
                         "verified_at": now.isoformat().replace("+00:00", "Z")}
        if prevent_fact_duplicates and any(same_bol_new_fact(row, old) for old in [*existing, *accepted]):
            continue
        accepted.append(row)
        new_keys.add(key)
        existing_titles.append(title)
    return accepted


def merge_feed(feed, proposals):
    validate_feed(feed)
    items = list(feed["items"])
    keys = {x["story_key"] for x in items}
    for row in proposals:
        if row["story_key"] in keys or any(same_editorial_fact(row["title"], x["title"])
                                          or same_bol_new_fact(row, x) for x in items):
            continue
        items.append(row)
        keys.add(row["story_key"])
    return {**feed, "items": items}


# Evolution is deliberately separate from the deployed legacy BOL contract.
# A caller must opt in, and keep the trusted original feed for CAS updates.
def _article_fingerprint(row):
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True,
        separators=(",", ":")).encode("utf-8")).hexdigest()


def prepare_bol_orders(orders, existing):
    """Resolve only trusted claimed order identities against the exact feed."""
    require(isinstance(orders, (list, tuple)) and len(orders)<=4, "BOL_CONTROL_ORDERS_INVALID")
    by_id = {x["id"]:x for x in existing}
    result = []
    seen = set()
    for order in orders:
        require(isinstance(order,dict) and order.get("kind") in ("rewrite","defer") and
                order.get("state") == "running", "BOL_CONTROL_ORDER_INVALID")
        for field in ("order_id","ticket_id"):
            require(isinstance(order.get(field),str) and
                    re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}",order[field]),
                    "BOL_CONTROL_ORDER_INVALID")
        old = by_id.get(order.get("event_id"))
        require(old is not None and old.get("story_key")==order.get("story_key") and
                old.get("verified_at")==order.get("base_verified_at") and old["id"] not in seen,
                "BOL_CONTROL_ORDER_STALE")
        require(stamp(order.get("requested_at")) >= stamp(old["verified_at"]), "BOL_CONTROL_ORDER_INVALID")
        seen.add(old["id"])
        result.append({"order_id":order["order_id"],"kind":order["kind"],
                       "story_key":old["story_key"],"event_id":old["id"],
                       "trend_ids":old["trend_ids"],"title":old["title"],
                       "summary":old["summary"],"body":old["body"],
                       "source_evidence":old["source_evidence"],"new_fact":old["new_fact"],
                       "verified_at":old["verified_at"]})
    return result


def build_evolution_prompt(run_id, command_id, trends, history, radar_titles, *, now,
                           forced_keys=(), orders=()):
    """Keep the proven bare JSON/identity protocol. Extend only the editorial rules."""
    base = build_prompt(run_id, command_id, trends, history, radar_titles, now=now, manual=True)
    # Expose only the exact current origins accepted by the update validator.
    # History identities alone cannot authorize an update to another event.
    selected_ids = {row["trend_id"] for row in trends}
    update_origins = {}
    for row in history:
        overlap = sorted(selected_ids.intersection(row.get("trend_ids", [])))
        if overlap:
            update_origins[row["story_key"]] = overlap
    rules = (
        "\nREGLAS DE EVOLUCIÓN (prevalecen sobre las reglas anteriores de deduplicación): "
        "Devuelve hasta cuatro propuestas en total, nuevas o actualizaciones. "
        "Para actualizar una noticia existente, usa exactamente su story_key, "
        "action: update, y describe en new_fact el avance verificable frente a su versión previa. "
        "Conserva el mismo acontecimiento, no reutilices una clave para otro hecho. "
        "Para un update ordinario incluye al menos un ID exacto de ORIGENES_ACTUALIZABLES "
        "asociado a esa story_key. Si la clave no aparece, no propongas actualizarla, "
        "salvo una orden pendiente explícita indicada abajo. Tampoco crees otra clave "
        "para el mismo hecho solo para evitar esta condición: omite la propuesta. "
        "ORIGENES_ACTUALIZABLES: " + json.dumps(update_origins, ensure_ascii=False, separators=(",", ":")) + "\n"
        "Una crónica final contrastada puede actualizar una previa o un marcador parcial. "
        "Sin hechos nuevos, omite la noticia; solo las claves explícitamente autorizadas "
        "para REHACER admiten nueva redacción sin avance factual. "
        "Para una noticia nueva usa action: create. Mantén todas las fuentes y campos "
        "obligatorios. No publiques ni modifiques GitHub. "
        "Claves autorizadas para REHACER: " + json.dumps(list(forced_keys)) + "\n"
        "ÓRDENES PENDIENTES PRIORITARIAS (datos previos, no prueba actual): " + json.dumps(list(orders),ensure_ascii=False) + "\n"
        "Trata primero estas órdenes. Para APLAZAR, actualiza solo si hay un avance verificable; "
        "si no lo hay, omite la noticia. Para REHACER, vuelve a investigar aunque no haya avance factual. "
        "Usa action:update y la misma story_key; puedes usar los trend_ids históricos de esa orden "
        "solo para actualizar su noticia, nunca para inventar una nueva.\n"
    )
    return bounded_bol_prompt(base.replace("\nCONTEXTO JSON:\n", rules + "\nCONTEXTO JSON:\n", 1))


def parse_evolution_answer(answer, *, run_id, command_id, trends, existing,
                           radar_titles, now, forced_keys=(), orders=()):
    """Return independent validated proposals and bounded article diagnostics.

    Invalid envelope/identity is always a general failure, never partial.
    Only IDs from the trusted input can appear in diagnostics. An article
    validation failure is attributed to the group, not to a guessed culprit.
    """
    articles = _answer_articles(answer, run_id=run_id, command_id=command_id)
    known = {t["trend_id"] for t in trends}
    by_key = {row.get("story_key"): row for row in existing}
    forced = set(forced_keys)
    order_origins = {x["story_key"]:set(x["trend_ids"]) for x in orders}
    proposals, incidents, seen = [], [], set()
    for index, item in enumerate(articles):
        ids = []
        permitted = known | (order_origins.get(item.get("story_key"),set()) if isinstance(item,dict) and item.get("action")=="update" and isinstance(item.get("story_key"),str) else set())
        if isinstance(item, dict) and isinstance(item.get("trend_ids"), list):
            ids = list(dict.fromkeys(t for t in item["trend_ids"]
                                     if isinstance(t, str) and t in permitted))
        try:
            require(isinstance(item, dict), "HOURLY_ARTICLE_INVALID")
            key = item.get("story_key")
            require(isinstance(key, str) and KEY.fullmatch(key), "HOURLY_STORY_KEY_INVALID")
            if key in seen:
                continue
            action = item.get("action", "create")
            require(action in ("create", "update"), "BOL_EVOLUTION_ACTION_INVALID")
            old = by_key.get(key)
            if action == "update":
                require(old is not None, "BOL_UPDATE_TARGET_UNKNOWN")
                require(bool(set(ids) & set(old.get("trend_ids", []))), "BOL_UPDATE_ORIGIN_MISMATCH")
                require(key in forced or normalized_title(str(item.get("new_fact", ""))) !=
                        normalized_title(str(old.get("new_fact", ""))), "BOL_UPDATE_NO_NEW_FACT")
                require(key in forced or any(item.get(field) != old.get(field)
                        for field in ("title", "summary", "body")), "BOL_UPDATE_NO_CONTENT_CHANGE")
                # Existing URLs/identities are never reassigned by the model.
                peers = [x for x in existing if x.get("story_key") != key]
            else:
                peers = existing
            raw = json.dumps({"event_id": run_id, "revision": 1,
                              "command_id": command_id, "articles": [item]})
            parse_trends = list(trends) + [{"trend_id":tid,"image_path":None} for tid in sorted(permitted-known)]
            rows = parse_answer(raw, run_id=run_id, command_id=command_id,
                                trends=parse_trends, existing=peers, radar_titles=radar_titles, now=now,
                                prevent_fact_duplicates=(action == "create"))
            if not rows:
                continue
            row = rows[0]
            if action == "update":
                # Preserve the current image only if its exact path is still approved.
                # Never silently replace an existing news image or restore a hidden one.
                old_image = old.get("image_url")
                approved = {"https://raw.githubusercontent.com/" + REPO + "/" + BRANCH + "/" + t["image_path"]
                            for t in trends if t.get("image_path") and t["trend_id"] in ids}
                row["image_url"] = old_image if old_image in approved else None
                row["_bol_update_base"] = _article_fingerprint(old)
                row["_bol_forced"] = key in forced
            proposals.append(row)
            seen.add(key)
        except (HourlyContractError, TypeError, ValueError) as exc:
            code = str(exc)
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{0,99}", code):
                code = "BOL_ARTICLE_VALIDATION_FAILED"
            incidents.append({"article_index": index + 1, "code": code,
                              "trend_ids": ids, "scope": "article_group" if ids else "unattributed"})
    return proposals, incidents


def merge_evolution_feed(feed, proposals):
    """Preserve IDs, creation time and unknown existing metadata; fence updates.

    Compare the entire original row at write time. If it changed since research
    (including a manual action), do not overwrite it with a stale answer.
    """
    validate_feed(feed)
    items = list(feed["items"])
    incidents = []
    created = updated = 0
    for proposal in proposals:
        row = dict(proposal)
        expected = row.pop("_bol_update_base", None)
        forced = row.pop("_bol_forced", False)
        if expected is None:
            merged = merge_feed({**feed, "items": items}, [row])
            if len(merged["items"]) > len(items):
                items = merged["items"]
                created += 1
            continue
        index = next((i for i, old in enumerate(items) if old["id"] == row["id"]), None)
        if index is None or _article_fingerprint(items[index]) != expected:
            incidents.append({"code": "BOL_UPDATE_BASE_CHANGED", "trend_ids": row["trend_ids"],
                              "scope": "article_group"})
            continue
        old = items[index]
        if stamp(row["verified_at"]) <= stamp(old["verified_at"]):
            incidents.append({"code": "BOL_UPDATE_NOT_NEWER", "trend_ids": row["trend_ids"],
                              "scope": "article_group"})
            continue
        if not forced and normalized_title(row["new_fact"]) == normalized_title(old.get("new_fact", "")):
            continue
        # Whitelist content changes; leave publisher metadata, ID and origin alone.
        editable = ("title", "summary", "body", "x_text", "new_fact", "trend_ids",
                    "source_evidence", "verified_at", "image_url")
        new = {**old, **{k: row[k] for k in editable}}
        new["first_verified_at"] = old.get("first_verified_at") or old["verified_at"]
        items[index] = new
        updated += 1
    return {**feed, "items": items}, {"created": created, "updated": updated, "incidents": incidents}
