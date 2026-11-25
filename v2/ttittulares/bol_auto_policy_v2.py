"""Pure scheduling rules for BOL; no network, browser, timer or database.

This module does not launch anything. The future scheduler owns durable
state and must acquire the same atomic ticket as the manual BOL button.
"""
from __future__ import annotations

from datetime import datetime, timezone
import re

TREND = re.compile(r"trv2-[a-f0-9]{24}\Z")
THRESHOLD = 5
MAX_TRACKED = 3000


def utc_hour(now):
    if not isinstance(now, datetime) or now.tzinfo is None:
        raise ValueError("BOL_CLOCK_INVALID")
    return now.astimezone(timezone.utc).replace(minute=0,second=0,microsecond=0).isoformat()


def eligible_episodes(top):
    """Count actual new explained entries, not each re-explanation.

    The top must be a complete verified snapshot. Malformed/incomplete
    snapshots are not evidence that a trend exited or returned.
    """
    rows = top.get("items") if isinstance(top, dict) else None
    if not isinstance(rows,list) or len(rows)!=30:
        raise ValueError("BOL_TOP_INCOMPLETE")
    ranks, ids, result = set(), set(), set()
    for row in rows:
        if not isinstance(row,dict):
            raise ValueError("BOL_TOP_INVALID")
        rank, tid = row.get("rank"), row.get("trend_id")
        if type(rank) is not int or not 1<=rank<=30 or rank in ranks or not isinstance(tid,str) or not TREND.fullmatch(tid) or tid in ids:
            raise ValueError("BOL_TOP_INVALID")
        ranks.add(rank)
        ids.add(tid)
        if row.get("status")!="explicada" or not str(row.get("explanation") or "").strip():
            continue
        value = row.get("entered_top30_at")
        if not isinstance(value,str):
            raise ValueError("BOL_ENTRY_INVALID")
        try:
            entered=datetime.fromisoformat(value.replace("Z","+00:00"))
        except ValueError:
            raise ValueError("BOL_ENTRY_INVALID") from None
        if entered.tzinfo is None:
            raise ValueError("BOL_ENTRY_INVALID")
        result.add(tid+"@"+entered.astimezone(timezone.utc).isoformat())
    return result


def initial_state(episodes,now):
    """Do not treat all existing trends as new when enabling automation."""
    return {"seen": sorted(episodes), "pending": [], "last_hour_claim": utc_hour(now),
            "last_failed_count_signature": [], "active": None}


def observe(state, episodes):
    seen = set(state["seen"])
    pending = set(state["pending"]) | (episodes-seen)
    seen |= episodes
    # Fail closed on unexpected state growth; do not silently lose counts.
    if len(seen)>MAX_TRACKED:
        raise ValueError("BOL_COUNTER_REQUIRES_COMPACTION")
    return {**state, "seen":sorted(seen), "pending":sorted(pending)}


def decide(state, now, *, enabled, busy):
    if not enabled or busy or state.get("active") is not None:
        return None
    hour=utc_hour(now)
    hourly=state.get("last_hour_claim")!=hour
    pending=sorted(set(state["pending"]))
    threshold=len(pending)>=THRESHOLD and pending!=state.get("last_failed_count_signature",[])
    if not (hourly or threshold):
        return None
    return {"hour":hour, "reason":"hourly" if hourly else "five_new",
            "episodes":pending}


def claimed(state, ticket, decision):
    """Call only AFTER atomic shared BOL claim, including manual launches."""
    if state.get("active") is not None or not isinstance(ticket,str) or not ticket:
        raise ValueError("BOL_CLAIM_INVALID")
    if not set(decision["episodes"]).issubset(set(state["pending"])):
        raise ValueError("BOL_COUNTER_STALE")
    # An automatic threshold run at the boundary serves both triggers.
    return {**state,"last_hour_claim":decision["hour"],"active":{
        "ticket":ticket,"episodes":list(decision["episodes"])}}


def settled(state,ticket,*,success):
    active=state.get("active")
    if not active or active["ticket"]!=ticket:
        raise ValueError("BOL_TICKET_MISMATCH")
    pending=set(state["pending"])
    if success:
        # Arrivals during the run remain for the next bulletin.
        pending-=set(active["episodes"])
    return {**state,"active":None,"pending":sorted(pending),
        "last_failed_count_signature":[] if success else sorted(set(active["episodes"]))}
