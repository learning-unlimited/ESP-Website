"""Context helpers for the registration checklist (checklist_sidebar.html and
checkboxes.html), shared by the registration main pages and module pages."""

from django.core.exceptions import ObjectDoesNotExist

MAINPAGE_VIEWS = {'learn': 'studentreg', 'teach': 'teacherreg'}


def get_checklist_context(user, prog, tl, modules=None, onsite=False):
    """Return the checklist context for ``user`` in the ``tl`` ('learn' or
    'teach') registration for ``prog``.

    Pass ``modules`` to reuse a list already fetched with prog.getModules().
    The modules are listed in the order users meet them: when registration
    forces required modules, those come first; otherwise by seq.  Modules
    outside their schedule window are listed too, with ``checklist_only``
    set so the main pages don't render them (except those also marked
    ``view_only``); each module gets a ``schedule_state`` of 'open',
    'upcoming' or 'closed', which for students also depends on the deadline
    that the module's page checks, unless ``onsite``: deadlines don't hold
    students whom onsite staff are registering.
    Students can confirm once ``completedAll``: the required steps that are
    open are done (``open_steps_done``), and none are ``still_to_open``.
    """
    # Imported here because studentregcore uses this module for its main page.
    from esp.program.modules.handlers.studentregcore import StudentRegCore

    if modules is None:
        modules = prog.getModules(user, tl)
    open_modules = list(modules)
    listed = {m.id for m in open_modules}
    others = [m for m in prog.getModules(tl=tl) if m.id not in listed]
    for m in open_modules:
        m.checklist_only = False
    for m in others:
        m.user = user
        m.checklist_only = True
    forced = forces_required_modules(prog)
    modules = sorted(open_modules + others, key=lambda m: (forced and not m.isRequired(), m.seq))
    for m in modules:
        m.schedule_state = 'closed' if m.has_ended(user) else ('upcoming' if not m.is_open(user) else 'open')
        m.opens_on = m.opens_at(user) if m.schedule_state == 'upcoming' else None
        m.after_gate = None
        m.hide_in_checklist = False
        m.closed_by_deadline = False

    checklist = {
        'modules': modules,
        'open_steps_done': not any(
            not m.isCompleted(user) and m.isRequired()
            for m in open_modules
        ),
        'records': StudentRegCore.get_reg_records(user, prog, tl),
        'extra_steps': '%s:extra_steps' % tl,
        'program': prog,
        'gate': None,
        'gate_status': None,
        # Whether an open step can be suggested ahead of one that isn't
        'any_order': tl == 'learn' and not forced,
    }
    if forced:
        _add_gates(checklist, user)
    if tl == 'learn' and not onsite:
        for m in modules:
            # Deadlines may open only for the students a lottery selects, so leave the steps after it
            if m.isStep() and m.schedule_state == 'open' and not m.after_gate:
                m.schedule_state, m.opens_on = m.main_view_deadline_state(user)
                m.closed_by_deadline = m.schedule_state == 'closed'
    checklist['still_to_open'] = required_steps_still_to_open(user, modules, onsite) if tl == 'learn' else []
    for m in checklist['still_to_open']:
        if m.schedule_state == 'open':
            m.schedule_state = 'upcoming'
        # It opens once both its window and, unless they're onsite, its deadline have
        m.opens_on = max(filter(None, [m.opens_on, None if onsite else m.next_deadline(user)]), default=None)
    checklist['completedAll'] = checklist['open_steps_done'] and not checklist['still_to_open']
    for m in modules:
        m.view_only = m.checklist_only and m.view_only_outside_window and not m.hide_in_checklist
    return checklist


def required_steps_still_to_open(user, modules, onsite=False):
    """The required steps among ``modules`` that students can't confirm their
    registration before, because they haven't opened yet."""
    return [m for m in modules if m.isRequired() and m.isStep() and m.still_to_open(user, onsite)]


def _add_gates(checklist, user):
    """Describe the lotteries (gating modules) ahead of or holding the user.

    Sets ``gate`` and ``gate_status`` when the required-module flow is
    holding the user at a gating module, and marks each module with the last
    unpassed gate listed before it (``after_gate``), moving its ``opens_on``
    date to when that gate closes if that is later.  Once a gate refuses the
    user, the steps after it and the other requirements are hidden.
    """
    from esp.program.modules.base import CoreModule

    required = [m for m in checklist['modules']
                if m.isRequired() and m.main_view and not isinstance(m, CoreModule)]
    statuses = {m.id: m.gate_status(user) for m in required}
    stop = next((m for m in required if statuses[m.id] != 'passed'), None)
    if stop is not None and stop.gate_lifts:
        checklist['gate'] = stop
        checklist['gate_status'] = statuses[stop.id]

    gate = None
    for m in checklist['modules']:
        m.after_gate = gate
        if gate is not None and gate.gate_lifts == 'closed' and gate.end_date:
            m.opens_on = max(m.opens_on or gate.end_date, gate.end_date)
        if m.gate_lifts and statuses.get(m.id, 'passed') != 'passed':
            gate = m
    # Class registration's deadline can open after the gate closes.  Confirming comes last, so don't list
    # it as opening before class registration.
    signup = next((m for m in checklist['modules'] if m.module.handler == 'StudentClassRegModule'), None)
    signup_opens = signup and max(filter(None, [signup.opens_on, signup.opens_later(user)]), default=None)
    for m in checklist['modules']:
        if m.module.handler in ('StudentClassRegModule', 'StudentRegConfirm') and m.after_gate and signup_opens:
            m.opens_on = max(m.opens_on or signup_opens, signup_opens)
    if checklist['gate_status'] == 'refused':
        for m in checklist['modules']:
            m.hide_in_checklist = m.after_gate is not None
        checklist['records'] = []


def forces_required_modules(prog):
    """True if registration makes users complete required modules in order."""
    try:
        return prog.studentclassregmoduleinfo.force_show_required_modules
    except (AttributeError, ObjectDoesNotExist):
        return False


def get_checklist_progress(checklist, include_steps=True):
    """Summarize a checklist context for its progress bar.

    Counts the required registration steps (when ``include_steps``) and the
    other registration requirements (records).  Returns ``done``, ``total``,
    ``percent``, and the first unfinished item as ``next_step`` (a module) or
    ``next_record`` (a record dict).  If students can do the steps in any
    order, that's an open step if there is one.  ``missed`` lists the required
    steps that closed before they were done, which no longer count.
    """
    steps, missed = [], []
    if include_steps:
        # A step after a lottery still holding the user isn't done yet, whatever it records (two-phase
        # class preferences count as signing up for classes, for instance)
        steps = [(m, m.isCompleted() and not m.after_gate) for m in checklist['modules']
                 if m.isStep() and m.isRequired() and _counts_toward_progress(m)]
        missed = [m for m in checklist['modules'] if m.isStep() and m.isRequired()
                  and not m.hide_in_checklist and not _counts_toward_progress(m)]
    records = checklist.get('records') or []

    done = sum(1 for m, completed in steps if completed) + sum(1 for r in records if r['isCompleted'])
    total = len(steps) + len(records)
    todo = [m for m, completed in steps if not completed]
    next_step = todo[0] if todo else None
    if checklist.get('any_order'):
        next_step = next((m for m in todo if m.schedule_state == 'open'), next_step)
    next_record = None if next_step else next((r for r in records if not r['isCompleted']), None)
    return {
        'done': done,
        'total': total,
        'percent': round(100 * done / total) if total else 100,
        'next_step': next_step,
        'next_record': next_record,
        'missed': missed,
    }


def _counts_toward_progress(module):
    """Steps whose window has closed no longer count unless they were done, or
    still hold the user (a 'completed' gate such as the student lottery).
    Those closed only by their page's deadline do: the user can't confirm
    without them."""
    if module.hide_in_checklist:
        return False
    if module.schedule_state != 'closed' or module.closed_by_deadline:
        return True
    return module.gate_lifts == 'completed' or module.isCompleted()


def get_module_page_checklist_context(user, prog, tl, onsite=False):
    """Like get_checklist_context(), but for a module page other than the
    main page, so checklist links point back to the main page."""
    context = get_checklist_context(user, prog, tl, onsite=onsite)
    context['is_module_page'] = True
    context['mainpage_url'] = '/%s/%s/%s' % (tl, prog.url, MAINPAGE_VIEWS[tl])
    return context
