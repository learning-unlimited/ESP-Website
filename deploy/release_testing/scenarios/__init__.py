"""Release checklist scenarios for deploy/release_testing/screens.py.

Each module covers part of checklist.txt. A scenario is a function that takes
a screens.Run, decorated with @scenario naming the checklist lines it covers:
a line's text, or its parents' texts and its own joined by ' > ' where the
text alone is ambiguous ('Timeslots > Import'). A line's text may be cut
short with '...'. Scenarios run in MODULES order, then in definition order.
A scenario marked themed=True runs once on each theme given to screens.py,
for pages each theme draws differently. Themed runs on the other themes come
after everything else, so data that several scenarios share is removed by a
function marked @cleanup, which runs once all the runs are done. A scenario
that uses data another one makes names it in needs, so that choosing only the
later one runs both.
"""

import importlib
import os
import re
import traceback

MODULES = ['accounts', 'program_setup', 'program_management', 'printables', 'surveys', 'program_tools', 'custom_forms', 'user_lists', 'themes', 'onsite', 'teacher_reg', 'moderators', 'student_reg', 'lottery_flow', 'volunteer', 'qsd', 'static_files', 'new_features']
CHECKLIST = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'checklist.txt')

_registry = []
_cleanups = []


def load_checklist(path=CHECKLIST):
    """The checklist as a flat list of lines with their depth and parents."""
    lines, group, parents = [], '', []
    with open(path, encoding='utf-8') as f:
        for raw in f:
            if raw.startswith('## '):
                group, parents = raw[3:].strip(), []
                continue
            m = re.match(r'^( *)\* (.+)$', raw.rstrip('\n'))
            if not m:
                continue
            depth = len(m.group(1)) // 3
            parents = parents[:depth]
            line = {'id': f'L{len(lines) + 1}', 'group': group, 'depth': depth,
                    'text': m.group(2).strip(), 'path': [p['text'] for p in parents]}
            lines.append(line)
            parents.append(line)
    return lines


def _matches(spec_part, text):
    if spec_part.endswith('...'):
        return text.startswith(spec_part[:-3])
    return text == spec_part


def resolve(spec, lines):
    """The one checklist line a cover spec names."""
    parts = [p.strip() for p in spec.split(' > ')]
    found = [l for l in lines if len(l['path']) + 1 >= len(parts)
             and all(_matches(p, t) for p, t in zip(parts, (l['path'] + [l['text']])[-len(parts):]))]
    if len(found) != 1:
        raise ValueError(f'Checklist spec {spec!r} matches {len(found)} lines')
    return found[0]


def scenario(*covers, title=None, themed=False, needs=()):
    """Register a function as the scenario for one or more checklist lines. `needs` names the scenarios
    earlier in its module that make the data it uses."""
    def wrap(func):
        module = func.__module__.rsplit('.', 1)[-1]
        _registry.append({'id': f'{module}.{func.__name__}', 'module': module, 'covers': covers,
                          'title': title, 'themed': themed, 'func': func,
                          'needs': [f'{module}.{name}' for name in needs]})
        return func
    return wrap


def cleanup(func):
    """Register a function to run after all the runs, when any scenario in its module ran."""
    _cleanups.append({'module': func.__module__.rsplit('.', 1)[-1], 'func': func})
    return func


def run_cleanups(modules):
    """Run the cleanups for these modules. Returns (name, traceback) for each one that failed."""
    failed = []
    for c in _cleanups:
        if c['module'] in modules:
            try:
                c['func']()
            except Exception:
                failed.append((f'{c["module"]}.{c["func"].__name__}', traceback.format_exc()))
    return failed


def select(scenarios, only):
    """The scenarios named by module or id plus the ones they need, or all of them if none are named."""
    if not only:
        return scenarios
    needs = {s['id']: s['needs'] for s in scenarios}
    chosen, queue = set(), [s['id'] for s in scenarios if s['module'] in only or s['id'] in only]
    while queue:
        sid = queue.pop()
        if sid not in chosen:
            chosen.add(sid)
            queue += needs[sid]
    return [s for s in scenarios if s['id'] in chosen]


def load_scenarios():
    # Scenarios are already registered, without their lines, if one of the modules was imported on its own
    if not _registry or 'lines' not in _registry[0]:
        for name in MODULES:
            importlib.import_module(f'scenarios.{name}')
        lines = load_checklist()
        for sc in _registry:
            sc['lines'] = [resolve(spec, lines)['id'] for spec in sc['covers']]
            first = next(l for l in lines if l['id'] == sc['lines'][0])
            sc['title'] = sc['title'] or first['text']
    order = {m: i for i, m in enumerate(MODULES)}
    return sorted(_registry, key=lambda s: order[s['module']])
