"""Hourly Trends -> News. One fresh, hidden, disposable ChatGPT chat on Windows.

Distinct from the retired Noticias V2 editorial queue and its scheduled tasks.
Dry-run does not open Chrome, write GitHub, query Cloudflare or change state.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from binascii import Error as Base64Error
from urllib.parse import quote
from urllib.request import Request, urlopen

from .editorial_browser_v2 import ChromeJob, write_private
from .editorial_consumer_v2 import github_token
from ..ttendencias.chrome_profile_process_v2 import exact_chrome_profile_pids
from .trend_hourly_contract_v2 import (BRANCH, REPO, PATH, HourlyContractError,
    build_prompt, empty_feed, merge_feed, parse_answer, snapshot_trends, stable_id,
    stamp, validate_feed, select_manual_trends, build_evolution_prompt,
    parse_evolution_answer, merge_evolution_feed, prepare_bol_orders)

RAW = "https://raw.githubusercontent.com/" + REPO + "/"
API = "https://api.github.com/repos/" + REPO + "/contents/" + PATH
OVERRIDES = "https://ttactualidad-v2-private-test.fabricelop.workers.dev/api/public-editorial-overrides"
TOP_PATH = "v2/ttendencias/state/web-top30.json"
QUEUE_PATH = "v2/ttendencias/state/editorial-queue.json"
RADAR_PATH = "v2/ttittulares/state/radar/master-news.json"
RADAR_BRANCH = "ttactualidad-v2-radar-live"
# Keep margin below the Worker 8 MB input / 3000 row limits.
BOL_FEED_MAX_BYTES = 6_000_000
BOL_FEED_MAX_ITEMS = 2800


class HourlyRuntimeError(RuntimeError):
    pass


# BOL must share the already running Trends V2 mechanism for finding *only*
# Chrome processes with the exact --user-data-dir argument. It does not share
# Trends' actual profile, CDP port, tabs or queue. Do not recreate an extra
# Windows-wide psutil/CIM inspection path just for BOL: with 135+ parallel
# Chrome processes that extra path can reject a perfectly usable session.
BOL_PROFILE_INSPECTOR = exact_chrome_profile_pids


def request_json(url, *, timeout=30, token=None, method="GET", body=None,
                 accept="application/vnd.github+json"):
    headers = {"User-Agent": "TTActualidad-TrendHourly/1.0", "Accept": accept}
    if token:
        headers["Authorization"] = "Bearer " + token
        headers["X-GitHub-Api-Version"] = "2022-11-28"
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=json.dumps(body).encode("utf-8") if body is not None else None,
                  headers=headers, method=method)
    with urlopen(req, timeout=timeout) as resp:
        # No more than 15MB per document, and only the named fixed URLs.
        raw = resp.read(15_000_001)
    if len(raw) > 15_000_000:
        raise HourlyRuntimeError("HOURLY_SOURCE_TOO_LARGE")
    return json.loads(raw)


def read_feed(token):
    # The Contents API stops embedding base64 above 1 MB. Obtain metadata
    # with the object media type and fetch the exact immutable blob only if needed.
    try:
        data = request_json(API + "?ref=" + quote(BRANCH, safe=""), token=token,
                            accept="application/vnd.github.object+json")
    except HTTPError as exc:
        # A missing established feed must not bootstrap an empty history.
        if exc.code == 404:
            raise HourlyRuntimeError("BOL_FEED_MISSING") from None
        raise
    sha, size = data.get("sha"), data.get("size")
    if (not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{40}", sha)
            or type(size) is not int or size < 1 or data.get("type") != "file"):
        raise HourlyRuntimeError("BOL_FEED_METADATA_INVALID")
    if size > BOL_FEED_MAX_BYTES:
        raise HourlyRuntimeError("BOL_FEED_STORAGE_BUDGET_EXCEEDED")
    blob = data
    if data.get("encoding") == "none" and data.get("content") == "":
        blob = request_json("https://api.github.com/repos/" + REPO + "/git/blobs/" + sha,
                            token=token)
        if blob.get("sha") != sha or blob.get("size") != size:
            raise HourlyRuntimeError("BOL_FEED_BLOB_IDENTITY_MISMATCH")
    try:
        if blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
            raise ValueError("encoding")
        content = base64.b64decode("".join(blob["content"].split()), validate=True)
    except (ValueError, Base64Error):
        raise HourlyRuntimeError("BOL_FEED_CONTENT_INVALID") from None
    if len(content) != size or hashlib.sha1(
            ("blob " + str(size) + "\0").encode("ascii") + content).hexdigest() != sha:
        raise HourlyRuntimeError("BOL_FEED_BLOB_HASH_MISMATCH")
    feed = validate_feed(json.loads(content))
    if len(feed["items"]) > BOL_FEED_MAX_ITEMS:
        raise HourlyRuntimeError("BOL_FEED_ITEM_BUDGET_EXCEEDED")
    return feed, sha


def encode_bol_feed(feed):
    # Lossless compact JSON; do not generate a separate archival copy.
    content = (json.dumps(feed, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(content) > BOL_FEED_MAX_BYTES or len(feed["items"]) > BOL_FEED_MAX_ITEMS:
        raise HourlyRuntimeError("BOL_FEED_STORAGE_BUDGET_EXCEEDED")
    return content


def read_sources(*, include_visibility, include_pending=False):
    top = request_json(RAW + BRANCH + "/" + TOP_PATH)
    queue = request_json(RAW + BRANCH + "/" + QUEUE_PATH)
    # Radar is not BOL history and its titles are intentionally unused by
    # the editorial contract. Never download the multi-megabyte radar master.
    visible = None
    if include_visibility:
        try:
            visible = request_json(OVERRIDES, timeout=15)
        except (OSError, ValueError, HTTPError, URLError):
            # Cloudflare down/quota exhausted: still create TEXT ONLY news.
            visible = None
    return (snapshot_trends(top, queue, visible, include_pending=include_pending),
            [], top.get("captured_at"))


def latest_identity_matches(original, latest, proposals):
    by_id = {x["trend_id"]: x for x in latest}
    before = {x["trend_id"]: x for x in original}
    for article in proposals:
        for tid in article["trend_ids"]:
            if tid not in before or tid not in by_id:
                return False
            if (by_id[tid]["revision"] != before[tid]["revision"]
                    or by_id[tid]["captured_at"] != before[tid]["captured_at"]):
                return False
    return True


def stamp_bol_arrivals(before, after, *, committed_at):
    """Only accepted new articles or actual accepted updates move to the top."""
    if committed_at.tzinfo is None or committed_at.utcoffset() is None:
        raise HourlyRuntimeError("BOL_ARRIVAL_CLOCK_INVALID")
    at = committed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    old = {row["id"]: row for row in before["items"]}
    rows = []
    for row in after["items"]:
        previous = old.get(row["id"])
        if previous == row:
            rows.append(row)
            continue
        first = (previous.get("first_arrived_at") or previous.get("arrived_at") or
                 previous.get("first_verified_at") or previous["verified_at"]) if previous else at
        rows.append({**row, "arrived_at": at, "first_arrived_at": first, "arrival_source": "feed_commit"})
    return {**after, "items": rows}


def commit_articles(token, proposals, original, *, retries=5, selected_snapshot=False,
                    evolution=False, arrival_clock=lambda: datetime.now(timezone.utc)):
    """GitHub Contents SHA CAS; never resends a model prompt on conflict.

    A BOL snapshot authorized by the owner's click can outlive its Top30 rank
    and revision. Still verify live photo visibility and news deduplication.
    """
    for attempt in range(retries):
        # Each retry owns its copy; do not mutate the original validated proposals.
        proposals = [dict(article) for article in proposals]
        latest, radar_titles, _ = read_sources(include_visibility=True, include_pending=True)
        if not selected_snapshot and not latest_identity_matches(original, latest, proposals):
            raise HourlyRuntimeError("HOURLY_TREND_REVISION_CHANGED_NO_WRITE")
        # Mostrar Imagen may have been switched off during the ChatGPT pass.
        # A single fresh visibility snapshot per write attempt avoids exposing
        # an image which is now hidden (or a stale revision's raster).
        current_images = {row["trend_id"]: row.get("image_path") for row in latest}
        for article in proposals:
            if article.get("image_url") and not any(
                current_images.get(tid) and article["image_url"].endswith("/"+current_images[tid])
                for tid in article["trend_ids"]
            ):
                article["image_url"] = None
        feed, sha = read_feed(token)
        if evolution:
            updated, stats = merge_evolution_feed(feed, proposals)
        else:
            updated = merge_feed(feed, proposals)
            stats = {"created": len(updated["items"]) - len(feed["items"]),
                     "updated": 0, "incidents": []}
        if updated == feed:
            return {"new": 0, "updated": 0, "updated_ids": [], "incidents": stats["incidents"], "replayed": True}
        updated = stamp_bol_arrivals(feed, updated, committed_at=arrival_clock())
        # Do not block BOL because the radar also covered this fact.
        # merge_feed() only dedupes against already-written BOL articles.
        body = {"message": "TTNoticias: boletín horario de tendencias verificado",
                "branch": BRANCH, "content": base64.b64encode(encode_bol_feed(updated)).decode("ascii")}
        if sha:
            body["sha"] = sha
        uncertain = False
        try:
            response = request_json(API, token=token, method="PUT", body=body)
        except HTTPError as exc:
            if exc.code in (409, 422):
                continue
            if exc.code < 500:
                raise
            uncertain = True
            response = {}
        except (URLError, OSError, ValueError):
            uncertain = True
            response = {}
        # A lost response is not a reason to resend the PUT or model prompt.
        # Only exact changed rows read back from authority prove persistence.
        try:
            stored, _ = read_feed(token)
        except Exception:
            if uncertain:
                raise HourlyRuntimeError("BOL_COMMIT_UNCERTAIN_NO_RESEND") from None
            raise
        if uncertain:
            previous_rows = {x["id"]: x for x in feed["items"]}
            stored_rows = {x["id"]: x for x in stored["items"]}
            changed_rows = [x for x in updated["items"] if previous_rows.get(x["id"]) != x]
            if not changed_rows or any(stored_rows.get(x["id"]) != x for x in changed_rows):
                raise HourlyRuntimeError("BOL_COMMIT_UNCERTAIN_NO_RESEND")
        added_ids = {x["id"] for x in updated["items"]} - {x["id"] for x in feed["items"]}
        updated_ids = []
        if evolution:
            before = {x["id"]: x for x in feed["items"]}
            after = {x["id"]: x for x in stored["items"]}
            changed = [x for x in updated["items"] if before.get(x["id"]) != x]
            if any(after.get(x["id"]) != x for x in changed):
                raise HourlyRuntimeError("BOL_EVOLUTION_READBACK_FAILED")
            updated_ids = [x["id"] for x in changed if x["id"] in before]
        elif any(next((x for x in stored["items"] if x["id"] == row["id"]), None) != row
                 for row in updated["items"] if row["id"] in added_ids):
            raise HourlyRuntimeError("HOURLY_GITHUB_READBACK_FAILED")
        return {"new": len(added_ids), "updated": stats["updated"], "updated_ids": updated_ids,
                "incidents": stats["incidents"], "replayed": False,
                "commit": response.get("commit", {}).get("html_url")}
    raise HourlyRuntimeError("HOURLY_GITHUB_CONFLICT_RETRY_EXHAUSTED")


def exclusive_lock(root):
    """The OS releases the lock after crashes; never delete an unknown lock."""
    if os.name != "nt":
        raise HourlyRuntimeError("HOURLY_WINDOWS_REQUIRED")
    import msvcrt
    root.mkdir(parents=True, exist_ok=True)
    handle = (root / "hourly.lock").open("a+b")
    handle.seek(0)
    handle.write(b"0")
    handle.flush()
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        raise HourlyRuntimeError("HOURLY_ANOTHER_PASS_ACTIVE") from None
    return handle


def recover_captured(root, token, current_trends, radar_titles):
    """Finish an already captured answer before opening any new ChatGPT tab."""
    journal_dir = root / "journals"
    if not journal_dir.is_dir():
        return 0
    total = 0
    for path in sorted(journal_dir.glob("*.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (not item.get("captured") or item.get("persisted")
                or item.get("stale") or item.get("evolution") or not item.get("closed")
                or not isinstance(item.get("answer"), str)
                or not isinstance(item.get("trends"), list)):
            continue
        original = item["trends"]
        current_by_id = {t["trend_id"]: t for t in current_trends}
        safe_snapshot = [{**old, "image_path": current_by_id.get(old["trend_id"], {}).get("image_path")}
                         for old in original]
        if not latest_identity_matches(original, current_trends,
                [{"trend_ids": [t["trend_id"] for t in original]}]):
            item["stale"] = True
            write_private(path, item)
            continue
        feed, _ = read_feed(token)
        proposals = parse_answer(item["answer"], run_id=item["run_id"],
                                 command_id=item["command_id"], trends=safe_snapshot,
                                 existing=item.get("existing", []),
                                 radar_titles=item.get("radar_titles", []),
                                 now=stamp(item["captured_at"]))
        if proposals:
            outcome = commit_articles(token, proposals, safe_snapshot)
            total += outcome["new"]
        item["persisted"] = True
        item.pop("answer", None)
        write_private(path, item)
    return total


def compact_completed_journal(journal):
    """Discard only redundant payloads after a verified terminal outcome.
    Never touch incomplete, uncertain or unclosed journals or other sessions.
    """
    if journal.get("closed") is True and journal.get("persisted") is True:
        journal["trend_count"] = len(journal.get("trends", []))
        journal["history_count"] = len(journal.get("existing", []))
        for key in ("answer", "existing", "radar_titles", "trends", "selected"):
            journal.pop(key, None)
    return journal


def perform(root, *, selection, browser_factory=ChromeJob, evolution=False, forced_keys=(), orders=()):
    """Retain the captured answer locally if GitHub is unavailable; no resend."""
    # Evolution and control orders require the explicit authenticated ticket path.
    if (forced_keys or orders) and not evolution:
        raise HourlyRuntimeError("BOL_EVOLUTION_NOT_ENABLED")
    lock = exclusive_lock(root)
    try:
        token = github_token()
        feed, _ = read_feed(token)
        controls = prepare_bol_orders(orders,feed["items"]) if evolution else []
        forced_keys = tuple(set(forced_keys)|{x["story_key"] for x in controls if x["kind"]=="rewrite"})
        candidates, radar_titles, captured = read_sources(include_visibility=True, include_pending=True)
        # BOL is strictly opt-in. Never process the rest of the Top30, and do
        # not replay an unrelated old hourly journal behind the owner's back.
        trends = select_manual_trends(candidates, selection)
        frozen_selection = all(isinstance(item, dict) and "snapshot" in item
                               for item in selection)
        hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        uid = uuid.uuid4().hex
        run_id = "ttn2-" + hashlib.sha256((hour.isoformat() + uid).encode()).hexdigest()[:24]
        command_id = "trend-hourly-" + uid
        if evolution:
            prompt = build_evolution_prompt(run_id, command_id, trends, feed["items"],
                                            radar_titles, now=hour, forced_keys=forced_keys, orders=controls)
        else:
            prompt = build_prompt(run_id, command_id, trends, feed["items"], radar_titles, now=hour,manual=True)
        profile = root / "sessions" / uid / "Profile"
        journal_file = root / "journals" / (uid + ".json")
        config_file = root / "settings.json"
        config = json.loads(config_file.read_text(encoding="utf-8-sig"))
        require_project = config.get("project") == "ttactualidad-trend-hourly-v2"
        if not require_project:
            raise HourlyRuntimeError("HOURLY_SETTINGS_INVALID")
        seed = Path(config["seed_profile"])
        chrome = Path(config["chrome"])
        journal = {"uid": uid, "run_id": run_id, "command_id": command_id,
                   "sent": False, "submission_confirmed": False,
                   "captured": False, "closed": False, "persisted": False,
                   "source_snapshot_at": captured,
                   "evolution": evolution,
                   "control_order_ids":[x["order_id"] for x in controls],
                   "trends": trends,
                   "existing": [{"story_key": x.get("story_key"), "title": x.get("title")}
                                for x in feed["items"]],
                   "radar_titles": radar_titles,
                   "selected": selection,
                   "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest()}
        write_private(journal_file, journal)
        browser = None
        primary_failure = None
        try:
            browser = browser_factory(chrome=chrome, seed=seed, profile=profile, timeout=1800)
            # The exact same profile-ownership inspector as Trends V2, applied
            # exclusively to BOL's disposable own profile. No shared Chrome.
            if browser_factory is ChromeJob:
                browser.find = BOL_PROFILE_INSPECTOR
                # Trends V2 binds the visible sent turn before ChatGPT assigns
                # a /c/ URL. BOL is the only News flow opting into that rule.
                browser.allow_verified_home = True
            browser.open()
            # Durable intent before the one and only send. This is a separate
            # hourly job, NEVER a legacy News V2 editorial claim.
            journal["send_intent"] = True
            write_private(journal_file, journal)
            browser.send_once(prompt)
            journal["sent"] = True
            write_private(journal_file, journal)
            url = browser.confirm_submission(run_id, 1, command_id)
            journal["submission_confirmed"] = True
            journal["conversation_url_hash"] = hashlib.sha256(url.encode()).hexdigest()
            write_private(journal_file, journal)
            answer, _ = browser.capture(run_id, 1, command_id, lambda: None)
            journal["answer"] = answer
            journal["captured"] = True
            journal["captured_at"] = datetime.now(timezone.utc).isoformat()
            write_private(journal_file, journal)
        except Exception as exc:
            primary_failure = exc
            raise
        finally:
            if browser:
                # Content-free evidence for a failed user-turn confirmation.
                # Never persist the chat URL, prompt or browser transcript in
                # the machine status that is later sent to the control Worker.
                observed = getattr(browser, "recovery_diagnostic", None)
                if isinstance(observed, dict) and not journal["submission_confirmed"]:
                    targets = observed.get("targets", [])
                    if isinstance(targets, list):
                        journal["submission_observation"] = {
                            "pages": len(targets),
                            "identity_matches": sum(bool(x.get("exact_identity")) for x in targets
                                                    if isinstance(x, dict)),
                            "user_turns_max": max((x.get("user_turn_count", 0) for x in targets
                                                   if isinstance(x, dict) and
                                                   type(x.get("user_turn_count")) is int), default=0),
                            "inspection_failures": sum(bool(x.get("inspection_failed")) for x in targets
                                                       if isinstance(x, dict))}
                if journal["submission_confirmed"] and not journal["captured"]:
                    captured_observation = getattr(browser, "capture_diagnostic", None)
                    if isinstance(captured_observation, dict):
                        # Capture only scalar metadata, never editorial prose.
                        allowed = ("user_turn_count", "assistant_turn_count", "exact_identity",
                                   "trusted_route_bound", "used_confirmed_identity",
                                   "stop_visible", "reply_chars", "has_begin", "has_end",
                                   "elapsed_seconds", "stable_seconds")
                        journal["capture_observation"] = {
                            key: captured_observation[key] for key in allowed
                            if key in captured_observation and
                            type(captured_observation[key]) in (bool, int)}
                # Safe, content-free diagnosis for a pre-send failure:
                # never store the tab URL, DOM, account, prompt or credentials.
                fresh_code = getattr(browser, "fresh_chat_diagnostic", None)
                if isinstance(fresh_code, str) and fresh_code in (
                        "NOT_STARTED", "COMPOSER_MISSING",
                        "COMPOSER_INSPECTION_UNAVAILABLE",
                        "NONEMPTY_OR_UNSAFE_FRESH_TAB",
                        "NONEMPTY_OR_UNSAFE_AT_SEND", "FRESH_CHAT_VERIFIED"):
                    journal["fresh_chat_diagnostic"] = fresh_code
                fresh_count = getattr(browser, "fresh_chat_attempts", None)
                if type(fresh_count) is int and 0 <= fresh_count <= 2:
                    journal["fresh_chat_attempts"] = fresh_count
                # Only predetermined booleans. No DOM fragments, prompts,
                # addresses, cookies, headers or user information.
                signals = getattr(browser, "fresh_ui_signals", None)
                if isinstance(signals, dict):
                    keys = ("dom_complete", "app_shell", "legacy_editor",
                            "modern_editor", "any_editable", "login_ui",
                            "challenge_ui")
                    journal["fresh_ui_signals"] = {
                        key: signals[key] for key in keys
                        if type(signals.get(key)) is bool
                    }
                # Metadata only: show whether a verified, same-chat completion
                # was attempted, without storing its prompt or conversation URL.
                journal["capture_refresh_attempted"] = bool(
                    getattr(browser, "capture_refresh_attempted", False))
                journal["continuation_attempted"] = bool(
                    getattr(browser, "continuation_attempted", False))
                journal["continuation_sent"] = bool(
                    getattr(browser, "continuation_sent", False))
                if primary_failure is not None:
                    detail = str(primary_failure)
                    journal["pre_cleanup_error_code"] = (detail if re.fullmatch(r"[A-Z][A-Z0-9_]+", detail)
                                                         else type(primary_failure).__name__.upper())
                close_failure = None
                try:
                    browser.close()
                except Exception as exc:
                    close_failure = exc
                    detail = str(exc)
                    journal["cleanup_error_code"] = (detail if re.fullmatch(r"[A-Z][A-Z0-9_]+", detail)
                                                      else type(exc).__name__.upper())
                journal["closed"] = bool(browser.cleanup_verified)
                diagnostic = getattr(browser, "cleanup_diagnostic", None)
                if isinstance(diagnostic, dict):
                    journal["cleanup_observation"] = diagnostic
                write_private(journal_file, journal)
                if close_failure is not None:
                    raise close_failure
        if not journal["closed"] or not journal["submission_confirmed"]:
            raise HourlyRuntimeError("HOURLY_CHAT_SESSION_NOT_CLEANED")
        incidents = []
        if evolution:
            proposals, incidents = parse_evolution_answer(journal["answer"], run_id=run_id,
                command_id=command_id, trends=trends, existing=feed["items"],
                radar_titles=radar_titles, now=datetime.now(timezone.utc), forced_keys=forced_keys, orders=controls)
            journal["article_incidents"] = incidents
            write_private(journal_file, journal)
        else:
            proposals = parse_answer(journal["answer"], run_id=run_id, command_id=command_id,
                                     trends=trends, existing=feed["items"],
                                     radar_titles=radar_titles, now=datetime.now(timezone.utc))
        if not proposals:
            journal["persisted"] = True
            write_private(journal_file, compact_completed_journal(journal))
            if incidents:
                return {"state": "INCIDENT", "code": "BOL_ARTICLE_VALIDATION_FAILED",
                        "created": 0, "updated": 0, "incidents": incidents, "closed": True}
            return {"state": "NO_NEWS", "created": 0, "closed": True}
        outcome = commit_articles(token, proposals, trends, selected_snapshot=frozen_selection or bool(controls),
                                  evolution=True) if evolution else commit_articles(
                                      token, proposals, trends, selected_snapshot=frozen_selection)
        journal["persisted"] = True
        journal["commit"] = outcome.get("commit")
        if evolution:
            incidents = incidents + outcome.get("incidents", [])
            journal["article_incidents"] = incidents
            journal["created"] = outcome["new"]
            journal["updated"] = outcome["updated"]
        write_private(journal_file, compact_completed_journal(journal))
        if evolution:
            state = "INCIDENT" if incidents else ("PERSISTED" if outcome["new"] or outcome["updated"] else "NO_NEWS")
            return {"state": state, "created": outcome["new"], "updated": outcome["updated"],
                    "incidents": incidents, "updated_ids": outcome["updated_ids"], "commit": outcome.get("commit"), "closed": True,
                    **({"code": "BOL_PARTIAL_INCIDENT"} if incidents else {})}
        return {"state": "PERSISTED", "created": outcome["new"],
                "commit": outcome.get("commit"), "closed": True}
    finally:
        lock.close()


def main():
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", action="store_true")
    group.add_argument("--dry-run", action="store_true")
    parser.add_argument("--orders-file", type=Path, help="Claimed control orders from the authenticated watcher")
    parser.add_argument("--evolution", action="store_true", help="Use the explicit new BOL protocol only on a verified ticket")
    parser.add_argument("--root", type=Path,
                        default=Path(os.environ.get("LOCALAPPDATA", ".")) / "TTActualidadTrendNewsHourly")
    args = parser.parse_args()
    if args.dry_run:
        top, radar, captured = read_sources(include_visibility=False)
        print(json.dumps({"state": "DRY_RUN", "trends": len(top), "radar_titles": len(radar),
                          "source_capture": captured, "browser_opened": False,
                          "github_written": False, "cloudflare_queried": False}))
    else:
        try:
            # The scheduler no longer generates at HH:00. Only a recorded BOL
            # request can authorize a run; never fall back to all Top30.
            selection_file = args.root / "manual-selection.json"
            if not selection_file.is_file():
                raise HourlyRuntimeError("BOL_SELECTION_REQUIRED")
            selection = json.loads(selection_file.read_text(encoding="utf-8-sig"))
            orders = json.loads(args.orders_file.read_text(encoding="utf-8-sig")) if args.orders_file else []
            if orders and not args.evolution:
                raise HourlyRuntimeError("BOL_EVOLUTION_NOT_ENABLED")
            outcome = perform(args.root,selection=selection,evolution=True,orders=orders) if args.evolution else perform(args.root,selection=selection)
            print(json.dumps(outcome))
        except (RuntimeError, HourlyContractError, OSError, URLError, HTTPError, ValueError) as exc:
            # Secrets/chat text/URLs are never sent to stdout.
            code = str(exc) if re.fullmatch(r"[A-Z][A-Z0-9_]+", str(exc)) else type(exc).__name__.upper()
            if type(exc) is RuntimeError and code == "RUNTIMEERROR":
                raise  # Unexpected programmer errors retain their traceback.
            print(json.dumps({"state": "INCIDENT", "code": code, "created": 0}))
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
