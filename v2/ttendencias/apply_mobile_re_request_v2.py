"""Apply a single owner-authored V2 REI-T issue comment via GitHub only.

Runs on GitHub Actions for the dedicated issue #538. No Cloudflare, no
editorial capture, no image generation, no PC listeners, no V1 writes.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
from datetime import datetime, timezone
from urllib.error import HTTPError

from .consume_re_requests import BRANCH, DIR, REPO, github_read, request_json
from .re_request_v2 import request_reexplanation
from .web_top30_v2 import build

MARKER = "TT_V2_MOBILE_RE_REQUEST_V1"
ISSUE = 538
OWNER = "fabricelop"
ID = re.compile(r"trv2-[0-9a-f]{24}\Z")


def parse_comment(text: str) -> dict:
    if not isinstance(text, str) or not text.startswith(MARKER + "\n") or len(text) > 1024:
        raise ValueError("MOBILE_RE_MARKER_INVALID")
    try:
        body = json.loads(text.split("\n", 1)[1])
    except (ValueError, TypeError):
        raise ValueError("MOBILE_RE_JSON_INVALID") from None
    if not isinstance(body, dict) or set(body) != {"trend_id", "base_revision", "intent"}:
        raise ValueError("MOBILE_RE_FIELDS_INVALID")
    if (not isinstance(body["trend_id"], str) or not ID.fullmatch(body["trend_id"])
            or type(body["base_revision"]) is not int
            or not 1 <= body["base_revision"] <= 100000
            or body["intent"] != "rei-t"):
        raise ValueError("MOBILE_RE_IDENTITY_INVALID")
    return body


def write_json(token: str, filename: str, doc: dict, sha: str) -> str:
    contents = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    result = request_json("https://api.github.com/repos/" + REPO + "/contents/" + DIR + filename,
        token=token, method="PUT", payload={
            "branch": BRANCH, "sha": sha,
            "message": "V2 REI-T iPhone: aplicar " + filename + " por GitHub",
            "content": base64.b64encode(contents).decode("ascii")})
    commit = result.get("commit") or {}
    if not isinstance(commit.get("sha"), str) or len(commit["sha"]) != 40:
        raise RuntimeError("MOBILE_RE_GITHUB_COMMIT_UNVERIFIED")
    return commit["sha"]


def select_identity(queue, history, web, payload):
    trend_id, rev = payload["trend_id"], payload["base_revision"]
    if (queue.get("source_observed_at") != history.get("observed_at")
            or web.get("captured_at") != history.get("observed_at")):
        raise RuntimeError("MOBILE_RE_STATES_OUT_OF_SYNC")
    row = (queue.get("items") or {}).get(trend_id) or {}
    displayed = [x for x in web.get("items", []) if x.get("trend_id") == trend_id]
    if len(displayed) != 1:
        raise RuntimeError("MOBILE_RE_NOT_CURRENT_TOP30")
    if displayed[0].get("revision") != rev:
        raise RuntimeError("MOBILE_RE_TOP30_REVISION_CHANGED")
    if row.get("trend_id") != trend_id or row.get("revision") != rev:
        raise RuntimeError("MOBILE_RE_QUEUE_REVISION_CHANGED")
    entered = displayed[0].get("entered_top30_at")
    if not isinstance(entered, str) or not entered:
        raise RuntimeError("MOBILE_RE_TOP30_ENTRY_MISSING")
    return row, entered


def reconcile_projection(token: str, trend_id: str, expected_revision: int):
    """Separate CAS for Top30; never overwrite newer radar/editorial changes."""
    last_commit = None
    for attempt in range(6):
        queue, _ = github_read(token, "editorial-queue.json")
        history, _ = github_read(token, "history.json")
        row = (queue.get("items") or {}).get(trend_id) or {}
        if row.get("revision") != expected_revision:
            raise RuntimeError("MOBILE_RE_REVISION_CHANGED_BEFORE_PROJECTION")
        if queue.get("source_observed_at") != history.get("observed_at"):
            time.sleep(min(2, (attempt + 1) * 0.3))
            continue
        web, web_sha = github_read(token, "web-top30.json")
        projected = build(history, queue)
        if web != projected:
            try:
                last_commit = write_json(token, "web-top30.json", projected, web_sha)
            except HTTPError as exc:
                if exc.code == 409 and attempt < 5:
                    continue
                raise
        verified, _ = github_read(token, "web-top30.json")
        current, _ = github_read(token, "editorial-queue.json")
        if current["items"][trend_id].get("revision") != expected_revision:
            raise RuntimeError("MOBILE_RE_REVISION_CHANGED_AFTER_PROJECTION")
        displayed = next((x for x in verified.get("items", []) if x.get("trend_id") == trend_id), None)
        if verified.get("captured_at") == history.get("observed_at") and (
                displayed is None or displayed.get("revision") == expected_revision):
            return last_commit
    raise RuntimeError("MOBILE_RE_PROJECTION_RETRIES_EXHAUSTED")


def apply_one(token: str, payload: dict, comment_id: int, *, now=None) -> dict:
    trend_id, rev = payload["trend_id"], payload["base_revision"]
    request_at = now or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    new_rev = rev + 1
    queue_commit = None
    for attempt in range(6):
        queue, sha = github_read(token, "editorial-queue.json")
        history, _ = github_read(token, "history.json")
        row = (queue.get("items") or {}).get(trend_id) or {}
        if row.get("revision", 0) > rev:
            receipt = row.get("mobile_re_receipt") or {}
            if row.get("revision") == new_rev and receipt.get("comment_id") == comment_id:
                web_commit = reconcile_projection(token, trend_id, new_rev)
                return {"state": "ALREADY_APPLIED", "trend_id": trend_id,
                        "base_revision": rev, "new_revision": new_rev, "web_commit": web_commit}
            return {"state": "SUPERSEDED", "trend_id": trend_id,
                    "base_revision": rev, "current_revision": row.get("revision")}
        web, _ = github_read(token, "web-top30.json")
        try:
            _, entered = select_identity(queue, history, web, payload)
            updated, action = request_reexplanation(queue, history, trend_id=trend_id,
                base_revision=rev, entered_top30_at=entered, requested_at=request_at,
                mode="standard")
        except (ValueError, RuntimeError):
            if attempt < 5 and queue.get("source_observed_at") != history.get("observed_at"):
                time.sleep(min(2, (attempt + 1) * 0.3))
                continue
            raise
        if action != "ENQUEUED":
            raise RuntimeError("MOBILE_RE_NOT_ENQUEUED")
        updated["items"][trend_id]["mobile_re_receipt"] = {
            "issue": ISSUE, "comment_id": comment_id,
            "base_revision": rev, "requested_at": request_at}
        try:
            queue_commit = write_json(token, "editorial-queue.json", updated, sha)
            break
        except HTTPError as exc:
            if exc.code == 409 and attempt < 5:
                time.sleep(min(2, (attempt + 1) * 0.3))
                continue
            raise
    else:
        raise RuntimeError("MOBILE_RE_QUEUE_CONFLICT_EXHAUSTED")
    current, _ = github_read(token, "editorial-queue.json")
    row = (current.get("items") or {}).get(trend_id) or {}
    if (row.get("revision") != new_rev
            or (row.get("mobile_re_receipt") or {}).get("comment_id") != comment_id):
        raise RuntimeError("MOBILE_RE_QUEUE_READBACK_FAILED")
    web_commit = reconcile_projection(token, trend_id, new_rev)
    return {"state": "APPLIED", "trend_id": trend_id,
            "base_revision": rev, "new_revision": new_rev,
            "queue_commit": queue_commit, "web_commit": web_commit}


def main():
    if (os.environ.get("COMMENT_AUTHOR") != OWNER
            or os.environ.get("ISSUE_NUMBER") != str(ISSUE)
            or os.environ.get("GITHUB_REPOSITORY") != REPO):
        raise RuntimeError("MOBILE_RE_NOT_OWNER_OR_ISSUE")
    comment_id = int(os.environ["COMMENT_ID"])
    if comment_id < 1:
        raise ValueError("MOBILE_RE_COMMENT_ID_INVALID")
    payload = parse_comment(os.environ["COMMENT_BODY"])
    result = apply_one(os.environ["GH_TOKEN"], payload, comment_id)
    result["comment_id"] = comment_id
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
