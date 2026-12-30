"""Tests for crawl.py's result handling. Run with: python -m pytest deploy/release_testing"""

import asyncio
import os
import re
import sys
import threading
from argparse import Namespace
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

sys.path.insert(0, os.path.dirname(__file__))

import scenarios  # noqa: E402
from crawl import (SESSION_CANARY, classify, compare, crawl, load_progress, main,  # noqa: E402
                   open_progress, slug, verdict)
from report import write_report  # noqa: E402
from scenarios.support import slot_around  # noqa: E402
from screens import merge_earlier, plan  # noqa: E402

PAGE = {'expected_roles': 'teacher, admin', 'kind': 'page'}


def test_classify():
    assert classify(None, '/a', '/a', '') == 'load-failed'
    assert classify(500, '/a', '/a', '') == 'server-error'
    assert classify(404, '/a', '/a', '') == 'not-found'
    assert classify(200, '/teach/x', '/myesp/login/', '') == 'login-required'
    assert classify(200, '/admin/', '/admin/login/', '') == 'login-required'
    assert classify(200, '/a', '/a', 'Sorry Bob, you are not an administrator of this program.') == 'denied'
    assert classify(200, '/a', '/a', 'This page is not currently open, possibly because you are '
                                     'either too early or too late') == 'closed'
    assert classify(200, '/a', '/a', 'It appears you are logged in. This page is not useful for you.') == 'denied'
    assert classify(500, '/a', '/a', 'Your request could not be processed. Please check what you '
                                     'submitted and try again.') == 'user-error'
    assert classify(400, '/a', '/a', '') == 'client-error'
    assert classify(200, '/a', '/a', 'Welcome') == 'ok'


def test_verdict():
    assert verdict(PAGE, 'teacher', 'ok', [], []) == 'ok'
    assert verdict(PAGE, 'student', 'ok', [], []) == 'unexpected-allow'
    assert verdict(PAGE, 'student', 'denied', [], []) == 'ok'
    assert verdict(PAGE, 'teacher', 'denied', [], []) == 'unexpected-deny'
    assert verdict(PAGE, 'teacher', 'server-error', [], []) == 'server-error'
    assert verdict(PAGE, 'teacher', 'user-error', [], []) == 'needs-input'
    assert verdict(PAGE, 'teacher', 'client-error', [], []) == 'needs-input'
    assert verdict(PAGE, 'teacher', 'ok', ['TypeError'], []) == 'js-error'
    assert verdict(PAGE, 'teacher', 'ok', [], ['404 /x.css']) == 'asset-error'
    assert verdict({'expected_roles': '', 'kind': 'page'}, 'teacher', 'ok', [], []) == 'info'


def test_endpoint_verdicts():
    endpoint = dict(PAGE, kind='endpoint')
    assert verdict(endpoint, 'teacher', 'server-error', [], []) == 'endpoint-error'
    assert verdict(endpoint, 'teacher', 'client-error', [], []) == 'needs-input'


def test_compare():
    old = {('/a', 'admin'): {'url': '/a', 'role': 'admin', 'outcome': 'ok', 'status': 200, 'verdict': 'ok'},
           ('/gone', 'admin'): {'url': '/gone', 'role': 'admin', 'outcome': 'ok', 'status': 200, 'verdict': 'ok'}}
    new = [{'url': '/a', 'role': 'admin', 'outcome': 'server-error', 'status': 500, 'verdict': 'server-error'},
           {'url': '/b', 'role': 'admin', 'outcome': 'ok', 'status': 200, 'verdict': 'ok'}]
    changes = {(c['url'], c['change']) for c in compare(new, old)}
    assert changes == {('/a', 'outcome'), ('/a', 'status'), ('/a', 'verdict'),
                       ('/b', 'new page'), ('/gone', 'page gone')}


def test_load_progress_skips_a_half_written_line(tmp_path):
    path = tmp_path / 'progress.jsonl'
    path.write_text('{"url": "/a", "role": "admin"}\n{"url": "/b", "ro')
    assert load_progress(str(path)) == [{'url': '/a', 'role': 'admin'}]
    assert load_progress(str(tmp_path / 'missing.jsonl')) == []


def test_resuming_after_a_half_written_line_keeps_the_next_result(tmp_path):
    path = tmp_path / 'progress.jsonl'
    path.write_text('{"url": "/a", "role": "admin"}\n{"url": "/b", "ro')
    with open_progress(str(path), resume=True) as f:
        f.write('{"url": "/c", "role": "admin"}\n')
    assert [r['url'] for r in load_progress(str(path))] == ['/a', '/c']

    # A whole result that only lacks its newline is kept
    path.write_text('{"url": "/a", "role": "admin"}')
    with open_progress(str(path), resume=True) as f:
        f.write('{"url": "/c", "role": "admin"}\n')
    assert [r['url'] for r in load_progress(str(path))] == ['/a', '/c']
    open_progress(str(path), resume=False).close()
    assert load_progress(str(path)) == []


def test_slug_is_unique_per_url():
    assert slug('/learn/a?b') != slug('/learn/a_b')


def test_refuses_remote_sites_without_confirmation(tmp_path):
    try:
        main(['--inventory', str(tmp_path / 'x.json'), '--base-url', 'https://example.org'])
    except SystemExit as e:
        assert 'not a local address' in str(e)
    else:
        raise AssertionError('expected SystemExit')


PAGES = {'/start': (200, '<script>location.replace("/broken")</script>'), '/broken': (500, 'It broke'),
         '/fine': (200, 'Fine')}


@pytest.fixture
def site():
    """A small site whose /start page loads, then moves on to a page that fails, and which drops the
    connection for any other address."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in PAGES:
                self.connection.close()
                return
            status, body = PAGES[self.path]
            self.send_response(status)
            self.send_header('Content-Type', 'text/html')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown()


def run_crawl(site, tmp_path, urls, roles):
    pytest.importorskip('playwright')
    from playwright.sync_api import Error, sync_playwright
    chromium = os.environ.get('CRAWL_CHROMIUM')
    try:
        with sync_playwright() as p:
            p.chromium.launch(executable_path=chromium).close()
    except Error as e:
        pytest.skip(f'no browser: {e.message.splitlines()[0]}')
    args = Namespace(base_url=site, roles=roles, chromium=chromium, ignore_https_errors=False, concurrency=1,
                     timeout=10, settle_ms=200, screenshots='none', allow_post=False, out=str(tmp_path))
    sessions = {'cookie_name': 'sessionid', 'roles': {r: {'session_key': 'x'} for r in roles if r != 'anonymous'}}
    with open(tmp_path / 'progress.jsonl', 'w') as progress:
        return asyncio.run(crawl([dict(PAGE, url=u) for u in urls], sessions, args, set(), progress))


def test_status_is_the_final_pages(site, tmp_path):
    results, _ = run_crawl(site, tmp_path, ['/start', '/fine'], ['anonymous'])
    assert [(r['url'], r['final_url'], r['status'], r['outcome']) for r in results] == [
        ('/start', '/broken', 500, 'server-error'), ('/fine', '/fine', 200, 'ok')]


def test_a_failed_session_check_is_a_warning(site, tmp_path):
    results, warnings = run_crawl(site, tmp_path, ['/fine'], ['teacher'])
    assert [r['outcome'] for r in results] == ['ok']
    assert len(warnings) == 2 and all('teacher: could not check the session' in w for w in warnings)


def test_an_error_from_the_session_check_is_a_warning(site, tmp_path, monkeypatch):
    monkeypatch.setitem(PAGES, SESSION_CANARY, (500, 'It broke'))
    _, warnings = run_crawl(site, tmp_path, ['/fine'], ['teacher'])
    assert len(warnings) == 2 and all('returned 500' in w for w in warnings)
    monkeypatch.setitem(PAGES, SESSION_CANARY, (200, 'My account'))
    assert run_crawl(site, tmp_path, ['/fine'], ['teacher'])[1] == []


def test_failed_cleanups_are_reported_and_the_rest_still_run(monkeypatch):
    ran = []

    def broken():
        raise RuntimeError('stuck')
    monkeypatch.setattr(scenarios, '_cleanups', [
        {'module': 'a', 'func': broken}, {'module': 'a', 'func': lambda: ran.append('a')},
        {'module': 'b', 'func': lambda: ran.append('b')}])
    failed = scenarios.run_cleanups({'a'})
    assert ran == ['a']
    assert [name for name, _ in failed] == ['a.broken'] and 'stuck' in failed[0][1]


def test_a_partial_run_keeps_earlier_results_and_failed_cleanups():
    earlier = {'generated_at': 'then', 'code': 'v1', 'results': [{'id': 'm.a', 'n': 1}, {'id': 'm.b', 'n': 1}],
               'cleanup_errors': [{'cleanup': 'm.tidy', 'traceback': ''}]}
    data = {'results': [{'id': 'm.a', 'n': 2, 'run_at': 'now'}], 'cleanup_errors': []}
    merge_earlier(data, earlier, ['m.b', 'm.a'])
    assert [(r['id'], r['n'], r['run_at']) for r in data['results']] == [('m.b', 1, 'then'), ('m.a', 2, 'now')]
    # The same module's cleanup worked this time, but the warning stays
    assert [(c['cleanup'], c['run_at']) for c in data['cleanup_errors']] == [('m.tidy', 'then')]


def test_select_adds_the_scenarios_a_chosen_one_needs():
    made = [{'id': 'm.make', 'module': 'm', 'needs': []}, {'id': 'm.use', 'module': 'm', 'needs': ['m.make']},
            {'id': 'm.other', 'module': 'm', 'needs': []}]
    assert [s['id'] for s in scenarios.select(made, {'m.use'})] == ['m.make', 'm.use']
    assert scenarios.select(made, {'m'}) == scenarios.select(made, set()) == made


def test_report_links_each_covered_line_to_its_run(tmp_path):
    result = {'id': 'm.run', 'scenario': 'm.run', 'theme': None, 'title': 'A run', 'lines': ['L2', 'L3'],
              'steps': [], 'checks': [], 'manual': [], 'notes': [], 'js_errors': [], 'error': None,
              'seconds': 1, 'status': 'review'}
    write_report({'generated_at': '', 'base_url': '', 'results': [result],
                  'cleanup_errors': [{'cleanup': 'm.tidy', 'traceback': 'Trace <1>', 'run_at': 'then'}]}, str(tmp_path / 'report.html'))
    page = (tmp_path / 'report.html').read_text()
    assert page.count('id="m.run"') == 1
    line = page.split('id="L3"')[1].split('</div>')[0]
    assert 'Shown under <a href="#L2">' in line
    assert 'm.tidy (run then)' in page and 'Trace &lt;1&gt;' in page


def test_report_counts_steps_by_hand_but_not_headings(tmp_path):
    lines = scenarios.load_checklist()
    heading = next(l for l in lines if l['text'] == 'Program initial setup')
    run = {'id': 'm.run', 'scenario': 'm.run', 'theme': None, 'title': 'A run', 'steps': [], 'checks': [],
           'manual': ['Scan it <with> a phone'], 'notes': [], 'js_errors': [], 'error': None, 'seconds': 1,
           'status': 'review', 'lines': [l['id'] for l in lines if l['id'] != heading['id']]}
    write_report({'generated_at': '', 'base_url': '', 'results': [run]}, str(tmp_path / 'report.html'))
    page = (tmp_path / 'report.html').read_text()
    assert re.findall(r'data-filter="(\w+)"[^>]*><b>(\d+)</b>', page) == [
        ('all', str(len(lines) - 1)), ('failed', '0'), ('review', str(len(lines) - 1)), ('manual', '1')]
    assert f'id="{heading["id"]}"' in page and page.count('data-status="heading"') == 1
    todo = page.split('Still to do by hand')[1].split('</ul>')[0]
    assert 'Scan it &lt;with&gt; a phone' in todo and f'href="#{run["lines"][0]}"' in todo


def test_report_keeps_a_check_that_was_not_run_when_others_are_under_it(tmp_path):
    write_report({'generated_at': '', 'base_url': '', 'results': []}, str(tmp_path / 'report.html'))
    page = (tmp_path / 'report.html').read_text()
    login = next(l for l in scenarios.load_checklist() if l['text'].startswith('Login: '))
    assert f'href="#{login["id"]}"' in page.split('Still to do by hand')[1].split('</ul>')[0]


def test_plan_runs_a_scenario_after_the_themed_one_it_needs():
    made = [{'id': 'm.fill', 'themed': True, 'needs': []}, {'id': 'm.review', 'themed': False, 'needs': ['m.fill']},
            {'id': 'm.other', 'themed': False, 'needs': []}]

    def order(themes):
        return [run_id for _, _, run_id in plan(made, 'base', themes)]

    assert order(['base', 'x']) == ['m.fill@base', 'm.review', 'm.other', 'm.fill@x']
    assert order(['x']) == ['m.other', 'm.fill@x', 'm.review']


def test_slot_around_stays_in_progress_and_ends_today():
    day = datetime(2026, 12, 29)
    assert slot_around(day.replace(hour=12)) == (day.replace(hour=11, minute=30), day.replace(hour=12, minute=30))
    assert slot_around(day.replace(second=5)) == (day, day.replace(minute=30, second=5))
    late = day.replace(hour=23, minute=57)
    assert slot_around(late)[1] == day.replace(hour=23, minute=59, second=59)
    assert slot_around(late.replace(minute=58, second=30)) is None
