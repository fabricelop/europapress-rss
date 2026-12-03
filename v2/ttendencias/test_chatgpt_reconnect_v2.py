"""Unit tests for local V2 reconnect pause. No browser, network or queue writes."""
import json
import tempfile
import unittest
from pathlib import Path
from editorial_daemon_v2 import reconnect_required_by_journal


class ReconnectPauseTests(unittest.TestCase):
    def test_exact_pre_send_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            tid, rev = "trv2-test", 2
            journal = directory / "run-trv2-test-r2.json"
            record = {"trend_id": tid, "revision": rev, "message_sent": False,
                      "reply_captured": False, "activity_kind": "chrome_ready",
                      "status": "error_needs_review",
                      "error": "ChatGPT no está listo; no enviar"}
            def check(data):
                journal.write_text(json.dumps(data), encoding="utf-8")
                return reconnect_required_by_journal(tid, rev, directory=directory)
            self.assertTrue(check(record))
            for change in ({"message_sent": True}, {"reply_captured": True},
                           {"activity_kind": "chat_ready"},
                           {"status": "send_intent_recorded"},
                           {"trend_id": "wrong"}, {"revision": 3},
                           {"error": "CDP no disponible"}):
                self.assertFalse(check(dict(record, **change)), change)
            journal.write_text("invalid json", encoding="utf-8")
            self.assertFalse(reconnect_required_by_journal(tid, rev, directory=directory))
            journal.unlink()
            self.assertFalse(reconnect_required_by_journal(tid, rev, directory=directory))


if __name__ == "__main__":
    unittest.main()
