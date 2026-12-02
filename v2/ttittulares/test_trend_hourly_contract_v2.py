"""The hourly bulletin cannot duplicate, fabricate photos or revive old jobs."""
import unittest
import contextlib
import io
from datetime import datetime, timezone
import json
import base64
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .trend_hourly_contract_v2 import (
    HourlyContractError, build_prompt, empty_feed, merge_feed, parse_answer,
    snapshot_trends, stable_id, validate_feed, select_manual_trends)

ID = "trv2-" + "a" * 24
TIME = "2026-11-22T14:00:00Z"
SHA = "f" * 64
IMAGE = "v2/ttendencias/generated-images/" + ID + "-r2-" + SHA[:24] + ".png"


def sources():
    return [{"url": "https://elpais.com/espana/2026/11/22/ejemplo-actual.html",
             "publisher": "El País", "title": "Confirmación del hecho de actualidad"},
            {"url": "https://rtve.es/noticias/20261122/ejemplo-actual/1.shtml",
             "publisher": "RTVE", "title": "Otra confirmación independiente del hecho"}]


def trend_data():
    top = {"items": [{"rank": 1, "trend_id": ID, "revision": 2,
                      "name": "Tendencia", "status": "explicada", "image_available": True,
                      "captured_at": TIME, "explanation": "Explicación reciente"}]}
    queue = {"items": {ID: {"status": "captured_review", "revision": 2,
                            "capture": {"revision": 2, "image": {"revision": 2,
                            "status": "saved", "backend": "github_v1_style", "sha256": SHA,
                            "mime": "image/png", "path": IMAGE}}}}}
    return top, queue


def article(**override):
    item = {"story_key": "hecho-nuevo-de-hoy-22nov2026", "title": "La institución confirma un hecho nuevo este domingo",
            "summary": "Un acontecimiento confirmado por dos fuentes distintas aporta una noticia nueva.",
            "body": "La institución ha confirmado nuevos detalles sobre el acontecimiento. " * 10,
            "x_text": "Se confirma un acontecimiento nuevo, con datos contrastados hoy en dos fuentes independientes.",
            "new_fact": "Se conocen nuevos datos que no figuraban en las noticias anteriores.",
            "trend_ids": [ID], "image_candidate_trend_id": ID, "source_evidence": sources()}
    return {**item, **override}


def response(items, run_id="ttn2-" + "b" * 24, command="hourly-123"):
    return "TTN2_EDITORIAL_BEGIN\n" + json.dumps({"event_id": run_id, "revision": 1,
           "command_id": command, "articles": items}) + "\nTTN2_EDITORIAL_END"


class HourlyContractTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 22, 14, tzinfo=timezone.utc)
        self.run_id = "ttn2-" + "b" * 24
        self.command = "hourly-123"
        self.top, self.queue = trend_data()
        self.visible = {"visibility": [{"trend_id": ID, "revision": 2, "visible": 1}]}

    def test_manual_bol_installer_preserves_own_renewed_auth_seed_on_upgrade(self):
        source = (Path(__file__).parent / 'Install-Trend-News-Hourly-V2.ps1'
                 ).read_text(encoding='utf-8')
        self.assertIn("$previousSettings=Join-Path $root 'settings.json'", source)
        self.assertIn("$privateRoot=[IO.Path]::GetFullPath((Join-Path $root 'auth-seeds'))", source)
        self.assertIn("$parent.Equals($privateRoot,[StringComparison]::OrdinalIgnoreCase)", source)
        self.assertIn("Join-Path $resolved 'Local State'", source)
        self.assertIn("$SeedProfile=$resolved", source)
        self.assertIn("if(-not $SeedProfile)", source)
        self.assertIn("Join-Path $oldRoot 'AuthSeed'", source)
        self.assertIn("TT_HOURLY_AUTOMATIC_DISABLED=YES", source)

    def test_bol_uses_the_exact_proven_trends_v2_inspector_without_sharing_profile(self):
        from .trend_hourly_runner_v2 import BOL_PROFILE_INSPECTOR
        from ..ttendencias.chrome_profile_process_v2 import (
            exact_chrome_profile_pids, matching_pids)
        self.assertIs(BOL_PROFILE_INSPECTOR, exact_chrome_profile_pids)
        own = r'C:\Users\Fabrice\AppData\Local\TTActualidadTrendNewsHourly\sessions\123\Profile'
        rows = [
            {'ProcessId': 31, 'CommandLine': '"chrome.exe" --user-data-dir="' + own + '"'},
            {'ProcessId': 32, 'CommandLine': '"chrome.exe" --user-data-dir="' + own + '-Images"'},
            {'ProcessId': 33, 'CommandLine': '"chrome.exe" --type=renderer'},
        ]
        self.assertEqual(matching_pids(rows, own), {31})
        self.assertEqual(matching_pids(rows, own + '-Images'), {32})

    def trends(self, vis=None):
        return snapshot_trends(self.top, self.queue, self.visible if vis is None else vis)

    def parse(self, items, *, trends=None, existing=None, radar=None):
        return parse_answer(response(items), run_id=self.run_id, command_id=self.command,
                            trends=trends if trends is not None else self.trends(),
                            existing=existing if existing is not None else [],
                            radar_titles=radar if radar is not None else [], now=self.now)

    def test_only_current_explained_revision_and_visible_image(self):
        self.assertEqual(self.trends()[0]["image_path"], IMAGE)
        self.assertIsNone(self.trends({"visibility": []})[0]["image_path"])
        self.assertIsNone(self.trends({"visibility": [{"trend_id": ID, "revision": 2, "visible": 0}]})[0]["image_path"])
        self.assertIsNone(self.trends({"error": "cloudflare_unavailable"})[0]["image_path"])
        self.queue["items"][ID]["capture"]["image"]["revision"] = 1
        self.assertIsNone(self.trends()[0]["image_path"])
        self.top["items"][0]["status"] = "pendiente"
        self.assertEqual(self.trends(), [])

    def test_article_persisted_with_only_authorized_photo(self):
        rows = self.parse([article()])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], stable_id(article()["story_key"]))
        self.assertIn(IMAGE, rows[0]["image_url"])
        rows = self.parse([article()], trends=self.trends({"visibility": []}))
        self.assertIsNone(rows[0]["image_url"])
        feed = merge_feed(empty_feed(), rows)
        self.assertEqual(len(validate_feed(feed)["items"]), 1)
        self.assertEqual(merge_feed(feed, rows), feed)

    def test_zero_news_is_valid_and_does_not_change_feed(self):
        self.assertEqual(self.parse([]), [])
        self.assertEqual(merge_feed(empty_feed(), []), empty_feed())

    def test_manual_bol_accepts_complete_bare_json_including_zero_news(self):
        raw = json.dumps({"event_id": self.run_id, "revision": 1,
                          "command_id": self.command, "articles": []})
        kwargs = dict(run_id=self.run_id, command_id=self.command,
                      trends=self.trends(), existing=[], radar_titles=[], now=self.now)
        self.assertEqual(parse_answer(raw, **kwargs), [])
        self.assertEqual(parse_answer("```json\n" + raw + "\n```", **kwargs), [])
        with self.assertRaisesRegex(HourlyContractError, "IDENTITY_MISMATCH"):
            parse_answer(raw.replace(self.command, "wrong-command"), **kwargs)
        with self.assertRaisesRegex(HourlyContractError, "RESPONSE_INCOMPLETE"):
            parse_answer("TTN2_EDITORIAL_BEGIN\n" + raw, **kwargs)

    def test_manual_bol_corrects_only_escaped_punctuation_inside_https_url_fields(self):
        # Reproduces BOL's 23-Nov-2026 reply: https\://www\.europapress.es
        payload = json.dumps({"event_id": self.run_id, "revision": 1,
                              "command_id": self.command, "articles": [article()]},
                             ensure_ascii=False)
        escaped = payload.replace("https://elpais.com", r"https\://elpais\.com")
        escaped = escaped.replace("https://rtve.es", r"https\://rtve\.es")
        with self.assertRaises(json.JSONDecodeError):
            json.loads(escaped)
        kwargs = {"run_id": self.run_id, "command_id": self.command,
                  "trends": self.trends(), "existing": [], "radar_titles": [],
                  "now": self.now}
        rows = parse_answer(escaped, **kwargs)
        self.assertEqual(len(rows), 1)
        self.assertEqual([s["url"] for s in rows[0]["source_evidence"]],
                         [s["url"] for s in sources()])
        self.assertEqual(rows[0]["summary"], article()["summary"])

        # No rescue of malformed body/summary, syntax, fabricated URLs or ID.
        other_escape = escaped.replace("Un acontecimiento", r"Un\ acontecimiento", 1)
        with self.assertRaisesRegex(HourlyContractError, "RESPONSE_NOT_JSON"):
            parse_answer(other_escape, **kwargs)
        with self.assertRaisesRegex(HourlyContractError, "IDENTITY_MISMATCH"):
            parse_answer(escaped.replace(self.command, "different-command"), **kwargs)

    def test_radar_is_allowed_but_the_same_bol_story_is_not_rewritten(self):
        item = article()
        # Radar only links a short alert. A detailed BOL report may coexist.
        self.assertEqual(len(self.parse([item], radar=[item["title"]])), 1)
        self.assertEqual(self.parse([item], existing=[
            {"story_key": item["story_key"], "title": "Otro título"}]), [])

    def test_repeated_bol_title_skips_only_the_duplicate_in_a_mixed_batch(self):
        item = article()
        new = article(story_key="otra-noticia-nueva-que-no-esta-en-bol",
                      title="Una empresa confirma otra novedad completamente independiente")
        already = [{"story_key": item["story_key"], "title": item["title"]}]
        kept = self.parse([item, new], existing=already, radar=[new["title"]])
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["story_key"], new["story_key"])
        # Also skip a changed key with the same title, not the next article.
        changed_key = article(story_key="otro-identificador-para-el-mismo-hecho")
        self.assertEqual(self.parse([changed_key, new], existing=already)[0]["story_key"], new["story_key"])

    def test_specific_same_fact_and_two_shared_sources_block_new_bol_identity(self):
        fact = "El Consorcio del Ebro adjudica el contrato ferroviario de Zaragoza por 42 millones."
        first = article(story_key="consorcio-ebro-contrato-zaragoza",
                        title="El Consorcio del Ebro adjudica un contrato ferroviario en Zaragoza",
                        new_fact=fact)
        second = article(story_key="zaragoza-ferrocarril-contrato-alternativo",
                         title="Zaragoza: contrato ferroviario del Consorcio del Ebro por 42 millones",
                         new_fact=fact)
        third = article(story_key="novedad-distinta-al-contrato",
                        title="Un hospital abre la nueva unidad de cuidados intensivos",
                        new_fact="El Hospital Regional abre veinte nuevas plazas de cuidados intensivos.")
        old = self.parse([first])
        self.assertEqual(len(old), 1)
        self.assertEqual([x["story_key"] for x in self.parse([second, third], existing=old)],
                         [third["story_key"]])
        self.assertEqual([x["story_key"] for x in self.parse([first, second, third])],
                         [first["story_key"], third["story_key"]])
        # A concurrent write is covered again at the actual merge boundary.
        separate = self.parse([second])
        feed = merge_feed(empty_feed(), old)
        self.assertEqual(merge_feed(feed, separate), feed)

    def test_fact_guard_is_conservative(self):
        from .trend_hourly_contract_v2 import same_bol_new_fact
        fact = "El Consorcio del Ebro adjudica el contrato ferroviario de Zaragoza por 42 millones."
        a = self.parse([article(title="El Consorcio del Ebro adjudica un contrato ferroviario en Zaragoza",
                                new_fact=fact)])[0]
        b = {**a, "title": "Zaragoza: contrato ferroviario del Consorcio del Ebro por 42 millones"}
        self.assertTrue(same_bol_new_fact(a, b))
        self.assertTrue(same_bol_new_fact(a, {**b, "source_evidence": [
            {**x, "url": x["url"]+"?utm_source=feed"} for x in sources()]}))
        for change in (
                {"origin": "radar"},
                {"verified_at": "2026-11-01T14:00:00Z"},
                {"new_fact": fact.replace("42", "43")},
                {"source_evidence": sources()[:1]},
                {"source_evidence": [{**sources()[0], "url": sources()[0]["url"]+"?id=9"}, sources()[1]]},
                {"title": "Una empresa presenta otro proyecto en Andalucía"},
                {"title": "El Consorcio del Ebro rechaza el proyecto ferroviario en Zaragoza", "new_fact": "El proyecto fue rechazado."},
                {"verified_at": None},
                {"title": None},
                {"source_evidence": 1}):
            self.assertFalse(same_bol_new_fact(a, {**b, **change}), change)
        generic = "Se han confirmado nuevos datos sobre este acontecimiento reciente."
        self.assertFalse(same_bol_new_fact({**a, "new_fact": generic}, {**b, "new_fact": generic}))

    def test_history_has_all_identities_beyond_200_and_exact_facts(self):
        from .trend_hourly_contract_v2 import compact_bol_history
        history = [{"story_key": "history-"+str(i), "title": "Headline "+str(i),
                    "verified_at": TIME, "new_fact": "Concrete fact "+str(i)} for i in range(263)]
        prompt = build_prompt(self.run_id, self.command, self.trends(), history, [], now=self.now, manual=True)
        context = json.loads(prompt.split("\nCONTEXTO JSON:\n",1)[1])
        self.assertEqual(context["existing_news_count"], 263)
        self.assertEqual(context["existing_news_facts_omitted"], 0)
        self.assertEqual(context["existing_news"][0], ["history-0", "Headline 0", TIME, "Concrete fact 0"])
        self.assertEqual(context["existing_news"][-1][0], "history-262")
        rows, omitted = compact_bol_history(history, budget=18000)
        self.assertEqual(len(rows), len(history))
        self.assertGreater(omitted, 0)
        self.assertEqual(sum(r[3] is None for r in rows), omitted)
        with self.assertRaisesRegex(HourlyContractError, "HISTORY_INDEX_BUDGET"):
            compact_bol_history(history, budget=100)

    def test_verified_blob_read_handles_small_and_large_contents_api(self):
        import hashlib
        from .trend_hourly_runner_v2 import read_feed, encode_bol_feed, HourlyRuntimeError
        feed = merge_feed(empty_feed(), self.parse([article()]))
        feed["fixture_padding"] = "x"*1100000
        raw = encode_bol_feed(feed)
        sha = hashlib.sha1(("blob "+str(len(raw))+"\0").encode("ascii")+raw).hexdigest()
        encoded = base64.b64encode(raw).decode("ascii")
        metadata = {"type":"file", "sha":sha, "size":len(raw), "encoding":"none", "content":""}
        blob = {"sha":sha, "size":len(raw), "encoding":"base64", "content":encoded}
        with patch("v2.ttittulares.trend_hourly_runner_v2.request_json",
                   side_effect=[metadata, blob]) as call:
            self.assertEqual(read_feed("token"), (feed,sha))
            self.assertEqual(call.call_count,2)
            self.assertTrue(call.call_args.args[0].endswith("/git/blobs/"+sha))
        with patch("v2.ttittulares.trend_hourly_runner_v2.request_json",
                   return_value={**metadata, "encoding":"base64", "content":encoded}) as call:
            self.assertEqual(read_feed("token"), (feed,sha))
            self.assertEqual(call.call_count,1)
        with patch("v2.ttittulares.trend_hourly_runner_v2.request_json",
                   side_effect=[metadata, {**blob,"content":base64.b64encode(b"tampered").decode("ascii")}]):
            with self.assertRaisesRegex(HourlyRuntimeError, "BLOB_HASH_MISMATCH"):
                read_feed("token")
        with patch("v2.ttittulares.trend_hourly_runner_v2.request_json",
                   return_value={**metadata,"size":6000001}) as call:
            with self.assertRaisesRegex(HourlyRuntimeError, "STORAGE_BUDGET"):
                read_feed("token")
            self.assertEqual(call.call_count,1)

    def test_bol_source_read_does_not_download_radar(self):
        from .trend_hourly_runner_v2 import read_sources, RADAR_PATH
        top, queue = self.top, self.queue
        with patch("v2.ttittulares.trend_hourly_runner_v2.request_json",
                   side_effect=[top, queue, self.visible]) as call:
            trends, radar, _ = read_sources(include_visibility=True)
            self.assertEqual(len(trends), 1)
            self.assertEqual(radar, [])
            self.assertEqual(call.call_count,3)
            self.assertTrue(all(RADAR_PATH not in c.args[0] for c in call.call_args_list))

    def test_completed_journal_compaction_is_terminal_only(self):
        from .trend_hourly_runner_v2 import compact_completed_journal
        data = {"uid":"id","closed":True,"persisted":False,"answer":"reply",
                "existing":[{"story_key":"history"}],"trends":[{"trend_id":ID}],
                "selected":[ID],"radar_titles":["unused"],"commit":"verified"}
        self.assertEqual(compact_completed_journal(dict(data)), data)
        self.assertEqual(compact_completed_journal({**data,"closed":False,"persisted":True})["answer"],"reply")
        result = compact_completed_journal({**data,"persisted":True})
        self.assertEqual(result["uid"], "id")
        self.assertEqual(result["commit"], "verified")
        self.assertEqual(result["history_count"], 1)
        self.assertEqual(result["trend_count"], 1)
        self.assertFalse(any(k in result for k in ("answer","existing","trends","selected","radar_titles")))

    def test_bol_prompt_distinguishes_existing_bol_from_radar(self):
        prompt = build_prompt(self.run_id, self.command, self.trends(),
                              [{"story_key": "previa", "title": "Anterior BOL"}],
                              ["Titular radar"], now=self.now, manual=True)
        self.assertIn("Puedes desarrollar noticias del radar", prompt)
        self.assertNotIn('"radar_news_titles"', prompt)
        self.assertIn('"existing_news"', prompt)

    def test_requires_independent_sources_and_current_origins(self):
        with self.assertRaisesRegex(HourlyContractError, "TWO_SOURCES"):
            self.parse([article(source_evidence=sources()[:1])])
        with self.assertRaisesRegex(HourlyContractError, "TWO_SOURCES"):
            self.parse([article(source_evidence=[sources()[0], {**sources()[1],
                        "url": "https://cultura.elpais.com/noticias/otro"}])])
        with self.assertRaisesRegex(HourlyContractError, "TREND_RELATION"):
            self.parse([article(trend_ids=["trv2-" + "c" * 24])])

    def test_rejects_wrong_session_and_more_than_four_stories(self):
        with self.assertRaisesRegex(HourlyContractError, "IDENTITY_MISMATCH"):
            parse_answer(response([]), run_id="ttn2-" + "c" * 24,
                         command_id=self.command, trends=self.trends(), existing=[],
                         radar_titles=[], now=self.now)
        with self.assertRaisesRegex(HourlyContractError, "ARTICLE_COUNT"):
            self.parse([article()] * 5)

    def test_prompt_never_asks_for_image_generation_or_legacy_queue(self):
        prompt = build_prompt(self.run_id, self.command, self.trends(), [], [], now=self.now)
        self.assertIn("No invoques ImageGen", prompt)
        self.assertIn('"revision":1', prompt)
        self.assertNotIn("editorial-queue.json", prompt)

    def test_manual_bol_prompt_requires_a_single_unframed_json(self):
        prompt = build_prompt(self.run_id, self.command, self.trends(), [], [],
                              now=self.now, manual=True)
        self.assertIn("EXCLUSIVAMENTE un objeto JSON completo", prompt)
        self.assertIn("Si no hay noticias verificadas", prompt)
        self.assertNotIn("TTN2_EDITORIAL_BEGIN", prompt)
        self.assertNotIn("TTN2_EDITORIAL_END", prompt)

    def test_bol_identity_is_visible_before_long_30_trend_prompt(self):
        trends = [dict(self.trends()[0], trend_id="trv2-" + format(i, "024x"),
                       explanation="Una explicación larga. " * 160)
                  for i in range(30)]
        prompt = build_prompt(self.run_id, self.command, trends, [], [],
                              now=self.now, manual=True)
        first_line = prompt.splitlines()[0]
        self.assertLess(len(first_line), 60)
        self.assertTrue(first_line.startswith("TTN2_BOL_PROOF "))
        self.assertTrue(prompt.splitlines()[1].startswith("TTN2_BOL_SUBMISSION_ID "))
        from .editorial_browser_v2 import fresh_turn
        self.assertTrue(fresh_turn([first_line], self.run_id, 1, self.command))
        self.assertFalse(fresh_turn([first_line], self.run_id, 1, "unrelated-command"))
        self.assertEqual(prompt.count(self.run_id), 2)

        # A real ChatGPT user bubble may expose only the first line, while
        # research has not yet produced any assistant turn.
        from .editorial_browser_v2 import confirm_user_turn
        class CollapsedPage:
            url = "https://chatgpt.com/c/one-hidden-bol-chat"
            def locator(self, selector):
                if selector == '[data-message-author-role="user"]':
                    return SimpleNamespace(all_text_contents=lambda: [first_line])
                if selector == 'body':
                    return SimpleNamespace(inner_text=lambda **_: 'ChatGPT conversation')
                return SimpleNamespace(all_text_contents=lambda: [], count=lambda: 0)
        self.assertEqual(confirm_user_turn(CollapsedPage(), event_id=self.run_id,
            revision=1, command_id=self.command, heartbeat=lambda: None),
            CollapsedPage.url)

    def test_unready_bol_records_safe_preflight_reason_without_sending(self):
        from .trend_hourly_runner_v2 import perform
        sent = []
        class UnreadyBrowser:
            cleanup_verified = False
            fresh_chat_diagnostic = "COMPOSER_MISSING"
            fresh_chat_attempts = 2
            def __init__(self, **_): pass
            def open(self): raise RuntimeError("NEWS_FRESH_CHAT_NOT_READY")
            def send_once(self, prompt): sent.append(prompt)
            def close(self): self.cleanup_verified = True
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text(json.dumps({
                "project": "ttactualidad-trend-hourly-v2",
                "seed_profile": "fake-seed", "chrome": "fake-chrome"
            }), encoding="utf-8")
            with (patch("v2.ttittulares.trend_hourly_runner_v2.exclusive_lock",
                        return_value=io.BytesIO()),
                  patch("v2.ttittulares.trend_hourly_runner_v2.github_token",
                        return_value="test-token"),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",
                        return_value=(empty_feed(), None)),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",
                        return_value=(self.trends(), [], TIME))):
                with self.assertRaisesRegex(RuntimeError, "NEWS_FRESH_CHAT_NOT_READY"):
                    perform(root, selection=[{"trend_id": ID, "revision": 2}],
                            browser_factory=UnreadyBrowser)
            journal = json.loads(next((root / "journals").glob("*.json")).read_text())
            self.assertEqual(sent, [])
            self.assertFalse(journal["sent"])
            self.assertFalse(journal["submission_confirmed"])
            self.assertTrue(journal["closed"])
            self.assertEqual(journal["fresh_chat_diagnostic"], "COMPOSER_MISSING")
            self.assertEqual(journal["fresh_chat_attempts"], 2)
            self.assertNotIn("fake-seed", json.dumps(journal))

    def test_unconfirmed_bol_records_observation_without_resending_or_leaking_chat(self):
        from .trend_hourly_runner_v2 import perform
        sent = []
        class AmbiguousBrowser:
            cleanup_verified = False
            recovery_diagnostic = {"targets": [
                {"url": "https://chatgpt.com/c/private", "user_turn_count": 1,
                 "assistant_turn_count": 0, "exact_identity": False},
                {"inspection_failed": True}]}
            def __init__(self, **_): pass
            def open(self): pass
            def send_once(self, prompt): sent.append(prompt)
            def confirm_submission(self, *_):
                raise RuntimeError("NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND")
            def close(self): self.cleanup_verified = True
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text(json.dumps({
                "project": "ttactualidad-trend-hourly-v2", "seed_profile": "fake-seed",
                "chrome": "fake-chrome"}), encoding="utf-8")
            with (patch("v2.ttittulares.trend_hourly_runner_v2.exclusive_lock",
                        return_value=io.BytesIO()),
                  patch("v2.ttittulares.trend_hourly_runner_v2.github_token",
                        return_value="test-token"),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",
                        return_value=(empty_feed(), None)),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",
                        return_value=(self.trends(), [], TIME))):
                with self.assertRaisesRegex(RuntimeError, "NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND"):
                    perform(root, selection=[{"trend_id": ID, "revision": 2}],
                            browser_factory=AmbiguousBrowser)
            self.assertEqual(len(sent), 1)
            journal = json.loads(next((root / "journals").glob("*.json")).read_text())
            self.assertTrue(journal["send_intent"])
            self.assertTrue(journal["sent"])
            self.assertFalse(journal["submission_confirmed"])
            self.assertFalse(journal["captured"])
            self.assertTrue(journal["closed"])
            self.assertEqual(journal["submission_observation"], {
                "pages": 2, "identity_matches": 0,
                "user_turns_max": 1, "inspection_failures": 1})
            self.assertNotIn("chatgpt.com/c/private", json.dumps(journal))

    def test_confirmed_bol_incomplete_reply_records_private_metadata_without_resend(self):
        from .trend_hourly_runner_v2 import perform
        sent = []
        class IncompleteBrowser:
            cleanup_verified = False
            capture_diagnostic = {
                "user_turn_count": 1, "assistant_turn_count": 1,
                "exact_identity": True, "stop_visible": False,
                "reply_chars": 73, "has_begin": True, "has_end": False,
                "elapsed_seconds": 244, "stable_seconds": 242,
                "private_chat_url": "https://chatgpt.com/c/never-publish",
                "private_reply": "An incomplete editorial draft"}
            def __init__(self, **_): pass
            def open(self): pass
            def send_once(self, prompt): sent.append(prompt)
            def confirm_submission(self, *_):
                return "https://chatgpt.com/c/never-publish"
            def capture(self, *_):
                raise RuntimeError("NEWS_EDITORIAL_INCOMPLETE_NO_RESEND")
            def close(self): self.cleanup_verified = True
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text(json.dumps({
                "project": "ttactualidad-trend-hourly-v2", "seed_profile": "fake-seed",
                "chrome": "fake-chrome"}), encoding="utf-8")
            with (patch("v2.ttittulares.trend_hourly_runner_v2.exclusive_lock",
                        return_value=io.BytesIO()),
                  patch("v2.ttittulares.trend_hourly_runner_v2.github_token",
                        return_value="test-token"),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",
                        return_value=(empty_feed(), None)),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",
                        return_value=(self.trends(), [], TIME))):
                with self.assertRaisesRegex(RuntimeError, "NEWS_EDITORIAL_INCOMPLETE_NO_RESEND"):
                    perform(root, selection=[{"trend_id": ID, "revision": 2}],
                            browser_factory=IncompleteBrowser)
            journal = json.loads(next((root / "journals").glob("*.json")).read_text())
            self.assertEqual(len(sent), 1)
            self.assertTrue(journal["submission_confirmed"])
            self.assertTrue(journal["closed"])
            self.assertFalse(journal["captured"])
            self.assertFalse(journal["persisted"])
            self.assertEqual(journal["pre_cleanup_error_code"],
                             "NEWS_EDITORIAL_INCOMPLETE_NO_RESEND")
            self.assertEqual(journal["capture_observation"]["reply_chars"], 73)
            self.assertFalse(journal["capture_observation"]["has_end"])
            self.assertNotIn("private", json.dumps(journal))

    def test_chrome_cleanup_failure_keeps_first_error_and_observations_in_journal(self):
        from .trend_hourly_runner_v2 import perform
        sent = []
        class UnclosedBrowser:
            cleanup_verified = False
            recovery_diagnostic = {"targets": [{
                "url": "https://chatgpt.com/c/private-prompt",
                "user_turn_count": 1, "assistant_turn_count": 1,
                "exact_identity": False}]}
            cleanup_diagnostic = {"attempts": 2, "verified": False,
                                  "inspection_error": "NEWS_CHROME_PROCESS_INSPECTION_UNAVAILABLE"}
            def __init__(self, **_): pass
            def open(self): pass
            def send_once(self, prompt): sent.append(prompt)
            def confirm_submission(self, *_):
                raise RuntimeError("NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND")
            def close(self):
                raise RuntimeError("NEWS_OWN_CHROME_CLEANUP_UNVERIFIED")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.json").write_text(json.dumps({
                "project": "ttactualidad-trend-hourly-v2", "seed_profile": "fake-seed",
                "chrome": "fake-chrome"}), encoding="utf-8")
            with (patch("v2.ttittulares.trend_hourly_runner_v2.exclusive_lock",
                        return_value=io.BytesIO()),
                  patch("v2.ttittulares.trend_hourly_runner_v2.github_token",
                        return_value="test-token"),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",
                        return_value=(empty_feed(), None)),
                  patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",
                        return_value=(self.trends(), [], TIME))):
                with self.assertRaisesRegex(RuntimeError, "NEWS_OWN_CHROME_CLEANUP_UNVERIFIED"):
                    perform(root, selection=[{"trend_id": ID, "revision": 2}],
                            browser_factory=UnclosedBrowser)
            self.assertEqual(len(sent), 1)
            journal = json.loads(next((root / "journals").glob("*.json")).read_text())
            self.assertTrue(journal["sent"])
            self.assertFalse(journal["submission_confirmed"])
            self.assertFalse(journal["captured"])
            self.assertFalse(journal["closed"])
            self.assertFalse(journal["persisted"])
            self.assertEqual(journal["pre_cleanup_error_code"],
                             "NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND")
            self.assertEqual(journal["cleanup_error_code"],
                             "NEWS_OWN_CHROME_CLEANUP_UNVERIFIED")
            self.assertEqual(journal["submission_observation"], {
                "pages": 1, "identity_matches": 0, "user_turns_max": 1,
                "inspection_failures": 0})
            self.assertEqual(journal["cleanup_observation"],
                             UnclosedBrowser.cleanup_diagnostic)
            self.assertNotIn("chatgpt.com/c/private-prompt", json.dumps(journal))

    def test_bol_submission_failure_reports_machine_readable_incident(self):
        from .trend_hourly_runner_v2 import main
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "manual-selection.json").write_text("[]", encoding="utf-8")
            out = io.StringIO()
            with (patch("sys.argv", ["bulletin", "--run", "--root", tmp]),
                  patch("v2.ttittulares.trend_hourly_runner_v2.perform",
                        side_effect=RuntimeError("NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND")),
                  contextlib.redirect_stdout(out),
                  self.assertRaises(SystemExit) as failure):
                main()
            self.assertEqual(failure.exception.code, 1)
            self.assertEqual(json.loads(out.getvalue()),
                {"state": "INCIDENT", "code": "NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND",
                 "created": 0})

    def test_bol_can_choose_only_exact_current_top30_revisions(self):
        trends = self.trends()
        selected = select_manual_trends(trends, [{"trend_id": ID, "revision": 2}])
        self.assertEqual(selected, trends)
        with self.assertRaisesRegex(HourlyContractError, "BOL_SELECTION_OUTDATED"):
            select_manual_trends(trends, [{"trend_id": ID, "revision": 1}])
        with self.assertRaisesRegex(HourlyContractError, "BOL_SELECTION_INVALID"):
            select_manual_trends(trends, [{"trend_id": ID, "revision": 2}] * 2)
        with self.assertRaisesRegex(HourlyContractError, "BOL_SELECTION_INVALID"):
            select_manual_trends(trends, [])

    def test_bol_frozen_selection_survives_top30_changes_without_reusing_old_photos(self):
        frozen = {"trend_id": ID, "revision": 2, "snapshot": {
            "rank": 1, "name": "Tendencia elegida", "captured_at": TIME,
            "explanation": "Pista editorial en el momento de pulsar BOL"}}
        # Even if the chosen trend is no longer in Top30, its authorized
        # original selection remains eligible for fresh reporting.
        chosen = select_manual_trends([], [frozen])
        self.assertEqual(chosen[0]["name"], "Tendencia elegida")
        self.assertEqual(chosen[0]["explanation"], frozen["snapshot"]["explanation"])
        self.assertIsNone(chosen[0]["image_path"])
        # A newer revision of the same trend may not supply an old photo.
        newer = [{**self.trends()[0], "revision": 3}]
        self.assertIsNone(select_manual_trends(newer, [frozen])[0]["image_path"])
        # An unchanged authorized revision may still supply its visible photo.
        self.assertEqual(select_manual_trends(self.trends(), [frozen])[0]["image_path"], IMAGE)
        with self.assertRaisesRegex(HourlyContractError, "BOL_SELECTION_INVALID"):
            select_manual_trends([], [{**frozen, "snapshot": {**frozen["snapshot"],
                                   "image_path": "ruta-no-autorizada"}}])

    def test_bol_pending_selected_trend_has_no_stale_explanation_or_photo(self):
        self.top["items"][0]["status"] = "pendiente"
        self.top["items"][0]["explanation"] = "ANTIGUA"
        self.assertEqual(snapshot_trends(self.top, self.queue, self.visible), [])
        rows = snapshot_trends(self.top, self.queue, self.visible, include_pending=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["explanation"], "")
        self.assertIsNone(rows[0]["image_path"])
        prompt = build_prompt(self.run_id, self.command, rows, [], [], now=self.now, manual=True)
        self.assertIn("BOLETÍN MANUAL BOL", prompt)
        self.assertIn('"manual_selection":true', prompt)

    def test_bol_requires_click_and_disables_previous_hourly_task(self):
        root = Path(__file__).parent
        install = (root / "Install-Trend-News-Hourly-V2.ps1").read_text(encoding="utf-8")
        watcher = (root / "Watch-Trend-News-Manual-BOL-V2.ps1").read_text(encoding="utf-8")
        runner = (root / "trend_hourly_runner_v2.py").read_text(encoding="utf-8")
        self.assertIn("Disable-ScheduledTask -TaskName $name", install)
        self.assertIn("New-TimeSpan -Minutes 2", install)
        self.assertIn("TT_BOL_MANUAL_ONLY=YES", install)
        self.assertIn("if($job.state -ne 'QUEUED'", watcher)
        self.assertIn("-WindowStyle Hidden", watcher)
        self.assertIn("BOL_SELECTION_REQUIRED", runner)
        self.assertNotIn("selected=trends", watcher)

    def test_bol_control_timeout_is_visible_and_does_not_relaunch_news(self):
        watcher = (Path(__file__).parent / "Watch-Trend-News-Manual-BOL-V2.ps1").read_text(encoding="utf-8")
        self.assertIn("manual-control-status.json", watcher)
        self.assertIn("Set-BolHealth 'CONTROL_UNAVAILABLE'", watcher)
        self.assertIn("throw 'BOL_CONTROL_UNAVAILABLE'", watcher)
        self.assertIn("'CLAIM_UNCONFIRMED'", watcher)
        self.assertIn("'FINISH_ACK_PENDING'", watcher)
        self.assertIn("$known.request_id -eq $pending.request_id", watcher)
        self.assertNotIn("try{$job=Invoke-BolApi 'GET'}catch{return}", watcher)
        self.assertNotIn("try{$null=Invoke-BolApi 'POST' @{action='start';request_id=$job.request_id}}catch{return}", watcher)

    def test_bol_installer_preserves_dirty_hourly_checkout(self):
        root = Path(__file__).parent
        install = (root / "Install-Trend-News-Hourly-V2.ps1").read_text(encoding="utf-8")
        watcher = (root / "Watch-Trend-News-Manual-BOL-V2.ps1").read_text(encoding="utf-8")
        self.assertIn("GIT_STATUS_ORIGINAL", install)
        self.assertIn("if($originalDirty.Trim())", install)
        self.assertIn("'code-bol-'", install)
        self.assertIn("BOL_ORIGINAL_LOCAL_CHANGES_PRESERVED=YES", install)
        self.assertIn("code_path=(Resolve-Path -LiteralPath $code).Path", install)
        self.assertIn("if($settings.code_path){$code=[string]$settings.code_path}", watcher)
        self.assertIn("Disable-ScheduledTask -TaskName $name", install)

    def test_uncertain_put_reconciles_exact_rows_without_second_write(self):
        from urllib.error import URLError
        from .trend_hourly_runner_v2 import commit_articles, HourlyRuntimeError
        original = self.trends()
        rows = self.parse([article()])
        feed = empty_feed()
        saved = {"feed":feed}
        def put(url, **kwargs):
            saved["feed"] = json.loads(base64.b64decode(kwargs["body"]["content"]))
            raise URLError("lost response")
        with (patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",return_value=(original,[],TIME)),
              patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",side_effect=lambda token:(saved["feed"],"sha")),
              patch("v2.ttittulares.trend_hourly_runner_v2.request_json",side_effect=put) as write):
            result = commit_articles("token",rows,original)
            self.assertEqual(result["new"],1)
            self.assertEqual(write.call_count,1)
        with (patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",return_value=(original,[],TIME)),
              patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",return_value=(feed,"sha")),
              patch("v2.ttittulares.trend_hourly_runner_v2.request_json",side_effect=URLError("lost response")) as write):
            with self.assertRaisesRegex(HourlyRuntimeError,"BOL_COMMIT_UNCERTAIN_NO_RESEND"):
                commit_articles("token",rows,original)
            self.assertEqual(write.call_count,1)

    def test_bol_drops_photo_if_mostrar_imagen_switched_off_before_commit(self):
        from .trend_hourly_runner_v2 import commit_articles
        original = self.trends()
        proposals = self.parse([article()])
        self.assertIsNotNone(proposals[0]["image_url"])
        saved = {"feed": empty_feed()}

        def updated_sources(**kwargs):
            self.assertTrue(kwargs["include_visibility"])
            return [{**original[0], "image_path": None}], [], TIME

        def mock_request(url, **kwargs):
            self.assertEqual(kwargs["method"], "PUT")
            saved["feed"] = json.loads(base64.b64decode(kwargs["body"]["content"]))
            return {"commit": {"html_url": "https://github.com/fabricelop/europapress-rss/commit/example"}}

        with (patch("v2.ttittulares.trend_hourly_runner_v2.read_sources", updated_sources),
              patch("v2.ttittulares.trend_hourly_runner_v2.read_feed", lambda token: (saved["feed"], None)),
              patch("v2.ttittulares.trend_hourly_runner_v2.request_json", mock_request)):
            result = commit_articles("token", proposals, original)
        self.assertEqual(result["new"], 1)
        self.assertIsNone(saved["feed"]["items"][0]["image_url"])

    def test_bol_frozen_selection_can_commit_after_revision_changes_with_no_old_photo(self):
        from .trend_hourly_runner_v2 import commit_articles
        original = self.trends()
        proposals = self.parse([article()])
        saved = {"feed": empty_feed()}

        def changed_sources(**kwargs):
            self.assertTrue(kwargs["include_visibility"])
            return [{**original[0], "revision": 3, "image_path": None}], [], TIME

        def mock_request(url, **kwargs):
            saved["feed"] = json.loads(base64.b64decode(kwargs["body"]["content"]))
            return {"commit": {"html_url": "https://github.com/fabricelop/europapress-rss/commit/example"}}

        with (patch("v2.ttittulares.trend_hourly_runner_v2.read_sources", changed_sources),
              patch("v2.ttittulares.trend_hourly_runner_v2.read_feed", lambda token: (saved["feed"], None)),
              patch("v2.ttittulares.trend_hourly_runner_v2.request_json", mock_request)):
            with self.assertRaisesRegex(RuntimeError, "HOURLY_TREND_REVISION_CHANGED_NO_WRITE"):
                commit_articles("token", [dict(proposals[0])], original)
            result = commit_articles("token", proposals, original, selected_snapshot=True)
        self.assertEqual(result["new"], 1)
        self.assertIsNone(saved["feed"]["items"][0]["image_url"])



class BolEvolutionTests(unittest.TestCase):
    def setUp(self):
        from .trend_hourly_contract_v2 import parse_evolution_answer, merge_evolution_feed
        self.parse_evolution = parse_evolution_answer
        self.merge_evolution = merge_evolution_feed
        self.now = datetime(2026, 11, 22, 14, tzinfo=timezone.utc)
        self.run_id = "ttn2-" + "b"*24
        self.command = "hourly-123"
        top, queue = trend_data()
        self.trends = snapshot_trends(top, queue, {"visibility": [
            {"trend_id": ID, "revision": 2, "visible": 1}]})
        self.original = parse_answer(response([article()]), run_id=self.run_id,
            command_id=self.command, trends=self.trends, existing=[], radar_titles=[], now=self.now)[0]
        self.original["publisher_metadata"] = {"manual": True}
        self.feed = merge_feed(empty_feed(), [self.original])
        self.update = article(action="update",
            title="La institución confirma el desenlace definitivo del acontecimiento",
            body="La institución confirma que el acontecimiento ha terminado con un resultado definitivo. " * 10,
            new_fact="El resultado definitivo del acontecimiento ya ha sido confirmado por dos fuentes.")
        from datetime import timedelta
        self.later = self.now + timedelta(hours=1)

    def parse(self, rows, forced=(), trends=None):
        return self.parse_evolution(response(rows), run_id=self.run_id, command_id=self.command,
            trends=self.trends if trends is None else trends, existing=self.feed["items"],
            radar_titles=[], now=self.later, forced_keys=forced)

    def test_prompt_exposes_only_exact_eligible_update_origins(self):
        from .trend_hourly_contract_v2 import build_evolution_prompt
        key = self.original["story_key"]
        other_id = "trv2-" + "f"*24
        unrelated = {**self.original, "story_key": "unrelated-history-story",
                     "trend_ids": [other_id]}
        history = [self.original, unrelated]
        prompt = build_evolution_prompt(self.run_id, self.command, self.trends,
                                        history, [], now=self.later)
        origins = json.loads(prompt.split("ORIGENES_ACTUALIZABLES: ", 1)[1].split("\n", 1)[0])
        self.assertEqual(origins, {key: [ID]})
        other = [{**self.trends[0], "trend_id": "trv2-"+"e"*24}]
        prompt = build_evolution_prompt(self.run_id, self.command, other,
                                        history, [], now=self.later)
        origins = json.loads(prompt.split("ORIGENES_ACTUALIZABLES: ", 1)[1].split("\n", 1)[0])
        self.assertEqual(origins, {})
        proposals, errors = self.parse([self.update], trends=other)
        self.assertFalse(proposals)
        self.assertEqual(errors[0]["code"], "BOL_UPDATE_ORIGIN_MISMATCH")

    def test_update_preserves_identity_creation_and_metadata(self):
        proposals, errors = self.parse([self.update])
        self.assertFalse(errors)
        changed, report = self.merge_evolution(self.feed, proposals)
        self.assertEqual(report["updated"], 1)
        self.assertEqual(report["created"], 0)
        self.assertEqual(len(changed["items"]), 1)
        row = changed["items"][0]
        self.assertEqual(row["id"], self.original["id"])
        self.assertEqual(row["first_verified_at"], self.original["verified_at"])
        self.assertEqual(row["publisher_metadata"], self.original["publisher_metadata"])
        self.assertEqual(row["image_url"], self.original["image_url"])
        self.assertEqual(row["title"], self.update["title"])
        self.assertFalse(any(key.startswith("_bol_") for key in row))
        validate_feed(changed)
        replay, report = self.merge_evolution(changed, proposals)
        self.assertEqual(replay, changed)
        self.assertEqual(report["updated"], 0)

    def test_unchanged_fact_and_unknown_targets_are_not_updates(self):
        proposals, errors = self.parse([article(action="update"),
            {**self.update, "story_key": "unknown-story-key-not-in-feed"}])
        self.assertEqual(proposals, [])
        self.assertEqual([e["code"] for e in errors], [
            "BOL_UPDATE_NO_NEW_FACT", "BOL_UPDATE_TARGET_UNKNOWN"])
        self.assertEqual(errors[0]["trend_ids"], [ID])

    def test_forced_rewrite_is_explicit(self):
        row = article(action="update")
        proposals, errors = self.parse([row], forced=[row["story_key"]])
        self.assertFalse(errors)
        changed, report = self.merge_evolution(self.feed, proposals)
        self.assertEqual(report["updated"], 1)
        self.assertEqual(changed["items"][0]["id"], self.original["id"])

    def test_new_guard_applies_to_evolution_create_but_not_forced_update(self):
        fact = "El Consorcio del Ebro adjudica el contrato ferroviario de Zaragoza por 42 millones."
        first = article(story_key="consorcio-ebro-contrato-zaragoza",
                        title="El Consorcio del Ebro adjudica un contrato ferroviario en Zaragoza",
                        new_fact=fact)
        second = article(story_key="zaragoza-ferrocarril-contrato-alternativo",
                         title="Zaragoza: contrato ferroviario del Consorcio del Ebro por 42 millones",
                         new_fact=fact)
        self.feed = merge_feed(empty_feed(), parse_answer(response([first]),
            run_id=self.run_id, command_id=self.command, trends=self.trends,
            existing=[], radar_titles=[], now=self.now))
        proposals, errors = self.parse([second])
        self.assertEqual(proposals, [])
        self.assertFalse(errors)
        # A forced rewrite keeps its exact existing key; it is not a new identity.
        proposals, errors = self.parse([{**second, "story_key": first["story_key"], "action": "update"}],
                                       forced=[first["story_key"]])
        self.assertFalse(errors)
        changed, report = self.merge_evolution(self.feed, proposals)
        self.assertEqual(report["updated"], 1)
        self.assertEqual(len(changed["items"]), 1)
        self.assertEqual(changed["items"][0]["id"], self.feed["items"][0]["id"])
        # A concrete advance using the existing key remains admissible.
        proposals, errors = self.parse([{**second, "story_key": first["story_key"], "action": "update",
            "title": "Zaragoza: comienza la obra ferroviaria adjudicada al Consorcio del Ebro",
            "new_fact": "El Consorcio del Ebro inicia las obras ferroviarias tras adjudicarse el contrato."}])
        self.assertFalse(errors)
        self.assertEqual(len(proposals), 1)
        changed, report = self.merge_evolution(self.feed, proposals)
        self.assertEqual(report["updated"], 1)

    def test_invalid_article_does_not_discard_valid_article(self):
        new = article(story_key="nuevo-hecho-distinto-20261122",
                      title="Una empresa anuncia un acontecimiento independiente")
        proposals, errors = self.parse([{**self.update, "source_evidence": sources()[:1]}, new])
        self.assertEqual(len(proposals), 1)
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["code"], "HOURLY_TWO_SOURCES_REQUIRED")
        self.assertEqual(errors[0]["trend_ids"], [ID])
        changed, report = self.merge_evolution(self.feed, proposals)
        self.assertEqual(report["created"], 1)
        self.assertEqual(len(changed["items"]), 2)

    def test_global_identity_failure_never_accepts_articles(self):
        with self.assertRaisesRegex(HourlyContractError, "IDENTITY_MISMATCH"):
            self.parse_evolution(response([self.update], command="wrong"),
                run_id=self.run_id, command_id=self.command, trends=self.trends,
                existing=self.feed["items"], radar_titles=[], now=self.later)

    def test_stale_update_does_not_overwrite_later_edits(self):
        proposals, errors = self.parse([self.update])
        self.assertFalse(errors)
        other = {**self.feed, "items": [{**self.original, "publisher_metadata": {"changed": True}}]}
        changed, report = self.merge_evolution(other, proposals)
        self.assertEqual(changed, other)
        self.assertEqual(report["incidents"][0]["code"], "BOL_UPDATE_BASE_CHANGED")

    def test_update_cannot_restore_hidden_image(self):
        trends = [{**row, "image_path": None} for row in self.trends]
        proposals, errors = self.parse([self.update], trends=trends)
        self.assertFalse(errors)
        changed, report = self.merge_evolution(self.feed, proposals)
        self.assertIsNone(changed["items"][0]["image_url"])

    def test_update_does_not_claim_unknown_trend_is_at_fault(self):
        proposals, errors = self.parse([{**self.update, "trend_ids": ["trv2-"+"f"*24]}])
        self.assertFalse(proposals)
        self.assertEqual(errors[0]["scope"], "unattributed")
        self.assertEqual(errors[0]["trend_ids"], [])

    def test_runner_evolution_cas_persists_updated_content_and_checks_readback(self):
        from .trend_hourly_runner_v2 import commit_articles
        proposals, errors = self.parse([self.update])
        self.assertFalse(errors)
        saved = {"feed": self.feed, "writes": 0}

        def mock_request(url, **kwargs):
            self.assertEqual(kwargs["method"], "PUT")
            self.assertEqual(kwargs["body"]["sha"], "current-sha")
            saved["feed"] = json.loads(base64.b64decode(kwargs["body"]["content"]))
            saved["writes"] += 1
            return {"commit": {"html_url": "https://github.com/example/commit/test"}}

        with (patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",
                    return_value=(self.trends, [], TIME)),
              patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",
                    side_effect=lambda token: (saved["feed"], "current-sha")),
              patch("v2.ttittulares.trend_hourly_runner_v2.request_json",
                    side_effect=mock_request)):
            result = commit_articles("test-token", proposals, self.trends, evolution=True)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(result["new"], 0)
        self.assertEqual(saved["writes"], 1)
        self.assertEqual(saved["feed"]["items"][0]["id"], self.original["id"])
        self.assertEqual(saved["feed"]["items"][0]["title"], self.update["title"])

    def test_runner_evolution_stale_content_never_writes(self):
        from .trend_hourly_runner_v2 import commit_articles
        proposals, _ = self.parse([self.update])
        changed = {**self.feed, "items": [{**self.original,
                                          "publisher_metadata": {"later": True}}]}
        with (patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",
                    return_value=(self.trends, [], TIME)),
              patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",
                    return_value=(changed, "changed-sha")),
              patch("v2.ttittulares.trend_hourly_runner_v2.request_json") as write):
            result = commit_articles("test-token", proposals, self.trends, evolution=True)
        write.assert_not_called()
        self.assertEqual(result["updated"], 0)
        self.assertEqual(result["incidents"][0]["code"], "BOL_UPDATE_BASE_CHANGED")
        self.assertEqual(result["incidents"][0]["trend_ids"], [ID])

    def test_runner_evolution_never_reports_success_on_old_readback(self):
        from .trend_hourly_runner_v2 import commit_articles
        proposals, _ = self.parse([self.update])
        with (patch("v2.ttittulares.trend_hourly_runner_v2.read_sources",
                    return_value=(self.trends, [], TIME)),
              patch("v2.ttittulares.trend_hourly_runner_v2.read_feed",
                    return_value=(self.feed, "old-sha")),
              patch("v2.ttittulares.trend_hourly_runner_v2.request_json",
                    return_value={"commit": {}})):
            with self.assertRaisesRegex(RuntimeError, "BOL_EVOLUTION_READBACK_FAILED"):
                commit_articles("test-token", proposals, self.trends, evolution=True)

    def test_runner_evolution_cannot_force_legacy_run(self):
        from .trend_hourly_runner_v2 import perform
        with patch("v2.ttittulares.trend_hourly_runner_v2.exclusive_lock") as lock:
            with self.assertRaisesRegex(RuntimeError, "BOL_EVOLUTION_NOT_ENABLED"):
                perform(Path("."), selection=[], forced_keys=[self.original["story_key"]])
        lock.assert_not_called()

    def test_order_uses_verified_historical_origin_only_for_existing_update(self):
        from .trend_hourly_contract_v2 import prepare_bol_orders,build_evolution_prompt
        ticket="12345678-1234-1234-1234-123456789abc"
        order={"kind":"rewrite","state":"running","order_id":ticket,"ticket_id":ticket,
               "event_id":self.original["id"],"story_key":self.original["story_key"],
               "base_verified_at":self.original["verified_at"],"requested_at":self.later.isoformat()}
        controls=prepare_bol_orders([order],self.feed["items"])
        self.assertEqual(controls[0]["trend_ids"],[ID])
        other=[{**self.trends[0],"trend_id":"trv2-"+"f"*24,"image_path":None}]
        proposals,errors=self.parse_evolution(response([self.update]),run_id=self.run_id,
            command_id=self.command,trends=other,existing=self.feed["items"],radar_titles=[],
            now=self.later,orders=controls)
        self.assertFalse(errors);self.assertEqual(len(proposals),1)
        self.assertIsNone(proposals[0]["image_url"])
        new=article(story_key="different-new-story-key-20261122",title="Una empresa anuncia un acontecimiento independiente")
        proposals,errors=self.parse_evolution(response([new]),run_id=self.run_id,
            command_id=self.command,trends=other,existing=self.feed["items"],radar_titles=[],
            now=self.later,orders=controls)
        self.assertFalse(proposals);self.assertTrue(errors)
        with self.assertRaisesRegex(HourlyContractError,"BOL_CONTROL_ORDER_STALE"):
            prepare_bol_orders([{**order,"base_verified_at":"2026-11-20T00:00:00Z"}],self.feed["items"])
        prompt=build_evolution_prompt(self.run_id,self.command,other,self.feed["items"],[],
             now=self.later,forced_keys=[self.original["story_key"]],orders=controls)
        self.assertIn("ÓRDENES PENDIENTES PRIORITARIAS",prompt)


class BolAutoPolicyTests(unittest.TestCase):
    def setUp(self):
        from . import bol_auto_policy_v2 as policy
        self.policy=policy
        self.now=datetime(2026,11,25,18,tzinfo=timezone.utc)
        self.state=policy.initial_state({"old"},self.now)

    def test_activation_does_not_count_existing_and_hourly_runs_without_novelty(self):
        from datetime import timedelta
        self.assertIsNone(self.policy.decide(self.state,self.now,enabled=True,busy=False))
        decision=self.policy.decide(self.state,self.now+timedelta(hours=1),enabled=True,busy=False)
        self.assertEqual(decision["reason"],"hourly")
        self.assertEqual(decision["episodes"],[])

    def test_five_new_only_once_and_arrivals_during_run_are_retained(self):
        state=self.policy.observe(self.state,{"old","a","b","c","d","e"})
        decision=self.policy.decide(state,self.now,enabled=True,busy=False)
        self.assertEqual(decision["reason"],"five_new")
        self.assertIsNone(self.policy.decide(state,self.now,enabled=True,busy=True))
        state=self.policy.claimed(state,"ticket",decision)
        state=self.policy.observe(state,{"old","f","g"})
        self.assertIsNone(self.policy.decide(state,self.now,enabled=True,busy=False))
        state=self.policy.settled(state,"ticket",success=True)
        self.assertEqual(state["pending"],["f","g"])
        self.assertIsNone(self.policy.decide(state,self.now,enabled=True,busy=False))

    def test_failure_preserves_count_without_immediate_repeat(self):
        from datetime import timedelta
        state=self.policy.observe(self.state,{"a","b","c","d","e"})
        decision=self.policy.decide(state,self.now,enabled=True,busy=False)
        state=self.policy.claimed(state,"ticket",decision)
        state=self.policy.settled(state,"ticket",success=False)
        self.assertEqual(len(state["pending"]),5)
        self.assertIsNone(self.policy.decide(state,self.now,enabled=True,busy=False))
        self.assertEqual(self.policy.decide(state,self.now+timedelta(hours=1),enabled=True,busy=False)["reason"],"hourly")

    def test_disabled_does_not_schedule(self):
        state=self.policy.observe(self.state,{"a","b","c","d","e"})
        self.assertIsNone(self.policy.decide(state,self.now,enabled=False,busy=False))

    def test_same_episode_revision_does_not_increment(self):
        rows=[{"rank":i+1,"trend_id":"trv2-"+format(i,"024x"),
               "revision":1,"status":"explicada","explanation":"Texto",
               "entered_top30_at":self.now.isoformat()} for i in range(30)]
        before=self.policy.eligible_episodes({"items":rows})
        rows[0]["revision"]=2
        self.assertEqual(self.policy.eligible_episodes({"items":rows}),before)
        with self.assertRaisesRegex(ValueError,"BOL_TOP_INCOMPLETE"):
            self.policy.eligible_episodes({"items":rows[:-1]})

class BolAutoCoordinatorTests(unittest.TestCase):
    def setUp(self):
        from . import bol_auto_coordinator_v2 as coordinator
        from datetime import timedelta
        self.coordinator=coordinator
        self.now=datetime(2026,11,25,18,0,tzinfo=timezone.utc)
        self.delta=timedelta
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"auto-state.json"
        self.ticket="12345678-1234-1234-1234-123456789abc"
        self.idle={"state":"IDLE"}

    def top(self,now,new=0):
        rows=[{"rank":i+1,"trend_id":"trv2-"+format(i+100 if i<new else i,"024x"),
               "revision":1,"status":"explicada","explanation":"Texto editorial",
               "entered_top30_at":(now if i<new else self.now).isoformat()} for i in range(30)]
        return {"captured_at":now.isoformat(),"items":rows}

    def save(self,path,state):
        path.write_text(json.dumps(state),encoding="utf-8")

    def tick(self,top,now,status,queue):
        return self.coordinator.tick(self.path,top,now,status,queue,
              save=self.save,new_id=lambda:self.ticket)

    def test_baseline_then_five_arrivals_and_verified_outcome(self):
        from unittest.mock import Mock
        queue=Mock(return_value={"state":"QUEUED","request_id":self.ticket})
        self.assertEqual(self.tick(self.top(self.now),self.now,self.idle,queue)["state"],"BASELINE")
        queue.assert_not_called()
        now=self.now+self.delta(minutes=10)
        result=self.tick(self.top(now,5),now,self.idle,queue)
        self.assertEqual(result["reason"],"five_new")
        self.assertEqual(queue.call_count,1)
        self.assertTrue(self.coordinator.note_outcome(self.path,self.ticket,True,save=self.save))
        self.assertEqual(self.coordinator.load_state(self.path)["pending"],[])
        self.assertFalse(self.coordinator.note_outcome(self.path,self.ticket,True,save=self.save))

    def test_lost_claim_response_never_enqueues_a_second_ticket(self):
        from unittest.mock import Mock
        queue=Mock(side_effect=OSError("network"))
        self.tick(self.top(self.now),self.now,self.idle,queue)
        now=self.now+self.delta(hours=1)
        with self.assertRaises(OSError):
            self.tick(self.top(now),now,self.idle,queue)
        with self.assertRaisesRegex(ValueError,"BOL_AUTO_CLAIM_UNCONFIRMED"):
            self.tick(self.top(now),now,self.idle,queue)
        self.assertEqual(queue.call_count,1)
        confirmed={"state":"QUEUED","request_id":self.ticket}
        self.assertEqual(self.tick(self.top(now),now,confirmed,queue)["state"],"WAIT")
        self.assertEqual(self.coordinator.load_state(self.path)["active"]["ticket"],self.ticket)
        self.assertEqual(queue.call_count,1)

    def test_busy_rejection_keeps_count_and_stale_top_cannot_queue(self):
        from unittest.mock import Mock
        queue=Mock(return_value={"state":"BUSY"})
        self.tick(self.top(self.now),self.now,self.idle,queue)
        now=self.now+self.delta(minutes=10)
        self.assertEqual(self.tick(self.top(now,5),now,self.idle,queue)["state"],"BUSY")
        state=self.coordinator.load_state(self.path)
        self.assertIsNone(state["intent"])
        self.assertEqual(len(state["pending"]),5)
        with self.assertRaisesRegex(ValueError,"BOL_TOP_STALE"):
            self.tick(self.top(self.now),self.now+self.delta(hours=1),self.idle,queue)
        self.assertEqual(queue.call_count,1)

    def test_busy_manual_ticket_does_not_start_automatic(self):
        from unittest.mock import Mock
        queue=Mock()
        self.tick(self.top(self.now),self.now,self.idle,queue)
        now=self.now+self.delta(minutes=10)
        self.assertEqual(self.tick(self.top(now,5),now,{"state":"RUNNING","request_id":"manual"},queue)["state"],"WAIT")
        queue.assert_not_called()
        self.assertEqual(len(self.coordinator.load_state(self.path)["pending"]),5)


if __name__ == "__main__":
    unittest.main()


class NewsArrivalTests(unittest.TestCase):
    def test_bol_new_and_updated_rows_get_commit_clock_not_editorial_clock(self):
        from .trend_hourly_runner_v2 import stamp_bol_arrivals
        from datetime import datetime, timezone, timedelta
        at = datetime(2026, 11, 27, 20, 15, tzinfo=timezone.utc)
        first = "2026-11-26T15:00:00Z"
        old = {"id":"old", "verified_at":first, "arrived_at":first, "first_arrived_at":first}
        unchanged = {"id":"same","verified_at":first}
        updated = {**old, "title":"Updated", "verified_at":"2026-11-27T18:00:00Z"}
        new = {"id":"new", "verified_at":"2026-11-27T16:00:00Z"}
        result = stamp_bol_arrivals({"items":[old,unchanged]}, {"items":[updated,unchanged,new]}, committed_at=at)
        a,b,c = result["items"]
        self.assertEqual(a["id"],"old")
        self.assertEqual(a["first_arrived_at"],first)
        self.assertEqual(a["verified_at"],updated["verified_at"])
        self.assertEqual(a["arrived_at"],"2026-11-27T20:15:00Z")
        self.assertEqual(c["arrived_at"],a["arrived_at"])
        self.assertEqual(c["first_arrived_at"],c["arrived_at"])
        self.assertEqual(b,unchanged)
        self.assertEqual(stamp_bol_arrivals(result,result,committed_at=at+timedelta(hours=1)),result)
