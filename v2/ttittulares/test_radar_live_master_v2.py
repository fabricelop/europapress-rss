"""Atomic radar/master publication contract without external services."""
import copy
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from .radar_live_v2 import persist_live, MASTER_PATH, RADAR_PATH, INDEX_PATH, SUMMARY_PATH
from .radar_snapshot_v2 import BRANCH
from .radar_store_v2 import RADAR_LIVE_BRANCH, allowed_write


class _Store:
    def __init__(self, branch, documents):
        self.branch, self.documents = branch, copy.deepcopy(documents)
        self.commits = []

    def head(self):
        return "a" * 40

    def read_documents(self, head, paths):
        return {path: copy.deepcopy(self.documents[path]) for path in paths}

    def commit(self, head, writes, message):
        self.commits.append(copy.deepcopy(writes))
        self.documents.update(copy.deepcopy(writes))
        return "b" * 40


class RadarMasterTests(unittest.TestCase):
    def test_same_scan_coverage_is_compact_and_does_not_expose_raw_errors(self):
        from .radar_live_v2 import compact_radar_coverage
        stamp = "2026-11-19T17:00:00Z"
        health = {"updated_at": stamp, "minimum_healthy_general_sources": 2,
                  "configured_general_sources": 3, "healthy_general_sources": 2,
                  "healthy_general_families": 1, "sources": [
                      {"source": "A", "family": "one", "type": "general", "state": "ok",
                       "ok": True, "fallback_used": True, "url": "https://example.org/a"},
                      {"source": "B", "family": "one", "type": "general", "state": "ok", "ok": True},
                      {"source": "C", "family": "two", "type": "general", "state": "failed",
                       "ok": False, "error": "raw internal diagnostic"}]}
        result = compact_radar_coverage(health, stamp)
        self.assertEqual(len(result["sources"]), 3)
        self.assertTrue(result["sources"][0]["fallback"])
        self.assertNotIn("url", result["sources"][0])
        self.assertNotIn("error", result["sources"][2])
        self.assertIsNone(compact_radar_coverage(health, "2026-11-19T18:00:00Z"))
        self.assertIsNone(compact_radar_coverage({**health, "healthy_general_families": 2}, stamp))
        self.assertIsNone(compact_radar_coverage({**health, "sources": health["sources"]*2}, stamp))

    def test_live_embeds_coverage_in_same_verified_commit(self):
        from .test_radar_live_v2 import BranchStore
        from .test_radar_snapshot_v2 import fixture
        from .test_radar_ingest_v2 import BASE
        radar = BranchStore(RADAR_LIVE_BRANCH, {RADAR_PATH: {"project": "ttittulares-v2", "items": {}},
                            MASTER_PATH: {"project": "ttittulares-v2", "kind": "master_news", "items": []}})
        editorial = BranchStore(BRANCH, {INDEX_PATH: {"project": "ttittulares-v2", "items": {}}})
        result = persist_live(fixture(), radar, editorial, now=BASE)
        master = radar.commits[radar.current][MASTER_PATH]
        self.assertTrue(result["verified"])
        self.assertEqual(master["radar_coverage"]["observed_at"], master["observed_at"])
        self.assertGreater(len(master["radar_coverage"]["sources"]), 0)
        self.assertEqual(editorial.write_count, 0)

    def test_new_path_is_allowed_but_no_chat_job_is_emitted(self):
        self.assertTrue(allowed_write(MASTER_PATH))
        self.assertFalse(allowed_write("v2/ttittulares/jobs/editorial/any.json"))
        now = datetime(2026, 11, 19, 17, tzinfo=timezone.utc)
        radar = _Store(RADAR_LIVE_BRANCH,
                       {RADAR_PATH: {"project": "ttittulares-v2", "items": {}},
                        MASTER_PATH: {"project": "ttittulares-v2", "kind": "master_news", "items": []}})
        editorial = _Store(BRANCH,
                           {INDEX_PATH: {"project": "ttittulares-v2", "items": {}}})
        plan = {"radar_state": {"project": "ttittulares-v2", "items": {},
                                "observed_at": "2026-11-19T17:00:00Z",
                                "source_health": {}, "metrics": {"eligible_count": 0}},
                "newly_eligible": [], "material_updates_eligible": []}
        with patch("v2.ttittulares.radar_live_v2.ingest_scan", return_value=plan) as ingest:
            output = persist_live({"rows": [], "source_statuses": [{"ok": True}]},
                                  radar, editorial, now=now)
        self.assertTrue(ingest.call_args.kwargs["conservative"])
        self.assertTrue(output["verified"])
        self.assertEqual(output["new_job_count"], 0)
        self.assertEqual(radar.documents[MASTER_PATH]["items"], [])
        self.assertEqual(radar.documents[SUMMARY_PATH]["master_news_count"], 0)
        self.assertFalse(any("jobs/editorial" in path for path in radar.commits[0]))


if __name__ == "__main__":
    unittest.main()
