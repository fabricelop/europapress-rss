"""One owned Chrome process/profile and one fresh ChatGPT conversation per news job.

No API billing, no shared CDP, no persistent browser. Importing opens nothing.
Private profile/journal data never goes to GitHub. Windows runtime only.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import re
import shutil
import socket
import subprocess
import time
from urllib.request import urlopen

from .news_process_inspection_v2 import chrome_profile_pids, listener_pids as news_listener_pids
from .news_bol_identity_v2 import bol_identity_proof

COMPOSERS = ('#prompt-textarea', '[data-testid="prompt-textarea"]',
             '[contenteditable="true"][role="textbox"]')
# BOL-only, narrowly scoped alternatives observed in newer ChatGPT UIs.
# Do not use a page-wide generic contenteditable selector: it could target a
# search bar, an old draft or another widget. No send is allowed without a
# verified fresh URL, zero prior user turns and a uniquely usable editor.
BOL_MODERN_COMPOSERS = (
    '[data-composer-input] [contenteditable="true"]',
    '[data-composer-input][contenteditable="true"]',
    'textarea[name="prompt-textarea"]',
    'textarea#mobile-composer-prompt',
)
STOP = '[data-testid="stop-button"],button[aria-label*="Stop"],button[aria-label*="Detener"]'
# The same account can open a fresh conversation under a custom GPT route.
# Its identity still has to be proven from exactly one USER turn below.
CHAT = re.compile(r'https://chatgpt\.com/(?:c/[A-Za-z0-9-]+|g/[A-Za-z0-9_-]+/c/[A-Za-z0-9-]+)/?\Z')
AUTHENTICATED_SESSION = '''async () => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    try {
        const response = await fetch('/api/auth/session', {
            credentials: 'include', signal: controller.signal, cache: 'no-store'
        });
        if (response.status === 401 || response.status === 403) return false;
        if (!response.ok) return null;
        const session = await response.json();
        return Boolean(session && session.user && session.user.id);
    } catch (_) { return null; }
    finally { clearTimeout(timer); }
}'''


def common(name):
    path = Path(__file__).resolve().parent.parent / 'ttendencias' / (name + '.py')
    spec = importlib.util.spec_from_file_location('news_shared_' + name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError('NEWS_SHARED_MODULE_MISSING')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_private(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    with temp.open('w', encoding='utf-8') as file:
        os.chmod(temp, 0o600)
        json.dump(data, file, ensure_ascii=False, indent=2)
        file.flush()
        os.fsync(file.fileno())
    temp.replace(path)


def ignore_cache(directory, names):
    excluded = {'Cache', 'Code Cache', 'GPUCache', 'GrShaderCache', 'ShaderCache',
                'Crashpad', 'component_crx_cache', 'DevToolsActivePort',
                'SingletonLock', 'SingletonCookie', 'SingletonSocket', 'lockfile',
                'Sessions', 'Current Session', 'Current Tabs', 'Last Session', 'Last Tabs'}
    return [name for name in names if name in excluded]


def clone_job_profile(seed, destination, *, find_pids):
    seed, destination = Path(seed).resolve(), Path(destination).resolve()
    if not seed.is_dir() or not (seed / 'Local State').is_file():
        raise RuntimeError('NEWS_AUTH_SEED_MISSING')
    if destination == seed or seed in destination.parents or destination in seed.parents:
        raise RuntimeError('NEWS_PROFILE_PATH_OVERLAP')
    if find_pids(seed):
        raise RuntimeError('NEWS_AUTH_SEED_BROWSER_BUSY')
    if destination.exists():
        raise RuntimeError('NEWS_JOB_PROFILE_ALREADY_EXISTS')
    # Refuse new browser allocations before Windows reaches zero free space.
    # This is only a guard; profiles must still be removed after every job.
    if shutil.disk_usage(seed).free < 3 * 1024**3:
        raise RuntimeError('NEWS_DISK_SPACE_LOW_NO_NEW_CHROME')
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.mkdir(exist_ok=False)
    try:
        # A later supervisor restart can reclaim this exact disposable copy
        # after a crash. Persistent AuthSeed and preflight are never marked.
        from .session_watchdog_v2 import mark_disposable_profile
        mark_disposable_profile(destination)
        shutil.copytree(seed, destination, ignore=ignore_cache, dirs_exist_ok=True)
        # Detect a concurrent launch during copying. Never use an uncertain copy.
        if find_pids(seed):
            raise RuntimeError('NEWS_AUTH_SEED_CHANGED_DURING_COPY')
    except Exception:
        # The old code left gigabyte-sized half-copies after a failed clone.
        # Only remove the directory created above, and never an active profile.
        try:
            if not find_pids(destination):
                shutil.rmtree(destination)
        except Exception:
            pass
        raise
    return destination


def read_news_turns(page):
    """Read role DOM, then a single visible user/assistant pair like Trends.

    ChatGPT sometimes renders no role nodes at all but exposes the localized
    transcript markers. In that layout, [data-user-message-bubble] may contain
    only a truncated/rendered version of the prompt. It is a hint, not an
    authoritative replacement for the full visible "You said" turn.
    """
    role_users = [text.strip() for text in page.locator(
        '[data-message-author-role="user"]').all_text_contents() if text.strip()]
    users = role_users[:]
    answers = [text.strip() for text in page.locator(
        '[data-message-author-role="assistant"]').all_text_contents() if text.strip()]
    if users and answers:
        return users, answers
    # ChatGPT can omit all author-role attributes. Dedicated user bubble and
    # assistant-only Markdown containers are a strict fallback, never a
    # page-wide `contenteditable` or generic Markdown read.
    bubbles = []
    try:
        bubbles = [text.strip() for text in page.locator(
            '[data-user-message-bubble="true"]').all_text_contents() if text.strip()]
        if bubbles and not users:
            users = bubbles
    except Exception:
        pass
    if not answers and users:
        for selector in ('[data-markdown-text-style="assistant-message"]',
                         '[data-assistant-markdown]'):
            try:
                candidates = [text.strip() for text in page.locator(
                    selector).all_text_contents() if text.strip()]
            except Exception:
                continue
            # A mismatch can mean multiple paragraphs per assistant message
            # or a missing turn. Never pair a guessed response with a user.
            if len(candidates) == len(users):
                answers = candidates
                break
    if users and answers:
        return users, answers
    try:
        body = page.locator('body').inner_text(timeout=4500)
    except Exception:
        return [], answers
    user_markers = list(re.finditer(r'(?m)^\s*(?:You said|Tú dijiste|Has dicho):\s*$', body))
    # In a completed BOL continuation the visible transcript may contain
    # TWO actual user bubbles and TWO assistant replies, with no role
    # attributes. The old single-turn guard discarded them all.
    # Require the actual two user bubbles, exactly paired visible labels,
    # original proof first and the unique continuation marker second.
    if len(user_markers) == 2 and len(users) == 2 and not answers:
        parts = []
        for index, marker in enumerate(user_markers):
            start = marker.end()
            limit = (user_markers[index + 1].start()
                     if index + 1 < 2 else len(body))
            section = body[start:limit]
            labels = list(re.finditer(
                r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*
    if not role_users and re.search(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            body[:user_markers[0].start()]):
        # An assistant can quote a forged "You said" label. It must never
        # establish submission identity from a marker inside assistant prose.
        return users, answers
    footers = ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
               'Latest response', 'Última respuesta')

    def without_footer(value):
        for footer in footers:
            if footer in value:
                value = value.split(footer, 1)[0]
        return value.strip()

    # A role-verified user turn is authoritative. Search from newest to oldest,
    # requiring one complete matching user/assistant pair inside its bounds.
    for index in reversed(range(len(user_markers))):
        start = user_markers[index].end()
        limit = user_markers[index + 1].start() if index + 1 < len(user_markers) else len(body)
        section = body[start:limit]
        assistants = list(re.finditer(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            section))
        # Research may run longer than submission confirmation. The lone
        # visible user turn is enough to bind the *send* before any assistant
        # bubble exists; it is never evidence of a completed reply.
        if not assistants and not role_users and len(user_markers) == 1 and len(users) <= 1:
            visible_user = without_footer(section)
            if len(visible_user) >= 30:
                return [visible_user], answers
        if len(assistants) != 1:
            continue
        assistant = assistants[0]
        visible_user = section[:assistant.start()].strip()
        if len(visible_user) < 30:
            continue
        # A true role-user is authoritative and a mismatch must fail closed.
        # A non-role bubble may be truncated and is not allowed to veto the
        # identity-bearing visible prompt. Multiple bubbles remain ambiguous.
        if role_users and not (len(role_users) == 1 and
                               any(visible_user in user or user in visible_user
                                   for user in role_users)):
            continue
        if not role_users and len(users) > 1:
            continue
        response = without_footer(section[assistant.end():])
        if response:
            return [visible_user], answers or [response]
        return [visible_user], answers
    return users, answers


def fresh_turn(user_turns, event_id, revision, command_id):
    # An owned, initially empty tab can expose an unrelated earlier user
    # node after ChatGPT moves the submitted message to its conversation.
    # Bind only a UNIQUE exact identity in the LAST user turn. Never select
    # an earlier turn followed by a different message, or duplicated sends.
    short_proof = bol_identity_proof(event_id, revision, command_id)
    matched = [index for index, text in enumerate(user_turns)
               if short_proof in text or (event_id in text and command_id in text
                   and re.search(r'"revision"\s*:\s*' + str(revision) + r'\s*[,}]', text))]
    return len(matched) == 1 and matched[0] == len(user_turns) - 1


def visible_bol_last_user_turn(page, users, answers, event_id, revision, command_id):
    """Recover an exact BOL proof from a clipped *last user* bubble.

    The visible transcript can carry the full first line while role text is
    collapsed. Require a matching prefix in the last role user, one exact
    proof in the latest visible user section and no assistant echo. This is
    deliberately unavailable to legacy News and never trusts assistant text.
    """
    if not users or len(users) > 2:
        return False
    proof = bol_identity_proof(event_id, revision, command_id)
    if any(proof in answer for answer in answers):
        return False
    try:
        body = '\n' + page.locator('body').inner_text(timeout=4500)
    except Exception:
        return False
    markers = list(re.finditer(r'(?m)^\s*(?:You said|Tú dijiste|Has dicho):\s*$', body))
    if not markers:
        return False
    visible = body[markers[-1].end():]
    assistant = re.search(
        r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
        visible)
    if assistant:
        visible = visible[:assistant.start()]
    for footer in ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
                   'Latest response', 'Última respuesta'):
        visible = visible.split(footer, 1)[0]
    visible = visible.strip()
    if body.count(proof) != 1 or not fresh_turn([visible], event_id, revision, command_id):
        return False
    clipped = re.sub(r'(?i)\b(?:show more|ver más|mostrar más)\b.*$', '',
                     users[-1]).strip()
    normalize = lambda value: re.sub(r'\s+', ' ', value).strip()
    clipped, full = normalize(clipped), normalize(visible)
    return len(clipped) >= 12 and full.startswith(clipped)


def exact_bol_user_turn(page, users, answers, event_id, revision, command_id,
                        *, allow_visible_fallback=False):
    if fresh_turn(users, event_id, revision, command_id):
        return True
    return bool(allow_visible_fallback and visible_bol_last_user_turn(
        page, users, answers, event_id, revision, command_id))


def bol_continuation_marker(event_id, revision, command_id):
    """One distinct recovery proof for the SAME verified BOL conversation."""
    digest = hashlib.sha256(
        f"{event_id}|{revision}|{command_id}|single-continuation-v1".encode()
    ).hexdigest()[:32]
    return "TTN2_BOL_CONTINUE_" + digest


def exact_bol_continuation_turn(users, answers, event_id, revision, command_id):
    """Require original confirmed user turn followed by exactly one owned follow-up.

    Never treat assistant echoes as a new user turn or accept an old response
    before the assistant has answered the follow-up.
    """
    marker = bol_continuation_marker(event_id, revision, command_id)
    return (2 <= len(users) <= 3 and len(answers) >= 2
            and fresh_turn(users[:-1], event_id, revision, command_id)
            and sum(marker in user for user in users) == 1
            and marker in users[-1]
            and not any(marker in reply for reply in answers))


def verified_chat_or_home(url, *, allow_home=False):
    """A BOL-bound user turn may precede ChatGPT's permanent conversation URL.

    Only our own chatgpt.com fresh page or GPT landing page is eligible;
    identity is still proven separately from the actual user turn. Legacy
    News V2 keeps the stricter permanent-conversation requirement.
    """
    try:
        location = urlsplit(url)
    except (TypeError, ValueError):
        return False
    if location.scheme != 'https' or location.netloc != 'chatgpt.com':
        return False
    path = location.path.rstrip('/') or '/'
    if CHAT.fullmatch('https://chatgpt.com' + path):
        return True
    return bool(allow_home and (path == '/' or re.fullmatch(r'/g/[A-Za-z0-9_-]+', path)))


def owned_chat_target_urls(browser):
    """Inspect this Chrome's CDP page targets; never trust page titles or text."""
    session = None
    try:
        session = browser.new_browser_cdp_session()
        targets = session.send('Target.getTargets').get('targetInfos', [])
        return {url for target in targets if target.get('type') == 'page'
                for url in [target.get('url', '').split('?', 1)[0].split('#', 1)[0]]
                if CHAT.fullmatch(url)}
    except Exception:
        # Unknown baseline is NOT an empty baseline: never reopen old chats
        # as if they were freshly created by this send.
        return None
    finally:
        if session is not None:
            try:
                session.detach()
            except Exception:
                pass


def fresh_home_page(context):
    """Reuse only an empty ChatGPT home tab, as Trends V2 does."""
    for page in context.pages:
        try:
            if (page.url.split('?', 1)[0].rstrip('/') == 'https://chatgpt.com'
                    and page.locator('[data-message-author-role="user"]').count() == 0):
                return page
        except Exception:
            continue
    return None


def image_fresh_chat_ready(page):
    """A new image tab can land on a GPT home route, never an old chat.

    Trends creates a new page instead of reusing a restored tab. Keep that
    behavior for News images while refusing another origin or any /c/ route.
    """
    try:
        location = urlsplit(page.url)
        if location.scheme != 'https' or location.netloc != 'chatgpt.com':
            return False
        if re.search(r'(^|/)c/', location.path):
            return False
        return page.locator('[data-message-author-role="user"]').count() == 0
    except Exception:
        return False


def read_fresh_ui_signals(page):
    """Return ONLY safe, aggregate DOM facts; never content, URLs or auth data."""
    try:
        info = page.evaluate("""() => ({
            dom_complete: document.readyState === 'complete',
            app_shell: Boolean(document.querySelector('main')),
            legacy_editor: Boolean(document.querySelector(
                '#prompt-textarea,[data-testid="prompt-textarea"]')),
            modern_editor: Boolean(document.querySelector(
                '[data-composer-input] [contenteditable="true"],'
                + '[data-composer-input][contenteditable="true"]')),
            any_editable: Boolean(document.querySelector(
                '[contenteditable="true"],textarea')),
            login_ui: Boolean(document.querySelector(
                'a[href*="/auth/login"],button[data-testid="login-button"]')),
            challenge_ui: Boolean(document.querySelector(
                '#challenge-running,.cf-turnstile,[data-testid="challenge"]'))
        })""")
        if isinstance(info, dict):
            allowed = ('dom_complete', 'app_shell', 'legacy_editor',
                       'modern_editor', 'any_editable', 'login_ui', 'challenge_ui')
            return {key: info[key] for key in allowed if type(info.get(key)) is bool}
    except Exception:
        pass
    return {}


def wait_fresh_chat_composer(page, *, timeout=90, clock=time.monotonic,
                             sleep=time.sleep, modern=False):
    """Wait until a brand-new chat is BOTH empty and writable.

    A composer that appears during a redirect is not enough: require the
    *same* tab still has no user turns when the composer becomes ready.
    No conversation is sent or reopened by this preflight.
    """
    deadline = clock() + timeout
    reason = 'COMPOSER_MISSING'
    while clock() < deadline:
        if not image_fresh_chat_ready(page):
            reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
        else:
            reason = 'COMPOSER_MISSING'
            selectors = COMPOSERS + BOL_MODERN_COMPOSERS if modern else COMPOSERS
            for selector in selectors:
                try:
                    candidate = page.locator(selector).first
                    if (candidate.count() and candidate.is_visible()
                            and candidate.is_enabled()):
                        if image_fresh_chat_ready(page):
                            return candidate, 'FRESH_CHAT_VERIFIED'
                        reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
                        break
                except Exception:
                    # ChatGPT may redraw its composer during navigation.
                    reason = 'COMPOSER_INSPECTION_UNAVAILABLE'
        sleep(2)
    return None, reason


def authenticated_session(page):
    """Return only a boolean: never transfer session objects/tokens to Python."""
    try:
        status = page.evaluate(AUTHENTICATED_SESSION)
    except Exception:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE') from None
    if status is None:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE')
    return status is True


def listener_process_ids(port, *, runner=subprocess.run):
    """Read the Windows PIDs serving this exact IPv4 loopback CDP endpoint."""
    if type(port) is not int or not 1024 <= port <= 65535 or port in (9223, 9234):
        raise RuntimeError('NEWS_CDP_PORT_INVALID')
    script = ('$ErrorActionPreference="Stop"; @(' +
        'Get-NetTCPConnection -State Listen -LocalPort ' + str(port) +
        ' -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -in @("127.0.0.1","0.0.0.0") } | ' +
        'Select-Object -ExpandProperty OwningProcess -Unique) | ConvertTo-Json -Compress')
    result = runner(['powershell.exe', '-NoProfile', '-Command', script],
        capture_output=True, text=True, timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    try:
        raw = json.loads(result.stdout.strip()) if result.stdout.strip() else []
    except (ValueError, TypeError):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED') from None
    values = raw if isinstance(raw, list) else [raw]
    if not all(type(pid) is int and pid > 0 for pid in values):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    return set(values)


def verify_endpoint_owned(port, profile, *, find_pids, listeners=news_listener_pids):
    """A free-port observation alone is not authority to attach or close CDP."""
    own = set(find_pids(profile))
    listening = set(listeners(port))
    if not own or not listening or not listening <= own:
        raise RuntimeError('NEWS_CDP_ENDPOINT_NOT_OWNED')
    return True


def confirm_user_turn(page, *, event_id, revision, command_id, heartbeat,
                      timeout=90, clock=time.monotonic, sleep=time.sleep,
                      pages=None, on_match=None, on_observation=None,
                      allow_verified_home=False):
    """Find the exact sent turn among owned pages; never click or send here."""
    started = last_heartbeat = clock()
    while clock() - started < timeout:
        if clock() - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        candidates = [page] + (list(pages()) if pages else [])
        observed, matches, visited = [], {}, set()
        for candidate in candidates:
            if id(candidate) in visited:
                continue
            visited.add(id(candidate))
            try:
                url = candidate.url.split('?', 1)[0].split('#', 1)[0]
                users, answers = read_news_turns(candidate)
                identity = exact_bol_user_turn(candidate, users, answers,
                    event_id, revision, command_id,
                    allow_visible_fallback=allow_verified_home)
                observed.append({'url': url, 'user_turn_count': len(users),
                                 'assistant_turn_count': len(answers), 'exact_identity': identity})
                if identity and verified_chat_or_home(
                        url, allow_home=allow_verified_home and candidate is page):
                    # Pages, not URLs, are the identity-bearing targets. Two
                    # different tabs with the same URL are still ambiguous.
                    matches[id(candidate)] = (url, candidate)
            except Exception:
                observed.append({'inspection_failed': True})
        if on_observation:
            on_observation({'targets': observed[-12:]})
        if len(matches) > 1:
            raise RuntimeError('NEWS_MULTIPLE_MATCHING_CHATS_NO_RESEND')
        if matches:
            url, target = next(iter(matches.values()))
            if on_match:
                on_match(target)
            return url
        sleep(2)
    raise RuntimeError('NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND')


def capture_reply(page, *, event_id, revision, command_id, heartbeat,
                  timeout=300, clock=time.monotonic, sleep=time.sleep,
                  on_observation=None, allow_verified_home=False, continuation=False,
                  confirmed_chat_url=None):
    # ChatGPT can pause between research and the final JSON for minutes. A
    # partial idle bubble is not proof that its editorial reply has finished.
    incomplete_stable_limit = 240
    started = clock()
    last_heartbeat = started
    previous = ''
    previous_idle = False
    stable_since = started
    # Proven before capture on an owned tab; never trust a different chat.
    verified_route = (confirmed_chat_url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
                      if isinstance(confirmed_chat_url, str) else '')
    if not CHAT.fullmatch(verified_route):
        verified_route = ''
    while clock() - started < timeout:
        now = clock()
        if now - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        users, answers = read_news_turns(page)
        exact_identity = (exact_bol_continuation_turn(
            users, answers, event_id, revision, command_id)
            if continuation else exact_bol_user_turn(
                page, users, answers, event_id, revision, command_id,
                allow_visible_fallback=allow_verified_home))
        current_route = page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        if exact_identity and not continuation and CHAT.fullmatch(current_route):
            verified_route = current_route
        # ChatGPT may collapse or drop the user bubble while rendering an
        # answer. Only a missing/explicitly collapsed turn is eligible.
        collapsed_user = (not users or
                          (len(users) == 1 and users[0].strip().casefold() in
                           ('show more', 'ver más', 'mostrar más')))
        trusted_confirmation = bool(
            not continuation and not exact_identity and collapsed_user
            and verified_route and current_route == verified_route)
        if trusted_confirmation:
            exact_identity = True
        answer = answers[-1].strip() if answers else ''
        stop_visible = page.locator(STOP).count() > 0
        idle = not stop_visible
        if on_observation:
            # Content-free capture evidence stays in the private Windows
            # journal; no user prompt, draft, chat URL or article text.
            on_observation({'user_turn_count': len(users),
                            'assistant_turn_count': len(answers),
                            'exact_identity': exact_identity,
                            'trusted_route_bound': bool(verified_route and current_route == verified_route),
                            'used_confirmed_identity': trusted_confirmation,
                            'stop_visible': stop_visible,
                            'reply_chars': len(answer),
                            'has_begin': 'TTN2_EDITORIAL_BEGIN' in answer,
                            'has_end': 'TTN2_EDITORIAL_END' in answer,
                            'elapsed_seconds': int(now - started),
                            'stable_seconds': int(now - stable_since) if idle else 0})
        if exact_identity:
            if answer != previous or not idle or not previous_idle:
                previous, stable_since = answer, now
            elif verified_chat_or_home(page.url, allow_home=allow_verified_home):
                stable_for = now - stable_since
                if stable_for >= 6 and re.match(r'^\s*TTN2_EDITORIAL_BLOCKED\b', answer):
                    raise RuntimeError('NEWS_EDITORIAL_BLOCKED_NO_RESEND')
                if stable_for >= 6 and 'TTN2_EDITORIAL_BEGIN' in answer and 'TTN2_EDITORIAL_END' in answer:
                    return answer, page.url.split('?', 1)[0]
                if (stable_for >= 6 and allow_verified_home and answer and
                        'TTN2_EDITORIAL_BEGIN' not in answer and
                        'TTN2_EDITORIAL_END' not in answer):
                    # Manual BOL can now finish with one bare JSON object.
                    # Capture only a complete JSON document with the exact
                    # submitted identity; article/source validation follows.
                    candidate = answer.strip()
                    if candidate.startswith('```json'):
                        candidate = candidate[7:].strip()
                    if candidate.startswith('```'):
                        candidate = candidate[3:].strip()
                    if candidate.endswith('```'):
                        candidate = candidate[:-3].strip()
                    try:
                        bol_reply = json.loads(candidate)
                    except (ValueError, TypeError):
                        bol_reply = None
                    if (isinstance(bol_reply, dict) and
                            bol_reply.get('event_id') == event_id and
                            bol_reply.get('revision') == revision and
                            bol_reply.get('command_id') == command_id and
                            isinstance(bol_reply.get('articles'), list)):
                        return answer, page.url.split('?', 1)[0]
                if stable_for >= 6 and answer and 'TTN2_EDITORIAL_BEGIN' not in answer:
                    # V1-style result: the assistant researches and writes a
                    # small, complete editorial object without the old markers.
                    # Final identity/source/fact validation remains downstream.
                    from .editorial_contract_v2 import _json_reply, ContractError
                    try:
                        payload = _json_reply(answer)
                    except ContractError:
                        payload = None
                    if (isinstance(payload, dict) and
                            payload.get('event_id') == event_id and
                            payload.get('revision') == revision and
                            payload.get('command_id') == command_id and
                            all(key in payload for key in
                                ('title', 'factual_summary', 'explanation', 'source_evidence', 'tweet'))):
                        return answer, page.url.split('?', 1)[0]
                # Only report a persistent incomplete answer after a long
                # idle period. Never publish an unfinished draft or resend.
                if stable_for >= incomplete_stable_limit and answer and 'TTN2_EDITORIAL_END' not in answer:
                    raise RuntimeError('NEWS_EDITORIAL_INCOMPLETE_NO_RESEND')
            previous_idle = idle
        else:
            previous, previous_idle, stable_since = '', False, now
        sleep(2)
    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND')


class ChromeJob:
    def __init__(self, *, chrome, seed, profile, timeout=300):
        self.chrome, self.seed, self.profile = map(Path, (chrome, seed, profile))
        self.timeout = timeout
        self.process = self.browser = self.pw = self.hider = self.page = None
        self.composer = None
        # Native per-process argv inspection avoids the heavily contended
        # PowerShell/Get-CimInstance timeout seen with parallel news workers.
        self.find = chrome_profile_pids
        self.cleanup_verified = False
        self.sent = False
        self.port = None
        self.profile_owned = False
        self.startup_diagnostic = None
        self.chrome_log = None
        self.recovery_diagnostic = None
        self.capture_diagnostic = None
        self.confirmed_chat_url = None
        self.capture_refresh_attempted = False
        self.cleanup_diagnostic = None
        self.baseline_chat_urls = None
        self.chat_probe_pages = {}
        self.allow_verified_home = False
        self.fresh_chat_attempts = 0
        self.fresh_chat_diagnostic = 'NOT_STARTED'
        self.fresh_ui_signals = {}

    def open(self):
        if os.name != 'nt' or not self.chrome.is_file():
            raise RuntimeError('NEWS_WINDOWS_CHROME_REQUIRED')
        clone_job_profile(self.seed, self.profile, find_pids=self.find)
        self.profile_owned = True
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.port = port
        args = common('chrome_command_v2').command(self.chrome, self.profile, port,
                                                   headless=False, hidden=True)
        visibility = common('chrome_visibility_v2')
        self.profile.parent.mkdir(parents=True, exist_ok=True)
        self.chrome_log = (self.profile.parent / 'chrome.stderr.log').open('ab')
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL,
            stderr=self.chrome_log, startupinfo=visibility.startupinfo_hidden(),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.hider = visibility.V2WindowHider(lambda: self.find(self.profile),
                                             primary_pid=self.process.pid).start()
        endpoint = 'http://127.0.0.1:' + str(port)
        def probe():
            try:
                with urlopen(endpoint + '/json/version', timeout=2) as response:
                    json.load(response)
                return True
            except Exception:
                return False
        # A short-lived Windows launcher can hand Chrome to another process.
        # Reuse the proven trends startup boundary rather than treating poll()
        # alone as browser failure. CDP ownership is still checked below.
        startup = common('chrome_startup_v2')
        try:
            self.startup_diagnostic = startup.wait_for_cdp(self.process, probe,
                lambda: self.find(self.profile), attempts=45, delay=time.sleep)
        except startup.ChromeStartupError as exc:
            self.startup_diagnostic = {'launcher_code': self.process.poll(), 'ready': False,
                                       'reason': str(exc)}
            raise RuntimeError('NEWS_CHROME_STARTUP_UNAVAILABLE') from None
        verify_endpoint_owned(port, self.profile, find_pids=self.find)
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.connect_over_cdp(endpoint)
        # Always open a NEW tab in the cloned authenticated Chrome context.
        # Reusing a restored home tab can retain a stale, composer-less UI;
        # opening any prior /c/ conversation would be unsafe.
        context = self.browser.contexts[0]
        # This entire boundary is BEFORE send_intent. A transient unloaded or
        # redirected home tab can be discarded ONCE; never reuse an existing /c/
        # conversation and never send a prompt as part of the recovery.
        for attempt in range(2):
            self.fresh_chat_attempts = attempt + 1
            self.page = context.new_page()
            self.page.goto('https://chatgpt.com/', wait_until='domcontentloaded', timeout=60000)
            self.page.bring_to_front()
            self.composer, self.fresh_chat_diagnostic = wait_fresh_chat_composer(
                self.page, timeout=90,
                modern=bool(getattr(self, 'allow_verified_home', False)))
            self.fresh_ui_signals = read_fresh_ui_signals(self.page)
            if self.composer is not None:
                break
            if attempt == 0:
                # Only close the tab we just created in this disposable profile.
                self.page.close()
        if not authenticated_session(self.page):
            raise RuntimeError('NEWS_CHATGPT_AUTHENTICATED_ACCOUNT_REQUIRED')
        if self.composer is None or not image_fresh_chat_ready(self.page):
            if self.composer is not None:
                self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
            raise RuntimeError('NEWS_FRESH_CHAT_NOT_READY')
        self.fresh_chat_diagnostic = 'FRESH_CHAT_VERIFIED'
        self.hider.ensure_hidden()

    def send_once(self, prompt):
        if self.sent or self.composer is None:
            raise RuntimeError('NEWS_SEND_NOT_AUTHORIZED')
        # Target discovery must distinguish conversations already present in
        # the disposable profile from any conversation created by this Enter.
        self.baseline_chat_urls = owned_chat_target_urls(getattr(self, 'browser', None))
        self.sent = True  # Enter is never retried even if the transport raises.
        # Do not type into a stale tab whose route or user turns changed after
        # the original preflight. This is a fail-closed boundary, not a retry.
        if (getattr(self, 'allow_verified_home', False)
                and not image_fresh_chat_ready(self.page)):
            self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_AT_SEND'
            raise RuntimeError('NEWS_FRESH_CHAT_CHANGED_NO_SEND')
        self.page.bring_to_front()
        self.composer.fill(prompt)
        self.hider.ensure_hidden()  # Never press Enter with a visible own HWND.
        self.composer.press('Enter')

    def capture(self, event_id, revision, command_id, heartbeat):
        self.capture_diagnostic = None
        self.continuation_attempted = False
        self.continuation_sent = False
        self.capture_refresh_attempted = False
        def observe(observation):
            self.capture_diagnostic = observation
        try:
            return capture_reply(self.page, event_id=event_id, revision=revision,
                                 command_id=command_id, heartbeat=heartbeat, timeout=self.timeout,
                                 on_observation=observe,
                                 allow_verified_home=getattr(self, 'allow_verified_home', False),
                                 confirmed_chat_url=getattr(self, 'confirmed_chat_url', None))
        except RuntimeError as exc:
            # On an idle timeout, re-read the SAME proven chat once. No
            # message, publication or new conversation is sent or opened.
            observed = self.capture_diagnostic or {}
            route = self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
            if (str(exc) == 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'
                    and getattr(self, 'allow_verified_home', False)
                    and CHAT.fullmatch(route)
                    and observed.get('trusted_route_bound') is True
                    and observed.get('stop_visible') is False):
                self.capture_refresh_attempted = True
                try:
                    self.page.reload(wait_until='domcontentloaded', timeout=60000)
                    if self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/') != route:
                        raise RuntimeError('NEWS_CAPTURE_ROUTE_CHANGED_NO_RESEND')
                    return capture_reply(
                        self.page, event_id=event_id, revision=revision,
                        command_id=command_id, heartbeat=heartbeat,
                        timeout=120, on_observation=observe,
                        allow_verified_home=True, confirmed_chat_url=route)
                except Exception:
                    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND') from None
            # Only manual BOL, and only after a VERIFIED original user turn
            # received an idle incomplete assistant answer. NEVER resend the
            # original selection or start a new conversation.
            if (str(exc) != 'NEWS_EDITORIAL_INCOMPLETE_NO_RESEND'
                    or not getattr(self, 'allow_verified_home', False)):
                raise
        self.continuation_attempted = True
        users, answers = read_news_turns(self.page)
        if (not exact_bol_user_turn(self.page, users, answers,
                                   event_id, revision, command_id,
                                   allow_visible_fallback=True)
                or not answers or self.page.locator(STOP).count()
                or not verified_chat_or_home(self.page.url, allow_home=True)):
            raise RuntimeError('NEWS_CONTINUATION_UNSAFE_NO_RESEND')
        composer = None
        for selector in COMPOSERS:
            candidate = self.page.locator(selector).first
            if candidate.count() and candidate.is_visible() and candidate.is_enabled():
                composer = candidate
                break
        if composer is None:
            raise RuntimeError('NEWS_CONTINUATION_COMPOSER_UNAVAILABLE')
        marker = bol_continuation_marker(event_id, revision, command_id)
        prompt = (
            marker + "\n"
            "La respuesta anterior ha quedado incompleta. NO repitas la solicitud "
            "ni publiques nada. Termina la investigación pendiente en ESTA conversación. "
            "Responde con UN SOLO objeto JSON completo, sin marcadores ni Markdown, "
            "que empiece con { y termine con }. La identidad debe ser EXACTAMENTE: "
            + json.dumps({"event_id": event_id, "revision": revision,
                          "command_id": command_id}, ensure_ascii=False) +
            ". Incluye articles con un máximo de cuatro noticias nuevas, cada una "
            "contrastada con dos fuentes independientes HTTPS. Conserva los campos "
            "editoriales solicitados antes. Si no hay hechos nuevos que puedas "
            "verificar, contesta el JSON completo con articles: []. "
            "No menciones el marcador de continuación en la respuesta."
        )
        self.page.bring_to_front()
        composer.fill(prompt)
        self.hider.ensure_hidden()
        self.continuation_sent = True  # Never press Enter twice even on error.
        composer.press('Enter')
        return capture_reply(
            self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            timeout=min(self.timeout, 600), on_observation=observe,
            allow_verified_home=True, continuation=True)

    def confirm_submission(self, event_id, revision, command_id, heartbeat=lambda: None):
        def select(target):
            self.page = target
        def observe(diagnostic):
            # Private local journal only: never include chat URLs in GitHub errors.
            self.recovery_diagnostic = diagnostic
        def candidates():
            pages = [p for context in self.browser.contexts for p in context.pages]
            associated = {p.url.split('?', 1)[0].split('#', 1)[0] for p in pages}
            # ChatGPT can open a new CDP target before Playwright attaches it.
            # Probe only NEW exact conversation routes in our OWN Chrome, and
            # only by read-only navigation. Never resend or reopen old chats.
            currently_owned = owned_chat_target_urls(self.browser)
            new_urls = sorted(currently_owned - self.baseline_chat_urls) if (
                currently_owned is not None and self.baseline_chat_urls is not None) else []
            for url in new_urls[:4]:
                if url in associated or url in self.chat_probe_pages:
                    continue
                probe = self.browser.contexts[0].new_page()
                self.chat_probe_pages[url] = probe
                try:
                    probe.goto(url, wait_until='domcontentloaded', timeout=15000)
                except Exception:
                    # Its URL and user turn still require exact verification.
                    pass
                pages.append(probe)
            return pages
        url = confirm_user_turn(self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            pages=candidates,
            on_match=select, on_observation=observe,
            allow_verified_home=getattr(self, 'allow_verified_home', False))
        # In-memory trust anchor only. Never persist a private chat URL.
        canonical = url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        self.confirmed_chat_url = canonical if CHAT.fullmatch(canonical) else None
        return url

    def close(self):
        # Layer failures must never skip the exact-profile process cleanup.
        # In particular do not send Browser.close to a replacement endpoint.
        failures = []
        owned_endpoint = False
        try:
            if self.browser and self.port is not None:
                try:
                    owned_endpoint = verify_endpoint_owned(self.port, self.profile, find_pids=self.find)
                except Exception:
                    owned_endpoint = False
                if owned_endpoint:
                    try:
                        self.browser.new_browser_cdp_session().send('Browser.close')
                    except Exception:
                        pass  # exact-profile taskkill remains the fallback
        finally:
            try:
                if self.hider:
                    self.hider.stop()
            except Exception:
                failures.append('hider')
            try:
                if self.browser and owned_endpoint:
                    self.browser.close()
            except Exception:
                pass
            try:
                if self.pw:
                    self.pw.stop()
            except Exception:
                failures.append('playwright')
            try:
                if self.process:
                    try:
                        self.process.wait(timeout=7)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                    except Exception:
                        failures.append('process_wait')
            finally:
                if self.process or self.profile_owned:
                    # Windows may briefly refuse inspection while Chrome's
                    # process tree is exiting. Retry the SAME exact-profile
                    # cleaner once, and accept only its verified-empty result.
                    # Never infer success from taskkill's exit or a dead PID.
                    cleaner = common('chrome_cleanup_v2').cleanup_v2_profile
                    for attempt in range(2):
                        try:
                            cleanup = cleaner(lambda: self.find(self.profile))
                            self.cleanup_verified = cleanup.get('closed') is True
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1,
                                'verified': self.cleanup_verified,
                                'remaining_count': len(cleanup.get('remaining', []))}
                        except Exception as exc:
                            self.cleanup_verified = False
                            detail = str(exc)
                            code = detail if re.fullmatch(r'[A-Z][A-Z0-9_]+', detail) else type(exc).__name__.upper()
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1, 'verified': False,
                                'inspection_error': code}
                        if self.cleanup_verified:
                            break
                        if attempt == 0:
                            time.sleep(2)
                else:
                    # open() rejected before acquiring any profile/process.
                    self.cleanup_verified = True
        if not self.cleanup_verified:
            if getattr(self, 'chrome_log', None): self.chrome_log.close()
            raise RuntimeError('NEWS_OWN_CHROME_CLEANUP_UNVERIFIED')
        if getattr(self, 'chrome_log', None): self.chrome_log.close()
        # Never remove a pre-existing profile when open() rejected its reuse.
        if self.profile_owned and self.profile.exists():
            try:
                shutil.rmtree(self.profile)
            except Exception:
                raise RuntimeError('NEWS_OWN_PROFILE_CLEANUP_UNVERIFIED') from None
        if failures:
            raise RuntimeError('NEWS_BROWSER_RESOURCE_CLOSE_FAILED')

, section))
            if len(labels) != 1:
                break
            visible_user = section[:labels[0].start()].strip()
            visible_answer = section[labels[0].end():].strip()
            bubble = re.sub(r'(?i)\b(?:show more|ver más|mostrar más)\b.*
    if not role_users and re.search(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            body[:user_markers[0].start()]):
        # An assistant can quote a forged "You said" label. It must never
        # establish submission identity from a marker inside assistant prose.
        return users, answers
    footers = ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
               'Latest response', 'Última respuesta')

    def without_footer(value):
        for footer in footers:
            if footer in value:
                value = value.split(footer, 1)[0]
        return value.strip()

    # A role-verified user turn is authoritative. Search from newest to oldest,
    # requiring one complete matching user/assistant pair inside its bounds.
    for index in reversed(range(len(user_markers))):
        start = user_markers[index].end()
        limit = user_markers[index + 1].start() if index + 1 < len(user_markers) else len(body)
        section = body[start:limit]
        assistants = list(re.finditer(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            section))
        # Research may run longer than submission confirmation. The lone
        # visible user turn is enough to bind the *send* before any assistant
        # bubble exists; it is never evidence of a completed reply.
        if not assistants and not role_users and len(user_markers) == 1 and len(users) <= 1:
            visible_user = without_footer(section)
            if len(visible_user) >= 30:
                return [visible_user], answers
        if len(assistants) != 1:
            continue
        assistant = assistants[0]
        visible_user = section[:assistant.start()].strip()
        if len(visible_user) < 30:
            continue
        # A true role-user is authoritative and a mismatch must fail closed.
        # A non-role bubble may be truncated and is not allowed to veto the
        # identity-bearing visible prompt. Multiple bubbles remain ambiguous.
        if role_users and not (len(role_users) == 1 and
                               any(visible_user in user or user in visible_user
                                   for user in role_users)):
            continue
        if not role_users and len(users) > 1:
            continue
        response = without_footer(section[assistant.end():])
        if response:
            return [visible_user], answers or [response]
        return [visible_user], answers
    return users, answers


def fresh_turn(user_turns, event_id, revision, command_id):
    # An owned, initially empty tab can expose an unrelated earlier user
    # node after ChatGPT moves the submitted message to its conversation.
    # Bind only a UNIQUE exact identity in the LAST user turn. Never select
    # an earlier turn followed by a different message, or duplicated sends.
    short_proof = bol_identity_proof(event_id, revision, command_id)
    matched = [index for index, text in enumerate(user_turns)
               if short_proof in text or (event_id in text and command_id in text
                   and re.search(r'"revision"\s*:\s*' + str(revision) + r'\s*[,}]', text))]
    return len(matched) == 1 and matched[0] == len(user_turns) - 1


def visible_bol_last_user_turn(page, users, answers, event_id, revision, command_id):
    """Recover an exact BOL proof from a clipped *last user* bubble.

    The visible transcript can carry the full first line while role text is
    collapsed. Require a matching prefix in the last role user, one exact
    proof in the latest visible user section and no assistant echo. This is
    deliberately unavailable to legacy News and never trusts assistant text.
    """
    if not users or len(users) > 2:
        return False
    proof = bol_identity_proof(event_id, revision, command_id)
    if any(proof in answer for answer in answers):
        return False
    try:
        body = '\n' + page.locator('body').inner_text(timeout=4500)
    except Exception:
        return False
    markers = list(re.finditer(r'(?m)^\s*(?:You said|Tú dijiste|Has dicho):\s*$', body))
    if not markers:
        return False
    visible = body[markers[-1].end():]
    assistant = re.search(
        r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
        visible)
    if assistant:
        visible = visible[:assistant.start()]
    for footer in ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
                   'Latest response', 'Última respuesta'):
        visible = visible.split(footer, 1)[0]
    visible = visible.strip()
    if body.count(proof) != 1 or not fresh_turn([visible], event_id, revision, command_id):
        return False
    clipped = re.sub(r'(?i)\b(?:show more|ver más|mostrar más)\b.*$', '',
                     users[-1]).strip()
    normalize = lambda value: re.sub(r'\s+', ' ', value).strip()
    clipped, full = normalize(clipped), normalize(visible)
    return len(clipped) >= 12 and full.startswith(clipped)


def exact_bol_user_turn(page, users, answers, event_id, revision, command_id,
                        *, allow_visible_fallback=False):
    if fresh_turn(users, event_id, revision, command_id):
        return True
    return bool(allow_visible_fallback and visible_bol_last_user_turn(
        page, users, answers, event_id, revision, command_id))


def bol_continuation_marker(event_id, revision, command_id):
    """One distinct recovery proof for the SAME verified BOL conversation."""
    digest = hashlib.sha256(
        f"{event_id}|{revision}|{command_id}|single-continuation-v1".encode()
    ).hexdigest()[:32]
    return "TTN2_BOL_CONTINUE_" + digest


def exact_bol_continuation_turn(users, answers, event_id, revision, command_id):
    """Require original confirmed user turn followed by exactly one owned follow-up.

    Never treat assistant echoes as a new user turn or accept an old response
    before the assistant has answered the follow-up.
    """
    marker = bol_continuation_marker(event_id, revision, command_id)
    return (2 <= len(users) <= 3 and len(answers) >= 2
            and fresh_turn(users[:-1], event_id, revision, command_id)
            and sum(marker in user for user in users) == 1
            and marker in users[-1]
            and not any(marker in reply for reply in answers))


def verified_chat_or_home(url, *, allow_home=False):
    """A BOL-bound user turn may precede ChatGPT's permanent conversation URL.

    Only our own chatgpt.com fresh page or GPT landing page is eligible;
    identity is still proven separately from the actual user turn. Legacy
    News V2 keeps the stricter permanent-conversation requirement.
    """
    try:
        location = urlsplit(url)
    except (TypeError, ValueError):
        return False
    if location.scheme != 'https' or location.netloc != 'chatgpt.com':
        return False
    path = location.path.rstrip('/') or '/'
    if CHAT.fullmatch('https://chatgpt.com' + path):
        return True
    return bool(allow_home and (path == '/' or re.fullmatch(r'/g/[A-Za-z0-9_-]+', path)))


def owned_chat_target_urls(browser):
    """Inspect this Chrome's CDP page targets; never trust page titles or text."""
    session = None
    try:
        session = browser.new_browser_cdp_session()
        targets = session.send('Target.getTargets').get('targetInfos', [])
        return {url for target in targets if target.get('type') == 'page'
                for url in [target.get('url', '').split('?', 1)[0].split('#', 1)[0]]
                if CHAT.fullmatch(url)}
    except Exception:
        # Unknown baseline is NOT an empty baseline: never reopen old chats
        # as if they were freshly created by this send.
        return None
    finally:
        if session is not None:
            try:
                session.detach()
            except Exception:
                pass


def fresh_home_page(context):
    """Reuse only an empty ChatGPT home tab, as Trends V2 does."""
    for page in context.pages:
        try:
            if (page.url.split('?', 1)[0].rstrip('/') == 'https://chatgpt.com'
                    and page.locator('[data-message-author-role="user"]').count() == 0):
                return page
        except Exception:
            continue
    return None


def image_fresh_chat_ready(page):
    """A new image tab can land on a GPT home route, never an old chat.

    Trends creates a new page instead of reusing a restored tab. Keep that
    behavior for News images while refusing another origin or any /c/ route.
    """
    try:
        location = urlsplit(page.url)
        if location.scheme != 'https' or location.netloc != 'chatgpt.com':
            return False
        if re.search(r'(^|/)c/', location.path):
            return False
        return page.locator('[data-message-author-role="user"]').count() == 0
    except Exception:
        return False


def read_fresh_ui_signals(page):
    """Return ONLY safe, aggregate DOM facts; never content, URLs or auth data."""
    try:
        info = page.evaluate("""() => ({
            dom_complete: document.readyState === 'complete',
            app_shell: Boolean(document.querySelector('main')),
            legacy_editor: Boolean(document.querySelector(
                '#prompt-textarea,[data-testid="prompt-textarea"]')),
            modern_editor: Boolean(document.querySelector(
                '[data-composer-input] [contenteditable="true"],'
                + '[data-composer-input][contenteditable="true"]')),
            any_editable: Boolean(document.querySelector(
                '[contenteditable="true"],textarea')),
            login_ui: Boolean(document.querySelector(
                'a[href*="/auth/login"],button[data-testid="login-button"]')),
            challenge_ui: Boolean(document.querySelector(
                '#challenge-running,.cf-turnstile,[data-testid="challenge"]'))
        })""")
        if isinstance(info, dict):
            allowed = ('dom_complete', 'app_shell', 'legacy_editor',
                       'modern_editor', 'any_editable', 'login_ui', 'challenge_ui')
            return {key: info[key] for key in allowed if type(info.get(key)) is bool}
    except Exception:
        pass
    return {}


def wait_fresh_chat_composer(page, *, timeout=90, clock=time.monotonic,
                             sleep=time.sleep, modern=False):
    """Wait until a brand-new chat is BOTH empty and writable.

    A composer that appears during a redirect is not enough: require the
    *same* tab still has no user turns when the composer becomes ready.
    No conversation is sent or reopened by this preflight.
    """
    deadline = clock() + timeout
    reason = 'COMPOSER_MISSING'
    while clock() < deadline:
        if not image_fresh_chat_ready(page):
            reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
        else:
            reason = 'COMPOSER_MISSING'
            selectors = COMPOSERS + BOL_MODERN_COMPOSERS if modern else COMPOSERS
            for selector in selectors:
                try:
                    candidate = page.locator(selector).first
                    if (candidate.count() and candidate.is_visible()
                            and candidate.is_enabled()):
                        if image_fresh_chat_ready(page):
                            return candidate, 'FRESH_CHAT_VERIFIED'
                        reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
                        break
                except Exception:
                    # ChatGPT may redraw its composer during navigation.
                    reason = 'COMPOSER_INSPECTION_UNAVAILABLE'
        sleep(2)
    return None, reason


def authenticated_session(page):
    """Return only a boolean: never transfer session objects/tokens to Python."""
    try:
        status = page.evaluate(AUTHENTICATED_SESSION)
    except Exception:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE') from None
    if status is None:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE')
    return status is True


def listener_process_ids(port, *, runner=subprocess.run):
    """Read the Windows PIDs serving this exact IPv4 loopback CDP endpoint."""
    if type(port) is not int or not 1024 <= port <= 65535 or port in (9223, 9234):
        raise RuntimeError('NEWS_CDP_PORT_INVALID')
    script = ('$ErrorActionPreference="Stop"; @(' +
        'Get-NetTCPConnection -State Listen -LocalPort ' + str(port) +
        ' -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -in @("127.0.0.1","0.0.0.0") } | ' +
        'Select-Object -ExpandProperty OwningProcess -Unique) | ConvertTo-Json -Compress')
    result = runner(['powershell.exe', '-NoProfile', '-Command', script],
        capture_output=True, text=True, timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    try:
        raw = json.loads(result.stdout.strip()) if result.stdout.strip() else []
    except (ValueError, TypeError):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED') from None
    values = raw if isinstance(raw, list) else [raw]
    if not all(type(pid) is int and pid > 0 for pid in values):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    return set(values)


def verify_endpoint_owned(port, profile, *, find_pids, listeners=news_listener_pids):
    """A free-port observation alone is not authority to attach or close CDP."""
    own = set(find_pids(profile))
    listening = set(listeners(port))
    if not own or not listening or not listening <= own:
        raise RuntimeError('NEWS_CDP_ENDPOINT_NOT_OWNED')
    return True


def confirm_user_turn(page, *, event_id, revision, command_id, heartbeat,
                      timeout=90, clock=time.monotonic, sleep=time.sleep,
                      pages=None, on_match=None, on_observation=None,
                      allow_verified_home=False):
    """Find the exact sent turn among owned pages; never click or send here."""
    started = last_heartbeat = clock()
    while clock() - started < timeout:
        if clock() - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        candidates = [page] + (list(pages()) if pages else [])
        observed, matches, visited = [], {}, set()
        for candidate in candidates:
            if id(candidate) in visited:
                continue
            visited.add(id(candidate))
            try:
                url = candidate.url.split('?', 1)[0].split('#', 1)[0]
                users, answers = read_news_turns(candidate)
                identity = exact_bol_user_turn(candidate, users, answers,
                    event_id, revision, command_id,
                    allow_visible_fallback=allow_verified_home)
                observed.append({'url': url, 'user_turn_count': len(users),
                                 'assistant_turn_count': len(answers), 'exact_identity': identity})
                if identity and verified_chat_or_home(
                        url, allow_home=allow_verified_home and candidate is page):
                    # Pages, not URLs, are the identity-bearing targets. Two
                    # different tabs with the same URL are still ambiguous.
                    matches[id(candidate)] = (url, candidate)
            except Exception:
                observed.append({'inspection_failed': True})
        if on_observation:
            on_observation({'targets': observed[-12:]})
        if len(matches) > 1:
            raise RuntimeError('NEWS_MULTIPLE_MATCHING_CHATS_NO_RESEND')
        if matches:
            url, target = next(iter(matches.values()))
            if on_match:
                on_match(target)
            return url
        sleep(2)
    raise RuntimeError('NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND')


def capture_reply(page, *, event_id, revision, command_id, heartbeat,
                  timeout=300, clock=time.monotonic, sleep=time.sleep,
                  on_observation=None, allow_verified_home=False, continuation=False,
                  confirmed_chat_url=None):
    # ChatGPT can pause between research and the final JSON for minutes. A
    # partial idle bubble is not proof that its editorial reply has finished.
    incomplete_stable_limit = 240
    started = clock()
    last_heartbeat = started
    previous = ''
    previous_idle = False
    stable_since = started
    # Proven before capture on an owned tab; never trust a different chat.
    verified_route = (confirmed_chat_url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
                      if isinstance(confirmed_chat_url, str) else '')
    if not CHAT.fullmatch(verified_route):
        verified_route = ''
    while clock() - started < timeout:
        now = clock()
        if now - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        users, answers = read_news_turns(page)
        exact_identity = (exact_bol_continuation_turn(
            users, answers, event_id, revision, command_id)
            if continuation else exact_bol_user_turn(
                page, users, answers, event_id, revision, command_id,
                allow_visible_fallback=allow_verified_home))
        current_route = page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        if exact_identity and not continuation and CHAT.fullmatch(current_route):
            verified_route = current_route
        # ChatGPT may collapse or drop the user bubble while rendering an
        # answer. Only a missing/explicitly collapsed turn is eligible.
        collapsed_user = (not users or
                          (len(users) == 1 and users[0].strip().casefold() in
                           ('show more', 'ver más', 'mostrar más')))
        trusted_confirmation = bool(
            not continuation and not exact_identity and collapsed_user
            and verified_route and current_route == verified_route)
        if trusted_confirmation:
            exact_identity = True
        answer = answers[-1].strip() if answers else ''
        stop_visible = page.locator(STOP).count() > 0
        idle = not stop_visible
        if on_observation:
            # Content-free capture evidence stays in the private Windows
            # journal; no user prompt, draft, chat URL or article text.
            on_observation({'user_turn_count': len(users),
                            'assistant_turn_count': len(answers),
                            'exact_identity': exact_identity,
                            'trusted_route_bound': bool(verified_route and current_route == verified_route),
                            'used_confirmed_identity': trusted_confirmation,
                            'stop_visible': stop_visible,
                            'reply_chars': len(answer),
                            'has_begin': 'TTN2_EDITORIAL_BEGIN' in answer,
                            'has_end': 'TTN2_EDITORIAL_END' in answer,
                            'elapsed_seconds': int(now - started),
                            'stable_seconds': int(now - stable_since) if idle else 0})
        if exact_identity:
            if answer != previous or not idle or not previous_idle:
                previous, stable_since = answer, now
            elif verified_chat_or_home(page.url, allow_home=allow_verified_home):
                stable_for = now - stable_since
                if stable_for >= 6 and re.match(r'^\s*TTN2_EDITORIAL_BLOCKED\b', answer):
                    raise RuntimeError('NEWS_EDITORIAL_BLOCKED_NO_RESEND')
                if stable_for >= 6 and 'TTN2_EDITORIAL_BEGIN' in answer and 'TTN2_EDITORIAL_END' in answer:
                    return answer, page.url.split('?', 1)[0]
                if (stable_for >= 6 and allow_verified_home and answer and
                        'TTN2_EDITORIAL_BEGIN' not in answer and
                        'TTN2_EDITORIAL_END' not in answer):
                    # Manual BOL can now finish with one bare JSON object.
                    # Capture only a complete JSON document with the exact
                    # submitted identity; article/source validation follows.
                    candidate = answer.strip()
                    if candidate.startswith('```json'):
                        candidate = candidate[7:].strip()
                    if candidate.startswith('```'):
                        candidate = candidate[3:].strip()
                    if candidate.endswith('```'):
                        candidate = candidate[:-3].strip()
                    try:
                        bol_reply = json.loads(candidate)
                    except (ValueError, TypeError):
                        bol_reply = None
                    if (isinstance(bol_reply, dict) and
                            bol_reply.get('event_id') == event_id and
                            bol_reply.get('revision') == revision and
                            bol_reply.get('command_id') == command_id and
                            isinstance(bol_reply.get('articles'), list)):
                        return answer, page.url.split('?', 1)[0]
                if stable_for >= 6 and answer and 'TTN2_EDITORIAL_BEGIN' not in answer:
                    # V1-style result: the assistant researches and writes a
                    # small, complete editorial object without the old markers.
                    # Final identity/source/fact validation remains downstream.
                    from .editorial_contract_v2 import _json_reply, ContractError
                    try:
                        payload = _json_reply(answer)
                    except ContractError:
                        payload = None
                    if (isinstance(payload, dict) and
                            payload.get('event_id') == event_id and
                            payload.get('revision') == revision and
                            payload.get('command_id') == command_id and
                            all(key in payload for key in
                                ('title', 'factual_summary', 'explanation', 'source_evidence', 'tweet'))):
                        return answer, page.url.split('?', 1)[0]
                # Only report a persistent incomplete answer after a long
                # idle period. Never publish an unfinished draft or resend.
                if stable_for >= incomplete_stable_limit and answer and 'TTN2_EDITORIAL_END' not in answer:
                    raise RuntimeError('NEWS_EDITORIAL_INCOMPLETE_NO_RESEND')
            previous_idle = idle
        else:
            previous, previous_idle, stable_since = '', False, now
        sleep(2)
    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND')


class ChromeJob:
    def __init__(self, *, chrome, seed, profile, timeout=300):
        self.chrome, self.seed, self.profile = map(Path, (chrome, seed, profile))
        self.timeout = timeout
        self.process = self.browser = self.pw = self.hider = self.page = None
        self.composer = None
        # Native per-process argv inspection avoids the heavily contended
        # PowerShell/Get-CimInstance timeout seen with parallel news workers.
        self.find = chrome_profile_pids
        self.cleanup_verified = False
        self.sent = False
        self.port = None
        self.profile_owned = False
        self.startup_diagnostic = None
        self.chrome_log = None
        self.recovery_diagnostic = None
        self.capture_diagnostic = None
        self.confirmed_chat_url = None
        self.capture_refresh_attempted = False
        self.cleanup_diagnostic = None
        self.baseline_chat_urls = None
        self.chat_probe_pages = {}
        self.allow_verified_home = False
        self.fresh_chat_attempts = 0
        self.fresh_chat_diagnostic = 'NOT_STARTED'
        self.fresh_ui_signals = {}

    def open(self):
        if os.name != 'nt' or not self.chrome.is_file():
            raise RuntimeError('NEWS_WINDOWS_CHROME_REQUIRED')
        clone_job_profile(self.seed, self.profile, find_pids=self.find)
        self.profile_owned = True
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.port = port
        args = common('chrome_command_v2').command(self.chrome, self.profile, port,
                                                   headless=False, hidden=True)
        visibility = common('chrome_visibility_v2')
        self.profile.parent.mkdir(parents=True, exist_ok=True)
        self.chrome_log = (self.profile.parent / 'chrome.stderr.log').open('ab')
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL,
            stderr=self.chrome_log, startupinfo=visibility.startupinfo_hidden(),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.hider = visibility.V2WindowHider(lambda: self.find(self.profile),
                                             primary_pid=self.process.pid).start()
        endpoint = 'http://127.0.0.1:' + str(port)
        def probe():
            try:
                with urlopen(endpoint + '/json/version', timeout=2) as response:
                    json.load(response)
                return True
            except Exception:
                return False
        # A short-lived Windows launcher can hand Chrome to another process.
        # Reuse the proven trends startup boundary rather than treating poll()
        # alone as browser failure. CDP ownership is still checked below.
        startup = common('chrome_startup_v2')
        try:
            self.startup_diagnostic = startup.wait_for_cdp(self.process, probe,
                lambda: self.find(self.profile), attempts=45, delay=time.sleep)
        except startup.ChromeStartupError as exc:
            self.startup_diagnostic = {'launcher_code': self.process.poll(), 'ready': False,
                                       'reason': str(exc)}
            raise RuntimeError('NEWS_CHROME_STARTUP_UNAVAILABLE') from None
        verify_endpoint_owned(port, self.profile, find_pids=self.find)
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.connect_over_cdp(endpoint)
        # Always open a NEW tab in the cloned authenticated Chrome context.
        # Reusing a restored home tab can retain a stale, composer-less UI;
        # opening any prior /c/ conversation would be unsafe.
        context = self.browser.contexts[0]
        # This entire boundary is BEFORE send_intent. A transient unloaded or
        # redirected home tab can be discarded ONCE; never reuse an existing /c/
        # conversation and never send a prompt as part of the recovery.
        for attempt in range(2):
            self.fresh_chat_attempts = attempt + 1
            self.page = context.new_page()
            self.page.goto('https://chatgpt.com/', wait_until='domcontentloaded', timeout=60000)
            self.page.bring_to_front()
            self.composer, self.fresh_chat_diagnostic = wait_fresh_chat_composer(
                self.page, timeout=90,
                modern=bool(getattr(self, 'allow_verified_home', False)))
            self.fresh_ui_signals = read_fresh_ui_signals(self.page)
            if self.composer is not None:
                break
            if attempt == 0:
                # Only close the tab we just created in this disposable profile.
                self.page.close()
        if not authenticated_session(self.page):
            raise RuntimeError('NEWS_CHATGPT_AUTHENTICATED_ACCOUNT_REQUIRED')
        if self.composer is None or not image_fresh_chat_ready(self.page):
            if self.composer is not None:
                self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
            raise RuntimeError('NEWS_FRESH_CHAT_NOT_READY')
        self.fresh_chat_diagnostic = 'FRESH_CHAT_VERIFIED'
        self.hider.ensure_hidden()

    def send_once(self, prompt):
        if self.sent or self.composer is None:
            raise RuntimeError('NEWS_SEND_NOT_AUTHORIZED')
        # Target discovery must distinguish conversations already present in
        # the disposable profile from any conversation created by this Enter.
        self.baseline_chat_urls = owned_chat_target_urls(getattr(self, 'browser', None))
        self.sent = True  # Enter is never retried even if the transport raises.
        # Do not type into a stale tab whose route or user turns changed after
        # the original preflight. This is a fail-closed boundary, not a retry.
        if (getattr(self, 'allow_verified_home', False)
                and not image_fresh_chat_ready(self.page)):
            self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_AT_SEND'
            raise RuntimeError('NEWS_FRESH_CHAT_CHANGED_NO_SEND')
        self.page.bring_to_front()
        self.composer.fill(prompt)
        self.hider.ensure_hidden()  # Never press Enter with a visible own HWND.
        self.composer.press('Enter')

    def capture(self, event_id, revision, command_id, heartbeat):
        self.capture_diagnostic = None
        self.continuation_attempted = False
        self.continuation_sent = False
        self.capture_refresh_attempted = False
        def observe(observation):
            self.capture_diagnostic = observation
        try:
            return capture_reply(self.page, event_id=event_id, revision=revision,
                                 command_id=command_id, heartbeat=heartbeat, timeout=self.timeout,
                                 on_observation=observe,
                                 allow_verified_home=getattr(self, 'allow_verified_home', False),
                                 confirmed_chat_url=getattr(self, 'confirmed_chat_url', None))
        except RuntimeError as exc:
            # On an idle timeout, re-read the SAME proven chat once. No
            # message, publication or new conversation is sent or opened.
            observed = self.capture_diagnostic or {}
            route = self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
            if (str(exc) == 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'
                    and getattr(self, 'allow_verified_home', False)
                    and CHAT.fullmatch(route)
                    and observed.get('trusted_route_bound') is True
                    and observed.get('stop_visible') is False):
                self.capture_refresh_attempted = True
                try:
                    self.page.reload(wait_until='domcontentloaded', timeout=60000)
                    if self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/') != route:
                        raise RuntimeError('NEWS_CAPTURE_ROUTE_CHANGED_NO_RESEND')
                    return capture_reply(
                        self.page, event_id=event_id, revision=revision,
                        command_id=command_id, heartbeat=heartbeat,
                        timeout=120, on_observation=observe,
                        allow_verified_home=True, confirmed_chat_url=route)
                except Exception:
                    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND') from None
            # Only manual BOL, and only after a VERIFIED original user turn
            # received an idle incomplete assistant answer. NEVER resend the
            # original selection or start a new conversation.
            if (str(exc) != 'NEWS_EDITORIAL_INCOMPLETE_NO_RESEND'
                    or not getattr(self, 'allow_verified_home', False)):
                raise
        self.continuation_attempted = True
        users, answers = read_news_turns(self.page)
        if (not exact_bol_user_turn(self.page, users, answers,
                                   event_id, revision, command_id,
                                   allow_visible_fallback=True)
                or not answers or self.page.locator(STOP).count()
                or not verified_chat_or_home(self.page.url, allow_home=True)):
            raise RuntimeError('NEWS_CONTINUATION_UNSAFE_NO_RESEND')
        composer = None
        for selector in COMPOSERS:
            candidate = self.page.locator(selector).first
            if candidate.count() and candidate.is_visible() and candidate.is_enabled():
                composer = candidate
                break
        if composer is None:
            raise RuntimeError('NEWS_CONTINUATION_COMPOSER_UNAVAILABLE')
        marker = bol_continuation_marker(event_id, revision, command_id)
        prompt = (
            marker + "\n"
            "La respuesta anterior ha quedado incompleta. NO repitas la solicitud "
            "ni publiques nada. Termina la investigación pendiente en ESTA conversación. "
            "Responde con UN SOLO objeto JSON completo, sin marcadores ni Markdown, "
            "que empiece con { y termine con }. La identidad debe ser EXACTAMENTE: "
            + json.dumps({"event_id": event_id, "revision": revision,
                          "command_id": command_id}, ensure_ascii=False) +
            ". Incluye articles con un máximo de cuatro noticias nuevas, cada una "
            "contrastada con dos fuentes independientes HTTPS. Conserva los campos "
            "editoriales solicitados antes. Si no hay hechos nuevos que puedas "
            "verificar, contesta el JSON completo con articles: []. "
            "No menciones el marcador de continuación en la respuesta."
        )
        self.page.bring_to_front()
        composer.fill(prompt)
        self.hider.ensure_hidden()
        self.continuation_sent = True  # Never press Enter twice even on error.
        composer.press('Enter')
        return capture_reply(
            self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            timeout=min(self.timeout, 600), on_observation=observe,
            allow_verified_home=True, continuation=True)

    def confirm_submission(self, event_id, revision, command_id, heartbeat=lambda: None):
        def select(target):
            self.page = target
        def observe(diagnostic):
            # Private local journal only: never include chat URLs in GitHub errors.
            self.recovery_diagnostic = diagnostic
        def candidates():
            pages = [p for context in self.browser.contexts for p in context.pages]
            associated = {p.url.split('?', 1)[0].split('#', 1)[0] for p in pages}
            # ChatGPT can open a new CDP target before Playwright attaches it.
            # Probe only NEW exact conversation routes in our OWN Chrome, and
            # only by read-only navigation. Never resend or reopen old chats.
            currently_owned = owned_chat_target_urls(self.browser)
            new_urls = sorted(currently_owned - self.baseline_chat_urls) if (
                currently_owned is not None and self.baseline_chat_urls is not None) else []
            for url in new_urls[:4]:
                if url in associated or url in self.chat_probe_pages:
                    continue
                probe = self.browser.contexts[0].new_page()
                self.chat_probe_pages[url] = probe
                try:
                    probe.goto(url, wait_until='domcontentloaded', timeout=15000)
                except Exception:
                    # Its URL and user turn still require exact verification.
                    pass
                pages.append(probe)
            return pages
        url = confirm_user_turn(self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            pages=candidates,
            on_match=select, on_observation=observe,
            allow_verified_home=getattr(self, 'allow_verified_home', False))
        # In-memory trust anchor only. Never persist a private chat URL.
        canonical = url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        self.confirmed_chat_url = canonical if CHAT.fullmatch(canonical) else None
        return url

    def close(self):
        # Layer failures must never skip the exact-profile process cleanup.
        # In particular do not send Browser.close to a replacement endpoint.
        failures = []
        owned_endpoint = False
        try:
            if self.browser and self.port is not None:
                try:
                    owned_endpoint = verify_endpoint_owned(self.port, self.profile, find_pids=self.find)
                except Exception:
                    owned_endpoint = False
                if owned_endpoint:
                    try:
                        self.browser.new_browser_cdp_session().send('Browser.close')
                    except Exception:
                        pass  # exact-profile taskkill remains the fallback
        finally:
            try:
                if self.hider:
                    self.hider.stop()
            except Exception:
                failures.append('hider')
            try:
                if self.browser and owned_endpoint:
                    self.browser.close()
            except Exception:
                pass
            try:
                if self.pw:
                    self.pw.stop()
            except Exception:
                failures.append('playwright')
            try:
                if self.process:
                    try:
                        self.process.wait(timeout=7)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                    except Exception:
                        failures.append('process_wait')
            finally:
                if self.process or self.profile_owned:
                    # Windows may briefly refuse inspection while Chrome's
                    # process tree is exiting. Retry the SAME exact-profile
                    # cleaner once, and accept only its verified-empty result.
                    # Never infer success from taskkill's exit or a dead PID.
                    cleaner = common('chrome_cleanup_v2').cleanup_v2_profile
                    for attempt in range(2):
                        try:
                            cleanup = cleaner(lambda: self.find(self.profile))
                            self.cleanup_verified = cleanup.get('closed') is True
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1,
                                'verified': self.cleanup_verified,
                                'remaining_count': len(cleanup.get('remaining', []))}
                        except Exception as exc:
                            self.cleanup_verified = False
                            detail = str(exc)
                            code = detail if re.fullmatch(r'[A-Z][A-Z0-9_]+', detail) else type(exc).__name__.upper()
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1, 'verified': False,
                                'inspection_error': code}
                        if self.cleanup_verified:
                            break
                        if attempt == 0:
                            time.sleep(2)
                else:
                    # open() rejected before acquiring any profile/process.
                    self.cleanup_verified = True
        if not self.cleanup_verified:
            if getattr(self, 'chrome_log', None): self.chrome_log.close()
            raise RuntimeError('NEWS_OWN_CHROME_CLEANUP_UNVERIFIED')
        if getattr(self, 'chrome_log', None): self.chrome_log.close()
        # Never remove a pre-existing profile when open() rejected its reuse.
        if self.profile_owned and self.profile.exists():
            try:
                shutil.rmtree(self.profile)
            except Exception:
                raise RuntimeError('NEWS_OWN_PROFILE_CLEANUP_UNVERIFIED') from None
        if failures:
            raise RuntimeError('NEWS_BROWSER_RESOURCE_CLOSE_FAILED')

,
                            '', users[index]).strip()
            if (len(visible_user) < 30 or not visible_answer or
                    (bubble and not re.sub(r'\s+', ' ', visible_user).startswith(
                        re.sub(r'\s+', ' ', bubble)))):
                break
            parts.append((visible_user, visible_answer))
        if (len(parts) == 2
                and 'TTN2_BOL_PROOF ' in parts[0][0]
                and 'TTN2_BOL_CONTINUE_' in parts[1][0]
                and not any('TTN2_BOL_CONTINUE_' in reply for _, reply in parts)
                and not re.search(
                    r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*
    if not role_users and re.search(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            body[:user_markers[0].start()]):
        # An assistant can quote a forged "You said" label. It must never
        # establish submission identity from a marker inside assistant prose.
        return users, answers
    footers = ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
               'Latest response', 'Última respuesta')

    def without_footer(value):
        for footer in footers:
            if footer in value:
                value = value.split(footer, 1)[0]
        return value.strip()

    # A role-verified user turn is authoritative. Search from newest to oldest,
    # requiring one complete matching user/assistant pair inside its bounds.
    for index in reversed(range(len(user_markers))):
        start = user_markers[index].end()
        limit = user_markers[index + 1].start() if index + 1 < len(user_markers) else len(body)
        section = body[start:limit]
        assistants = list(re.finditer(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            section))
        # Research may run longer than submission confirmation. The lone
        # visible user turn is enough to bind the *send* before any assistant
        # bubble exists; it is never evidence of a completed reply.
        if not assistants and not role_users and len(user_markers) == 1 and len(users) <= 1:
            visible_user = without_footer(section)
            if len(visible_user) >= 30:
                return [visible_user], answers
        if len(assistants) != 1:
            continue
        assistant = assistants[0]
        visible_user = section[:assistant.start()].strip()
        if len(visible_user) < 30:
            continue
        # A true role-user is authoritative and a mismatch must fail closed.
        # A non-role bubble may be truncated and is not allowed to veto the
        # identity-bearing visible prompt. Multiple bubbles remain ambiguous.
        if role_users and not (len(role_users) == 1 and
                               any(visible_user in user or user in visible_user
                                   for user in role_users)):
            continue
        if not role_users and len(users) > 1:
            continue
        response = without_footer(section[assistant.end():])
        if response:
            return [visible_user], answers or [response]
        return [visible_user], answers
    return users, answers


def fresh_turn(user_turns, event_id, revision, command_id):
    # An owned, initially empty tab can expose an unrelated earlier user
    # node after ChatGPT moves the submitted message to its conversation.
    # Bind only a UNIQUE exact identity in the LAST user turn. Never select
    # an earlier turn followed by a different message, or duplicated sends.
    short_proof = bol_identity_proof(event_id, revision, command_id)
    matched = [index for index, text in enumerate(user_turns)
               if short_proof in text or (event_id in text and command_id in text
                   and re.search(r'"revision"\s*:\s*' + str(revision) + r'\s*[,}]', text))]
    return len(matched) == 1 and matched[0] == len(user_turns) - 1


def visible_bol_last_user_turn(page, users, answers, event_id, revision, command_id):
    """Recover an exact BOL proof from a clipped *last user* bubble.

    The visible transcript can carry the full first line while role text is
    collapsed. Require a matching prefix in the last role user, one exact
    proof in the latest visible user section and no assistant echo. This is
    deliberately unavailable to legacy News and never trusts assistant text.
    """
    if not users or len(users) > 2:
        return False
    proof = bol_identity_proof(event_id, revision, command_id)
    if any(proof in answer for answer in answers):
        return False
    try:
        body = '\n' + page.locator('body').inner_text(timeout=4500)
    except Exception:
        return False
    markers = list(re.finditer(r'(?m)^\s*(?:You said|Tú dijiste|Has dicho):\s*$', body))
    if not markers:
        return False
    visible = body[markers[-1].end():]
    assistant = re.search(
        r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
        visible)
    if assistant:
        visible = visible[:assistant.start()]
    for footer in ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
                   'Latest response', 'Última respuesta'):
        visible = visible.split(footer, 1)[0]
    visible = visible.strip()
    if body.count(proof) != 1 or not fresh_turn([visible], event_id, revision, command_id):
        return False
    clipped = re.sub(r'(?i)\b(?:show more|ver más|mostrar más)\b.*$', '',
                     users[-1]).strip()
    normalize = lambda value: re.sub(r'\s+', ' ', value).strip()
    clipped, full = normalize(clipped), normalize(visible)
    return len(clipped) >= 12 and full.startswith(clipped)


def exact_bol_user_turn(page, users, answers, event_id, revision, command_id,
                        *, allow_visible_fallback=False):
    if fresh_turn(users, event_id, revision, command_id):
        return True
    return bool(allow_visible_fallback and visible_bol_last_user_turn(
        page, users, answers, event_id, revision, command_id))


def bol_continuation_marker(event_id, revision, command_id):
    """One distinct recovery proof for the SAME verified BOL conversation."""
    digest = hashlib.sha256(
        f"{event_id}|{revision}|{command_id}|single-continuation-v1".encode()
    ).hexdigest()[:32]
    return "TTN2_BOL_CONTINUE_" + digest


def exact_bol_continuation_turn(users, answers, event_id, revision, command_id):
    """Require original confirmed user turn followed by exactly one owned follow-up.

    Never treat assistant echoes as a new user turn or accept an old response
    before the assistant has answered the follow-up.
    """
    marker = bol_continuation_marker(event_id, revision, command_id)
    return (2 <= len(users) <= 3 and len(answers) >= 2
            and fresh_turn(users[:-1], event_id, revision, command_id)
            and sum(marker in user for user in users) == 1
            and marker in users[-1]
            and not any(marker in reply for reply in answers))


def verified_chat_or_home(url, *, allow_home=False):
    """A BOL-bound user turn may precede ChatGPT's permanent conversation URL.

    Only our own chatgpt.com fresh page or GPT landing page is eligible;
    identity is still proven separately from the actual user turn. Legacy
    News V2 keeps the stricter permanent-conversation requirement.
    """
    try:
        location = urlsplit(url)
    except (TypeError, ValueError):
        return False
    if location.scheme != 'https' or location.netloc != 'chatgpt.com':
        return False
    path = location.path.rstrip('/') or '/'
    if CHAT.fullmatch('https://chatgpt.com' + path):
        return True
    return bool(allow_home and (path == '/' or re.fullmatch(r'/g/[A-Za-z0-9_-]+', path)))


def owned_chat_target_urls(browser):
    """Inspect this Chrome's CDP page targets; never trust page titles or text."""
    session = None
    try:
        session = browser.new_browser_cdp_session()
        targets = session.send('Target.getTargets').get('targetInfos', [])
        return {url for target in targets if target.get('type') == 'page'
                for url in [target.get('url', '').split('?', 1)[0].split('#', 1)[0]]
                if CHAT.fullmatch(url)}
    except Exception:
        # Unknown baseline is NOT an empty baseline: never reopen old chats
        # as if they were freshly created by this send.
        return None
    finally:
        if session is not None:
            try:
                session.detach()
            except Exception:
                pass


def fresh_home_page(context):
    """Reuse only an empty ChatGPT home tab, as Trends V2 does."""
    for page in context.pages:
        try:
            if (page.url.split('?', 1)[0].rstrip('/') == 'https://chatgpt.com'
                    and page.locator('[data-message-author-role="user"]').count() == 0):
                return page
        except Exception:
            continue
    return None


def image_fresh_chat_ready(page):
    """A new image tab can land on a GPT home route, never an old chat.

    Trends creates a new page instead of reusing a restored tab. Keep that
    behavior for News images while refusing another origin or any /c/ route.
    """
    try:
        location = urlsplit(page.url)
        if location.scheme != 'https' or location.netloc != 'chatgpt.com':
            return False
        if re.search(r'(^|/)c/', location.path):
            return False
        return page.locator('[data-message-author-role="user"]').count() == 0
    except Exception:
        return False


def read_fresh_ui_signals(page):
    """Return ONLY safe, aggregate DOM facts; never content, URLs or auth data."""
    try:
        info = page.evaluate("""() => ({
            dom_complete: document.readyState === 'complete',
            app_shell: Boolean(document.querySelector('main')),
            legacy_editor: Boolean(document.querySelector(
                '#prompt-textarea,[data-testid="prompt-textarea"]')),
            modern_editor: Boolean(document.querySelector(
                '[data-composer-input] [contenteditable="true"],'
                + '[data-composer-input][contenteditable="true"]')),
            any_editable: Boolean(document.querySelector(
                '[contenteditable="true"],textarea')),
            login_ui: Boolean(document.querySelector(
                'a[href*="/auth/login"],button[data-testid="login-button"]')),
            challenge_ui: Boolean(document.querySelector(
                '#challenge-running,.cf-turnstile,[data-testid="challenge"]'))
        })""")
        if isinstance(info, dict):
            allowed = ('dom_complete', 'app_shell', 'legacy_editor',
                       'modern_editor', 'any_editable', 'login_ui', 'challenge_ui')
            return {key: info[key] for key in allowed if type(info.get(key)) is bool}
    except Exception:
        pass
    return {}


def wait_fresh_chat_composer(page, *, timeout=90, clock=time.monotonic,
                             sleep=time.sleep, modern=False):
    """Wait until a brand-new chat is BOTH empty and writable.

    A composer that appears during a redirect is not enough: require the
    *same* tab still has no user turns when the composer becomes ready.
    No conversation is sent or reopened by this preflight.
    """
    deadline = clock() + timeout
    reason = 'COMPOSER_MISSING'
    while clock() < deadline:
        if not image_fresh_chat_ready(page):
            reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
        else:
            reason = 'COMPOSER_MISSING'
            selectors = COMPOSERS + BOL_MODERN_COMPOSERS if modern else COMPOSERS
            for selector in selectors:
                try:
                    candidate = page.locator(selector).first
                    if (candidate.count() and candidate.is_visible()
                            and candidate.is_enabled()):
                        if image_fresh_chat_ready(page):
                            return candidate, 'FRESH_CHAT_VERIFIED'
                        reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
                        break
                except Exception:
                    # ChatGPT may redraw its composer during navigation.
                    reason = 'COMPOSER_INSPECTION_UNAVAILABLE'
        sleep(2)
    return None, reason


def authenticated_session(page):
    """Return only a boolean: never transfer session objects/tokens to Python."""
    try:
        status = page.evaluate(AUTHENTICATED_SESSION)
    except Exception:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE') from None
    if status is None:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE')
    return status is True


def listener_process_ids(port, *, runner=subprocess.run):
    """Read the Windows PIDs serving this exact IPv4 loopback CDP endpoint."""
    if type(port) is not int or not 1024 <= port <= 65535 or port in (9223, 9234):
        raise RuntimeError('NEWS_CDP_PORT_INVALID')
    script = ('$ErrorActionPreference="Stop"; @(' +
        'Get-NetTCPConnection -State Listen -LocalPort ' + str(port) +
        ' -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -in @("127.0.0.1","0.0.0.0") } | ' +
        'Select-Object -ExpandProperty OwningProcess -Unique) | ConvertTo-Json -Compress')
    result = runner(['powershell.exe', '-NoProfile', '-Command', script],
        capture_output=True, text=True, timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    try:
        raw = json.loads(result.stdout.strip()) if result.stdout.strip() else []
    except (ValueError, TypeError):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED') from None
    values = raw if isinstance(raw, list) else [raw]
    if not all(type(pid) is int and pid > 0 for pid in values):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    return set(values)


def verify_endpoint_owned(port, profile, *, find_pids, listeners=news_listener_pids):
    """A free-port observation alone is not authority to attach or close CDP."""
    own = set(find_pids(profile))
    listening = set(listeners(port))
    if not own or not listening or not listening <= own:
        raise RuntimeError('NEWS_CDP_ENDPOINT_NOT_OWNED')
    return True


def confirm_user_turn(page, *, event_id, revision, command_id, heartbeat,
                      timeout=90, clock=time.monotonic, sleep=time.sleep,
                      pages=None, on_match=None, on_observation=None,
                      allow_verified_home=False):
    """Find the exact sent turn among owned pages; never click or send here."""
    started = last_heartbeat = clock()
    while clock() - started < timeout:
        if clock() - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        candidates = [page] + (list(pages()) if pages else [])
        observed, matches, visited = [], {}, set()
        for candidate in candidates:
            if id(candidate) in visited:
                continue
            visited.add(id(candidate))
            try:
                url = candidate.url.split('?', 1)[0].split('#', 1)[0]
                users, answers = read_news_turns(candidate)
                identity = exact_bol_user_turn(candidate, users, answers,
                    event_id, revision, command_id,
                    allow_visible_fallback=allow_verified_home)
                observed.append({'url': url, 'user_turn_count': len(users),
                                 'assistant_turn_count': len(answers), 'exact_identity': identity})
                if identity and verified_chat_or_home(
                        url, allow_home=allow_verified_home and candidate is page):
                    # Pages, not URLs, are the identity-bearing targets. Two
                    # different tabs with the same URL are still ambiguous.
                    matches[id(candidate)] = (url, candidate)
            except Exception:
                observed.append({'inspection_failed': True})
        if on_observation:
            on_observation({'targets': observed[-12:]})
        if len(matches) > 1:
            raise RuntimeError('NEWS_MULTIPLE_MATCHING_CHATS_NO_RESEND')
        if matches:
            url, target = next(iter(matches.values()))
            if on_match:
                on_match(target)
            return url
        sleep(2)
    raise RuntimeError('NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND')


def capture_reply(page, *, event_id, revision, command_id, heartbeat,
                  timeout=300, clock=time.monotonic, sleep=time.sleep,
                  on_observation=None, allow_verified_home=False, continuation=False,
                  confirmed_chat_url=None):
    # ChatGPT can pause between research and the final JSON for minutes. A
    # partial idle bubble is not proof that its editorial reply has finished.
    incomplete_stable_limit = 240
    started = clock()
    last_heartbeat = started
    previous = ''
    previous_idle = False
    stable_since = started
    # Proven before capture on an owned tab; never trust a different chat.
    verified_route = (confirmed_chat_url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
                      if isinstance(confirmed_chat_url, str) else '')
    if not CHAT.fullmatch(verified_route):
        verified_route = ''
    while clock() - started < timeout:
        now = clock()
        if now - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        users, answers = read_news_turns(page)
        exact_identity = (exact_bol_continuation_turn(
            users, answers, event_id, revision, command_id)
            if continuation else exact_bol_user_turn(
                page, users, answers, event_id, revision, command_id,
                allow_visible_fallback=allow_verified_home))
        current_route = page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        if exact_identity and not continuation and CHAT.fullmatch(current_route):
            verified_route = current_route
        # ChatGPT may collapse or drop the user bubble while rendering an
        # answer. Only a missing/explicitly collapsed turn is eligible.
        collapsed_user = (not users or
                          (len(users) == 1 and users[0].strip().casefold() in
                           ('show more', 'ver más', 'mostrar más')))
        trusted_confirmation = bool(
            not continuation and not exact_identity and collapsed_user
            and verified_route and current_route == verified_route)
        if trusted_confirmation:
            exact_identity = True
        answer = answers[-1].strip() if answers else ''
        stop_visible = page.locator(STOP).count() > 0
        idle = not stop_visible
        if on_observation:
            # Content-free capture evidence stays in the private Windows
            # journal; no user prompt, draft, chat URL or article text.
            on_observation({'user_turn_count': len(users),
                            'assistant_turn_count': len(answers),
                            'exact_identity': exact_identity,
                            'trusted_route_bound': bool(verified_route and current_route == verified_route),
                            'used_confirmed_identity': trusted_confirmation,
                            'stop_visible': stop_visible,
                            'reply_chars': len(answer),
                            'has_begin': 'TTN2_EDITORIAL_BEGIN' in answer,
                            'has_end': 'TTN2_EDITORIAL_END' in answer,
                            'elapsed_seconds': int(now - started),
                            'stable_seconds': int(now - stable_since) if idle else 0})
        if exact_identity:
            if answer != previous or not idle or not previous_idle:
                previous, stable_since = answer, now
            elif verified_chat_or_home(page.url, allow_home=allow_verified_home):
                stable_for = now - stable_since
                if stable_for >= 6 and re.match(r'^\s*TTN2_EDITORIAL_BLOCKED\b', answer):
                    raise RuntimeError('NEWS_EDITORIAL_BLOCKED_NO_RESEND')
                if stable_for >= 6 and 'TTN2_EDITORIAL_BEGIN' in answer and 'TTN2_EDITORIAL_END' in answer:
                    return answer, page.url.split('?', 1)[0]
                if (stable_for >= 6 and allow_verified_home and answer and
                        'TTN2_EDITORIAL_BEGIN' not in answer and
                        'TTN2_EDITORIAL_END' not in answer):
                    # Manual BOL can now finish with one bare JSON object.
                    # Capture only a complete JSON document with the exact
                    # submitted identity; article/source validation follows.
                    candidate = answer.strip()
                    if candidate.startswith('```json'):
                        candidate = candidate[7:].strip()
                    if candidate.startswith('```'):
                        candidate = candidate[3:].strip()
                    if candidate.endswith('```'):
                        candidate = candidate[:-3].strip()
                    try:
                        bol_reply = json.loads(candidate)
                    except (ValueError, TypeError):
                        bol_reply = None
                    if (isinstance(bol_reply, dict) and
                            bol_reply.get('event_id') == event_id and
                            bol_reply.get('revision') == revision and
                            bol_reply.get('command_id') == command_id and
                            isinstance(bol_reply.get('articles'), list)):
                        return answer, page.url.split('?', 1)[0]
                if stable_for >= 6 and answer and 'TTN2_EDITORIAL_BEGIN' not in answer:
                    # V1-style result: the assistant researches and writes a
                    # small, complete editorial object without the old markers.
                    # Final identity/source/fact validation remains downstream.
                    from .editorial_contract_v2 import _json_reply, ContractError
                    try:
                        payload = _json_reply(answer)
                    except ContractError:
                        payload = None
                    if (isinstance(payload, dict) and
                            payload.get('event_id') == event_id and
                            payload.get('revision') == revision and
                            payload.get('command_id') == command_id and
                            all(key in payload for key in
                                ('title', 'factual_summary', 'explanation', 'source_evidence', 'tweet'))):
                        return answer, page.url.split('?', 1)[0]
                # Only report a persistent incomplete answer after a long
                # idle period. Never publish an unfinished draft or resend.
                if stable_for >= incomplete_stable_limit and answer and 'TTN2_EDITORIAL_END' not in answer:
                    raise RuntimeError('NEWS_EDITORIAL_INCOMPLETE_NO_RESEND')
            previous_idle = idle
        else:
            previous, previous_idle, stable_since = '', False, now
        sleep(2)
    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND')


class ChromeJob:
    def __init__(self, *, chrome, seed, profile, timeout=300):
        self.chrome, self.seed, self.profile = map(Path, (chrome, seed, profile))
        self.timeout = timeout
        self.process = self.browser = self.pw = self.hider = self.page = None
        self.composer = None
        # Native per-process argv inspection avoids the heavily contended
        # PowerShell/Get-CimInstance timeout seen with parallel news workers.
        self.find = chrome_profile_pids
        self.cleanup_verified = False
        self.sent = False
        self.port = None
        self.profile_owned = False
        self.startup_diagnostic = None
        self.chrome_log = None
        self.recovery_diagnostic = None
        self.capture_diagnostic = None
        self.confirmed_chat_url = None
        self.capture_refresh_attempted = False
        self.cleanup_diagnostic = None
        self.baseline_chat_urls = None
        self.chat_probe_pages = {}
        self.allow_verified_home = False
        self.fresh_chat_attempts = 0
        self.fresh_chat_diagnostic = 'NOT_STARTED'
        self.fresh_ui_signals = {}

    def open(self):
        if os.name != 'nt' or not self.chrome.is_file():
            raise RuntimeError('NEWS_WINDOWS_CHROME_REQUIRED')
        clone_job_profile(self.seed, self.profile, find_pids=self.find)
        self.profile_owned = True
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.port = port
        args = common('chrome_command_v2').command(self.chrome, self.profile, port,
                                                   headless=False, hidden=True)
        visibility = common('chrome_visibility_v2')
        self.profile.parent.mkdir(parents=True, exist_ok=True)
        self.chrome_log = (self.profile.parent / 'chrome.stderr.log').open('ab')
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL,
            stderr=self.chrome_log, startupinfo=visibility.startupinfo_hidden(),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.hider = visibility.V2WindowHider(lambda: self.find(self.profile),
                                             primary_pid=self.process.pid).start()
        endpoint = 'http://127.0.0.1:' + str(port)
        def probe():
            try:
                with urlopen(endpoint + '/json/version', timeout=2) as response:
                    json.load(response)
                return True
            except Exception:
                return False
        # A short-lived Windows launcher can hand Chrome to another process.
        # Reuse the proven trends startup boundary rather than treating poll()
        # alone as browser failure. CDP ownership is still checked below.
        startup = common('chrome_startup_v2')
        try:
            self.startup_diagnostic = startup.wait_for_cdp(self.process, probe,
                lambda: self.find(self.profile), attempts=45, delay=time.sleep)
        except startup.ChromeStartupError as exc:
            self.startup_diagnostic = {'launcher_code': self.process.poll(), 'ready': False,
                                       'reason': str(exc)}
            raise RuntimeError('NEWS_CHROME_STARTUP_UNAVAILABLE') from None
        verify_endpoint_owned(port, self.profile, find_pids=self.find)
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.connect_over_cdp(endpoint)
        # Always open a NEW tab in the cloned authenticated Chrome context.
        # Reusing a restored home tab can retain a stale, composer-less UI;
        # opening any prior /c/ conversation would be unsafe.
        context = self.browser.contexts[0]
        # This entire boundary is BEFORE send_intent. A transient unloaded or
        # redirected home tab can be discarded ONCE; never reuse an existing /c/
        # conversation and never send a prompt as part of the recovery.
        for attempt in range(2):
            self.fresh_chat_attempts = attempt + 1
            self.page = context.new_page()
            self.page.goto('https://chatgpt.com/', wait_until='domcontentloaded', timeout=60000)
            self.page.bring_to_front()
            self.composer, self.fresh_chat_diagnostic = wait_fresh_chat_composer(
                self.page, timeout=90,
                modern=bool(getattr(self, 'allow_verified_home', False)))
            self.fresh_ui_signals = read_fresh_ui_signals(self.page)
            if self.composer is not None:
                break
            if attempt == 0:
                # Only close the tab we just created in this disposable profile.
                self.page.close()
        if not authenticated_session(self.page):
            raise RuntimeError('NEWS_CHATGPT_AUTHENTICATED_ACCOUNT_REQUIRED')
        if self.composer is None or not image_fresh_chat_ready(self.page):
            if self.composer is not None:
                self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
            raise RuntimeError('NEWS_FRESH_CHAT_NOT_READY')
        self.fresh_chat_diagnostic = 'FRESH_CHAT_VERIFIED'
        self.hider.ensure_hidden()

    def send_once(self, prompt):
        if self.sent or self.composer is None:
            raise RuntimeError('NEWS_SEND_NOT_AUTHORIZED')
        # Target discovery must distinguish conversations already present in
        # the disposable profile from any conversation created by this Enter.
        self.baseline_chat_urls = owned_chat_target_urls(getattr(self, 'browser', None))
        self.sent = True  # Enter is never retried even if the transport raises.
        # Do not type into a stale tab whose route or user turns changed after
        # the original preflight. This is a fail-closed boundary, not a retry.
        if (getattr(self, 'allow_verified_home', False)
                and not image_fresh_chat_ready(self.page)):
            self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_AT_SEND'
            raise RuntimeError('NEWS_FRESH_CHAT_CHANGED_NO_SEND')
        self.page.bring_to_front()
        self.composer.fill(prompt)
        self.hider.ensure_hidden()  # Never press Enter with a visible own HWND.
        self.composer.press('Enter')

    def capture(self, event_id, revision, command_id, heartbeat):
        self.capture_diagnostic = None
        self.continuation_attempted = False
        self.continuation_sent = False
        self.capture_refresh_attempted = False
        def observe(observation):
            self.capture_diagnostic = observation
        try:
            return capture_reply(self.page, event_id=event_id, revision=revision,
                                 command_id=command_id, heartbeat=heartbeat, timeout=self.timeout,
                                 on_observation=observe,
                                 allow_verified_home=getattr(self, 'allow_verified_home', False),
                                 confirmed_chat_url=getattr(self, 'confirmed_chat_url', None))
        except RuntimeError as exc:
            # On an idle timeout, re-read the SAME proven chat once. No
            # message, publication or new conversation is sent or opened.
            observed = self.capture_diagnostic or {}
            route = self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
            if (str(exc) == 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'
                    and getattr(self, 'allow_verified_home', False)
                    and CHAT.fullmatch(route)
                    and observed.get('trusted_route_bound') is True
                    and observed.get('stop_visible') is False):
                self.capture_refresh_attempted = True
                try:
                    self.page.reload(wait_until='domcontentloaded', timeout=60000)
                    if self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/') != route:
                        raise RuntimeError('NEWS_CAPTURE_ROUTE_CHANGED_NO_RESEND')
                    return capture_reply(
                        self.page, event_id=event_id, revision=revision,
                        command_id=command_id, heartbeat=heartbeat,
                        timeout=120, on_observation=observe,
                        allow_verified_home=True, confirmed_chat_url=route)
                except Exception:
                    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND') from None
            # Only manual BOL, and only after a VERIFIED original user turn
            # received an idle incomplete assistant answer. NEVER resend the
            # original selection or start a new conversation.
            if (str(exc) != 'NEWS_EDITORIAL_INCOMPLETE_NO_RESEND'
                    or not getattr(self, 'allow_verified_home', False)):
                raise
        self.continuation_attempted = True
        users, answers = read_news_turns(self.page)
        if (not exact_bol_user_turn(self.page, users, answers,
                                   event_id, revision, command_id,
                                   allow_visible_fallback=True)
                or not answers or self.page.locator(STOP).count()
                or not verified_chat_or_home(self.page.url, allow_home=True)):
            raise RuntimeError('NEWS_CONTINUATION_UNSAFE_NO_RESEND')
        composer = None
        for selector in COMPOSERS:
            candidate = self.page.locator(selector).first
            if candidate.count() and candidate.is_visible() and candidate.is_enabled():
                composer = candidate
                break
        if composer is None:
            raise RuntimeError('NEWS_CONTINUATION_COMPOSER_UNAVAILABLE')
        marker = bol_continuation_marker(event_id, revision, command_id)
        prompt = (
            marker + "\n"
            "La respuesta anterior ha quedado incompleta. NO repitas la solicitud "
            "ni publiques nada. Termina la investigación pendiente en ESTA conversación. "
            "Responde con UN SOLO objeto JSON completo, sin marcadores ni Markdown, "
            "que empiece con { y termine con }. La identidad debe ser EXACTAMENTE: "
            + json.dumps({"event_id": event_id, "revision": revision,
                          "command_id": command_id}, ensure_ascii=False) +
            ". Incluye articles con un máximo de cuatro noticias nuevas, cada una "
            "contrastada con dos fuentes independientes HTTPS. Conserva los campos "
            "editoriales solicitados antes. Si no hay hechos nuevos que puedas "
            "verificar, contesta el JSON completo con articles: []. "
            "No menciones el marcador de continuación en la respuesta."
        )
        self.page.bring_to_front()
        composer.fill(prompt)
        self.hider.ensure_hidden()
        self.continuation_sent = True  # Never press Enter twice even on error.
        composer.press('Enter')
        return capture_reply(
            self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            timeout=min(self.timeout, 600), on_observation=observe,
            allow_verified_home=True, continuation=True)

    def confirm_submission(self, event_id, revision, command_id, heartbeat=lambda: None):
        def select(target):
            self.page = target
        def observe(diagnostic):
            # Private local journal only: never include chat URLs in GitHub errors.
            self.recovery_diagnostic = diagnostic
        def candidates():
            pages = [p for context in self.browser.contexts for p in context.pages]
            associated = {p.url.split('?', 1)[0].split('#', 1)[0] for p in pages}
            # ChatGPT can open a new CDP target before Playwright attaches it.
            # Probe only NEW exact conversation routes in our OWN Chrome, and
            # only by read-only navigation. Never resend or reopen old chats.
            currently_owned = owned_chat_target_urls(self.browser)
            new_urls = sorted(currently_owned - self.baseline_chat_urls) if (
                currently_owned is not None and self.baseline_chat_urls is not None) else []
            for url in new_urls[:4]:
                if url in associated or url in self.chat_probe_pages:
                    continue
                probe = self.browser.contexts[0].new_page()
                self.chat_probe_pages[url] = probe
                try:
                    probe.goto(url, wait_until='domcontentloaded', timeout=15000)
                except Exception:
                    # Its URL and user turn still require exact verification.
                    pass
                pages.append(probe)
            return pages
        url = confirm_user_turn(self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            pages=candidates,
            on_match=select, on_observation=observe,
            allow_verified_home=getattr(self, 'allow_verified_home', False))
        # In-memory trust anchor only. Never persist a private chat URL.
        canonical = url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        self.confirmed_chat_url = canonical if CHAT.fullmatch(canonical) else None
        return url

    def close(self):
        # Layer failures must never skip the exact-profile process cleanup.
        # In particular do not send Browser.close to a replacement endpoint.
        failures = []
        owned_endpoint = False
        try:
            if self.browser and self.port is not None:
                try:
                    owned_endpoint = verify_endpoint_owned(self.port, self.profile, find_pids=self.find)
                except Exception:
                    owned_endpoint = False
                if owned_endpoint:
                    try:
                        self.browser.new_browser_cdp_session().send('Browser.close')
                    except Exception:
                        pass  # exact-profile taskkill remains the fallback
        finally:
            try:
                if self.hider:
                    self.hider.stop()
            except Exception:
                failures.append('hider')
            try:
                if self.browser and owned_endpoint:
                    self.browser.close()
            except Exception:
                pass
            try:
                if self.pw:
                    self.pw.stop()
            except Exception:
                failures.append('playwright')
            try:
                if self.process:
                    try:
                        self.process.wait(timeout=7)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                    except Exception:
                        failures.append('process_wait')
            finally:
                if self.process or self.profile_owned:
                    # Windows may briefly refuse inspection while Chrome's
                    # process tree is exiting. Retry the SAME exact-profile
                    # cleaner once, and accept only its verified-empty result.
                    # Never infer success from taskkill's exit or a dead PID.
                    cleaner = common('chrome_cleanup_v2').cleanup_v2_profile
                    for attempt in range(2):
                        try:
                            cleanup = cleaner(lambda: self.find(self.profile))
                            self.cleanup_verified = cleanup.get('closed') is True
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1,
                                'verified': self.cleanup_verified,
                                'remaining_count': len(cleanup.get('remaining', []))}
                        except Exception as exc:
                            self.cleanup_verified = False
                            detail = str(exc)
                            code = detail if re.fullmatch(r'[A-Z][A-Z0-9_]+', detail) else type(exc).__name__.upper()
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1, 'verified': False,
                                'inspection_error': code}
                        if self.cleanup_verified:
                            break
                        if attempt == 0:
                            time.sleep(2)
                else:
                    # open() rejected before acquiring any profile/process.
                    self.cleanup_verified = True
        if not self.cleanup_verified:
            if getattr(self, 'chrome_log', None): self.chrome_log.close()
            raise RuntimeError('NEWS_OWN_CHROME_CLEANUP_UNVERIFIED')
        if getattr(self, 'chrome_log', None): self.chrome_log.close()
        # Never remove a pre-existing profile when open() rejected its reuse.
        if self.profile_owned and self.profile.exists():
            try:
                shutil.rmtree(self.profile)
            except Exception:
                raise RuntimeError('NEWS_OWN_PROFILE_CLEANUP_UNVERIFIED') from None
        if failures:
            raise RuntimeError('NEWS_BROWSER_RESOURCE_CLOSE_FAILED')

,
                    body[:user_markers[0].start()])):
            return [user for user, _ in parts], [
                reply.split('ChatGPT can make mistakes.', 1)[0].split(
                    'ChatGPT puede cometer errores.', 1)[0].split(
                    'Latest response', 1)[0].split('Última respuesta', 1)[0].strip()
                for _, reply in parts]
    # Without role-verified user nodes, a single pair is still safe. Multiple
    # unverified labels may be assistant quotations or unrelated sidebar UI.
    if not user_markers or (not role_users and len(user_markers) != 1):
        return users, answers
    if not role_users and re.search(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            body[:user_markers[0].start()]):
        # An assistant can quote a forged "You said" label. It must never
        # establish submission identity from a marker inside assistant prose.
        return users, answers
    footers = ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
               'Latest response', 'Última respuesta')

    def without_footer(value):
        for footer in footers:
            if footer in value:
                value = value.split(footer, 1)[0]
        return value.strip()

    # A role-verified user turn is authoritative. Search from newest to oldest,
    # requiring one complete matching user/assistant pair inside its bounds.
    for index in reversed(range(len(user_markers))):
        start = user_markers[index].end()
        limit = user_markers[index + 1].start() if index + 1 < len(user_markers) else len(body)
        section = body[start:limit]
        assistants = list(re.finditer(
            r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
            section))
        # Research may run longer than submission confirmation. The lone
        # visible user turn is enough to bind the *send* before any assistant
        # bubble exists; it is never evidence of a completed reply.
        if not assistants and not role_users and len(user_markers) == 1 and len(users) <= 1:
            visible_user = without_footer(section)
            if len(visible_user) >= 30:
                return [visible_user], answers
        if len(assistants) != 1:
            continue
        assistant = assistants[0]
        visible_user = section[:assistant.start()].strip()
        if len(visible_user) < 30:
            continue
        # A true role-user is authoritative and a mismatch must fail closed.
        # A non-role bubble may be truncated and is not allowed to veto the
        # identity-bearing visible prompt. Multiple bubbles remain ambiguous.
        if role_users and not (len(role_users) == 1 and
                               any(visible_user in user or user in visible_user
                                   for user in role_users)):
            continue
        if not role_users and len(users) > 1:
            continue
        response = without_footer(section[assistant.end():])
        if response:
            return [visible_user], answers or [response]
        return [visible_user], answers
    return users, answers


def fresh_turn(user_turns, event_id, revision, command_id):
    # An owned, initially empty tab can expose an unrelated earlier user
    # node after ChatGPT moves the submitted message to its conversation.
    # Bind only a UNIQUE exact identity in the LAST user turn. Never select
    # an earlier turn followed by a different message, or duplicated sends.
    short_proof = bol_identity_proof(event_id, revision, command_id)
    matched = [index for index, text in enumerate(user_turns)
               if short_proof in text or (event_id in text and command_id in text
                   and re.search(r'"revision"\s*:\s*' + str(revision) + r'\s*[,}]', text))]
    return len(matched) == 1 and matched[0] == len(user_turns) - 1


def visible_bol_last_user_turn(page, users, answers, event_id, revision, command_id):
    """Recover an exact BOL proof from a clipped *last user* bubble.

    The visible transcript can carry the full first line while role text is
    collapsed. Require a matching prefix in the last role user, one exact
    proof in the latest visible user section and no assistant echo. This is
    deliberately unavailable to legacy News and never trusts assistant text.
    """
    if not users or len(users) > 2:
        return False
    proof = bol_identity_proof(event_id, revision, command_id)
    if any(proof in answer for answer in answers):
        return False
    try:
        body = '\n' + page.locator('body').inner_text(timeout=4500)
    except Exception:
        return False
    markers = list(re.finditer(r'(?m)^\s*(?:You said|Tú dijiste|Has dicho):\s*$', body))
    if not markers:
        return False
    visible = body[markers[-1].end():]
    assistant = re.search(
        r'(?m)^\s*(?:ChatGPT said|ChatGPT dijo|ChatGPT ha dicho|ChatGPT respondió):\s*$',
        visible)
    if assistant:
        visible = visible[:assistant.start()]
    for footer in ('ChatGPT can make mistakes.', 'ChatGPT puede cometer errores.',
                   'Latest response', 'Última respuesta'):
        visible = visible.split(footer, 1)[0]
    visible = visible.strip()
    if body.count(proof) != 1 or not fresh_turn([visible], event_id, revision, command_id):
        return False
    clipped = re.sub(r'(?i)\b(?:show more|ver más|mostrar más)\b.*$', '',
                     users[-1]).strip()
    normalize = lambda value: re.sub(r'\s+', ' ', value).strip()
    clipped, full = normalize(clipped), normalize(visible)
    return len(clipped) >= 12 and full.startswith(clipped)


def exact_bol_user_turn(page, users, answers, event_id, revision, command_id,
                        *, allow_visible_fallback=False):
    if fresh_turn(users, event_id, revision, command_id):
        return True
    return bool(allow_visible_fallback and visible_bol_last_user_turn(
        page, users, answers, event_id, revision, command_id))


def bol_continuation_marker(event_id, revision, command_id):
    """One distinct recovery proof for the SAME verified BOL conversation."""
    digest = hashlib.sha256(
        f"{event_id}|{revision}|{command_id}|single-continuation-v1".encode()
    ).hexdigest()[:32]
    return "TTN2_BOL_CONTINUE_" + digest


def exact_bol_continuation_turn(users, answers, event_id, revision, command_id):
    """Require original confirmed user turn followed by exactly one owned follow-up.

    Never treat assistant echoes as a new user turn or accept an old response
    before the assistant has answered the follow-up.
    """
    marker = bol_continuation_marker(event_id, revision, command_id)
    return (2 <= len(users) <= 3 and len(answers) >= 2
            and fresh_turn(users[:-1], event_id, revision, command_id)
            and sum(marker in user for user in users) == 1
            and marker in users[-1]
            and not any(marker in reply for reply in answers))


def verified_chat_or_home(url, *, allow_home=False):
    """A BOL-bound user turn may precede ChatGPT's permanent conversation URL.

    Only our own chatgpt.com fresh page or GPT landing page is eligible;
    identity is still proven separately from the actual user turn. Legacy
    News V2 keeps the stricter permanent-conversation requirement.
    """
    try:
        location = urlsplit(url)
    except (TypeError, ValueError):
        return False
    if location.scheme != 'https' or location.netloc != 'chatgpt.com':
        return False
    path = location.path.rstrip('/') or '/'
    if CHAT.fullmatch('https://chatgpt.com' + path):
        return True
    return bool(allow_home and (path == '/' or re.fullmatch(r'/g/[A-Za-z0-9_-]+', path)))


def owned_chat_target_urls(browser):
    """Inspect this Chrome's CDP page targets; never trust page titles or text."""
    session = None
    try:
        session = browser.new_browser_cdp_session()
        targets = session.send('Target.getTargets').get('targetInfos', [])
        return {url for target in targets if target.get('type') == 'page'
                for url in [target.get('url', '').split('?', 1)[0].split('#', 1)[0]]
                if CHAT.fullmatch(url)}
    except Exception:
        # Unknown baseline is NOT an empty baseline: never reopen old chats
        # as if they were freshly created by this send.
        return None
    finally:
        if session is not None:
            try:
                session.detach()
            except Exception:
                pass


def fresh_home_page(context):
    """Reuse only an empty ChatGPT home tab, as Trends V2 does."""
    for page in context.pages:
        try:
            if (page.url.split('?', 1)[0].rstrip('/') == 'https://chatgpt.com'
                    and page.locator('[data-message-author-role="user"]').count() == 0):
                return page
        except Exception:
            continue
    return None


def image_fresh_chat_ready(page):
    """A new image tab can land on a GPT home route, never an old chat.

    Trends creates a new page instead of reusing a restored tab. Keep that
    behavior for News images while refusing another origin or any /c/ route.
    """
    try:
        location = urlsplit(page.url)
        if location.scheme != 'https' or location.netloc != 'chatgpt.com':
            return False
        if re.search(r'(^|/)c/', location.path):
            return False
        return page.locator('[data-message-author-role="user"]').count() == 0
    except Exception:
        return False


def read_fresh_ui_signals(page):
    """Return ONLY safe, aggregate DOM facts; never content, URLs or auth data."""
    try:
        info = page.evaluate("""() => ({
            dom_complete: document.readyState === 'complete',
            app_shell: Boolean(document.querySelector('main')),
            legacy_editor: Boolean(document.querySelector(
                '#prompt-textarea,[data-testid="prompt-textarea"]')),
            modern_editor: Boolean(document.querySelector(
                '[data-composer-input] [contenteditable="true"],'
                + '[data-composer-input][contenteditable="true"]')),
            any_editable: Boolean(document.querySelector(
                '[contenteditable="true"],textarea')),
            login_ui: Boolean(document.querySelector(
                'a[href*="/auth/login"],button[data-testid="login-button"]')),
            challenge_ui: Boolean(document.querySelector(
                '#challenge-running,.cf-turnstile,[data-testid="challenge"]'))
        })""")
        if isinstance(info, dict):
            allowed = ('dom_complete', 'app_shell', 'legacy_editor',
                       'modern_editor', 'any_editable', 'login_ui', 'challenge_ui')
            return {key: info[key] for key in allowed if type(info.get(key)) is bool}
    except Exception:
        pass
    return {}


def wait_fresh_chat_composer(page, *, timeout=90, clock=time.monotonic,
                             sleep=time.sleep, modern=False):
    """Wait until a brand-new chat is BOTH empty and writable.

    A composer that appears during a redirect is not enough: require the
    *same* tab still has no user turns when the composer becomes ready.
    No conversation is sent or reopened by this preflight.
    """
    deadline = clock() + timeout
    reason = 'COMPOSER_MISSING'
    while clock() < deadline:
        if not image_fresh_chat_ready(page):
            reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
        else:
            reason = 'COMPOSER_MISSING'
            selectors = COMPOSERS + BOL_MODERN_COMPOSERS if modern else COMPOSERS
            for selector in selectors:
                try:
                    candidate = page.locator(selector).first
                    if (candidate.count() and candidate.is_visible()
                            and candidate.is_enabled()):
                        if image_fresh_chat_ready(page):
                            return candidate, 'FRESH_CHAT_VERIFIED'
                        reason = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
                        break
                except Exception:
                    # ChatGPT may redraw its composer during navigation.
                    reason = 'COMPOSER_INSPECTION_UNAVAILABLE'
        sleep(2)
    return None, reason


def authenticated_session(page):
    """Return only a boolean: never transfer session objects/tokens to Python."""
    try:
        status = page.evaluate(AUTHENTICATED_SESSION)
    except Exception:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE') from None
    if status is None:
        raise RuntimeError('NEWS_CHATGPT_AUTH_CHECK_UNAVAILABLE')
    return status is True


def listener_process_ids(port, *, runner=subprocess.run):
    """Read the Windows PIDs serving this exact IPv4 loopback CDP endpoint."""
    if type(port) is not int or not 1024 <= port <= 65535 or port in (9223, 9234):
        raise RuntimeError('NEWS_CDP_PORT_INVALID')
    script = ('$ErrorActionPreference="Stop"; @(' +
        'Get-NetTCPConnection -State Listen -LocalPort ' + str(port) +
        ' -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -in @("127.0.0.1","0.0.0.0") } | ' +
        'Select-Object -ExpandProperty OwningProcess -Unique) | ConvertTo-Json -Compress')
    result = runner(['powershell.exe', '-NoProfile', '-Command', script],
        capture_output=True, text=True, timeout=20,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    try:
        raw = json.loads(result.stdout.strip()) if result.stdout.strip() else []
    except (ValueError, TypeError):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED') from None
    values = raw if isinstance(raw, list) else [raw]
    if not all(type(pid) is int and pid > 0 for pid in values):
        raise RuntimeError('NEWS_CDP_OWNER_INSPECTION_FAILED')
    return set(values)


def verify_endpoint_owned(port, profile, *, find_pids, listeners=news_listener_pids):
    """A free-port observation alone is not authority to attach or close CDP."""
    own = set(find_pids(profile))
    listening = set(listeners(port))
    if not own or not listening or not listening <= own:
        raise RuntimeError('NEWS_CDP_ENDPOINT_NOT_OWNED')
    return True


def confirm_user_turn(page, *, event_id, revision, command_id, heartbeat,
                      timeout=90, clock=time.monotonic, sleep=time.sleep,
                      pages=None, on_match=None, on_observation=None,
                      allow_verified_home=False):
    """Find the exact sent turn among owned pages; never click or send here."""
    started = last_heartbeat = clock()
    while clock() - started < timeout:
        if clock() - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        candidates = [page] + (list(pages()) if pages else [])
        observed, matches, visited = [], {}, set()
        for candidate in candidates:
            if id(candidate) in visited:
                continue
            visited.add(id(candidate))
            try:
                url = candidate.url.split('?', 1)[0].split('#', 1)[0]
                users, answers = read_news_turns(candidate)
                identity = exact_bol_user_turn(candidate, users, answers,
                    event_id, revision, command_id,
                    allow_visible_fallback=allow_verified_home)
                observed.append({'url': url, 'user_turn_count': len(users),
                                 'assistant_turn_count': len(answers), 'exact_identity': identity})
                if identity and verified_chat_or_home(
                        url, allow_home=allow_verified_home and candidate is page):
                    # Pages, not URLs, are the identity-bearing targets. Two
                    # different tabs with the same URL are still ambiguous.
                    matches[id(candidate)] = (url, candidate)
            except Exception:
                observed.append({'inspection_failed': True})
        if on_observation:
            on_observation({'targets': observed[-12:]})
        if len(matches) > 1:
            raise RuntimeError('NEWS_MULTIPLE_MATCHING_CHATS_NO_RESEND')
        if matches:
            url, target = next(iter(matches.values()))
            if on_match:
                on_match(target)
            return url
        sleep(2)
    raise RuntimeError('NEWS_SUBMISSION_UNCONFIRMED_NO_RESEND')


def capture_reply(page, *, event_id, revision, command_id, heartbeat,
                  timeout=300, clock=time.monotonic, sleep=time.sleep,
                  on_observation=None, allow_verified_home=False, continuation=False,
                  confirmed_chat_url=None):
    # ChatGPT can pause between research and the final JSON for minutes. A
    # partial idle bubble is not proof that its editorial reply has finished.
    incomplete_stable_limit = 240
    started = clock()
    last_heartbeat = started
    previous = ''
    previous_idle = False
    stable_since = started
    # Proven before capture on an owned tab; never trust a different chat.
    verified_route = (confirmed_chat_url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
                      if isinstance(confirmed_chat_url, str) else '')
    if not CHAT.fullmatch(verified_route):
        verified_route = ''
    while clock() - started < timeout:
        now = clock()
        if now - last_heartbeat >= 45:
            heartbeat()
            last_heartbeat = clock()
        users, answers = read_news_turns(page)
        exact_identity = (exact_bol_continuation_turn(
            users, answers, event_id, revision, command_id)
            if continuation else exact_bol_user_turn(
                page, users, answers, event_id, revision, command_id,
                allow_visible_fallback=allow_verified_home))
        current_route = page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        if exact_identity and not continuation and CHAT.fullmatch(current_route):
            verified_route = current_route
        # ChatGPT may collapse or drop the user bubble while rendering an
        # answer. Only a missing/explicitly collapsed turn is eligible.
        collapsed_user = (not users or
                          (len(users) == 1 and users[0].strip().casefold() in
                           ('show more', 'ver más', 'mostrar más')))
        trusted_confirmation = bool(
            not continuation and not exact_identity and collapsed_user
            and verified_route and current_route == verified_route)
        if trusted_confirmation:
            exact_identity = True
        answer = answers[-1].strip() if answers else ''
        stop_visible = page.locator(STOP).count() > 0
        idle = not stop_visible
        if on_observation:
            # Content-free capture evidence stays in the private Windows
            # journal; no user prompt, draft, chat URL or article text.
            on_observation({'user_turn_count': len(users),
                            'assistant_turn_count': len(answers),
                            'exact_identity': exact_identity,
                            'trusted_route_bound': bool(verified_route and current_route == verified_route),
                            'used_confirmed_identity': trusted_confirmation,
                            'stop_visible': stop_visible,
                            'reply_chars': len(answer),
                            'has_begin': 'TTN2_EDITORIAL_BEGIN' in answer,
                            'has_end': 'TTN2_EDITORIAL_END' in answer,
                            'elapsed_seconds': int(now - started),
                            'stable_seconds': int(now - stable_since) if idle else 0})
        if exact_identity:
            if answer != previous or not idle or not previous_idle:
                previous, stable_since = answer, now
            elif verified_chat_or_home(page.url, allow_home=allow_verified_home):
                stable_for = now - stable_since
                if stable_for >= 6 and re.match(r'^\s*TTN2_EDITORIAL_BLOCKED\b', answer):
                    raise RuntimeError('NEWS_EDITORIAL_BLOCKED_NO_RESEND')
                if stable_for >= 6 and 'TTN2_EDITORIAL_BEGIN' in answer and 'TTN2_EDITORIAL_END' in answer:
                    return answer, page.url.split('?', 1)[0]
                if (stable_for >= 6 and allow_verified_home and answer and
                        'TTN2_EDITORIAL_BEGIN' not in answer and
                        'TTN2_EDITORIAL_END' not in answer):
                    # Manual BOL can now finish with one bare JSON object.
                    # Capture only a complete JSON document with the exact
                    # submitted identity; article/source validation follows.
                    candidate = answer.strip()
                    if candidate.startswith('```json'):
                        candidate = candidate[7:].strip()
                    if candidate.startswith('```'):
                        candidate = candidate[3:].strip()
                    if candidate.endswith('```'):
                        candidate = candidate[:-3].strip()
                    try:
                        bol_reply = json.loads(candidate)
                    except (ValueError, TypeError):
                        bol_reply = None
                    if (isinstance(bol_reply, dict) and
                            bol_reply.get('event_id') == event_id and
                            bol_reply.get('revision') == revision and
                            bol_reply.get('command_id') == command_id and
                            isinstance(bol_reply.get('articles'), list)):
                        return answer, page.url.split('?', 1)[0]
                if stable_for >= 6 and answer and 'TTN2_EDITORIAL_BEGIN' not in answer:
                    # V1-style result: the assistant researches and writes a
                    # small, complete editorial object without the old markers.
                    # Final identity/source/fact validation remains downstream.
                    from .editorial_contract_v2 import _json_reply, ContractError
                    try:
                        payload = _json_reply(answer)
                    except ContractError:
                        payload = None
                    if (isinstance(payload, dict) and
                            payload.get('event_id') == event_id and
                            payload.get('revision') == revision and
                            payload.get('command_id') == command_id and
                            all(key in payload for key in
                                ('title', 'factual_summary', 'explanation', 'source_evidence', 'tweet'))):
                        return answer, page.url.split('?', 1)[0]
                # Only report a persistent incomplete answer after a long
                # idle period. Never publish an unfinished draft or resend.
                if stable_for >= incomplete_stable_limit and answer and 'TTN2_EDITORIAL_END' not in answer:
                    raise RuntimeError('NEWS_EDITORIAL_INCOMPLETE_NO_RESEND')
            previous_idle = idle
        else:
            previous, previous_idle, stable_since = '', False, now
        sleep(2)
    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND')


class ChromeJob:
    def __init__(self, *, chrome, seed, profile, timeout=300):
        self.chrome, self.seed, self.profile = map(Path, (chrome, seed, profile))
        self.timeout = timeout
        self.process = self.browser = self.pw = self.hider = self.page = None
        self.composer = None
        # Native per-process argv inspection avoids the heavily contended
        # PowerShell/Get-CimInstance timeout seen with parallel news workers.
        self.find = chrome_profile_pids
        self.cleanup_verified = False
        self.sent = False
        self.port = None
        self.profile_owned = False
        self.startup_diagnostic = None
        self.chrome_log = None
        self.recovery_diagnostic = None
        self.capture_diagnostic = None
        self.confirmed_chat_url = None
        self.capture_refresh_attempted = False
        self.cleanup_diagnostic = None
        self.baseline_chat_urls = None
        self.chat_probe_pages = {}
        self.allow_verified_home = False
        self.fresh_chat_attempts = 0
        self.fresh_chat_diagnostic = 'NOT_STARTED'
        self.fresh_ui_signals = {}

    def open(self):
        if os.name != 'nt' or not self.chrome.is_file():
            raise RuntimeError('NEWS_WINDOWS_CHROME_REQUIRED')
        clone_job_profile(self.seed, self.profile, find_pids=self.find)
        self.profile_owned = True
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        self.port = port
        args = common('chrome_command_v2').command(self.chrome, self.profile, port,
                                                   headless=False, hidden=True)
        visibility = common('chrome_visibility_v2')
        self.profile.parent.mkdir(parents=True, exist_ok=True)
        self.chrome_log = (self.profile.parent / 'chrome.stderr.log').open('ab')
        self.process = subprocess.Popen(args, stdout=subprocess.DEVNULL,
            stderr=self.chrome_log, startupinfo=visibility.startupinfo_hidden(),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.hider = visibility.V2WindowHider(lambda: self.find(self.profile),
                                             primary_pid=self.process.pid).start()
        endpoint = 'http://127.0.0.1:' + str(port)
        def probe():
            try:
                with urlopen(endpoint + '/json/version', timeout=2) as response:
                    json.load(response)
                return True
            except Exception:
                return False
        # A short-lived Windows launcher can hand Chrome to another process.
        # Reuse the proven trends startup boundary rather than treating poll()
        # alone as browser failure. CDP ownership is still checked below.
        startup = common('chrome_startup_v2')
        try:
            self.startup_diagnostic = startup.wait_for_cdp(self.process, probe,
                lambda: self.find(self.profile), attempts=45, delay=time.sleep)
        except startup.ChromeStartupError as exc:
            self.startup_diagnostic = {'launcher_code': self.process.poll(), 'ready': False,
                                       'reason': str(exc)}
            raise RuntimeError('NEWS_CHROME_STARTUP_UNAVAILABLE') from None
        verify_endpoint_owned(port, self.profile, find_pids=self.find)
        from playwright.sync_api import sync_playwright
        self.pw = sync_playwright().start()
        self.browser = self.pw.chromium.connect_over_cdp(endpoint)
        # Always open a NEW tab in the cloned authenticated Chrome context.
        # Reusing a restored home tab can retain a stale, composer-less UI;
        # opening any prior /c/ conversation would be unsafe.
        context = self.browser.contexts[0]
        # This entire boundary is BEFORE send_intent. A transient unloaded or
        # redirected home tab can be discarded ONCE; never reuse an existing /c/
        # conversation and never send a prompt as part of the recovery.
        for attempt in range(2):
            self.fresh_chat_attempts = attempt + 1
            self.page = context.new_page()
            self.page.goto('https://chatgpt.com/', wait_until='domcontentloaded', timeout=60000)
            self.page.bring_to_front()
            self.composer, self.fresh_chat_diagnostic = wait_fresh_chat_composer(
                self.page, timeout=90,
                modern=bool(getattr(self, 'allow_verified_home', False)))
            self.fresh_ui_signals = read_fresh_ui_signals(self.page)
            if self.composer is not None:
                break
            if attempt == 0:
                # Only close the tab we just created in this disposable profile.
                self.page.close()
        if not authenticated_session(self.page):
            raise RuntimeError('NEWS_CHATGPT_AUTHENTICATED_ACCOUNT_REQUIRED')
        if self.composer is None or not image_fresh_chat_ready(self.page):
            if self.composer is not None:
                self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_FRESH_TAB'
            raise RuntimeError('NEWS_FRESH_CHAT_NOT_READY')
        self.fresh_chat_diagnostic = 'FRESH_CHAT_VERIFIED'
        self.hider.ensure_hidden()

    def send_once(self, prompt):
        if self.sent or self.composer is None:
            raise RuntimeError('NEWS_SEND_NOT_AUTHORIZED')
        # Target discovery must distinguish conversations already present in
        # the disposable profile from any conversation created by this Enter.
        self.baseline_chat_urls = owned_chat_target_urls(getattr(self, 'browser', None))
        self.sent = True  # Enter is never retried even if the transport raises.
        # Do not type into a stale tab whose route or user turns changed after
        # the original preflight. This is a fail-closed boundary, not a retry.
        if (getattr(self, 'allow_verified_home', False)
                and not image_fresh_chat_ready(self.page)):
            self.fresh_chat_diagnostic = 'NONEMPTY_OR_UNSAFE_AT_SEND'
            raise RuntimeError('NEWS_FRESH_CHAT_CHANGED_NO_SEND')
        self.page.bring_to_front()
        self.composer.fill(prompt)
        self.hider.ensure_hidden()  # Never press Enter with a visible own HWND.
        self.composer.press('Enter')

    def capture(self, event_id, revision, command_id, heartbeat):
        self.capture_diagnostic = None
        self.continuation_attempted = False
        self.continuation_sent = False
        self.capture_refresh_attempted = False
        def observe(observation):
            self.capture_diagnostic = observation
        try:
            return capture_reply(self.page, event_id=event_id, revision=revision,
                                 command_id=command_id, heartbeat=heartbeat, timeout=self.timeout,
                                 on_observation=observe,
                                 allow_verified_home=getattr(self, 'allow_verified_home', False),
                                 confirmed_chat_url=getattr(self, 'confirmed_chat_url', None))
        except RuntimeError as exc:
            # On an idle timeout, re-read the SAME proven chat once. No
            # message, publication or new conversation is sent or opened.
            observed = self.capture_diagnostic or {}
            route = self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
            if (str(exc) == 'NEWS_CAPTURE_TIMEOUT_NO_RESEND'
                    and getattr(self, 'allow_verified_home', False)
                    and CHAT.fullmatch(route)
                    and observed.get('trusted_route_bound') is True
                    and observed.get('stop_visible') is False):
                self.capture_refresh_attempted = True
                try:
                    self.page.reload(wait_until='domcontentloaded', timeout=60000)
                    if self.page.url.split('?', 1)[0].split('#', 1)[0].rstrip('/') != route:
                        raise RuntimeError('NEWS_CAPTURE_ROUTE_CHANGED_NO_RESEND')
                    return capture_reply(
                        self.page, event_id=event_id, revision=revision,
                        command_id=command_id, heartbeat=heartbeat,
                        timeout=120, on_observation=observe,
                        allow_verified_home=True, confirmed_chat_url=route)
                except Exception:
                    raise RuntimeError('NEWS_CAPTURE_TIMEOUT_NO_RESEND') from None
            # Only manual BOL, and only after a VERIFIED original user turn
            # received an idle incomplete assistant answer. NEVER resend the
            # original selection or start a new conversation.
            if (str(exc) != 'NEWS_EDITORIAL_INCOMPLETE_NO_RESEND'
                    or not getattr(self, 'allow_verified_home', False)):
                raise
        self.continuation_attempted = True
        users, answers = read_news_turns(self.page)
        if (not exact_bol_user_turn(self.page, users, answers,
                                   event_id, revision, command_id,
                                   allow_visible_fallback=True)
                or not answers or self.page.locator(STOP).count()
                or not verified_chat_or_home(self.page.url, allow_home=True)):
            raise RuntimeError('NEWS_CONTINUATION_UNSAFE_NO_RESEND')
        composer = None
        for selector in COMPOSERS:
            candidate = self.page.locator(selector).first
            if candidate.count() and candidate.is_visible() and candidate.is_enabled():
                composer = candidate
                break
        if composer is None:
            raise RuntimeError('NEWS_CONTINUATION_COMPOSER_UNAVAILABLE')
        marker = bol_continuation_marker(event_id, revision, command_id)
        prompt = (
            marker + "\n"
            "La respuesta anterior ha quedado incompleta. NO repitas la solicitud "
            "ni publiques nada. Termina la investigación pendiente en ESTA conversación. "
            "Responde con UN SOLO objeto JSON completo, sin marcadores ni Markdown, "
            "que empiece con { y termine con }. La identidad debe ser EXACTAMENTE: "
            + json.dumps({"event_id": event_id, "revision": revision,
                          "command_id": command_id}, ensure_ascii=False) +
            ". Incluye articles con un máximo de cuatro noticias nuevas, cada una "
            "contrastada con dos fuentes independientes HTTPS. Conserva los campos "
            "editoriales solicitados antes. Si no hay hechos nuevos que puedas "
            "verificar, contesta el JSON completo con articles: []. "
            "No menciones el marcador de continuación en la respuesta."
        )
        self.page.bring_to_front()
        composer.fill(prompt)
        self.hider.ensure_hidden()
        self.continuation_sent = True  # Never press Enter twice even on error.
        composer.press('Enter')
        return capture_reply(
            self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            timeout=min(self.timeout, 600), on_observation=observe,
            allow_verified_home=True, continuation=True)

    def confirm_submission(self, event_id, revision, command_id, heartbeat=lambda: None):
        def select(target):
            self.page = target
        def observe(diagnostic):
            # Private local journal only: never include chat URLs in GitHub errors.
            self.recovery_diagnostic = diagnostic
        def candidates():
            pages = [p for context in self.browser.contexts for p in context.pages]
            associated = {p.url.split('?', 1)[0].split('#', 1)[0] for p in pages}
            # ChatGPT can open a new CDP target before Playwright attaches it.
            # Probe only NEW exact conversation routes in our OWN Chrome, and
            # only by read-only navigation. Never resend or reopen old chats.
            currently_owned = owned_chat_target_urls(self.browser)
            new_urls = sorted(currently_owned - self.baseline_chat_urls) if (
                currently_owned is not None and self.baseline_chat_urls is not None) else []
            for url in new_urls[:4]:
                if url in associated or url in self.chat_probe_pages:
                    continue
                probe = self.browser.contexts[0].new_page()
                self.chat_probe_pages[url] = probe
                try:
                    probe.goto(url, wait_until='domcontentloaded', timeout=15000)
                except Exception:
                    # Its URL and user turn still require exact verification.
                    pass
                pages.append(probe)
            return pages
        url = confirm_user_turn(self.page, event_id=event_id, revision=revision,
            command_id=command_id, heartbeat=heartbeat,
            pages=candidates,
            on_match=select, on_observation=observe,
            allow_verified_home=getattr(self, 'allow_verified_home', False))
        # In-memory trust anchor only. Never persist a private chat URL.
        canonical = url.split('?', 1)[0].split('#', 1)[0].rstrip('/')
        self.confirmed_chat_url = canonical if CHAT.fullmatch(canonical) else None
        return url

    def close(self):
        # Layer failures must never skip the exact-profile process cleanup.
        # In particular do not send Browser.close to a replacement endpoint.
        failures = []
        owned_endpoint = False
        try:
            if self.browser and self.port is not None:
                try:
                    owned_endpoint = verify_endpoint_owned(self.port, self.profile, find_pids=self.find)
                except Exception:
                    owned_endpoint = False
                if owned_endpoint:
                    try:
                        self.browser.new_browser_cdp_session().send('Browser.close')
                    except Exception:
                        pass  # exact-profile taskkill remains the fallback
        finally:
            try:
                if self.hider:
                    self.hider.stop()
            except Exception:
                failures.append('hider')
            try:
                if self.browser and owned_endpoint:
                    self.browser.close()
            except Exception:
                pass
            try:
                if self.pw:
                    self.pw.stop()
            except Exception:
                failures.append('playwright')
            try:
                if self.process:
                    try:
                        self.process.wait(timeout=7)
                    except subprocess.TimeoutExpired:
                        self.process.kill()
                    except Exception:
                        failures.append('process_wait')
            finally:
                if self.process or self.profile_owned:
                    # Windows may briefly refuse inspection while Chrome's
                    # process tree is exiting. Retry the SAME exact-profile
                    # cleaner once, and accept only its verified-empty result.
                    # Never infer success from taskkill's exit or a dead PID.
                    cleaner = common('chrome_cleanup_v2').cleanup_v2_profile
                    for attempt in range(2):
                        try:
                            cleanup = cleaner(lambda: self.find(self.profile))
                            self.cleanup_verified = cleanup.get('closed') is True
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1,
                                'verified': self.cleanup_verified,
                                'remaining_count': len(cleanup.get('remaining', []))}
                        except Exception as exc:
                            self.cleanup_verified = False
                            detail = str(exc)
                            code = detail if re.fullmatch(r'[A-Z][A-Z0-9_]+', detail) else type(exc).__name__.upper()
                            self.cleanup_diagnostic = {
                                'attempts': attempt + 1, 'verified': False,
                                'inspection_error': code}
                        if self.cleanup_verified:
                            break
                        if attempt == 0:
                            time.sleep(2)
                else:
                    # open() rejected before acquiring any profile/process.
                    self.cleanup_verified = True
        if not self.cleanup_verified:
            if getattr(self, 'chrome_log', None): self.chrome_log.close()
            raise RuntimeError('NEWS_OWN_CHROME_CLEANUP_UNVERIFIED')
        if getattr(self, 'chrome_log', None): self.chrome_log.close()
        # Never remove a pre-existing profile when open() rejected its reuse.
        if self.profile_owned and self.profile.exists():
            try:
                shutil.rmtree(self.profile)
            except Exception:
                raise RuntimeError('NEWS_OWN_PROFILE_CLEANUP_UNVERIFIED') from None
        if failures:
            raise RuntimeError('NEWS_BROWSER_RESOURCE_CLOSE_FAILED')

