"""Short, unpredictable per-send BOL identity visible in collapsed ChatGPT bubbles."""
from __future__ import annotations

import hashlib


def bol_identity_proof(event_id, revision, command_id):
    """Bind all three exact identifiers without relying on a long JSON preview."""
    raw = f"{event_id}\0{revision}\0{command_id}".encode("utf-8")
    return "TTN2_BOL_PROOF " + hashlib.sha256(raw).hexdigest()[:32]
