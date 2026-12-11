"""The review page for a screens.py run: the release checklist with each
covered line's screenshots and checks, and the lines still to check by hand."""

import html
from collections import Counter

from scenarios import load_checklist

STATUS_TEXT = {'failed': 'Failed', 'review': 'Review', 'manual': 'By hand'}

CSS = """
/* VOICE work: a sign-off sheet colleagues go through line by line
   IDEA the release checklist itself, each line stamped with what the run found
   PICTURE a map of the checklist, one cell per line coloured by status
   COLOUR pale pink ground, ink, teal for lines to review, claret for failures
   TYPE Libre Franklin 800 + Libre Franklin
   LAYOUT title and tally across the top, map full width, then the checklist */
:root{color-scheme:light dark;--bg:light-dark(#ffe3dc,#1c1512);--ink:light-dark(#1a1817,#f3ebe7);--soft:light-dark(#5c504b,#b9aca6);--card:light-dark(#fff6f2,#2a201c);--rule:light-dark(#e8c2b8,#4a3a33);--teal:light-dark(#0d7680,#4fb3bc);--claret:light-dark(#990f3d,#f0628f);--grey:light-dark(#c9b5ae,#5a4a44)}
:root[data-theme=light]{color-scheme:light}
:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
body{background:var(--bg);color:var(--ink);font:16px/1.55 'Libre Franklin',system-ui,sans-serif;margin:0;overflow-x:clip}
.band{padding-block:clamp(24px,4vw,48px);padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}
.wrap{max-width:1240px;margin:0 auto}
h1{font-weight:800;font-size:clamp(32px,5vw,48px);line-height:1.05;letter-spacing:-.02em;margin:0 0 8px}
h2{font-weight:800;font-size:26px;letter-spacing:-.01em;margin:40px 0 4px;border-top:2px solid var(--ink);padding-top:10px}
h3{font-size:19px;margin:0}
.theme{font-size:14px;font-weight:600;color:var(--teal);margin-left:6px;white-space:nowrap}
.meta{color:var(--soft);margin:0}
.tally{display:flex;flex-wrap:wrap;gap:8px 28px;margin:20px 0 4px}
.tally b{font-size:32px;font-weight:800;display:block;line-height:1}
.tally span{font-size:14px;color:var(--soft)}
.map{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:14px 18px;margin-top:18px}
.map h4{font-size:13px;margin:0 0 4px;font-weight:600}
.cells{display:flex;flex-wrap:wrap;gap:3px}
.cells a{width:14px;height:14px;border-radius:2px;display:block}
.s-review{background:var(--teal)}.s-failed{background:var(--claret)}.s-manual{background:var(--grey)}
.key{display:flex;gap:16px;flex-wrap:wrap;font-size:14px;color:var(--soft);margin-top:14px}
.key i{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.line{display:flex;gap:10px;align-items:baseline;padding:5px 0;border-bottom:1px solid var(--rule)}
.chip{font-size:13px;font-weight:600;padding:1px 8px;border-radius:3px;color:#fff;white-space:nowrap;flex:none}
.chip.s-manual{color:var(--ink)}
.line a{color:inherit}
.card{background:var(--card);border:1px solid var(--rule);border-radius:6px;padding:16px;margin:10px 0 18px}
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
.tabs button:focus-visible{outline:2px solid var(--teal);outline-offset:1px}
details pre{overflow-x:auto;font-size:13px;background:var(--bg);padding:10px}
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
}"""


def esc(s):
    return html.escape(str(s), quote=True)


def line_status(line, results):
    found = [r for r in results if line['id'] in r['lines']]
    if any(r['status'] == 'failed' for r in found):
        return 'failed'
    return 'review' if found else 'manual'


def heading(title, line_text, extra=''):
    """The card's title, left out when it only repeats the checklist line above it."""
    shown = esc(title) if title != line_text else ''
    return f'<h3>{shown}{extra}</h3>' if shown or extra else ''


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


def write_report(data, path):
    global _MAIN_RUN
    results = data['results']
    run_counts = Counter(run_of(r) for r in results if r.get('run_at'))
    _MAIN_RUN = run_counts.most_common(1)[0][0] if len(run_counts) > 1 else None
    lines = load_checklist()
    status = {l['id']: line_status(l, results) for l in lines}
    counts = Counter(status.values())
    first_line = {}
    for r in results:
        first_line.setdefault(r['lines'][0], []).append(r)

    # The map: one block per top-level checklist line, one cell per line under it
    blocks, current = [], None
    for l in lines:
        if l['depth'] == 0:
            current = {'line': l, 'cells': []}
            blocks.append(current)
        current['cells'].append(l)
    cells = ''.join(
        f'<div><h4>{esc(b["line"]["text"][:48])}</h4><div class="cells">'
        + ''.join(f'<a class="s-{status[c["id"]]}" href="#{c["id"]}" title="{esc(c["text"][:80])}: '
                  f'{STATUS_TEXT[status[c["id"]]]}"></a>' for c in b['cells']) + '</div></div>'
        for b in blocks)

    body, group = [], None
    for l in lines:
        if l['group'] != group:
            group = l['group']
            body.append(f'<h2>{esc(group)}</h2>')
        st = status[l['id']]
        pad = 18 * l['depth']
        weight = ';font-weight:700' if l['depth'] == 0 else ''
        body.append(f'<div class="line" id="{l["id"]}" style="padding-left:{pad}px{weight}">'
                    f'<span class="chip s-{st}">{STATUS_TEXT[st]}</span><span>{esc(l["text"])}</span></div>')
        by_scenario = {}
        for r in first_line.get(l['id'], []):
            by_scenario.setdefault(r.get('scenario', r['id']), []).append(r)
        for runs in by_scenario.values():
            body.append(theme_tabs(runs, l['text']) if len(runs) > 1 else card(runs[0], l['text']))

    code = f' · code {esc(data["code"])}' if data.get('code') else ''
    when = f"Run {esc(data['generated_at'])} against {esc(data['base_url'])}{code}."
    if _MAIN_RUN:
        when = ('Results from several runs against a local seeded copy: '
                + '; '.join(f'{n} run {esc(at)} against code {esc(c)}'
                            for (at, c), n in sorted(run_counts.items(), key=lambda kv: kv[0][0] or '')) + '. '
                'Cards from a later run say so.')
    page = f"""<title>Release Screenshots</title>
<meta name="claude:viewport-fit-sides" content="cover">
<meta name="claude:search" content="A release sign-off sheet for the ESP website: the manual release checklist, each line marked for review, failed or still to check by hand, with the screenshots and database checks a scripted browser run took for it. Like a QA test report or screenshot gallery.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;600;800&display=swap" rel="stylesheet">
<style>{CSS}</style>
<div class="band"><div class="wrap">
<h1>Release screenshots</h1>
<p class="meta">{when} Each covered line has the run's screenshots and checks, with a tab per theme for pages each theme draws differently; grey lines still need a person.</p>
<div class="tally"><div><b>{counts['review']}</b><span>lines to review</span></div><div><b>{counts['failed']}</b><span>failed</span></div><div><b>{counts['manual']}</b><span>still by hand</span></div><div><b>{len(results)}</b><span>scenario runs</span></div></div>
<div class="key"><span><i class="s-review"></i>Screenshots to review</span><span><i class="s-failed"></i>A check failed or the scenario stopped</span><span><i class="s-manual"></i>Not covered: check by hand</span></div>
<div class="map">{cells}</div>
{''.join(body)}
</div></div>
<script>{SCRIPT}</script>
"""
    with open(path, 'w', encoding='utf-8') as f:
        f.write(page)
