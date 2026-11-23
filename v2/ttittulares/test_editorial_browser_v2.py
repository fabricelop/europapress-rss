"""No browser/Windows mutation: deterministic capture and cleanup fault tests."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from .editorial_browser_v2 import (
    ChromeJob, STOP, authenticated_session, capture_reply, confirm_user_turn, listener_process_ids,
    verify_endpoint_owned, read_news_turns, fresh_turn, fresh_home_page, image_fresh_chat_ready,
    owned_chat_target_urls, bol_continuation_marker, wait_fresh_chat_composer,
    BOL_MODERN_COMPOSERS, read_fresh_ui_signals,
)
from .probe_news_chat_response_v2 import PROBE, observe_probe
from .probe_news_existing_chat_v2 import inspect_chat, validated_chat_url
from .news_bol_identity_v2 import bol_identity_proof

EVENT, REVISION, COMMAND = 'ttn2-' + 'a' * 24, 2, 'news-command-1'
USER = json.dumps({'event_id': EVENT, 'revision': REVISION, 'command_id': COMMAND})
ANSWER = 'TTN2_EDITORIAL_BEGIN\n{"complete":"synthetic"}\nTTN2_EDITORIAL_END'


class Clock:
    def __init__(self): self.now = 0
    def __call__(self): return self.now
    def sleep(self, seconds): self.now += seconds


class Page:
    def __init__(self, clock, *, users=None, answers=None, busy=None, url=None):
        self.clock = clock
        self.users = users or (lambda seconds: [USER])
        self.answers = answers or (lambda seconds: [ANSWER])
        self.busy = busy or (lambda seconds: False)
        self.url_at = url or (lambda seconds: 'https://chatgpt.com/c/own-conversation')
    @property
    def url(self): return self.url_at(self.clock())
    def locator(self, selector):
        if selector == STOP:
            return SimpleNamespace(count=lambda: int(self.busy(self.clock())))
        source = self.users if '="user"' in selector or 'data-user-message-bubble' in selector else self.answers
        return SimpleNamespace(all_text_contents=lambda: source(self.clock()))


class TranscriptPage(Page):
    def __init__(self, clock, transcript, **kwargs):
        super().__init__(clock, users=lambda _: [], answers=lambda _: [], **kwargs)
        self.transcript = transcript
    def locator(self, selector):
        if selector == 'body':
            return SimpleNamespace(inner_text=lambda **kw: self.transcript)
        return super().locator(selector)


class BrowserBoundaryTests(unittest.TestCase):
    def test_bol_capture_does_not_require_unbundled_hourly_contract(self):
        # The legacy News installer packages this browser but not BOL's runner.
        source = (Path(__file__).parent / 'editorial_browser_v2.py').read_text(encoding='utf-8')
        self.assertIn('def load_bol_capture_json(payload):', source)
        self.assertNotIn('from .trend_hourly_contract_v2 import load_bol_json', source)

    def test_existing_chat_probe_refuses_arbitrary_navigation(self):
        accepted = 'https://chatgpt.com/g/g-p-project/c/chat-123'
        self.assertEqual(validated_chat_url(accepted + '?model=foo'), accepted)
        for unsafe in ('http://chatgpt.com/c/chat-123',
                       'https://evil.example/c/chat-123',
                       'https://chatgpt.com/share/chat-123',
                       'https://user:pass@chatgpt.com/c/chat-123'):
            with self.subTest(url=unsafe), self.assertRaisesRegex(RuntimeError, 'CHAT_URL_INVALID'):
                validated_chat_url(unsafe)

    def test_existing_chat_probe_returns_only_content_free_dom_evidence(self):
        class DiagnosticPage:
            url = 'https://chatgpt.com/c/owned-chat'
            def locator(self, selector):
                values = {
                    '[data-message-author-role="user"]': ['private original prompt'],
                    '[data-message-author-role="assistant"]': ['TTN2_EDITORIAL_BLOCKED: no news'],
                    '[data-message-author-role="assistant"] .markdown': ['TTN2_EDITORIAL_BLOCKED: no news'],
                }.get(selector, [])
                return SimpleNamespace(
                    count=lambda: len(values),
                    all_text_contents=lambda **kwargs: values,
                    inner_text=lambda **kwargs: 'private original prompt\nTTN2_EDITORIAL_BLOCKED: no news',
                )
        result = inspect_chat(DiagnosticPage())
        self.assertEqual(result['assistant_role_nonempty'], 1)
        self.assertEqual(result['assistant_markdown_nonempty'], 1)
        self.assertEqual(result['extracted_assistant_turns'], 1)
        self.assertNotIn('private', json.dumps(result))
        self.assertNotIn('owned-chat', json.dumps(result))

    def test_short_probe_follows_exact_chat_on_another_owned_tab(self):
        clock = Clock()
        home = Page(clock, url=lambda _: 'https://chatgpt.com/')
        unrelated = Page(clock, users=lambda _: ['Another question'],
                         answers=lambda _: ['TTN2_PROBE_OK'])
        actual = Page(clock, users=lambda _: [PROBE],
                      answers=lambda _: ['TTN2_PROBE_OK'])
        browser = SimpleNamespace(browser=SimpleNamespace(contexts=[
            SimpleNamespace(pages=[home, unrelated, actual])]))
        observed = observe_probe(browser)
        for key, expected in {'submission_confirmed': True, 'assistant_turns': 1,
                              'response_seen': True, 'probe_ok': True,
                              'stop_visible': False, 'owned_pages_seen': 3,
                              'chat_pages_seen': 2, 'probe_user_pages': 1}.items():
            self.assertEqual(observed[key], expected)

    def test_short_probe_accepts_whitespace_and_short_ui_label_in_user_turn(self):
        clock = Clock()
        edited = PROBE.replace(' Noticias ', '\nNoticias ') + '\nEdit'
        page = Page(clock, users=lambda _: [edited], answers=lambda _: ['TTN2_PROBE_OK'])
        browser = SimpleNamespace(browser=SimpleNamespace(contexts=[
            SimpleNamespace(pages=[page])]))
        observed = observe_probe(browser)
        self.assertTrue(observed['submission_confirmed'])
        self.assertTrue(observed['probe_ok'])

    def test_short_probe_reports_reply_without_permanent_chat_route(self):
        clock = Clock()
        page = Page(clock, users=lambda _: [PROBE], answers=lambda _: ['TTN2_PROBE_OK'],
                    url=lambda _: 'https://chatgpt.com/')
        browser = SimpleNamespace(browser=SimpleNamespace(contexts=[
            SimpleNamespace(pages=[page])]))
        observed = observe_probe(browser)
        self.assertFalse(observed['submission_confirmed'])
        self.assertEqual(observed['assistant_pages_seen'], 1)
        self.assertEqual(observed['probe_user_pages'], 1)
        self.assertTrue(observed['probe_reply_without_chat_url'])

    def test_short_probe_does_not_guess_between_two_matching_chats(self):
        clock = Clock()
        first = Page(clock, users=lambda _: [PROBE], answers=lambda _: ['TTN2_PROBE_OK'])
        other = Page(clock, users=lambda _: [PROBE], answers=lambda _: ['TTN2_PROBE_OK'],
                     url=lambda _: 'https://chatgpt.com/c/second-conversation')
        browser = SimpleNamespace(browser=SimpleNamespace(contexts=[
            SimpleNamespace(pages=[first, other])]))
        self.assertFalse(observe_probe(browser)['submission_confirmed'])
        self.assertFalse(observe_probe(browser)['probe_ok'])

    def test_windows_launcher_exit_does_not_reject_owned_child_that_becomes_ready(self):
        from .editorial_browser_v2 import common
        startup = common('chrome_startup_v2')
        process = SimpleNamespace(poll=lambda: 0)
        probes = iter([False, False, True])
        result = startup.wait_for_cdp(process, lambda: next(probes), lambda: {55},
                                      attempts=5, delay=lambda _: None)
        self.assertTrue(result['ready'])
        self.assertTrue(result['launcher_exited'])
        self.assertTrue(result['children_seen'])

    def test_windows_launcher_without_any_owned_browser_reports_actual_exit_code(self):
        from .editorial_browser_v2 import common
        startup = common('chrome_startup_v2')
        with self.assertRaisesRegex(startup.ChromeStartupError, 'exit=42'):
            startup.wait_for_cdp(SimpleNamespace(poll=lambda: 42), lambda: False,
                                 lambda: set(), attempts=8, absent_limit=2, delay=lambda _: None)

    def capture(self, page, clock, heartbeat=lambda: None, timeout=90):
        return capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=heartbeat, timeout=timeout,
            clock=clock, sleep=clock.sleep)

    def confirm(self, page, clock, heartbeat=lambda: None, timeout=90):
        return confirm_user_turn(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=heartbeat, timeout=timeout,
            clock=clock, sleep=clock.sleep)

    def test_reuses_only_empty_home_tab_and_skips_broken_tabs(self):
        def tab(url, count=0):
            return SimpleNamespace(url=url, locator=lambda selector:
                                   SimpleNamespace(count=lambda: count))
        broken = SimpleNamespace(url='https://chatgpt.com/',
                                 locator=lambda selector: 1 / 0)
        old_chat = tab('https://chatgpt.com/c/old')
        occupied_home = tab('https://chatgpt.com/', 1)
        empty_home = tab('https://chatgpt.com/')
        context = SimpleNamespace(pages=[broken, old_chat, occupied_home, empty_home])
        self.assertIs(fresh_home_page(context), empty_home)
        self.assertIsNone(fresh_home_page(SimpleNamespace(pages=[old_chat, occupied_home])))

    def test_image_fresh_tab_accepts_gpt_home_but_never_an_existing_chat(self):
        def tab(url, user_turns=0):
            return SimpleNamespace(url=url, locator=lambda selector:
                                   SimpleNamespace(count=lambda: user_turns))
        self.assertTrue(image_fresh_chat_ready(tab('https://chatgpt.com/')))
        self.assertTrue(image_fresh_chat_ready(tab('https://chatgpt.com/g/g-news-image')))
        self.assertTrue(image_fresh_chat_ready(tab('https://chatgpt.com/?model=custom')))
        self.assertFalse(image_fresh_chat_ready(tab('https://chatgpt.com/c/old-chat')))
        self.assertFalse(image_fresh_chat_ready(tab('https://chatgpt.com/g/g-image/c/old-chat')))
        self.assertFalse(image_fresh_chat_ready(tab('https://chatgpt.com/',1)))
        self.assertFalse(image_fresh_chat_ready(tab('https://evil.test/')))
        self.assertFalse(image_fresh_chat_ready(tab('http://chatgpt.com/')))

    def test_bol_preflight_waits_for_empty_writable_home_in_same_tab(self):
        clock = Clock()
        class FreshPage:
            @property
            def url(self): return 'https://chatgpt.com/' if clock() >= 4 else 'https://chatgpt.com/c/old'
            def locator(self, selector):
                if selector == '[data-message-author-role="user"]':
                    return SimpleNamespace(count=lambda: int(clock() < 4))
                return SimpleNamespace(first=SimpleNamespace(
                    count=lambda: 1, is_visible=lambda: clock() >= 6,
                    is_enabled=lambda: clock() >= 6))
        page = FreshPage()
        composer, reason = wait_fresh_chat_composer(
            page, timeout=15, clock=clock, sleep=clock.sleep)
        self.assertIsNotNone(composer)
        self.assertEqual(reason, 'FRESH_CHAT_VERIFIED')
        self.assertEqual(clock.now, 6)

    def test_bol_modern_composer_is_accepted_only_in_manual_flow(self):
        clock = Clock()
        class ModernPage:
            url = 'https://chatgpt.com/'
            def locator(self, selector):
                if selector == '[data-message-author-role="user"]':
                    return SimpleNamespace(count=lambda: 0)
                return SimpleNamespace(first=SimpleNamespace(
                    count=lambda: int(selector == BOL_MODERN_COMPOSERS[0]),
                    is_visible=lambda: True, is_enabled=lambda: True))
        page = ModernPage()
        editor, result = wait_fresh_chat_composer(
            page, timeout=8, clock=clock, sleep=clock.sleep, modern=True)
        self.assertIsNotNone(editor)
        self.assertEqual(result, 'FRESH_CHAT_VERIFIED')
        self.assertEqual(clock.now, 0)
        clock = Clock()
        editor, result = wait_fresh_chat_composer(
            page, timeout=8, clock=clock, sleep=clock.sleep, modern=False)
        self.assertIsNone(editor)
        self.assertEqual(result, 'COMPOSER_MISSING')

    def test_bol_ui_signals_return_only_allowlisted_booleans(self):
        class DiagnosticPage:
            def evaluate(self, expression):
                self.expression = expression
                return {'modern_editor': True, 'legacy_editor': False,
                        'dom_complete': True, 'app_shell': True,
                        'secret_token': 'NEVER_EXPORT',
                        'current_url': 'https://chatgpt.com/c/private'}
        page = DiagnosticPage()
        result = read_fresh_ui_signals(page)
        self.assertEqual(result, {'modern_editor': True,
                                  'legacy_editor': False,
                                  'dom_complete': True, 'app_shell': True})
        self.assertIn('data-composer-input', page.expression)
        self.assertNotIn('secret_token', str(result))
        self.assertNotIn('chatgpt.com/c/private', str(result))

    def test_bol_preflight_never_accepts_writable_old_conversation(self):
        clock = Clock()
        class UnsafePage:
            url = 'https://chatgpt.com/g/g-news/c/old'
            def locator(self, selector):
                if selector == '[data-message-author-role="user"]':
                    return SimpleNamespace(count=lambda: 1)
                return SimpleNamespace(first=SimpleNamespace(
                    count=lambda: 1, is_visible=lambda: True,
                    is_enabled=lambda: True))
        composer, reason = wait_fresh_chat_composer(
            UnsafePage(), timeout=8, clock=clock, sleep=clock.sleep)
        self.assertIsNone(composer)
        self.assertEqual(reason, 'NONEMPTY_OR_UNSAFE_FRESH_TAB')
        self.assertEqual(clock.now, 8)

    def test_bol_preflight_reports_missing_composer_without_sending(self):
        clock = Clock()
        class BlankPage:
            url = 'https://chatgpt.com/'
            def locator(self, selector):
                if selector == '[data-message-author-role="user"]':
                    return SimpleNamespace(count=lambda: 0)
                return SimpleNamespace(first=SimpleNamespace(
                    count=lambda: 0, is_visible=lambda: False,
                    is_enabled=lambda: False))
        composer, reason = wait_fresh_chat_composer(
            BlankPage(), timeout=8, clock=clock, sleep=clock.sleep)
        self.assertIsNone(composer)
        self.assertEqual(reason, 'COMPOSER_MISSING')

    def test_bol_fresh_send_refuses_chat_that_changed_after_open(self):
        from . import editorial_browser_v2 as mod
        class ChangedPage:
            url = 'https://chatgpt.com/c/old'
        job = object.__new__(ChromeJob)
        job.page = ChangedPage()
        job.composer = SimpleNamespace()
        job.sent = False
        job.browser = None
        job.allow_verified_home = True
        with patch.object(mod, 'owned_chat_target_urls', return_value=set()):
            with self.assertRaisesRegex(RuntimeError, 'NEWS_FRESH_CHAT_CHANGED_NO_SEND'):
                job.send_once('Do not send')
        self.assertEqual(job.fresh_chat_diagnostic, 'NONEMPTY_OR_UNSAFE_AT_SEND')
        self.assertTrue(job.sent)

    def test_visible_assistant_reply_with_role_user_is_captured(self):
        clock = Clock()
        transcript = 'You said:\n' + USER + '\nChatGPT said:\n' + ANSWER
        page = TranscriptPage(clock, transcript)
        page.users = lambda _: [USER]
        self.assertEqual(self.capture(page, clock), (ANSWER, page.url))

    def test_no_role_dom_uses_full_visible_pair_over_truncated_bubble(self):
        """Regression for actual Windows evidence: role=0, labels=1+1."""
        clock = Clock()
        class TruncatedBubblePage(TranscriptPage):
            def locator(self, selector):
                if selector == '[data-user-message-bubble="true"]':
                    return SimpleNamespace(all_text_contents=lambda: ['Show more'])
                return super().locator(selector)
        page = TruncatedBubblePage(clock, 'You said:\n' + USER + '\nChatGPT said:\n' + ANSWER)
        users, answers = read_news_turns(page)
        self.assertEqual(users, [USER])
        self.assertEqual(answers, [ANSWER])
        self.assertEqual(self.capture(page, clock), (ANSWER, page.url))

    def test_no_role_dom_confirms_full_visible_user_while_reply_is_pending(self):
        clock = Clock()
        class TruncatedBubblePage(TranscriptPage):
            def locator(self, selector):
                if selector == '[data-user-message-bubble="true"]':
                    return SimpleNamespace(all_text_contents=lambda: ['Show more'])
                return super().locator(selector)
        page = TruncatedBubblePage(clock, 'You said:\n' + USER +
                                   '\nChatGPT can make mistakes.\nLatest response')
        self.assertEqual(read_news_turns(page), ([USER], []))
        self.assertEqual(self.confirm(page, clock), page.url)
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
            self.capture(page, clock, timeout=12)

    def test_assistant_quote_cannot_forge_single_visible_user_marker(self):
        clock = Clock()
        page = TranscriptPage(clock, 'ChatGPT said:\nYou said:\n' + USER)
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED'):
            self.confirm(page, clock, timeout=12)

    def test_no_role_dom_single_blocked_reply_is_incident_not_ready(self):
        clock = Clock()
        blocked = 'TTN2_EDITORIAL_BLOCKED: El candidato ficticio no tiene dos fuentes.'
        page = TranscriptPage(clock, 'You said:\n' + USER + '\nChatGPT said:\n' + blocked)
        with self.assertRaisesRegex(RuntimeError, 'NEWS_EDITORIAL_BLOCKED_NO_RESEND'):
            self.capture(page, clock)

    def test_no_role_dom_never_chooses_between_two_visible_assistant_labels(self):
        clock = Clock()
        page = TranscriptPage(clock, 'You said:\n' + USER + '\nChatGPT said:\n' +
                              ANSWER + '\nChatGPT said:\nAn unrelated reply')
        self.assertEqual(read_news_turns(page), ([], []))
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
            self.capture(page, clock, timeout=12)

    def test_empty_assistant_role_placeholder_does_not_hide_visible_reply(self):
        clock = Clock()
        page = TranscriptPage(clock, 'You said:\n' + USER + '\nChatGPT said:\n' + ANSWER)
        page.users = lambda _: [USER]
        page.answers = lambda _: ['  ']
        self.assertEqual(self.capture(page, clock), (ANSWER, page.url))

    def test_empty_visible_user_never_binds_unrelated_assistant(self):
        clock = Clock()
        page = TranscriptPage(clock, 'You said:\nChatGPT said:\n' + ANSWER)
        page.users = lambda _: [USER]
        self.assertEqual(read_news_turns(page), ([USER], []))
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
            self.capture(page, clock, timeout=12)

    def test_trends_style_last_matching_visible_pair_ignores_other_ui_markers(self):
        clock = Clock()
        transcript = ('You said:\nA sidebar example\nChatGPT said:\nNot this story.\n'
                      'You said:\n' + USER + '\nChatGPT said:\n' + ANSWER +
                      '\nChatGPT can make mistakes.\nLatest response')
        page = TranscriptPage(clock, transcript)
        page.users = lambda _: [USER]
        users, answers = read_news_turns(page)
        self.assertEqual(users, [USER])
        self.assertEqual(answers, [ANSWER])
        self.assertEqual(self.capture(page, clock), (ANSWER, page.url))

    def test_multiple_unattributed_visible_turns_never_guess_sent_identity(self):
        clock = Clock()
        transcript = ('You said:\n' + USER + '\nChatGPT said:\n' + ANSWER +
                      '\nYou said:\nOther prompt\nChatGPT said:\nOther answer')
        page = TranscriptPage(clock, transcript)
        self.assertEqual(read_news_turns(page), ([], []))
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
            self.capture(page, clock, timeout=12)

    def test_visible_reply_cannot_override_different_role_user(self):
        clock = Clock()
        transcript = 'You said:\n' + USER + '\nChatGPT said:\n' + ANSWER
        page = TranscriptPage(clock, transcript)
        page.users = lambda _: [USER.replace('"revision": 2', '"revision": 3')]
        with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
            self.capture(page, clock, timeout=12)

    def test_completed_markers_while_streaming_wait_for_six_idle_seconds(self):
        clock = Clock()
        page = Page(clock, busy=lambda seconds: seconds < 8)
        self.assertEqual(self.capture(page, clock), (ANSWER, page.url))
        self.assertGreaterEqual(clock.now, 14)

    def test_partial_reply_and_wrong_user_identity_never_capture(self):
        cases = [dict(answers=lambda seconds: ['TTN2_EDITORIAL_BEGIN partial']),
                 dict(users=lambda seconds: [USER.replace('"revision": 2', '"revision": 20')]),
                 dict(users=lambda seconds: [USER, USER]),
                 dict(url=lambda seconds: 'https://chatgpt.com/c/own-conversation/other')]
        for values in cases:
            with self.subTest(values=values):
                clock = Clock()
                with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
                    self.capture(Page(clock, **values), clock, timeout=12)

    def test_idle_partial_reply_fails_only_after_waiting_for_research(self):
        clock = Clock()
        page = Page(clock, answers=lambda _: ['TTN2_EDITORIAL_BEGIN'])
        with self.assertRaisesRegex(RuntimeError, 'NEWS_EDITORIAL_INCOMPLETE_NO_RESEND'):
            self.capture(page, clock, timeout=300)
        self.assertGreaterEqual(clock.now, 240)
        self.assertLess(clock.now, 260)

    def test_idle_partial_reply_can_finish_after_long_research_pause(self):
        clock = Clock()
        page = Page(clock,
            answers=lambda seconds: ['TTN2_EDITORIAL_BEGIN'] if seconds < 180 else [ANSWER])
        observed = []
        actual = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=300,
            clock=clock, sleep=clock.sleep, on_observation=observed.append)
        self.assertEqual(actual, (ANSWER, page.url))
        self.assertGreaterEqual(clock.now, 186)
        self.assertTrue(any(x['has_begin'] and not x['has_end'] for x in observed))
        self.assertTrue(observed[-1]['has_end'])
        self.assertNotIn('answer', observed[-1])

    def test_actively_streaming_reply_can_finish_after_partial_marker(self):
        clock = Clock()
        page = Page(clock,
            answers=lambda seconds: ['TTN2_EDITORIAL_BEGIN'] if seconds < 100 else [ANSWER],
            busy=lambda seconds: seconds < 101)
        self.assertEqual(self.capture(page, clock, timeout=140), (ANSWER, page.url))

    def test_v1_style_complete_editorial_json_captured_without_markers(self):
        clock = Clock()
        answer = json.dumps({
            "event_id": EVENT, "revision": REVISION, "command_id": COMMAND,
            "title": "Una noticia verificada", "factual_summary": "Hecho probado por dos fuentes",
            "explanation": "Contexto editorial", "source_evidence": [], "tweet": {}},
            ensure_ascii=False)
        page = Page(clock, answers=lambda _: [answer])
        self.assertEqual(self.capture(page, clock), (answer, page.url))
        self.assertLess(clock.now, 20)

    def test_manual_bol_captures_only_complete_unframed_json_with_exact_identity(self):
        clock = Clock()
        answer = json.dumps({"event_id": EVENT, "revision": REVISION,
                             "command_id": COMMAND, "articles": []})
        page = Page(clock, answers=lambda _: [answer])
        result = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=90,
            clock=clock, sleep=clock.sleep, allow_verified_home=True)
        self.assertEqual(result, (answer, page.url))
        self.assertLess(clock.now, 20)
        for incomplete in (answer[:-1], answer.replace(COMMAND, "wrong-command")):
            with self.subTest(incomplete=incomplete):
                clock = Clock()
                page = Page(clock, answers=lambda _: [incomplete])
                with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
                    capture_reply(page, event_id=EVENT, revision=REVISION,
                        command_id=COMMAND, heartbeat=lambda: None, timeout=12,
                        clock=clock, sleep=clock.sleep, allow_verified_home=True)

    def test_manual_bol_capture_accepts_complete_json_with_escaped_https_links_only(self):
        reply = json.dumps({
            "event_id": EVENT, "revision": REVISION, "command_id": COMMAND,
            "articles": [{"source_evidence": [
                {"url": "https://www.europapress.es/nacional/noticia.html"}]}]})
        escaped = reply.replace("https://www.europapress.es",
                                r"https\://www\.europapress.es")
        with self.assertRaises(json.JSONDecodeError):
            json.loads(escaped)
        clock = Clock()
        page = Page(clock, answers=lambda _: [escaped])
        result = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=20,
            clock=clock, sleep=clock.sleep, allow_verified_home=True)
        self.assertEqual(result, (escaped, page.url))
        self.assertLess(clock.now, 20)

        # The same capture must still reject wrong identity and unrelated JSON damage.
        for invalid in (escaped.replace(COMMAND, "unrelated-command"),
                        escaped.replace('"articles": [', r'"articles": \[')):
            clock = Clock()
            page = Page(clock, answers=lambda _: [invalid])
            with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
                capture_reply(page, event_id=EVENT, revision=REVISION,
                    command_id=COMMAND, heartbeat=lambda: None, timeout=12,
                    clock=clock, sleep=clock.sleep, allow_verified_home=True)

    def test_manual_bol_keeps_confirmed_chat_identity_when_user_bubble_disappears(self):
        reply = json.dumps({"event_id": EVENT, "revision": REVISION,
                            "command_id": COMMAND, "articles": []})
        clock = Clock()
        page = Page(clock, users=lambda _: [], answers=lambda _: [reply])
        # No confirmation or trusted route means no capture, even for valid JSON.
        with self.assertRaisesRegex(RuntimeError, 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'):
            capture_reply(page, event_id=EVENT, revision=REVISION,
                          command_id=COMMAND, heartbeat=lambda: None,
                          timeout=8, clock=clock, sleep=clock.sleep,
                          allow_verified_home=True)
        clock = Clock()
        page = Page(clock, users=lambda _: [], answers=lambda _: [reply])
        observed = []
        result = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None,
            timeout=20, clock=clock, sleep=clock.sleep,
            allow_verified_home=True, confirmed_chat_url=page.url,
            on_observation=observed.append)
        self.assertEqual(result, (reply, page.url))
        self.assertTrue(observed[-1]['used_confirmed_identity'])
        self.assertTrue(observed[-1]['trusted_route_bound'])

    def test_manual_bol_never_imports_answer_from_different_or_rewritten_user_turn(self):
        reply = json.dumps({"event_id": EVENT, "revision": REVISION,
                            "command_id": COMMAND, "articles": []})
        for other_url, user_turn in [
            ('https://chatgpt.com/c/another-chat', ''),
            ('https://chatgpt.com/c/own-conversation', 'An unrelated user turn'),
            ('https://chatgpt.com/', ''),
        ]:
            with self.subTest(url=other_url, user_turn=user_turn):
                clock = Clock()
                page = Page(clock, users=lambda _: [user_turn] if user_turn else [],
                            answers=lambda _: [reply], url=lambda _: other_url)
                with self.assertRaisesRegex(RuntimeError, 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'):
                    capture_reply(page, event_id=EVENT, revision=REVISION,
                        command_id=COMMAND, heartbeat=lambda: None,
                        timeout=8, clock=clock, sleep=clock.sleep,
                        allow_verified_home=True,
                        confirmed_chat_url='https://chatgpt.com/c/own-conversation')

    def test_manual_bol_capture_recovers_collapsed_turn_after_initial_proof(self):
        clock = Clock()
        reply = json.dumps({"event_id": EVENT, "revision": REVISION,
                            "command_id": COMMAND, "articles": []})
        page = Page(clock, users=lambda seconds: [USER] if seconds < 4 else [],
                    answers=lambda _: [reply])
        result = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None,
            timeout=20, clock=clock, sleep=clock.sleep, allow_verified_home=True)
        self.assertEqual(result, (reply, page.url))

    def test_manual_bol_capture_timeout_refresh_is_read_only_and_exactly_once(self):
        from . import editorial_browser_v2 as mod
        page_url = 'https://chatgpt.com/c/owned-chat'
        reloads = []
        class OwnedPage:
            url = page_url
            def reload(self, **kwargs): reloads.append(kwargs)
        job = object.__new__(ChromeJob)
        job.page = OwnedPage()
        job.allow_verified_home = True
        job.confirmed_chat_url = page_url
        job.timeout = 1800
        reply = json.dumps({"event_id": EVENT, "revision": REVISION,
                            "command_id": COMMAND, "articles": []})
        calls = []
        def capture(*args, **kwargs):
            calls.append(kwargs)
            if len(calls) == 1:
                kwargs['on_observation']({
                    'trusted_route_bound': True, 'stop_visible': False})
                raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND')
            return reply, page_url
        with patch.object(mod, 'capture_reply', side_effect=capture):
            result = job.capture(EVENT, REVISION, COMMAND, lambda: None)
        self.assertEqual(result, (reply, page_url))
        self.assertEqual(len(reloads), 1)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]['confirmed_chat_url'], page_url)
        self.assertTrue(job.capture_refresh_attempted)

    def test_manual_bol_never_refreshes_while_chatgpt_is_generating(self):
        from . import editorial_browser_v2 as mod
        page_url = 'https://chatgpt.com/c/owned-chat'
        class OwnedPage:
            url = page_url
            def reload(self, **kwargs): raise AssertionError('reload forbidden')
        job = object.__new__(ChromeJob)
        job.page = OwnedPage()
        job.allow_verified_home = True
        job.confirmed_chat_url = page_url
        job.timeout = 1800
        def timeout(*args, **kwargs):
            kwargs['on_observation']({
                'trusted_route_bound': True, 'stop_visible': True})
            raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND')
        with patch.object(mod, 'capture_reply', side_effect=timeout):
            with self.assertRaisesRegex(RuntimeError, 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'):
                job.capture(EVENT, REVISION, COMMAND, lambda: None)
        self.assertFalse(job.capture_refresh_attempted)

    def test_bol_roleless_two_turns_capture_complete_second_json(self):
        """Regression: Windows reported 2 users, 0 assistants after BOL continuation."""
        clock = Clock()
        proof = bol_identity_proof(EVENT, REVISION, COMMAND)
        marker = bol_continuation_marker(EVENT, REVISION, COMMAND)
        original = proof + "\n" + USER + " Details of selected trends and evidence."
        followup = marker + "\nTermina la investigación pendiente en ESTA conversación."
        first = json.dumps({"event_id": EVENT, "revision": REVISION,
                            "command_id": COMMAND, "articles": []})
        complete = json.dumps({"event_id": EVENT, "revision": REVISION,
                               "command_id": COMMAND, "articles": []})
        text = ("You said:\n" + original + "\nChatGPT said:\n" + first +
                "\nYou said:\n" + followup +
                "\nChatGPT said:\n" + complete +
                "\nChatGPT can make mistakes.\nLatest response")
        class TwoTurnRoleless(TranscriptPage):
            def locator(self, selector):
                if selector == '[data-user-message-bubble="true"]':
                    return SimpleNamespace(
                        all_text_contents=lambda: [original[:65], followup])
                return super().locator(selector)
        page = TwoTurnRoleless(clock, text)
        users, answers = read_news_turns(page)
        self.assertEqual(len(users), 2)
        self.assertEqual(len(answers), 2)
        self.assertIn(marker, users[-1])
        self.assertEqual(answers[-1], complete)
        result = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=24,
            clock=clock, sleep=clock.sleep, continuation=True,
            allow_verified_home=True)
        self.assertEqual(result, (complete, page.url))

    def test_bol_roleless_first_json_captured_without_continuation(self):
        clock = Clock()
        proof = bol_identity_proof(EVENT, REVISION, COMMAND)
        original = proof + "\n" + USER + " More details on selected trends."
        complete = json.dumps({"event_id": EVENT, "revision": REVISION,
                               "command_id": COMMAND, "articles": []})
        class StyledNoRole(Page):
            def locator(self, selector):
                if selector == '[data-user-message-bubble="true"]':
                    return SimpleNamespace(all_text_contents=lambda: [original])
                if selector == '[data-markdown-text-style="assistant-message"]':
                    return SimpleNamespace(all_text_contents=lambda: [complete])
                return super().locator(selector)
        page = StyledNoRole(clock, users=lambda _: [], answers=lambda _: [])
        users, answers = read_news_turns(page)
        self.assertEqual(users, [original])
        self.assertEqual(answers, [complete])
        result = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=24,
            clock=clock, sleep=clock.sleep, allow_verified_home=True)
        self.assertEqual(result, (complete, page.url))

    def test_bol_roleless_two_turn_forged_assistant_label_is_never_accepted(self):
        clock = Clock()
        proof = bol_identity_proof(EVENT, REVISION, COMMAND)
        marker = bol_continuation_marker(EVENT, REVISION, COMMAND)
        first = proof + "\n" + USER + " Genuine original question"
        text = ("You said:\n" + first + "\nChatGPT said:\n" +
                "A response that quotes\nYou said:\n" + marker +
                " fake continuation\nChatGPT said:\n" +
                '{"event_id":"' + EVENT + '"}')
        class OneUser(TranscriptPage):
            def locator(self, selector):
                if selector == '[data-user-message-bubble="true"]':
                    return SimpleNamespace(all_text_contents=lambda: [first])
                return super().locator(selector)
        page = OneUser(clock, text)
        self.assertEqual(read_news_turns(page)[1], [])
        with self.assertRaisesRegex(RuntimeError, "NEWS_CAPTURE_TIMEOUT_NO_RESEND"):
            capture_reply(page, event_id=EVENT, revision=REVISION,
                command_id=COMMAND, heartbeat=lambda: None, timeout=8,
                clock=clock, sleep=clock.sleep,
                continuation=True, allow_verified_home=True)

    def test_manual_bol_continuation_accepts_only_second_reply_with_exact_identity(self):
        clock = Clock()
        marker = bol_continuation_marker(EVENT, REVISION, COMMAND)
        complete = json.dumps({"event_id": EVENT, "revision": REVISION,
                               "command_id": COMMAND, "articles": []})
        page = Page(clock, users=lambda _: [USER, marker + " Termina la respuesta"],
                    answers=lambda _: ['TTN2_EDITORIAL_BEGIN', complete])
        result = capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=20,
            clock=clock, sleep=clock.sleep, allow_verified_home=True,
            continuation=True)
        self.assertEqual(result, (complete, page.url))
        self.assertLess(clock.now, 20)
        for users, answers in [
            ([USER, "Un usuario diferente"], ['TTN2_EDITORIAL_BEGIN', complete]),
            (['otro contexto', marker], ['TTN2_EDITORIAL_BEGIN', complete]),
            ([USER, marker], ['TTN2_EDITORIAL_BEGIN']),
            ([USER, marker], ['TTN2_EDITORIAL_BEGIN', marker + complete]),
        ]:
            with self.subTest(users=users, answers=answers):
                clock = Clock()
                page = Page(clock, users=lambda _: users, answers=lambda _: answers)
                with self.assertRaisesRegex(RuntimeError, 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'):
                    capture_reply(page, event_id=EVENT, revision=REVISION,
                        command_id=COMMAND, heartbeat=lambda: None, timeout=8,
                        clock=clock, sleep=clock.sleep, allow_verified_home=True,
                        continuation=True)

    def test_manual_bol_recovers_idle_incomplete_reply_only_once_in_same_chat(self):
        from . import editorial_browser_v2 as mod
        filled, pressed, hidden = [], [], []
        composer = SimpleNamespace(
            count=lambda: 1, is_visible=lambda: True,
            is_enabled=lambda: True, fill=filled.append, press=pressed.append)
        class RecoveryPage:
            url = 'https://chatgpt.com/c/owned-chat'
            def locator(self, selector):
                if selector == STOP:
                    return SimpleNamespace(count=lambda: 0)
                return SimpleNamespace(first=composer)
            def bring_to_front(self): pass
        job = object.__new__(ChromeJob)
        job.page = RecoveryPage()
        job.allow_verified_home = True
        job.timeout = 1800
        job.hider = SimpleNamespace(ensure_hidden=lambda: hidden.append(True))
        complete = json.dumps({"event_id": EVENT, "revision": REVISION,
                               "command_id": COMMAND, "articles": []})
        with patch.object(mod, 'read_news_turns', return_value=([USER], ['TTN2_EDITORIAL_BEGIN'])), \
             patch.object(mod, 'capture_reply', side_effect=[
                 RuntimeError('NEWS_EDITORIAL_INCOMPLETE_NO_RESEND'),
                 (complete, job.page.url)]) as capture:
            result = job.capture(EVENT, REVISION, COMMAND, lambda: None)
        self.assertEqual(result, (complete, job.page.url))
        self.assertTrue(job.continuation_attempted)
        self.assertTrue(job.continuation_sent)
        self.assertEqual(pressed, ['Enter'])
        self.assertEqual(len(filled), 1)
        self.assertEqual(hidden, [True])
        self.assertIn(bol_continuation_marker(EVENT, REVISION, COMMAND), filled[0])
        self.assertIn('"event_id":', filled[0])
        self.assertNotIn('CONTEXTO JSON:', filled[0])
        self.assertEqual(capture.call_count, 2)
        self.assertTrue(capture.call_args_list[-1].kwargs['continuation'])

    def test_manual_bol_never_continues_an_unverified_original_chat(self):
        from . import editorial_browser_v2 as mod
        job = object.__new__(ChromeJob)
        job.page = SimpleNamespace(url='https://chatgpt.com/c/owned-chat')
        job.allow_verified_home = True
        job.timeout = 1800
        with patch.object(mod, 'read_news_turns',
                          return_value=(['Another unrelated message'],
                                        ['TTN2_EDITORIAL_BEGIN'])), \
             patch.object(mod, 'capture_reply',
                          side_effect=RuntimeError('NEWS_EDITORIAL_INCOMPLETE_NO_RESEND')):
            with self.assertRaisesRegex(RuntimeError, 'NEWS_CONTINUATION_UNSAFE_NO_RESEND'):
                job.capture(EVENT, REVISION, COMMAND, lambda: None)
        self.assertTrue(job.continuation_attempted)
        self.assertFalse(job.continuation_sent)

    def test_transient_auth_check_failure_is_not_reported_as_expired_login(self):
        page = SimpleNamespace(evaluate=lambda _: None)
        with self.assertRaisesRegex(RuntimeError, 'NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE'):
            authenticated_session(page)
        self.assertFalse(authenticated_session(SimpleNamespace(evaluate=lambda _: False)))
        self.assertTrue(authenticated_session(SimpleNamespace(evaluate=lambda _: True)))

    def test_heartbeat_is_ticked_during_slow_response(self):
        clock, beats = Clock(), []
        page = Page(clock, busy=lambda seconds: seconds < 100)
        self.capture(page, clock, heartbeat=lambda: beats.append(clock()), timeout=140)
        self.assertGreaterEqual(len(beats), 2)
        self.assertTrue(all(45 <= b-a <= 47 for a, b in zip([0] + beats, beats)))

    def test_heartbeat_failure_aborts_capture_without_retry(self):
        clock = Clock()
        def failed(): raise RuntimeError('LEASE_FENCED')
        with self.assertRaisesRegex(RuntimeError, 'LEASE_FENCED'):
            self.capture(Page(clock, busy=lambda seconds: True), clock, heartbeat=failed)
        self.assertLess(clock.now, 90)

    def test_explicit_blocked_result_is_a_stable_incident_without_long_timeout(self):
        clock = Clock()
        page = Page(clock, answers=lambda seconds: ['TTN2_EDITORIAL_BLOCKED: no se confirma el hecho'])
        with self.assertRaisesRegex(RuntimeError, 'EDITORIAL_BLOCKED_NO_RESEND'):
            self.capture(page, clock)
        self.assertEqual(clock.now, 6)

    def test_authentication_check_returns_only_true_boolean_and_no_session_data(self):
        expressions = []
        page = SimpleNamespace(evaluate=lambda expression: expressions.append(expression) or True)
        self.assertTrue(authenticated_session(page))
        self.assertIn("fetch('/api/auth/session'", expressions[0])
        self.assertIn('Boolean(session && session.user && session.user.id)', expressions[0])
        for value in [False, {}, {'user': {'id': 'not-a-boolean'}}, 'true', 1]:
            with self.subTest(value=value):
                self.assertFalse(authenticated_session(SimpleNamespace(evaluate=lambda expression: value)))
        with self.assertRaisesRegex(RuntimeError, 'AUTH_CHECK_UNAVAILABLE'):
            authenticated_session(SimpleNamespace(evaluate=lambda expression: None))
        def unavailable(expression): raise RuntimeError('private details must not escape')
        with self.assertRaisesRegex(RuntimeError, 'AUTH_CHECK_UNAVAILABLE'):
            authenticated_session(SimpleNamespace(evaluate=unavailable))

    def test_confirmation_requires_exact_visible_user_turn_and_chat_url(self):
        clock = Clock()
        page = Page(clock, users=lambda seconds: [USER] if seconds >= 6 else [],
                    url=lambda seconds: 'https://chatgpt.com/c/own-conversation' if seconds >= 8 else 'https://chatgpt.com/')
        self.assertEqual(self.confirm(page, clock), 'https://chatgpt.com/c/own-conversation')
        self.assertEqual(clock.now, 8)

    def test_bol_verifies_visible_user_turn_before_chat_url_like_trends(self):
        clock = Clock()
        home = Page(clock, url=lambda _: 'https://chatgpt.com/',
                    users=lambda _: ['An older prompt', bol_identity_proof(EVENT, REVISION, COMMAND)])
        # Legacy News still requires the permanent conversation route.
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            self.confirm(home, clock, timeout=6)
        clock = Clock()
        home = Page(clock, url=lambda _: 'https://chatgpt.com/',
                    users=lambda _: ['An older prompt', bol_identity_proof(EVENT, REVISION, COMMAND)])
        self.assertEqual(confirm_user_turn(home, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=6,
            clock=clock, sleep=clock.sleep, allow_verified_home=True), home.url)
        self.assertEqual(capture_reply(home, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, timeout=20,
            clock=clock, sleep=clock.sleep, allow_verified_home=True), (ANSWER, home.url))

    def test_bol_home_capture_needs_proven_user_and_never_accepts_external_url(self):
        for url in ('https://chatgpt.com/share/old', 'http://chatgpt.com/',
                    'https://different.example/', 'https://chatgpt.com/c/old/other'):
            with self.subTest(url=url):
                clock = Clock()
                page = Page(clock, url=lambda _: url)
                with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
                    confirm_user_turn(page, event_id=EVENT, revision=REVISION,
                        command_id=COMMAND, heartbeat=lambda: None, timeout=6,
                        clock=clock, sleep=clock.sleep, allow_verified_home=True)
                with self.assertRaisesRegex(RuntimeError, 'CAPTURE_TIMEOUT_NO_RESEND'):
                    capture_reply(page, event_id=EVENT, revision=REVISION,
                        command_id=COMMAND, heartbeat=lambda: None, timeout=8,
                        clock=clock, sleep=clock.sleep, allow_verified_home=True)
        clock = Clock()
        unrelated = Page(clock, users=lambda _: ['A different prompt'],
                         answers=lambda _: [bol_identity_proof(EVENT, REVISION, COMMAND)],
                         url=lambda _: 'https://chatgpt.com/')
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            confirm_user_turn(unrelated, event_id=EVENT, revision=REVISION,
                command_id=COMMAND, heartbeat=lambda: None, timeout=6,
                clock=clock, sleep=clock.sleep, allow_verified_home=True)

    def test_bol_nonpermanent_route_only_allowed_on_original_sent_tab(self):
        clock = Clock()
        home = Page(clock, url=lambda _: 'https://chatgpt.com/',
                    users=lambda _: ['Not the sent turn'])
        other_home = Page(clock, url=lambda _: 'https://chatgpt.com/',
                          users=lambda _: [USER])
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            confirm_user_turn(home, event_id=EVENT, revision=REVISION,
                command_id=COMMAND, heartbeat=lambda: None, timeout=6,
                clock=clock, sleep=clock.sleep, pages=lambda: [other_home],
                allow_verified_home=True)

    def test_two_owned_tabs_with_same_chat_url_and_identity_are_ambiguous(self):
        clock = Clock()
        a, b = Page(clock), Page(clock)
        with self.assertRaisesRegex(RuntimeError, 'NEWS_MULTIPLE_MATCHING_CHATS_NO_RESEND'):
            confirm_user_turn(a, event_id=EVENT, revision=REVISION,
                command_id=COMMAND, heartbeat=lambda: None, timeout=6,
                clock=clock, sleep=clock.sleep, pages=lambda: [b])

    def test_extra_older_role_turn_can_precede_unique_latest_exact_bol_identity(self):
        clock = Clock()
        page = Page(clock, users=lambda _: ['An older nonmatching user turn', USER])
        self.assertEqual(self.confirm(page, clock), page.url)
        self.assertEqual(self.capture(page, clock), (ANSWER, page.url))
        for users in ([USER, 'A later unrelated user turn'], [USER, USER],
                      ['Another command', 'Still not our command']):
            clock = Clock()
            with self.subTest(users=users), self.assertRaisesRegex(
                    RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
                self.confirm(Page(clock, users=lambda _: users), clock, timeout=6)

    def test_collapsed_bol_identity_proof_is_exact_and_only_latest_user_turn(self):
        # The actual Windows incident had two visible user turns, but none
        # contained the entire long JSON ID in the rendered bubble.
        proof = bol_identity_proof(EVENT, REVISION, COMMAND)
        clock = Clock()
        partial = proof + "\nShow more"
        self.assertEqual(self.confirm(Page(clock, users=lambda _: ["Old message", partial]),
                                      clock), 'https://chatgpt.com/c/own-conversation')
        self.assertFalse(fresh_turn([proof], EVENT, REVISION, "different-command"))
        self.assertFalse(fresh_turn([proof], EVENT, REVISION + 1, COMMAND))
        self.assertFalse(fresh_turn([proof, "Later unrelated message"], EVENT, REVISION, COMMAND))
        self.assertFalse(fresh_turn([proof, proof], EVENT, REVISION, COMMAND))
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            self.confirm(Page(Clock(), users=lambda _: ["Unrelated user message"],
                              answers=lambda _: [proof]), Clock(), timeout=6)

    def test_bol_recovers_exact_proof_from_visible_last_user_if_role_is_clipped(self):
        clock = Clock()
        proof = bol_identity_proof(EVENT, REVISION, COMMAND)
        transcript = ('You said:\nA previous unrelated request\n'
                      'ChatGPT said:\nA previous unrelated answer\n'
                      'You said:\n' + proof + '\n' + USER + '\n'
                      'ChatGPT said:\n' + ANSWER)
        page = TranscriptPage(clock, transcript)
        page.users = lambda _: ['A previous unrelated request', 'TTN2_BOL_PROOF\nShow more']
        page.answers = lambda _: ['A previous unrelated answer', ANSWER]
        self.assertEqual(confirm_user_turn(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, clock=clock,
            sleep=clock.sleep, allow_verified_home=True), page.url)
        self.assertEqual(capture_reply(page, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, clock=clock,
            sleep=clock.sleep, allow_verified_home=True), (ANSWER, page.url))
        # Legacy News may not opt into this alternate visible-user proof.
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            confirm_user_turn(page, event_id=EVENT, revision=REVISION,
                command_id=COMMAND, heartbeat=lambda: None, clock=clock,
                sleep=clock.sleep, timeout=6)

    def test_bol_visible_fallback_rejects_echo_later_turn_and_unrelated_role(self):
        proof = bol_identity_proof(EVENT, REVISION, COMMAND)
        cases = [
            dict(transcript='You said:\nOther message\nChatGPT said:\n' +
                 'You said:\n' + proof + '\n' + USER,
                 users=['Other message', 'TTN2_BOL_PROOF'],
                 answers=['You said:\n' + proof + '\n' + USER]),
            dict(transcript='You said:\n' + proof + '\n' + USER +
                 '\nChatGPT said:\n' + ANSWER + '\nYou said:\nLater unrelated user',
                 users=['TTN2_BOL_PROOF', 'Later unrelated user'], answers=[ANSWER]),
            dict(transcript='You said:\n' + proof + '\n' + USER +
                 '\nChatGPT said:\n' + ANSWER,
                 users=['Earlier message', 'Different later user'], answers=[ANSWER]),
            dict(transcript='You said:\n' + proof + '\n' + USER +
                 '\nChatGPT said:\n' + ANSWER,
                 users=['Earlier', 'Another', 'TTN2_BOL_PROOF'], answers=[ANSWER]),
            dict(transcript='You said:\n' + proof + '\n' + proof + '\n' + USER +
                 '\nChatGPT said:\n' + ANSWER,
                 users=['Earlier message', 'TTN2_BOL_PROOF'], answers=[ANSWER]),
        ]
        for case in cases:
            with self.subTest(case=case):
                clock = Clock()
                page = TranscriptPage(clock, case['transcript'])
                page.users = lambda _, values=case['users']: values
                page.answers = lambda _, values=case['answers']: values
                with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
                    confirm_user_turn(page, event_id=EVENT, revision=REVISION,
                        command_id=COMMAND, heartbeat=lambda: None, clock=clock,
                        sleep=clock.sleep, timeout=6, allow_verified_home=True)

    def test_discover_new_owned_cdp_chat_target_without_reopening_old_conversation(self):
        clock = Clock()
        previous = 'https://chatgpt.com/c/previous-existing'
        discovered = 'https://chatgpt.com/c/new-owned-conversation'
        opened, detached = [], []
        class CDP:
            def send(self, command):
                if command != 'Target.getTargets':
                    raise AssertionError('Only read-only target discovery is allowed')
                return {'targetInfos': [
                    {'type': 'page', 'url': previous},
                    {'type': 'page', 'url': discovered + '?model=auto'},
                    {'type': 'service_worker', 'url': 'https://chatgpt.com/c/worker'}]}
            def detach(self): detached.append(True)
        class Probe(Page):
            def __init__(self):
                super().__init__(clock, users=lambda _: [USER],
                                 url=lambda _: self.visited if hasattr(self, 'visited') else 'about:blank')
            def goto(self, url, **kwargs):
                self.visited = url
                opened.append(url)
        initial = Page(clock, users=lambda _: [], url=lambda _: 'https://chatgpt.com/')
        old = Page(clock, users=lambda _: ['Old unrelated prompt'],
                   url=lambda _: previous)
        context = SimpleNamespace(pages=[initial, old], new_page=Probe)
        chrome = SimpleNamespace(contexts=[context], new_browser_cdp_session=CDP)
        self.assertEqual(owned_chat_target_urls(chrome), {previous, discovered})
        job = object.__new__(ChromeJob)
        job.page, job.browser = initial, chrome
        job.baseline_chat_urls, job.chat_probe_pages = {previous}, {}
        job.recovery_diagnostic = None
        self.assertEqual(job.confirm_submission(EVENT, REVISION, COMMAND), discovered)
        self.assertEqual(opened, [discovered])
        self.assertGreater(len(detached), 0)
        self.assertTrue(any(row['exact_identity'] for row in job.recovery_diagnostic['targets']))

    def test_failed_cdp_baseline_never_reinterprets_existing_chat_as_new(self):
        class UnavailableCDP:
            def send(self, command): raise RuntimeError('inspection blocked')
            def detach(self): pass
        browser = SimpleNamespace(new_browser_cdp_session=UnavailableCDP)
        self.assertIsNone(owned_chat_target_urls(browser))
        # A missing pre-send snapshot is unknown, not evidence that the
        # browser had zero existing conversations.
        self.assertIsNotNone(owned_chat_target_urls(SimpleNamespace(
            new_browser_cdp_session=lambda: SimpleNamespace(
                send=lambda _: {'targetInfos': []}, detach=lambda: None))))

    def test_custom_gpt_conversation_is_accepted_only_with_exact_user_identity(self):
        url = 'https://chatgpt.com/g/g-p-news-v2/c/12345678-1234-1234-1234-123456789012'
        clock = Clock()
        page = Page(clock, url=lambda _: url)
        self.assertEqual(self.confirm(page, clock), url)
        self.assertEqual(self.capture(page, clock), (ANSWER, url))
        clock = Clock()
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            self.confirm(Page(clock, url=lambda _: url, users=lambda _: [USER.replace(COMMAND, 'other-command')]),
                         clock, timeout=6)

    def test_user_bubble_without_role_confirms_but_assistant_echo_never_does(self):
        class BubblePage(Page):
            def __init__(self, clock, *, bubbles):
                super().__init__(clock, users=lambda _: [], answers=lambda _: [USER])
                self.bubbles = bubbles
            def locator(self, selector):
                if selector == '[data-user-message-bubble="true"]':
                    return SimpleNamespace(all_text_contents=lambda: self.bubbles)
                if selector == 'body':
                    return SimpleNamespace(inner_text=lambda **kw: 'ChatGPT said:\n' + USER)
                return super().locator(selector)
        clock = Clock()
        self.assertEqual(self.confirm(BubblePage(clock, bubbles=[USER]), clock),
                         'https://chatgpt.com/c/own-conversation')
        clock = Clock()
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            self.confirm(BubblePage(clock, bubbles=[]), clock, timeout=6)

    def test_unconfirmed_enter_times_out_and_ticks_heartbeat(self):
        clock, beats = Clock(), []
        with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED_NO_RESEND'):
            self.confirm(Page(clock, users=lambda seconds: []), clock,
                         heartbeat=lambda: beats.append(clock()), timeout=60)
        self.assertEqual(len(beats), 1)

    def test_endpoint_owner_must_be_an_exact_owned_profile_process(self):
        self.assertTrue(verify_endpoint_owned(19642, Path('own'), find_pids=lambda p: {9}, listeners=lambda port: {9}))
        for own, listening in [({9}, {10}), ({9}, {9, 10}), (set(), {9}), ({9}, set())]:
            with self.subTest(own=own, listening=listening), self.assertRaisesRegex(RuntimeError, 'ENDPOINT_NOT_OWNED'):
                verify_endpoint_owned(19642, Path('own'), find_pids=lambda p: own, listeners=lambda port: listening)

    def test_listener_inspection_is_bounded_read_only_and_rejects_unsafe_values(self):
        calls = []
        def runner(args, **kwargs):
            calls.append((args, kwargs))
            return SimpleNamespace(returncode=0, stdout='[9]')
        self.assertEqual(listener_process_ids(19642, runner=runner), {9})
        self.assertEqual(calls[0][1]['timeout'], 20)
        self.assertIn('Get-NetTCPConnection', calls[0][0][-1])
        self.assertNotIn('Stop-Process', calls[0][0][-1])
        for port in [9223, 9234, True, '19642; Stop-Process', 0]:
            with self.subTest(port=port), self.assertRaisesRegex(RuntimeError, 'PORT_INVALID'):
                listener_process_ids(port, runner=runner)
        for data in ['{"PID":9}', '[true]', 'not-json']:
            with self.subTest(data=data), self.assertRaisesRegex(RuntimeError, 'OWNER_INSPECTION_FAILED'):
                listener_process_ids(19642, runner=lambda *args, **kw: SimpleNamespace(returncode=0, stdout=data))

    def bare(self, profile, calls, *, pw_fail=False, hider_fail=False, process=None, profile_owned=True):
        browser = object.__new__(ChromeJob)
        browser.profile = profile
        browser.port = 19642
        browser.profile_owned = profile_owned
        browser.cleanup_verified = False
        browser.find = lambda path: {9}
        def cdp_send(command): calls.append(command)
        browser.browser = SimpleNamespace(new_browser_cdp_session=lambda: SimpleNamespace(send=cdp_send),
                                           close=lambda: calls.append('browser_close'))
        def stop_pw():
            calls.append('pw_stop')
            if pw_fail: raise RuntimeError('driver fault')
        def stop_hider():
            calls.append('hider_stop')
            if hider_fail: raise RuntimeError('hider fault')
        browser.pw, browser.hider = SimpleNamespace(stop=stop_pw), SimpleNamespace(stop=stop_hider)
        browser.process = process or SimpleNamespace(wait=lambda timeout: calls.append('process_wait'))
        return browser

    def test_driver_or_hider_failure_does_not_skip_owned_process_cleanup(self):
        for fault in ('pw_fail', 'hider_fail'):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as tmp:
                profile = Path(tmp) / 'owned'; profile.mkdir()
                calls = []
                browser = self.bare(profile, calls, **{fault: True})
                def cleanup(find): calls.append('exact_cleanup'); return {'closed': True}
                with patch('v2.ttittulares.editorial_browser_v2.verify_endpoint_owned', return_value=True), \
                     patch('v2.ttittulares.editorial_browser_v2.common', return_value=SimpleNamespace(cleanup_v2_profile=cleanup)):
                    with self.assertRaisesRegex(RuntimeError, 'RESOURCE_CLOSE_FAILED'):
                        browser.close()
                self.assertIn('exact_cleanup', calls)
                self.assertTrue(browser.cleanup_verified)
                self.assertFalse(profile.exists())

    def test_replaced_endpoint_is_never_sent_browser_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            profile = Path(tmp) / 'own'; profile.mkdir()
            browser = self.bare(profile, calls)
            def cleanup(find): calls.append('exact_cleanup'); return {'closed': True}
            with patch('v2.ttittulares.editorial_browser_v2.verify_endpoint_owned', side_effect=RuntimeError('foreign endpoint')), \
                 patch('v2.ttittulares.editorial_browser_v2.common', return_value=SimpleNamespace(cleanup_v2_profile=cleanup)):
                browser.close()
            self.assertNotIn('Browser.close', calls)
            self.assertNotIn('browser_close', calls)
            self.assertIn('exact_cleanup', calls)

    def test_cleanup_failure_preserves_profile_credentials_for_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            profile = Path(tmp) / 'own'; profile.mkdir()
            browser = self.bare(profile, calls)
            with patch('v2.ttittulares.editorial_browser_v2.verify_endpoint_owned', return_value=True), \
                 patch('v2.ttittulares.editorial_browser_v2.common', return_value=SimpleNamespace(cleanup_v2_profile=lambda find: {'closed': False})):
                with self.assertRaisesRegex(RuntimeError, 'CLEANUP_UNVERIFIED'):
                    browser.close()
            self.assertTrue(profile.exists())

    def test_transient_exact_profile_inspection_failure_gets_one_safe_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'own'; profile.mkdir()
            calls = []
            browser = self.bare(profile, calls)
            attempts = []
            def cleanup(find):
                attempts.append('inspect_exact_profile')
                if len(attempts) == 1:
                    raise RuntimeError('NEWS_CHROME_PROCESS_INSPECTION_UNAVAILABLE')
                return {'closed': True, 'remaining': []}
            with patch('v2.ttittulares.editorial_browser_v2.verify_endpoint_owned',
                       return_value=True), \
                 patch('v2.ttittulares.editorial_browser_v2.common',
                       return_value=SimpleNamespace(cleanup_v2_profile=cleanup)), \
                 patch('v2.ttittulares.editorial_browser_v2.time.sleep', lambda _: None):
                browser.close()
            self.assertEqual(len(attempts), 2)
            self.assertTrue(browser.cleanup_verified)
            self.assertEqual(browser.cleanup_diagnostic,
                             {'attempts': 2, 'verified': True, 'remaining_count': 0})
            self.assertFalse(profile.exists())

    def test_persistent_inspection_failure_never_claims_cleanup_or_removes_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'own'; profile.mkdir()
            browser = self.bare(profile, [])
            attempts = []
            def cleanup(find):
                attempts.append(1)
                raise RuntimeError('NEWS_CHROME_PROCESS_INSPECTION_UNAVAILABLE')
            with patch('v2.ttittulares.editorial_browser_v2.verify_endpoint_owned',
                       return_value=False), \
                 patch('v2.ttittulares.editorial_browser_v2.common',
                       return_value=SimpleNamespace(cleanup_v2_profile=cleanup)), \
                 patch('v2.ttittulares.editorial_browser_v2.time.sleep', lambda _: None):
                with self.assertRaisesRegex(RuntimeError, 'NEWS_OWN_CHROME_CLEANUP_UNVERIFIED'):
                    browser.close()
            self.assertEqual(len(attempts), 2)
            self.assertFalse(browser.cleanup_verified)
            self.assertEqual(browser.cleanup_diagnostic['inspection_error'],
                             'NEWS_CHROME_PROCESS_INSPECTION_UNAVAILABLE')
            self.assertTrue(profile.exists())

    def test_rejected_existing_profile_is_never_deleted_by_close(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'preexisting'; profile.mkdir()
            browser = self.bare(profile, [], profile_owned=False)
            browser.process = browser.browser = browser.pw = browser.hider = None
            browser.close()
            self.assertTrue(profile.exists())


    def test_localized_user_transcript_confirms_exact_identity_when_role_dom_is_absent(self):
        for user_label, assistant_label in [('You said:', 'ChatGPT said:'),
                                             ('Tú dijiste:', 'ChatGPT dijo:'),
                                             ('Has dicho:', 'ChatGPT respondió:')]:
            clock = Clock()
            page = TranscriptPage(clock, '\n' + user_label + '\n' + USER + '\n' +
                                  assistant_label + '\n' + ANSWER)
            self.assertEqual(self.confirm(page, clock), page.url)
            self.assertEqual(self.capture(page, clock), (ANSWER, page.url))

    def test_assistant_echo_or_multiple_user_turns_cannot_confirm_fallback(self):
        for body in ['ChatGPT said:\n' + USER,
                     '\nYou said:\n' + USER + '\nYou said:\n' + USER + '\nChatGPT said:\n' + ANSWER,
                     '\nYou said:\nwrong command\nChatGPT said:\n' + USER]:
            clock = Clock()
            with self.assertRaisesRegex(RuntimeError, 'SUBMISSION_UNCONFIRMED'):
                self.confirm(TranscriptPage(clock, body), clock, timeout=6)

    def test_confirmation_can_select_another_owned_page_without_sending(self):
        clock, selected, observed = Clock(), [], []
        original = Page(clock, users=lambda _: [], url=lambda _: 'https://chatgpt.com/')
        target = Page(clock)
        url = confirm_user_turn(original, event_id=EVENT, revision=REVISION,
            command_id=COMMAND, heartbeat=lambda: None, clock=clock, sleep=clock.sleep,
            pages=lambda: [original, target], on_match=selected.append, on_observation=observed.append)
        self.assertEqual(url, target.url)
        self.assertEqual(selected, [target])
        self.assertTrue(any(row.get('exact_identity') for row in observed[-1]['targets']))

    def test_two_distinct_matching_conversations_are_quarantined(self):
        clock = Clock()
        one = Page(clock, url=lambda _: 'https://chatgpt.com/c/one')
        two = Page(clock, url=lambda _: 'https://chatgpt.com/c/two')
        with self.assertRaisesRegex(RuntimeError, 'MULTIPLE_MATCHING_CHATS'):
            confirm_user_turn(one, event_id=EVENT, revision=REVISION,
                command_id=COMMAND, heartbeat=lambda: None, clock=clock, sleep=clock.sleep,
                pages=lambda: [two])

    def test_ambiguous_submission_discards_owned_profile_after_verified_shutdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'own'; profile.mkdir()
            (profile / 'private-evidence').write_text('local only', encoding='utf-8')
            calls = []
            browser = self.bare(profile, calls)
            with patch('v2.ttittulares.editorial_browser_v2.verify_endpoint_owned', return_value=True), \
                 patch('v2.ttittulares.editorial_browser_v2.common', return_value=SimpleNamespace(
                     cleanup_v2_profile=lambda find: {'closed': True})):
                browser.close()
            self.assertTrue(browser.cleanup_verified)
            self.assertFalse(profile.exists())
            self.assertIn('process_wait', calls)



if __name__ == '__main__': unittest.main()
