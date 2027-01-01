"""Program management on the seeded Splash Dev program: classes, scheduling, users."""

import json
from email.utils import getaddresses

from scenarios import scenario
from scenarios.accounts import toggle_toolbar, welcome_name

PROG = 'SplashDev/2026'
SCHEDULE_TAG = 'release_check_schedule'


def program():
    from esp.program.models import Program
    return Program.objects.get(url=PROG)


def class_by_code(prog, code):
    """A class by its email code, e.g. 'X1'."""
    return next(c for c in prog.classes() if c.emailcode() == code)


def submit(run, locator):
    with run.page.expect_navigation():
        locator.click()


def flush_cache():
    """After direct database edits: empty the site cache (as /manage/flushcache does) and the
    scheduler's change log (as its "Clear Change Log" button does), since the scheduler replays
    old log entries over the fresh schedule when a page loads."""
    from django.core.cache import cache
    from esp.program.modules.program_settings import AJAXChangeLog
    while hasattr(cache, '_wrapped_cache'):
        cache = cache._wrapped_cache
    cache.clear()
    for log in AJAXChangeLog.objects.filter(program=program()):
        log.entries.all().delete()


def pick_users(run, recipient_type, base_list):
    """Choose a basic list in the user-list picker shared by the comm panel and printables."""
    run.page.select_option('#form_basic_list [name=recipient_type]', recipient_type)
    run.page.click('#recipient_type_next')
    choice = run.page.locator(f'#form_basic_list [name=base_list][value={base_list}]')
    if not choice.is_visible():
        # Lists that aren't "preferred" sit behind this button
        run.page.locator(f'#recipient_list_options_{recipient_type} .commpanel_show_all').click()
    choice.check()


def save_schedule(cls):
    """Remember a class's times and rooms on the class, the first time, so they can be put back."""
    from esp.tagdict.models import Tag
    if Tag.getTag(SCHEDULE_TAG, target=cls):
        return
    saved = {sec.id: {'events': [e.id for e in sec.get_meeting_times()],
                      'rooms': sorted({r.name for r in sec.initial_rooms()})} for sec in cls.get_sections()}
    Tag.setTag(SCHEDULE_TAG, target=cls, value=json.dumps(saved))


def restore_schedule(*classes):
    """Put back the times and rooms save_schedule remembered, if they were changed, and empty the cache.
    Changed sections are all cleared first, so classes that swapped rooms can be restored together."""
    from esp.cal.models import Event
    from esp.resources.models import Resource
    from esp.tagdict.models import Tag
    changed = []
    for cls in classes:
        saved = json.loads(Tag.getTag(SCHEDULE_TAG, target=cls) or '{}')
        for sec in cls.get_sections():
            want = saved.get(str(sec.id))
            if want and ([e.id for e in sec.get_meeting_times()] != want['events']
                         or sorted({r.name for r in sec.initial_rooms()}) != want['rooms']):
                sec.clearRooms()
                sec.clear_meeting_times()
                changed.append((sec, want))
    for sec, want in changed:
        events = list(Event.objects.filter(id__in=want['events']).order_by('start'))
        sec.assign_meeting_times(events)
        for name in want['rooms']:
            room = Resource.objects.filter(name=name, event=events[0], res_type__name='Classroom').first()
            if room:
                sec.assign_room(room)
    flush_cache()


@scenario('Modifying co-teachers from manage class page')
def coteachers(run):
    from esp.program.models import ClassSubject
    from esp.users.models import ESPUser
    cls = class_by_code(program(), 'X2')
    extra = ESPUser.objects.get(username='teacher2')
    cls.removeTeacher(extra)
    run.login_as('admin')
    run.goto(f'/manage/{PROG}/manageclass/{cls.id}')
    run.shot(f'The manage class page for {cls.emailcode()}')
    submit(run, run.page.locator('a[href*="coteachers?clsid"]').first)
    run.shot('The co-teacher page, opened from the manage class page')

    run.page.locator('#teacher_name').press_sequentially(extra.last_name[:4], delay=100)
    choice = run.page.locator('.ui-autocomplete li', has_text=f'({extra.username})').first
    choice.wait_for()
    run.shot(f'Typing "{extra.last_name[:4]}" suggests {extra.name()}', full_page=False)
    choice.click()
    submit(run, run.page.locator('input[value="Add Teacher"]'))
    run.shot(f'After adding {extra.name()} as a co-teacher')
    teachers = ClassSubject.objects.get(id=cls.id).get_teachers()
    run.check(f'{extra.username} now teaches {cls.emailcode()}', extra in teachers, [t.username for t in teachers])

    run.page.select_option('#current_coteachers', str(extra.id))
    submit(run, run.page.locator('input[value="Delete Selected"]'))
    run.shot(f'After removing {extra.name()} again')
    teachers = ClassSubject.objects.get(id=cls.id).get_teachers()
    run.check(f'{extra.username} no longer teaches it', extra not in teachers, [t.username for t in teachers])


@scenario('Teacher availability module (/manage/[program url]/edit_availability)',
          'All program timeslots should show order', 'Timeslots should be color-coded as described on the page',
          'The section number and name of each of the teacher\'s scheduled classes should be shown when hovering...',
          'The name and duration of each of the teacher\'s unscheduled classes should be shown in a list...')
def teacher_availability(run):
    prog = program()
    teacher_cls = class_by_code(prog, 'X2')
    teacher = teacher_cls.get_teachers()[0]
    save_schedule(teacher_cls)
    # One of the teacher's classes is unscheduled for this check, then put back
    for sec in teacher_cls.get_sections():
        sec.clearRooms()
        sec.clear_meeting_times()
    try:
        run.login_as('admin')
        run.goto(f'/manage/{PROG}/edit_availability?user={teacher.username}')
        run.shot(f"{teacher.name()}'s availability, with {teacher_cls.emailcode()} unscheduled for this check")

        # The grid labels each timeslot by its start time, e.g. "9:00 AM"
        slots = [t.start.strftime('%I:%M %p').lstrip('0') for t in prog.getTimeSlots()]
        shown = [s.strip() for s in run.page.locator('#grid .group td').all_inner_texts() if s.strip()]
        run.check('Every timeslot of the program is shown, in time order', shown == slots,
                  f'shown {shown}; program {slots}')

        legend = run.page.locator('.summary_div')
        run.check('The colour key (Not Available / Available / Scheduled) is visible',
                  legend.count() and legend.first.is_visible(),
                  'present but hidden' if legend.count() else 'missing')
        colours = run.page.locator('#grid .group td').evaluate_all(
            'tds => [...new Set(tds.map(t => getComputedStyle(t).backgroundColor))]')
        run.check('Taught, available and unavailable timeslots have different colours', len(colours) >= 2, colours)

        taught = run.page.locator('#grid .group td.teaching').first
        run.require('A timeslot the teacher is teaching is marked', taught.count() > 0)
        taught.hover()
        details = run.page.locator('.side.right .details')
        run.shot('Hovering over a timeslot the teacher is teaching', full_page=False)
        text = details.inner_text() if details.is_visible() else ''
        taught_sections = [s for c in prog.classes() if teacher in c.get_teachers() for s in c.get_sections()
                           if s.get_meeting_times().exists()]
        run.check('The hover shows the section code and name of the class taught then',
                  any(s.emailcode() in text and s.parent_class.title in text for s in taught_sections), text)

        listed = run.page.inner_text('body').split('Unscheduled classes', 1)[-1]
        run.check(f'{teacher_cls.emailcode()} is listed under "Unscheduled classes" with its duration',
                  teacher_cls.title in listed and teacher_cls.get_sections()[0].prettyDuration() in listed)
    finally:
        restore_schedule(teacher_cls)


@scenario('Class cancellation: Test that you can cancel a class...',
          'When you cancel a class, it should be unscheduled and the timeslots should free up')
def class_cancellation(run):
    from esp.program.class_status import ClassStatus
    from esp.program.models import ClassSubject, StudentRegistration
    from esp.users.models import ESPUser
    prog = program()
    cls = class_by_code(prog, 'A8')
    save_schedule(cls)
    # Undo an earlier run's cancellation, so the class can be cancelled again
    if cls.status != ClassStatus.ACCEPTED or any(s.status != ClassStatus.ACCEPTED for s in cls.get_sections()):
        cls.sections.update(status=ClassStatus.ACCEPTED)
        ClassSubject.objects.filter(id=cls.id).update(status=ClassStatus.ACCEPTED)
        cls = ClassSubject.objects.get(id=cls.id)
    restore_schedule(cls)
    sec = cls.get_sections()[0]
    enrolled, lottery = ESPUser.objects.get(username='student3'), ESPUser.objects.get(username='student4')
    sec.preregister_student(enrolled, overridefull=True, prereg_verb='Enrolled')
    sec.preregister_student(lottery, overridefull=True, prereg_verb='Interested')
    slots = [str(e) for e in sec.get_meeting_times()]
    rooms = sec.prettyrooms()

    run.login_as('admin')
    run.goto(f'/manage/{PROG}/manageclass/{cls.id}')
    run.shot(f'{cls.emailcode()} before cancelling: scheduled {", ".join(slots)} in {", ".join(rooms)}, '
             f'with an enrolled student ({enrolled.username}) and a lottery student ({lottery.username})')
    form = run.page.locator('form[action$="action=cancel_cls"]')
    form.locator('[name=explanation]').fill('Release check: the teacher is ill.')
    form.locator('[name=unschedule]').check()
    form.locator('[name=email_lottery_students]').check()
    form.locator('[name=acknowledgement]').check()
    run.shot('The cancellation form, filled in', locator=form)
    submit(run, form.locator('input[value="Cancel Class"]'))
    run.shot('After "Cancel Class"')

    cls = ClassSubject.objects.get(id=cls.id)
    sec = cls.get_sections()[0]
    run.check('The class and its section are cancelled', cls.isCancelled() and sec.isCancelled(),
              f'class {cls.status}, section {sec.status}')
    run.check('The section is unscheduled: no times and no rooms',
              not sec.get_meeting_times().exists() and not sec.initial_rooms().exists())
    still = StudentRegistration.valid_objects().filter(section=sec).values_list('user__username', flat=True)
    run.note(f'Registrations still valid on the cancelled section: {sorted(still) or "none"}')
    mail = run.emails()
    to = {a for m in mail for a in (m.get_all('To') or [])}
    run.check(f'The enrolled student was emailed ({enrolled.email})', any(enrolled.email in a for a in to))
    run.check(f'The lottery student was emailed ({lottery.email})', any(lottery.email in a for a in to))
    run.check('The teacher was emailed', any(t.email in a for t in cls.get_teachers() for a in to))
    student_mail = next((m for m in mail if enrolled.email in (m.get('To') or '')), None)
    if student_mail:
        run.show_email(student_mail, 'The cancellation email the enrolled student got')

    run.goto(f'/manage/{PROG}/ajax_scheduling')
    run.page.locator('td.matrix-cell').first.wait_for()
    run.shot(f'The scheduler afterwards: {", ".join(rooms)} at {", ".join(slots)} is free')
    run.check(f'{sec.emailcode()} is no longer in the scheduler',
              sec.emailcode() not in run.page.locator('#matrix-div').inner_text())


@scenario('Scheduling Checks Program Module')
def scheduling_checks(run):
    run.login_as('admin')
    status = run.goto(f'/manage/{PROG}/scheduling_checks')
    run.page.wait_for_load_state('networkidle')
    run.shot('The scheduling checks page')
    run.check('The page loads', status == 200, status)
    text = run.page.inner_text('body')
    run.check('It does not show a server error', 'Traceback' not in text and 'Server Error' not in text)


@scenario('On the dashboard, you should be able to view class information and rapid-approve classes...')
def dashboard(run):
    from esp.program.class_status import ClassStatus
    from esp.program.models import ClassSubject
    cls = class_by_code(program(), 'M6')
    ClassSubject.objects.filter(id=cls.id).update(status=ClassStatus.UNREVIEWED)
    cls.sections.update(status=ClassStatus.UNREVIEWED)
    try:
        run.login_as('admin')
        run.goto(f'/manage/{PROG}/dashboard')
        row = run.page.locator('tr', has_text=cls.title).first
        row.scroll_into_view_if_needed()
        run.shot(f'The dashboard with {cls.emailcode()} set back to unreviewed for this check', full_page=False)
        row.locator('text=Status').first.click()
        run.page.wait_for_timeout(800)
        run.shot(f'After clicking "Status" for {cls.emailcode()}', full_page=False)
        approve = run.page.get_by_role('button', name='Approve (all sections)')
        run.require('The class details show an "Approve (all sections)" button', approve.count() > 0)
        with run.page.expect_response(lambda r: 'reviewClass' in r.url) as saved:
            approve.first.click()
        run.page.wait_for_timeout(500)
        run.shot('After approving it from the dashboard', full_page=False)
        run.check('The approval request succeeds', saved.value.ok, saved.value.status)
        cls = ClassSubject.objects.get(id=cls.id)
        run.check(f'{cls.emailcode()} is approved', cls.status == ClassStatus.ACCEPTED, cls.status)
    finally:
        # Also when a step above fails before the approval
        if ClassSubject.objects.get(id=cls.id).status != ClassStatus.ACCEPTED:
            ClassSubject.objects.filter(id=cls.id).update(status=ClassStatus.ACCEPTED)
            cls.sections.update(status=ClassStatus.ACCEPTED)
            flush_cache()


@scenario('User morphing')
def morphing(run):
    from esp.users.models import ESPUser
    student = ESPUser.objects.get(username='student1')
    run.login_as('admin')
    run.goto(f'/manage/userview?username={student.username}')
    submit(run, run.page.locator('#morphlink'))
    run.shot(f'Straight after "Morph into this user" ({student.username}): the page it lands on')
    run.check(f'The welcome box on that page names {student.first_name}',
              welcome_name(run).startswith(student.first_name), welcome_name(run))
    run.goto(f'/learn/{PROG}/studentreg')
    run.shot(f'Morphed into {student.username}: their registration page')
    run.check(f'The welcome box names {student.first_name} on the registration page',
              welcome_name(run).startswith(student.first_name), welcome_name(run))
    run.goto('/myesp/switchback/')
    run.goto('/manage/programs/')
    run.shot('After switching back: the admin is logged in again')
    run.check('The welcome box names the admin again', welcome_name(run).startswith('Admin'), welcome_name(run))


def copy_and_paste(run, locator):
    """Select an element's text, copy it with the keyboard and paste it into an empty box. Returns what was pasted."""
    locator.select_text()
    run.page.keyboard.press('Control+C')
    page = run.context.new_page()
    try:
        page.set_content('<textarea></textarea>')
        page.locator('textarea').click()
        page.keyboard.press('Control+V')
        return page.locator('textarea').input_value()
    finally:
        page.close()


@scenario('User search/view',
          'When logged in as an administrator, the "user search" widget should be visible...',
          'Should be able to search for users by username, name, email address, user ID number...',
          'All data should be selectable, copyable. If there is a list of results...',
          '"Onsite registration" should allow you to access the onsite class changes portal for a student',
          '"Student schedule for [program]" allows you to view and print a student\'s schedule...',
          'For teacher users, "Teacher schedule for [program]" allows you to view a schedule...')
def user_search(run):
    from esp.users.models import ESPUser
    prog = program()
    student = ESPUser.objects.get(username='student1')
    teacher = ESPUser.objects.get(username='teacher1')
    run.login_as('admin')
    for path in ('/', f'/learn/{PROG}/catalog', f'/manage/{PROG}/main'):
        run.goto(path)
        toggle_toolbar(run, True)
        run.check(f'With the admin toolbar open, the user search box is visible on {path}',
                  run.page.locator('#usersearchform').first.is_visible())
    run.shot('The user search box in the admin toolbar', full_page=False)

    profile = student.getLastProfile()
    guardian = profile.contact_guardian if profile else None
    searches = [('username', student.username), ('name', student.name()), ('email address', student.email),
                ('user ID', str(student.id))]
    if guardian and guardian.e_mail:
        searches.append(("parent's email", guardian.e_mail))
    for label, query in searches:
        toggle_toolbar(run, True)
        run.page.fill('#usersearchform [name=userstr]', query)
        submit(run, run.page.locator('#usersearchform [type=submit]'))
        found = 'userview' in run.page.url and student.username in run.page.url or \
            run.page.locator(f'a[href*="username={student.username}"]').count() > 0
        run.check(f'Searching by {label} ("{query}") finds {student.username}', found, run.page.url.replace(run.base_url, ''))
    toggle_toolbar(run, False)
    run.goto(f'/manage/userview?username={student.username}&program={prog.id}')
    run.shot(f"{student.username}'s user page for {prog.niceName()}")

    from esp.program.views import find_user
    query = next(q for q in ('son', 'an', 'e') if find_user(q).count() > 2)
    run.goto(f'/manage/usersearch?userstr={query}')
    run.shot(f'A search with many results ("{query}")')
    table = run.page.locator('table.sortable').first
    run.require('The results are in a sortable table', table.count() > 0)
    header = table.locator('th').nth(2)
    column = lambda: [t.strip().lower() for t in table.locator('tbody tr td:nth-child(3)').all_inner_texts()]
    header.click()
    first = column()
    header.click()
    second = column()
    run.shot(f'After clicking the "{header.inner_text().strip()}" column heading twice')
    run.check('Clicking a column heading sorts by it, and clicking again reverses the order',
              first in (sorted(first), sorted(first, reverse=True)) and second == first[::-1] and len(set(first)) > 1,
              f'{first} then {second}')
    names = [r.strip() for r in table.locator('tbody tr td:nth-child(1)').all_inner_texts()]
    pasted = copy_and_paste(run, table)
    run.check('The results can be selected, copied and pasted as text', names and all(n in pasted for n in names),
              pasted[:300])
    run.goto(f'/manage/userview?username={student.username}&program={prog.id}')
    pasted = copy_and_paste(run, run.page.locator('main').first)
    run.check("So can a user page's details", student.email in pasted and student.username in pasted, pasted[:300])

    run.goto(f'/manage/userview?username={student.username}&program={prog.id}')
    submit(run, run.page.locator('#onsitelink'))
    run.shot('"Onsite registration" from the user page')
    run.check('It opens the onsite class changes portal', '/onsite/' in run.page.url or 'studentreg' in run.page.url,
              run.page.url.replace(run.base_url, ''))
    run.goto('/myesp/switchback/')

    run.goto(f'/manage/userview?username={student.username}&program={prog.id}')
    href = run.page.locator('#getstudentschedulelink').get_attribute('href')
    text = run.show_pdf(href, f"The student's schedule, first page of the PDF ({href})")
    run.require('The student schedule is a PDF', text is not None, href)
    # pdftotext may wrap long titles, so compare the first words
    run.check('The student schedule lists their classes',
              all(' '.join(s.parent_class.title.split()[:2]) in text for s in student.getEnrolledSections(prog)),
              [s.emailcode() for s in student.getEnrolledSections(prog)])

    run.goto(f'/manage/userview?username={teacher.username}&program={prog.id}')
    bio = run.page.locator('a:has-text("Go to teacher bio")')
    if bio.count():
        bio_href = bio.first.get_attribute('href')
        run.check(f'"Go to teacher bio" goes to {teacher.username}\'s bio', teacher.username in bio_href, bio_href)
    href = run.page.locator('#getteacherschedulelink').get_attribute('href')
    run.goto(href)
    run.shot(f"The teacher's schedule ({href})")
    run.check('The teacher schedule lists their classes',
              all(c.title in run.page.inner_text('body') for c in teacher.getTaughtClasses(prog)), href)


def schedule_of(sec):
    from esp.program.models import ClassSection
    sec = ClassSection.objects.get(id=sec.id)
    return [e.id for e in sec.get_meeting_times()], sorted(r.name for r in sec.initial_rooms())


def unschedule(cls):
    for sec in cls.get_sections():
        sec.clearRooms()
        sec.clear_meeting_times()


@scenario('Ajax scheduling', 'Ajax scheduling > Class scheduling, moving, removing, and swapping',
          'Ajax scheduling > Class filters', 'Ajax scheduling > Room filters',
          'Ajax scheduling > Scheduling checks', 'Ajax scheduling > Status messages',
          'Ajax scheduling > Co-teacher list (should be comma-separated)',
          'Ajax scheduling > Cancelled/rejected classes should not be included',
          'Ajax scheduling > Availability override')
def ajax_scheduling(run):
    from esp.program.class_status import ClassStatus
    from esp.program.models import ClassSubject
    from esp.program.modules.program_settings import AJAXSectionDetail
    from esp.users.models import ESPUser
    prog = program()
    x1, x2, h3, m7, m5, m6 = (class_by_code(prog, c) for c in ('X1', 'X2', 'H3', 'M7', 'M5', 'M6'))
    moved = (x1, x2, h3, m5, m6)
    for cls in moved:
        save_schedule(cls)
    co = ESPUser.objects.get(username='teacher5')
    x1s, h3s = x1.get_sections()[0], h3.get_sections()[0]

    def close_tooltips():
        # Hovering a cell opens a tooltip that can cover the next one
        page.mouse.move(0, 0)
        page.locator('.ui-tooltip').evaluate_all('els => els.forEach(e => e.remove())')

    def cell(code):
        close_tooltips()
        return page.locator('#matrix-div td.matrix-cell > a', has_text=code).first

    def wait_saved(action):
        with page.expect_response(lambda r: 'ajax_schedule_class' in r.url) as resp:
            action()
        page.wait_for_timeout(700)
        return resp.value.json()

    try:
        # X2 and M6 start unscheduled, M5 unscheduled and rejected, M7 gets a second teacher
        unschedule(x2)
        unschedule(m6)
        unschedule(m5)
        ClassSubject.objects.filter(id=m5.id).update(status=ClassStatus.REJECTED)
        m5.sections.update(status=ClassStatus.REJECTED)
        m7.makeTeacher(co)
        flush_cache()
        page = run.login_as('admin') and run.page
        run.goto(f'/manage/{PROG}/ajax_scheduling')
        page.wait_for_load_state('networkidle')
        run.shot(f'The scheduler, with X2 and M6 unscheduled and M5 unscheduled and rejected for this check')
        directory = page.locator('#directory').inner_text()
        run.check('Unscheduled classes (X2, M6) are listed to the left', x2.title in directory and m6.title in directory)
        run.check('The rejected class (M5) is not listed or shown in the grid',
                  m5.title not in directory and cell('M5s1').count() == 0)

        cell('M7s1').click()
        info = page.locator('#section-info-div')
        run.shot('M7, which has two teachers for this check, selected', locator=info)
        names = ', '.join(t.name() for t in m7.get_teachers())
        run.check(f'The teacher list is comma-separated ("{names}")', names in info.inner_text(), names)
        page.keyboard.press('Escape')

        before = cell('X1s1').evaluate('a => getComputedStyle(a.parentElement).background')
        page.get_by_text('Checks', exact=True).first.click()
        page.get_by_label('Double-Booked Teachers').check()
        page.wait_for_timeout(500)
        run.shot('Checks tab: "Double-Booked Teachers" (none are, with X2 unscheduled, so the classes turn grey)')
        after = cell('X1s1').evaluate('a => getComputedStyle(a.parentElement).background')
        run.check('Choosing a check recolours the classes in the grid', before != after, f'{before} -> {after}')
        page.get_by_label('None').check()
        page.get_by_text('Classes', exact=True).first.click()

        old = schedule_of(x1s)
        cell('X1s1').click()
        target = page.locator('#matrix-div td.teacher-available-cell').last
        close_tooltips()
        result = wait_saved(target.click)
        run.check('Moving X1 to another free slot saves', result.get('ret') and schedule_of(x1s) != old,
                  f'{old} -> {schedule_of(x1s)}; {result.get("msg")}')
        run.shot('After moving X1 to another slot')

        cell('X1s1').click()
        result = wait_saved(lambda: page.keyboard.press('Delete'))
        run.check('Pressing Delete unschedules X1', schedule_of(x1s) == ([], []), result.get('msg'))
        run.check('X1 is listed with the unscheduled classes again', x1.title in page.locator('#directory').inner_text())

        page.locator('#directory td.matrix-cell > a', has_text='X1s1').click()
        close_tooltips()
        result = wait_saved(page.locator('#matrix-div td.teacher-available-cell').first.click)
        run.check('Scheduling X1 from the unscheduled list saves', schedule_of(x1s)[0], f'{schedule_of(x1s)}; {result.get("msg")}')

        x1_before, h3_before = schedule_of(x1s), schedule_of(h3s)
        cell('X1s1').click()
        cell('H3s1').click(modifiers=['ControlOrMeta'])
        page.wait_for_timeout(2000)
        run.shot('After Ctrl/Cmd-clicking H3 with X1 selected (swap)')
        run.check('The swap exchanges the times and rooms of X1 and H3',
                  schedule_of(x1s) == h3_before and schedule_of(h3s) == x1_before,
                  f'X1 {x1_before} -> {schedule_of(x1s)}; H3 {h3_before} -> {schedule_of(h3s)}')
        page.keyboard.press('Escape')

        cell('X1s1').click()
        page.locator('#section-info-div button', has_text='Set Comment').click()
        page.fill('#commentDialog-comment', 'Release check lock')
        page.check('#commentDialog-lock')
        page.locator('.ui-dialog-buttonpane button', has_text='Set Comment').click()
        page.wait_for_timeout(800)
        cell('X1s1').click()
        page.keyboard.press('Delete')
        toast = page.locator('.scheduler-toast').last
        toast.wait_for(timeout=3000)
        run.shot('Deleting a locked class shows an error message', full_page=False)
        run.check('An error message explains the class is locked', 'locked' in toast.inner_text(), toast.inner_text())
        page.keyboard.press('Escape')

        directory = page.locator('#directory')
        page.locator('#filters-accordion h3', has_text='Class Filters').click()
        page.locator('#section-filter-teacher-text').wait_for()
        page.fill('#section-filter-teacher-text', x2.get_teachers()[0].last_name)
        page.locator('#section-filter-teacher-text').dispatch_event('change')
        page.wait_for_timeout(500)
        run.shot(f'Unscheduled classes with the teacher filter set to "{x2.get_teachers()[0].last_name}"',
                 locator=page.locator('#directory'))
        run.check('The teacher filter leaves only that teacher\'s unscheduled class',
                  x2.title in directory.inner_text() and m6.title not in directory.inner_text(), directory.inner_text())
        page.fill('#section-filter-teacher-text', '')
        page.locator('#section-filter-teacher-text').dispatch_event('change')
        page.locator('#filters-accordion h3', has_text='Class Filters').click()
        page.fill('#class-search-text', m6.title.split()[0])
        page.locator('#class-search-text').dispatch_event('keyup')
        page.wait_for_timeout(500)
        run.check(f'Searching for "{m6.title.split()[0]}" leaves only M6',
                  m6.title in directory.inner_text() and x2.title not in directory.inner_text(), directory.inner_text())
        page.fill('#class-search-text', '')
        page.locator('#class-search-text').dispatch_event('keyup')

        rooms = page.locator('#matrix-div tr:visible')
        rows = rooms.count()
        page.get_by_text('Room Filters', exact=True).first.click()
        page.fill('#room-filter-capacity-min', '30')
        page.locator('#room-filter-capacity-min').dispatch_event('change')
        page.wait_for_timeout(500)
        run.shot('Room filter: capacity at least 30')
        run.check('The room filter hides smaller rooms', rooms.count() < rows, f'{rows} rows -> {rooms.count()}')
        page.fill('#room-filter-capacity-min', '')
        page.locator('#room-filter-capacity-min').dispatch_event('change')
        page.get_by_text('Classes', exact=True).first.click()

        page.locator('#directory td.matrix-cell > a', has_text='X2s1').click()
        free = page.locator('#matrix-div td.teacher-available-cell').count()
        page.check('#schedule-override')
        page.wait_for_timeout(500)
        run.shot('X2 selected with "Override availability" ticked')
        run.check('Override availability offers more slots than the teacher marked',
                  page.locator('#matrix-div td.teacher-available-cell').count() > free,
                  f'{free} -> {page.locator("#matrix-div td.teacher-available-cell").count()}')
    finally:
        ClassSubject.objects.filter(id=m5.id).update(status=ClassStatus.ACCEPTED)
        m5.sections.update(status=ClassStatus.ACCEPTED)
        m7.removeTeacher(co)
        AJAXSectionDetail.objects.filter(cls_id__in=[s.id for c in moved for s in c.get_sections()]).delete()
        restore_schedule(*moved)


@scenario('Ajax scheduling > Lunch constraint check')
def scheduler_lunch_check(run):
    from esp.program.controllers.lunch_constraints import LunchConstraintGenerator
    from esp.program.models import (BooleanExpression, BooleanToken, ClassCategories, ClassSection, ClassSubject,
                                    ScheduleConstraint)
    from scenarios.support import new_rows_removed
    prog = program()
    noon = class_by_code(prog, 'X1').get_sections()[0].get_meeting_times()[0]
    slots = list(prog.getTimeSlots())
    after = slots[slots.index(noon) + 1]
    scheduled = {s.emailcode(): [t.id for t in s.get_meeting_times()] for s in prog.sections()
                 if s.status > 0 and s.meeting_times.exists()}

    def highlighted():
        """The classes the scheduler colours red when "Classes Scheduled Over Lunch" is chosen."""
        flush_cache()
        run.goto(f'/manage/{PROG}/ajax_scheduling')
        run.page.wait_for_load_state('networkidle')
        run.page.get_by_text('Checks', exact=True).first.click()
        run.page.get_by_label('Classes Scheduled Over Lunch').check()
        run.page.wait_for_timeout(500)
        return sorted(run.page.locator('#matrix-div td.matrix-cell > a').evaluate_all(
            "els => els.filter(a => getComputedStyle(a.parentElement).backgroundColor === 'rgb(255, 0, 0)')"
            ".map(a => a.textContent.trim())"))

    run.login_as('admin')
    with new_rows_removed(ClassCategories, ClassSubject, ClassSection, BooleanExpression, BooleanToken,
                          ScheduleConstraint):
        LunchConstraintGenerator(prog, [noon]).generate_all_constraints()
        over = sorted(code for code, times in scheduled.items() if noon.id in times)
        found = highlighted()
        run.shot(f'"Classes Scheduled Over Lunch", with {noon.short_description} as the only lunch block')
        run.check(f'The classes in the only lunch block ({", ".join(over)}) are red, and no others',
                  over and found == over, found)
        LunchConstraintGenerator(prog, [noon, after]).generate_all_constraints()
        found = highlighted()
        run.shot(f'With {noon.short_description} and {after.short_description} as lunch blocks')
        run.check('With a second lunch block free, no class is red', not found, found)
    flush_cache()


def run_mail_cron():
    """Run dbmail_cron.py, as the server's cron job would, to send queued email requests."""
    import os
    import subprocess
    import sys
    import esp
    esp_dir = os.path.dirname(os.path.dirname(os.path.abspath(esp.__file__)))
    # VIRTUAL_ENV stops the script looking for an ../env virtualenv to activate
    env = dict(os.environ, VIRTUAL_ENV=os.environ.get('VIRTUAL_ENV', sys.prefix))
    return subprocess.run([sys.executable, 'dbmail_cron.py'], cwd=esp_dir, env=env,
                          capture_output=True, text=True, timeout=300)


@scenario('Communications panel (WARNING: This is a "live" install...',
          'Include "personalized" content (names, schedules, etc.) with {{content}}',
          'Email status page (/manage/emails)', 'Public email page',
          '(You may need to run python3.7 esp/dbmail_cron.py to process the email request)')
def commpanel(run):
    import time
    from esp.dbmail.models import MessageRequest
    from esp.users.models import ESPUser
    prog = program()
    stamp = time.strftime('%H%M%S')
    subject = f'Release check {stamp}'
    teachers = ESPUser.objects.filter(classsubject__parent_program=prog,
                                      classsubject__status__gt=0).distinct()
    run.login_as('admin')
    page = run.page
    run.goto(f'/manage/{PROG}/commpanel')
    pick_users(run, 'Teacher', 'class_approved')
    run.shot('Recipients: teachers with an approved class in the program', full_page=False)
    submit(run, page.locator('#recipient_list_done'))
    run.shot('Step 2: writing the message, with the recipient count')
    count = page.locator('p:has-text("distinct users in your query") strong').first.inner_text()
    run.check(f'Step 2 shows the recipient count ({teachers.count()} teachers)', count == str(teachers.count()), count)

    body = ('<p>Hello {{user.first_name}},</p><p>Your schedule:</p>{{program.teacher_schedule}}'
            f'<p>Sent by the release check {stamp}.</p>')
    page.fill('#subject', subject)
    page.check('#public_view')
    page.evaluate('html => { editor.value = html; }', body)
    submit(run, page.locator('input[value="Go To Preview"]'))
    run.shot('The preview')
    heights = page.locator('iframe').first.evaluate('f => [f.clientHeight, f.contentDocument.body.scrollHeight]')
    run.check('The preview frame is tall enough to show the whole email', heights[0] >= heights[1],
              f'frame {heights[0]}px, email {heights[1]}px')
    submit(run, page.locator('form[name=mainfinal] [type=submit]'))
    run.shot('After "Send Message!"')
    req = MessageRequest.objects.filter(subject=subject).order_by('-id').first()
    run.require('The email request was queued', req is not None)

    since = time.time()
    cron = run_mail_cron()
    run.check('dbmail_cron.py runs without errors', cron.returncode == 0 and 'Traceback' not in cron.stderr,
              (cron.stderr or cron.stdout)[-500:])
    sent = [m for m in run.emails(since) if m.get('Subject') == subject]
    to = sorted(address for _, address in getaddresses([m.get('To', '') for m in sent]))
    run.check(f'Every teacher got the email once ({teachers.count()})', to == sorted(t.email for t in teachers), to)
    teacher = teachers.order_by('username').first()
    mine = next((m for m in sent if teacher.email in m.get('To', '')), None)
    if mine:
        from screens import email_text
        body_text = email_text(mine)
        run.show_email(mine, f'The email {teacher.username} got')
        taught = [c.title for c in teacher.getTaughtClasses(prog) if c.status > 0]
        run.check(f'It greets {teacher.first_name} by name', f'Hello {teacher.first_name}' in body_text)
        run.check("It lists the teacher's own classes", all(t[:20] in body_text for t in taught), taught)

    run.goto('/manage/emails')
    row = page.locator('tr', has_text=subject).first
    run.shot('The email status page (/manage/emails)')
    run.check('The email status page lists the request', row.count() > 0)

    run.new_context()
    run.goto(f'/email/{req.id}')
    run.shot(f'The public page for the email (/email/{req.id}), logged out')
    run.page.wait_for_load_state('networkidle')
    public = run.page.frame_locator('#msgtext iframe').locator('body').inner_text()
    run.check('The public page shows the message body', f'release check {stamp}' in public, public[:300])
    run.check('The public page shows no one\'s name or schedule', teacher.first_name not in public
              and not any(c.title in public for c in teacher.getTaughtClasses(prog)), public[:300])
