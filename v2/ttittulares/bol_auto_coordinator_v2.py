"""Durable, opt-in BOL schedule coordinator. Shares the existing Worker ticket.
Never sends a chat, launches Chrome, publishes, or changes Windows tasks here.
Only a verified queue receipt may authorize the existing BOL watcher.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import uuid
from urllib.error import HTTPError

from .bol_auto_policy_v2 import eligible_episodes, initial_state, observe, decide, claimed, settled, utc_hour
from .trend_hourly_runner_v2 import request_json, RAW, BRANCH, TOP_PATH, exclusive_lock
from .editorial_consumer_v2 import github_token
from .editorial_browser_v2 import write_private

CONTROL = "https://ttactualidad-v2-private-test.fabricelop.workers.dev/api/trend-bulletin-machine"
TERMINAL = {"DONE", "NO_NEWS", "INCIDENT"}
SUCCESS = {"DONE", "NO_NEWS"}


def verified_episodes(top, now):
    raw = top.get("captured_at")
    if not isinstance(raw, str):
        raise ValueError("BOL_TOP_TIME_INVALID")
    stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if stamp.tzinfo is None or not -timedelta(seconds=30) <= now-stamp <= timedelta(minutes=20):
        raise ValueError("BOL_TOP_STALE")
    return eligible_episodes(top), stamp.astimezone(timezone.utc).isoformat()


def load_state(path):
    if not path.exists():
        return None
    state = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict) or state.get("schema") != 1:
        raise ValueError("BOL_AUTO_STATE_INVALID")
    return state


def note_outcome(path, ticket, success, *, save=write_private):
    state = load_state(path)
    if state is None or state.get("active") is None:
        return False  # Manual ticket: no automatic counter to settle.
    if state["active"]["ticket"] != ticket:
        raise ValueError("BOL_COUNTER_UNRECONCILED")
    save(path, settled(state, ticket, success=success))
    return True


def tick(path, top, now, status, enqueue, *, save=write_private, new_id=lambda: str(uuid.uuid4())):
    """Observe a complete fresh snapshot, claim atomically, never retry a lost ACK."""
    episodes, captured = verified_episodes(top, now)
    state = load_state(path)
    if state is None:
        state = {**initial_state(episodes, now), "schema": 1,
                 "last_snapshot": captured, "intent": None}
        save(path, state)
        return {"state": "BASELINE"}
    if captured < state["last_snapshot"]:
        raise ValueError("BOL_TOP_REGRESSED")
    if state.get("intent"):
        intent = state["intent"]
        if status.get("request_id") != intent["id"]:
            # The response may have been lost after the server accepted.
            # Never generate another bulletin until the exact ticket is reconciled.
            raise ValueError("BOL_AUTO_CLAIM_UNCONFIRMED")
        state = {**claimed(state, intent["id"], intent["decision"]), "intent": None}
    active = state.get("active")
    if active:
        if status.get("request_id") != active["ticket"]:
            raise ValueError("BOL_COUNTER_UNRECONCILED")
        if status.get("state") in TERMINAL:
            state = settled(state, active["ticket"], success=status["state"] in SUCCESS)
    # Track only currently observed and pending identities; with monotonic
    # capture time a departed episode cannot be observed again as that entry.
    # Keep unprocessed episodes even if they leave the Top 30.
    state = {**state, "seen": sorted(set(state["seen"]) &
              (episodes | set(state["pending"]))), "last_snapshot": captured}
    state = observe(state, episodes)
    save(path, state)
    busy = status.get("state") not in TERMINAL | {"IDLE"}
    decision = decide(state, now, enabled=True, busy=busy)
    if decision is None and not busy and state.get("active") is None and status.get("pending_rewrites",0)>0:
        decision={"hour":utc_hour(now),"reason":"rewrite","episodes":list(state["pending"])}
    if decision is None or not episodes:
        return {"state": "WAIT", "pending": len(state["pending"])}
    ticket = new_id()
    state = {**state, "intent": {"id": ticket, "decision": decision}}
    save(path, state)  # Intent precedes network call.
    receipt = enqueue(ticket, decision["reason"], captured)
    if receipt.get("state") in {"BUSY", "STALE"}:
        save(path, {**state, "intent": None})
        return {"state": receipt["state"], "pending": len(state["pending"])}
    if receipt.get("request_id") != ticket or receipt.get("state") != "QUEUED":
        raise ValueError("BOL_AUTO_CLAIM_UNCONFIRMED")
    state = {**claimed(state, ticket, decision), "intent": None}
    save(path, state)
    return {"state": "QUEUED", "request_id": ticket, "reason": decision["reason"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--tick", action="store_true")
    group.add_argument("--settle", metavar="REQUEST_ID")
    parser.add_argument("--success", action="store_true")
    args = parser.parse_args()
    path = args.root / "auto-state.json"
    marker = args.root / "auto.enabled"
    if not marker.is_file() or marker.read_text(encoding="utf-8-sig").strip() != "TT_BOL_AUTO_ENABLED=YES":
        print(json.dumps({"state": "DISABLED"}))
        return
    # The existing runner's exclusive lock is shared; no parallel launch.
    lock = exclusive_lock(args.root)
    try:
        if args.settle:
            print(json.dumps({"state": "SETTLED", "automatic": note_outcome(path,args.settle,args.success)}))
            return
        token = github_token()
        status = request_json(CONTROL, token=token, timeout=18)
        if status.get("auto_available") is not True:
            print(json.dumps({"state": "SERVER_DISABLED"}))
            return
        top = request_json(RAW + BRANCH + "/" + TOP_PATH)
        now = datetime.now(timezone.utc)

        def enqueue(ticket, reason, captured):
            try:
                return request_json(CONTROL, token=token, timeout=25, method="POST",
                    body={"action":"queue_auto","request_id":ticket,"reason":reason,
                          "captured_at":captured,"protocol":2})
            except HTTPError as exc:
                if exc.code == 409:
                    # The server has rejected this atomic claim; verify it was
                    # not already recorded before clearing the local intent.
                    current = request_json(CONTROL, token=token, timeout=18)
                    if current.get("request_id") == ticket:
                        return current
                    try:
                        rejection = json.loads(exc.read(4096))
                    except (ValueError, OSError):
                        rejection = {}
                    # Only explicitly documented pre-commit rejections allow
                    # another ticket; an ambiguous/lost response remains fenced.
                    if rejection.get("error") == "bulletin_already_requested":
                        return {"state":"BUSY"}
                    if rejection.get("error") == "auto_snapshot_outdated":
                        return {"state":"STALE"}
                raise
        print(json.dumps(tick(path, top, now, status, enqueue)))
    finally:
        lock.close()


if __name__ == "__main__":
    main()
