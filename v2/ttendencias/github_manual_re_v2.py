#!/usr/bin/env python3
"""Apply one editor-authorized V2 RE-X request using GitHub alone.

This is the GitHub-only transport for re_request_v2.request_reexplanation.
It never contacts Cloudflare, X, V1, or a browser. GitHub remains canonical.
"""

import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .re_request_v2 import request_reexplanation
from .web_top30_v2 import build


REPOSITORY = "fabricelop/europapress-rss"
BRANCH = "feature/ttactualidad-v2-clean"
PREFIX = "v2/ttendencias/state/"
GITHUB_API = "https://api.github.com/repos/" + REPOSITORY


def validate_request(req):
    if not isinstance(req, dict) or req.get("schema_version") != 1:
        raise ValueError("Contrato de solicitud RE-X V2 incorrecto")
    if not re.fullmatch(r"v2-re-[a-z0-9-]{6,72}", str(req.get("request_id", ""))):
        raise ValueError("Identificador de solicitud incorrecto")
    if not re.fullmatch(r"trv2-[0-9a-f]{24}", str(req.get("trend_id", ""))):
        raise ValueError("Identidad V2 incorrecta")
    if type(req.get("base_revision")) is not int or req["base_revision"] < 1:
        raise ValueError("Revisión base incorrecta")
    if not isinstance(req.get("entered_top30_at"), str) or not req["entered_top30_at"]:
        raise ValueError("Falta la fecha de entrada")
    if not isinstance(req.get("requested_at"), str) or not req["requested_at"]:
        raise ValueError("Falta la fecha de solicitud")
    if not isinstance(req.get("hints"), str) or not 10 <= len(req["hints"].strip()) <= 1200:
        raise ValueError("La pista editorial debe medir de 10 a 1200 caracteres")
    if not re.fullmatch(r"[0-9a-f]{64}", str(req.get("expected_previous_sha256", ""))):
        raise ValueError("Falta la huella de la explicación anterior")
    return req


def prepare(queue, history, request):
    """Pure transformation with revision, provenance and idempotency guards."""
    req = validate_request(request)
    row = (queue.get("items") or {}).get(req["trend_id"])
    if not row:
        raise ValueError("La tendencia no está en la cola canónica V2")
    if row.get("revision", 0) > req["base_revision"]:
        if (row.get("manual_github_re_request_id") == req["request_id"]
                and row.get("revision") == req["base_revision"] + 1):
            return queue, "ALREADY_APPLIED"
        raise ValueError("Otra revisión ya sustituyó esta solicitud")
    if row.get("revision") != req["base_revision"]:
        raise ValueError("La revisión de V2 no coincide")
    if (row.get("capture") or {}).get("sha256") != req["expected_previous_sha256"]:
        raise ValueError("La explicación previa cambió: solicitud obsoleta")
    updated, result = request_reexplanation(
        queue, history, trend_id=req["trend_id"],
        base_revision=req["base_revision"],
        entered_top30_at=req["entered_top30_at"],
        requested_at=req["requested_at"], mode="x", hints=req["hints"])
    if result != "ENQUEUED":
        raise ValueError("La solicitud RE-X no produjo una revisión nueva")
    updated["items"][req["trend_id"]]["manual_github_re_request_id"] = req["request_id"]
    return updated, result


def api(path, token, *, method="GET", payload=None):
    data = (json.dumps(payload, ensure_ascii=False).encode("utf-8")
            if payload is not None else None)
    request = urllib.request.Request(
        GITHUB_API + path, method=method, data=data,
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "Content-Type": "application/json",
                 "User-Agent": "TTActualidadV2-GitHub-RE-Only"})
    with urllib.request.urlopen(request, timeout=45) as response:
        return json.load(response)


def read_json(name, token):
    target = urllib.parse.quote(PREFIX + name)
    meta = api("/contents/" + target + "?ref=" + urllib.parse.quote(BRANCH, safe=""), token)
    encoded = meta.get("content")
    if meta.get("encoding") != "base64" or not encoded:
        blob = api("/git/blobs/" + meta["sha"], token)
        if blob.get("encoding") != "base64":
            raise RuntimeError("GitHub no devolvió el blob en base64")
        encoded = blob["content"]
    return json.loads(base64.b64decode(encoded).decode("utf-8")), meta["sha"]


def write_json(name, obj, sha, token):
    contents = json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    payload = {"branch": BRANCH, "sha": sha,
               "message": "V2 RE-X GitHub: revisión editorial manual sin Cloudflare ni publicación",
               "content": base64.b64encode(contents.encode("utf-8")).decode("ascii")}
    result = api("/contents/" + urllib.parse.quote(PREFIX + name), token,
                 method="PUT", payload=payload)
    if not result.get("commit", {}).get("sha"):
        raise RuntimeError("GitHub no confirmó la persistencia de " + name)


def verify_row(queue, req):
    row = (queue.get("items") or {}).get(req["trend_id"]) or {}
    return (row.get("revision") == req["base_revision"] + 1
            and row.get("manual_github_re_request_id") == req["request_id"]
            and row.get("review_mode") == "x"
            and (row.get("review_hints") == req["hints"].strip()
                 or row.get("status") in {"in_progress", "capture_recovery",
                                           "captured_review", "ready", "published"}))


def apply(req, token):
    for attempt in range(8):
        queue, sha = read_json("editorial-queue.json", token)
        history, _ = read_json("history.json", token)
        try:
            updated, action = prepare(queue, history, req)
        except ValueError as err:
            if str(err) == "Estado V2 sin correspondencia temporal" and attempt < 7:
                time.sleep(1)
                continue
            raise
        if action == "ENQUEUED":
            try:
                write_json("editorial-queue.json", updated, sha, token)
            except urllib.error.HTTPError as err:
                if err.code in (409, 422) and attempt < 7:
                    time.sleep(min(4, attempt + 1))
                    continue
                raise
        check, _ = read_json("editorial-queue.json", token)
        if verify_row(check, req):
            break
    else:
        raise RuntimeError("RE-X no persistida tras reintentos CAS")

    # The Top30 file is a derived snapshot; reconcile it without mutating any
    # private marks or affecting other trend entries.
    for attempt in range(8):
        current, _ = read_json("editorial-queue.json", token)
        history, _ = read_json("history.json", token)
        if not verify_row(current, req):
            raise RuntimeError("Otra operación reemplazó la revisión RE-X")
        if current.get("source_observed_at") != history.get("observed_at"):
            time.sleep(1)
            continue
        expected = build(history, current)
        web, web_sha = read_json("web-top30.json", token)
        if web != expected:
            try:
                write_json("web-top30.json", expected, web_sha, token)
            except urllib.error.HTTPError as err:
                if err.code in (409, 422) and attempt < 7:
                    time.sleep(min(4, attempt + 1))
                    continue
                raise
        verified, _ = read_json("web-top30.json", token)
        fresh_queue, _ = read_json("editorial-queue.json", token)
        fresh_history, _ = read_json("history.json", token)
        if (verify_row(fresh_queue, req)
                and fresh_queue.get("source_observed_at") == fresh_history.get("observed_at")
                and verified == build(fresh_history, fresh_queue)):
            visible = next((i for i in verified.get("items", [])
                            if i.get("trend_id") == req["trend_id"]), None)
            if visible is not None and visible.get("revision") != req["base_revision"] + 1:
                raise RuntimeError("La nueva revisión no aparece en Top30")
            print("TT_V2_GITHUB_RE_CONFIRMED request=" + req["request_id"]
                  + " trend=" + req["trend_id"]
                  + " revision=" + str(req["base_revision"] + 1), flush=True)
            return
        time.sleep(1)
    raise RuntimeError("Cola RE-X persistida, pero Top30 no pudo verificarse; reintentar proyección")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python -m v2.ttendencias.github_manual_re_v2 REQUEST.json")
    path = Path(sys.argv[1])
    if not str(path).startswith(".github/ttactualidad-v2-re-requests/") or path.suffix != ".json":
        raise ValueError("Solo se admiten solicitudes GitHub RE-X V2")
    req = validate_request(json.loads(path.read_text(encoding="utf-8")))
    token = os.environ.get("GH_TOKEN")
    if not token:
        raise RuntimeError("No hay token GitHub del workflow")
    apply(req, token)


if __name__ == "__main__":
    main()
