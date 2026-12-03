"""Optional V2 DELAY consumer interlock. Enabled only after Worker deployment.
All calls use the existing owner GitHub credential, never expose it in the UI.
"""
import json
import os
from pathlib import Path
from contextlib import contextmanager
from urllib.request import Request, urlopen

URL="https://ttactualidad-v2-private-test.fabricelop.workers.dev/api/trend-delay-machine"

def enabled():
    marker=Path(os.environ.get("LOCALAPPDATA","."))/"TTActualidadV2"/"delay.enabled"
    try:
        return marker.read_text(encoding="utf-8-sig").strip()=="TT_V2_DELAY_ENABLED=YES"
    except OSError:
        return False

def call(auth,data):
    request=Request(URL,data=json.dumps(data).encode(),headers={"Authorization":"Bearer "+auth,
        "Content-Type":"application/json","Accept":"application/json","User-Agent":"TTActualidadV2-RE-Poll"},method="POST")
    with urlopen(request,timeout=20) as response:
        return json.loads(response.read(100000))

def poll(auth):
    if not enabled(): return []
    response=call(auth,{"action":"poll"})
    if response.get("state")=="DISABLED": return []
    rows=response.get("delays")
    if response.get("state")!="READY" or not isinstance(rows,list) or len(rows)>60:
        raise RuntimeError("DELAY_CONTROL_UNAVAILABLE")
    return rows

def blocked_keys(rows):
    return {(r["trend_id"],r["base_revision"]) for r in rows if r.get("state") in ("WAITING","DUE")}

@contextmanager
def lease(auth,trend_id,revision,kind):
    if not enabled():
        yield
        return
    args={"trend_id":trend_id,"revision":revision,"kind":kind}
    result=call(auth,{"action":"lease",**args})
    if result.get("state")=="DISABLED":
        yield
        return
    if result.get("state")!="LEASED" or not isinstance(result.get("token"),str):
        raise RuntimeError("DELAY_JOB_BLOCKED")
    try:
        yield
    finally:
        try: call(auth,{"action":"release","token":result["token"],**args})
        except Exception: pass  # expiry fences new delays; never resend
