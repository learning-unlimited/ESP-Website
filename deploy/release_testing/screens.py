#!/usr/bin/env python3
"""
Walk through the release checklist in a real browser and screenshot each item.

    python deploy/release_testing/screens.py \\
        --base-url http://127.0.0.1:8001 --out screens-results [--only accounts,program_setup]

Each scenario in deploy/release_testing/scenarios/ sets up what its checklist
item needs, goes through it in the browser, saves screenshots of the key
steps and records database checks beside them. The run writes results.json
and report.html (with the screenshots) to --out, for a person to review.

It changes data, sends email and deletes things, so only run it against a
disposable, seeded copy of the site (manage.py seed_dummy_data) whose
outgoing email is saved to files. Run it with the site's Python environment
and the same environment variables as the server, so both use the same
database: see docs/dev/release_testing.rst.
"""

import argparse
import email
import html
import json
import os
import re
import subprocess
import sys
import time
import traceback
from importlib import import_module
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
LOCAL_HOSTS = {'localhost', '127.0.0.1', '::1'}
SEEDED_CLASSES = {'X1', 'X2', 'H3', 'A4', 'M5', 'M6', 'M7', 'A8', 'S9'}
FILE_EMAIL_BACKEND = 'django.core.mail.backends.filebased.EmailBackend'
VIEWPORT = {'width': 1280, 'height': 800}
# Full-page screenshots are cut to this height so very long pages stay readable
MAX_SHOT_HEIGHT = 4000
# Full-page shots paint fixed header and footer bars where the window was, often over the
# page's content, so they go back into the page flow for the shot (and are restored after)
UNFIX_BARS = """on => { if (!on) { for (const e of window.__unfixed || []) e.style.position = e.dataset.pos;
    window.__unfixed = []; return; }
  window.__unfixed = [...document.querySelectorAll('body *')].filter(e => {
    const p = getComputedStyle(e).position;
    return (p === 'fixed' || p === 'sticky') && e.getBoundingClientRect().width >= innerWidth * 0.9; });
  for (const e of window.__unfixed) { e.dataset.pos = e.style.position; e.style.position = 'static'; } }"""


def setup_django(esp_dir):
    sys.path.insert(0, esp_dir)
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'esp.settings')
    # Playwright's sync API keeps an event loop on this thread; the ORM calls are still synchronous
    os.environ['DJANGO_ALLOW_ASYNC_UNSAFE'] = 'true'
    import django
    django.setup()


class ScenarioFailed(Exception):
    pass


class Run:
    """What a scenario uses: the browser page, screenshots, checks and helpers."""

    def __init__(self, browser, base_url, out_dir, record):
        self.browser = browser
        self.base_url = base_url.rstrip('/')
        self.out_dir = out_dir
        self.record = record
        self.context = None
        self.page = None
        self.started = time.time()
        self.new_context()

    # Browser

    def new_context(self):
        """A fresh browser with no cookies, e.g. to act as a different user."""
        if self.context:
            self.context.close()
        self.context = self.browser.new_context(viewport=VIEWPORT, device_scale_factor=2)
        self.page = self.context.new_page()
        self.page.set_default_timeout(20000)
        self.page.on('pageerror', lambda e: self.record['js_errors'].append(f'{self.page.url}: {e}'))
        self.page.on('dialog', lambda d: d.accept())
        return self.page

    def url(self, path):
        return path if path.startswith('http') else self.base_url + path

    def goto(self, path, wait='load'):
        response = self.page.goto(self.url(path), wait_until=wait)
        return response.status if response else None

    def login_as(self, username):
        """Log in without the login form (a session made directly in the database)."""
        from django.conf import settings
        from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
        from esp.users.models import ESPUser
        user = ESPUser.objects.get(username=username)
        store = import_module(settings.SESSION_ENGINE).SessionStore()
        store[SESSION_KEY] = user._meta.pk.value_to_string(user)
        store[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[0]
        store[HASH_SESSION_KEY] = user.get_session_auth_hash()
        store.set_expiry(3 * 3600)
        store.create()
        self.new_context()
        # Submitting the login form fetches this CSRF cookie, so a real login leaves it behind
        self.context.request.get(self.url('/set_csrf_token'))
        host = urlparse(self.base_url).hostname
        self.context.add_cookies([{'name': settings.SESSION_COOKIE_NAME, 'value': store.session_key,
                                   'domain': host, 'path': '/'}])
        # The first response sets the cur_* cookies that pages use to show who is logged in
        self.goto('/myesp/accountmanage/')
        return user

    def reveal(self, locator):
        """Expand the collapsed section that holds an element: an ESP expand display
        (.dsphead/.dspcont) or, since #6063, a Bootstrap accordion."""
        opened = locator.first.evaluate(
            "el => { const c = el.closest('.dspcont');"
            " if (c && !c.classList.contains('active')) { c.previousElementSibling.click(); return true; }"
            " const a = el.closest('.accordion-collapse.collapse:not(.show)');"
            " const b = a && document.querySelector('[aria-controls=\"' + a.id + '\"]');"
            " if (b) { b.click(); return true; }"
            " return false; }")
        if opened:
            locator.first.wait_for(state='visible')
            # A click on something that is still sliding into place can miss it
            self.page.wait_for_function("el => !el.closest('.collapsing')", arg=locator.first.element_handle())
        return locator

    # Evidence

    def shot(self, caption, full_page=True, locator=None):
        """Screenshot the page (or one element) with a caption saying what to look for."""
        n = len(self.record['steps']) + 1
        name = f'{self.record["id"].replace("@", ".")}-{n:02d}.jpg'
        path = os.path.join(self.out_dir, 'shots', name)
        opts = dict(path=path, type='jpeg', quality=72)
        if locator is not None:
            locator.screenshot(**opts)
        else:
            height = self.page.evaluate('document.documentElement.scrollHeight')
            if full_page and height > MAX_SHOT_HEIGHT:
                opts['clip'] = {'x': 0, 'y': 0, 'width': VIEWPORT['width'], 'height': MAX_SHOT_HEIGHT}
                full_page = True
            if full_page:
                self.page.evaluate(UNFIX_BARS, True)
            try:
                self.page.screenshot(full_page=full_page, **opts)
            finally:
                if full_page:
                    self.page.evaluate(UNFIX_BARS, False)
        self.record['steps'].append({'shot': f'shots/{name}', 'caption': caption,
                                     'url': self.page.url.replace(self.base_url, '')})

    def check(self, label, ok, detail=''):
        """Record a database or page check shown beside the screenshots."""
        self.record['checks'].append({'label': label, 'ok': bool(ok), 'detail': str(detail)})
        return bool(ok)

    def require(self, label, ok, detail=''):
        """A check that the rest of the scenario depends on."""
        if not self.check(label, ok, detail):
            raise ScenarioFailed(label)

    def manual(self, text):
        """Something this scenario can't show, for a person to check."""
        self.record['manual'].append(text)

    def note(self, text):
        self.record['notes'].append(text)

    # Email saved by the file backend

    def emails(self, since=None):
        """Messages written since `since` (default: the scenario's start), oldest first."""
        from django.conf import settings
        since = self.started if since is None else since
        folder = settings.EMAIL_FILE_PATH
        messages = []
        for name in sorted(os.listdir(folder), key=lambda f: os.path.getmtime(os.path.join(folder, f))):
            path = os.path.join(folder, name)
            if os.path.getmtime(path) < since:
                continue
            with open(path, encoding='utf-8', errors='replace') as f:
                for chunk in f.read().split('\n' + '-' * 79 + '\n'):
                    if chunk.strip():
                        messages.append(email.message_from_string(chunk))
        return messages

    def show_email(self, msg, caption):
        """Render a saved email in the browser and screenshot it."""
        body = email_text(msg)
        head = ''.join(f'<tr><th>{h}</th><td>{html.escape(str(msg.get(h, "")))}</td></tr>'
                       for h in ('From', 'To', 'Subject'))
        page = self.context.new_page()
        page.set_content('<style>body{font:15px/1.5 system-ui,sans-serif;margin:24px;max-width:900px}'
                         'th{text-align:left;padding-right:16px;color:#555}pre{white-space:pre-wrap;'
                         'border-top:1px solid #ccc;padding-top:12px}</style>'
                         f'<table>{head}</table><pre>{html.escape(body)}</pre>')
        main_page, self.page = self.page, page
        self.shot(caption)
        self.page = main_page
        page.close()

    def show_pdf(self, path, caption, form=None):
        """Fetch a PDF the site makes (POSTing `form` if given), screenshot its first page and return its text
        (needs poppler-utils)."""
        if form:
            token = next(c['value'] for c in self.context.cookies() if c['name'] == 'esp_csrftoken')
            response = self.context.request.post(self.url(path), form=dict(form, csrfmiddlewaretoken=token),
                                                 headers={'Referer': self.url(path)})
        else:
            response = self.context.request.get(self.url(path))
        if 'pdf' not in response.headers.get('content-type', ''):
            return None
        n = len(self.record['steps']) + 1
        name = f'{self.record["id"].replace("@", ".")}-{n:02d}'
        pdf = os.path.join(self.out_dir, 'shots', name + '.pdf')
        with open(pdf, 'wb') as f:
            f.write(response.body())
        subprocess.run(['pdftoppm', '-jpeg', '-r', '110', '-singlefile', '-f', '1', '-l', '1', pdf,
                        os.path.join(self.out_dir, 'shots', name)], check=True)
        text = subprocess.run(['pdftotext', '-layout', pdf, '-'], check=True, capture_output=True, text=True).stdout
        os.remove(pdf)
        self.record['steps'].append({'shot': f'shots/{name}.jpg', 'caption': caption, 'url': path})
        return text

    def close(self):
        if self.context:
            self.context.close()


def email_text(msg):
    """The plain-text body of a message (or its HTML with tags removed)."""
    parts = msg.walk() if msg.is_multipart() else [msg]
    texts = {}
    for part in parts:
        ctype = part.get_content_type()
        if ctype in ('text/plain', 'text/html') and ctype not in texts:
            payload = part.get_payload(decode=True) or b''
            texts[ctype] = payload.decode(part.get_content_charset() or 'utf-8', errors='replace')
    if 'text/plain' in texts:
        return texts['text/plain']
    return re.sub(r'<[^>]+>', '', texts.get('text/html', ''))


def plan(scenarios, base_theme, themes):
    """(theme, scenario, run id) for each run: everything on the base theme in order, then
    the themed scenarios again on each other theme, so each theme is loaded once. If the themed scenarios
    don't run on the base theme, the ones that need their data come last."""
    themed = {sc['id'] for sc in scenarios if sc['themed']}
    late = [] if base_theme in themes else [sc for sc in scenarios
                                            if not sc['themed'] and themed.intersection(sc['needs'])]
    runs = [(base_theme, sc, sc['id'] + (f'@{base_theme}' if sc['themed'] else '')) for sc in scenarios
            if sc not in late and (not sc['themed'] or base_theme in themes)]
    runs += [(t, sc, f'{sc["id"]}@{t}') for t in themes if t != base_theme for sc in scenarios if sc['themed']]
    return runs + [(base_theme, sc, sc['id']) for sc in late]


def use_theme(name):
    """Make a theme the site's current one (compiling its stylesheet) unless it already is."""
    from esp.themes.controllers import ThemeController
    if name and ThemeController().get_current_theme() != name:
        ThemeController().load_theme(name)
        print(f'Loaded the {name} theme', flush=True)


def run_scenarios(runs, browser, base_url, out_dir):
    results = []
    for theme, sc, run_id in runs:
        use_theme(theme)
        record = {'id': run_id, 'scenario': sc['id'], 'theme': theme if sc['themed'] else None,
                  'title': sc['title'], 'lines': sc['lines'],
                  'steps': [], 'checks': [], 'manual': [], 'notes': [], 'js_errors': [], 'error': None}
        run = Run(browser, base_url, out_dir, record)
        start = time.time()
        try:
            sc['func'](run)
        except Exception as e:
            record['error'] = ''.join(traceback.format_exception_only(type(e), e)).strip()
            if not isinstance(e, ScenarioFailed):
                record['traceback'] = traceback.format_exc()
            try:
                run.shot('Page when the scenario stopped')
            except Exception:
                pass
        finally:
            run.close()
        record['seconds'] = round(time.time() - start, 1)
        failed = record['error'] or not all(c['ok'] for c in record['checks'])
        record['status'] = 'failed' if failed else 'review'
        results.append(record)
        print(f'{record["status"]:7} {run_id}: {sc["title"][:60]} ({record["seconds"]}s)', flush=True)
    return results


def merge_earlier(data, earlier_data, order):
    """Add an earlier run's results to a partial run's, which replaces just its own scenarios."""
    for r in earlier_data['results'] + earlier_data.get('cleanup_errors', []):
        r.setdefault('run_at', earlier_data.get('generated_at'))
        r.setdefault('code', earlier_data.get('code'))
    merged = {r['id']: r for r in earlier_data['results'] + data['results']}
    data['results'] = sorted(merged.values(), key=lambda r: order.index(r['id']) if r['id'] in order else 1e9)
    # Every failed cleanup stays, since a later one that works may not put back what the failed one should have
    data['cleanup_errors'] += earlier_data.get('cleanup_errors', [])


def code_version(esp_dir):
    """The commit of the code under test, if it is a git checkout."""
    try:
        out = subprocess.run(['git', '-C', esp_dir, 'describe', '--always', '--dirty'],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def check_safe(base_url, allow_real_email):
    from django.conf import settings
    host = urlparse(base_url).hostname
    if host not in LOCAL_HOSTS:
        sys.exit(f'Refusing to run against {host}: scenarios change data. Use a local disposable copy.')
    if settings.EMAIL_BACKEND != FILE_EMAIL_BACKEND and not allow_real_email:
        sys.exit(f'EMAIL_BACKEND is {settings.EMAIL_BACKEND}; scenarios send email. Save email to files '
                 '(see docs/dev/release_testing.rst) or pass --allow-real-email.')
    os.makedirs(settings.EMAIL_FILE_PATH, exist_ok=True)


def check_seed():
    """The scenarios find the seeded classes by email code, which ends in the class's database id."""
    from esp.program.models import ClassSubject
    codes = {c.emailcode() for c in ClassSubject.objects.filter(parent_program__url='SplashDev/2026')}
    missing = sorted(SEEDED_CLASSES - codes)
    if missing:
        sys.exit(f'Splash Dev has no class {", ".join(missing)}. Run seed_dummy_data on a new database: with '
                 '--flush, or after other classes were made, the seeded classes get other codes.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--out', required=True, help='Directory for results.json, report.html and shots/')
    parser.add_argument('--only', default='', help='Comma-separated scenario modules or ids to run, with any they need')
    parser.add_argument('--esp-dir', default=os.path.join(HERE, '..', '..', 'esp'),
                        help='The esp/ directory of the code under test (default: this checkout)')
    parser.add_argument('--chromium', help='Path to a Chromium binary (default: Playwright\'s own)')
    parser.add_argument('--theme', default='fruitsalad',
                        help='Theme for scenarios that are not themed; screenshots of the bare default '
                             'theme look nothing like a real site (default: fruitsalad)')
    parser.add_argument('--themes', default='bigpicture,droplets,fruitsalad',
                        help='Comma-separated themes to run each themed scenario on '
                             '(default: bigpicture,droplets,fruitsalad)')
    parser.add_argument('--allow-real-email', action='store_true')
    parser.add_argument('--list', action='store_true', help='List the scenarios and exit')
    args = parser.parse_args(argv)

    setup_django(os.path.abspath(args.esp_dir))
    sys.path.insert(0, HERE)
    from scenarios import load_scenarios, run_cleanups, select
    only = {s.strip() for s in args.only.split(',') if s.strip()}
    scenarios = select(load_scenarios(), only)
    themes = [t.strip() for t in args.themes.split(',') if t.strip()]
    runs = plan(scenarios, args.theme, themes)
    if args.list:
        for _, s, run_id in runs:
            print(f'{run_id:48} {s["title"][:70]}')
        return
    check_safe(args.base_url, args.allow_real_email)
    check_seed()
    os.makedirs(os.path.join(args.out, 'shots'), exist_ok=True)

    from playwright.sync_api import sync_playwright
    from report import write_report
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=args.chromium) if args.chromium else p.chromium.launch()
        try:
            results = run_scenarios(runs, browser, args.base_url, args.out)
        finally:
            browser.close()
            cleanup_errors = run_cleanups({s['module'] for s in scenarios})
            # Leave the site on the base theme
            use_theme(args.theme)

    data = {'generated_at': time.strftime('%Y-%m-%d %H:%M'), 'base_url': args.base_url,
            'code': code_version(args.esp_dir), 'results': results,
            'cleanup_errors': [{'cleanup': name, 'traceback': tb} for name, tb in cleanup_errors]}
    # Each result and failed cleanup keeps when and on what code it ran, since a partial run mixes runs
    for r in results + data['cleanup_errors']:
        r['run_at'], r['code'] = data['generated_at'], data['code']
    results_path = os.path.join(args.out, 'results.json')
    if only and os.path.exists(results_path):
        with open(results_path, encoding='utf-8') as f:
            earlier_data = json.load(f)
        merge_earlier(data, earlier_data, [run_id for _, _, run_id in plan(load_scenarios(), args.theme, themes)])
    with open(results_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1)
    write_report(data, os.path.join(args.out, 'report.html'))
    failed = sum(r['status'] == 'failed' for r in results)
    print(f'{len(results)} scenario runs, {failed} failed. Report: {os.path.join(args.out, "report.html")}')
    if cleanup_errors:
        for name, tb in cleanup_errors:
            print(f'Cleanup {name} failed, so its test data may still be on the site:\n{tb}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
