import copy
import unittest
from unittest.mock import patch

from v2.ttendencias.apply_mobile_re_request_v2 import (
    MARKER, apply_one, parse_comment, select_identity,
)


TID = "trv2-1234567890abcdef12345678"
WHEN = "2026-11-22T14:00:00Z"


class MobileReApplyTest(unittest.TestCase):
    def setUp(self):
        self.history = {"step": "03_movement", "country": "ES",
                        "observed_at": WHEN,
                        "topics": {"x": {"trend_id": TID, "active": True,
                                         "rank": 4, "entered_top30_at": WHEN}}}
        self.queue = {"step": "04_editorial_queue", "effects_enabled": False,
                      "source_observed_at": WHEN,
                      "items": {TID: {"trend_id": TID, "status": "captured_review",
                                      "revision": 1, "capture": {"revision": 1,
                                      "answer": "Antigua explicación con fuentes.",
                                      "captured_at": WHEN}}},
                      "pending_ids": [], "pending_count": 0}
        self.web = {"captured_at": WHEN, "items": [{
            "trend_id": TID, "revision": 1, "entered_top30_at": WHEN,
            "name": "Villarreal", "rank": 4}]}
        self.payload = {"trend_id": TID, "base_revision": 1, "intent": "rei-t"}

    def test_only_exact_marker_identity_and_intent(self):
        import json
        self.assertEqual(parse_comment(MARKER + "\n" + json.dumps(self.payload)), self.payload)
        for text in ("TT_V1_OUTBOX\n" + json.dumps(self.payload),
                     MARKER + "\n" + json.dumps({**self.payload, "intent": "edit"}),
                     MARKER + "\n" + json.dumps({**self.payload, "base_revision": True}),
                     MARKER + "\n" + json.dumps({**self.payload, "extra": "x"})):
            with self.assertRaises(ValueError):
                parse_comment(text)

    def test_cannot_apply_wrong_top30_revision(self):
        self.web["items"][0]["revision"] = 2
        with self.assertRaisesRegex(RuntimeError, "TOP30_REVISION_CHANGED"):
            select_identity(self.queue, self.history, self.web, self.payload)

    def test_github_cas_resets_only_one_revision_and_keeps_old_text(self):
        state = {"editorial-queue.json": copy.deepcopy(self.queue),
                 "history.json": copy.deepcopy(self.history),
                 "web-top30.json": copy.deepcopy(self.web)}

        def read(token, path):
            return copy.deepcopy(state[path]), "a" * 40

        def write(token, path, doc, sha):
            self.assertEqual(sha, "a" * 40)
            state[path] = copy.deepcopy(doc)
            return "b" * 40

        # The web projection is separately tested in V2's web_top30 suite.
        # Here assert the CAS reset and no second write on a replay.
        with (patch("v2.ttendencias.apply_mobile_re_request_v2.github_read", side_effect=read),
              patch("v2.ttendencias.apply_mobile_re_request_v2.write_json", side_effect=write),
              patch("v2.ttendencias.apply_mobile_re_request_v2.reconcile_projection", return_value="c" * 40)):
            result = apply_one("token", self.payload, 887, now=WHEN)
            self.assertEqual(result["state"], "APPLIED")
            self.assertEqual(result["new_revision"], 2)
            row = state["editorial-queue.json"]["items"][TID]
            self.assertEqual(row["status"], "review_pending")
            self.assertEqual(row["mobile_re_receipt"]["comment_id"], 887)
            self.assertEqual(row["previous_explanation"]["text"], "Antigua explicación con fuentes.")
            self.assertNotIn("capture", row)
            replay = apply_one("token", self.payload, 887, now=WHEN)
            self.assertEqual(replay["state"], "ALREADY_APPLIED")
            next_comment = apply_one("token", self.payload, 888, now=WHEN)
            self.assertEqual(next_comment["state"], "SUPERSEDED")
            self.assertEqual(state["editorial-queue.json"]["items"][TID]["revision"], 2)


if __name__ == "__main__":
    unittest.main()
