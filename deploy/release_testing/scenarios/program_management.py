"""Program management on the seeded Splash Dev program: classes, scheduling, users."""

import json

from scenarios import scenario
from scenarios.accounts import welcome_name

PROG = 'SplashDev/2026'
SCHEDULE_TAG = 'release_check_schedule'


def program():
    from esp.program.models import Program
    return Program.objects.get(url=PROG)


def class_by_code(prog, code):
    """A class by its email code, e.g. 'H1'."""
    return next(c for c in prog.classes() if c.emailcode() == code)


def submit(run, locator):
    with run.page.expect_navigation():
        locator.click()


def save_schedule(cls):
    """Remember a class's times and rooms on the class, the first time, so they can be put back."""
    from esp.tagdict.models import Tag
    if Tag.getTag(SCHEDULE_TAG, target=cls):
        return
    saved = {sec.id: {'events': [e.id for e in sec.get_meeting_times()],
                      'rooms': sorted({r.name for r in sec.initial_rooms()})} for sec in cls.get_sections()}
    Tag.setTag(SCHEDULE_TAG, target=cls, value=json.dumps(saved))


def restore_schedule(cls):
    """Put back the times and rooms save_schedule remembered, if they were changed."""
    from esp.cal.models import Event
    from esp.resources.models import Resource
    from esp.tagdict.models import Tag
    saved = json.loads(Tag.getTag(SCHEDULE_TAG, target=cls) or '{}')
    for sec in cls.get_sections():
        want = saved.get(str(sec.id))
        if not want or ([e.id for e in sec.get_meeting_times()] == want['events']
                        and sorted({r.name for r in sec.initial_rooms()}) == want['rooms']):
            continue
        sec.clearRooms()
        sec.clear_meeting_times()
        events = list(Event.objects.filter(id__in=want['events']).order_by('start'))
        sec.assign_meeting_times(events)
        for name in want['rooms']:
            room = Resource.objects.filter(name=name, event=events[0], res_type__name='Classroom').first()
            if room:
                sec.assign_room(room)


@scenario('Modifying co-teachers from manage class page')
def coteachers(run):
    from esp.program.models import ClassSubject
    from esp.users.models import ESPUser
    cls = class_by_code(program(), 'H1')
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
    if cls.status != ClassStatus.ACCEPTED:
        ClassSubject.objects.filter(id=cls.id).update(status=ClassStatus.ACCEPTED)
        cls.sections.update(status=ClassStatus.ACCEPTED)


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
        run.check(f'The user search box is visible on {path}', run.page.locator('#usersearchform').first.is_visible())
    run.shot('The user search box in the admin toolbar', full_page=False)

    profile = student.getLastProfile()
    guardian = profile.contact_guardian if profile else None
    searches = [('username', student.username), ('name', student.name()), ('email address', student.email),
                ('user ID', str(student.id))]
    if guardian and guardian.e_mail:
        searches.append(("parent's email", guardian.e_mail))
    for label, query in searches:
        run.page.fill('#usersearchform [name=userstr]', query)
        submit(run, run.page.locator('#usersearchform [type=submit]'))
        found = 'userview' in run.page.url and student.username in run.page.url or \
            run.page.locator(f'a[href*="username={student.username}"]').count() > 0
        run.check(f'Searching by {label} ("{query}") finds {student.username}', found, run.page.url.replace(run.base_url, ''))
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
    run.manual('Select and copy some of the user data and results; check it pastes as text.')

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
