"""Student registration for the seeded Splash Dev program. Most scenarios use a new student made for the
run; the users, registrations, modules and other rows they add or change are put back when each one ends."""

import json
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal

from scenarios import scenario
from scenarios.program_management import PROG, class_by_code, flush_cache, program
from scenarios.support import modules_enabled, new_rows_removed, program_accounting, tags_set, temp_student
from scenarios.teacher_reg import submit

LEARN = f'/learn/{PROG}'


def section(code):
    from esp.program.models import ClassSection
    return next(s for s in ClassSection.objects.filter(parent_class__parent_program=program()) if s.emailcode() == code)


def enrolled(who, sec):
    return sec.students().filter(id=who.id).exists()


def reg_rows():
    """The tables student registration adds to."""
    from esp.program.models import StudentRegistration
    from esp.users.models import Record
    return new_rows_removed(Record, StudentRegistration)


@contextmanager
def classes_changed(changes):
    """Change fields of classes (by email code) while the block runs, e.g. {'S9': {'grade_min': 11}}."""
    from esp.program.models import ClassSubject
    prog = program()
    saved = {}
    for code, fields in changes.items():
        cls = class_by_code(prog, code)
        saved[cls.id] = {f: getattr(cls, f) for f in fields}
        ClassSubject.objects.filter(id=cls.id).update(**fields)
    flush_cache()
    try:
        yield
    finally:
        for cls_id, fields in saved.items():
            ClassSubject.objects.filter(id=cls_id).update(**fields)
        flush_cache()


@scenario('Student registration > Profile')
def profile(run):
    from esp.program.models import RegistrationProfile
    prog = program()
    with temp_student('relstudent', prog, profile=False) as student:
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentreg')
        form = page.locator('form:has([name=profile_page])')
        run.check('A new student is shown the profile form first', form.count() == 1)
        run.check('Their email address is filled in', form.locator('[name=e_mail]').input_value() == student.email,
                  form.locator('[name=e_mail]').input_value())
        fill = {'address_street': '1 Release Way', 'address_city': 'Cambridge', 'address_zip': '02139',
                'phone_cell': '(201) 555-0123', 'guard_first_name': 'Guardian', 'guard_last_name': 'Release',
                'guard_phone_day': '(201) 555-0124'}
        for name, value in fill.items():
            form.locator(f'[name={name}]').fill(value)
        form.locator('[name=address_state]').select_option('MA')
        for part in ('dob_0', 'dob_1', 'dob_2'):
            form.locator(f'[name={part}]').select_option(index=2)
        form.locator('[name=graduation_year]').select_option(index=2)
        form.get_by_role('button', name='Use my parents as my emergency contact').click()
        run.shot('The student profile filled in, with the parent copied in as emergency contact')
        submit(run, form.locator('[type=submit]').last)
        saved = RegistrationProfile.objects.filter(user=student, program=prog).first()
        run.check('Submitting saves a profile with student info for Splash Dev', saved and saved.student_info)
        run.check('and the emergency contact copied from the parent', saved and saved.contact_emergency
                  and saved.contact_emergency.first_name == 'Guardian',
                  saved and saved.contact_emergency and saved.contact_emergency.first_name)
        run.shot('Where submitting leads', full_page=False)


@scenario('Student registration > Catalog', 'Student registration > Catalog > Class length, difficulty, and status filters',
          'Student registration > Empty categories are now hidden in the catalog')
def catalog(run):
    from esp.program.models import ClassSection
    prog = program()
    s9, h3, m7 = (class_by_code(prog, c) for c in ('S9', 'H3', 'M7'))
    m7s = m7.get_sections()[0]
    status = m7s.registration_status
    # Science's only class (S9) is for grades 11-12 only, H3 is harder, M7 is closed
    with temp_student('relstudent', prog, grade=8) as student, \
            classes_changed({'S9': {'grade_min': 11, 'grade_max': 12}, 'H3': {'hardness_rating': '****'}}):
        ClassSection.objects.filter(id=m7s.id).update(registration_status=10)
        flush_cache()
        try:
            run.login_as(student.username)
            page = run.page
            run.goto(f'{LEARN}/catalog')

            def shown(cls):
                return page.locator(f'#class_{cls.id}').is_visible()

            grade = page.locator('#grade_filter').input_value()
            run.note(f'The grade filter starts on "{grade}" for this grade 8 student (grade in the program\'s year).')
            run.shot('The catalog as a grade 8 student')
            page.locator('#grade_filter').select_option('8')
            run.check('Filtering to grade 8 hides S9 (grades 11-12)', not shown(s9))
            wrapper = page.locator(f'div.cat_wrapper[data-category="{s9.category_id}"]')
            link = page.locator(f'a[data-category="{s9.category_id}"]')
            run.check('and hides the Science category, now empty', not wrapper.is_visible())
            run.check('and greys out its jump link', 'disabled' in (link.first.get_attribute('class') or ''))
            run.shot('Grade 8: Science is hidden and its jump link greyed out', full_page=False)

            page.locator('#grade_filter').select_option(index=0)
            options = page.locator('#difficulty_filter option').evaluate_all('os => os.map(o => [o.value, o.text])')
            hard = next((v for v, t in options if v.startswith('****') or '****' in t), None)
            run.check('The difficulty filter offers the difficulties', len(options) > 1, options)
            run.check('with real labels (without the teacherreg_difficulty_choices tag they are placeholders)',
                      not any("Shouldn't Appear" in t for _, t in options), [t for _, t in options])
            if hard:
                page.locator('#difficulty_filter').select_option(hard)
                run.check('Choosing the hardest shows H3 and hides the rest', shown(h3) and not shown(m7))
                run.shot('Difficulty filter on the hardest level', full_page=False)
                page.locator('#difficulty_filter').select_option(index=0)
            durations = page.locator('#duration_filter option').evaluate_all('os => os.map(o => o.value)')
            run.note(f'Class length options: {durations} (every seeded class is the same length).')
            page.locator('#status_filter').select_option('open')
            run.check('"Open" hides the closed class M7', not shown(m7) and shown(h3))
            page.locator('#status_filter').select_option('closed')
            run.check('"Closed" shows only M7', shown(m7) and not shown(h3))
            colour = page.locator('#status_filter').evaluate('s => getComputedStyle(s).backgroundColor')
            run.check('A filter that is in use is tinted', colour not in ('rgba(0, 0, 0, 0)', 'rgb(255, 255, 255)'), colour)
            run.shot('Status filter on "closed"', full_page=False)
        finally:
            ClassSection.objects.filter(id=m7s.id).update(registration_status=status)
            flush_cache()


@scenario('Student registration > Standard (first come, first served) class reg signup')
def fcfs(run):
    from esp.users.models import Record
    prog = program()
    x1 = section('X1s1')
    slot = x1.get_meeting_times()[0]
    with temp_student('relstudent', prog) as student, reg_rows():
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentreg')
        run.shot('Student registration with an empty schedule')
        run.goto(f'{LEARN}/fillslot/{slot.id}')
        run.shot(f'Classes in {slot.short_description}')
        submit(run, page.locator(f'#prereg_{x1.id} button[type=submit], form:has([name=section_id][value="{x1.id}"]) '
                                 '[type=submit]').first)
        run.check(f'Adding X1 enrolls {student.username}', enrolled(student, x1))
        run.shot('The schedule after adding X1', full_page=False)
        submit(run, page.locator('#confirmbutton'))
        run.check('Confirming records it', Record.objects.filter(user=student, program=prog,
                                                                 event__name='reg_confirmed').exists())
        run.shot('After confirming')
        run.goto(f'{LEARN}/studentreg')
        page.locator('a.remove').first.click()
        dialog = page.locator('.modal.show .modal-content')
        dialog.wait_for()
        run.shot('[remove] asks first', locator=dialog)
        submit(run, dialog.get_by_role('button', name='Remove class'))
        run.check('Confirming the removal takes the student out of X1 again', not enrolled(student, x1))


@scenario('Student registration > Student acknowledgment module')
def acknowledgement(run):
    from esp.users.models import Record
    prog = program()
    with temp_student('relstudent', prog) as student, reg_rows(), modules_enabled(prog, 'StudentAcknowledgementModule'):
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentreg')
        run.check('With the module on, registration asks for the acknowledgement first',
                  page.locator('#id_acknowledgement').count() == 1)
        run.shot('The student acknowledgement')
        page.locator('#id_acknowledgement').check()
        submit(run, page.locator('form:has(#id_acknowledgement) [type=submit]'))
        run.check('Submitting records it', Record.objects.filter(user=student, program=prog,
                                                                 event__name='studentacknowledgement').exists())
        run.shot('Where submitting leads', full_page=False)


@scenario('Student registration > Student onsite webapp > Schedule', 'Student registration > Student onsite webapp > Map',
          'Student registration > Student onsite webapp > Section details',
          'Student registration > Student onsite webapp > Catalog',
          'Student registration > Student onsite webapp > Class changes',
          'Student registration > Student onsite webapp > Student survey')
def student_onsite(run):
    from django.contrib.auth.models import Group
    from esp.program.models import RegistrationType, StudentRegistration
    from esp.users.models import Permission, Record, RecordType
    prog = program()
    x1, h3 = section('X1s1'), section('H3s1')
    slot = x1.get_meeting_times()[0]
    with temp_student('relstudent', prog) as student, reg_rows(), new_rows_removed(Permission):
        # The seed has no Student/Webapp deadline; rooms only show once the student is checked in
        Permission.objects.create(permission_type='Student/Webapp', role=Group.objects.get(name='Student'),
                                  program=prog)
        StudentRegistration.objects.create(user=student, section=x1,
                                           relationship=RegistrationType.objects.get(name='Enrolled', category='student'))
        Record.objects.create(user=student, program=prog, event=RecordType.objects.get(name='attended'))
        flush_cache()
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentonsite')
        run.check('The schedule lists X1 and its room', x1.parent_class.title in page.inner_text('body')
                  and 'Room 101' in page.inner_text('body'))
        run.shot('The student onsite schedule')
        run.check('There is no map tab (it needs a Google Maps key and the program_center tag)',
                  page.locator('a[href$="onsitemap"]').count() == 0)
        run.manual('With GOOGLE_MAPS_EMBED_KEY and the program_center tag set, open the map tab on a phone.')
        run.goto(f'{LEARN}/onsitedetails/{x1.id}')
        run.shot('Details for X1')
        run.goto(f'{LEARN}/onsitecatalog/{slot.id}')
        run.shot(f'The onsite catalog for {slot.short_description}')
        form = page.locator(f'form:has([name=section_id][value="{h3.id}"])')
        run.require('H3 can be added from the onsite catalog', form.count() > 0)
        submit(run, form.locator('[type=submit]').first)
        run.shot('Adding H3, which clashes with X1')
        replace = page.locator('form:has([name=force_replace]) [type=submit], button:has-text("Replace")')
        if replace.count():
            submit(run, replace.first)
        run.check('Confirming swaps X1 for H3', enrolled(student, h3) and not enrolled(student, x1))
        run.check('and records the change as made in the webapp', StudentRegistration.objects.filter(
            user=student, section=h3, relationship__name='Onsite/Webapp').exists())
        run.shot('The schedule after the change', full_page=False)
        run.goto(f'{LEARN}/onsitesurvey')
        run.shot('The student survey in the webapp')


@scenario('Student registration > Student lottery (phase zero)')
def phase_zero(run):
    from esp.program.models import PhaseZeroRecord
    prog = program()
    with temp_student('relstudent', prog) as first, temp_student('relstudent2', prog) as second, \
            modules_enabled(prog, 'StudentRegPhaseZero', 'StudentRegPhaseZeroManage'), new_rows_removed(PhaseZeroRecord):
        run.login_as(first.username)
        page = run.page
        run.goto(f'{LEARN}/studentreg')
        run.check('With the lottery on, registration starts at the lottery page', page.locator('#submit_form').count() == 1)
        run.shot('The program lottery page')
        submit(run, page.locator('#submit_form [type=submit]'))
        ticket = PhaseZeroRecord.objects.filter(program=prog, user=first).first()
        run.check(f'"Create New Lottery Ticket" gives {first.username} a ticket', ticket is not None)
        run.shot('After making a ticket')
        mail = [m for m in run.emails() if first.email in str(m.get('To', ''))]
        run.check('and emails a confirmation', mail, [m.get('To') for m in run.emails()])

        run.login_as(second.username)
        page = run.page
        run.goto(f'{LEARN}/studentregphasezero')
        page.locator('#student_username').press_sequentially(first.username, delay=50)
        option = page.locator('.ui-autocomplete li', has_text=first.username).first
        option.wait_for()
        run.shot('Joining another student\'s ticket: the username autocomplete', full_page=False)
        option.click()
        submit(run, page.locator('form[name=addstudent] [type=submit]'))
        run.check(f'{second.username} joins the same ticket', ticket and ticket.user.filter(id=second.id).exists())
        run.shot('After joining the ticket')

        run.login_as('admin')
        run.goto(f'/manage/{PROG}/phasezero')
        row = run.page.locator('tr', has=run.page.locator('td', has_text='10')).filter(has_not_text='%').first
        run.check('The lottery statistics count both grade-10 students', row.inner_text().split()[:2] == ['10', '2'],
                  row.inner_text())
        run.shot('The lottery management page')
        run.note('The lottery_flow scenario runs this lottery and checks the winner and the loser.')


def twophase_rows():
    """The tables two-phase registration adds to."""
    from esp.program.models import StudentRegistration, StudentSubjectInterest
    from esp.users.models import Record
    return new_rows_removed(Record, StudentRegistration, StudentSubjectInterest)


def catalog_entry(page, sec):
    """The two-phase catalog's entry for sec's class, once the catalog has loaded."""
    page.locator('#catalog-loading').wait_for(state='hidden')
    return page.locator('.catalog-entry', has=page.locator('.catalog-entry-title',
                                                            has_text=sec.parent_class.emailcode() + ':'))


@scenario('Student registration > Class lottery signup')
def class_lottery(run):
    """The class lottery in two-phase student registration (StudentRegTwoPhase). The older
    LotteryStudentRegModule isn't covered; see #6340."""
    from esp.program.models import StudentRegistration, StudentSubjectInterest
    from esp.users.models import Record
    prog = program()
    x1, h3 = section('X1s1'), section('H3s1')
    slot = x1.get_meeting_times().order_by('start')[0]
    with temp_student('relstudent', prog) as student, twophase_rows(), \
            modules_enabled(prog, 'StudentRegTwoPhase'):
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentreg2phase')
        run.shot('The two-phase registration page')

        # Phase 1: star classes
        run.goto(f'{LEARN}/mark_classes')
        for sec in (x1, h3):
            catalog_entry(page, sec).locator('a.star').click()
        run.shot('Phase 1: X1 and H3 starred', full_page=False)
        submit(run, page.locator('.save-button input.save'))
        starred = set(StudentSubjectInterest.valid_objects().filter(user=student)
                      .values_list('subject_id', flat=True))
        run.check('Saving phase 1 stores both starred classes',
                  starred == {x1.parent_class_id, h3.parent_class_id}, sorted(starred))

        # Phase 2: rank X1 first in its time block
        run.goto(f'{LEARN}/rank_classes/{slot.id}')
        catalog_entry(page, x1).locator('button').first.click()
        run.shot("Phase 2: X1 set as the first choice for its time block", full_page=False)
        submit(run, page.locator('.save-button input.save'))
        regs = StudentRegistration.valid_objects().filter(user=student)
        run.check('Saving phase 2 stores X1 as the first priority',
                  regs.filter(section=x1, relationship__name='Priority/1').exists(),
                  list(regs.values_list('section_id', 'relationship__name')))

        run.goto(f'{LEARN}/studentreg2phase')
        row = page.locator('#program_form tr', has_text=x1.parent_class.title)
        run.check("Coming back, the page lists X1 under its time block's choices", row.count() > 0)
        run.shot('Coming back to the two-phase registration page')

        submit(run, page.locator('form[action$="confirm_registration"] [type=submit]'))
        run.check('"Send Me a Confirmation Email" records the registration as done',
                  Record.objects.filter(user=student, event__name='twophase_reg_done', program=prog).exists())
        run.shot('After "Send Me a Confirmation Email"')


def lunch_form(run, slots, enforce, autocorrect=False, include_conditions=False):
    """Saves /manage/<prog>/lunch_constraints with these lunch timeslots, generating constraints."""
    run.login_as('admin')
    page = run.page
    run.goto(f'/manage/{PROG}/lunch_constraints')
    for box in page.locator('input[name=timeslots]').all():
        box.set_checked(int(box.get_attribute('value')) in [s.id for s in slots])
    page.locator('#id_generate_constraints').check()
    page.locator('#id_enforce').set_checked(enforce)
    page.locator('#id_autocorrect').set_checked(autocorrect)
    page.locator('#id_include_conditions').set_checked(include_conditions)
    submit(run, page.locator('form:has(#id_enforce) [type=submit]'))


def shown_once(run, text):
    copies = run.page.get_by_text(text).count()
    run.check(f'The message "{text}…" is shown once', copies == 1, f'shown {copies} times')


def pick_lunch(run, value):
    page = run.page
    run.goto(f'{LEARN}/select_lunch')
    page.locator(f'input[name=day0-timeslot][value="{value}"]').check()
    submit(run, page.locator('form[action$="select_lunch"] [type=submit]'))


@scenario('Student registration > Lunch constraints')
def lunch(run):
    from esp.program.models import (BooleanExpression, BooleanToken, ClassCategories, ClassSection, ClassSubject,
                                    ScheduleConstraint)
    from esp.users.models import Record
    prog = program()
    a4, h3 = section('A4s1'), section('H3s1')
    morning, noon = a4.get_meeting_times()[0], h3.get_meeting_times()[0]
    added = new_rows_removed(ClassCategories, ClassSubject, ClassSection, BooleanExpression, BooleanToken,
                             ScheduleConstraint)
    with temp_student('relstudent', prog) as student, reg_rows(), added, modules_enabled(prog, 'StudentLunchSelection'):
        a4.preregister_student(student)
        lunch_form(run, [morning, noon], enforce=True)
        run.shot(f'Lunch constraints saved: {morning.short_description} and {noon.short_description} as lunch, enforced')
        lunches = ClassSection.objects.filter(parent_class__parent_program=prog, parent_class__category__is_lunch=True)
        run.check('Saving makes a lunch section in each lunch timeslot',
                  sorted(t.id for s in lunches for t in s.meeting_times.all()) == sorted([morning.id, noon.id]))
        run.check('and an enforced constraint', ScheduleConstraint.objects.filter(program=prog, enforce=True).exists())

        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentreg')
        run.check('Registration sends a student with no lunch period to the (required) lunch page',
                  page.locator('input[name=day0-timeslot]').count() > 0)
        run.shot(f'{student.username} has A4 in {morning.short_description} and no lunch yet: registration opens on the lunch page')
        run.goto(f'{LEARN}/fillslot/{noon.id}')
        submit(run, page.locator(f'form:has([name=section_id][value="{h3.id}"]) [type=submit]').first)
        run.check(f'Enforced: adding H3 in {noon.short_description}, the last free lunch slot, is refused',
                  not enrolled(student, h3))
        shown_once(run, 'no way to choose a lunch period')
        run.shot('Adding H3 is refused')

        run.goto(f'{LEARN}/select_lunch')
        run.shot('The lunch selection page')
        pick_lunch(run, noon.id)
        noon_lunch = lunches.filter(meeting_times=noon).first()
        run.check(f'Choosing {noon.short_description} enrolls the student in that lunch section',
                  noon_lunch and enrolled(student, noon_lunch))
        run.check('and records the lunch choice', Record.objects.filter(user=student, program=prog,
                                                                         event__name='lunch_selected').exists())
        pick_lunch(run, -1)
        run.check('Enforced: declining lunch afterwards is refused', noon_lunch and enrolled(student, noon_lunch))
        shown_once(run, 'You need to choose a lunch period')
        run.shot('Declining lunch is refused')

        lunch_form(run, [morning, noon], enforce=False)
        run.login_as(student.username)
        page = run.page
        pick_lunch(run, -1)
        run.check('Not enforced: declining lunch works', not enrolled(student, noon_lunch))
        run.goto(f'{LEARN}/fillslot/{noon.id}')
        submit(run, page.locator(f'form:has([name=section_id][value="{h3.id}"]) [type=submit]').first)
        run.check('and so does adding H3', enrolled(student, h3))
        run.goto(f'{LEARN}/studentreg')
        run.shot('Not enforced: the schedule warns instead')


@scenario('Student registration > Lunch constraints',
          title='Lunch constraints with "include conditions" and "autocorrect" ticked')
def lunch_autocorrect(run):
    from esp.program.models import (BooleanExpression, BooleanToken, ClassCategories, ClassSection, ClassSubject,
                                    ScheduleConstraint)
    prog = program()
    morning_class, noon_class, late_class = section('X2s1'), section('X1s1'), section('S9s1')
    noon, late = noon_class.get_meeting_times()[0], late_class.get_meeting_times()[0]
    added = new_rows_removed(ClassCategories, ClassSubject, ClassSection, BooleanExpression, BooleanToken,
                             ScheduleConstraint)

    def add_late_class():
        run.goto(f'{LEARN}/fillslot/{late.id}')
        submit(run, run.page.locator(f'form:has([name=section_id][value="{late_class.id}"]) [type=submit]').first)

    with temp_student('relstudent', prog) as student, reg_rows(), added:
        morning_class.preregister_student(student)
        lunch_form(run, [noon], enforce=True, autocorrect=True, include_conditions=True)
        constraint = ScheduleConstraint.objects.filter(program=prog).first()
        run.check('The constraint is saved as enforced and autocorrecting',
                  constraint and constraint.enforce and constraint.autocorrect)
        run.shot(f'{noon.short_description} as lunch, with "enforce", "autocorrect" and "include conditions" ticked')
        lunch_section = ClassSection.objects.get(parent_class__parent_program=prog, parent_class__category__is_lunch=True)

        run.login_as(student.username)
        run.goto(f'{LEARN}/studentreg')
        run.check('With only a morning class, the student isn\'t told to choose a lunch period',
                  run.page.get_by_text('choose a lunch period').count() == 0)
        run.shot(f'{student.username} has only a morning class, so no lunch is needed')

        add_late_class()
        run.check('Adding an afternoon class works', enrolled(student, late_class))
        run.check('and adds the lunch period too', enrolled(student, lunch_section))
        run.check('The page says a lunch period was added',
                  run.page.get_by_text('We updated your schedule').count() == 1, run.page.url)
        run.shot('Classes before and after lunch: the lunch period was added automatically')

        lunch_section.unpreregister_student(student)
        late_class.unpreregister_student(student)
        noon_class.preregister_student(student)
        flush_cache()
        add_late_class()
        run.check('With a class in the only lunch period, adding the afternoon class is refused',
                  not enrolled(student, late_class))
        shown_once(run, 'no way to choose a lunch period')
        run.shot('No lunch period is free, so the afternoon class is refused')


# Fake keys in Stripe's format: they pass the module's setup check, but no charge can be made with them
STRIPE_KEYS = json.dumps({'publishable_key': 'pk_test_' + 'R' * 24, 'secret_key': 'sk_test_' + 'R' * 24})


@contextmanager
def paying_program(prog):
    """Accounts, a $20 admission, optional items, a $5 sibling discount and the Stripe module, while the block runs."""
    from esp.accounting.controllers import ProgramAccountingController
    from esp.accounting.models import FinancialAidGrant
    from esp.program.models import FinancialAidRequest, SplashInfo
    with program_accounting(prog, cost=20), new_rows_removed(SplashInfo, FinancialAidRequest, FinancialAidGrant), \
            modules_enabled(prog, 'StudentExtraCosts', 'CreditCardModule_Stripe'), \
            tags_set({'stripe_settings': STRIPE_KEYS, 'sibling_discount': None}, prog):
        ProgramAccountingController(prog).setup_lineitemtypes(
            20, optional_items=[('Release T-shirt', 15, 1), ('Release lunch', 4, 3)],
            select_items=[('Release photo', [('Digital', 5), ('Print', 8)])])
        flush_cache()
        yield


def item(prog, text):
    from esp.accounting.models import LineItemType
    return LineItemType.objects.get(program=prog, text=text)


def accounts(prog, student):
    from esp.accounting.controllers import IndividualAccountingController
    return IndividualAccountingController(prog, student)


def amount_shown(run):
    """The 'Amount Due' figure on the credit card page."""
    import re
    row = run.page.locator('tr', has_text='Amount Due').last
    found = re.search(r'\$\s*(-?[\d,]+\.\d\d)', row.inner_text()) if row.count() else None
    return Decimal(found.group(1).replace(',', '')) if found else None


@scenario('Student registration > Credit cards and extra costs (see Stripe\'s test cards documentation)',
          'Student registration > Credit cards and extra costs (see Stripe\'s test cards documentation) > '
          'Extra cost selections can now be modified after paying',
          'Student registration > Credit cards and extra costs (see Stripe\'s test cards documentation) > Sibling discount')
def payments(run):
    prog = program()
    with temp_student('relstudent', prog) as student, reg_rows(), paying_program(prog):
        prog.sibling_discount = 5
        section('X1s1').preregister_student(student)
        shirt, lunch, photo = item(prog, 'Release T-shirt'), item(prog, 'Release lunch'), item(prog, 'Release photo')
        sibling = accounts(prog, student).default_siblingdiscount_lineitemtype()
        print_option = photo.lineitemoptions_set.get(description='Print')
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/extracosts')
        run.shot('The extra costs page')
        page.locator(f'[name="{shirt.id}-cost"]').check()
        page.locator(f'[name="{lunch.id}-count"]').fill('2')
        page.locator(f'[name="multi{photo.id}-option"][value="{print_option.id}"]').check()
        page.locator(f'[name="{sibling.id}-siblingdiscount"][value=True]').check()
        page.locator(f'[name="{sibling.id}-siblingname"]').fill('Sibling Release')
        run.shot('T-shirt, two lunches, a printed photo and the sibling discount chosen', full_page=False)
        submit(run, page.locator('form:has([name$="-siblingname"]) [type=submit]'))
        iac = accounts(prog, student)
        # $20 admission + $15 + 2 x $4 + $8, less the $5 sibling discount
        run.check('The balance is the admission, the items chosen and the sibling discount: $46',
                  iac.amount_due() == Decimal('46'), iac.amount_due())
        run.check('The sibling discount is recorded', iac.amount_siblingdiscount() == Decimal('5'),
                  iac.amount_siblingdiscount())

        run.goto(f'{LEARN}/payonline')
        run.check('The credit card page shows the same amount due', amount_shown(run) == iac.amount_due(), amount_shown(run))
        run.shot('The credit card page before paying')
        run.manual('Pay with one of Stripe\'s test cards (this run has no Stripe keys, so no card is charged).')

        # Stands in for a successful card payment
        iac.submit_payment(iac.amount_due(), transaction_id='release-check')
        run.check('After paying, the student has paid in full', accounts(prog, student).has_paid(in_full=True))
        run.goto(f'{LEARN}/extracosts')
        run.check('Paid students can come back to the extra costs page', page.locator(f'[name="{lunch.id}-count"]').count() == 1)
        run.shot('The extra costs page after paying')
        page.locator(f'[name="{lunch.id}-count"]').fill('3')
        submit(run, page.locator('form:has([name$="-siblingname"]) [type=submit]'))
        iac = accounts(prog, student)
        run.check('Adding a third lunch after paying leaves $4 to pay', iac.amount_due() == Decimal('4'), iac.amount_due())
        run.goto(f'{LEARN}/payonline')
        run.check('and the credit card page asks for $4', amount_shown(run) == Decimal('4'), amount_shown(run))
        run.shot('The credit card page after changing the items')


@scenario('Student registration > Financial aid application',
          'Student registration > Financial aid application > Review aid requests at /admin/{one}/{two}/finaidapprove/.',
          'Student registration > Financial aid application > Check that the amount the student owes (e.g. on the '
          'student schedule) is consistent with the program costs, extra costs selected by the student, and the '
          'financial aid grant.',
          'Student registration > Credit cards and extra costs (see Stripe\'s test cards documentation) > '
          'Credit card payments work with partial financial aid')
def finaid(run):
    from esp.accounting.models import FinancialAidGrant
    from esp.program.models import FinancialAidRequest
    prog = program()
    with temp_student('relstudent', prog) as student, reg_rows(), paying_program(prog), \
            modules_enabled(prog, 'FinancialAidAppModule', 'FinAidApproveModule'):
        section('X1s1').preregister_student(student)
        shirt = item(prog, 'Release T-shirt')
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/extracosts')
        page.locator(f'[name="{shirt.id}-cost"]').check()
        submit(run, page.locator('form:has([name$="-cost"]) [type=submit]'))

        run.goto(f'{LEARN}/finaid')
        run.shot('The financial aid application')
        page.locator('[name=household_income]').fill('30000')
        page.locator('[name=extra_explaination]').fill('Release check application.')
        submit(run, page.locator('[name=submitform][value=Complete]'))
        app = FinancialAidRequest.objects.filter(user=student, program=prog).first()
        run.check('Completing the form saves a finished request', app and app.done and app.household_income == '30000',
                  app and (app.done, app.household_income))
        mail = [m for m in run.emails() if 'applied for Financial Aid' in str(m.get('Subject', ''))]
        run.check('and emails the directors', mail)
        if mail:
            run.show_email(mail[-1], 'The email to the directors')

        run.login_as('admin')
        page = run.page
        run.goto(f'/manage/{PROG}/finaidapprove')
        run.shot('The financial aid approval page')
        page.locator(f'[name=user][value="{student.id}"]').check()
        page.locator('[name=amount_max_dec]').fill('0')
        page.locator('[name=percent]').fill('50')
        submit(run, page.locator('form:has([name=percent]) [type=submit]'))
        run.shot('After approving the request at 50%')
        grant = FinancialAidGrant.objects.filter(request=app).first()
        run.check('Approving makes a 50% grant', grant and grant.percent == 50, grant and grant.percent)

        iac = accounts(prog, student)
        # The grant covers half of the $20 admission, which is the only item marked for financial aid
        run.note(f'Charges ${iac.amount_requested()}, aid ${iac.amount_finaid()}, due ${iac.amount_due()}')
        run.check('The aid is half the admission: $10', iac.amount_finaid() == Decimal('10'), iac.amount_finaid())
        run.check('The student owes the other $10 plus the $15 T-shirt', iac.amount_due() == Decimal('25'), iac.amount_due())
        run.goto(f'/manage/{PROG}/studentschedules/')
        text = run.show_pdf(f'/manage/{PROG}/studentschedules/pdf', 'The student schedule (PDF)',
                            form={'recipient_type': 'Student', 'base_list': 'enrolled', 'userid': str(student.id)})
        run.check('The student schedule says the same amount is owed', text and 'Amount Owed: $25' in ' '.join(text.split()),
                  text and next((line.strip() for line in text.splitlines() if 'Owed' in line), text[:200]))

        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/payonline')
        run.check('The credit card page shows the aid and asks for $25', amount_shown(run) == Decimal('25')
                  and 'aid' in page.inner_text('body').lower(), amount_shown(run))
        run.shot('The credit card page with partial financial aid')
        iac.submit_payment(Decimal('25'), transaction_id='release-check')
        run.check('Paying the $25 pays in full', accounts(prog, student).has_paid(in_full=True))


@scenario('Student registration > Separate deadlines (e.g., can be used to leave financial aid form open after '
          'class registration deadline has closed)')
def separate_deadlines(run):
    from django.contrib.auth.models import Group
    from django.utils import timezone
    from esp.users.models import Permission
    prog = program()
    from django.db.models import Q
    class_reg = Permission.valid_objects().filter(Q(permission_type='Student/All') | Q(permission_type__startswith='Student/Classes'),
                                                  program=prog, user__isnull=True)
    closed = list(class_reg.values_list('id', 'end_date'))
    with temp_student('relstudent', prog) as student, reg_rows(), new_rows_removed(Permission), \
            modules_enabled(prog, 'FinancialAidAppModule'):
        try:
            now = timezone.now()
            Permission.objects.filter(id__in=[i for i, _ in closed]).update(end_date=now - timedelta(days=1))
            Permission.objects.create(program=prog, role=Group.objects.get(name='Student'), permission_type='Student/Finaid',
                                      start_date=now - timedelta(days=30))
            flush_cache()
            run.login_as('admin')
            run.goto(f'/manage/{PROG}/deadline_management')
            run.shot('Deadlines: Student/All and the Student/Classes deadlines closed, Student/Finaid open')
            run.login_as(student.username)
            page = run.page
            run.goto(f'{LEARN}/fillslot/{section("X1s1").get_meeting_times()[0].id}')
            run.check('Class registration is closed', page.locator('form:has([name=section_id])').count() == 0
                  and 'Click here to add this class' not in page.inner_text('body'))
            run.shot('Class registration after its deadline')
            run.goto(f'{LEARN}/finaid')
            run.check('The financial aid form is still open', page.locator('[name=household_income]').count() == 1)
            run.shot('The financial aid form, still open')
        finally:
            for perm_id, end in closed:
                Permission.objects.filter(id=perm_id).update(end_date=end)
            flush_cache()
