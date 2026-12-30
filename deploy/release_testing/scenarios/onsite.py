"""Onsite pages for the seeded Splash Dev program. Rows the scenarios add (check-ins, registrations,
resource assignments, accounting) are deleted again, and moved timeslots put back, when each scenario ends."""

from scenarios import scenario
from scenarios.program_management import PROG, program
from scenarios.support import new_rows_removed, program_accounting, timeslot_now, timeslots_today

ONSITE = f'/onsite/{PROG}'


def user(name):
    from esp.users.models import ESPUser
    return ESPUser.objects.get(username=name)


def records(who, event):
    from esp.users.models import Record
    return Record.objects.filter(user=who, program=program(), event__name=event).count()


def onsite_rows():
    """The tables onsite pages add to."""
    from esp.program.models import StudentRegistration
    from esp.resources.models import ResourceAssignment
    from esp.users.models import Record
    return new_rows_removed(Record, StudentRegistration, ResourceAssignment)


def dialogs(run):
    """Collect the text of the alerts and confirms the page shows (the runner accepts them)."""
    seen = []
    run.page.on('dialog', lambda d: seen.append(d.message))
    return seen


def enrolled(who, sec):
    return sec.students().filter(id=who.id).exists()


@scenario('Grid-based class changes')
def class_change_grid(run):
    from esp.program.models import ClassSection
    sec = ClassSection.objects.get(id=1)
    student = user('student13')
    ts = sec.get_meeting_times()[0]
    with onsite_rows():
        run.login_as('admin')
        page = run.page
        seen = dialogs(run)
        run.goto(f'{ONSITE}/classchange_grid?student_id={student.id}')
        box = page.locator(f'#classchange_{sec.id}_{student.id}_{ts.id}')
        for control in ('#grade_limits_control', '#hide_full_control'):
            if page.locator(control).count():
                page.locator(control).evaluate('el => { if (el.checked != (el.id == "hide_full_control")) el.click(); }')
        box.wait_for(state='visible')
        run.shot(f'The class change grid for {student.first_name} {student.last_name}', full_page=False)
        run.require(f'{student.username} starts out not in {sec.emailcode()}', not enrolled(student, sec))
        box.check()
        page.locator('#messages', has_text='Added').wait_for()
        run.shot('Ticking a class adds the student', locator=page.locator('#messages'))
        run.check(f'{student.username} is now enrolled in {sec.emailcode()}', enrolled(student, sec))
        box.uncheck()
        page.locator('#messages', has_text='Removed').wait_for()
        run.check('Unticking it removes them again', not enrolled(student, sec))
        if seen:
            run.note('The grid asked: ' + ' / '.join(seen))


@scenario('Rapid checkin', 'Rapid checkin fixed')
def rapid_checkin(run):
    student = user('student4')
    with onsite_rows():
        run.login_as('admin')
        page = run.page
        seen = dialogs(run)
        run.goto(f'{ONSITE}/rapidcheckin')
        run.shot('Rapid check-in', full_page=False)
        before = records(student, 'attended')
        page.fill('#id_target_user', student.last_name)
        option = page.locator('.ui-autocomplete li', has_text=student.first_name).first
        option.wait_for()
        run.shot('Choosing the student from the autocomplete', full_page=False)
        option.click()
        page.locator('input[value="Check-In"]').click()
        page.wait_for_timeout(1500)
        run.check(f'{student.username} gets an "attended" record', records(student, 'attended') == before + 1,
                  f'{before} before, {records(student, "attended")} after')
        run.check('The page says the student was marked as attended',
                  any('marked as attended' in m for m in seen) or 'marked as attended' in page.inner_text('body'),
                  seen)
        run.shot('After checking in', full_page=False)


@scenario('Advanced checkin')
def advanced_checkin(run):
    from esp.accounting.controllers import IndividualAccountingController
    student = user('student5')
    events = ('attended', 'med', 'liab', 'paid')
    # "Paid?" needs the program's line items; without them the check-in fails with an IntegrityError
    with onsite_rows(), program_accounting(program()):
        run.login_as('admin')
        page = run.page
        run.goto(f'{ONSITE}/checkin?userid={student.id}')
        form = page.locator('form[name=checkin]')
        run.shot('Advanced check-in for one student', locator=form)
        for box in events:
            form.locator(f'input[name={box}]').check()
        form.locator('input[value="Check In Student"]').click()
        page.wait_for_load_state()
        run.shot('After checking in', full_page=False)
        run.check('The page confirms the check-in', f'Check-in updated for {student.username}' in
                  page.inner_text('body'))
        run.check('It records attendance, the medical and liability forms and payment',
                  all(records(student, e) for e in events), {e: records(student, e) for e in events})
        run.check('and the student owes nothing', IndividualAccountingController(program(), student).has_paid(in_full=True))


@scenario('Barcode checkin')
def barcode_checkin(run):
    students = [user('student6'), user('student7')]
    with onsite_rows():
        run.login_as('admin')
        page = run.page
        run.goto(f'{ONSITE}/barcodecheckin')
        page.fill('textarea[name=uids]', '\n'.join(str(s.id) for s in students))
        run.shot('Barcode check-in with two IDs typed in', locator=page.locator('#checkinform'))
        before = [records(s, 'attended') for s in students]
        page.locator('#checkinform input[value=Submit]').click()
        page.wait_for_load_state()
        text = page.inner_text('body')
        run.shot('After submitting', full_page=False)
        run.check('Both students get an "attended" record',
                  [records(s, 'attended') for s in students] == [b + 1 for b in before])
        run.check('The page reports two check-ins', 'Checked in 2 students' in text,
                  next((line for line in text.splitlines() if 'Checked in' in line), text[:200]))
        run.manual('Scanning a barcode with a camera (the live scanner box) needs a real device.')


@scenario('Checkout module')
def checkout(run):
    from esp.users.models import Record, RecordType
    student = user('student8')
    with onsite_rows():
        Record.objects.create(user=student, program=program(), event=RecordType.objects.get(name='attended'))
        run.login_as('admin')
        page = run.page
        seen = dialogs(run)
        run.goto(f'{ONSITE}/checkout?user={student.id}')
        run.shot(f'Checking out {student.first_name} {student.last_name}', full_page=False)
        page.locator('#checkoutform [type=submit]').first.click()
        page.wait_for_load_state()
        run.check('Checking out records it', records(student, 'checked_out') == 1, records(student, 'checked_out'))
        run.check('and the student is no longer checked in', not program().isCheckedIn(student))
        run.check('The page says so', any('Successfully checked out' in m for m in seen)
                  or 'Successfully checked out' in page.inner_text('body'), seen)
        run.shot('After checking out', full_page=False)


@scenario('Attendance > General stats', 'Attendance > Timeslot stats', 'Attendance > Section attendance',
          'Section attendance (/teacherreg → scroll down → "student list options" → section 1 → attendance) > '
          'Onsite version')
def attendance(run):
    from esp.program.models import ClassSection
    sec = ClassSection.objects.get(id=2)
    ts = sec.get_meeting_times()[0]
    student = sec.students().order_by('id').first()
    # The timeslot page shows who is attending at the end of the timeslot, and attendance only lasts for today
    with onsite_rows(), timeslot_now(ts):
        run.login_as('admin')
        page = run.page
        run.goto(f'{ONSITE}/section_attendance/{ts.id}?secid={sec.id}')
        run.shot(f'Section attendance for {sec.emailcode()}', full_page=False)
        box = page.locator(f'input[name=attending][data-username="{student.username}"]')
        with page.expect_response(lambda r: 'ajaxstudentattendance' in r.url):
            box.check()
        run.shot(f'Marking {student.username} as attending', full_page=False)
        attended = sec.students(verbs=['Attended']).filter(id=student.id).exists()
        run.check(f'{student.username} is recorded as attending {sec.emailcode()}', attended)
        run.check('and as checked in to the program', program().isCheckedIn(student))

        run.goto(f'{ONSITE}/attendance')
        run.shot('Attendance: general stats')
        run.goto(f'{ONSITE}/attendance/{ts.id}')
        # The first table has the numbers checked in, enrolled and attending
        counts = page.locator('table', has_text='Attending Classes').first.locator('td').all_inner_texts()
        run.check('The timeslot page counts one student attending', counts[-1:] == ['1'], counts)
        run.shot(f'Attendance for the {ts.short_description} timeslot')
        # Clicking removes .collapsed, so collect the buttons with a selector that clicking doesn't change
        for button in page.locator('button.accordion-button').all():
            button.click()
        page.wait_for_timeout(400)
        run.shot('The same page with its lists opened')
        lists = page.locator('button.accordion-button').evaluate_all(
            """bs => Object.fromEntries(bs.map(b => [b.innerText.trim(),
                document.querySelector(b.dataset.bsTarget)?.innerText || '']))""")
        checked_in = next((v for k, v in lists.items() if k.startswith('Students Checked In Between')), '')
        missing = next((v for k, v in lists.items() if 'But Not Attending' in k), student.username)
        run.check(f'It lists {student.username} as checked in, and not as missing class',
                  student.username in checked_in and student.username not in missing, lists)


@scenario('Section attendance (/teacherreg → scroll down → "student list options" → section 1 → attendance) > '
          'Teacher version')
def teacher_section_attendance(run):
    from esp.program.models import ClassSection
    from esp.users.models import Record, RecordType
    sec = ClassSection.objects.get(id=1)
    teacher = sec.parent_class.get_teachers()[0]
    student = sec.students().order_by('id').first()
    with onsite_rows():
        # The teacher pages first ask for the required acknowledgement
        Record.objects.create(user=teacher, program=program(), event=RecordType.objects.get(name='teacheracknowledgement'))
        run.login_as(teacher.username)
        page = run.page
        run.goto(f'/teach/{PROG}/teacherreg')
        page.locator(f'button.class-toggle[data-bs-target="#class-details-{sec.parent_class.id}"]').click()
        # Every class row has a "#student_links" menu; use the one holding this section's attendance link
        link = page.locator(f'a[href$="/section_attendance/{sec.id}"]')
        menu = page.locator('#student_links', has=link)
        toggle = menu.locator('button.dropdown-toggle')
        parent = menu.locator('button.dropdown-item-parent', has_text=f'Section {sec.index()}')
        toggle.click()
        parent.click()
        page.wait_for_timeout(300)
        run.check(f'Clicking "Section {sec.index()}" opens its submenu (needed on touch screens)', link.is_visible())
        if not link.is_visible():
            if not menu.locator('> ul.dropdown-menu').is_visible():
                toggle.click()
            parent.hover()
        run.shot('The "Student list options" menu on the teacher registration page', full_page=False)
        with run.context.expect_page() as tab:
            link.click()
        attendance_page = tab.value
        attendance_page.wait_for_load_state()
        admin_page, run.page = run.page, attendance_page
        try:
            run.shot('The attendance page it opens')
            box = attendance_page.locator(f'input[name=attending][data-username="{student.username}"]')
            with attendance_page.expect_response(lambda r: 'ajaxstudentattendance' in r.url):
                box.check()
            run.check(f'Ticking {student.username} records them as attending',
                      sec.students(verbs=['Attended']).filter(id=student.id).exists())
            run.shot('After marking a student as attending', full_page=False)
        finally:
            run.page = admin_page


@scenario('Teacher checkin', 'Teacher checkin > Resource checkout')
def teacher_checkin(run):
    from esp.program.models import ClassSection
    from esp.resources.models import Resource, ResourceType
    sec = ClassSection.objects.get(id=3)
    teacher = sec.parent_class.get_teachers()[0]
    # Check-in buttons only work on the day of the timeslot
    with onsite_rows(), new_rows_removed(Resource, ResourceType), timeslots_today(*sec.get_meeting_times()):
        projector = ResourceType.objects.create(name='Release check projector', program=program())
        for ts in sec.get_meeting_times():
            Resource.objects.create(name='Release check projector 1', res_type=projector, event=ts)
        run.login_as('admin')
        page = run.page
        run.goto(f'{ONSITE}/teachercheckin')
        run.shot('Teacher check-in')
        run.goto(f'{ONSITE}/missingteachers?start={sec.get_meeting_times()[0].id}')
        run.shot('Teachers for one timeslot', full_page=False)
        button = page.locator(f'input.checkin[data-username="checkin_{teacher.username}"]').first
        with page.expect_response(lambda r: 'ajaxteachercheckin' in r.url):
            button.click()
        run.check(f'Checking in {teacher.username} records it', records(teacher, 'teacher_checked_in') == 1,
                  records(teacher, 'teacher_checked_in'))
        run.shot('After checking in a teacher', full_page=False)

        page.locator('td.section-detail-header', has_text=sec.emailcode()).first.click()
        details = page.locator(f'tr[data-sec-id="{sec.emailcode()}"] .section-detail')
        with page.expect_response(lambda r: 'getavailableequipment' in r.url):
            details.locator('button.add-assignment').click()
        details.locator('form.assignment-form select[name=resource]').first.select_option(label='Release check projector 1')
        with page.expect_response(lambda r: 'newassignment' in r.url):
            details.locator('form.assignment-form [type=submit]').first.click()
        from esp.resources.models import ResourceAssignment
        out = ResourceAssignment.objects.filter(resource__name='Release check projector 1', target=sec)
        run.check('Checking out the projector to the section records an unreturned assignment',
                  out.exists() and not out.filter(returned=True).exists(), list(out.values('returned')))
        run.shot('The projector checked out to the section', full_page=False)
        checkbox = details.locator('input[id^=returned-]').first
        with page.expect_response(lambda r: 'editassignment' in r.url):
            checkbox.check()
        run.check('Ticking "returned" marks it returned', out.filter(returned=False).count() == 0,
                  list(out.values('returned')))


@scenario('Teacher checkin > Custom teacher text (with template override)')
def teacher_text(run):
    from django.template.loader import render_to_string
    from esp.program.models import ClassSection
    from esp.utils.models import TemplateOverride
    name = 'program/modules/teachercheckinmodule/teachertext.txt'
    sec = ClassSection.objects.get(id=3)
    with new_rows_removed(TemplateOverride):
        run.login_as('admin')
        page = run.page
        run.goto(f'{ONSITE}/missingteachers?start={sec.get_meeting_times()[0].id}')
        texts = page.locator('input.text').evaluate_all('els => els.map(e => e.disabled)')
        run.shot('The text buttons on the teacher check-in page', full_page=False)
        run.note(f'{len(texts)} text buttons; {sum(texts)} disabled (they need Twilio settings and a phone number).')
        run.goto('/admin/utils/templateoverride/add/')
        page.fill('#id_name', name)
        page.fill('#id_content', 'Release check: your {{ one }} class starts soon.')
        page.locator('input[name=_save]').click()
        page.wait_for_load_state()
        text = render_to_string(name, {'one': 'SplashDev', 'sec': sec})
        run.check('With the override, the teacher text uses it', text.strip() == 'Release check: your SplashDev class '
                  'starts soon.', text)
        run.manual('Sending a text needs Twilio settings: send one to a teacher and check it uses the override.')
