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

    def test_top30_context_is_complete_fresh_and_optional(self):
        from datetime import datetime, timezone, timedelta
        now = datetime.now(timezone.utc)
        snapshot = {"country": "ES", "captured_at": now.isoformat(),
                    "items": [{"rank": i, "name": "Tema %02d" % i}
                              for i in range(1, 31)]}
        item = {"trend_id": "trv2-test", "revision": 1, "name": "PISA"}
        full = daemon.core.prompt_for(item, snapshot, enrich=True)
        self.assertIn("Tema 01", full)
        self.assertIn("Tema 30", full)
        self.assertIn("no demuestra causalidad", full)
        self.assertIn("Explicación ampliada", full)
        self.assertIn("155 caracteres", full)
        self.assertTrue(full.startswith("Identificador: trv2-test. Revisión: 1."))
        original = daemon.core.prompt_for(item, snapshot, enrich=False)
        self.assertNotIn("Tema 01", original)
        self.assertNotIn("Explicación ampliada", original)
        self.assertEqual(original, daemon.core.prompt_for(item, None, enrich=False))
        for bad in (None, {**snapshot, "items": snapshot["items"][:-1]},
                    {**snapshot, "captured_at": (now - timedelta(hours=1)).isoformat()},
                    {**snapshot, "items": snapshot["items"][:-1] + [snapshot["items"][0]]}):
            self.assertEqual(daemon.core.top30_prompt_context(bad, now=now), "")
            self.assertNotIn("Tema 01", daemon.core.prompt_for(item, bad, enrich=True))

    def test_top30_hints_use_only_recent_other_editorial_leads(self):
        from datetime import datetime, timezone, timedelta
        now = datetime.now(timezone.utc)
        rows = [{"rank": i, "name": "Tema %02d" % i, "trend_id": "id-%d" % i}
                for i in range(1, 31)]
        lead = "El debate abordó los resultados educativos y generó reacciones en redes."
        raw = ("ESTADO_CAUSA: CONFIRMADA\nExplicación principal para X\n"
               + lead + "\n\nExplicación ampliada\nTEXTO_INTERNO_NO_COPIAR")
        rows[0].update(status="explicada", captured_at=now.isoformat(), explanation=raw)
        rows[1].update(status="explicada", captured_at=now.isoformat(),
                       explanation=raw.replace(lead, "Esta explicación propia no debe reutilizarse como pista editorial."))
        rows[2].update(status="explicada", captured_at=(now-timedelta(days=3)).isoformat(),
                       explanation=raw.replace(lead, "Esta explicación antigua no debe reutilizarse como pista editorial."))
        rows[3].update(status="pendiente", captured_at=now.isoformat(), explanation=raw)
        snap = {"country":"ES", "captured_at":now.isoformat(),"items":rows}
        context = daemon.core.top30_prompt_context(snap, now=now, target_id="id-2")
        self.assertIn(lead, context)
        self.assertIn("NO verificadas", context)
        self.assertNotIn("TEXTO_INTERNO_NO_COPIAR", context)
        self.assertNotIn("explicación propia", context)
        self.assertNotIn("explicación antigua", context)
        self.assertEqual(len(daemon.core.related_editorial_hints(rows, target_id="id-2", now=now)), 1)

    def test_compact_pilot_opt_in_is_exact_and_default_is_legacy(self):
        item = {"trend_id":"trv2-pilot", "revision":7, "name":"PISA"}
        with tempfile.TemporaryDirectory() as d, patch.object(daemon.core, "ROOT", pathlib.Path(d)):
            root = pathlib.Path(d)
            legacy = daemon.core.prompt_for(item, enrich=False)
            self.assertEqual(daemon.core.prompt_for(item), legacy)
            flag = root / "editorial-context-pilot.json"
            flag.write_text(json.dumps({"trend_id":"trv2-pilot","revision":7}), encoding="utf-8")
            self.assertTrue(daemon.core.editorial_enrichment_enabled(item))
            self.assertIn("Explicación ampliada", daemon.core.prompt_for(item))
            self.assertEqual(daemon.core.prompt_for({**item,"revision":8}),
                             daemon.core.prompt_for({**item,"revision":8}, enrich=False))
            self.assertFalse(daemon.core.editorial_enrichment_enabled({**item,"trend_id":"trv2-other"}))
            flag.write_text("invalid", encoding="utf-8")
            self.assertFalse(daemon.core.editorial_enrichment_enabled(item))
            flag.write_text(json.dumps({"trend_id":"trv2-pilot","revision":True}), encoding="utf-8")
            self.assertFalse(daemon.core.editorial_enrichment_enabled({**item,"revision":1}))
            (root / "editorial-context-long.enabled").touch()
            self.assertTrue(daemon.core.editorial_enrichment_enabled(item))
            (root / "editorial-context-long.disabled").touch()
            self.assertFalse(daemon.core.editorial_enrichment_enabled(item))

    def test_compact_prompt_keeps_all_names_with_many_recent_leads(self):
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        rows = []
        for i in range(1,31):
            lead = "PISA " + ("comentarios de educación y política " * 4) + str(i) + "."
            rows.append({"rank":i, "name":"Tema %02d" % i,"trend_id":"id-%d" % i,
                         "status":"explicada","captured_at":now.isoformat(),
                         "explanation":"Explicación principal para X\n" + lead})
        snap = {"country":"ES","captured_at":now.isoformat(),"items":rows}
        item = {"trend_id":"id-1","revision":1,"name":"PISA"}
        prompt = daemon.core.prompt_for(item, snap, enrich=True)
        for row in rows:
            self.assertIn(row["name"], prompt)
        self.assertIn("Explicación ampliada", prompt)
        self.assertIn("ESTADO_X: INACCESIBLE", prompt)
        self.assertTrue(daemon.core.within_prompt_budget(prompt))
        self.assertLessEqual(prompt.count('"pista":'),3)
        self.assertNotIn('"tema":"Tema 01","pista":',prompt)
        self.assertIn("Fuentes consultadas",prompt)
        self.assertIn("155 caracteres",prompt)

    def test_oversize_context_never_expands_beyond_budget(self):
        from datetime import datetime, timezone
        snap = {"country":"ES","captured_at":datetime.now(timezone.utc).isoformat(),
                "items":[{"rank":i,"name":str(i)+("á"*150)} for i in range(1,31)]}
        prompt = daemon.core.prompt_for({"trend_id":"id","revision":1,"name":"PISA"}, snap, enrich=True)
        self.assertTrue(daemon.core.within_prompt_budget(prompt))
        self.assertIn("Explicación ampliada",prompt)
        self.assertNotIn("Top 30 ES al iniciar",prompt)

    def test_compact_and_legacy_submit_use_the_same_single_enter(self):
        from unittest.mock import call
        core = daemon.core
        item = {"trend_id":"trv2-pilot","revision":4,"name":"PISA"}
        for enrich in (False, True):
            with self.subTest(enrich=enrich):
                composer = Mock()
                prompt = core.prompt_for(item, enrich=enrich)
                core.submit_editorial_prompt(composer, prompt)
                self.assertEqual(composer.mock_calls, [call.fill(prompt), call.press("Enter")])

    def test_submit_error_never_retries_or_clicks(self):
        from unittest.mock import call
        composer = Mock()
        composer.press.side_effect = RuntimeError("ambiguous send")
        with self.assertRaisesRegex(RuntimeError, "ambiguous send"):
            daemon.core.submit_editorial_prompt(composer, "prompt")
        self.assertEqual(composer.mock_calls, [call.fill("prompt"), call.press("Enter")])

    def test_failed_composer_fill_never_presses_enter(self):
        composer = Mock()
        composer.fill.side_effect = RuntimeError("composer unavailable")
        with self.assertRaisesRegex(RuntimeError, "composer unavailable"):
            daemon.core.submit_editorial_prompt(composer, "prompt")
        composer.press.assert_not_called()

    def test_advisory_composer_diagnostic_does_not_raise(self):
        composer = Mock()
        composer.evaluate.side_effect = RuntimeError("detached")
        self.assertIsNone(daemon.core.composer_matches(composer, "prompt"))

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
