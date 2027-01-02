"""The review page for a screens.py run: the release checklist with each
covered line's screenshots and checks, and the steps still to do by hand."""

import html
from collections import Counter

from scenarios import load_checklist, load_scenarios

STATUS_TEXT = {'failed': 'Failed', 'review': 'Review', 'manual': 'By hand'}

CSS = """
/* VOICE work: a sign-off sheet colleagues go through line by line
   IDEA the release checklist itself, each line stamped with what the run found
   PICTURE a map of the checklist, one cell per line coloured by status
   COLOUR pale pink ground, ink, teal for lines to review, claret for failures
   TYPE Libre Franklin 800 + Libre Franklin
   LAYOUT title and tally (which filters) across the top; a section list on the left
     and one section at a time on the right, its lines folded until opened; on a
     phone the section list wraps into rows of buttons above the lines */
:root{color-scheme:light dark;--bg:light-dark(#ffe3dc,#1c1512);--ink:light-dark(#1a1817,#f3ebe7);--soft:light-dark(#5c504b,#b9aca6);--card:light-dark(#fff6f2,#2a201c);--rule:light-dark(#e8c2b8,#4a3a33);--teal:light-dark(#0d7680,#4fb3bc);--claret:light-dark(#990f3d,#f0628f);--grey:light-dark(#c9b5ae,#5a4a44)}
:root[data-theme=light]{color-scheme:light}
:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
[hidden]{display:none!important}
body{background:var(--bg);color:var(--ink);font:16px/1.55 'Libre Franklin',system-ui,sans-serif;margin:0;overflow-x:clip}
.band{padding-block:clamp(24px,4vw,48px);padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}
.wrap{max-width:1240px;margin:0 auto}
h1{font-weight:800;font-size:clamp(32px,5vw,48px);line-height:1.05;letter-spacing:-.02em;margin:0 0 8px}
h2{font-weight:800;font-size:26px;line-height:1.15;letter-spacing:-.01em;margin:0}
h3{font-size:19px;margin:0}
.theme{font-size:14px;font-weight:600;color:var(--teal);margin-left:6px;white-space:nowrap}
.meta{color:var(--soft);margin:0}
.runs{color:var(--soft);font-size:14px;margin-top:4px}
.runs summary{cursor:pointer}
.runs ul{margin:4px 0 0;padding-left:20px}
.tally{display:flex;flex-wrap:wrap;gap:8px;margin:20px 0 4px}
.tally button{font:inherit;text-align:left;color:var(--ink);background:transparent;border:1px solid var(--rule);border-radius:6px;padding:8px 14px;cursor:pointer;min-width:7.5em}
.tally button:hover{border-color:var(--ink)}
.tally button[aria-pressed=true]{background:var(--ink);color:var(--bg);border-color:var(--ink)}
.tally b{font-size:30px;font-weight:800;display:block;line-height:1.05}
.tally span{font-size:14px}
.tally i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px}
.layout{display:grid;grid-template-columns:minmax(0,1fr);gap:20px 32px;margin-top:24px}
@media(min-width:900px){.layout{grid-template-columns:260px minmax(0,1fr)}}
.side{display:flex;flex-direction:column;gap:2px;align-self:start}
@media(min-width:900px){.side{position:sticky;top:12px;max-height:calc(100vh - 24px);overflow-y:auto;padding-right:4px}}
.side h5{font-size:13px;font-weight:600;color:var(--soft);margin:14px 0 4px}
.side button{font:inherit;font-size:15px;text-align:left;color:var(--ink);background:transparent;border:0;border-left:3px solid transparent;padding:6px 8px;cursor:pointer;display:flex;justify-content:space-between;gap:8px;align-items:baseline;border-radius:0 4px 4px 0}
.side button:hover{background:var(--card)}
.side button[aria-current=true]{border-left-color:var(--ink);background:var(--card);font-weight:700}
.side button.none{opacity:.45}
.mini{display:flex;gap:6px;font-size:13px;font-weight:700;flex:none;font-variant-numeric:tabular-nums}
.mini .f{color:var(--claret)}.mini .r{color:var(--teal)}.mini .m{color:var(--soft)}
@media(max-width:899px){.side{flex-direction:row;flex-wrap:wrap;gap:6px;padding-bottom:10px;border-bottom:1px solid var(--rule)}.side h5{display:none}.side button{flex:0 1 auto;border:1px solid var(--rule);border-radius:4px;padding:5px 9px;font-size:14px}.side button[aria-current=true]{border-color:var(--ink)}}
.bar{position:sticky;top:env(safe-area-inset-top,0px);z-index:2;background:var(--bg);display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;padding:8px 0 10px;border-bottom:2px solid var(--ink);margin-bottom:12px}
.bar input{font:inherit;font-size:16px;flex:1 1 14em;padding:7px 10px;border:1px solid var(--soft);border-radius:4px;background:var(--card);color:var(--ink)}
.bar button{font:inherit;font-size:14px;padding:6px 12px;border:1px solid var(--ink);background:transparent;color:var(--ink);border-radius:4px;cursor:pointer}
#showing{font-size:14px;color:var(--soft);flex-basis:100%}
.sec h2,.view>h2{margin-bottom:2px}
.sec .meta{margin-bottom:10px}
.row{border-bottom:1px solid var(--rule);scroll-margin-top:110px}
.row>summary,div.row{display:flex;gap:10px;align-items:baseline;padding:7px 0 7px calc(var(--d,0)*20px)}
.row>summary{cursor:pointer;list-style:none}
.row>summary::-webkit-details-marker{display:none}
.row>summary::before,div.row::before{content:'';flex:none;width:12px}
.row>summary::before{content:'\\25B8';font-size:13px;color:var(--soft);transition:transform .15s}
.row[open]>summary::before{transform:rotate(90deg)}
.row>summary:hover .txt{text-decoration:underline}
.row.d0 .txt{font-weight:700}
.row.ctx{opacity:.55}
.txt{flex:1}
.see{font-size:14px;color:var(--soft)}.see a{color:inherit}
.cnt{font-size:13px;color:var(--soft);white-space:nowrap;flex:none}
.cards{padding:0 0 10px calc(var(--d,0)*20px + 22px)}
.chip{font-size:13px;font-weight:600;padding:1px 8px;border-radius:3px;color:#fff;white-space:nowrap;flex:none}
.chip.s-manual{color:var(--ink)}
.s-review{background:var(--teal)}.s-failed{background:var(--claret)}.s-manual{background:var(--grey)}
.cells a.hand,.key i.hand{background:linear-gradient(135deg,var(--teal) 50%,var(--grey) 50%)}
.row[data-status=heading] .txt{font-weight:600}
.attn.todo{border-left-color:var(--grey)}
.empty{color:var(--soft);padding:24px 0}
.attn{background:var(--card);border:1px solid var(--rule);border-left:4px solid var(--claret);border-radius:6px;padding:14px 16px;margin:14px 0 22px}
.attn ul{margin:8px 0 0;padding-left:20px}
.attn a{color:inherit}
.attn .detail{margin-left:4px}
.map{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:14px 18px;margin-top:12px}
.map h4{font-size:13px;margin:0 0 4px;font-weight:600}
.map h4 a{color:inherit;text-decoration:none}
.map h4 a:hover{text-decoration:underline}
.cells{display:flex;flex-wrap:wrap;gap:3px}
.cells a{width:14px;height:14px;border-radius:2px;display:block}
.key{display:flex;gap:16px;flex-wrap:wrap;font-size:14px;color:var(--soft);margin-top:14px}
.key i{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.card{background:var(--card);border:1px solid var(--rule);border-radius:6px;padding:16px;margin:6px 0 12px}
.card ul{margin:8px 0;padding-left:0;list-style:none}
.card li{padding:2px 0}
.ok{color:var(--teal);font-weight:700}.bad{color:var(--claret);font-weight:700}
.detail{color:var(--soft);font-size:14px;overflow-wrap:anywhere}
.gallery{display:flex;gap:14px;overflow-x:auto;scroll-snap-type:x mandatory;padding-bottom:8px;margin-top:10px}
.gallery figure{flex:0 0 min(560px,88%);scroll-snap-align:start;margin:0}
.gallery img{width:100%;height:340px;object-fit:cover;object-position:top;border:1px solid var(--rule);border-radius:4px;background:#fff}
figcaption{font-size:14px;margin-top:6px}
figcaption code{color:var(--soft);font-size:13px;overflow-wrap:anywhere}
.nav{display:flex;gap:8px;margin-top:6px}
.nav button{font:inherit;font-size:14px;padding:6px 14px;border:1px solid var(--ink);background:transparent;color:var(--ink);border-radius:4px;cursor:pointer}
.tabs{display:flex;flex-wrap:wrap;gap:4px;margin:10px 0 12px;border-bottom:1px solid var(--rule)}
.card>.tabs:first-child{margin-top:0}
.tabs button{font:inherit;font-size:14px;font-weight:600;padding:6px 14px;border:1px solid transparent;border-bottom:none;background:transparent;color:var(--soft);border-radius:4px 4px 0 0;cursor:pointer;margin-bottom:-1px}
.tabs button[aria-selected=true]{background:var(--bg);color:var(--ink);border-color:var(--rule)}
button:focus-visible,summary:focus-visible,input:focus-visible{outline:2px solid var(--teal);outline-offset:1px}
details pre{overflow-x:auto;font-size:13px;background:var(--bg);padding:10px}
@media(max-width:600px){.bar{gap:6px}.bar input{flex:1 1 0}.bar button{padding:6px 8px;font-size:13px}.cards{padding-left:0}.row>summary,div.row{padding-left:calc(var(--d,0)*10px)}.cnt{display:none}}
"""

SCRIPT = """{
for (const g of document.querySelectorAll('.shots')) {
  const strip = g.querySelector('.gallery');
  const step = d => strip.scrollBy({left: d * strip.clientWidth * 0.8, behavior: 'smooth'});
  g.querySelector('.prev').addEventListener('click', () => step(-1));
  g.querySelector('.next').addEventListener('click', () => step(1));
  strip.addEventListener('keydown', e => { if (e.key === 'ArrowRight') step(1); if (e.key === 'ArrowLeft') step(-1); });
}
for (const list of document.querySelectorAll('.tabs')) {
  const tabs = [...list.querySelectorAll('[role=tab]')];
  const pick = t => {
    for (const o of tabs) {
      const on = o === t;
      o.setAttribute('aria-selected', on);
      o.tabIndex = on ? 0 : -1;
      document.getElementById(o.getAttribute('aria-controls')).hidden = !on;
    }
    t.focus();
  };
  list.addEventListener('click', e => { const t = e.target.closest('[role=tab]'); if (t) pick(t); });
  list.addEventListener('keydown', e => {
    const i = tabs.indexOf(document.activeElement);
    if (e.key === 'ArrowRight') pick(tabs[(i + 1) % tabs.length]);
    if (e.key === 'ArrowLeft') pick(tabs[(i - 1 + tabs.length) % tabs.length]);
  });
}
// Sections, status filter and search
const rows = [...document.querySelectorAll('.row')];
const secs = [...document.querySelectorAll('.sec')];
const navs = [...document.querySelectorAll('.side [data-view]')];
const filters = [...document.querySelectorAll('[data-filter]')];
const q = document.getElementById('q');
const main = document.getElementById('main');
const overview = document.getElementById('v-overview');
const empty = document.getElementById('empty');
const showing = document.getElementById('showing');
const NAMES = {failed: 'failed', review: 'to review', manual: 'by-hand'};
// A line can have screenshots to review and a step by hand too
const isStatus = (r, s) => s === 'all' || (s === 'manual' ? 'hand' in r.dataset : r.dataset.status === s);
let view = 'overview', status = 'all';
const shownView = () => {
  const term = q.value.trim();
  if (term) return 'all';
  return view === 'overview' && status !== 'all' ? 'all' : view;
};
const apply = () => {
  const term = q.value.trim().toLowerCase();
  const filtering = status !== 'all' || !!term;
  const v = shownView();
  const match = new Set(), ctx = new Set();
  for (const r of rows) {
    if (isStatus(r, status) && (!term || r.dataset.q.includes(term))) {
      match.add(r.id);
      for (const a of r.dataset.anc.split(' ')) if (a) ctx.add(a);
    }
  }
  const secHas = new Set();
  let n = 0;
  for (const r of rows) {
    const on = match.has(r.id) || ctx.has(r.id);
    r.hidden = !on;
    r.classList.toggle('ctx', filtering && !match.has(r.id));
    if (on) secHas.add(r.dataset.sec);
    if (match.has(r.id) && r.dataset.status !== 'heading' && (v === 'all' || v === r.dataset.sec)) n++;
  }
  let any = false;
  for (const s of secs) {
    const on = (v === 'all' || v === s.dataset.sec) && secHas.has(s.dataset.sec);
    s.hidden = !on;
    any = any || on;
  }
  overview.hidden = v !== 'overview';
  empty.hidden = any || v === 'overview';
  for (const b of navs) {
    b.setAttribute('aria-current', b.dataset.view === v ? 'true' : 'false');
    if (b.dataset.sec) b.classList.toggle('none', filtering && !secHas.has(b.dataset.view));
  }
  for (const f of filters) f.setAttribute('aria-pressed', f.dataset.filter === status ? 'true' : 'false');
  const what = (status === 'all' ? '' : NAMES[status] + ' ') + (n === 1 ? 'line' : 'lines');
  const where = v === 'all' ? 'in all sections' : 'in this section';
  showing.textContent = v === 'overview' ? 'Pick a section, a status above, or search.'
    : `${n} ${what} ${where}` + (term ? ` matching \\u201c${q.value.trim()}\\u201d` : '') + '.';
};
const toTop = () => { const y = main.getBoundingClientRect().top + window.scrollY - 8; if (window.scrollY > y) window.scrollTo(0, y); };
const route = () => {
  const h = decodeURIComponent(location.hash.slice(1)) || 'overview';
  if (h === 'overview' || h === 'all') { view = h; apply(); toTop(); return; }
  const el = document.getElementById(h);
  if (!el || !el.classList.contains('row')) { apply(); return; }
  view = el.dataset.sec;
  if (el.tagName === 'DETAILS') el.open = true;
  if (el.dataset.depth !== '0') {
    if (!(isStatus(el, status) && el.dataset.q.includes(q.value.trim().toLowerCase()))) { status = 'all'; q.value = ''; }
    apply();
    el.scrollIntoView({block: 'start'});
  } else { apply(); toTop(); }
};
for (const b of navs) b.addEventListener('click', () => {
  q.value = '';
  if (location.hash === '#' + b.dataset.view) route(); else location.hash = b.dataset.view;
});
// The tally counts the whole checklist, so picking a status shows it across all sections
for (const f of filters) f.addEventListener('click', () => {
  status = f.dataset.filter;
  if (status !== 'all' && view !== 'all') { view = 'all'; history.replaceState(null, '', '#all'); }
  apply(); toTop();
});
q.addEventListener('input', apply);
document.getElementById('open-all').addEventListener('click', () => {
  for (const d of main.querySelectorAll('.sec:not([hidden]) details.row:not([hidden])')) d.open = true;
});
document.getElementById('close-all').addEventListener('click', () => {
  for (const d of main.querySelectorAll('.sec:not([hidden]) details.row')) d.open = false;
});
window.addEventListener('hashchange', route);
route();
}"""


def esc(s):
    return html.escape(str(s), quote=True)


def line_status(line, results, headings=()):
    """'heading' is a line that only groups the ones under it, so it isn't a check."""
    found = [r for r in results if line['id'] in r['lines']]
    if not found and line['id'] in headings:
        return 'heading'
    if any(r['status'] == 'failed' for r in found):
        return 'failed'
    return 'review' if found else 'manual'


def heading(title, line_text, extra=''):
    """The card's title, left out when it only repeats the checklist line above it."""
    shown = esc(title) if title != line_text else ''
    return f'<h3>{shown}{extra}</h3>' if shown or extra else ''


def short(text, n=40):
    """A section's name for the section list: the part before a colon, or the start of the text."""
    if len(text) <= n:
        return text
    head = text.split(':')[0]
    return head if len(head) <= n else text[:n - 1].rstrip() + '…'


# The (run time, code) most results came from; set by write_report so re-run cards can say so
_MAIN_RUN = None


def run_of(r):
    return (r.get('run_at'), r.get('code'))


def card(r, line_text, tabbed=False):
    """One scenario run; in a theme tabset the title and box come from the tabset."""
    if tabbed:
        out = [f'<div class="panel" id="{esc(r["id"])}" role="tabpanel" aria-labelledby="tab-{esc(r["id"])}">']
    else:
        theme = f' <span class="theme">{esc(r["theme"])} theme</span>' if r.get('theme') else ''
        out = [f'<div class="card" id="{esc(r["id"])}">{heading(r["title"], line_text, theme)}']
    if _MAIN_RUN and run_of(r) != _MAIN_RUN and r.get('run_at'):
        out.append(f'<p class="detail">Re-run {esc(r["run_at"])} against code {esc(r.get("code") or "?")}.</p>')
    if r['error']:
        out.append(f'<p class="bad">Stopped: {esc(r["error"])}</p>')
    if r['checks']:
        out.append('<ul>' + ''.join(
            f'<li><span class="{"ok" if c["ok"] else "bad"}">{"✓" if c["ok"] else "✗"}</span> {esc(c["label"])}'
            + (f' <span class="detail">({esc(c["detail"])})</span>' if c['detail'] else '') + '</li>'
            for c in r['checks']) + '</ul>')
    if r['steps']:
        figs = ''.join(f'<figure><a href="{esc(s["shot"])}" target="_blank"><img loading="lazy" src="{esc(s["shot"])}" '
                       f'alt="{esc(s["caption"])}"></a><figcaption>{i}. {esc(s["caption"])} <code>{esc(s["url"])}</code>'
                       f'</figcaption></figure>' for i, s in enumerate(r['steps'], 1))
        out.append(f'<div class="shots"><div class="gallery" tabindex="0">{figs}</div><div class="nav">'
                   '<button class="prev" type="button">Previous</button><button class="next" type="button">Next'
                   f'</button></div></div>')
    for label, key in (('Still to check by hand', 'manual'), ('Notes', 'notes'), ('JavaScript errors', 'js_errors')):
        if r[key]:
            out.append(f'<p><b>{label}:</b></p><ul>' + ''.join(f'<li class="detail">{esc(x)}</li>' for x in r[key]) + '</ul>')
    if r.get('traceback'):
        out.append(f'<details><summary>Traceback</summary><pre>{esc(r["traceback"])}</pre></details>')
    out.append('</div>')
    return ''.join(out)


def theme_tabs(runs, line_text):
    """A themed scenario's runs as one box with a tab per theme, opening on a failed one if any."""
    runs = sorted(runs, key=lambda r: r['theme'] or '')
    shown = next((r for r in runs if r['status'] == 'failed'), runs[0])
    tabs = ''.join(
        f'<button type="button" role="tab" id="tab-{esc(r["id"])}" aria-controls="{esc(r["id"])}" '
        f'aria-selected="{"true" if r is shown else "false"}" tabindex="{0 if r is shown else -1}">{esc(r["theme"])}'
        + (' <span class="bad">✗</span>' if r['status'] == 'failed' else '') + '</button>' for r in runs)
    panels = ''.join(card(r, line_text, tabbed=True).replace('role="tabpanel"', 'role="tabpanel" hidden', 1)
                     if r is not shown else card(r, line_text, tabbed=True) for r in runs)
    return (f'<div class="card">{heading(runs[0]["title"], line_text)}'
            f'<div class="tabs" role="tablist" aria-label="Theme">{tabs}</div>{panels}</div>')


def row(l, st, anc, sec, runs_by_scenario, elsewhere=(), hand=False):
    """One checklist line; a line with runs folds open to show them, and starts open if it failed.
    `elsewhere` holds the lines whose cards show the other runs that cover this one; `hand` marks a line with a
    step still to do by hand."""
    runs = [r for rs in runs_by_scenario for r in rs]
    attrs = (f'id="{l["id"]}" class="row d{l["depth"]}" style="--d:{l["depth"]}" data-depth="{l["depth"]}" '
             f'data-status="{st}"{" data-hand" if hand else ""} data-sec="{sec}" data-anc="{" ".join(anc)}" '
             f'data-q="{esc(" ".join([l["text"]] + [r["title"] for r in runs]).lower())}"')
    head = f'<span class="chip s-{st}">{STATUS_TEXT[st]}</span>' if st != 'heading' else ''
    head += f'<span class="txt">{esc(l["text"])}</span>'
    if hand and st != 'manual':
        head += f'<span class="chip s-manual">{STATUS_TEXT["manual"]}</span>'
    links = ', '.join(f'<a href="#{e["id"]}">{esc(short(e["text"], 40))}</a>' for e in elsewhere)
    if links:
        links = f'<span class="see">Shown under {links}</span>'
    if not runs:
        return f'<div {attrs}>{head}{links}</div>'
    shots = sum(len(r['steps']) for r in runs)
    count = (f'{len(runs)} runs' if len(runs) > 1 else '1 run') + (f' · {shots} shots' if shots else '')
    cards = ''.join(theme_tabs(rs, l['text']) if len(rs) > 1 else card(rs[0], l['text']) for rs in runs_by_scenario)
    return (f'<details {attrs}{" open" if st == "failed" else ""}><summary>{head}<span class="cnt">{count}</span>'
            f'</summary><div class="cards">{links}{cards}</div></details>')


def write_report(data, path):
    global _MAIN_RUN
    results = data['results']
    run_counts = Counter(run_of(r) for r in results if r.get('run_at'))
    _MAIN_RUN = run_counts.most_common(1)[0][0] if len(run_counts) > 1 else None
    lines = load_checklist()
    # A line with others under it is a check of its own if any scenario covers it, even one left out of this run
    covered = {lid for s in load_scenarios() for lid in s['lines']}
    headings = {l['id'] for l, after in zip(lines, lines[1:]) if after['depth'] > l['depth']} - covered
    status = {l['id']: line_status(l, results, headings) for l in lines}
    # Each step still to do by hand, with the lines whose runs ask for it
    todo = {}
    for r in results:
        for step in r['manual']:
            todo.setdefault(step, {})[r['lines'][0]] = True
    hand = {lid for lids in todo.values() for lid in lids} | {lid for lid, st in status.items() if st == 'manual'}

    def count(ids):
        """How many of these lines are failed, to review and by hand; one can be in both of the last two."""
        c = Counter(status[lid] for lid in ids)
        c['manual'] = sum(lid in hand for lid in ids)
        return c
    counts = count(status)
    # Each run's card goes under the first line it covers; its other lines link there
    first_line, other_lines = {}, {}
    for r in results:
        first_line.setdefault(r['lines'][0], []).append(r)
        for lid in r['lines'][1:]:
            other_lines.setdefault(lid, {})[r['lines'][0]] = True
    by_id = {l['id']: l for l in lines}

    # One section per top-level checklist line, holding the lines under it
    sections, stack = [], []
    for l in lines:
        if l['depth'] == 0:
            sections.append({'line': l, 'rows': [], 'lines': []})
        sec = sections[-1]
        stack = stack[:l['depth']]
        by_scenario = {}
        for r in first_line.get(l['id'], []):
            by_scenario.setdefault(r.get('scenario', r['id']), []).append(r)
        sec['rows'].append(row(l, status[l['id']], [a['id'] for a in stack], sec['line']['id'],
                               list(by_scenario.values()),
                               [by_id[first] for first in other_lines.get(l['id'], ()) if first != l['id']],
                               l['id'] in hand))
        sec['lines'].append(l)
        stack.append(l)

    def mini(c):
        return ('<span class="mini">' + ''.join(
            f'<span class="{k[0]}" title="{c[k]} {STATUS_TEXT[k].lower()}">{c[k]}</span>'
            for k in ('failed', 'review', 'manual') if c[k]) + '</span>')

    side, group = [], None
    for s in sections:
        if s['line']['group'] != group:
            group = s['line']['group']
            side.append(f'<h5>{esc(group)}</h5>')
        sid = s['line']['id']
        side.append(f'<button type="button" data-view="{sid}" data-sec="1" title="{esc(s["line"]["text"])}">'
                    f'<span>{esc(short(s["line"]["text"]))}</span>{mini(count([l["id"] for l in s["lines"]]))}</button>')

    body = []
    for s in sections:
        n = sum(status[l['id']] != 'heading' for l in s['lines'])
        body.append(f'<section class="sec" data-sec="{s["line"]["id"]}" hidden><h2>{esc(s["line"]["text"])}</h2>'
                    f'<p class="meta">{esc(s["line"]["group"])} · {n} {"line" if n == 1 else "lines"}</p>'
                    + ''.join(s['rows']) + '</section>')

    # The overview: what failed, then a map of the checklist, one block per section
    sec_of = {l['id']: s for s in sections for l in s['lines']}
    failed = [l for l in lines if status[l['id']] == 'failed']
    attn = ('<div class="attn"><b>Failed lines</b><ul>' + ''.join(
        f'<li><a href="#{l["id"]}">{esc(l["text"])}</a><span class="detail">{esc(short(sec_of[l["id"]]["line"]["text"]))}'
        f'</span></li>' for l in failed) + '</ul></div>') if failed else '<div class="attn">No line failed.</div>'
    by_hand = [(step, [by_id[lid] for lid in lids]) for step, lids in todo.items()]
    by_hand += [(l['text'], [l]) for l in lines if status[l['id']] == 'manual']
    if by_hand:
        attn += ('<div class="attn todo"><b>Still to do by hand</b><ul>' + ''.join(
            f'<li>{esc(step)} <span class="detail">'
            + ', '.join(f'<a href="#{l["id"]}">{esc(short(sec_of[l["id"]]["line"]["text"]))}</a>' for l in at)
            + '</span></li>' for step, at in by_hand) + '</ul></div>')
    if data.get('cleanup_errors'):
        attn += ('<div class="attn"><b>Clean-up that failed, so its test data may still be on the site</b><ul>' + ''.join(
            f'<li>{esc(c["cleanup"])}{" (run " + esc(c["run_at"]) + ")" if c.get("run_at") else ""}'
            f'<details><summary>Traceback</summary><pre>{esc(c["traceback"])}</pre></details></li>'
            for c in data['cleanup_errors']) + '</ul></div>')
    cells = ''.join(
        f'<div><h4><a href="#{s["line"]["id"]}">{esc(short(s["line"]["text"], 48))}</a></h4><div class="cells">'
        + ''.join(f'<a class="s-{status[c["id"]]}{" hand" if c["id"] in hand and status[c["id"]] == "review" else ""}" '
                  f'href="#{c["id"]}" title="{esc(c["text"][:80])}: {STATUS_TEXT[status[c["id"]]]}'
                  f'{", with a step by hand" if c["id"] in hand and status[c["id"]] != "manual" else ""}"></a>'
                  for c in s['lines'] if status[c['id']] != 'heading') + '</div></div>'
        for s in sections)

    code = f' · code {esc(data["code"])}' if data.get('code') else ''
    when = f"Run {esc(data['generated_at'])} against {esc(data['base_url'])}{code}."
    runs = ''
    if _MAIN_RUN:
        when = (f'Results from {len(results)} scenario runs against a local seeded copy, most run {esc(_MAIN_RUN[0])} '
                f'against code {esc(_MAIN_RUN[1])}; cards from a later run say so.')
        runs = ('<details class="runs"><summary>Which runs</summary><ul>' + ''.join(
            f'<li>{n} run {esc(at)} against code {esc(c)}</li>'
            for (at, c), n in sorted(run_counts.items(), key=lambda kv: kv[0][0] or '')) + '</ul></details>')
    tally = ''.join(
        f'<button type="button" data-filter="{k}" aria-pressed="{"true" if k == "all" else "false"}">'
        f'<b>{n}</b><span>{"<i class=s-" + k + "></i>" if k != "all" else ""}{label}</span></button>'
        for k, n, label in (('all', sum(st != 'heading' for st in status.values()), 'all lines'), ('failed', counts['failed'], 'failed'),
                            ('review', counts['review'], 'to review'), ('manual', counts['manual'], 'with a step by hand')))
    page = f"""<title>Release Screenshots</title>
<meta name="claude:viewport-fit-sides" content="cover">
<meta name="claude:search" content="A release sign-off sheet for the ESP website: the manual release checklist, split into sections with a status filter and search, each line marked for review, failed or with a step still to do by hand and folding open to the screenshots and database checks a scripted browser run took for it. Like a QA test report or screenshot gallery.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;600;800&display=swap" rel="stylesheet">
<style>{CSS}</style>
<div class="band"><div class="wrap">
<h1>Release screenshots</h1>
<p class="meta">{when} Open a line to see the run's screenshots and checks, with a tab per theme for pages each theme draws differently; lines marked "By hand" also have a step that needs a person.</p>
{runs}
<div class="tally" role="group" aria-label="Show lines">{tally}</div>
<div class="layout">
<nav class="side" aria-label="Sections"><button type="button" data-view="overview">Overview</button><button type="button" data-view="all"><span>All sections</span>{mini(counts)}</button>{''.join(side)}</nav>
<main id="main">
<div class="bar"><input id="q" type="search" placeholder="Search every line" aria-label="Search checklist lines"><button type="button" id="open-all">Open all</button><button type="button" id="close-all">Close all</button><span id="showing" aria-live="polite"></span></div>
<section class="view" id="v-overview"><h2>Overview</h2>{attn}
<div class="key"><span><i class="s-review"></i>Screenshots to review</span><span><i class="s-failed"></i>A check failed or the scenario stopped</span><span><i class="hand"></i>Screenshots to review and a step by hand</span><span><i class="s-manual"></i>Not covered: check by hand</span></div>
<div class="map">{cells}</div></section>
{''.join(body)}
<p class="empty" id="empty" hidden>No lines match. Clear the search or pick another status.</p>
</main>
</div>
</div></div>
<script>{SCRIPT}</script>
"""
    with open(path, 'w', encoding='utf-8') as f:
        f.write(page)
