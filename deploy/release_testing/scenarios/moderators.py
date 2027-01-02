"""Moderators for the seeded Splash Dev program, with the moderator module turned on while each scenario
runs. teacher5, who also teaches S9 (and A8, until it is cancelled), is the moderator; the moderator
records, assignments and availability the scenarios change are put back when each one ends."""

from contextlib import contextmanager

from scenarios import scenario
from scenarios.onsite import ONSITE, onsite_rows, records
from scenarios.printables import LIST_DONE
from scenarios.program_management import (PROG, class_by_code, flush_cache, pick_users, program, restore_schedule,
                                          save_schedule, unschedule)
from scenarios.support import modules_enabled, new_rows_removed, temp_user, timeslots_today
from scenarios.teacher_reg import TEACH, acknowledge, make_available, submit

MANAGE = f'/manage/{PROG}'
MODERATOR = 'teacher5'


def user(name):
    from esp.users.models import ESPUser
    return ESPUser.objects.get(username=name)


def section(code):
    from esp.program.models import ClassSection
    return next(s for s in ClassSection.objects.filter(parent_class__parent_program=program()) if s.emailcode() == code)


def moderates(who, sec):
    return sec.get_moderators().filter(id=who.id).exists()


@contextmanager
def moderator_on(*codes):
    """Turn the module on, sign teacher5 up to moderate and assign them to these sections."""
    from esp.program.models import ModeratorRecord
    from esp.users.models import Record
    prog = program()
    mod = user(MODERATOR)
    before = set(mod.moderating_sections.values_list('id', flat=True))
    with modules_enabled(prog, 'TeacherModeratorModule'), new_rows_removed(ModeratorRecord, Record):
        ModeratorRecord.objects.create(user=mod, program=prog, will_moderate=True, num_slots=3)
        for code in codes:
            section(code).moderators.add(mod)
        flush_cache()
        try:
            yield mod
        finally:
            for sec in mod.moderating_sections.exclude(id__in=before):
                sec.moderators.remove(mod)


@contextmanager
def unavailable(who, event):
    """Take one timeslot out of a teacher's availability while the block runs."""
    from esp.users.models import UserAvailability
    rows = list(UserAvailability.objects.filter(user=who, event=event).values('event_id', 'role_id', 'priority'))
    UserAvailability.objects.filter(user=who, event=event).delete()
    flush_cache()
    try:
        yield
    finally:
        for row in rows:
            UserAvailability.objects.create(user=who, **row)
        flush_cache()


@scenario('Teacher registration > Mod signup', 'Moderators (must enable TeacherModeratorModule) > Moderator signup form')
def signup(run):
    from esp.program.models import ModeratorRecord
    prog = program()
    with temp_user('relteach', 'Teacher') as teacher, modules_enabled(prog, 'TeacherModeratorModule'):
        make_available(teacher)
        run.login_as(teacher.username)
        page = run.page
        run.goto(f'{TEACH}/acknowledgement')
        run.check('With moderators on, the acknowledgement mentions moderating',
                  'and/or moderator' in page.inner_text('body'))
        run.shot('The acknowledgement with the moderator module on', full_page=False)
        run.goto(f'{TEACH}/moderate')
        form = page.locator('#moderate_form')
        form.locator('[name=will_moderate]').check()
        form.locator('[name=num_slots]').select_option('2')
        categories = form.locator('[name=class_categories] option')
        form.locator('[name=class_categories]').select_option([categories.nth(0).get_attribute('value'),
                                                               categories.nth(1).get_attribute('value')])
        form.locator('[name=comments]').fill('Release check comment')
        run.shot('The moderator signup form filled in')
        submit(run, form.locator('[type=submit]').last)
        rec = ModeratorRecord.objects.filter(user=teacher, program=prog).first()
        run.check('Signing up saves a moderator record', rec is not None)
        run.check('with the answers given', rec and rec.will_moderate and rec.num_slots == 2
                  and rec.class_categories.count() == 2 and rec.comments == 'Release check comment',
                  rec and (rec.will_moderate, rec.num_slots, rec.class_categories.count(), rec.comments))
        run.shot('Where signing up leads', full_page=False)


@scenario('Moderators (must enable TeacherModeratorModule) > Moderator scheduling',
          'Ajax scheduling > Moderator scheduling',
          'Scheduling > Unassign moderators from already unscheduled sections',
          'Scheduling > Moderator availability scheduling check')
def scheduling(run):
    prog = program()
    m5, a4, x2 = section('M5s1'), section('A4s1'), section('X2s1')
    x2_class = class_by_code(prog, 'X2')
    save_schedule(x2_class)
    with moderator_on('X2s1') as mod, unavailable(mod, m5.get_meeting_times()[0]):
        try:
            # X2 starts unscheduled with teacher5 still moderating it
            unschedule(x2_class)
            flush_cache()
            run.login_as('admin')
            page = run.page
            run.goto(f'{MANAGE}/ajax_scheduling')
            page.wait_for_load_state('networkidle')
            page.get_by_text('Moderators', exact=True).first.click()
            cell = page.locator('td.moderator-cell', has_text=mod.last_name)
            run.check('The Moderators tab lists teacher5', cell.count() == 1)
            run.shot('The Moderators tab')

            def select_moderator():
                # The middle of the cell is its "Edit Availability" link, which opens a new tab instead
                cell.click(position={'x': 5, 'y': 5})

            def assign(code, where='#matrix-div'):
                page.mouse.move(0, 0)
                page.locator('.ui-tooltip').evaluate_all('els => els.forEach(e => e.remove())')
                select_moderator()
                with page.expect_response(lambda r: 'ajax_assign_moderator' in r.url) as resp:
                    page.locator(f'{where} td.matrix-cell > a', has_text=code).first.click(modifiers=['ControlOrMeta'])
                page.wait_for_timeout(500)
                return resp.value.json()

            assign('A4s1')
            run.check('Selecting teacher5 and Ctrl/Cmd-clicking A4 assigns them', moderates(mod, a4))
            run.shot('After assigning teacher5 to A4')
            assign('A4s1')
            run.check('Ctrl/Cmd-clicking A4 again unassigns them', not moderates(mod, a4))

            result = assign('M5s1')
            run.check('Assigning to M5, at a time teacher5 is not available, is refused', not moderates(mod, m5),
                      result)
            run.shot('The refusal message', full_page=False)
            # A refused assignment leaves teacher5 selected; clicking again would unselect them
            if not page.locator('#schedule-override').is_visible():
                select_moderator()
            page.locator('#schedule-override').check()
            with page.expect_response(lambda r: 'ajax_assign_moderator' in r.url):
                page.locator('#matrix-div td.matrix-cell > a', has_text='M5s1').first.click(modifiers=['ControlOrMeta'])
            page.wait_for_timeout(500)
            run.check('With "Override availability" ticked it is allowed', moderates(mod, m5))

            page.get_by_text('Checks', exact=True).first.click()
            page.locator('#scheduling-checks-mod_unavailable').check()
            page.wait_for_timeout(500)
            colour = page.locator('#matrix-div td.matrix-cell', has_text='M5s1').first.evaluate(
                'td => getComputedStyle(td).backgroundColor')
            run.check('The "Unavailable Moderators" check colours M5 red', colour.startswith('rgb(') and
                      int(colour[4:].split(',')[0]) > 150 and int(colour.split(',')[1]) < 120, colour)
            run.shot('Checks tab: "Unavailable Moderators"')
            page.get_by_label('None').check()

            page.get_by_text('Classes', exact=True).first.click()
            page.locator('#directory td.matrix-cell > a', has_text='X2s1').first.click()
            remove = page.locator(f'button.moderator-remove[data-moderator="{mod.id}"]')
            run.check('The unscheduled section X2 shows teacher5 with a Remove button', remove.count() == 1)
            run.shot('Unscheduled X2 selected, still moderated by teacher5', locator=page.locator('#section-info-div'))
            if remove.count():
                # The info panel redraws itself now and then, so click the button as it is at that moment
                with page.expect_response(lambda r: 'ajax_assign_moderator' in r.url):
                    page.evaluate(f'document.querySelector(\'button.moderator-remove[data-moderator="{mod.id}"]\').click()')
                page.wait_for_timeout(500)
            run.check('Remove takes teacher5 off the unscheduled section', not moderates(mod, x2))

            run.goto(f'{MANAGE}/scheduling_checks')
            page.wait_for_load_state('networkidle')
            title = page.get_by_text("Moderators helping when they aren't available", exact=True)
            block = title.locator('xpath=ancestor::*[.//button[normalize-space()="Open/Close"]][1]')
            block.get_by_role('button', name='Open/Close').click()
            page.wait_for_timeout(800)
            run.check('The scheduling checks page lists teacher5 on M5 under "Moderators helping when they '
                      'aren\'t available"', block.count() and mod.username in block.inner_text()
                      and m5.emailcode() in block.inner_text(), block.count() and block.inner_text()[:300])
            if block.count():
                block.scroll_into_view_if_needed()
            run.shot('Scheduling checks: moderators helping when they aren\'t available', full_page=False)
        finally:
            restore_schedule(x2_class)
            flush_cache()


@scenario('Moderators (must enable TeacherModeratorModule) > /manageclass, /coteachers, /classavailability',
          'Moderators (must enable TeacherModeratorModule) > /editavailability')
def admin_pages(run):
    a4 = section('A4s1')
    cls = a4.parent_class
    with moderator_on('A4s1') as mod:
        run.login_as('admin')
        page = run.page
        run.goto(f'{MANAGE}/manageclass/{cls.id}')
        run.check('The class management page lists teacher5 as a moderator', mod.last_name in page.inner_text('body'))
        run.shot(f'Managing {cls.emailcode()}, moderated by teacher5')
        run.goto(f'{MANAGE}/coteachers?clsid={cls.id}')
        run.shot(f'Teachers and moderators for {cls.emailcode()}')
        current = page.locator(f'#current_moderators_{a4.id}')
        run.check('teacher5 is listed as a current moderator', current.locator(f'option[value="{mod.id}"]').count())
        current.select_option(str(mod.id))
        submit(run, page.locator(f'form:has(#current_moderators_{a4.id}) [type=submit]').first)
        run.check('Deleting them there unassigns them', not moderates(mod, a4))
        box = page.locator(f'#moderator_name_{a4.id}')
        box.press_sequentially(mod.last_name, delay=50)
        option = page.locator('.ui-autocomplete li', has_text=mod.username).first
        option.wait_for()
        run.shot('Adding a moderator: the autocomplete', full_page=False)
        option.click()
        submit(run, page.locator(f'form:has(#moderator_name_{a4.id}) [type=submit]'))
        run.check('Adding them again assigns them', moderates(mod, a4))
        # The page marks slots where this class's own teachers moderate other sections
        teacher, m5 = a4.parent_class.get_teachers()[0], section('M5s1')
        m5.moderators.add(teacher)
        flush_cache()
        try:
            run.goto(f'{MANAGE}/classavailability/{cls.id}')
            slot = m5.get_meeting_times()[0]
            hover = page.locator(f'#checkboxes input[value="{slot.id}"]').get_attribute('data-hover') or ''
            run.check(f'With {teacher.username} moderating M5, its slot\'s hover text says so',
                      'Moderating' in hover and teacher.username in hover, hover or 'no hover text')
            run.shot(f'Availability for {cls.emailcode()}, whose teacher moderates M5')
        finally:
            m5.moderators.remove(teacher)
            flush_cache()
        run.goto(f'{MANAGE}/edit_availability?user={mod.username}')
        run.shot('teacher5\'s availability (the moderated slot is greyed out)')
        hover = page.locator('input[name=timeslots][data-hover*="(Moderator)"]')
        run.check('The moderated slot says "(Moderator)"', hover.count() > 0)


@scenario('Moderators (must enable TeacherModeratorModule) > /teacherreg, /teacheronsite')
def teacher_pages(run):
    from django.contrib.auth.models import Group
    from esp.users.models import Permission
    a4 = section('A4s1')
    with moderator_on('A4s1') as mod, new_rows_removed(Permission):
        Permission.objects.create(permission_type='Teacher/Webapp', role=Group.objects.get(name='Teacher'),
                                  program=program())
        acknowledge(mod)
        run.login_as(mod.username)
        page = run.page
        run.goto(f'{TEACH}/teacherreg')
        run.check('Teacher registration has a moderator sections list',
                  a4.parent_class.title in page.inner_text('body'))
        run.shot('Teacher registration for a moderator')
        run.goto(f'{TEACH}/teacheronsite')
        run.check('The onsite schedule shows the moderated section, marked "(Moderator)"',
                  '(Moderator)' in page.inner_text('body'))
        run.shot('The teacher onsite schedule for a moderator')
        run.goto(f'{TEACH}/onsitedetails/{a4.id}')
        run.shot('Section details seen by its moderator')


@scenario('Moderators (must enable TeacherModeratorModule) > Moderator check-in')
def checkin(run):
    a4 = section('A4s1')
    with moderator_on('A4s1') as mod, onsite_rows(), timeslots_today(*a4.get_meeting_times()):
        run.login_as('admin')
        page = run.page
        run.goto(f'{ONSITE}/missingteachers?start={a4.get_meeting_times()[0].id}')
        row = page.locator('tr[data-role=moderator]', has=page.locator(f'[data-username="checkin_{mod.username}"]'))
        run.check('The check-in page lists teacher5 as a moderator', row.count() > 0)
        run.shot('Teacher check-in with a moderator row')
        with page.expect_response(lambda r: 'ajaxteachercheckin' in r.url):
            row.first.locator('input.checkin').click()
        run.check('Checking the moderator in records it', records(mod, 'teacher_checked_in') == 1,
                  records(mod, 'teacher_checked_in'))
        run.shot('After checking in the moderator', full_page=False)


@scenario('Moderators (must enable TeacherModeratorModule) > Printables')
def printables(run):
    with moderator_on('A4s1', 'M5s1') as mod:
        run.login_as('admin')
        page = run.page
        run.goto(f'{MANAGE}/printoptions')
        run.shot('Printables with moderators on')
        for view, what in [('moderatorlist', 'Moderator list'), ('moderatorsbytime', 'Moderators by time'),
                           ('moderatorschedules', 'Moderator schedules'),
                           ('classrostersbymoderator', 'Class rosters by moderator')]:
            run.goto(f'{MANAGE}/{view}')
            pick_users(run, 'Teacher', 'assigned_moderator')
            submit(run, page.locator(LIST_DONE))
            run.check(f'{what} for assigned moderators lists teacher5', mod.last_name in page.inner_text('body'))
            run.shot(what)
        run.goto(f'{MANAGE}/selectidoptions?type=moderators')
        run.shot('Name tags for moderators', full_page=False)


@scenario('Moderators (must enable TeacherModeratorModule) > Dashboard and big board stats')
def stats(run):
    from esp.program.models import ClassSection, ModeratorRecord
    with moderator_on('A4s1'):
        run.login_as('admin')
        page = run.page
        run.goto(f'{MANAGE}/dashboard')
        stats = page.locator('#stats_moderators')
        stats.locator('.module_group_header').click()
        numbers = stats.locator('.module_group_body > div')
        numbers.first.wait_for()
        shown = dict(line.split(' – ') for line in numbers.all_inner_texts())
        offered = ModeratorRecord.objects.filter(program=program(), will_moderate=True).count()
        assigned = (ClassSection.objects.filter(parent_class__parent_program=program(), moderators__isnull=False)
                    .values('moderators').distinct().count())
        run.check(f'The dashboard counts the offered ({offered}) and assigned ({assigned}) moderators',
                  (shown.get('Teachers who have offered to be a moderator'),
                   shown.get('Moderators who have been assigned to sections')) == (str(offered), str(assigned)), shown)
        run.shot('Dashboard moderator stats', locator=stats)
        run.goto(f'{MANAGE}/teacherbigboard')
        run.check('The teacher big board shows moderators registered', 'moderator' in page.inner_text('body').lower())
        run.shot('Teacher big board')
