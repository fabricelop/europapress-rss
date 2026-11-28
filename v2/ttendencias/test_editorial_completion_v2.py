"""Failed chats must leave the Top30 scheduler able to choose a fresh job."""
import json
import contextlib
import pathlib
import tempfile
import unittest
from unittest.mock import Mock, patch

import editorial_daemon_v2 as daemon
from web_top30_v2 import editorial_failure_summary
from test_incident_retry_v2 import sample


class EditorialCompletionTests(unittest.TestCase):
    def test_last_technical_failure_is_safely_explained_on_web(self):
        row={"status":"pending","previous_attempts":[
            {"revision":2,"incident_reason":"chrome_or_cdp_failure"},
            {"revision":3,"incident_reason":"capture_not_recognized"}]}
        shown=editorial_failure_summary(row)
        self.assertEqual(shown["code"],"capture_not_recognized")
        self.assertTrue(shown["recovery_suggested"])
        self.assertIn("RE-X no lo soluciona",shown["guidance"])
        self.assertIsNone(editorial_failure_summary({**row,"status":"captured_review"}))

    def test_recognized_transcript_reports_capture_issue_not_generic_failure(self):
        shown=editorial_failure_summary({
            "status":"capture_recovery",
            "capture_recovery_reason":"visible_transcript_bound_to_prompt_and_footer"})
        self.assertIn("Respuesta reconocida",shown["label"])
        self.assertTrue(shown["recovery_suggested"])
        self.assertNotEqual(shown["code"],"technical_unknown")

    def test_never_show_raw_exception_or_private_chat_url_on_web(self):
        row={"status":"capture_recovery",
             "capture_recovery_reason":"token abc https://chatgpt.com/c/private"}
        shown=editorial_failure_summary(row)
        self.assertEqual(shown["code"],"technical_unknown")
        self.assertNotIn("abc",str(shown))

    def test_capture_budget_leaves_time_for_cleanup_and_persistence(self):
        self.assertEqual(daemon.core.remaining_capture_seconds(100, now=100), 1140)
        self.assertEqual(daemon.core.remaining_capture_seconds(100, now=159), 1081)
        self.assertEqual(daemon.core.remaining_capture_seconds(100, now=1240), 0)
        self.assertEqual(daemon.core.remaining_capture_seconds(100, now=1700), 0)

    def test_identity_is_visible_at_start_of_collapsed_chatgpt_prompt(self):
        item = {"trend_id": "trv2-301a72a31b33d1e9180c082f",
                "revision": 5, "name": "#CarrefourConGrandTheftAutoVI",
                "reason": "retry_after_incident"}
        prompt = daemon.core.prompt_for(item)
        self.assertTrue(prompt.startswith(
            "Identificador: trv2-301a72a31b33d1e9180c082f. Revisión: 5."))
        self.assertIn("ELABORACIÓN EDITORIAL", prompt)
        # ChatGPT often initially displays only the leading part of a prompt.
        self.assertRegex(prompt[:110], r"Revisión: 5")
        self.assertNotIn("INTENTO NUEVO", prompt[:110])

    def test_prompt_only_pilot_preserves_legacy_prefix_and_all_top30(self):
        from datetime import datetime, timezone, timedelta
        now = datetime.now(timezone.utc)
        rows = [{"rank": i, "name": "Tema %02d" % i, "explanation": "No copiar esta ficha"}
                for i in range(1, 31)]
        snap = {"country": "ES", "captured_at": now.isoformat(), "items": rows}
        item = {"trend_id": "trv2-pilot", "revision": 6, "name": "PISA",
                "reason": "user_reexplanation"}
        original = daemon.core.legacy_prompt_for(item)
        self.assertEqual(daemon.core.prompt_for(item, snap, enrich=False), original)
        full = daemon.core.prompt_for(item, snap, enrich=True)
        self.assertTrue(full.startswith(original))
        self.assertIn("Explicación ampliada", full)
        self.assertIn("155 caracteres", full)
        self.assertIn("Fuentes consultadas", full)
        self.assertIn("Cautela periodística si hay dudas", full)
        self.assertIn("nunca comentes búsquedas, acceso a X", full)
        self.assertIn("Método y límites solo en", full)
        self.assertIn("no demuestra causalidad", full)
        self.assertNotIn("No copiar esta ficha", full)
        for row in rows:
            self.assertIn(row["name"], full)
        self.assertTrue(daemon.core.within_prompt_budget(full))
        for bad in (None, {**snap,"items":rows[:-1]},
                    {**snap,"captured_at":(now-timedelta(hours=1)).isoformat()},
                    {**snap,"items":rows[:-1]+[rows[0]]}):
            self.assertEqual(daemon.core.top30_prompt_context(bad, now=now), "")
            self.assertNotIn("Tema 01", daemon.core.prompt_for(item,bad,enrich=True))

    def test_prompt_only_pilot_is_exact_revision_without_explicit_global_config(self):
        item = {"trend_id":"trv2-pilot","revision":6,"name":"PISA"}
        core = daemon.core
        with tempfile.TemporaryDirectory() as d, patch.object(core,"ROOT",pathlib.Path(d)):
            root = pathlib.Path(d)
            legacy = core.legacy_prompt_for(item)
            self.assertEqual(core.prompt_for(item),legacy)
            (root/"editorial-context-long.enabled").touch()
            self.assertEqual(core.prompt_for(item),legacy)
            flag=root/"editorial-context-pilot.json"
            flag.write_text(json.dumps({"trend_id":"trv2-pilot","revision":6}),encoding="utf-8")
            self.assertIn("Explicación ampliada",core.prompt_for(item))
            self.assertEqual(core.prompt_for({**item,"revision":7}),core.legacy_prompt_for({**item,"revision":7}))
            self.assertFalse(core.editorial_enrichment_enabled({**item,"trend_id":"trv2-other"}))
            (root/"editorial-context-long.disabled").touch()
            self.assertEqual(core.prompt_for(item),legacy)

    def test_prompt_only_budget_never_adds_unbounded_context(self):
        from datetime import datetime, timezone
        snap={"country":"ES","captured_at":datetime.now(timezone.utc).isoformat(),
              "items":[{"rank":i,"name":str(i)+("á"*150)} for i in range(1,31)]}
        item={"trend_id":"id","revision":1,"name":"PISA"}
        prompt=daemon.core.prompt_for(item,snap,enrich=True)
        self.assertTrue(prompt.startswith(daemon.core.legacy_prompt_for(item)))
        self.assertTrue(daemon.core.within_prompt_budget(prompt))
        self.assertIn("Explicación ampliada",prompt)
        self.assertNotIn("Top 30 ES al iniciar",prompt)

    def test_explicit_global_rollout_only_changes_future_prompt_builds(self):
        item = {"trend_id":"trv2-pilot","revision":6,"name":"PISA"}
        next_item = {"trend_id":"trv2-other","revision":1,"name":"Tema nuevo"}
        core = daemon.core
        with tempfile.TemporaryDirectory() as d, patch.object(core,"ROOT",pathlib.Path(d)):
            root = pathlib.Path(d)
            flag = root / "editorial-context-global.json"
            for bad in ('{', '{}', '{"enabled":true}', '{"schema":"TT_EDITORIAL_GLOBAL_V1","enabled":"true"}'):
                flag.write_text(bad, encoding="utf-8")
                self.assertEqual(core.editorial_enrichment_mode(next_item),"legacy")
            flag.write_text(json.dumps({"schema":"TT_EDITORIAL_GLOBAL_V1","enabled":True}),encoding="utf-8")
            for row in (item, next_item, {**item,"revision":7,"reason":"user_reexplanation"}):
                self.assertEqual(core.editorial_enrichment_mode(row),"global")
                prompt = core.prompt_for(row)
                self.assertTrue(prompt.startswith(core.legacy_prompt_for(row)))
                self.assertIn("Explicación ampliada",prompt)
                self.assertTrue(core.within_prompt_budget(prompt))
            self.assertEqual(core.editorial_enrichment_mode({**item,"revision":True}),"legacy")
            (root/"editorial-context-long.disabled").touch()
            self.assertEqual(core.editorial_enrichment_mode(item),"legacy")
            self.assertEqual(core.prompt_for(next_item),core.legacy_prompt_for(next_item))
            (root/"editorial-context-long.disabled").unlink()
            flag.unlink()
            self.assertEqual(core.editorial_enrichment_mode(next_item),"legacy")

    def test_rex_and_manual_instructions_never_truncated_to_fit_budget(self):
        core = daemon.core
        item = {"trend_id":"trv2-other","revision":2,"name":"Tema",
                "review_mode":"x","review_hints":"á"*1200,
                "manual_retry_instructions":"b"*1200}
        original = core.legacy_prompt_for(item)
        self.assertIn("MODO RE-X SOLICITADO",original)
        self.assertEqual(core.prompt_for(item,enrich=True),original)

    def test_orphan_rex_prompt_falls_back_to_normal_research(self):
        item = {"trend_id": "trv2-132e8775a2672452bf68cb64",
                "revision": 18, "name": "Vinicius", "review_mode": "x"}
        prompt = daemon.core.prompt_for(item)
        self.assertIn("Vinicius", prompt)
        self.assertNotIn("MODO RE-X SOLICITADO", prompt)
        prompt = daemon.core.prompt_for({**item, "review_hints": "Contrastar la conversación sobre el partido."})
        self.assertIn("MODO RE-X SOLICITADO", prompt)
        self.assertIn("Contrastar la conversación", prompt)

    def test_old_rex_failure_gets_specific_diagnostic_and_clean_retry(self):
        self.row["review_mode"] = "x"
        self.journal["error"] = "RE-X sin pistas válidas: no enviar un chat incompleto"
        self.save_journal()
        outcome, queue = self.settle()
        row = queue["items"][self.ident]
        self.assertEqual(outcome, "new_revision")
        self.assertNotIn("review_mode", row)
        self.assertEqual(row["previous_attempts"][-1]["incident_reason"], "rex_missing_hints")
        self.assertEqual(editorial_failure_summary(row)["code"], "rex_missing_hints")

    def setUp(self):
        self.queue, _ = sample()
        self.ident = next(iter(self.queue["items"]))
        self.row = self.queue["items"][self.ident]
        self.row.update(status="in_progress", attempts=1,
                        lease={"token": "old-lease", "started_at": "2026-11-19T10:30:00Z",
                               "expires_at": "2026-11-19T11:10:00Z"})
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = pathlib.Path(self.temp.name)
        self.writes = []
        self.journal = {"trend_id": self.ident, "revision": 1,
                        "lease_token": "old-lease", "message_sent": False,
                        "reply_captured": False}
        self.save_journal()

    def save_journal(self):
        file = self.path / ("run-" + self.ident + "-r1.json")
        file.write_text(json.dumps(self.journal), encoding="utf-8")

    def settle(self, *, cleaned=True, reason="worker_exit_1"):
        def write(api, auth, sha, queue, description):
            self.writes.append(queue)
        with (patch.object(daemon.core, "DIAG_DIR", self.path),
              patch.object(daemon.core, "queue_read",
                           return_value=(self.queue, "old-blob-sha")),
              patch.object(daemon.core, "queue_write", side_effect=write)):
            outcome = daemon.settle_failed_job(
                object(), "auth", self.ident, 1,
                cleanup_verified=cleaned, failure_reason=reason)
        return outcome, self.writes[-1] if self.writes else None

    def test_clean_failure_immediately_frees_old_revision(self):
        outcome, queue = self.settle()
        self.assertEqual(outcome, "new_revision")
        row = queue["items"][self.ident]
        self.assertEqual(row["revision"], 2)
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["attempts"], 0)
        self.assertEqual(row["incident_retries"], 1)
        self.assertNotIn("lease", row)
        self.assertIn(self.ident, queue["pending_ids"])
        self.assertEqual(row["previous_attempts"][-1]["incident_reason"],
                         "worker_exit_1")

    def test_previous_send_is_archived_not_sent_again_in_same_revision(self):
        self.row["send_intent"] = {"token": "old-lease",
                                   "at": "2026-11-19T10:33:00Z"}
        self.journal["message_sent"] = True
        self.save_journal()
        outcome, queue = self.settle(reason="session_5min_timeout")
        self.assertEqual(outcome, "new_revision")
        row = queue["items"][self.ident]
        self.assertNotIn("send_intent", row)
        self.assertEqual(row["previous_attempts"][-1]["send_intent_at"],
                         "2026-11-19T10:33:00Z")

    def test_failure_stage_is_recorded_without_leaking_exception_details(self):
        self.journal["error"] = "ChatGPT no está listo; no enviar"
        self.save_journal()
        outcome, queue = self.settle()
        self.assertEqual(outcome, "new_revision")
        self.assertEqual(queue["items"][self.ident]["previous_attempts"][-1]
                         ["incident_reason"], "chat_not_ready")
        self.assertNotIn("no enviar", str(queue))

    def test_uncertain_chrome_cleanup_quarantines_but_releases_lease(self):
        outcome, queue = self.settle(cleaned=False)
        self.assertEqual(outcome, "quarantined")
        row = queue["items"][self.ident]
        self.assertEqual(row["revision"], 1)
        self.assertEqual(row["status"], "capture_recovery")
        self.assertEqual(row["capture_recovery_reason"],
                         "session_cleanup_unverified")
        self.assertNotIn("lease", row)

    def test_local_answer_is_preserved_for_recovery_not_reasked(self):
        self.journal["reply_captured"] = True
        self.save_journal()
        outcome, queue = self.settle()
        self.assertEqual(outcome, "quarantined")
        self.assertEqual(queue["items"][self.ident]["revision"], 1)
        self.assertEqual(queue["items"][self.ident]["capture_recovery_reason"],
                         "captured_locally_needs_persist")

    def test_missing_or_mismatched_journal_does_not_reask(self):
        self.journal["lease_token"] = "different"
        self.save_journal()
        outcome, queue = self.settle()
        self.assertEqual(outcome, "lease_changed")
        self.assertIsNone(queue)
        self.journal["lease_token"] = ""
        self.save_journal()
        outcome, queue = self.settle()
        self.assertEqual(outcome, "quarantined")
        self.assertEqual(queue["items"][self.ident]["capture_recovery_reason"],
                         "session_journal_unverified")

    def test_a_third_failure_does_not_permanently_block_a_missing_explanation(self):
        self.row["incident_retries"] = 2
        outcome, queue = self.settle()
        self.assertEqual(outcome, "new_revision")
        self.assertEqual(queue["items"][self.ident]["revision"], 2)
        self.assertEqual(queue["items"][self.ident]["incident_retries"], 3)

    def test_confirmed_capture_wins_over_late_child_failure(self):
        self.row["status"] = "captured_review"
        self.row["capture"] = {"verified_complete": True}
        outcome, queue = self.settle()
        self.assertEqual(outcome, "already_captured")
        self.assertIsNone(queue)


class WavePool:
    def __init__(self, workers):
        self.workers = workers
        self.active = {}
        self.spawned = []
        self.drained = False

    @property
    def busy_keys(self):
        return {(data[0], data[1]) for data in self.active.values()}

    def available_slot(self):
        return next((n for n in range(self.workers) if n not in self.active), None)

    def spawn(self, script, args, *, trend_id, revision):
        slot = self.available_slot()
        self.spawned.append((trend_id, revision, len(self.active)))
        self.active[slot] = (trend_id, revision)
        return True

    def reap(self):
        if not self.active:
            return []
        slot = next(iter(self.active))
        trend_id, revision = self.active.pop(slot)
        return [{"trend_id": trend_id, "revision": revision,
                 "exit_code": 1, "profile_deleted": True, "log": "mock.log"}]

    def wait_for_completion(self):
        self.drained = True
        events = []
        while self.active:
            events.extend(self.reap())
        return events


class EditorialWavesTests(unittest.TestCase):
    def run_daemon(self, pool, *, max_jobs, selected, enabled):
        api = Mock()
        api.token.return_value = "test-auth"
        api.process_one.return_value = False
        with (patch.object(daemon, "flag_is_enabled", side_effect=enabled),
              patch.object(daemon, "exclusive_v2_lock",
                           return_value=contextlib.nullcontext()),
              patch.object(daemon, "DisposableWorkerPool", return_value=pool),
              patch.object(daemon, "check", side_effect=selected),
              patch.object(daemon, "settle_failed_job",
                           return_value="new_revision") as settle,
              patch.object(daemon, "report"),
              patch.object(daemon.time, "sleep"),
              patch.object(daemon.core, "module", return_value=api)):
            daemon.run_forever(poll_seconds=90, max_jobs=max_jobs,
                               workers=pool.workers)
        return settle

    def test_wave_drains_before_starting_next_trend(self):
        pool = WavePool(workers=3)
        targets = [({"trend_id": "topic%d" % n, "revision": 1}, 1, [])
                   for n in range(1, 5)]
        settled = self.run_daemon(pool, max_jobs=4,
                                  selected=targets, enabled=[True] * 20)
        self.assertEqual([x[0] for x in pool.spawned],
                         ["topic1", "topic2", "topic3", "topic4"])
        self.assertEqual([x[2] for x in pool.spawned], [0, 1, 2, 0])
        self.assertEqual(settled.call_count, 4)

    def test_cooperative_shutdown_settles_last_finished_chat(self):
        pool = WavePool(workers=1)
        selected = [({"trend_id": "last", "revision": 1}, 1, [])]
        settled = self.run_daemon(pool, max_jobs=0, selected=selected,
                                  enabled=[True, True, False])
        self.assertTrue(pool.drained)
        self.assertEqual(settled.call_count, 1)
        self.assertEqual(settled.call_args.args[2:4], ("last", 1))


if __name__ == "__main__":
    unittest.main()
