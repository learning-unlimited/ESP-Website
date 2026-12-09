"""Student registration for the seeded Splash Dev program. Most scenarios use a new student made for the
run; the users, registrations, modules and other rows they add or change are put back when each one ends."""

import json
from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal

from scenarios import scenario
from scenarios.program_management import PROG, class_by_code, flush_cache, program
from scenarios.support import modules_enabled, new_rows_removed, program_accounting, tags_set, temp_student
from scenarios.teacher_reg import dialogs, submit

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
    """Change fields of classes (by email code) while the block runs, e.g. {'E5': {'grade_min': 11}}."""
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
    e5, x3, c7 = (class_by_code(prog, c) for c in ('E5', 'X3', 'C7'))
    c7s = c7.get_sections()[0]
    status = c7s.registration_status
    # Engineering's only class (E5) is for grades 11-12 only, X3 is harder, C7 is closed
    with temp_student('relstudent', prog, grade=8) as student, \
            classes_changed({'E5': {'grade_min': 11, 'grade_max': 12}, 'X3': {'hardness_rating': '****'}}):
        ClassSection.objects.filter(id=c7s.id).update(registration_status=10)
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
            run.check('Filtering to grade 8 hides E5 (grades 11-12)', not shown(e5))
            wrapper = page.locator(f'div.cat_wrapper[data-category="{e5.category_id}"]')
            link = page.locator(f'a[data-category="{e5.category_id}"]')
            run.check('and hides the Engineering category, now empty', not wrapper.is_visible())
            run.check('and greys out its jump link', 'disabled' in (link.first.get_attribute('class') or ''))
            run.shot('Grade 8: Engineering is hidden and its jump link greyed out', full_page=False)

            page.locator('#grade_filter').select_option(index=0)
            options = page.locator('#difficulty_filter option').evaluate_all('os => os.map(o => [o.value, o.text])')
            hard = next((v for v, t in options if v.startswith('****') or '****' in t), None)
            run.check('The difficulty filter offers the difficulties', len(options) > 1, options)
            run.check('with real labels (without the teacherreg_difficulty_choices tag they are placeholders)',
                      not any("Shouldn't Appear" in t for _, t in options), [t for _, t in options])
            if hard:
                page.locator('#difficulty_filter').select_option(hard)
                run.check('Choosing the hardest shows X3 and hides the rest', shown(x3) and not shown(c7))
                run.shot('Difficulty filter on the hardest level', full_page=False)
                page.locator('#difficulty_filter').select_option(index=0)
            durations = page.locator('#duration_filter option').evaluate_all('os => os.map(o => o.value)')
            run.note(f'Class length options: {durations} (every seeded class is the same length).')
            page.locator('#status_filter').select_option('open')
            run.check('"Open" hides the closed class C7', not shown(c7) and shown(x3))
            page.locator('#status_filter').select_option('closed')
            run.check('"Closed" shows only C7', shown(c7) and not shown(x3))
            colour = page.locator('#status_filter').evaluate('s => getComputedStyle(s).backgroundColor')
            run.check('A filter that is in use is tinted', colour not in ('rgba(0, 0, 0, 0)', 'rgb(255, 255, 255)'), colour)
            run.shot('Status filter on "closed"', full_page=False)
        finally:
            ClassSection.objects.filter(id=c7s.id).update(registration_status=status)
            flush_cache()


@scenario('Student registration > Standard (first come, first served) class reg signup')
def fcfs(run):
    from esp.users.models import Record
    prog = program()
    h1 = section('H1s1')
    slot = h1.get_meeting_times()[0]
    with temp_student('relstudent', prog) as student, reg_rows():
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentreg')
        run.shot('Student registration with an empty schedule')
        run.goto(f'{LEARN}/fillslot/{slot.id}')
        run.shot(f'Classes in {slot.short_description}')
        submit(run, page.locator(f'#prereg_{h1.id} button[type=submit], form:has([name=section_id][value="{h1.id}"]) '
                                 '[type=submit]').first)
        run.check(f'Adding H1 enrolls {student.username}', enrolled(student, h1))
        run.shot('The schedule after adding H1', full_page=False)
        submit(run, page.locator('#confirmbutton'))
        run.check('Confirming records it', Record.objects.filter(user=student, program=prog,
                                                                 event__name='reg_confirmed').exists())
        run.shot('After confirming')
        run.goto(f'{LEARN}/studentreg')
        page.locator('a.remove').first.click()
        dialog = page.locator('.ui-dialog:visible')
        run.shot('[remove] asks first', locator=dialog)
        submit(run, dialog.get_by_role('button', name='Remove class'))
        run.check('Confirming the removal takes the student out of H1 again', not enrolled(student, h1))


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
    h1, x2 = section('H1s1'), section('X2s1')
    slot = h1.get_meeting_times()[0]
    with temp_student('relstudent', prog) as student, reg_rows(), new_rows_removed(Permission):
        # The seed has no Student/Webapp deadline; rooms only show once the student is checked in
        Permission.objects.create(permission_type='Student/Webapp', role=Group.objects.get(name='Student'),
                                  program=prog)
        StudentRegistration.objects.create(user=student, section=h1,
                                           relationship=RegistrationType.objects.get(name='Enrolled', category='student'))
        Record.objects.create(user=student, program=prog, event=RecordType.objects.get(name='attended'))
        flush_cache()
        run.login_as(student.username)
        page = run.page
        run.goto(f'{LEARN}/studentonsite')
        run.check('The schedule lists H1 and its room', h1.parent_class.title in page.inner_text('body')
                  and 'Room 101' in page.inner_text('body'))
        run.shot('The student onsite schedule')
        run.check('There is no map tab (it needs a Google Maps key and the program_center tag)',
                  page.locator('a[href$="onsitemap"]').count() == 0)
        run.manual('With GOOGLE_MAPS_EMBED_KEY and the program_center tag set, open the map tab on a phone.')
        run.goto(f'{LEARN}/onsitedetails/{h1.id}')
        run.shot('Details for H1')
        run.goto(f'{LEARN}/onsitecatalog/{slot.id}')
        run.shot(f'The onsite catalog for {slot.short_description}')
        form = page.locator(f'form:has([name=section_id][value="{x2.id}"])')
        run.require('X2 can be added from the onsite catalog', form.count() > 0)
        submit(run, form.locator('[type=submit]').first)
        run.shot('Adding X2, which clashes with H1')
        replace = page.locator('form:has([name=force_replace]) [type=submit], button:has-text("Replace")')
        if replace.count():
            submit(run, replace.first)
        run.check('Confirming swaps H1 for X2', enrolled(student, x2) and not enrolled(student, h1))
        run.check('and records the change as made in the webapp', StudentRegistration.objects.filter(
            user=student, section=x2, relationship__name='Onsite/Webapp').exists())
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
        run.manual('Running the lottery (it needs grade caps and gives the winners new permissions): try it on a '
                   'copy of a real program.')


def open_slot(page, sec):
    """Opens the lottery accordion panel holding sec's radio button."""
    name = page.locator(f'#class_radio_{sec.id}').get_attribute('name')
    page.locator('#lsr_content .header', has_text=name.removesuffix('_priority')).click()
    page.locator(f'#class_radio_{sec.id}').wait_for()


def choose_and_save(run, student, h1, x2, shots=False):
    """Picks H1 as the priority and X2 as interested, saves, and returns what the page and the database show."""
    from esp.program.models import StudentRegistration
    page = run.page
    seen = dialogs(run)
    run.goto(f'{LEARN}/lotterystudentreg')
    page.locator('#lsr_content').wait_for()
    page.wait_for_load_state('networkidle')
    if shots:
        run.shot('The class lottery page')
    open_slot(page, h1)
    page.locator(f'#class_radio_{h1.id}').check()
    page.locator(f'#interested_{x2.id}').check()
    if shots:
        run.shot('H1 chosen as the priority for its slot, X2 ticked as interested', full_page=False)
    page.locator('#lsr_content .header', has_text='View and Save Preferences').click()
    page.locator('#submit_button').wait_for()
    if shots:
        run.shot('The preferences summary before saving', full_page=False)
    reply = []

    def keep(route):
        answer = route.fetch()
        reply.append(answer.text())
        route.fulfill(response=answer)
    page.route('**/lsr_submit', keep)
    page.locator('#submit_button').click()
    page.wait_for_url('**/studentreg', timeout=20000)
    page.unroute('**/lsr_submit')
    regs = StudentRegistration.objects.filter(user=student)
    return seen, ''.join(reply), regs


@scenario('Student registration > Class lottery signup')
def class_lottery(run):
    from esp.program.modules.program_settings import StudentClassRegModuleInfo
    prog = program()
    h1, x2 = section('H1s1'), section('X2s1')
    info = StudentClassRegModuleInfo.objects.get(program=prog)
    saved_limit = info.priority_limit
    with temp_student('relstudent', prog) as student, reg_rows(), modules_enabled(prog, 'LotteryStudentRegModule'):
        run.login_as(student.username)
        page = run.page
        # Priority registration off but a limit above 1 (the model default is 3): the page shows the
        # Splash lottery, but the server reads the reply in the HSSP format.
        seen, reply, regs = choose_and_save(run, student, h1, x2)
        run.note(f'With use_priority off and priority_limit {saved_limit}, the page said: '
                 + ' / '.join(seen) + f'; the server answered {reply}')
        run.check(f'With priority_limit {saved_limit}, saving stores the choices', regs.exists(),
                  'nothing was stored, but the page said the preferences were saved')
        try:
            StudentClassRegModuleInfo.objects.filter(id=info.id).update(priority_limit=1)
            flush_cache()
            seen, reply, regs = choose_and_save(run, student, h1, x2, shots=True)
            run.check('With priority_limit 1, the priority is saved',
                      regs.filter(section=h1, relationship__name='Priority/1').exists(),
                      list(regs.values_list('section_id', 'relationship__name')))
            run.check('and the interest', regs.filter(section=x2, relationship__name='Interested').exists())
            run.goto(f'{LEARN}/lotterystudentreg')
            page.locator('#lsr_content').wait_for()
            page.wait_for_load_state('networkidle')
            open_slot(page, h1)
            run.check('Coming back shows the saved choices', page.locator(f'#class_radio_{h1.id}').is_checked()
                      and page.locator(f'#interested_{x2.id}').is_checked())
            run.shot('Coming back to the lottery page', full_page=False)
        finally:
            StudentClassRegModuleInfo.objects.filter(id=info.id).update(priority_limit=saved_limit)
            flush_cache()


def lunch_form(run, slots, enforce):
    """Saves /manage/<prog>/lunch_constraints with these lunch timeslots, generating constraints."""
    run.login_as('admin')
    page = run.page
    run.goto(f'/manage/{PROG}/lunch_constraints')
    for box in page.locator('input[name=timeslots]').all():
        box.set_checked(int(box.get_attribute('value')) in [s.id for s in slots])
    page.locator('#id_generate_constraints').check()
    page.locator('#id_enforce').set_checked(enforce)
    page.locator('#id_autocorrect').uncheck()
    page.locator('#id_include_conditions').uncheck()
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
    h4, e5 = section('H4s1'), section('E5s1')
    morning, noon = h4.get_meeting_times()[0], e5.get_meeting_times()[0]
    added = new_rows_removed(ClassCategories, ClassSubject, ClassSection, BooleanExpression, BooleanToken,
                             ScheduleConstraint)
    with temp_student('relstudent', prog) as student, reg_rows(), added, modules_enabled(prog, 'StudentLunchSelection'):
        h4.preregister_student(student)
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
        run.shot(f'{student.username} has H4 in {morning.short_description} and no lunch yet: registration opens on the lunch page')
        run.goto(f'{LEARN}/fillslot/{noon.id}')
        submit(run, page.locator(f'form:has([name=section_id][value="{e5.id}"]) [type=submit]').first)
        run.check(f'Enforced: adding E5 in {noon.short_description}, the last free lunch slot, is refused',
                  not enrolled(student, e5))
        shown_once(run, 'no way to choose a lunch period')
        run.shot('Adding E5 is refused')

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
        submit(run, page.locator(f'form:has([name=section_id][value="{e5.id}"]) [type=submit]').first)
        run.check('and so does adding E5', enrolled(student, e5))
        run.goto(f'{LEARN}/studentreg')
        run.shot('Not enforced: the schedule warns instead')
        run.manual('Lunch constraints with "autocorrect" and "include conditions" ticked: check them on a program with '
                   'morning and afternoon blocks around lunch.')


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
        section('H1s1').preregister_student(student)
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
        section('H1s1').preregister_student(student)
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
            run.goto(f'{LEARN}/fillslot/{section("H1s1").get_meeting_times()[0].id}')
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
