import copy
import unittest

from v2.ttendencias.github_manual_re_v2 import prepare, verify_row


TID = "trv2-653b5dd2c54623b1690e6614"
DIGEST = "a" * 64


def fixture():
    req = {
        "schema_version": 1,
        "request_id": "v2-re-fds22nov-20261122-r1",
        "trend_id": TID,
        "base_revision": 1,
        "entered_top30_at": "2026-11-22T13:01:54Z",
        "requested_at": "2026-11-22T14:00:00Z",
        "hints": "El programa Fin de Semana con Luján Argüelles se emite en La Séptima.",
        "expected_previous_sha256": DIGEST,
    }
    history = {
        "step": "03_movement", "country": "ES", "observed_at": "2026-11-22T13:32:00Z",
        "topics": {"fds22nov": {"trend_id": TID, "name": "#FDS22nov"}},
    }
    row = {
        "trend_id": TID, "name": "#FDS22nov", "revision": 1,
        "status": "captured_review", "reason": "first_explanation",
        "requested_at": "2026-11-22T13:01:54Z", "updated_at": "2026-11-22T13:03:00Z",
        "capture": {"revision": 1, "sha256": DIGEST,
                    "answer": "Texto anterior contrastado que se conserva en el historial.",
                    "captured_at": "2026-11-22T13:03:00Z"},
        "image_progress": {"revision": 1, "state": "saved"},
        "image_retry_summary": {"revision": 1},
    }
    queue = {
        "step": "04_editorial_queue", "effects_enabled": False,
        "source_observed_at": history["observed_at"],
        "items": {TID: row}, "pending_ids": [], "pending_count": 0,
    }
    return req, queue, history


class ManualGitHubRETests(unittest.TestCase):
    def test_single_re_request_preserves_previous_and_fences_image(self):
        req, queue, history = fixture()
        original = copy.deepcopy(queue)
        updated, action = prepare(queue, history, req)
        self.assertEqual(action, "ENQUEUED")
        self.assertEqual(queue, original)
        row = updated["items"][TID]
        self.assertEqual(row["revision"], 2)
        self.assertEqual(row["status"], "review_pending")
        self.assertEqual(row["review_mode"], "x")
        self.assertEqual(row["previous_explanation"]["text"], original["items"][TID]["capture"]["answer"])
        self.assertNotIn("capture", row)
        self.assertNotIn("image_progress", row)
        self.assertNotIn("image_retry_summary", row)
        self.assertTrue(verify_row(updated, req))

    def test_same_request_is_idempotent(self):
        req, queue, history = fixture()
        first, _ = prepare(queue, history, req)
        second, action = prepare(first, history, req)
        self.assertEqual(action, "ALREADY_APPLIED")
        self.assertEqual(first, second)

    def test_another_request_cannot_claim_a_newer_revision(self):
        req, queue, history = fixture()
        first, _ = prepare(queue, history, req)
        req["request_id"] = "v2-re-other-20261122-r1"
        with self.assertRaisesRegex(ValueError, "Otra revisión"):
            prepare(first, history, req)

    def test_stale_provenance_or_identity_fails_closed(self):
        req, queue, history = fixture()
        req["expected_previous_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "obsoleta"):
            prepare(queue, history, req)
        req, queue, history = fixture()
        history["topics"].clear()
        with self.assertRaisesRegex(ValueError, "historial V2"):
            prepare(queue, history, req)

    def test_mismatched_history_timestamp_is_rejected(self):
        req, queue, history = fixture()
        history["observed_at"] = "2026-11-22T13:47:00Z"
        with self.assertRaisesRegex(ValueError, "correspondencia temporal"):
            prepare(queue, history, req)


if __name__ == "__main__":
    unittest.main()
