"""Student registration from start to finish through a student lottery (phase zero), a two-phase class
lottery and first-come, first-served class registration, on the seeded Splash Dev program.

The admin turns the lotteries on and sets every module's window on the module management page, closes
Student/All on the deadlines page, sets the grade caps on the program tags page and runs both lotteries from
their admin pages. Time then passes by moving the program's module windows and deadlines earlier, so the
students go from phase to phase with no admin changing which modules are on. Everything the run changes on
Splash Dev (modules, windows, deadlines, tags, the seeded enrollments, which the class lottery would replace)
is put back when it ends."""

import datetime
import re
from contextlib import contextmanager

from scenarios import scenario
from scenarios.program_management import PROG, flush_cache, program, submit
from scenarios.program_setup import deadline_row, role_deadline_open, section_submit
from scenarios.student_reg import LEARN, catalog_entry, enrolled, section
from scenarios.support import new_rows_removed, temp_student

MANAGE = f'/manage/{PROG}'
DATETIME_LOCAL = '%Y-%m-%dT%H:%M'


@contextmanager
def program_state_restored(prog):
    """Put back Splash Dev's modules, module windows, deadlines, tags, registration settings and enrollments,
    and remove the lottery rows and winners group, when the block ends."""
    from django.contrib.auth.models import Group
    from django.contrib.contenttypes.models import ContentType
    from esp.program.models import PhaseZeroRecord, StudentRegistration, StudentSubjectInterest
    from esp.program.modules.base import ProgramModuleObj
    from esp.tagdict.models import Tag
    from esp.users.models import Permission, Record
    pmo_fields = ('seq', 'required', 'required_label', 'link_title', 'start_date', 'end_date')
    modules = list(prog.program_modules.values_list('id', flat=True))
    pmos = {p['id']: p for p in ProgramModuleObj.objects.filter(program=prog).values('id', *pmo_fields)}
    perms = list(Permission.objects.filter(program=prog).values())
    prog_type = ContentType.objects.get_for_model(prog)
    tags = list(Tag.objects.filter(content_type=prog_type, object_id=prog.id).values())
    scrmi = type(prog.studentclassregmoduleinfo).objects.filter(id=prog.studentclassregmoduleinfo.id)
    scrmi_before = scrmi.values()[0]
    winners = Group.objects.filter(name=f'{prog} Winner').first()
    winners_before = list(winners.user_set.all()) if winners else None
    regs = StudentRegistration.objects.filter(section__parent_class__parent_program=prog)
    reg_ends = dict(regs.values_list('id', 'end_date'))
    try:
        with new_rows_removed(Record, StudentRegistration, StudentSubjectInterest, PhaseZeroRecord):
            yield
    finally:
        prog.program_modules.set(modules)
        ProgramModuleObj.objects.filter(program=prog).exclude(id__in=pmos).delete()
        for pmo_id, values in pmos.items():
            ProgramModuleObj.objects.filter(id=pmo_id).update(**{f: values[f] for f in pmo_fields})
        Permission.objects.filter(program=prog).delete()
        Permission.objects.bulk_create([Permission(**p) for p in perms])
        Tag.objects.filter(content_type=prog_type, object_id=prog.id).delete()
        Tag.objects.bulk_create([Tag(**t) for t in tags])
        scrmi.update(**scrmi_before)
        for reg_id, end in reg_ends.items():
            StudentRegistration.objects.filter(id=reg_id).update(end_date=end)
        if winners_before is None:
            Group.objects.filter(name=f'{prog} Winner').delete()
        else:
            winners.user_set.set(winners_before)
        recount_enrolled(prog)


def recount_enrolled(prog):
    """Update each section's stored count of enrolled students, which bulk updates of registrations skip."""
    from esp.program.models import ClassSection
    flush_cache()
    for sec in ClassSection.objects.filter(parent_class__parent_program=prog):
        ClassSection.objects.filter(id=sec.id).update(enrolled_students=sec.count_enrolled_students())
    flush_cache()


def time_passes(prog, days):
    """Move every module window and deadline of the program `days` earlier, as if that much time had passed."""
    from django.db.models import F
    from esp.program.modules.base import ProgramModuleObj
    from esp.users.models import Permission
    delta = datetime.timedelta(days=days)
    for model in (ProgramModuleObj, Permission):
        for field in ('start_date', 'end_date'):
            model.objects.filter(program=prog, **{f'{field}__isnull': False}).update(**{field: F(field) - delta})
    flush_cache()


def pmo(prog, handler):
    from esp.program.modules.base import ProgramModuleObj
    return ProgramModuleObj.objects.get(program=prog, module__handler=handler)


def set_window(run, mod, opens, closes):
    """Set a student module's active window on the module management page."""
    page = run.page
    page.locator(f'#studentSidebar [data-module-id="{mod.id}"]').click()
    panel = page.locator('#editPanel.active')
    panel.wait_for()
    page.fill('#editStart', opens.strftime(DATETIME_LOCAL))
    page.fill('#editEnd', closes.strftime(DATETIME_LOCAL))
    run.shot(f'Setting the {mod.get_link_title()} window: {opens:%b %d %H:%M} to {closes:%b %d %H:%M}',
             locator=panel)
    with page.expect_response(lambda r: 'module_schedule/update' in r.url):
        page.click('#editSaveBtn')
    panel.wait_for(state='hidden')
    page.wait_for_load_state('networkidle')
    mod.refresh_from_db()
    saved = (mod.start_date and mod.start_date.strftime(DATETIME_LOCAL), mod.end_date and mod.end_date.strftime(DATETIME_LOCAL))
    run.check(f'{mod.get_link_title()} opens {opens:%b %d %H:%M} and closes {closes:%b %d %H:%M}',
              saved == (opens.strftime(DATETIME_LOCAL), closes.strftime(DATETIME_LOCAL)), saved)


def open_checklist(run):
    """Expand the registration checklist where it starts collapsed above the page content."""
    toggle = run.page.locator('.reg-checklist-toggle')
    if toggle.count() and toggle.first.is_visible() and toggle.first.get_attribute('aria-expanded') != 'true':
        toggle.first.click()
        run.page.locator('#reg-checklist-steps.show').wait_for()


def checklist_status(run):
    status = run.page.locator('.reg-checklist .reg-next')
    return ' '.join(status.first.inner_text().split()) if status.count() else ''


def checklist_steps(run):
    """The checklist's step rows as {title: status}, and its headings, in order."""
    rows = run.page.locator('.reg-checklist .reg-checklist-steps table tr')
    steps, order = {}, []
    for i in range(rows.count()):
        row = rows.nth(i)
        cells = row.locator('td')
        if cells.count() == 2:
            title = ' '.join(cells.nth(0).inner_text().split())
            done = cells.nth(1).locator('.done-sign').count() > 0
            steps[title] = 'Done' if done else ' '.join(cells.nth(1).inner_text().split()) or 'Not done'
            order.append(title)
        elif row.locator('.reg-gate-heading, th[colspan]').count() or 'reg-gate-heading' in (row.get_attribute('class') or ''):
            order.append('## ' + ' '.join(row.inner_text().split()))
    return steps, order


def step(steps, prefix):
    """The status of the first checklist step whose title starts with prefix."""
    return next((v for k, v in steps.items() if k.startswith(prefix)), None)


def student_view(run, username, caption):
    """Open a student's registration main page and screenshot it with the checklist open."""
    run.login_as(username)
    run.page.on('pageerror', lambda e: run.note(f'JavaScript error on {run.page.url}: {e.stack}'))
    run.goto(f'{LEARN}/studentreg')
    open_checklist(run)
    run.shot(caption)
    steps, order = checklist_steps(run)
    run.note(f'{username}, {caption.lower()}: "{checklist_status(run)}" | ' + '; '.join(
        o if o.startswith('## ') else f'{o}: {steps[o]}' for o in order))
    return steps


def heading(run):
    """The page's main heading, or its title."""
    h1 = run.page.locator('#main h1, .main h1, h1').filter(has_text=re.compile(r'\S'))
    return ' '.join(h1.first.inner_text().split()) if h1.count() else run.page.title().strip()


# Pages a student who must not register yet tries by typing their address; each has a selector that is only
# on the page itself, not on the error page or lottery page shown instead.
def probes(slot):
    return [
        ('the class lottery page', f'{LEARN}/studentreg2phase', 'form[action$="confirm_registration"]'),
        ('class lottery step 1 (starring classes)', f'{LEARN}/mark_classes', '.save-button input.save'),
        ('class lottery step 2 (ranking classes)', f'{LEARN}/rank_classes/{slot.id}', '.save-button input.save'),
        ('first-come, first-served class choices', f'{LEARN}/fillslot/{slot.id}', 'input.addbutton, form[action*="addclass"]'),
    ]


def try_pages(run, username, slot, expect_blocked, when):
    """As username, open each class registration page by its address; check whether each is blocked."""
    run.login_as(username)
    reached = []
    for label, path, marker in probes(slot):
        run.goto(path)
        got_in = run.page.locator(marker).count() > 0
        if got_in:
            reached.append(label)
        run.note(f'{when}, {username} opening {path}: {"reached the page" if got_in else "blocked"} '
                 f'("{heading(run)}")')
    if expect_blocked:
        run.check(f'{when}, {username} can\'t open any class registration page by its address',
                  not reached, 'reached: ' + ', '.join(reached) if reached else 'all blocked')
    return reached


def star_and_rank(run, student, secs, first_choice):
    """Two-phase registration through its pages: star secs, then make first_choice the first priority."""
    from esp.program.models import StudentRegistration, StudentSubjectInterest
    page = run.page
    run.goto(f'{LEARN}/mark_classes')
    for sec in secs:
        catalog_entry(page, sec).locator('a.star').click()
    run.shot('Class lottery step 1: starring ' + ', '.join(s.parent_class.emailcode() for s in secs), full_page=False)
    # Droplets' fixed navbar covers the button once the browser scrolls to it
    page.evaluate('window.scrollTo(0, 0)')
    submit(run, page.locator('.save-button input.save'))
    starred = set(StudentSubjectInterest.valid_objects().filter(user=student).values_list('subject_id', flat=True))
    run.check(f'{student.username}\'s stars are saved', starred == {s.parent_class_id for s in secs}, sorted(starred))
    slot = first_choice.get_meeting_times().order_by('start')[0]
    run.goto(f'{LEARN}/rank_classes/{slot.id}')
    entry = catalog_entry(page, first_choice)
    if not entry.count():
        run.shot(f'The ranking page without {first_choice.parent_class.emailcode()}, before reloading it')
        page.reload()
        entry = catalog_entry(page, first_choice)
    entry.locator('button').first.click()
    run.shot(f'Class lottery step 2: {first_choice.parent_class.emailcode()} as first choice at '
             f'{slot.start:%H:%M}', full_page=False)
    # Droplets' fixed navbar covers the button once the browser scrolls to it
    page.evaluate('window.scrollTo(0, 0)')
    submit(run, page.locator('.save-button input.save'))
    run.check(f'{student.username}\'s first choice is saved', StudentRegistration.valid_objects().filter(
        user=student, section=first_choice, relationship__name='Priority/1').exists())


@scenario('Student registration > Student lottery (phase zero)', 'Student registration > Class lottery signup',
          'Student registration > Standard (first come, first served) class reg signup',
          title='End to end: student lottery, then class lottery, then first come, first served', themed=True)
def lottery_to_fcfs(run):
    from django.contrib.auth.models import Group
    from esp.program.models import PhaseZeroRecord, StudentRegistration
    from esp.tagdict.models import Tag
    from esp.users.models import Record
    prog = program()
    h1, x3, h4, m6 = section('H1s1'), section('X3s1'), section('H4s1'), section('M6s1')
    m6_slot = m6.get_meeting_times()[0]
    with program_state_restored(prog), temp_student('rellottery1', prog, grade=10) as first, \
            temp_student('rellottery2', prog, grade=11) as second, temp_student('relabsent', prog, grade=9) as absent:
        # A program that hasn't had any registration yet: the seeded enrollments come back afterwards
        StudentRegistration.valid_objects().filter(section__parent_class__parent_program=prog).update(
            end_date=datetime.datetime.now())
        # The checks below need students held at each required step, whatever the seed's settings are
        scrmi = prog.studentclassregmoduleinfo
        type(scrmi).objects.filter(id=scrmi.id).update(force_show_required_modules=True, show_checklist=True)
        recount_enrolled(prog)

        # 1. Admin setup
        run.login_as('admin')
        run.goto(f'{MANAGE}/modules')
        run.page.wait_for_load_state('networkidle')
        run.shot('The module management page before setup')
        run.page.click('text=+ Add Module')
        drawer = run.page.locator('#addDrawer.active')
        drawer.wait_for()
        for words in ('lottery registration', 'lottery admission'):
            drawer.locator('label.tl-add-module-option', has_text=words).locator('input').check()
        run.shot('Adding both lotteries', locator=drawer)
        with run.page.expect_response(lambda r: 'update_program_modules' in r.url):
            drawer.locator('button', has_text='Update Modules').click()
        run.page.wait_for_load_state('networkidle')
        handlers = set(prog.program_modules.values_list('handler', flat=True))
        run.require('Both lotteries and their admin modules are on', {
            'StudentRegPhaseZero', 'StudentRegPhaseZeroManage', 'StudentRegTwoPhase', 'LotteryFrontendModule'}
            <= handlers, sorted(handlers))
        run.page.reload()
        run.page.wait_for_load_state('networkidle')

        now = datetime.datetime.now().replace(second=0, microsecond=0)
        day = datetime.timedelta(days=1)
        phase_zero, two_phase, fcfs = (pmo(prog, h) for h in
                                       ('StudentRegPhaseZero', 'StudentRegTwoPhase', 'StudentClassRegModule'))
        set_window(run, phase_zero, now - day, now + 2 * day)
        set_window(run, two_phase, now + 3 * day, now + 6 * day)
        set_window(run, fcfs, now + 7 * day, now + 21 * day)
        # Let the edit panel finish sliding away and the timeline redraw
        run.page.wait_for_timeout(1000)
        run.shot('The module management page after setup')
        for mod in (phase_zero, two_phase, fcfs):
            mod.refresh_from_db()
        run.check('Both lotteries and class registration are required steps',
                  all(m.isRequired() for m in (phase_zero, two_phase, fcfs)),
                  [(m.module.handler, m.required) for m in (phase_zero, two_phase, fcfs)])
        for perm_type, mod in (('Student/PhaseZero', phase_zero), ('Student/Classes/Lottery', two_phase),
                               ('Student/Classes', fcfs)):
            from esp.users.models import Permission
            perm = Permission.objects.filter(program=prog, permission_type=perm_type, role__name='Student',
                                             user__isnull=True).first()
            run.check(f'The {perm_type} deadline follows the module window',
                      perm and (perm.start_date, perm.end_date) == (mod.start_date, mod.end_date),
                      perm and (perm.start_date, perm.end_date))

        run.goto(f'{MANAGE}/deadlines')
        submit(run, run.reveal(deadline_row(run, 'Student/All')).locator('a:has-text("Close")'))
        run.check('Student/All is closed for students (winners get Student/MainPage from the lottery)',
                  not role_deadline_open(prog, 'Student/All'))
        run.shot('The deadlines page after setup')

        run.goto(f'{MANAGE}/tags')
        caps = '{"7-12": 1}'
        run.reveal(run.page.locator('[name=program_size_by_grade]')).fill(caps)
        submit(run, section_submit(run.page.locator('[name=program_size_by_grade]')))
        run.check(f'The grade caps are saved ({caps}: one place for the two students who enter)',
                  Tag.getProgramTag('program_size_by_grade', prog) == caps, Tag.getProgramTag('program_size_by_grade', prog))
        scrmi.refresh_from_db()
        run.check('"Force show required modules" and "Show checklist" are on',
                  scrmi.force_show_required_modules and scrmi.show_checklist)

        # 2. Student lottery open
        for student in (first, second):
            steps = student_view(run, student.username, 'Student lottery open: registration starts at the lottery')
            run.check(f'{student.username} lands on the student lottery', run.page.locator('#submit_form').count() == 1)
            run.check('The checklist lists the class lottery as "If selected" and class registration as opening later',
                      step(steps, 'Two-Phase') == 'If selected' and (step(steps, 'Sign up for Classes') or '').startswith('Opens'),
                      steps)
            submit(run, run.page.locator('#submit_form [type=submit]'))
            run.check(f'{student.username} is entered in the student lottery',
                      PhaseZeroRecord.objects.filter(program=prog, user=student).exists())
        open_checklist(run)
        run.shot('After entering the student lottery')
        status = checklist_status(run)
        run.check('The checklist says the student is entered and the rest opens if selected',
                  "You're entered in the student lottery" in status and 'open if you\'re selected' in status, status)
        steps = student_view(run, first.username, 'Entered: coming back to registration')
        run.check('Coming back, the student is still held at the student lottery',
                  'Program Lottery' in heading(run) or "You're entered" in checklist_status(run), heading(run))
        try_pages(run, first.username, m6_slot, True, 'With the student lottery open')

        # 3. Student lottery closes; the admin runs it
        time_passes(prog, 2.5)
        steps = student_view(run, first.username, 'Student lottery closed, not yet run')
        run.check('After entries close, students are still held at the student lottery',
                  "You're entered" in checklist_status(run) or 'Program Lottery' in heading(run), checklist_status(run))
        run.login_as('admin')
        run.goto(f'{MANAGE}/phasezero')
        run.shot('The student lottery admin page before running it')
        default = run.page.locator('#default-lottery form')
        run.reveal(default.locator('[type=submit]'))
        run.check('"Also open all student registration deadlines for lottery winners" starts unchecked',
                  not default.locator('input[name=perms]').is_checked())
        default.locator('input[name=confirm]').check()
        run.shot('Running the default student lottery', locator=run.page.locator('#default-lottery'))
        submit(run, default.locator('[type=submit]'))
        run.shot('After running the default student lottery')
        winners = Group.objects.filter(name=f'{prog} Winner').first()
        won = set(winners.user_set.values_list('username', flat=True)) if winners else set()
        winner = next((s for s in (first, second) if s.username in won), None)
        loser = next((s for s in (first, second) if s.username not in won), None)
        run.require('The student lottery ran: one of the two students won the one place', winner and loser, sorted(won))
        run.note(f'{winner.username} (grade {winner.getGrade(prog)}) won the student lottery; {loser.username} didn\'t')
        run.check('and it marked the lottery as run', Tag.getBooleanTag('student_lottery_run', prog))

        # The same tag caps class registration too ("Program Full"), counting students who have starred or
        # signed up for a class. Raise it, so that only the lottery result can keep the others out below.
        run.goto(f'{MANAGE}/tags')
        caps = '{"7-12": 50}'
        run.reveal(run.page.locator('[name=program_size_by_grade]')).fill(caps)
        submit(run, section_submit(run.page.locator('[name=program_size_by_grade]')))
        run.check(f'The admin raises the grade caps to {caps}, so the program cap doesn\'t block anyone',
                  Tag.getProgramTag('program_size_by_grade', prog) == caps)

        # 4. Between the lotteries
        steps = student_view(run, winner.username, 'Winner, before the class lottery opens')
        run.check('The winner is told when the class lottery opens',
                  'opens on' in checklist_status(run) or 'opens' in run.page.inner_text('main, body').lower(),
                  checklist_status(run))
        steps = student_view(run, loser.username, 'Loser, after the student lottery')
        status = checklist_status(run)
        run.check('The loser is told they weren\'t selected', "weren't selected" in status, status)
        run.check('and isn\'t shown the later steps', step(steps, 'Two-Phase') is None and
                  step(steps, 'Sign up for Classes') is None, steps)
        student_view(run, absent.username, 'A student who never entered the student lottery')
        run.check('A student who never entered is told the lottery is over',
                  'is now closed and it appears you did not enter' in ' '.join(run.page.inner_text('body').split())
                  and run.page.locator('#submit_form').count() == 0, heading(run))

        # 5. Class lottery open
        time_passes(prog, 1)
        steps = student_view(run, winner.username, 'Class lottery open: the winner')
        run.check('The winner lands on the class lottery page without any admin change',
                  run.page.locator('form[action$="confirm_registration"]').count() == 1, heading(run))
        star_and_rank(run, winner, (h1, x3, h4), h1)
        run.goto(f'{LEARN}/studentreg2phase')
        submit(run, run.page.locator('form[action$="confirm_registration"] [type=submit]'))
        run.check('"Submit my preferences" records them as submitted',
                  Record.objects.filter(user=winner, event__name='twophase_reg_done', program=prog).exists())
        run.shot('After "Submit my preferences"')
        steps = student_view(run, winner.username, 'Winner after submitting preferences')
        status = checklist_status(run)
        run.check('The winner is held at the class lottery, told they\'re all set until it closes',
                  "You're all set until the class lottery" in status, status)
        early = try_pages(run, winner.username, m6_slot, False, 'With the class lottery open')
        run.check('The winner can\'t sign up for classes first come, first served while the class lottery is open',
                  'first-come, first-served class choices' not in early, ', '.join(early))

        steps = student_view(run, loser.username, 'Class lottery open: the loser')
        run.check('The loser is still told they weren\'t selected', "weren't selected" in checklist_status(run),
                  checklist_status(run))
        reached = try_pages(run, loser.username, m6_slot, True, 'With the class lottery open')
        if 'class lottery step 1 (starring classes)' in reached:
            star_and_rank(run, loser, (h1, x3), x3)
            run.goto(f'{LEARN}/studentreg2phase')
            run.shot('The class lottery page, opened by the loser by its address')
        try_pages(run, absent.username, m6_slot, True, 'With the class lottery open')

        # 6. Class lottery closes; the admin runs it
        time_passes(prog, 3)
        run.login_as('admin')
        run.goto(f'{MANAGE}/lottery')
        run.shot('The class lottery admin page')
        run.page.click('#lotteryRun')
        run.page.locator('#lotteryStats h2').first.wait_for(timeout=120000)
        run.shot('The class lottery results, before saving')
        save = run.page.locator('.lotterySave:visible')
        save.click()
        run.page.locator('#lotteryStats', has_text='saved successfully').wait_for(timeout=120000)
        run.shot('After saving the class lottery results')
        got = {s.emailcode() for s in winner.getSectionsFromProgram(prog)}
        run.check('The class lottery enrolled the winner in their first choice (H1)', 'H1s1' in got, sorted(got))
        lost = {s.emailcode() for s in loser.getSectionsFromProgram(prog)}
        run.check('and enrolled the loser in nothing', not lost, sorted(lost))

        # 7. Between the class lottery and first come, first served
        steps = student_view(run, winner.username, 'Winner after the class lottery, before class registration opens')
        run.check('The winner is past the class lottery: registration main page, with class registration opening later',
                  run.page.locator('form[action$="confirm_registration"]').count() == 0, checklist_status(run))
        page_text = run.page.locator('.reg-page').first.inner_text()
        run.check('and shows the class they got and when class registration opens',
                  h1.title() in page_text and 'Class registration opens on' in page_text, page_text[:500])

        # 8. First come, first served
        time_passes(prog, 1)
        steps = student_view(run, winner.username, 'Class registration open: the winner')
        run.goto(f'{LEARN}/fillslot/{m6_slot.id}')
        run.shot(f'Classes at {m6_slot.start:%H:%M}')
        submit(run, run.page.locator(f'form:has([name=section_id][value="{m6.id}"]) [type=submit], '
                                 f'#submitbutton{m6.id}').first)
        run.check('The winner adds M6 first come, first served', enrolled(winner, m6))
        steps = student_view(run, winner.username, 'Winner after adding M6')
        run.check('The class registration step is done', step(steps, 'Sign up for Classes') == 'Done', steps)
        confirm = run.page.locator('#confirmbutton')
        if confirm.count():
            submit(run, confirm)
            run.check('Confirming registration records it',
                      Record.objects.filter(user=winner, program=prog, event__name='reg_confirmed').exists())
            open_checklist(run)
            run.shot('After confirming registration')

        steps = student_view(run, loser.username, 'Class registration open: the loser')
        run.check('The loser is still told they weren\'t selected', "weren't selected" in checklist_status(run),
                  checklist_status(run))
        reached = try_pages(run, loser.username, m6_slot, True, 'With class registration open')
        if 'first-come, first-served class choices' in reached:
            run.goto(f'{LEARN}/fillslot/{m6_slot.id}')
            submit(run, run.page.locator(f'form:has([name=section_id][value="{m6.id}"]) [type=submit], '
                                     f'#submitbutton{m6.id}').first)
            run.check('The loser can\'t add a class by opening the class choices by their address',
                      not enrolled(loser, m6))
            run.shot('After the loser tries to add M6')
        try_pages(run, absent.username, m6_slot, True, 'With class registration open')
